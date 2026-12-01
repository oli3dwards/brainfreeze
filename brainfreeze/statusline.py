"""Statusline segment. Claude Code gives the statusline the exact context usage, so we record it."""
import json
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Optional

from brainfreeze.config import Config
from brainfreeze.project import safe_name


def ctx_path(cfg: Config, session_id: str) -> Path:
    return Path(cfg.data_dir) / "ctx" / f"{safe_name(session_id)}.json"


def read_ctx(cfg: Config, session_id: str) -> dict:
    try:
        rec = json.loads(ctx_path(cfg, session_id).read_text())
        return rec if isinstance(rec, dict) else {}
    except (OSError, ValueError):
        return {}


def _tokens(cw: dict) -> Optional[int]:
    u = cw.get("current_usage")
    if not isinstance(u, dict):
        return None
    try:
        total = sum(int(u.get(k) or 0) for k in
                    ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    except (TypeError, ValueError):
        return None
    return total or None


def _record(cfg: Config, sid: str, tokens, window, percent, now: datetime) -> dict:
    old = read_ctx(cfg, sid)
    first = old.get("first_tokens") if old.get("first_tokens") is not None else tokens
    rec = {"tokens": tokens, "window": window, "percent": percent, "first_tokens": first,
           "ts": now.isoformat(timespec="seconds")}
    try:
        p = ctx_path(cfg, sid)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(rec))
        tmp.replace(p)
    except OSError:
        pass
    return rec


def statusline(data: dict, cfg: Config, wrap_cmd: Optional[str], now: datetime) -> str:
    cw = data.get("context_window") if isinstance(data.get("context_window"), dict) else {}
    tokens, window = _tokens(cw), cw.get("context_window_size")
    percent = cw.get("used_percentage")
    if percent is None and tokens and window:
        percent = tokens * 100 / window
    seg = "🧊 –"
    sid = data.get("session_id")
    if percent is not None:
        seg = f"🧊 {int(round(float(percent)))}%"
        if sid and tokens is not None:
            rec = _record(cfg, str(sid), tokens, window, percent, now)
            seg += f" +{max(0, tokens - (rec['first_tokens'] or tokens)) // 1000}k"
    if wrap_cmd:
        try:
            r = subprocess.run(wrap_cmd, shell=True, input=json.dumps(data), capture_output=True,
                               text=True, timeout=2)
            out = r.stdout.rstrip("\n")
            if out:
                return f"{out} · {seg}"
        except (OSError, subprocess.SubprocessError):
            pass
    return seg
