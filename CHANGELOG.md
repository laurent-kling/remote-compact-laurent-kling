# Changelog

All notable changes to `remote-compact@laurent-kling` are listed here, newest first.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).
Each released version has a git tag `remote-compact--v<version>`.

## [1.0.2] — 2026-12-12

### Changed
- **Reports now go to `reports-compact/`** instead of `compact-reports/` in the project folder.

### Added
- **Automatic migration of reports from the old folder.** It runs at the start of each session and before each new report is written.
  - Only `*-compact-report.md` files move. Any other file stays in `compact-reports/`, and so does the folder.
  - If `reports-compact/` does not exist yet and the old folder holds only reports, the folder is renamed in one step.
  - Otherwise reports move one by one. A report never overwrites an existing one; it takes the next free name (`<ts>-2-compact-report.md`, …).
  - The old folder is removed once only system files (`.DS_Store`, `Thumbs.db`, `desktop.ini`) are left.
  - A file that cannot be moved, for example one open in another program on Windows, stays and is retried next time.
  - The migration never stops a session or a compaction.
- **A report moved while its token figures were still pending is completed in its new place.**
- **Four tests for the migration**, for 22 in all.
- **This `CHANGELOG.md`**, linked from the README.

### Upgrade
- At the computer, in Claude Code: `/plugin marketplace update laurent-kling`, then `/reload-plugins`. Existing reports move to `reports-compact/` at the next session start or the next compaction.

## [1.0.1] — 2026-12-12

### Changed
- **README: install at the computer.** `/plugin` does not run from the Claude app through Remote Control. The README now gives the in-session steps (`/plugin marketplace add`, `/plugin install`, then `/reload-plugins`) instead of restarting Claude Code.
- **README: Windows requirements.** Windows needs PowerShell 7 or Git for Windows to run the hook commands. Windows PowerShell 5.1 has no `||` operator.
- **README: Windows tested end to end.** The test PC had PowerShell 7 and no Git Bash. `/compact` sent from the iPhone compacted the session, and a report was written.

No code change.

## [1.0.0] — 2026-12-12

### Added
- **The first release:**
  - one Markdown + Mermaid report per compaction, manual or automatic
  - a fallback, with the `/autocompact` steps, when `/compact` sent from the Claude iPhone app arrives as plain text
  - the `/remote-compact:rcompact` skill
- **Platforms:** Windows, macOS and Linux, with Python 3.8+ and the standard library only.
- **Unit tests, run in GitHub Actions** on Windows (Python 3.8 and 3.13), macOS and Ubuntu (Python 3.13).

[1.0.2]: https://github.com/laurent-kling/remote-compact-laurent-kling/compare/remote-compact--v1.0.1...remote-compact--v1.0.2
[1.0.1]: https://github.com/laurent-kling/remote-compact-laurent-kling/releases/tag/remote-compact--v1.0.1
[1.0.0]: https://github.com/laurent-kling/remote-compact-laurent-kling/commit/51a4d79
