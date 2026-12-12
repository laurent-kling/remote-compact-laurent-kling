"""Shared helpers for the remote-compact plugin. Python 3.8+, standard library only.

Every function here is defensive: hooks must never crash the session, so callers get
None / {} / defaults instead of exceptions for missing or malformed input.
"""
from __future__ import annotations

import json
import os
import platform
import sys
from datetime import datetime
from pathlib import Path

STATE_DIRNAME = os.path.join(".claude", "remote-compact")
REPORTS_DIRNAME = "compact-reports"
MIN_WINDOW = 100_000          # smallest auto-compact window Claude Code accepts (docs: model-config)
TRIGGER_RATIO = 0.70          # below ~70% of the window, compaction is not expected to fire


def read_payload() -> dict:
    """Hook input: one JSON object on stdin. Returns {} if stdin is empty or not JSON."""
    try:
        raw = sys.stdin.read()
        data = json.loads(raw) if raw.strip() else {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def stamp(dt: datetime | None = None) -> str:
    """Timestamp in the project convention yyyymmdd-hhmmss (local time)."""
    return (dt or datetime.now()).strftime("%Y%m%d-%H%M%S")


def project_dir(payload: dict) -> Path:
    """Project root: $CLAUDE_PROJECT_DIR, else the hook's cwd, else the process cwd."""
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or os.getcwd())


def state_dir(project: Path, create: bool = True) -> Path:
    """<project>/.claude/remote-compact. Hooks pass create=False: the folder appears only when there
    is something to record, so installing the plugin does not litter every project."""
    d = project / STATE_DIRNAME
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d


def os_label() -> str:
    """macOS / Windows / Linux, with WSL called out (it behaves like Linux but is often confused)."""
    system = platform.system()
    if system == "Darwin":
        return f"macOS {platform.mac_ver()[0]}".strip()
    if system == "Windows":
        return f"Windows {platform.release()}"
    if system == "Linux":
        try:
            if "microsoft" in Path("/proc/version").read_text(encoding="utf-8", errors="ignore").lower():
                return "Linux (WSL)"
        except OSError:
            pass
        return "Linux"
    return system or "unknown"


def remote_control_connected() -> bool:
    """Best effort, undocumented: Claude Code sets CLAUDE_CODE_BRIDGE_SESSION_ID in hook and tool
    environments when the session is bridged to Remote Control (observed in 2.1.346).
    It says the session is reachable from the phone, not that this particular action came from it."""
    return bool(os.environ.get("CLAUDE_CODE_BRIDGE_SESSION_ID"))


def append_jsonl(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list[dict]:
    out: list[dict] = []
    try:
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        out.append(obj)
                except ValueError:
                    continue
    except OSError:
        pass
    return out


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------- transcript

def _transcript_lines(transcript_path: str | None):
    if not transcript_path:
        return
    try:
        with open(transcript_path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict) and not obj.get("isSidechain"):
                    yield obj
    except OSError:
        return


def last_compact_boundary(transcript_path: str | None) -> dict:
    """compactMetadata of the last compact_boundary line, plus its timestamp.

    Observed shape (2.1.346): {"type":"system","subtype":"compact_boundary","timestamp":...,
    "compactMetadata":{"trigger","preTokens","postTokens","durationMs",...}}"""
    found: dict = {}
    for obj in _transcript_lines(transcript_path):
        if obj.get("type") == "system" and obj.get("subtype") == "compact_boundary":
            meta = obj.get("compactMetadata") or {}
            found = {
                "trigger": meta.get("trigger"),
                "pre_tokens": meta.get("preTokens"),
                "post_tokens": meta.get("postTokens"),
                "duration_ms": meta.get("durationMs"),
                "timestamp": obj.get("timestamp"),
            }
    return found


def context_state(transcript_path: str | None) -> dict:
    """Current context size and model, from the last main-chain assistant usage.

    Same reading as .claude/usage-tools/cc_transcript_usage.py (usage on assistant lines,
    '<synthetic>' skipped): context = input + cache writes + cache reads + output.
    If a compact_boundary comes after the last assistant line, its postTokens wins."""
    tokens, model, after_boundary = None, None, None
    for obj in _transcript_lines(transcript_path):
        if obj.get("type") == "assistant":
            msg = obj.get("message") or {}
            usage = msg.get("usage")
            if not usage or msg.get("model") == "<synthetic>":
                continue
            tokens = sum(int(usage.get(k) or 0) for k in (
                "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"))
            model = msg.get("model") or model
            after_boundary = None
        elif obj.get("type") == "system" and obj.get("subtype") == "compact_boundary":
            after_boundary = (obj.get("compactMetadata") or {}).get("postTokens")
    if after_boundary is not None:
        tokens = after_boundary
    return {"context_tokens": tokens, "model": model}


# ---------------------------------------------------------------- settings (read-only)

def user_settings_path() -> Path:
    """~/.claude/settings.json, honouring CLAUDE_CONFIG_DIR. RC_USER_SETTINGS overrides (tests)."""
    if os.environ.get("RC_USER_SETTINGS"):
        return Path(os.environ["RC_USER_SETTINGS"])
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return Path(base) / "settings.json"


def current_window(model: str | None) -> str:
    """The auto-compact window /autocompact would have to restore, as text for the user to send.

    Reads modelSettings.<model>.autoCompactWindow (exact id, then longest prefix), then the
    top-level autoCompactWindow, else 'auto'. Never writes anything."""
    settings = read_json(user_settings_path())
    per_model = settings.get("modelSettings") or {}
    entry = None
    if model:
        if model in per_model:
            entry = per_model[model]
        else:
            keys = sorted((k for k in per_model if model.startswith(k)), key=len, reverse=True)
            entry = per_model[keys[0]] if keys else None
    value = (entry or {}).get("autoCompactWindow") if isinstance(entry, dict) else None
    if value is None:
        value = settings.get("autoCompactWindow")
    return str(value) if value is not None else "auto"


def human_tokens(n) -> str:
    if n is None:
        return "?"
    n = int(n)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)
