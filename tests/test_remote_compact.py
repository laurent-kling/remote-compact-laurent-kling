"""Unit tests for plugins/remote-compact. Standard library only.

Run from the project root:
  python3 -m unittest discover tests            # all
  python3 -m unittest tests.test_remote_compact.FallbackFlow   # one class

Each test drives the real scripts through stdin, the way Claude Code calls hooks, inside a
temporary project folder with a synthetic transcript and a synthetic user settings file
(RC_USER_SETTINGS), so the real ~/.claude/settings.json is never read or written.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "plugins" / "remote-compact" / "scripts"
HOOK = SCRIPTS / "compact_hook.py"
PLAN = SCRIPTS / "rcompact_plan.py"
SESSION = "11111111-2222-3333-4444-555555555555"
MODEL = "claude-opus-5-5"


def assistant_line(tokens: int, model: str = MODEL) -> dict:
    return {"type": "assistant", "message": {"id": f"m{tokens}", "model": model, "role": "assistant",
            "usage": {"input_tokens": 2, "cache_creation_input_tokens": 1000,
                      "cache_read_input_tokens": tokens - 1100, "output_tokens": 98}}}


def boundary_line(pre: int, post: int, trigger: str = "manual") -> dict:
    return {"type": "system", "subtype": "compact_boundary", "content": "Conversation compacted",
            "timestamp": "2026-12-12T09:49:07.712Z",
            "compactMetadata": {"trigger": trigger, "preTokens": pre, "postTokens": post, "durationMs": 5665}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Path(self.tmp.name) / "proj"
        self.project.mkdir()
        self.transcript = Path(self.tmp.name) / f"{SESSION}.jsonl"
        self.settings = Path(self.tmp.name) / "user-settings.json"
        self.settings.write_text(json.dumps({"modelSettings": {MODEL: {"autoCompactWindow": 1000000}},
                                             "theme": "dark"}, indent=2), encoding="utf-8")
        self.settings_bytes = self.settings.read_bytes()
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("CLAUDE_CODE_BRIDGE_SESSION_ID", "CLAUDE_CODE_AUTO_COMPACT_WINDOW",
                                 "CLAUDE_CODE_SESSION_ID")}
        self.env.update({"CLAUDE_PROJECT_DIR": str(self.project), "RC_USER_SETTINGS": str(self.settings)})

    def tearDown(self):
        self.tmp.cleanup()

    @property
    def sdir(self) -> Path:
        return self.project / ".claude" / "remote-compact"

    def transcript_with(self, *lines: dict) -> None:
        with self.transcript.open("a", encoding="utf-8") as fh:
            for line in lines:
                fh.write(json.dumps(line) + "\n")

    def hook(self, event: str, extra_env: dict | None = None, raw: str | None = None, **fields):
        payload = {"session_id": SESSION, "transcript_path": str(self.transcript), "cwd": str(self.project),
                   "hook_event_name": event, **fields}
        env = {**self.env, **(extra_env or {})}
        p = subprocess.run([sys.executable, str(HOOK), event], input=raw if raw is not None else json.dumps(payload),
                           capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse((self.sdir / "errors.log").exists(),
                         (self.sdir / "errors.log").read_text() if (self.sdir / "errors.log").exists() else "")
        return p.stdout

    def plan(self, *args, extra_env: dict | None = None) -> dict:
        p = subprocess.run([sys.executable, str(PLAN), "--session", SESSION, "--transcript", str(self.transcript),
                            "--project", str(self.project), "--json", *args],
                           capture_output=True, text=True, env={**self.env, **(extra_env or {})}, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def events(self) -> list[dict]:
        path = self.sdir / "events.jsonl"
        return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []

    def reports(self) -> list[Path]:
        # chronological: a same-second collision is named <ts>-2-compact-report.md, which sorts first by name
        return sorted((self.project / "reports-compact").glob("*-compact-report.md"), key=lambda p: p.stat().st_mtime_ns)


class PromptDetection(Base):
    def test_normal_prompt_is_silent_and_leaves_no_trace(self):
        self.assertEqual(self.hook("UserPromptSubmit", prompt="fix the bug in parser.py"), "")
        self.assertEqual(self.hook("SessionStart", source="startup"), "")
        self.assertFalse((self.project / ".claude").exists())
        self.assertFalse((self.project / "reports-compact").exists())

    def test_misrouted_compact_plans_in_the_hook(self):
        self.transcript_with(assistant_line(180000))
        out = json.loads(self.hook("UserPromptSubmit", prompt="/compact keep the API decisions"))
        ctx = out["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
        self.assertIn("NOT executed", ctx)
        self.assertIn("/autocompact 100k", ctx)
        self.assertIn("/autocompact 1000000", ctx)
        self.assertIn("using your focus text", ctx)
        pending = json.loads((self.sdir / "pending.json").read_text())
        self.assertEqual((pending["focus"], pending["previous_window"]), ("keep the API decisions", "1000000"))
        self.assertEqual(self.events()[-1]["event"], "MisroutedCompact")
        self.assertEqual(self.settings.read_bytes(), self.settings_bytes)

    def test_misrouted_compact_small_context_says_not_needed(self):
        self.transcript_with(assistant_line(20000))
        ctx = json.loads(self.hook("UserPromptSubmit", prompt="/compact"))["hookSpecificOutput"]["additionalContext"]
        self.assertIn("only 20.0K tokens", ctx)
        self.assertFalse((self.sdir / "pending.json").exists())

    def test_prefix_injected_by_remote_control_is_ignored(self):
        # exact shape from anthropics/claude-code#68038 / #68102
        prefixed = "<system-reminder>Message sent at Fri 2026-06-12 16:47:41 UTC.</system-reminder>\n/compact keep X"
        ctx = json.loads(self.hook("UserPromptSubmit", prompt=prefixed))["hookSpecificOutput"]["additionalContext"]
        self.assertIn("NOT executed", ctx)
        self.assertEqual(json.loads((self.sdir / "pending.json").read_text())["focus"], "keep X")
        self.assertEqual(self.hook("UserPromptSubmit",
                                   prompt="<system-reminder>Message sent at x.</system-reminder>\nplease /compact"), "")

    def test_bare_compact_and_lookalikes(self):
        self.assertIn("NOT executed", self.hook("UserPromptSubmit", prompt="  /compact\n"))
        for prompt in ("/compactor", "/compact-notes", "please /compact", "/clear"):
            self.assertEqual(self.hook("UserPromptSubmit", prompt=prompt), "", prompt)

    def test_garbage_stdin_exits_zero_silently(self):
        self.assertEqual(self.hook("PreCompact", raw="not json"), "")
        self.assertEqual(self.hook("PostCompact", raw=""), "")


class ManualCompaction(Base):
    def test_pre_post_writes_event_and_report(self):
        self.transcript_with({"type": "user", "message": {"role": "user", "content": "hi"}}, assistant_line(150000))
        self.assertEqual(self.hook("PreCompact", trigger="manual", custom_instructions="keep the API"), "")
        self.transcript_with(boundary_line(150000, 12000))
        self.assertEqual(self.hook("PostCompact", trigger="manual", compact_summary="<summary>S</summary>"), "")
        pre, post = self.events()
        self.assertEqual((pre["event"], pre["context_tokens"], pre["boundaries_before"]), ("PreCompact", 150000, 0))
        self.assertEqual((post["pre_tokens"], post["post_tokens"], post["duration_ms"]), (150000, 12000, 5665))
        self.assertIsNone(post["fallback"])
        [report] = self.reports()
        text = report.read_text(encoding="utf-8")
        self.assertEqual(text.count("```mermaid"), 3)
        for needle in ("sequenceDiagram", "pie showData", "xychart-beta", "150.0K → 12.0K", "keep the API",
                       "<summary>S</summary>", "You (terminal)"):
            self.assertIn(needle, text)

    def test_boundary_written_after_hook_is_filled_in_by_finisher(self):
        # Real Claude Code (2.1.346) appends compact_boundary only after PostCompact returns.
        self.transcript_with(assistant_line(150000))
        self.hook("PreCompact", trigger="manual", custom_instructions=None)
        self.hook("PostCompact", trigger="manual", compact_summary="s")
        [report] = self.reports()
        self.assertIn("150.0K → ? (freed ?)", report.read_text(encoding="utf-8"))
        self.transcript_with(boundary_line(150000, 12000))
        deadline = time.time() + 15
        while time.time() < deadline and "→ 12.0K" not in report.read_text(encoding="utf-8"):
            time.sleep(0.2)
        text = report.read_text(encoding="utf-8")
        self.assertIn("150.0K → 12.0K (freed 92 %)", text)
        self.assertIn("| Duration | 5.7 s |", text)
        self.assertIn("pie showData", text)
        self.assertEqual([e["event"] for e in self.events()], ["PreCompact", "PostCompact", "CompactMetrics"])
        self.assertEqual(list(self.sdir.glob("finish-*.json")), [])

    def test_finisher_gives_up_cleanly(self):
        self.transcript_with(assistant_line(150000))
        self.hook("PreCompact", trigger="manual", custom_instructions=None)
        self.hook("PostCompact", extra_env={"RC_FINISH_TIMEOUT": "1"}, trigger="manual", compact_summary="s")
        deadline = time.time() + 10
        while time.time() < deadline and list(self.sdir.glob("finish-*.json")):
            time.sleep(0.2)
        self.assertEqual(list(self.sdir.glob("finish-*.json")), [])
        self.assertIn("→ ?", self.reports()[0].read_text(encoding="utf-8"))
        self.assertFalse((self.sdir / "errors.log").exists())

    def test_remote_control_marker_changes_the_diagram(self):
        self.transcript_with(assistant_line(120000))
        env = {"CLAUDE_CODE_BRIDGE_SESSION_ID": "bridge-x"}
        self.hook("PreCompact", extra_env=env, trigger="manual", custom_instructions=None)
        self.transcript_with(boundary_line(120000, 9000))
        self.hook("PostCompact", extra_env=env, trigger="manual", compact_summary="s")
        text = self.reports()[0].read_text(encoding="utf-8")
        self.assertIn("Claude app on iPhone", text)
        self.assertIn("| Remote Control connected | yes |", text)

    def test_history_accumulates_and_reports_do_not_overwrite(self):
        for pre, post in ((150000, 12000), (140000, 11000)):
            self.transcript_with(assistant_line(pre))
            self.hook("PreCompact", trigger="auto", custom_instructions=None)
            self.transcript_with(boundary_line(pre, post, "auto"))
            self.hook("PostCompact", trigger="auto", compact_summary="s")
        self.assertEqual(len(self.reports()), 2)
        last = self.reports()[-1].read_text(encoding="utf-8")
        self.assertIn("| Compactions in this session | 2 |", last)
        self.assertIn("bar [150000, 140000]", last)


class ReportFolderMigration(Base):
    """Reports written by <= 1.0.1 in compact-reports/ move to reports-compact/."""

    def legacy(self, *names: str, content: str = "old") -> Path:
        old = self.project / "compact-reports"
        old.mkdir(exist_ok=True)
        for name in names:
            (old / name).write_text(content, encoding="utf-8")
        return old

    def test_session_start_renames_the_legacy_folder(self):
        old = self.legacy("20261212-120222-compact-report.md", "20261212-130000-compact-report.md", ".DS_Store")
        self.assertEqual(self.hook("SessionStart", source="startup"), "")
        self.assertFalse(old.exists())
        self.assertEqual(sorted(p.name for p in self.reports()),
                         ["20261212-120222-compact-report.md", "20261212-130000-compact-report.md"])
        self.assertFalse((self.project / ".claude").exists())      # migration alone leaves no state folder

    def test_post_compact_merges_without_overwriting_and_keeps_other_files(self):
        new = self.project / "reports-compact"
        new.mkdir()
        (new / "20261212-120222-compact-report.md").write_text("new", encoding="utf-8")
        old = self.legacy("20261212-120222-compact-report.md", "20261212-090000-compact-report.md")
        (old / "my-notes.txt").write_text("mine", encoding="utf-8")
        self.transcript_with(assistant_line(150000))
        self.hook("PreCompact", trigger="manual", custom_instructions=None)
        self.transcript_with(boundary_line(150000, 12000))
        self.hook("PostCompact", trigger="manual", compact_summary="s")
        names = sorted(p.name for p in new.iterdir())
        self.assertIn("20261212-090000-compact-report.md", names)
        self.assertEqual((new / "20261212-120222-compact-report.md").read_text(encoding="utf-8"), "new")
        self.assertEqual((new / "20261212-120222-2-compact-report.md").read_text(encoding="utf-8"), "old")
        self.assertEqual(len(names), 4)                             # 2 migrated + 1 existing + 1 new report
        self.assertEqual([p.name for p in old.iterdir()], ["my-notes.txt"])

    def test_legacy_folder_without_reports_is_left_alone(self):
        old = self.legacy("my-notes.txt")
        self.hook("SessionStart", source="startup")
        self.assertTrue((old / "my-notes.txt").exists())
        self.assertFalse((self.project / "reports-compact").exists())

    def test_finisher_follows_a_migrated_report(self):
        sys.path.insert(0, str(SCRIPTS))
        try:
            import rc_common
        finally:
            sys.path.remove(str(SCRIPTS))
        new = self.project / "reports-compact"
        new.mkdir()
        (new / "20261212-120222-compact-report.md").write_text("r", encoding="utf-8")
        recorded = self.project / "compact-reports" / "20261212-120222-compact-report.md"
        self.assertEqual(rc_common.current_report_path(str(recorded)), new / "20261212-120222-compact-report.md")
        other = self.project / "elsewhere" / "x-compact-report.md"
        self.assertEqual(rc_common.current_report_path(other), other)


class FallbackFlow(Base):
    def test_full_fallback_round_trip(self):
        self.transcript_with(assistant_line(180000))
        plan = self.plan("--focus", "keep the API decisions")
        self.assertEqual(plan["status"], "ready")
        self.assertEqual(plan["previous_window"], "1000000")
        self.assertTrue(any("/autocompact 100k" in m for m in plan["messages"]))
        self.assertTrue((self.sdir / "pending.json").exists())
        # the user sends /autocompact 100k, then a message: Claude Code auto-compacts
        self.assertEqual(self.hook("PreCompact", trigger="auto", custom_instructions=None), "keep the API decisions")
        self.transcript_with(boundary_line(180000, 15000, "auto"))
        self.hook("PostCompact", trigger="auto", compact_summary="s")
        self.assertFalse((self.sdir / "pending.json").exists())
        self.assertTrue((self.sdir / "restore.json").exists())
        report = self.reports()[0].read_text(encoding="utf-8")
        self.assertIn("send `/autocompact 1000000`", report)
        self.assertIn("forced through `/autocompact`", report)
        reminder = json.loads(self.hook("UserPromptSubmit", prompt="ok"))
        self.assertIn("/autocompact 1000000", reminder["hookSpecificOutput"]["additionalContext"])
        self.assertFalse((self.sdir / "restore.json").exists())
        self.assertEqual(self.hook("UserPromptSubmit", prompt="next"), "")          # reminder only once
        self.assertEqual(self.settings.read_bytes(), self.settings_bytes)          # settings never written

    def test_manual_compact_does_not_consume_pending(self):
        self.transcript_with(assistant_line(180000))
        self.plan()
        self.assertEqual(self.hook("PreCompact", trigger="manual", custom_instructions=""), "")
        self.transcript_with(boundary_line(180000, 15000))
        self.hook("PostCompact", trigger="manual", compact_summary="s")
        self.assertTrue((self.sdir / "pending.json").exists())

    def test_too_small_context(self):
        self.transcript_with(assistant_line(20000))
        plan = self.plan()
        self.assertEqual(plan["status"], "too-small")
        self.assertFalse((self.sdir / "pending.json").exists())

    def test_env_override_blocks(self):
        self.transcript_with(assistant_line(180000))
        plan = self.plan(extra_env={"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "400000"})
        self.assertEqual(plan["status"], "blocked-by-env")

    def test_window_lookup_prefix_and_default(self):
        self.transcript_with(assistant_line(180000, model="claude-opus-5-5-20261101"))
        self.assertEqual(self.plan()["previous_window"], "1000000")
        self.settings.write_text("{}", encoding="utf-8")
        self.assertEqual(self.plan()["previous_window"], "auto")

    def test_window_already_minimal(self):
        self.settings.write_text(json.dumps({"modelSettings": {MODEL: {"autoCompactWindow": 100000}}}), encoding="utf-8")
        self.transcript_with(assistant_line(180000))
        plan = self.plan("--focus", "f")
        self.assertEqual(plan["status"], "already-minimal")
        self.assertFalse(any("/autocompact 100k" in m for m in plan["messages"]))
        self.assertTrue((self.sdir / "pending.json").exists())
        self.hook("PreCompact", trigger="auto", custom_instructions=None)
        self.transcript_with(boundary_line(180000, 15000, "auto"))
        self.hook("PostCompact", trigger="auto", compact_summary="s")
        self.assertFalse((self.sdir / "restore.json").exists())
        self.assertNotIn("Restore your window", self.reports()[0].read_text(encoding="utf-8"))

    def test_cancel(self):
        self.transcript_with(assistant_line(180000))
        self.plan()
        subprocess.run([sys.executable, str(PLAN), "--cancel", "--project", str(self.project)],
                       capture_output=True, env=self.env, check=True)
        self.assertFalse((self.sdir / "pending.json").exists())


if __name__ == "__main__":
    unittest.main()
