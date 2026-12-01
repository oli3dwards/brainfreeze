---
name: find
description: Search the user's whole vault (their own notes and brainfreeze notes) and answer with cited note paths. Use when the user asks how they did something before, what was decided, or where a note is.
argument-hint: <what to look for>
allowed-tools: Bash(brainfreeze:*)
---

Run `brainfreeze find "$ARGUMENTS"`.

If `brainfreeze` is not found on PATH, use "${XDG_STATE_HOME:-$HOME/.local/state}/brainfreeze/bin/brainfreeze" in its place.

The output is a ranked list of vault-relative paths with snippets. The vault path is in
`~/.config/brainfreeze/config.json`. Open at most three of the most promising notes, then answer
concisely and cite the note paths you used. If there are no matches, say so and suggest a
different wording.
