"""Thaw: the small block injected at session start."""
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional

from brainfreeze import vault
from brainfreeze.config import Config
from brainfreeze.freeze import _lane_entries, body, frontmatter, lane_note_path, project_dir, resolve_key
from brainfreeze.project import locate_full

NOW_LIMIT = 600
OTHER_LANES = 5
CRUMB_LIMIT = 800
CRUMB_DAYS = 7
_CRUMB = re.compile(r"(?m)^### [^\n]*· breadcrumb · lane: (?P<lane>[^\s·]+)(?: · session: (?P<session>[^\n]*))?\n- at: (?P<at>\S+)")


def age(then: Optional[datetime], now: datetime) -> str:
    if then is None:
        return "unknown"
    secs = max(0, int((now - then).total_seconds()))
    if secs < 3600:
        return f"{secs // 60}m"
    if secs < 86400:
        return f"{secs // 3600}h"
    return f"{secs // 86400}d"


def _parse(ts) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(ts))
    except ValueError:
        return None


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return ""


def _breadcrumbs(cfg: Config, key: str, ln: str, after: Optional[datetime], now: datetime) -> List[str]:
    log_dir = project_dir(cfg, key) / "log"
    found = []
    for i in range(CRUMB_DAYS):
        text = _read(log_dir / f"{(now - timedelta(days=i)).strftime('%Y-%m-%d')}.md")
        for m in _CRUMB.finditer(text):
            at = _parse(m.group("at"))
            if m.group("lane") != ln or at is None or (after is not None and at <= after):
                continue
            end = text.find("\n### ", m.end())
            found.append((at, (m.group("session") or "").strip(),
                          text[m.start(): end if end != -1 else len(text)].strip()))
    found.sort()
    return found


def thaw_block(cfg: Config, cwd: Path, now: datetime, session_id: Optional[str] = None) -> str:
    if cfg.vault_path is None:
        return "brainfreeze: not set up. Run /brainfreeze:setup <path to your vault>."
    base_key, ln, main = locate_full(Path(cwd))
    key = resolve_key(cfg, base_key, main)
    lane_text = _read(lane_note_path(cfg, key, ln))
    frozen = _parse(frontmatter(lane_text).get("frozen")) if lane_text else None
    crumbs = [c for c in _breadcrumbs(cfg, key, ln, frozen, now) if not session_id or c[1] != session_id]
    footer = f"brainfreeze: {key}/{ln} · frozen {age(frozen, now)} ago · /brainfreeze:find to search the vault"
    crumb_part = ""
    if crumbs:
        latest = crumbs[-1][2][:CRUMB_LIMIT]
        sessions = len({sid or f"#{i}" for i, (_, sid, _) in enumerate(crumbs)})
        crumb_part = (f"## Unfrozen work\n{sessions} session(s) ended with unfrozen work since the last "
                      f"freeze. Check the checkout before trusting the lane note. Latest breadcrumb:\n{latest}")
    if not lane_text:
        line = f"brainfreeze: {key}/{ln} has no frozen state yet. Run /brainfreeze:freeze before /clear."
        return (line if not crumb_part else f"{line}\n\n{crumb_part}")[: cfg.inject_max_chars]

    head = f"# brainfreeze · {key}/{ln}"
    now_text = _read(vault.root(cfg) / "NOW.md").strip()
    now_part = f"## NOW\n{now_text[:NOW_LIMIT]}" if now_text else ""
    lane_part = f"## Lane {ln} (frozen {age(frozen, now)} ago)\n{body(lane_text).strip()}"
    others = [f"- {name} · {age(_parse(fr), now)} ago · next: {nx}"
              for fr, name, nx in _lane_entries(cfg, key) if name != ln][:OTHER_LANES]
    other_part = "## Other lanes\n" + "\n".join(others) if others else ""

    def build(parts):
        return "\n\n".join(p for p in [head, *parts, footer] if p)

    order = [now_part, lane_part, other_part, crumb_part]
    text = build(order)
    for drop in (2, 0):  # drop Other lanes, then NOW
        if len(text) <= cfg.inject_max_chars:
            break
        order[drop] = ""
        text = build(order)
    if len(text) > cfg.inject_max_chars:
        if len(order[3]) > 400:  # shrink the breadcrumb before the lane note
            order[3] = order[3][:400] + " [truncated]"
        over = len(build(order)) - cfg.inject_max_chars
        if over > 0:
            keep = max(0, len(order[1]) - over - len(" [truncated]"))
            order[1] = order[1][:keep] + " [truncated]"
        text = build(order)
    return text[: cfg.inject_max_chars]
