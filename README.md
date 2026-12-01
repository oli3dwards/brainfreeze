# 🧊 brainfreeze

**Freeze your session's brain, `/clear`, and thaw it in a fresh one.**

brainfreeze is a Claude Code plugin that saves what a session knows (goal, where you are, the next
step, the traps, what not to redo) into your Obsidian vault in one command. You `/clear`, and the
next session starts with that state already loaded, in about 1,500 tokens instead of a 400k-token
conversation.

## Why

Long Claude Code sessions are expensive, and the model gets worse as the context fills up. Most
people keep sessions alive anyway, because clearing means losing the thread.

On one heavy user's machine, sessions **started** at 70k–170k tokens (tools, plugins, skill lists,
CLAUDE.md) and regularly **peaked at 380k–480k**. Every turn re-sends that context. brainfreeze
makes clearing cheap and safe, so you can do it often:

```
work ──▶ 🧊 nudge: "context has grown by 100k" ──▶ /brainfreeze:freeze ──▶ /clear ──▶ fresh session, already briefed
```

It also turns your vault into a connected record of your work. Each project gets a hub note, each
branch a lane note, and every day a log, all linked into your graph and searchable from any session.

## Install

In Claude Code:

```
/plugin marketplace add oli3dwards/brainfreeze
/plugin install brainfreeze@brainfreeze
/brainfreeze:setup ~/path/to/your/vault
```

Requirements: Claude Code 2.1.333 or later (tested), Python 3.9+ and git on your PATH. macOS and Linux (Windows via WSL should work but is
untested). No other dependencies, no network calls, no model calls in the hooks.

**Recommended: show context usage in your status bar.** `setup` prints the exact line to add to
`~/.claude/settings.json`. It looks like this, and shows something like `🧊 34% +62k`:

```json
"statusLine": { "type": "command", "command": "~/.local/state/brainfreeze/bin/brainfreeze statusline" }
```

Already have a status line? Keep it and append brainfreeze's segment with
`... statusline --wrap '<your current command>'`. brainfreeze never edits your settings itself.

## The daily loop

| You | brainfreeze |
|---|---|
| Work as normal | Watches how much the context has grown since the session started |
| | At +100k tokens (or 50% of the window) it asks Claude to suggest a freeze at the next natural break |
| `/brainfreeze:freeze` | Claude writes the state in one reply (~1k tokens) into your vault |
| `/clear` | |
| "carry on" | The new session starts with that state: goal, next step, traps, what not to redo |

Forgot to freeze and closed the terminal? A session that did real work without freezing leaves a
**breadcrumb** (branch, changed files, last reply excerpt). The next session warns you and shows it.

### Commands

| Command | What it does |
|---|---|
| `/brainfreeze:freeze` | Save this session's state for the current branch. Then type `/clear`. |
| `/brainfreeze:thaw` | Reload the state on demand (e.g. after switching branch mid-session). |
| `/brainfreeze:find <query>` | Ranked search over your whole vault; Claude answers with cited note paths. |
| `/brainfreeze:report [days]` | Start and peak tokens per recent session, and how often you froze. Use it for before/after. |
| `/brainfreeze:setup <vault>` | Point brainfreeze at your vault. |

## What it writes to your vault

Only inside one folder (default `brainfreeze/`). It never touches your own notes.

```
<vault>/brainfreeze/
  README.md
  NOW.md                               optional, yours: current priorities, shown at every start
  projects/<project>/<project>.md      project hub: lanes, related notes, and your "My notes" section
  projects/<project>/lanes/<branch>.md frozen state of one branch (overwritten on each freeze)
  projects/<project>/log/<date>.md     append-only log of freezes and breadcrumbs
```

- **Projects** are git repos, named after the main checkout (subfolders and worktrees share one).
  Work outside a git repo goes to `_general`. Put a `.brainfreeze` file containing a name in a repo
  root to override.
- **Lanes** are branches. Two worktrees on different branches never overwrite each other's state.
- **Connected:** lane notes and logs link to the project hub; Claude adds `[[links]]` to notes it
  already knows are relevant, and the hub suggests up to five related notes from your vault by title.
- **My notes:** anything you write under `## My notes` in a hub survives every freeze.

## What gets loaded at session start

About 1,500 tokens at most by default: your `NOW.md` (capped), this branch's lane note, one line per
other active lane, any unfrozen-work warning, and a footer. Nothing else: no transcript history,
no raw replies.

## Configuration

`~/.config/brainfreeze/config.json` (written by `setup`). Every key can also be set with an
environment variable `BRAINFREEZE_<KEY>`.

| Key | Default | Meaning |
|---|---|---|
| `vault_path` | (none) | Your vault folder |
| `folder` | `brainfreeze` | Folder inside the vault that brainfreeze owns |
| `nudge_growth_tokens` | `100000` | Nudge when the context has grown this much since the session started |
| `nudge_percent` | `50` | ...or when this share of the window is used, whichever is first |
| `inject_max_chars` | `6000` | Hard cap on what is loaded at session start |
| `breadcrumb_excerpt` | `true` | Include a short excerpt of the last reply in breadcrumbs |
| `nudge_command` | `/brainfreeze:freeze` | The save command the nudge suggests (if you use your own) |

## Headless runs

`claude -p` and Agent SDK sessions are automation, so brainfreeze stays out of them by default (no
thaw, no nudge, no breadcrumbs). Set `BRAINFREEZE_HEADLESS=1` to opt in.

## Codex

The same CLI works from Codex. `setup` prints an `AGENTS.md` snippet telling Codex to run
`brainfreeze thaw` at the start of a task and pipe a note into `brainfreeze freeze` at the end, so
both tools share one state per branch.

## Privacy

- Everything stays on your machine, in your vault. No network calls.
- Fenced code blocks, `<private>` blocks and common secret formats (API keys, tokens, private keys)
  are stripped before anything is written.
- Breadcrumb excerpts can be switched off with `breadcrumb_excerpt: false`.
- The project name is the repo folder name. If that is sensitive, use a `.brainfreeze` override.

## Uninstall

`/plugin uninstall brainfreeze@brainfreeze`, then optionally delete `~/.config/brainfreeze`,
`~/.local/state/brainfreeze` and the `brainfreeze/` folder in your vault.

## Development

```
python3 -m unittest discover -s tests -t .
```

Standard library only. See `docs/specs` for the design and `docs/plans` for the build plan.

## Licence

MIT © 2026 Oli Edwards
