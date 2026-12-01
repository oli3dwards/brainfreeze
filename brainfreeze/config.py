"""Settings resolution.

Per key: CLAUDE_PLUGIN_OPTION_<KEY> (non-empty) -> BRAINFREEZE_<KEY> -> config file -> default.
State (nudge bands, statusline records, launcher, error log) lives in $XDG_STATE_HOME/brainfreeze.
The config file lives at $XDG_CONFIG_HOME/brainfreeze/config.json (default ~/.config/...).
"""
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

DEFAULTS = {
    "vault_path": None,
    "folder": "brainfreeze",
    "nudge_growth_tokens": 100000,
    "nudge_percent": 50,
    "inject_max_chars": 6000,
    "breadcrumb_excerpt": True,
    "nudge_command": "/brainfreeze:freeze",
}


@dataclass
class Config:
    vault_path: Optional[Path] = None
    folder: str = "brainfreeze"
    nudge_growth_tokens: int = 100000
    nudge_percent: int = 50
    inject_max_chars: int = 6000
    breadcrumb_excerpt: bool = True
    nudge_command: str = "/brainfreeze:freeze"
    data_dir: Path = Path.home() / ".local" / "state" / "brainfreeze"


def _home(env: Mapping[str, str]) -> Path:
    return Path(env.get("HOME") or str(Path.home()))


def config_file(env: Mapping[str, str] = os.environ) -> Path:
    base = env.get("XDG_CONFIG_HOME") or str(_home(env) / ".config")
    return Path(base) / "brainfreeze" / "config.json"


def _coerce(key, value):
    default = DEFAULTS[key]
    if key == "vault_path":
        return Path(os.path.expanduser(str(value))) if value else None
    if isinstance(default, bool):
        return str(value).strip().lower() in ("1", "true", "yes", "on")
    if isinstance(default, int):
        return int(value)
    return str(value)


def load_config(env: Mapping[str, str] = os.environ) -> Config:
    try:
        file_values = json.loads(config_file(env).read_text())
        if not isinstance(file_values, dict):
            file_values = {}
    except (OSError, ValueError):
        file_values = {}
    values = {}
    for key in DEFAULTS:
        upper = key.upper()
        candidates = (env.get("CLAUDE_PLUGIN_OPTION_" + upper), env.get("BRAINFREEZE_" + upper),
                      file_values.get(key))
        chosen = next((c for c in candidates if c not in (None, "")), None)
        try:
            values[key] = DEFAULTS[key] if chosen is None else _coerce(key, chosen)
        except (TypeError, ValueError):
            values[key] = DEFAULTS[key]
    return Config(data_dir=state_dir(env), **values)


def state_dir(env: Mapping[str, str] = os.environ) -> Path:
    """One state folder for hooks, statusline, skills and Codex (they see different env vars)."""
    base = env.get("XDG_STATE_HOME") or str(_home(env) / ".local" / "state")
    return Path(base) / "brainfreeze"


def save_config(vault_path: Path, folder: str = "brainfreeze",
                env: Mapping[str, str] = os.environ) -> Path:
    path = config_file(env)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        existing = json.loads(path.read_text())
        if not isinstance(existing, dict):
            existing = {}
    except (OSError, ValueError):
        existing = {}
    existing.update({"vault_path": str(Path(vault_path).expanduser().resolve()), "folder": folder})
    path.write_text(json.dumps(existing, indent=2) + "\n")
    return path
