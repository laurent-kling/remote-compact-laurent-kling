"""Markdown + Mermaid report for one compaction (for Typora). Standard library only.

write(project, record, history) -> Path of reports-compact/<yyyymmdd-hhmmss>-compact-report.md
(reports left in the pre-1.0.2 folder compact-reports/ are migrated first, see rc_common.migrate_reports)

record  : the PostCompact event written by compact_hook.py (see that module for fields)
history : every PostCompact event of the same session, oldest first (record included)

Mermaid used: sequenceDiagram, pie, xychart-beta (Mermaid >= 10.6; Typora 1.8+ bundles 10.x / 11.x).
Labels are kept free of '.', ';' and '#' inside edge text (lint-mermaid rules).
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from rc_common import REPORTS_DIRNAME, free_report_path, human_tokens, migrate_reports, stamp

MAX_SUMMARY_CHARS = 20_000


def _clean(text: str) -> str:
    """Make free text safe inside a Mermaid label: drop characters the lexer treats as syntax."""
    return re.sub(r"[;#:\"`{}\[\]<>|]", " ", str(text or "")).strip()[:60]


def _sequence(record: dict) -> str:
    remote = record.get("remote_control")
    os_name = _clean(record.get("os") or "local machine")
    trigger = record.get("trigger") or "unknown"
    fallback = record.get("fallback")
    lines = ["sequenceDiagram", "    autonumber"]
    if remote:
        lines += ["    actor U as You (Claude app on iPhone)",
                  "    participant R as Anthropic relay (Remote Control)"]
    else:
        lines += ["    actor U as You (terminal)"]
    lines += [f"    participant C as Claude Code on {os_name}",
              "    participant H as remote-compact hooks",
              "    participant D as Project folder"]
    send = (lambda text: [f"    U->>R: {text}", f"    R->>C: {text} (outbound HTTPS poll)"]) if remote \
        else (lambda text: [f"    U->>C: {text}"])
    if fallback:
        lines += send("/autocompact 100k then one message")
        lines += ["    Note over C: window below context size", "    C->>H: PreCompact (trigger auto)",
                  "    H-->>C: focus text as summary instructions"]
    elif trigger == "manual":
        lines += send("/compact")
        lines += ["    C->>H: PreCompact (trigger manual)"]
    else:
        lines += ["    Note over C: context reached the auto-compact window", "    C->>H: PreCompact (trigger auto)"]
    lines += ["    H->>D: append events jsonl",
              "    C->>C: summarise conversation",
              f"    C->>H: PostCompact ({human_tokens(record.get('pre_tokens'))} to {human_tokens(record.get('post_tokens'))})",
              "    H->>D: write this report"]
    if remote:
        lines += ["    C-->>R: compaction progress and boundary", "    R-->>U: shows where the conversation was compacted"]
    else:
        lines += ["    C-->>U: Conversation compacted"]
    if fallback and fallback.get("restore", True):
        lines += [f"    H-->>U: next prompt reminds you to send /autocompact {_clean(fallback.get('previous_window'))}"]
    return "\n".join(lines)


def _pie(record: dict) -> str | None:
    pre, post = record.get("pre_tokens"), record.get("post_tokens")
    if not pre or post is None:
        return None
    freed = max(int(pre) - int(post), 0)
    return "\n".join([f'pie showData title "Context before compaction: {human_tokens(pre)} tokens"',
                      f'    "Kept (summary and recent messages)" : {int(post)}',
                      f'    "Freed" : {freed}'])


def _history_chart(history: list[dict]) -> str | None:
    rows = [h for h in history if h.get("pre_tokens")]
    if not rows:
        return None
    labels, pre, post = [], [], []
    for i, h in enumerate(rows, 1):
        t = (h.get("ts") or "")[9:13]
        labels.append(f'"{i} {t[:2]}h{t[2:]} {(h.get("trigger") or "?")[:6]}"')
        pre.append(str(int(h["pre_tokens"])))
        post.append(str(int(h.get("post_tokens") or 0)))
    top = max(int(x) for x in pre)
    return "\n".join(['xychart-beta',
                      '    title "Compactions in this session (bar before, line after)"',
                      f'    x-axis [{", ".join(labels)}]',
                      f'    y-axis "Tokens" 0 --> {int(top * 1.1) + 1}',
                      f'    bar [{", ".join(pre)}]',
                      f'    line [{", ".join(post)}]'])


def render(record: dict, history: list[dict]) -> str:
    pre, post = record.get("pre_tokens"), record.get("post_tokens")
    ratio = f"{(1 - int(post) / int(pre)) * 100:.0f} %" if pre and post is not None else "?"
    dur = record.get("duration_ms")
    fallback = record.get("fallback") or {}
    when = record.get("ts") or stamp()
    graphs: list[tuple[str, str]] = [("How the compaction travelled", _sequence(record))]
    pie = _pie(record)
    if pie:
        graphs.append(("What was kept", pie))
    chart = _history_chart(history)
    if chart:
        graphs.append(("Session history", chart))

    out = [f"# Compaction report — {when}", "",
           "| Field | Value |", "|---|---|",
           f"| Session | `{record.get('session_id') or '?'}` |",
           f"| Project | `{record.get('project') or '?'}` |",
           f"| Machine | {record.get('os') or '?'} |",
           f"| Remote Control connected | {'yes' if record.get('remote_control') else 'no / unknown'} |",
           f"| Trigger | {record.get('trigger') or '?'}"
           + (" (forced through `/autocompact`, remote-compact fallback)" if fallback else "") + " |",
           f"| Focus instructions | {(record.get('custom_instructions') or fallback.get('focus') or '—')} |",
           f"| Tokens before → after | {human_tokens(pre)} → {human_tokens(post)} (freed {ratio}) |",
           f"| Duration | {f'{dur / 1000:.1f} s' if dur else '?'} |",
           f"| Compactions in this session | {len(history)} |", ""]
    if fallback and fallback.get("restore", True):
        out += [f"> **Restore your window:** send `/autocompact {fallback.get('previous_window')}` from the phone "
                "or the terminal. `/autocompact` saved 100k for this model in your user settings.", ""]
    for n, (title, body) in enumerate(graphs, 1):
        out += [f"## G{n}. {title}", "", "```mermaid", body, "```", "", f"*Graph G{n}.*", ""]
    summary = (record.get("compact_summary") or "").strip()
    if summary:
        if len(summary) > MAX_SUMMARY_CHARS:
            summary = summary[:MAX_SUMMARY_CHARS] + "\n… (truncated)"
        out += ["## Summary Claude kept", "", "<details><summary>Show the compact summary</summary>", "",
                "````text", summary.replace("````", "``` `"), "````", "", "</details>", ""]
    out += ["---", f"*Generated by the remote-compact plugin on {datetime.now():%Y-%m-%d %H:%M:%S}.*", ""]
    return "\n".join(out)


def write(project: Path, record: dict, history: list[dict]) -> Path:
    migrate_reports(project)
    folder = project / REPORTS_DIRNAME
    folder.mkdir(parents=True, exist_ok=True)
    path = free_report_path(folder, f"{record.get('ts') or stamp()}-compact-report.md")
    path.write_text(render(record, history), encoding="utf-8")
    return path
