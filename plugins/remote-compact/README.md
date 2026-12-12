# remote-compact

Run `/compact` from the **Claude iPhone app** (Remote Control) on a Claude Code session hosted on Windows, macOS or Linux, and keep a written record of every compaction.

- **One report per compaction**, manual or automatic, from the phone or the terminal. It goes to `reports-compact/<yyyymmdd-hhmmss>-compact-report.md` in the project. Reports from 1.0.0 and 1.0.1 in `compact-reports/` are moved there automatically. Each report holds the tokens before and after, the duration, the trigger, the summary Claude kept and three Mermaid diagrams.
- **A fallback when `/compact` arrives as plain text.** The `UserPromptSubmit` hook detects it and Claude lists the official commands to send: `/autocompact 100k`, then any message, then a reminder to restore your previous window.
- **It never writes your settings.**

## Install

Inside Claude Code, at the computer (`/plugin` does not run from the phone):

```text
/plugin marketplace add laurent-kling/remote-compact-laurent-kling
/plugin install remote-compact@laurent-kling
/reload-plugins
```

It needs Python 3.8+ on the host, as `python3` or `python`. On Windows it also needs PowerShell 7 or Git for Windows to run the hook commands. Windows setup, usage from the iPhone, the files it writes and the known limits are in the repository README: <https://github.com/laurent-kling/remote-compact-laurent-kling>.

MIT, © 2026 Laurent Kling.
