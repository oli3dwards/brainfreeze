"""Ranked search over the whole vault (read-only)."""
import os
from datetime import datetime
from pathlib import Path

from brainfreeze.config import Config
from brainfreeze.freeze import SKIP_DIRS, WALK_LIMIT

MAX_BYTES = 1_000_000


def _type_weight(rel: str, folder: str) -> int:
    if not rel.startswith(folder + "/"):
        return 10
    if "/lanes/" in rel:
        return 20
    if "/log/" in rel:
        return 5
    parts = rel.split("/")
    if len(parts) == 4 and parts[1] == "projects" and parts[3] == parts[2] + ".md":
        return 20
    return 10


def _recency(mtime: float, now: datetime) -> int:
    days = (now.timestamp() - mtime) / 86400
    for limit, weight in ((1, 20), (7, 15), (30, 10), (90, 5)):
        if days <= limit:
            return weight
    return 0


def find(cfg: Config, query: str, now: datetime, limit: int = 8) -> str:
    if cfg.vault_path is None:
        return "brainfreeze: not set up. Run /brainfreeze:setup <path to your vault>."
    terms = [t for t in query.lower().split() if t]
    head = f"## Top matches ({query})"
    if not terms:
        return f"{head}\n_no matches_"
    vault_root = Path(cfg.vault_path)
    scored, seen = [], 0
    for dirpath, dirnames, filenames in os.walk(vault_root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for name in filenames:
            if not name.endswith(".md"):
                continue
            seen += 1
            if seen > WALK_LIMIT:
                break
            path = Path(dirpath) / name
            try:
                st = path.stat()
                if st.st_size > MAX_BYTES:
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            low = text.lower()
            counts = [low.count(t) for t in terms]
            distinct = sum(1 for c in counts if c)
            if not distinct:
                continue
            rel = path.relative_to(vault_root).as_posix()
            first_heading = next((l for l in low.splitlines() if l.startswith("# ")), "")
            title = 15 if any(t in name.lower() or t in first_heading for t in terms) else 0
            score = (10 * distinct + min(sum(counts), 10) + _type_weight(rel, cfg.folder)
                     + _recency(st.st_mtime, now) + title)
            snippet = next((l.strip() for l in text.splitlines() if any(t in l.lower() for t in terms)), "")
            scored.append((-score, rel, score, datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d"),
                           snippet[:120]))
        if seen > WALK_LIMIT:
            break
    if not scored:
        return f"{head}\n_no matches_"
    scored.sort()
    lines = [head]
    for i, (_, rel, score, day, snippet) in enumerate(scored[:limit], 1):
        lines.append(f"{i}. {rel} [score {score} · {day}]")
        if snippet:
            lines.append(f"   > {snippet}")
    return "\n".join(lines)
