"""Token report: how big sessions start and how big they get."""
import statistics
from datetime import datetime
from pathlib import Path

from brainfreeze import transcript as tr

ROWS = 25


def _k(n) -> str:
    return f"{int(n) // 1000}k"


def report(projects_dir: Path, days: int, now: datetime) -> str:
    cutoff = now.timestamp() - days * 86400
    rows = []
    for path in sorted(Path(projects_dir).glob("*/*.jsonl")) if Path(projects_dir).is_dir() else []:
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if mtime < cutoff:
            continue
        records = list(tr.read_records(path))
        head, _ = tr.edge_records(path)
        series = tr.usage_series(records)
        if not series or tr.is_sdk(head) or tr.is_sdk(records):
            continue
        first = (tr.usage_series(head) or series)[0]
        cwd = next((r.get("cwd") for r in records if r.get("cwd")), "") or path.parent.name
        msgs = [r for r in records if r.get("type") == "assistant" and not r.get("isSidechain")
                and isinstance(r.get("message"), dict) and r["message"].get("usage")]
        turns = len({r["message"].get("id") or f"i{i}" for i, r in enumerate(msgs)})
        frozen = tr.froze_successfully(records)
        rows.append((mtime, Path(cwd).name, first, max(series), turns, frozen))
    if not rows:
        return f"No sessions with token usage in the last {days} days under {projects_dir}."
    rows.sort(reverse=True)
    lines = [f"## Context report (last {days} days)",
             "| date | project | start | peak | turns | frozen |", "|---|---|---|---|---|---|"]
    for mtime, proj, start, peak, turns, frozen in rows[:ROWS]:
        lines.append(f"| {datetime.fromtimestamp(mtime).strftime('%Y-%m-%d')} | {proj} | {_k(start)} | "
                     f"{_k(peak)} | {turns} | {'yes' if frozen else 'no'} |")
    lines.append(f"Sessions: {len(rows)} · median start {_k(statistics.median(r[2] for r in rows))} · "
                 f"median peak {_k(statistics.median(r[3] for r in rows))} · "
                 f"frozen {round(100 * sum(r[5] for r in rows) / len(rows))}%")
    return "\n".join(lines)
