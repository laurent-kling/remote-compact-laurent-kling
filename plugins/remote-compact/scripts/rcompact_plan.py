#!/usr/bin/env python3
"""Prepare a forced compaction for when /compact is not executed from the Claude iPhone app.

Why this exists: in a running session the only documented way to force compaction from the phone,
besides /compact itself, is to shrink the auto-compact window with `/autocompact <size>` (it works
over Remote Control and applies at once). A hot-reloaded autoCompactWindow in a settings file does
NOT apply to a running session (tested on 2.1.346), so this script never writes settings. It:

  1. reads the current context size and model from the session transcript,
  2. reads the window the user has now (modelSettings.<model>.autoCompactWindow, else 'auto'),
  3. records pending.json so the hooks can pass the focus text and remind the restore,
  4. prints the exact messages the user has to send.

Usage:
  rcompact_plan.py --session <id> [--focus "keep the API decisions"] [--transcript PATH] [--project DIR] [--json]
  rcompact_plan.py --cancel [--project DIR]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rc_common as rc  # noqa: E402

TARGET = "100k"


def find_transcript(session_id: str | None) -> str | None:
    if not session_id:
        return None
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    hits = glob.glob(os.path.join(base, "projects", "*", f"{session_id}.jsonl"))
    return max(hits, key=os.path.getmtime) if hits else None


def plan(session_id: str | None, focus: str, transcript: str | None, project: Path) -> dict:
    transcript = transcript or find_transcript(session_id)
    ctx = rc.context_state(transcript)
    tokens, model = ctx.get("context_tokens"), ctx.get("model")
    previous = rc.current_window(model)
    result = {"session_id": session_id, "model": model, "context_tokens": tokens,
              "previous_window": previous, "target_window": TARGET, "focus": focus,
              "transcript": transcript, "status": "ready", "messages": []}
    env_window = os.environ.get("CLAUDE_CODE_AUTO_COMPACT_WINDOW")
    if env_window:
        result["status"] = "blocked-by-env"
        result["messages"] = [
            f"CLAUDE_CODE_AUTO_COMPACT_WINDOW={env_window} is set for this session. It takes precedence "
            "over /autocompact, so the fallback cannot force compaction here.",
            "Type /compact in the terminal on the host machine, or restart Claude Code without that variable."]
        return result
    if tokens is not None and tokens < rc.MIN_WINDOW * rc.TRIGGER_RATIO:
        result["status"] = "too-small"
        result["messages"] = [
            f"The context is only {rc.human_tokens(tokens)} tokens. The smallest auto-compact window Claude Code "
            f"accepts is {rc.human_tokens(rc.MIN_WINDOW)}, so the fallback would not fire, and there is little to gain.",
            "Try /compact again later, or type it in the terminal on the host machine."]
        return result
    rc.write_json(rc.state_dir(project) / "pending.json", {
        "session_id": session_id, "created": time.time(), "focus": focus, "model": model,
        "previous_window": previous, "context_tokens": tokens})
    if previous.isdigit() and int(previous) <= rc.MIN_WINDOW:
        result["status"] = "already-minimal"
        result["messages"] = [
            f"Context now: {rc.human_tokens(tokens)} tokens; your auto-compact window is already {previous}.",
            "Send any short message (for example: ok). Claude Code compacts before answering it"
            + (", using your focus text" if focus else "") + ". No /autocompact change is needed.",
            f"A report with Mermaid graphs will be written to {rc.REPORTS_DIRNAME}/ in the project."]
        return result
    result["messages"] = [
        f"Context now: {rc.human_tokens(tokens)} tokens on {model or 'the current model'}; "
        f"your auto-compact window is {previous}.",
        f"1. Send this as its own message: /autocompact {TARGET}",
        "2. Then send any short message (for example: ok). Claude Code compacts before answering it"
        + (", using your focus text" if focus else "") + ".",
        f"3. When the next reply reminds you, send: /autocompact {previous}  (/autocompact saves the "
        "value for this model in your user settings, so this puts your window back).",
        f"A report with Mermaid graphs will be written to {rc.REPORTS_DIRNAME}/ in the project."]
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--session", default=os.environ.get("CLAUDE_CODE_SESSION_ID"))
    ap.add_argument("--focus", default="")
    ap.add_argument("--transcript")
    ap.add_argument("--project", default=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--cancel", action="store_true")
    a = ap.parse_args()
    project = Path(a.project)
    if a.cancel:
        for name in ("pending.json", "restore.json"):
            (rc.state_dir(project) / name).unlink(missing_ok=True)
        print("remote-compact: fallback cancelled. If you already sent /autocompact 100k, send /autocompact "
              "with your previous value (or /autocompact auto).")
        return 0
    result = plan(a.session, a.focus.strip(), a.transcript, project)
    print(json.dumps(result, indent=2) if a.json else "\n".join(result["messages"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
