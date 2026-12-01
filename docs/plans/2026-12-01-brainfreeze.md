# brainfreeze Implementation Plan

> Historical build plan for v0.1.0. Where the shipped code differs, see §12 "As built" in the design doc.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Claude Code plugin that freezes a session's working state into the user's Obsidian vault, so they can `/clear` often and thaw into a fresh, small context.

**Architecture:** One stdlib-only Python package behind a single CLI (`bin/brainfreeze`). Hooks and skills are thin callers of that CLI. All vault writes go through one module that enforces containment, atomic writes and sanitising.

**Tech Stack:** Python 3.9+ standard library, `unittest`, Claude Code plugin format (`.claude-plugin/plugin.json`, `hooks/hooks.json`, `skills/*/SKILL.md`), GitHub Actions.

**Spec:** `docs/specs/2026-12-01-brainfreeze-design.md`

## Global Constraints

- Python 3.9+ standard library only; no jq; no BSD/GNU-specific shell. Test on `/usr/bin/python3` (3.9.6) and current Python.
- macOS and Linux. All paths via `pathlib`; vault paths may contain spaces and unicode.
- brainfreeze writes only inside `<vault>/<folder>/` (default folder `brainfreeze`) and its own data dir. Never edits `settings.json`, Codex config or the user's own notes.
- Every hook exits 0 on any error, prints nothing harmful, and logs one line (no payload) naming the failing step to `<data>/errors.log`.
- Hooks no-op for subagents (`agent_id`/`agent_type` in payload) and SDK sessions (transcript `entrypoint == "sdk-cli"`).
- Start-up injection ≤ `inject_max_chars` (default 6000). Lane note ≤ 300 words. Breadcrumb excerpt ≤ 600 chars.
- Nudge defaults: growth ≥ 100000 tokens or ≥ 50% of window; re-nudge every further 50000 tokens.
- Commands: `/brainfreeze:freeze`, `/brainfreeze:thaw`, `/brainfreeze:find`, `/brainfreeze:report`, `/brainfreeze:setup`.
- Synthetic fixtures only. No real transcripts, names, emails, clients or home paths in the repo.
- MIT licence, copyright Oli Edwards.

## Review Focus

1. Vault path with spaces and unicode (iCloud Obsidian paths) must read and write normally. Test in Task 1.
2. Branch names with slashes (`feat/login`) and detached HEAD must map to distinct, filename-safe lanes. Test in Task 2.
3. Missing, empty, truncated or non-JSON transcript lines must leave hooks silent and fast. Test in Task 4.
4. A vault with thousands of notes must keep `freeze` (Related suggestions) and `find` bounded. Test in Tasks 3 and 7.
5. Two freezes on one lane in quick succession must leave a complete lane note (atomic) and both log entries. Test in Task 3.

---

## File structure

```
.claude-plugin/plugin.json        manifest + optional userConfig
.claude-plugin/marketplace.json   single-plugin marketplace (repo = marketplace)
hooks/hooks.json                  SessionStart, UserPromptSubmit, SessionEnd, PreCompact
bin/brainfreeze                   python3 shim -> brainfreeze.cli:main
brainfreeze/config.py             settings resolution
brainfreeze/vault.py              paths, atomic write, sanitise, containment
brainfreeze/project.py            project key + lane
brainfreeze/freeze.py             freeze: lane note, hub, log, Related
brainfreeze/transcript.py         JSONL usage + work detection
brainfreeze/thaw.py               thaw block
brainfreeze/hooks.py              hook handlers
brainfreeze/statusline.py         statusline segment + usage record
brainfreeze/find.py               ranked vault search
brainfreeze/report.py             token report
brainfreeze/cli.py                argparse dispatch
skills/{freeze,thaw,find,report,setup}/SKILL.md
tests/test_*.py, tests/helpers.py
README.md, LICENSE, .github/workflows/ci.yml
```

### Task 1: Config and vault primitives

**Files:** Create `brainfreeze/__init__.py`, `brainfreeze/config.py`, `brainfreeze/vault.py`, `tests/helpers.py`, `tests/test_vault.py`.

**Interfaces (produces):**
- `Config` dataclass: `vault_path: Optional[Path]`, `folder: str = "brainfreeze"`, `nudge_growth_tokens: int = 100000`, `nudge_percent: int = 50`, `inject_max_chars: int = 6000`, `breadcrumb_excerpt: bool = True`, `data_dir: Path`.
- `load_config(env: Mapping[str,str] = os.environ) -> Config`. Precedence per key: `CLAUDE_PLUGIN_OPTION_<KEY>` (non-empty) → `BRAINFREEZE_<KEY>` → `~/.config/brainfreeze/config.json` → default. `data_dir`: `CLAUDE_PLUGIN_DATA` → `~/.local/state/brainfreeze`.
- `save_config(vault_path: Path, folder: str) -> Path` writes the JSON config file.
- `root(cfg) -> Path` = `vault_path / folder`.
- `write_text(cfg, path: Path, text: str) -> None`: atomic (tempfile in same dir + `os.replace`); raises `ContainmentError` if `path` resolves outside `root(cfg)`.
- `append_text(cfg, path, text) -> None`: same containment check, `open("a")`.
- `sanitise(text: str) -> str`: fenced code → `[code omitted]`; `<private>…</private>` → `[private omitted]`; secrets (`AKIA[0-9A-Z]{16}`, `sk-[A-Za-z0-9_-]{20,}`, `gh[pousr]_[A-Za-z0-9]{20,}`, `xox[abprs]-[A-Za-z0-9-]{10,}`, PEM private key blocks, `(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*\S+`) → `[redacted]`.
- `log_error(cfg, step: str, exc: BaseException) -> None`: one line `<iso> <step> <ExcType>`; truncates file above 50 KB.

- [ ] Write tests: `test_config_precedence` (plugin option beats env beats file beats default), `test_write_inside_root_with_spaces_and_unicode` (vault `tmp/"My Vault é"/`), `test_write_outside_root_raises` (`../escape.md` → `ContainmentError`), `test_atomic_write_leaves_no_temp_files`, `test_sanitise_strips_code_and_secrets` (asserts `sk-abc…` and a fenced block are gone, prose kept).
- [ ] Run `python3 -m unittest tests.test_vault -v` → FAIL (import error).
- [ ] Implement.
- [ ] Run on both `/usr/bin/python3` and `python3` → PASS.
- [ ] Commit `feat: config and contained vault writes`.

### Task 2: Project key and lane

**Files:** Create `brainfreeze/project.py`, `tests/test_project.py`.

**Interfaces (produces):**
- `project_key(cwd: Path) -> str`: `.brainfreeze` file in repo root (first line, stripped) wins; else basename of main checkout from `git rev-parse --path-format=absolute --git-common-dir` (parent of `.git`); non-git → `"_general"`. Git calls use `timeout=2`.
- `lane(cwd: Path) -> str`: `git symbolic-ref --short -q HEAD`; detached → worktree folder name; non-git → `"main"`. Made safe by `safe_name(s) -> str`: `/` → `__`, other chars outside `[A-Za-z0-9._-]` → `-`, max 80 chars.
- `git_info(cwd) -> dict` with `branch`, `commit` (short), `remote` (origin URL or ""), `changed_files` (int from `git status --porcelain`).

- [ ] Tests (temp repos via `git init`): `test_subdir_and_worktree_share_key`, `test_non_git_is_general`, `test_override_file`, `test_slash_branch_lane` (`feat/login` → `feat__login`), `test_detached_head_lane_is_worktree_name`, `test_two_branches_two_lanes`.
- [ ] Run → FAIL. Implement. Run → PASS. Commit `feat: project key and lanes`.

### Task 3: Freeze

**Files:** Create `brainfreeze/freeze.py`, `tests/test_freeze.py`.

**Interfaces:**
- Consumes: Task 1 `Config`, `root`, `write_text`, `append_text`, `sanitise`; Task 2 `project_key`, `lane`, `git_info`.
- Produces: `freeze(cfg, cwd: Path, markdown: str, now: datetime) -> FreezeResult(lane_path: Path, hub_path: Path, log_path: Path)`; raises `FreezeError(message)`.
- Paths: `lane_note_path(cfg, key, lane)` = `root/projects/<key>/lanes/<lane>.md`; `hub_path(cfg, key)` = `root/projects/<key>/<key>.md`; `log_path(cfg, key, day)` = `root/projects/<key>/log/<YYYY-MM-DD>.md`.

Input contract: stdin Markdown; a line `## Log` splits lane body (before) from log entry (after). Lane body must contain `## Next step`; more than 300 words → `FreezeError("Lane note is N words; the limit is 300. Trim it and run again.")`.

Lane note written = frontmatter (`type: brainfreeze-lane`, `project`, `lane`, `frozen` ISO, `branch`, `commit`, `checkout`, `tags: [brainfreeze/lane]`) + `Project: [[<key>]]` + sanitised body.

Log entry appended = `\n### <HH:MM> · freeze · lane: <lane>\n` + sanitised log text + `\n[[<key>]] · [[<lane note stem>]]\n`. New log file gets frontmatter with `tags: [brainfreeze/log]`.

Hub regenerated each freeze: frontmatter (`type: brainfreeze-project`, `repo_path`, `remote`, `tags: [brainfreeze/project]`) · `# <key>` · `## Lanes` table (lane link, frozen date, first line of each lane's `## Next step`, newest first) · `## Related` (≤ 5 suggestions) · `## My notes` and everything after it copied verbatim from the old hub (created empty if new).

Related: walk the vault (skip `.obsidian`, `.git`, `.trash`, `node_modules`, the brainfreeze folder; stop after 20000 `.md` files), take note stems ≥ 4 chars, case-insensitive whole-word match in the lane body, exclude stems already wikilinked, newest-modified first, cap 5, render `- [[stem]] (suggested)`.

Prints: `Frozen <key>/<lane> → <lane note path>. Now type /clear.`

- [ ] Tests: `test_freeze_writes_lane_hub_log`, `test_my_notes_survive_refreeze`, `test_word_cap_refuses`, `test_missing_next_step_refuses`, `test_related_suggests_existing_titles_and_caps_at_5`, `test_related_bounded_on_large_vault` (3000 small notes, < 2 s), `test_two_quick_freezes_same_lane` (second note complete, log has two entries), `test_nothing_written_outside_root` (walk vault before/after).
- [ ] Run → FAIL. Implement. Run → PASS. Commit `feat: freeze`.

### Task 4: Transcript parsing and breadcrumbs

**Files:** Create `brainfreeze/transcript.py`, `brainfreeze/hooks.py` (breadcrumb part), `tests/test_transcript.py`, `tests/fixtures/*.jsonl` (synthetic).

**Interfaces (produces):**
- `read_records(path: Path, max_bytes: int = 50_000_000) -> Iterator[dict]`: skips bad lines; missing file → empty.
- `usage_series(records) -> list[int]`: per main-chain (`isSidechain` falsy) assistant record, `input_tokens + cache_read_input_tokens + cache_creation_input_tokens`.
- `is_sdk(records) -> bool`; `model_id(records) -> str`.
- `work_since_last_freeze(records) -> bool`: find last assistant `tool_use` named `Bash` whose `input.command` contains `brainfreeze` and ` freeze`; after it (or from start), true if any `tool_use` named `Edit|Write|Bash|NotebookEdit|MultiEdit` or ≥ 8 assistant records.
- `last_assistant_text(records) -> str`.
- `handle_breadcrumb(cfg, payload: dict, now) -> None` (SessionEnd + PreCompact): guards (unconfigured, subagent, sdk, no work) → return; else append to today's log: `### <HH:MM> · breadcrumb · lane: <lane> · session: <id>` + branch, commit, changed files, excerpt (`sanitise`, ≤ 600 chars, skipped when `breadcrumb_excerpt` false), transcript path.

- [ ] Tests: `test_usage_series_ignores_sidechain`, `test_bad_lines_and_missing_file_are_silent`, `test_work_after_freeze_detected`, `test_no_work_after_freeze_means_no_breadcrumb`, `test_trivial_session_no_breadcrumb`, `test_breadcrumb_excerpt_off`, `test_subagent_and_sdk_skipped`.
- [ ] Run → FAIL. Implement. Run → PASS. Commit `feat: breadcrumbs`.

### Task 5: Thaw and SessionStart

**Files:** Create `brainfreeze/thaw.py`, add `handle_session_start` to `brainfreeze/hooks.py`, `tests/test_thaw.py`.

**Interfaces:**
- Consumes: Tasks 1–4.
- Produces: `thaw_block(cfg, cwd: Path, now) -> str`; `handle_session_start(cfg, payload) -> dict` returning `{"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": block}}` (or `{}` for subagent/sdk).

Block order and caps: `# brainfreeze · <key>/<lane>` · `## NOW` (≤ 600 chars of `root/NOW.md` if present) · `## Lane <lane> (frozen <age> ago)` + lane note body without frontmatter · `## Other lanes` (≤ 5 lines: lane · age · next step) · `## Unfrozen work` (breadcrumbs in the last 7 days' logs for this lane newer than the lane's `frozen`; notice + latest one) · footer `brainfreeze: <key>/<lane> · frozen <age> ago · /brainfreeze:find to search the vault`. When over `inject_max_chars`, drop Other lanes, then NOW, then truncate the lane body with `[truncated]`. No lane note → one line: `brainfreeze: <key>/<lane> has no frozen state yet. Run /brainfreeze:freeze before /clear.` Unconfigured → `brainfreeze: not set up. Run /brainfreeze:setup <path to your vault>.`

- [ ] Tests: `test_thaw_includes_lane_and_footer`, `test_lanes_do_not_leak` (lane A's next step absent from lane B's block except in Other lanes summary line), `test_breadcrumb_notice_only_when_newer`, `test_cap_respected_with_huge_inputs`, `test_unconfigured_one_line`, `test_session_start_json_shape`.
- [ ] Run → FAIL. Implement. Run → PASS. Commit `feat: thaw`.

### Task 6: Nudge and statusline

**Files:** Create `brainfreeze/statusline.py`, add `handle_prompt_submit` to `brainfreeze/hooks.py`, `tests/test_nudge.py`.

**Interfaces (produces):**
- `statusline(stdin_json: dict, cfg, wrap_cmd: Optional[str]) -> str`: records `{tokens, window, percent, first_tokens, ts}` to `<data>/ctx/<session_id>.json` (keeps `first_tokens` from first write); returns `🧊 <pct>% +<growth>k`; with `wrap_cmd`, runs it with the same stdin (timeout 2 s) and returns `<its output> · <segment>`.
- `handle_prompt_submit(cfg, payload) -> dict`: tokens/window from the ctx record if fresh (< 10 min), else transcript `usage_series` (current = last, first = first) and window = 1000000 if `[1m]` in model id else 200000. Trigger when `growth ≥ nudge_growth_tokens` or `percent ≥ nudge_percent`. Band = `0` at first trigger, `+1` per further 50000 growth; state in `<data>/nudge/<session_id>.json`; nudge once per band. Output `{"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "brainfreeze: context has grown by <N>k tokens (<pct>% of window). At the next natural break, suggest /brainfreeze:freeze then /clear."}}`.

- [ ] Tests: `test_no_nudge_below_threshold`, `test_nudge_once_per_band`, `test_percent_trigger_on_small_window`, `test_statusline_records_and_formats`, `test_wrap_appends_segment`, `test_subagent_never_nudged`.
- [ ] Run → FAIL. Implement. Run → PASS. Commit `feat: nudge and statusline`.

### Task 7: Find and report

**Files:** Create `brainfreeze/find.py`, `brainfreeze/report.py`, `tests/test_find_report.py`.

**Interfaces (produces):**
- `find(cfg, query: str, now, limit: int = 8) -> str`: per `.md` (same skips as Related, plus files > 1 MB; brainfreeze folder included): score = `10·distinct_terms + min(total_hits, 10) + type (lane/hub 20, log 5, other 10) + recency (≤1d 20, ≤7d 15, ≤30d 10, ≤90d 5) + 15 if a term is in the filename or first heading`. Output `## Top matches (<query>)` then `N. <vault-relative path> [score S · <date>]` + `   > <snippet ≤120 chars>`; `_no matches_` when empty.
- `report(projects_dir: Path, days: int, now) -> str`: per `*.jsonl` modified within `days`: date, project (basename of first record's `cwd`), start tokens, peak tokens, turns, frozen y/n. Newest 25 rows, then totals line: sessions, median start, median peak, % frozen. ≤ 40 lines.

- [ ] Tests: `test_find_ranks_title_match_first`, `test_find_no_matches`, `test_find_bounded_on_large_vault`, `test_report_table_and_totals` (synthetic projects dir), `test_report_skips_unreadable`.
- [ ] Run → FAIL. Implement. Run → PASS. Commit `feat: find and report`.

### Task 8: CLI, plugin packaging, docs, CI

**Files:** Create `brainfreeze/cli.py`, `bin/brainfreeze`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `hooks/hooks.json`, `skills/*/SKILL.md`, `README.md`, `LICENSE`, `.github/workflows/ci.yml`, `tests/test_cli.py`.

- CLI subcommands: `setup <vault> [--folder]`, `freeze` (stdin), `thaw`, `find <query…>`, `report [--days 7]`, `statusline [--wrap CMD]`, `hook {session-start,prompt-submit,session-end,pre-compact}` (payload on stdin). `hook` and `statusline` always exit 0; `hook` wraps everything in try/except → `log_error`.
- `setup` writes config, creates `root/README.md`, prints the statusline snippet (`"statusLine": {"type": "command", "command": "python3 <abs path>/bin/brainfreeze statusline"}`) and the Codex `AGENTS.md` snippet. Never writes either file.
- `hooks.json`: `python3 "${CLAUDE_PLUGIN_ROOT}/bin/brainfreeze" hook <event>`; SessionStart matcher `startup|resume|clear|compact`, timeout 10; others timeout 5.
- Skills tell the assistant exactly what to run. Freeze skill carries the section template and limits from the spec §6.4. Verify in the live proof how the skill finds the CLI (`${CLAUDE_PLUGIN_ROOT}` substitution); if not substituted, the thaw footer carries the absolute CLI path.
- README: what and why (with the token numbers), install (2 commands + setup + statusline), daily loop, vault layout, config table, Codex, privacy, uninstall.
- CI: ubuntu-latest and macos-latest × Python 3.9 and 3.12, `python -m unittest discover -s tests -v`.

- [ ] `tests/test_cli.py`: `test_hook_never_fails` (garbage stdin → exit 0, no stdout traceback), `test_end_to_end_freeze_thaw` (setup temp vault → freeze → session-start hook JSON contains next step).
- [ ] `claude plugin validate .` → no errors.
- [ ] Live proof: `claude -p --plugin-dir . ...` against a temp vault: thaw injected, `/brainfreeze:freeze` writes the lane note, a fresh `-p` session names the next step. Record evidence.
- [ ] Commit `feat: plugin packaging, docs, CI`.

### Task 9: Review, scrub, publish

- [ ] Independent review: fresh Opus reviewer subagent + Codex, both given the spec and the repo, not my conclusions. Fix confirmed findings with tests.
- [ ] Scrub: `grep -riE` for home paths, personal and company names, emails, client names across the repo and git history; must be empty.
- [ ] `gh repo create oli3dwards/brainfreeze --public` with MIT licence already in tree; push; confirm CI green; read back the repo page.
- [ ] Install from GitHub in a clean config dir (`/plugin marketplace add oli3dwards/brainfreeze`) and confirm the hooks load.
