---
name: report
description: Show how many tokens recent Claude Code sessions started with and peaked at, and how often they were frozen. Use when the user asks about token usage, context size, or whether brainfreeze is helping.
argument-hint: [days]
allowed-tools: Bash(brainfreeze:*)
---

Run `brainfreeze report --days N`, where N is `$ARGUMENTS` if that is a number, otherwise 7.

If `brainfreeze` is not found on PATH, use "${XDG_STATE_HOME:-$HOME/.local/state}/brainfreeze/bin/brainfreeze" in its place.

Show the table as printed, then add one line on what stands out (for example, sessions that start
large because of many plugins or a big CLAUDE.md, or sessions that ran long without a freeze).
