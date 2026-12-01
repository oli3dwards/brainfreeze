"""Every vault write goes through here: contained, atomic, sanitised."""
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from brainfreeze.config import Config


class ContainmentError(Exception):
    """A write would land outside <vault>/<folder>/."""


def valid_folder(folder: str) -> bool:
    p = Path(folder)
    return bool(folder) and not p.is_absolute() and ".." not in p.parts and str(p) != "."


def root(cfg: Config) -> Path:
    if cfg.vault_path is None:
        raise ContainmentError("brainfreeze is not set up (no vault path)")
    if not valid_folder(cfg.folder):
        raise ContainmentError(f"folder {cfg.folder!r} must be a relative path inside the vault")
    return Path(cfg.vault_path) / cfg.folder


def _check(cfg: Config, path: Path) -> Path:
    if not Path(cfg.vault_path).is_dir():  # never recreate a moved or missing vault
        raise ContainmentError(f"vault folder not found: {cfg.vault_path}")
    base = root(cfg).resolve()
    if Path(cfg.vault_path).resolve() not in base.parents:  # e.g. a symlinked folder pointing outside
        raise ContainmentError(f"{base} is not inside the vault")
    target = Path(path).resolve()
    if target != base and base not in target.parents:
        raise ContainmentError(f"refusing to write outside {base}")
    return target


def write_text(cfg: Config, path: Path, text: str) -> None:
    target = _check(cfg, path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".bf-", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def append_text(cfg: Config, path: Path, text: str) -> None:
    target = _check(cfg, path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "a", encoding="utf-8") as f:
        f.write(text)


_FENCE = re.compile(r"(?ms)^[ \t]*(`{3,}|~{3,}).*?^[ \t]*\1[ \t]*$")
_PRIVATE = re.compile(r"(?s)<private>.*?</private>")
_PEM = re.compile(r"(?s)-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----")
_OPEN_FENCE = re.compile(r"(?ms)^[ \t]*(`{3,}|~{3,}).*\Z")
_TOKENS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"xox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{3,}"),  # JWT
    re.compile(r"[sr]k_(?:live|test)_[A-Za-z0-9]{10,}"),  # Stripe
    re.compile(r"glpat-[A-Za-z0-9_-]{20,}"),  # GitLab
]
_URL_USERINFO = re.compile(r"\b([A-Za-z][A-Za-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@")
_SHAPED = r"""(?:"[^"\n]{8,}"|'[^'\n]{8,}'|(?=[A-Za-z0-9_\-./+=]*\d)(?=[A-Za-z0-9_\-./+=]*[A-Za-z])[A-Za-z0-9_\-./+=]{12,})"""
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+(?=[A-Za-z0-9._~+/=-]*\d)[A-Za-z0-9._~+/=-]{12,}")
# Passwords can be phrases: redact the rest of the line after `password:` / `DB_PASSWORD=`.
_PASSWORD = re.compile(r"""(?i)(["']?)\b([A-Za-z0-9_]*?pass(?:word|wd)[A-Za-z0-9_]*)\1(\s*[:=]\s*)("[^"\n]*"|'[^'\n]*'|[^\n,}]+)""")
# Other key names are common words (max_tokens: 4096), so only a secret-shaped value is redacted.
_KEYVAL = re.compile(r"""(?i)(["']?)\b([A-Za-z0-9_]*?(?:api[_-]?key|access[_-]?key|client[_-]?secret|secret|token)[A-Za-z0-9_]*)\1"""
                     r"""(\s*[:=]\s*)""" + "(" + _SHAPED + ")")


def sanitise(text: str) -> str:
    text = _FENCE.sub("[code omitted]", text)
    text = _OPEN_FENCE.sub("[code omitted]", text)  # an unclosed fence runs to the end
    text = _PRIVATE.sub("[private omitted]", text)
    text = _PEM.sub("[redacted]", text)
    for pattern in _TOKENS:
        text = pattern.sub("[redacted]", text)
    text = _URL_USERINFO.sub(lambda m: m.group(1) + "[redacted]@", text)
    text = _BEARER.sub(lambda m: m.group(1) + " [redacted]", text)
    keep_key = lambda m: m.group(1) + m.group(2) + m.group(1) + m.group(3) + "[redacted]"
    text = _PASSWORD.sub(keep_key, text)
    text = _KEYVAL.sub(keep_key, text)
    return text


def log_error(cfg: Config, step: str, exc: BaseException) -> None:
    try:
        path = Path(cfg.data_dir) / "errors.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > 50_000:
            path.write_text("")
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with open(path, "a") as f:
            f.write(f"{stamp} {step} {type(exc).__name__}\n")
    except OSError:
        pass
