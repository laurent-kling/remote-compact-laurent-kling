# remote-compact

[![tests](https://github.com/laurent-kling/remote-compact-laurent-kling/actions/workflows/tests.yml/badge.svg)](https://github.com/laurent-kling/remote-compact-laurent-kling/actions/workflows/tests.yml)

Run `/compact` from the **Claude iPhone app** on a Claude Code session that runs on your **Windows PC**, Mac or Linux machine, and keep a written record of every compaction.

- **Marketplace:** `laurent-kling`
- **Plugin:** `remote-compact@laurent-kling`
- **Author:** Laurent Kling
- **License:** MIT

## What it does

1. **It writes one report per compaction**, whether the compaction is manual or automatic and whether it came from the phone or the terminal. Reports go to `reports-compact/<yyyymmdd-hhmmss>-compact-report.md` in your project and render in Typora and on GitHub. Versions up to 1.0.1 used `compact-reports/`. Their reports are moved to the new folder automatically (see [Report folder migration](#report-folder-migration)). Each report contains:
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
    H->>C: write reports-compact/...-compact-report.md
    C-->>U: compacted
```

## Requirements

- **Claude Code**, signed in with a claude.ai plan (Pro, Max, Ultra, Team or Enterprise). Remote Control does not work with an API key, Bedrock or Vertex.
- **Python 3.8 or later.** The plugin uses only the standard library. The hooks try `python3`, then `python`.
- **On Windows, a shell for the hooks: PowerShell 7 or Git for Windows.**
  - Without Git for Windows, Claude Code runs hook commands in PowerShell. The `python3 … || python …` fallback in the hook commands needs **PowerShell 7** (`pwsh`), because Windows PowerShell 5.1 has no `||` operator.
  - With Git for Windows installed, the hooks run in Git Bash instead.
- **The Claude app** on the iPhone, signed in to the same account.

## Install on a Windows PC

The install has to be done **at the PC**. `/plugin` only runs in the local terminal, not from the Claude app through Remote Control. You don't need to quit the session you are in.

1. **Check the prerequisites in PowerShell:**

   ```powershell
   python --version
   where.exe pwsh
   where.exe bash
   ```

   You need:
   - `python` printing 3.8 or later
   - at least one of `pwsh` or `bash` found
2. **Fix what is missing:**
   - **Python:** run `winget install Python.Python.3.13`, or use the installer from <https://www.python.org/downloads/windows/> and tick **Add python.exe to PATH**. If `python` opens the Microsoft Store, turn off the *App execution aliases* for `python.exe` and `python3.exe` under **Settings → Apps → Advanced app settings → App execution aliases**.
   - **A hook shell:** run `winget install Microsoft.PowerShell` for PowerShell 7, or install Git for Windows from <https://git-scm.com/download/win>.
3. **In your Claude Code session on the PC**, type:

   ```text
   ! python --version
   /plugin marketplace add laurent-kling/remote-compact-laurent-kling
   /plugin install remote-compact@laurent-kling
   /reload-plugins
   ```

   - The install should answer `✓ Installed remote-compact. Plugin is now active.`
   - `/reload-plugins` applies the plugin to the running session without a restart.
   - The plugin is installed at user scope, so it applies to every project of your Windows account. Add `--scope project` to the install command to limit it to one project.
4. **Send `/compact` from the iPhone.** A `reports-compact\` folder with a new report appears in the project (see [Use it from the iPhone](#use-it-from-the-iphone)).

From a terminal outside Claude Code, the same install is `claude plugin marketplace add laurent-kling/remote-compact-laurent-kling` followed by `claude plugin install remote-compact@laurent-kling`. A session that is already open picks it up on `/reload-plugins`.

**On WSL, macOS or Linux**, follow step 3 only. `python3` and a POSIX shell are usually there already.

To update or remove the plugin, inside Claude Code at the PC:

```text
/plugin marketplace update laurent-kling
/reload-plugins
/plugin uninstall remote-compact@laurent-kling
```

## Use it from the iPhone

1. **On the PC**, open a terminal in your project and run `claude rc`, or type `/remote-control` inside a running session. Scan the QR code with the iPhone.
2. **In the Claude app**, open **Code**, pick the session, and send `/compact` or `/compact <what the summary must keep>`.
3. **Check the result.** After a few seconds a new report is in `reports-compact/` in the project. You can send "show me the latest compact report" to read it on the phone.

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
| `reports-compact/<ts>-compact-report.md` | one report per compaction |
| `.claude/remote-compact/events.jsonl` | an event log used for the history chart |
| `.claude/remote-compact/pending.json` | a prepared fallback; deleted after use, or after 2 hours |
| `.claude/remote-compact/restore.json` | a pending restore reminder; deleted once shown, or after 7 days |
| `.claude/remote-compact/errors.log` | written only if a hook fails |

The `.claude/remote-compact/` folder is created only when there is something to write. Every hook exits 0, so a fault never blocks a prompt or a compaction.

### Report folder migration

From version 1.0.2, reports go to `reports-compact/` instead of `compact-reports/`. The plugin moves the old reports over by itself, at the start of each session and before writing each new report:

- **Only the reports move**, that is files named `*-compact-report.md`. Any other file you put in `compact-reports/` stays there, and so does the folder.
- **In the simple case the folder is renamed in one step:** `reports-compact/` does not exist yet, and the old folder holds only reports.
- **Otherwise the reports move one by one.**
  - A report never overwrites one already in `reports-compact/`; it takes the next free name, `<ts>-2-compact-report.md` and so on.
  - The old folder is deleted once it is empty. System files such as `.DS_Store` or `Thumbs.db` don't count.
- **A file that can't be moved stays and is tried again next time,** for example a report open in Typora on Windows.
- **Nothing is deleted except the empty old folder,** and the migration never stops a session or a compaction.

## Status and limits

- **macOS:** tested end to end with Claude Code 2.1.346, including a `/compact` sent from the iPhone through Remote Control (236K → 23K tokens, report written).
- **Windows:** tested end to end on a real PC.
  - **Setup:** PowerShell 7, no Git for Windows.
  - **Install:** done in a running session with `/plugin install` and `/reload-plugins`, without a restart.
  - **Result:** `/compact` sent from the iPhone compacted the session, and the report was written to `compact-reports\`, the folder name used by 1.0.0 and 1.0.1.
  - **Not tested:** a PC with only Windows PowerShell 5.1 and no Git Bash. The hooks are expected to fail there; see the requirements.
- **Unit tests:** run in GitHub Actions on Windows (Python 3.8 and 3.13), Linux and macOS (Python 3.13).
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

## Changes

See [CHANGELOG.md](CHANGELOG.md) for what changed in each version.

## License

MIT, © 2026 Laurent Kling. See [LICENSE](LICENSE).
