"""Freeze: write the lane note, refresh the project hub, append to the day's log."""
import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import List, NamedTuple, Optional

from brainfreeze import vault
from brainfreeze.config import Config
from brainfreeze.project import git_info, locate_full

WORD_LIMIT = 300
RELATED_LIMIT = 5
WALK_LIMIT = 20000
SKIP_DIRS = {".obsidian", ".git", ".trash", "node_modules"}


class FreezeError(Exception):
    pass


class FreezeResult(NamedTuple):
    lane_path: Path
    hub_path: Path
    log_path: Path


# --- paths -----------------------------------------------------------------

def project_dir(cfg: Config, key: str) -> Path:
    return vault.root(cfg) / "projects" / key


def lane_note_path(cfg: Config, key: str, lane: str) -> Path:
    return project_dir(cfg, key) / "lanes" / f"{lane}.md"


def hub_path(cfg: Config, key: str) -> Path:
    return project_dir(cfg, key) / f"{key}.md"


def log_path(cfg: Config, key: str, day: str) -> Path:
    return project_dir(cfg, key) / "log" / f"{day}.md"


def resolve_key(cfg: Config, base_key: str, main: Optional[Path]) -> str:
    """Give a different repo that shares a folder name its own key, so neither overwrites the other.

    A hub whose recorded repo no longer exists is treated as moved, and is reused.
    An explicit `.brainfreeze` override is always honoured as written.
    """
    if main is None or (main / ".brainfreeze").is_file():
        return base_key
    digest = hashlib.sha1(str(main).encode()).hexdigest()[:6]
    for key in (base_key, f"{base_key}-{digest}"):
        try:
            recorded = frontmatter(hub_path(cfg, key).read_text(encoding="utf-8")).get("repo_path")
        except OSError:
            return key  # no hub yet: free to use
        if not recorded or Path(str(recorded)) == main or not Path(str(recorded)).exists():
            return key
    return f"{base_key}-{digest}"


def lane_link(cfg: Config, key: str, lane: str) -> str:
    return f"[[{cfg.folder}/projects/{key}/lanes/{lane}|{lane}]]"


# --- small parsers shared with thaw ----------------------------------------

def frontmatter(text: str) -> dict:
    """Parse the simple `key: <json value>` frontmatter brainfreeze writes."""
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 4)
    out = {}
    for line in text[4:end if end != -1 else 0].splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            try:
                out[k.strip()] = json.loads(v)
            except ValueError:
                out[k.strip()] = v.strip()
    return out


def body(text: str) -> str:
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end != -1:
            return text[end + 4:].lstrip("\n")
    return text


def section(md: str, heading: str) -> str:
    m = re.search(rf"(?ms)^##\s+{re.escape(heading)}\s*$\n(.*?)(?=^##\s|\Z)", md)
    return m.group(1).strip() if m else ""


def first_line(text: str, limit: int = 120) -> str:
    for line in text.splitlines():
        line = line.strip().lstrip("-* ").strip()
        if line:
            return line if len(line) <= limit else line[: limit - 1] + "…"
    return ""


def _fm(values: dict) -> str:
    return "---\n" + "\n".join(f"{k}: {json.dumps(v)}" for k, v in values.items()) + "\n---\n"


# --- related suggestions ---------------------------------------------------

def _norm(s: str) -> str:
    return " " + re.sub(r"[^0-9a-z]+", " ", s.lower()).strip() + " "


def related(cfg: Config, text: str) -> List[str]:
    base = vault.root(cfg).resolve()
    linked = {_norm(m.split("|")[0].split("#")[0].split("/")[-1]).strip()
              for m in re.findall(r"\[\[([^\]]+)\]\]", text)}
    hay = _norm(text)
    hits = []
    seen = 0
    for dirpath, dirnames, filenames in os.walk(cfg.vault_path):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")
                       and Path(dirpath, d).resolve() != base]
        for name in filenames:
            if not name.endswith(".md"):
                continue
            seen += 1
            if seen > WALK_LIMIT:
                break
            stem = name[:-3]
            n = _norm(stem)
            if len(n.strip()) < 4 or n.strip() in linked:
                continue
            if n in hay:
                try:
                    hits.append((os.path.getmtime(os.path.join(dirpath, name)), stem))
                except OSError:
                    pass
        if seen > WALK_LIMIT:
            break
    hits.sort(reverse=True)
    out, dedup = [], set()
    for _, stem in hits:
        if stem.lower() not in dedup:
            dedup.add(stem.lower())
            out.append(stem)
        if len(out) == RELATED_LIMIT:
            break
    return out


# --- hub -------------------------------------------------------------------

def _lane_entries(cfg: Config, key: str):
    lanes_dir = project_dir(cfg, key) / "lanes"
    entries = []
    for p in sorted(lanes_dir.glob("*.md")) if lanes_dir.is_dir() else []:
        try:
            text = p.read_text(encoding="utf-8")
        except OSError:
            continue
        fm = frontmatter(text)
        entries.append((str(fm.get("frozen", "")), p.stem, first_line(section(body(text), "Next step"))))
    entries.sort(reverse=True)
    return entries


_MY_NOTES = re.compile(r"(?im)^#{1,6}[ \t]*my notes[ \t]*$")
_RELATED = re.compile(r"(?m)^## Related[ \t]*$")


def _user_part(cfg: Config, path: Path, old: str) -> str:
    """Everything the user wrote in the hub, however they edited the heading."""
    m = _MY_NOTES.search(old)
    if m:
        return "## My notes" + old[m.end():]
    r = _RELATED.search(old)
    if r:
        nxt = re.search(r"(?m)^#{1,6} ", old[r.end():])
        return old[r.end() + nxt.start():] if nxt else "## My notes\n\n"
    # Unrecognised hub: keep a copy rather than lose anything.
    backup = path.with_name(f"{path.stem}.backup-{datetime.now().strftime('%Y%m%d%H%M%S')}.md")
    vault.write_text(cfg, backup, old)
    return "## My notes\n\n"


def write_hub(cfg: Config, key: str, info: dict, checkout: Path, suggestions: List[str]) -> Path:
    path = hub_path(cfg, key)
    mine = "## My notes\n\n"
    if path.exists():
        mine = _user_part(cfg, path, path.read_text(encoding="utf-8"))
    lanes = "\n".join(f"- {lane_link(cfg, key, ln)} · frozen {fr[:10]} · next: {nx}"
                      for fr, ln, nx in _lane_entries(cfg, key)) or "- none yet"
    rel = "\n".join(f"- [[{s}]] (suggested)" for s in suggestions) or "- none yet"
    text = (_fm({"type": "brainfreeze-project", "project": key, "repo_path": str(checkout),
                 "remote": info.get("remote", ""), "tags": ["brainfreeze/project"]})
            + f"# {key}\n\n_Maintained by brainfreeze. Write your own notes under **My notes**; "
              "they are never overwritten._\n\n"
            + f"## Lanes\n{lanes}\n\n## Related\n{rel}\n\n" + mine)
    if not text.endswith("\n"):
        text += "\n"
    vault.write_text(cfg, path, text)
    return path


# --- freeze ----------------------------------------------------------------

def _split(markdown: str):
    parts = re.split(r"(?m)^##\s+Log\s*$", markdown, maxsplit=1)
    return parts[0].strip(), (parts[1].strip() if len(parts) > 1 else "")


def _words(md: str) -> int:
    return sum(len(l.split()) for l in md.splitlines() if not l.lstrip().startswith("#"))


def freeze(cfg: Config, cwd: Path, markdown: str, now: datetime) -> FreezeResult:
    if cfg.vault_path is None:
        raise FreezeError("brainfreeze is not set up. Run /brainfreeze:setup <path to your vault>.")
    if not Path(cfg.vault_path).is_dir():
        raise FreezeError(f"Your vault folder {cfg.vault_path} was not found. If you moved it, "
                          "run /brainfreeze:setup <new path>.")
    lane_md, log_md = _split(markdown)
    if not section(lane_md, "Next step"):
        raise FreezeError("The freeze needs a '## Next step' section with the exact next action.")
    n = _words(lane_md)
    if n > WORD_LIMIT:
        raise FreezeError(f"Lane note is {n} words; the limit is {WORD_LIMIT}. Trim it and run again.")
    cwd = Path(cwd)
    (base_key, ln, main), info = locate_full(cwd), git_info(cwd)
    key = resolve_key(cfg, base_key, main)
    lane_md, log_md = vault.sanitise(lane_md), vault.sanitise(log_md)
    if section(lane_md, "Next step").strip() in ("", "[code omitted]"):
        raise FreezeError("The Next step was lost when code blocks were stripped. Write commands in "
                          "inline backticks, not fenced code blocks, and run it again.")
    stamp = now.isoformat(timespec="seconds")

    lane_path = lane_note_path(cfg, key, ln)
    footer = (f"Frozen {now.strftime('%Y-%m-%d %H:%M %Z').strip()} · branch `{info['branch'] or 'n/a'}` · "
              f"commit `{info['commit'] or 'n/a'}` · `{cwd}`")
    vault.write_text(cfg, lane_path,
                     _fm({"type": "brainfreeze-lane", "project": key, "lane": ln, "frozen": stamp,
                          "branch": info["branch"], "commit": info["commit"], "checkout": str(cwd),
                          "tags": ["brainfreeze/lane"]})
                     + f"Project: [[{key}]]\n\n{lane_md}\n\n{footer}\n")

    day = now.strftime("%Y-%m-%d")
    lp = log_path(cfg, key, day)
    if not lp.exists():
        vault.append_text(cfg, lp, _fm({"type": "brainfreeze-log", "project": key, "date": day,
                                        "tags": ["brainfreeze/log"]}) + f"# {key} · {day}\n")
    vault.append_text(cfg, lp, f"\n### {now.strftime('%H:%M')} · freeze · lane: {ln}\n"
                               f"- at: {stamp}\n{log_md}\n\n[[{key}]] · {lane_link(cfg, key, ln)}\n")

    hub = write_hub(cfg, key, info, main or cwd, related(cfg, lane_md))
    return FreezeResult(lane_path, hub, lp)
