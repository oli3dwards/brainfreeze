---
name: freeze
description: Save this session's working state to the user's vault so they can /clear and carry on in a fresh, small context. Use when the user says freeze, save state, checkpoint, hand over, "before I clear", or when brainfreeze says context has grown.
allowed-tools: Bash(brainfreeze:*)
---

Freeze the current work in ONE Bash call, then stop. Do not restate the note in chat.

Write from what you already know in this session. Do not open files or search to prepare it.
Be concrete and terse: a competent stranger who knows the codebase but nothing about today must
be able to continue from it. Lane note limit: 300 words (everything above `## Log`).
No fenced code blocks inside the note (they are stripped); put commands in inline backticks.

Run exactly this, filling in the sections (keep every heading):

```bash
brainfreeze freeze <<'BRAINFREEZE'
## Goal
<one or two lines: what this piece of work is for>

## Where we are
<current state in a few bullets: what works, what is half done, uncommitted changes>

## Next step
<the single next action, exact enough to run or decide without reading anything else first>

## Traps
<what would silently waste the first hour: stale servers or caches to restart, things that look broken but are not, work that looks undone but is done. "None" if none>

## Do not redo
<approaches tried and rejected this session, one line each with the reason. "None" if none>

## Done when
<the observable condition that ends this task>

## Links
<[[wikilinks]] to vault notes you already know are relevant; skip if none>

## Log
- changed: <terse>
- decided: <terse>
- failed: <terse>
- next: <terse>
BRAINFREEZE
```

If `brainfreeze` is not found, use "${XDG_STATE_HOME:-$HOME/.local/state}/brainfreeze/bin/brainfreeze" instead.

If the command says it is not set up, tell the user to run `/brainfreeze:setup <path to their vault>`.
If it says the note is too long, cut it and run it again.

When it succeeds, reply with one line only: `Frozen. Type /clear to continue fresh.`
