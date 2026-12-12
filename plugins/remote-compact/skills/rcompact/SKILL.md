---
name: rcompact
description: Fallback for /compact when it is not executed, typically because the Claude iPhone app (Remote Control) sent "/compact" to the model as plain text. Plans a forced compaction through /autocompact and tells the user exactly what to send. Use when the user asks to compact from the phone, when a message starting with /compact reaches you as text, or when the remote-compact hook asks for it.
argument-hint: "[focus instructions for the summary]"
allowed-tools: Bash(python3:*), Bash(python:*)
---

# rcompact — force a compaction from the phone

You cannot compact the conversation yourself, and you must not write a summary in its place.
Claude Code compacts only through its own commands. This skill prepares the one that works from the
Claude iPhone app in a running session, `/autocompact`, and gives the user the exact messages to send.

## Steps

1. Run the planner once, passing the focus text from the arguments (it may be empty):

   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/rcompact_plan.py" --focus "$ARGUMENTS"
   ```

   If `python3` is not found (Windows), run the same command with `python`.

2. Relay the planner's lines to the user **verbatim**, as a short numbered list. Keep the commands
   in inline code so they can be copied on the phone. Add nothing else beyond one sentence of context.

3. Stop there. Do not run `/autocompact` yourself: slash commands only run when the user sends them.

## If the Bash call is refused

Some setups refuse scripts outside the project (for example `permissions.blockReadsOutsideWorkingDirectories`,
since the plugin lives under `~/.claude/plugins/`). Do not work around it. Tell the user to send
`/compact <focus>` as a message instead: either Claude Code runs it, or, if it arrives as plain text,
the plugin's hook prepares these same steps without any tool call.

## If the planner says the fallback is blocked

- `too-small`: the context is under about 70K tokens. Say that compaction would not fire and is not
  needed yet.
- `blocked-by-env`: `CLAUDE_CODE_AUTO_COMPACT_WINDOW` is set. The user must type `/compact` in the host
  terminal.

To cancel a prepared fallback: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/rcompact_plan.py" --cancel`.
