# remote-compact

[![tests](https://github.com/laurent-kling/remote-compact-laurent-kling/actions/workflows/tests.yml/badge.svg)](https://github.com/laurent-kling/remote-compact-laurent-kling/actions/workflows/tests.yml)

Run `/compact` from the **Claude iPhone app** on a Claude Code session that runs on your **Windows PC**, Mac or Linux machine, and keep a written record of every compaction.

- **Marketplace:** `laurent-kling`
- **Plugin:** `remote-compact@laurent-kling`
- **Author:** Laurent Kling
- **License:** MIT

## What it does

1. **It writes one report per compaction**, whether the compaction is manual or automatic and whether it came from the phone or the terminal. Reports go to `compact-reports/<yyyymmdd-hhmmss>-compact-report.md` in your project and render in Typora and on GitHub. Each report contains:
   - the tokens before and after
   - the duration and the trigger
   - whether Remote Control was connected
   - the summary Claude kept
   - three Mermaid diagrams: the path the request took, what was kept, and the session's compaction history
2. **It has a fallback for a `/compact` that arrives as plain text.** Remote Control clients have sometimes sent slash commands to the model as ordinary text, for example behind a `<system-reminder>Message sent at …` prefix ([#68038](https://github.com/anthropics/claude-code/issues/68038)). The plugin's `UserPromptSubmit` hook detects this, and Claude then tells you the official commands to send instead.
3. **It never writes your settings.** Only the commands you send change anything.

```mermaid
sequenceDiagram
    actor U as You (Claude app on iPhone)
    participant R as Anthropic relay (Remote Control)
    participant C as Claude Code on your PC
    participant H as remote-compact hooks
    U->>R: /compact keep the open to-dos
    R->>C: delivered over outbound HTTPS
    C->>H: PreCompact
    C->>C: summarise the conversation
    C->>H: PostCompact
    H->>C: write compact-reports/...-compact-report.md
    C-->>U: compacted
```

## Requirements

- **Claude Code**, signed in with a claude.ai plan (Pro, Max, Team or Enterprise). Remote Control does not work with an API key, Bedrock or Vertex.
- **Python 3.8 or later.** The plugin uses only the standard library. The hooks try `python3`, then `python`.
- **The Claude app** on the iPhone, signed in to the same account.

## Install on a Windows PC

1. **Install Python** using either of these:
   - `winget install Python.Python.3.13` in a terminal
   - the installer from <https://www.python.org/downloads/windows/>, ticking **Add python.exe to PATH**

   If `python` opens the Microsoft Store, turn off the *App execution aliases* for `python.exe` and `python3.exe` under **Settings → Apps → Advanced app settings → App execution aliases**.
2. **Install Git for Windows** (<https://git-scm.com/download/win>). Claude Code on Windows uses its Git Bash to run hook commands.
3. **Open a new terminal and check both tools:**

   ```powershell
   python --version
   claude --version
   ```

4. **Add the marketplace and install the plugin.** This installs it for every project of your Windows user:

   ```powershell
   claude plugin marketplace add laurent-kling/remote-compact-laurent-kling
   claude plugin install remote-compact@laurent-kling
   ```

   Inside a Claude Code session, `/plugin marketplace add laurent-kling/remote-compact-laurent-kling` and `/plugin install remote-compact@laurent-kling` do the same.
5. **Restart Claude Code**, then run `/plugin` to check that `remote-compact` is enabled.

**On WSL, macOS or Linux** the steps are the same, without the first two. `python3` is usually there already.

To update or remove the plugin:

```powershell
claude plugin marketplace update laurent-kling
claude plugin uninstall remote-compact@laurent-kling
```

## Use it from the iPhone

1. **On the PC**, open a terminal in your project and run `claude rc`, or type `/remote-control` inside a running session. Scan the QR code with the iPhone.
2. **In the Claude app**, open **Code**, pick the session, and send `/compact` or `/compact <what the summary must keep>`.
3. **Check the result.** After a few seconds a new report is in `compact-reports/` in the project. You can send "show me the latest compact report" to read it on the phone.

### If `/compact` arrives as plain text

Claude answers with one sentence saying the command was not executed, then lists what to send:

1. `/autocompact 100k`
2. any short message, for example `ok`. Claude Code compacts on this turn and keeps your focus text.
3. `/autocompact <your previous window>`, when the next reply reminds you. `/autocompact` saves its value in your user settings, so this step puts your setting back.

The fallback needs a context of about 70K tokens or more, because 100K is the smallest window Claude Code accepts. Below that, Claude tells you compaction is not needed yet. If the `CLAUDE_CODE_AUTO_COMPACT_WINDOW` environment variable is set, it overrides `/autocompact`, so you must type `/compact` on the PC.

`/remote-compact:rcompact [focus]` prepares the same steps by hand. Remote Control clients may not list it in the `/` picker.

## Files it writes

All files go inside the project where the session runs:

| Path | Content |
|---|---|
| `compact-reports/<ts>-compact-report.md` | one report per compaction |
| `.claude/remote-compact/events.jsonl` | an event log used for the history chart |
| `.claude/remote-compact/pending.json` | a prepared fallback; deleted after use, or after 2 hours |
| `.claude/remote-compact/restore.json` | a pending restore reminder; deleted once shown, or after 7 days |
| `.claude/remote-compact/errors.log` | written only if a hook fails |

The `.claude/remote-compact/` folder is created only when there is something to write. Every hook exits 0, so a fault never blocks a prompt or a compaction.

## Status and limits

- **macOS:** tested end to end with Claude Code 2.1.346, including a `/compact` sent from the iPhone through Remote Control (236K → 23K tokens, report written).
- **Windows and Linux:** the unit tests run in GitHub Actions on Windows (Python 3.8 and 3.13), Linux and macOS (Python 3.13). The plugin has not yet been run with Claude Code on a real Windows PC, so please open an issue if a hook misbehaves there.
- **Remote Control detection** relies on the undocumented `CLAUDE_CODE_BRIDGE_SESSION_ID` environment variable. If it disappears, reports show "no" for Remote Control but everything else works.
- **A compaction is itself a large request.** It uses quota like any long prompt.

## Repository layout

```text
.claude-plugin/marketplace.json        marketplace "laurent-kling"
plugins/remote-compact/
  .claude-plugin/plugin.json           plugin manifest
  hooks/hooks.json                     PreCompact, PostCompact, UserPromptSubmit, SessionStart
  scripts/compact_hook.py              hook dispatcher
  scripts/compact_report.py            Markdown + Mermaid report
  scripts/rcompact_plan.py             fallback planner
  scripts/rc_common.py                 shared helpers
  skills/rcompact/SKILL.md             /remote-compact:rcompact
tests/test_remote_compact.py           unit tests (standard library)
```

Run the tests with `python -m unittest discover tests`. To try a local change without installing, run `claude --plugin-dir plugins/remote-compact`.

## License

MIT, © 2026 Laurent Kling. See [LICENSE](LICENSE).
