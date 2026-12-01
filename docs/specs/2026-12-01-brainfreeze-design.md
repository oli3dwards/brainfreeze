---
status: implemented (v0.1.0)
date: 2026-12-01
author: Oli Edwards (with Claude)
---

# brainfreeze — design

> Freeze your session's brain, `/clear`, and thaw it in a fresh one.

## 1. Intent

Long Claude Code sessions get expensive and the model gets worse as the context fills.
brainfreeze makes it cheap to stop, `/clear`, and carry on in a fresh session that already
knows where you were, so nobody needs to keep a 400k-token conversation alive.

The second purpose is a connected second brain: each project's state and history live as
plain notes in the user's own Obsidian vault, linked to their other notes and searchable
from any session.

**First users:** engineers on the author's team who raised the long-context cost and
quality problem. Each has their own personal Obsidian vault.
**Then:** anyone using Claude Code with an Obsidian (or any Markdown) vault, via a public
GitHub repo.

**Evidence behind it** (the author's machine, last 11 sessions, from transcript usage fields):
sessions *start* at 70k–170k tokens (tools, plugins, skill lists, CLAUDE.md) and several
peak at 380k–480k. `/clear` resets to the starting level, not zero, so brainfreeze itself
must add very little, and the report (§6.9) must make that baseline visible.

## 2. User stories

1. **Freeze and clear mid-task.** An engineer is two hours into a feature. A nudge says the
   session has grown by 100k tokens. They run `/brainfreeze:freeze`, types `/clear`, then
   "carry on". The fresh session states the goal, the next step and the traps without
   opening any files.
2. **Parallel lanes.** An engineer has two worktrees of one repo open on different branches. Each
   freezes and thaws its own lane; neither is handed the other's next step.
3. **Return after a fortnight.** An engineer opens Claude Code in a repo they have not touched for two
   weeks. The session starts with that branch's state (≈1.5k tokens) and they are working in
   one prompt.
4. **Forgot to freeze.** An engineer closes the terminal mid-task. Next session opens with a
   two-line notice: the last session ended with unfrozen work, here is its breadcrumb
   (branch, changed files, last reply excerpt). Nothing is silently lost.
5. **Look something up.** An engineer asks how they handled auth in another project.
   `/brainfreeze:find auth` searches their whole vault (their own notes included) and the answer
   cites note paths.
6. **See it connected.** In Obsidian, each project is a hub note with its lanes and dated
   logs linked to it, plus links out to the user's own notes, so the graph view shows the work.
7. **Measure it.** `/brainfreeze:report` shows starting and peak tokens per session over the
   last N days, so users can compare before and after.

## 3. Goals, non-goals, anti-goals

**Goals**
- One command to freeze; the user then types `/clear` (Claude Code offers no programmatic clear).
- Small, bounded start-up load (target ≤ 6,000 characters ≈ 1,500 tokens).
- A nudge at the right moment to freeze and clear.
- Fits an existing vault: one self-contained folder; reads the whole vault, writes only there.
- Install in two commands from GitHub; macOS and Linux; Python 3.9+ standard library only.

**Non-goals (v1)**
- Shared or team vaults; git sync of the vault.
- Meeting capture, org activity feeds, knowledge-graph curation, retros, link health.
- Background or automatic summarisation by a model; an MCP server.
- Native Windows (WSL should work but is not tested).
- Automatic Codex capture (Codex is a documented opt-in, §6.10).

**Anti-goals** (failure even if it "works")
- brainfreeze itself costs noticeable tokens: big injections, a subagent per freeze, chatty nudges.
- Work silently lost (unfrozen work with no breadcrumb, failed writes with no notice).
- Writes outside its folder, edits to the user's own notes, or edits to `settings.json` /
  Codex config without the user doing it.
- Secrets, source code or pasted documents copied into the vault. (Describing the work,
  including client and project names, in the user's own private vault is expected; the
  public repo must contain none of the author's.)
- Slower session start (hooks must stay well under a second and fail silently).

## 4. Constraints (verified 2026-12-01 against code.claude.com docs)

- Plugins ship `hooks/hooks.json` (scripts via `${CLAUDE_PLUGIN_ROOT}`), `skills/<name>/SKILL.md`
  and `agents/*.md`. Skills are namespaced: `/brainfreeze:freeze`.
- `/resume` is built in; `/checkpoint` is an alias of `/rewind`. Use namespaced names only.
- Per-user settings: `userConfig` in `plugin.json` (types include `directory`). Hooks read
  them as `CLAUDE_PLUGIN_OPTION_<KEY>`; skills as `${user_config.KEY}`. Plugin state belongs
  in `${CLAUDE_PLUGIN_DATA}`, never under the plugin root.
- Hooks: `additionalContext` reaches the model on SessionStart, UserPromptSubmit, PostToolUse
  and Stop; capped at 10,000 characters. `systemMessage` is user-facing. SessionStart fires
  with `source` = `startup | resume | clear | compact | fork`. SessionEnd fires on `/clear`.
- No hook input carries context-window usage or window size. The statusline input does
  (`context_window.used_percentage`, `context_window_size`, `current_usage`). A plugin cannot
  ship a statusline; the user adds it to their own settings.
- Transcript JSONL lines carry per-request `message.usage`
  (`input_tokens + cache_read_input_tokens + cache_creation_input_tokens` = context size).
  The format is undocumented: parse defensively and degrade quietly.
- Nothing can run `/clear` for the user.

## 5. Approaches considered

| | Who writes the checkpoint | Cost per freeze | Quality | Verdict |
|---|---|---|---|---|
| **A. Live session writes it** | The current assistant, which already holds the context, writes state + handover in one reply via `/brainfreeze:freeze`. Hooks only leave model-free breadcrumbs as a safety net. | ~1k output tokens, ~15 s | High: it knows what failed and why | **Picked** |
| B. Background summariser | Hooks capture everything; a subagent later re-reads transcripts | Tens of thousands of tokens per pass | Variable; left ~80 sessions undistilled in the author's earlier setup | Rejected: costs the tokens we are trying to save |
| C. Hooks only | Final-reply excerpts + git status, no model | Free | Thin; never records "do not redo" | Rejected as the main path (it produced 4,160 files in one project); kept only as the breadcrumb safety net |

Packaging alternatives considered: a standalone CLI that rewrites `settings.json` / Codex
config (rejected: fragile, and users already have unrelated hooks there) and an MCP server
(rejected: tool schemas cost tokens every session and it cannot hook the clear lifecycle).
**Chosen:** a Claude Code plugin served from its GitHub repo, which doubles as its own
marketplace.

## 6. Design

### 6.1 Install and setup
```
/plugin marketplace add <owner>/brainfreeze
/plugin install brainfreeze@brainfreeze
```
`userConfig`: `vault_path` (directory, required), `folder` (string, default `brainfreeze`),
`nudge_growth_tokens` (number, default 100000), `nudge_percent` (number, default 50),
`inject_max_chars` (number, default 6000), `breadcrumb_excerpt` (boolean, default true).

`/brainfreeze:setup` (run once, idempotent): checks the vault path exists, creates the
folder and its `README.md`, and **prints** (never writes) the statusline snippet and the
optional Codex snippet for the user to paste. If `vault_path` is unset, hooks no-op and
SessionStart adds a single line telling the user to configure the plugin.

### 6.2 Vault layout (all inside `<vault>/<folder>/`)
```
README.md                              what this folder is; written by brainfreeze
NOW.md                                 optional, user-written, ≤ 600 chars injected
projects/<key>/<key>.md                project hub
projects/<key>/lanes/<lane>.md         current state of one lane (overwritten on each freeze)
projects/<key>/log/YYYY-MM-DD.md       append-only dated entries (freezes + breadcrumbs)
```
- **Hub** (`<key>.md`): project goal line, an auto-maintained lanes table (lane, last
  frozen, one-line next step, link to the lane note), a `## Related` section, and a
  `## My notes` section that brainfreeze never touches (the user's place to write).
- **Lane note**: the frozen state for one branch (§6.4). Overwritten on each freeze.
- Notes are named after the project and lane (never `STATE.md`) so wikilinks and the graph
  stay unambiguous. Every lane note and log entry links back to `[[<key>]]`.
  Frontmatter tags: `brainfreeze/project`, `brainfreeze/lane`, `brainfreeze/log`.
- brainfreeze never writes anywhere else in the vault.

### 6.3 Project key and lane
- **Project key.** Git repo → basename of the **main** checkout (via
  `git rev-parse --git-common-dir`), so subfolders and linked worktrees share one project.
  Not a git repo → `_general` (prevents junk projects such as `Downloads`, `tmp`).
  Override: a `.brainfreeze` file in the repo root containing a key.
  Same basename, different repo: the hub's frontmatter records `repo_path` and `remote`; on
  mismatch the injection says so instead of mixing them (builder picks the suffix rule).
- **Lane.** The current branch name, made filename-safe. Detached HEAD → the worktree folder
  name. Non-git → `main`. Two sessions on the same branch share a lane (last freeze wins,
  and the log keeps both entries).

### 6.4 `/brainfreeze:freeze` (the core loop)
The skill tells the current assistant to write, in one reply, Markdown with fixed sections
and hard limits, and pipe it to the bundled `brainfreeze freeze` script.

Lane note (overwritten, ≤ 300 words): **Goal · Where we are · Next step** (exact enough to
act on) · **Traps** (what wastes the first hour) · **Do not redo** (rejected approaches,
one-line reason each) · **Done when** · **Links** · footer with date, branch, commit,
checkout path.

Log entry (appended): changed / decided / failed / next, terse.

**Links** come from two places, both free of extra tool calls:
1. The assistant lists `[[wikilinks]]` to vault notes it already knows from this session
   (files it read, `find` results, notes the user named).
2. The script adds up to five suggestions to the hub's `## Related` section by matching
   existing note titles in the vault against the frozen text. These are clearly marked as
   suggestions, kept only in the hub, never inside the user's own notes.

`brainfreeze freeze` resolves key and lane, writes atomically, updates the hub's lanes table
and Related section, appends the log entry, strips fenced code and obvious secrets, and
refuses (with a clear message) if the lane note exceeds the cap. It prints one confirmation
line ending "now type /clear". Budget: ≈1,000 output tokens.

### 6.5 Thaw (session start)
SessionStart hook (`startup | resume | clear | compact`; skipped for subagents and SDK
sessions) injects, within `inject_max_chars`:
1. `NOW.md` (if present, capped).
2. The current lane note.
3. Other active lanes of this project: one line each (lane, age, next step), at most five.
4. If this lane has a breadcrumb newer than its lane note: a two-line notice plus the
   latest breadcrumb.
5. One line: `brainfreeze: <key>/<lane> · frozen <age> ago · /brainfreeze:find to search the vault`.

No raw reply history. Target ≤ 1,500 tokens; hard ceiling is the 10,000-character hook cap.
`/brainfreeze:thaw` prints the same block on demand (for sessions started before setup, or
after switching branch mid-session).

### 6.6 Safety net (no model)
SessionEnd and PreCompact hooks append a breadcrumb to today's log when the session did
**real work since its last freeze** (used Edit/Write/Bash after the last freeze, or ≥ 8
assistant turns since then). The breadcrumb records time, session id, lane, branch, commit,
count of changed files, last reply excerpt (≤ 600 chars, code and secrets stripped; omitted
when `breadcrumb_excerpt` is false) and transcript path. Breadcrumbs are matched to lanes, so
a parallel session never shows up as "your last session ended unfrozen". Trivial sessions
write nothing. No per-turn capture.

### 6.7 Nudge
- **Measure:** `brainfreeze statusline` (user adds it, or wraps an existing statusline via
  `--wrap "<cmd>"`) prints a short segment (`🧊 34% +62k`) and records `used_percentage`,
  window size and current tokens in `${CLAUDE_PLUGIN_DATA}`. Without the statusline, fall back
  to the transcript's latest usage and the session's first-turn size.
- **Trigger:** growth since session start ≥ `nudge_growth_tokens`, **or** ≥ `nudge_percent` of
  the window, whichever comes first. Growth matters more than percentage: on a 1M window,
  50% is already far too late.
- **Deliver:** UserPromptSubmit adds one model-visible line ("Context has grown by 104k
  tokens. At the next natural break, suggest `/brainfreeze:freeze` then `/clear`.") once per
  band (first trigger, then +50k steps). Never in subagents. Never repeated within a band.

### 6.8 Find
`/brainfreeze:find <query>`: bundled ranked search over the whole vault (text match + note
type + recency; excludes `.obsidian`, `.git`, attachments), top 8 with snippets; the
assistant opens at most three notes and answers with cited paths.

### 6.9 Report
`/brainfreeze:report [days]`: reads `~/.claude/projects/*/*.jsonl`, prints a short table per
session (project, start tokens, peak tokens, turns, frozen y/n) and totals. ≤ 40 lines.

### 6.10 Codex (opt-in, documented)
The same script runs as a CLI (`brainfreeze thaw`, `brainfreeze freeze`). The README gives an
`AGENTS.md` snippet: run `brainfreeze thaw` at the start, pipe a freeze at the end. No edits
to Codex config.

### 6.11 Code layout and quality
- One Python package (`brainfreeze/`), stdlib only, exposed as `bin/brainfreeze`; hooks are
  thin entry points. No jq, no BSD/GNU-specific shell.
- Tests with `unittest` against synthetic fixtures (no real transcripts, names or clients);
  CI on macOS and Ubuntu, Python 3.9 and latest.
- Every hook exits 0 on any error and logs one line (no payloads) to
  `${CLAUDE_PLUGIN_DATA}/errors.log`, naming the failing step.

## 7. Success measures

| Measure | Target |
|---|---|
| Start-up injection | ≤ 6,000 chars (≈1,500 tokens) by default |
| Freeze | one command, ≈1,000 output tokens, one reply |
| Thaw quality | on 5 real freezes, a fresh session names the correct next step without opening files in ≥ 4/5 |
| Lanes | automated test: two lanes in one repo never receive each other's next step |
| Hook latency | SessionStart median < 300 ms; never blocks on error |
| Containment | automated test: zero writes outside `<vault>/<folder>/`; `## My notes` survives every freeze |
| Silent loss | every session with unfrozen work leaves a breadcrumb |
| Adoption proof | `/brainfreeze:report` before/after for the first users after one week |

## 8. Order of work

1. Build brainfreeze in a **fresh repo with clean history** (never derived from the author's
   private vault). Scrub: home paths, emails, org names, client names, plist names.
2. Publish publicly under the author's GitHub account, MIT licence.
3. Separately, later: move the author's earlier private setup onto brainfreeze.

## 9. Left to the builder

Exact skill wording; search ranking weights; statusline segment format; the same-basename
suffix rule; lane filename sanitising; secret-stripping patterns; title-matching rules for
Related suggestions; whether `${CLAUDE_PLUGIN_ROOT}` is substituted inside skill text
(verify, else resolve the script path another way).

## 10. Decided

- Public repo under the author's personal GitHub account, MIT licence, published at v0.1.0.

## 11. Calls made by Claude (check these)

- Commands `/brainfreeze:freeze` (save), `/brainfreeze:thaw` (reload), `/brainfreeze:find`,
  `/brainfreeze:report`, `/brainfreeze:setup`. Name **brainfreeze** chosen by the author.
- State is kept **per branch ("lane")** under one project hub, so parallel worktrees never
  overwrite each other's state.
- Client and project names in the user's own vault are fine; secrets, code and pasted
  documents are stripped or never written. The breadcrumb excerpt can be switched off.
- Links: the assistant adds only links it already knows, and the script suggests up to
  five related notes in the hub. No extra searches on freeze.
- The hub has a `## My notes` section that brainfreeze never overwrites.
- Breadcrumb trigger is "real work since the last freeze", not "since session start".
- Default vault folder `brainfreeze/`; non-git work goes to `_general`.
- Nudge defaults: +100k tokens growth or 50% of window.
- Python stdlib only; macOS + Linux; MIT licence.

## 12. As built (v0.1.0): where the code differs from this design

Decided during the build and two independent reviews. The README describes the shipped behaviour.

- **No plugin `userConfig`.** Settings live in `~/.config/brainfreeze/config.json` (written by
  `/brainfreeze:setup`), with `BRAINFREEZE_<KEY>` env overrides. The statusline and the commands skills
  run do not receive plugin environment variables, so one file is the only source every entry point sees.
- **State is in `$XDG_STATE_HOME/brainfreeze`** (default `~/.local/state/brainfreeze`), not
  `${CLAUDE_PLUGIN_DATA}`, for the same reason. Session start keeps a stable launcher at
  `<state>/bin/brainfreeze` for the statusline and Codex. Skills call `brainfreeze` (the plugin's
  `bin/` is on PATH in Claude Code) and fall back to the launcher.
- **Same-name repos get their own key** (`<name>-<6-char hash>`) instead of a warning, so neither can
  overwrite the other. A hub whose recorded repo no longer exists is treated as moved and reused.
- **The nudge never guesses the window from the model id.** The percentage trigger is used only when the
  statusline has reported the real window; otherwise growth since session start is the only trigger.
  Growth and percentage bands are tracked separately.
- **Headless sessions are skipped** (`CLAUDE_CODE_ENTRYPOINT` of `sdk-cli`, `sdk-ts` or `sdk-py`) unless
  `BRAINFREEZE_HEADLESS=1`.
- **A freeze only counts once its tool result reports success**, so a refused freeze still leaves a
  breadcrumb. brainfreeze's own read-only commands are not "work"; subagent calls are.
- **Lane links use the path form** `[[<folder>/projects/<key>/lanes/<lane>|<lane>]]`, and the hub lists
  lanes as bullets (a `|` inside a link breaks Markdown tables).
- **The hub keeps the user's section** under any heading after `## Related`, matches `My notes`
  case-insensitively, and backs up a hub it cannot recognise before rewriting it.
