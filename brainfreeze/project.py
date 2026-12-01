"""Which project and lane (branch) a working directory belongs to."""
import re
import subprocess
from pathlib import Path


def _git(cwd: Path, *args: str) -> str:
    try:
        r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=1.5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def safe_name(s: str) -> str:
    s = s.strip().replace("/", "__")
    s = re.sub(r"[^A-Za-z0-9._-]", "-", s).lstrip(".")
    return s[:80] or "_"


def _facts(cwd: str):
    """(toplevel, main checkout, branch or '') from ONE git call; (None, None, '') outside git."""
    out = _git(Path(cwd), "rev-parse", "--show-toplevel", "--git-common-dir",
               "--symbolic-full-name", "HEAD").splitlines()
    if len(out) < 2:  # no commits yet: HEAD cannot be resolved, so ask again without it
        out = _git(Path(cwd), "rev-parse", "--show-toplevel", "--git-common-dir").splitlines()
        if len(out) < 2:
            return None, None, ""
        branch = _git(Path(cwd), "symbolic-ref", "-q", "HEAD")
        out = out[:2] + [branch]
    top, common = Path(out[0]), Path(out[1])
    if not common.is_absolute():  # older git prints it relative to cwd
        common = (Path(cwd) / common).resolve()
    main = common.parent if common.name == ".git" else top
    ref = out[2] if len(out) > 2 else ""
    branch = ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ""
    return top, main, branch


def locate_full(cwd: Path):
    """(project key, lane, main checkout path or None) with a single git call."""
    facts = _facts(str(Path(cwd).resolve()))
    return _key(facts), _lane(facts), facts[1]


def locate(cwd: Path):
    """(project key, lane) with a single git call."""
    return locate_full(cwd)[:2]


def project_key(cwd: Path) -> str:
    return locate(cwd)[0]


def lane(cwd: Path) -> str:
    return locate(cwd)[1]


def _key(facts) -> str:
    top, main, _ = facts
    if main is None:
        return "_general"
    for base in (top, main):
        override = base / ".brainfreeze"
        if override.is_file():
            first = override.read_text(encoding="utf-8", errors="replace").strip().splitlines()
            if first and first[0].strip():
                return safe_name(first[0])
    return safe_name(main.name)


def _lane(facts) -> str:
    top, _, branch = facts
    if top is None:
        return "main"
    return safe_name(branch or top.name)


def strip_credentials(url: str) -> str:
    return re.sub(r"^([A-Za-z][A-Za-z0-9+.-]*://)[^/@]*@", r"\1", url.strip())


def git_info(cwd: Path) -> dict:
    """branch, short commit, credential-free remote and changed-file count, in three git calls."""
    cwd = Path(cwd)
    status = _git(cwd, "--no-optional-locks", "status", "--porcelain", "-b")
    if not status:
        return {"branch": "", "commit": "", "remote": "", "changed_files": 0}
    lines = status.splitlines()
    head = lines[0][3:] if lines[0].startswith("## ") else ""
    if head.startswith("No commits yet on "):
        branch = head[len("No commits yet on "):]
    elif head.startswith("HEAD (no branch)"):
        branch = "detached"
    else:
        branch = head.split("...")[0].split(" ")[0]
    return {
        "branch": branch,
        "commit": _git(cwd, "rev-parse", "--short", "HEAD"),
        "remote": strip_credentials(_git(cwd, "config", "--get", "remote.origin.url")),
        "changed_files": len([l for l in lines[1:] if l.strip()]),
    }
