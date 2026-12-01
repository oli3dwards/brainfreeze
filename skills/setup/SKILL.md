---
name: setup
description: Point brainfreeze at the user's Obsidian (or any Markdown) vault. Use once after installing, or to change the vault.
argument-hint: <path to your vault>
disable-model-invocation: true
---

If no vault path was given in `$ARGUMENTS`, ask the user for the full path to their vault and stop.

Otherwise run `brainfreeze setup "$ARGUMENTS"` (keep the quotes: vault paths often contain spaces).
If `brainfreeze` is not found on PATH, use "${XDG_STATE_HOME:-$HOME/.local/state}/brainfreeze/bin/brainfreeze" in its place.

Relay the result. Show the status-bar and Codex snippets exactly as printed and explain that
both are optional and that brainfreeze never edits those files itself. Finish with the daily loop:
`/brainfreeze:freeze`, then `/clear`.
