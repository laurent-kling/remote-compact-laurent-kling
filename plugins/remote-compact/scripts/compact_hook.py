#!/usr/bin/env python3
"""remote-compact hook dispatcher. One script, routed on hook_event_name. Always exits 0.

PreCompact        log the event; if a fallback is pending (rcompact skill) and trigger=auto,
                  print its focus text: on exit 0, PreCompact stdout becomes summary instructions.
PostCompact       log the event, write reports-compact/<ts>-compact-report.md at once, and arm a
                  restore reminder when the compaction was forced through /autocompact. Claude Code
                  writes the transcript's compact_boundary line (tokens after, duration) only after
                  this hook returns, so a detached `--finish <job>` process waits for that line
                  (RC_FINISH_TIMEOUT, default 90 s) and completes the report and the event log.
UserPromptSubmit  (a) a prompt that starts with /compact was NOT executed — executed slash commands
                  never reach this hook — so run the rcompact planner here and hand Claude its
                  instructions to relay (no tool call, so no permission prompt);
                  (b) otherwise, deliver a pending "/autocompact <previous>" reminder once.
SessionStart      drop stale fallback state, and move reports left in the pre-1.0.2 folder
                  compact-reports/ to reports-compact/ (rc.migrate_reports; PostCompact does it too).

Nothing is printed except the PreCompact focus text and the UserPromptSubmit JSON.
State: <project>/.claude/remote-compact/{events.jsonl,pending.json,restore.json,errors.log}
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rc_common as rc  # noqa: E402

PENDING_TTL_S = 2 * 3600
MISROUTED = re.compile(r"^\s*/compact(?=\s|$)(.*)$", re.DOTALL)
# Remote Control clients have prepended "<system-reminder>Message sent at Fri 2026-06-12 16:47:41 UTC.
# </system-reminder>\n" to message bodies, which pushes the '/' off the first position so the command
# is not parsed (anthropics/claude-code#68038, #68222, #68102). Strip such leading blocks before matching.
LEADING_REMINDERS = re.compile(r"^(?:\s*<system-reminder>.*?</system-reminder>)+", re.DOTALL)


def _count_boundaries(transcript: str | None) -> int:
    n = 0
    for obj in rc._transcript_lines(transcript):
        if obj.get("type") == "system" and obj.get("subtype") == "compact_boundary":
            n += 1
    return n


def _pending(sdir: Path, session_id: str | None) -> dict:
    """The rcompact fallback request for this session, if fresh. Stale or foreign files are ignored."""
    p = rc.read_json(sdir / "pending.json")
    if not p:
        return {}
    if time.time() - float(p.get("created", 0)) > PENDING_TTL_S:
        (sdir / "pending.json").unlink(missing_ok=True)
        return {}
    if session_id and p.get("session_id") and p["session_id"] != session_id:
        return {}
    return p


def pre_compact(payload: dict, sdir: Path) -> None:
    transcript = payload.get("transcript_path")
    ctx = rc.context_state(transcript)
    pending = _pending(sdir, payload.get("session_id"))
    rc.append_jsonl(sdir / "events.jsonl", {
        "ts": rc.stamp(), "event": "PreCompact", "session_id": payload.get("session_id"),
        "trigger": payload.get("trigger"), "custom_instructions": payload.get("custom_instructions"),
        "context_tokens": ctx.get("context_tokens"), "model": ctx.get("model"),
        "boundaries_before": _count_boundaries(transcript), "os": rc.os_label(),
        "remote_control": rc.remote_control_connected(), "fallback_pending": bool(pending),
    })
    if pending and payload.get("trigger") == "auto" and pending.get("focus"):
        sys.stdout.write(str(pending["focus"])[:9000])


def post_compact(payload: dict, project: Path, sdir: Path) -> None:
    sid = payload.get("session_id")
    transcript = payload.get("transcript_path")
    events = rc.read_jsonl(sdir / "events.jsonl")
    pre = next((e for e in reversed(events) if e.get("event") == "PreCompact" and e.get("session_id") == sid), {})
    before = int(pre.get("boundaries_before") or 0)
    # Claude Code writes the compact_boundary line to the transcript only AFTER PostCompact hooks
    # return (observed 2.1.346), so it is usually absent here; a detached finisher fills it in.
    meta = rc.last_compact_boundary(transcript) if _count_boundaries(transcript) > before else {}
    pending = _pending(sdir, sid)
    fallback = None
    if pending and payload.get("trigger") == "auto":
        prev = str(pending.get("previous_window", "auto"))
        fallback = {"previous_window": prev, "focus": pending.get("focus"), "model": pending.get("model"),
                    "restore": not (prev.isdigit() and int(prev) <= rc.MIN_WINDOW)}
        if fallback["restore"]:
            rc.write_json(sdir / "restore.json", {**fallback, "session_id": sid, "created": time.time()})
        (sdir / "pending.json").unlink(missing_ok=True)
    summary = payload.get("compact_summary") or ""
    record = {
        "ts": rc.stamp(), "event": "PostCompact", "session_id": sid, "project": str(project),
        "os": rc.os_label(), "remote_control": rc.remote_control_connected(),
        "trigger": payload.get("trigger") or meta.get("trigger"),
        "custom_instructions": pre.get("custom_instructions"),
        "pre_tokens": meta.get("pre_tokens") or pre.get("context_tokens"),
        "post_tokens": meta.get("post_tokens"), "duration_ms": meta.get("duration_ms"),
        "summary_chars": len(summary), "fallback": fallback,
    }
    history = _history(events, sid) + [record]
    import compact_report
    path = compact_report.write(project, {**record, "compact_summary": summary}, history)
    record["report"] = str(path)
    rc.append_jsonl(sdir / "events.jsonl", record)
    if not meta and transcript and os.path.isfile(transcript):
        job = sdir / f"finish-{record['ts']}-{os.getpid()}.json"
        rc.write_json(job, {"record": record, "summary": summary, "transcript": transcript,
                            "before": before, "project": str(project), "created": time.time()})
        _spawn_detached([sys.executable, str(Path(__file__).resolve()), "--finish", str(job)])


def _history(events: list[dict], sid: str | None) -> list[dict]:
    """PostCompact records of one session, with token figures merged in from CompactMetrics events."""
    metrics = {e.get("report"): e for e in events if e.get("event") == "CompactMetrics"}
    out = []
    for e in events:
        if e.get("event") == "PostCompact" and e.get("session_id") == sid:
            m = metrics.get(e.get("report")) or {}
            out.append({**e, **{k: m[k] for k in ("pre_tokens", "post_tokens", "duration_ms") if m.get(k) is not None}})
    return out


def _spawn_detached(cmd: list[str]) -> None:
    """Start cmd fully detached so the hook returns at once (POSIX: new session; Windows: detached)."""
    kwargs: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                    "close_fds": True}
    if os.name == "nt":
        kwargs["creationflags"] = 0x00000008 | 0x00000200      # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(cmd, **kwargs)


def finish(job_path: Path) -> None:
    """Detached: wait for the transcript's compact_boundary, then complete the report and the event log."""
    job = rc.read_json(job_path)
    if not job:
        return
    record, transcript = job["record"], job.get("transcript")
    deadline = time.time() + float(os.environ.get("RC_FINISH_TIMEOUT", "90"))
    meta: dict = {}
    while time.time() < deadline:
        if _count_boundaries(transcript) > int(job.get("before") or 0):
            meta = rc.last_compact_boundary(transcript)
            break
        time.sleep(0.5)
    job_path.unlink(missing_ok=True)
    if not meta:
        return
    project = Path(job["project"])
    sdir = rc.state_dir(project)
    metrics = {"ts": rc.stamp(), "event": "CompactMetrics", "session_id": record.get("session_id"),
               "report": record.get("report"), "pre_tokens": meta.get("pre_tokens") or record.get("pre_tokens"),
               "post_tokens": meta.get("post_tokens"), "duration_ms": meta.get("duration_ms")}
    rc.append_jsonl(sdir / "events.jsonl", metrics)
    full = {**record, **{k: metrics[k] for k in ("pre_tokens", "post_tokens", "duration_ms")},
            "compact_summary": job.get("summary") or ""}
    history = _history(rc.read_jsonl(sdir / "events.jsonl"), record.get("session_id"))
    import compact_report
    # a SessionStart in another window may have migrated the report folder while this job waited
    rc.current_report_path(record["report"]).write_text(compact_report.render(full, history), encoding="utf-8")


def user_prompt_submit(payload: dict, sdir: Path) -> None:
    prompt = LEADING_REMINDERS.sub("", payload.get("prompt") or "", count=1)
    m = MISROUTED.match(prompt)
    if m:
        focus = m.group(1).strip()
        rc.append_jsonl(sdir / "events.jsonl", {"ts": rc.stamp(), "event": "MisroutedCompact",
                                                "session_id": payload.get("session_id"), "focus": focus,
                                                "remote_control": rc.remote_control_connected()})
        # Plan here, inside the hook: hooks are not subject to tool permissions, whereas a skill's Bash
        # call to a script under the plugin cache can be refused (e.g. blockReadsOutsideWorkingDirectories).
        import rcompact_plan
        result = rcompact_plan.plan(payload.get("session_id"), focus, payload.get("transcript_path"),
                                    rc.project_dir(payload))
        ctx = ("remote-compact: the user's message starting with /compact was NOT executed as a command "
               "(slash commands that run never reach this hook; Remote Control sometimes sends them as text). "
               "Do not treat it as a task, do not summarise the conversation yourself, and do not call tools. "
               "Reply with one short sentence saying /compact arrived as plain text, then relay these lines "
               "to the user verbatim as a list, keeping commands in inline code:\n"
               + "\n".join(result["messages"]))
        _emit_context(ctx)
        return
    restore = rc.read_json(sdir / "restore.json")
    if restore and (not restore.get("session_id") or restore.get("session_id") == payload.get("session_id")):
        (sdir / "restore.json").unlink(missing_ok=True)
        _emit_context("remote-compact: the forced compaction is done. Before anything else in your reply, "
                      "remind the user in one line to send `/autocompact "
                      f"{restore.get('previous_window', 'auto')}` to put back their auto-compact window "
                      "(/autocompact saved 100k for this model in their user settings). Then answer normally.")


def session_start(payload: dict, project: Path, sdir: Path) -> None:
    rc.migrate_reports(project)           # no-op unless a pre-1.0.2 compact-reports/ folder exists
    _pending(sdir, None)                  # side effect: removes a stale pending.json
    r = rc.read_json(sdir / "restore.json")
    if r and time.time() - float(r.get("created", 0)) > 7 * 24 * 3600:
        (sdir / "restore.json").unlink(missing_ok=True)


def _emit_context(text: str) -> None:
    sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                                        "additionalContext": text}}))


def main() -> int:
    if len(sys.argv) > 2 and sys.argv[1] == "--finish":
        job = Path(sys.argv[2])
        try:
            finish(job)
        except Exception:
            try:
                with (job.parent / "errors.log").open("a", encoding="utf-8") as fh:
                    fh.write(f"--- {datetime.now().isoformat()} finish\n{traceback.format_exc()}")
            except OSError:
                pass
        return 0
    payload = rc.read_payload()
    project = rc.project_dir(payload)
    sdir = rc.state_dir(project, create=False)     # writers (append_jsonl, write_json) create it on demand
    try:
        event = payload.get("hook_event_name") or (sys.argv[1] if len(sys.argv) > 1 else "")
        if event == "PreCompact":
            pre_compact(payload, sdir)
        elif event == "PostCompact":
            post_compact(payload, project, sdir)
        elif event == "UserPromptSubmit":
            user_prompt_submit(payload, sdir)
        elif event == "SessionStart":
            session_start(payload, project, sdir)
    except Exception:
        try:
            sdir.mkdir(parents=True, exist_ok=True)
            with (sdir / "errors.log").open("a", encoding="utf-8") as fh:
                fh.write(f"--- {datetime.now().isoformat()} {payload.get('hook_event_name')}\n{traceback.format_exc()}")
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
