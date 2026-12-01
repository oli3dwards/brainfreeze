"""Hook handlers. Each takes the parsed payload and returns hook output (or None)."""
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Mapping

from brainfreeze import transcript as tr
from brainfreeze import vault
from brainfreeze.config import Config
from brainfreeze.freeze import _fm, log_path, resolve_key
from brainfreeze.project import git_info, locate_full, safe_name

EXCERPT_LIMIT = 600
HOOK_READ_BYTES = 8_000_000  # tail of the transcript; keeps SessionEnd fast on huge sessions
NUDGE_STEP = 50000           # re-nudge every further 50k tokens of growth
PERCENT_STEP = 10            # ...or every further 10% of a known window
FRESH_SECS = 600


def headless(env: Mapping[str, str]) -> bool:
    """Automated runs (claude -p, Agent SDK) are skipped unless the user opts in."""
    return (env.get("CLAUDE_CODE_ENTRYPOINT") in tr.SDK_ENTRYPOINTS
            and env.get("BRAINFREEZE_HEADLESS") != "1")


def _skip(cfg: Config, payload: dict, env: Mapping[str, str]) -> bool:
    return (cfg.vault_path is None or bool(payload.get("agent_id") or payload.get("agent_type"))
            or headless(env))


def handle_breadcrumb(cfg: Config, payload: dict, now: datetime, env: Mapping[str, str] = os.environ) -> None:
    """SessionEnd / PreCompact: leave a model-free breadcrumb for unfrozen work."""
    if _skip(cfg, payload, env):
        return
    records = list(tr.read_records(payload.get("transcript_path"), max_bytes=HOOK_READ_BYTES))
    if not records or (tr.is_sdk(records) and env.get("BRAINFREEZE_HEADLESS") != "1"):
        return
    if not tr.work_since_last_freeze(records):
        return
    cwd = Path(payload.get("cwd") or ".")
    base_key, ln, main = locate_full(cwd)
    key, info = resolve_key(cfg, base_key, main), git_info(cwd)
    day = now.strftime("%Y-%m-%d")
    lp = log_path(cfg, key, day)
    if not lp.exists():
        vault.append_text(cfg, lp, _fm({"type": "brainfreeze-log", "project": key, "date": day,
                                        "tags": ["brainfreeze/log"]}) + f"# {key} · {day}\n")
    event = " ".join(x for x in (payload.get("hook_event_name", ""), payload.get("reason", "")
                                 or payload.get("trigger", "")) if x)
    lines = [f"\n### {now.strftime('%H:%M')} · breadcrumb · lane: {ln} · session: {payload.get('session_id', '')}",
             f"- at: {now.isoformat(timespec='seconds')}",
             f"- event: {event or 'unknown'}",
             f"- branch `{info['branch'] or 'n/a'}` · commit `{info['commit'] or 'n/a'}` · "
             f"{info['changed_files']} changed files",
             f"- transcript: `{payload.get('transcript_path', '')}`"]
    if cfg.breadcrumb_excerpt:
        excerpt = vault.sanitise(tr.last_assistant_text(records)).strip()
        if len(excerpt) > EXCERPT_LIMIT:
            excerpt = excerpt[:EXCERPT_LIMIT].rsplit(" ", 1)[0] + " …"
        if excerpt:
            lines.append("\n".join("> " + l for l in excerpt.splitlines()))
    lines.append(f"\n[[{key}]]\n")
    vault.append_text(cfg, lp, "\n".join(lines))


def handle_session_start(cfg: Config, payload: dict, now: datetime, env: Mapping[str, str] = os.environ) -> dict:
    """SessionStart: inject the thaw block (or a one-line setup hint)."""
    from brainfreeze.thaw import thaw_block
    if payload.get("agent_id") or payload.get("agent_type") or headless(env):
        return {}
    if tr.is_sdk_file(payload.get("transcript_path")) and env.get("BRAINFREEZE_HEADLESS") != "1":
        return {}
    # After compaction the session is still live, so its own PreCompact breadcrumb is not "unfrozen work".
    own = payload.get("session_id") if payload.get("source") == "compact" else None
    block = thaw_block(cfg, Path(payload.get("cwd") or "."), now, session_id=own)
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": block}}


def _nudge_state(cfg: Config, sid: str) -> Path:
    return Path(cfg.data_dir) / "nudge" / f"{safe_name(sid)}.json"


def _newer(band, last) -> bool:
    return band is not None and (last is None or band > last)


def handle_prompt_submit(cfg: Config, payload: dict, now: datetime, env: Mapping[str, str] = os.environ) -> dict:
    """UserPromptSubmit: once per band, tell the model it is time to suggest a freeze + /clear.

    Growth since the session started is always measured. Percentage of the window is used only when
    the statusline has told us the real window size (model ids do not reveal it).
    """
    from brainfreeze.statusline import read_ctx
    if _skip(cfg, payload, env):
        return {}
    sid = str(payload.get("session_id") or "")
    rec = read_ctx(cfg, sid) if sid else {}
    window = rec.get("window") or None  # last known window, even from a stale record
    try:
        fresh = (now - datetime.fromisoformat(rec["ts"])).total_seconds() < FRESH_SECS
    except (KeyError, TypeError, ValueError):
        fresh = False
    percent = None
    if fresh and rec.get("tokens"):
        tokens, first = rec["tokens"], rec.get("first_tokens") or rec["tokens"]
        if rec.get("percent") is not None:
            percent = int(rec["percent"])
    else:
        head, tail = tr.edge_records(payload.get("transcript_path"))
        if tr.is_sdk(head) and env.get("BRAINFREEZE_HEADLESS") != "1":
            return {}
        t = tr.usage_series(tail)
        first = tr.first_usage(payload.get("transcript_path"))
        if not t or first is None:
            return {}
        tokens = t[-1]
    if percent is None and window:
        percent = tokens * 100 // window
    growth = max(0, tokens - first)
    g_band = (growth - cfg.nudge_growth_tokens) // NUDGE_STEP if growth >= cfg.nudge_growth_tokens else None
    p_band = ((percent - cfg.nudge_percent) // PERCENT_STEP
              if percent is not None and percent >= cfg.nudge_percent else None)
    state_path = _nudge_state(cfg, sid or "unknown")
    try:
        state = json.loads(state_path.read_text())
        state = state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        state = {}
    if not (_newer(g_band, state.get("growth")) or _newer(p_band, state.get("percent"))):
        return {}
    for name, band in (("growth", g_band), ("percent", p_band)):
        if band is not None:
            last = state.get(name)
            state[name] = band if last is None else max(band, last)
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(state))
    except OSError:
        pass
    share = f" ({percent}% of window)" if percent is not None else ""
    msg = (f"brainfreeze: context has grown by {growth // 1000}k tokens{share}. "
           f"At the next natural break, suggest {cfg.nudge_command} then /clear.")
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": msg}}
