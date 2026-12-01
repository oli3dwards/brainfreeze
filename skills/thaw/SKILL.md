---
name: thaw
description: Reload this branch's frozen brainfreeze state into the conversation. Use when the session started before brainfreeze was set up, after switching branch, or when the user asks where they left off.
allowed-tools: Bash(brainfreeze:*)
---

Run `brainfreeze thaw`.

If `brainfreeze` is not found on PATH, use "${XDG_STATE_HOME:-$HOME/.local/state}/brainfreeze/bin/brainfreeze" in its place.

Then tell the user in at most three lines: where things stand, the next step, and any trap or
unfrozen-work warning. Then wait.
