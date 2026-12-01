"""brainfreeze command line. Hooks and skills are thin callers of this."""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from brainfreeze.config import load_config, save_config, state_dir
from brainfreeze import vault

ROOT = Path(__file__).resolve().parents[1]
VAULT_README = """# brainfreeze

This folder is written by [brainfreeze](https://github.com/oli3dwards/brainfreeze).

- `projects/<project>/<project>.md`: the project hub. Write your own notes under **My notes**;
  brainfreeze never overwrites that section.
- `projects/<project>/lanes/<branch>.md`: the frozen state of one branch, overwritten on each freeze.
- `projects/<project>/log/<date>.md`: an append-only log of freezes and breadcrumbs.
- `NOW.md` (optional, yours): a few lines about your current priorities, shown at every session start.

brainfreeze never writes anywhere else in your vault.
"""


def now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


def launcher_path() -> Path:
    return state_dir() / "bin" / "brainfreeze"


def ensure_launcher() -> Path:
    """A stable path to the current plugin version, for the statusline, skills and Codex."""
    path = launcher_path()
    content = f'#!/bin/sh\nexec python3 "{ROOT / "bin" / "brainfreeze"}" "$@"\n'
    try:
        if not path.exists() or path.read_text() != content:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(content)
            tmp.chmod(0o755)
            tmp.replace(path)
    except OSError:
        pass
    return path


def cmd_setup(args) -> int:
    vault_path = Path(" ".join(args.vault)).expanduser()  # tolerate an unquoted path with spaces
    if not vault.valid_folder(args.folder):
        print(f"brainfreeze: --folder must be a relative folder inside the vault, not {args.folder!r}.",
              file=sys.stderr)
        return 1
    if not vault_path.is_dir():
        print(f"brainfreeze: {vault_path} is not a folder. Pass the path to your Obsidian vault.", file=sys.stderr)
        return 1
    cfg_file = save_config(vault_path, args.folder)
    cfg = load_config()
    readme = vault.root(cfg) / "README.md"
    if not readme.exists():
        vault.write_text(cfg, readme, VAULT_README)
    launcher = ensure_launcher()
    print(f"""brainfreeze is set up.
  Vault:  {cfg.vault_path}
  Folder: {vault.root(cfg)}
  Config: {cfg_file}

Optional, recommended: show context usage in your status bar (it makes the nudge exact).
Add this to ~/.claude/settings.json:
  "statusLine": {{"type": "command", "command": "{launcher} statusline"}}
Already have a status line? Keep it and append brainfreeze's segment:
  "statusLine": {{"type": "command", "command": "{launcher} statusline --wrap '<your current command>'"}}

Optional, Codex: add this to AGENTS.md:
  At the start of a task, run `{launcher} thaw` and read its output.
  Before you finish, save state by piping a note with the sections Goal, Where we are,
  Next step, Traps, Do not redo, Done when, Links (and an optional Log section) into
  `{launcher} freeze`.

Daily loop: /brainfreeze:freeze, then /clear. The next session starts with your state.""")
    return 0


def cmd_freeze(args) -> int:
    from brainfreeze.freeze import FreezeError, freeze
    cfg = load_config()
    try:
        res = freeze(cfg, Path(args.cwd or os.getcwd()), sys.stdin.read(), now())
    except (FreezeError, vault.ContainmentError, OSError) as e:
        print(f"brainfreeze: {e}", file=sys.stderr)
        return 1
    print(f"Frozen {res.lane_path.parent.parent.name}/{res.lane_path.stem} → {res.lane_path}. Now type /clear.")
    return 0


def cmd_thaw(args) -> int:
    from brainfreeze.thaw import thaw_block
    print(thaw_block(load_config(), Path(args.cwd or os.getcwd()), now()))
    return 0


def cmd_find(args) -> int:
    from brainfreeze.find import find
    print(find(load_config(), " ".join(args.query), now()))
    return 0


def cmd_report(args) -> int:
    from brainfreeze.report import report
    projects = Path(args.projects_dir).expanduser() if args.projects_dir else Path.home() / ".claude" / "projects"
    print(report(projects, args.days, now()))
    return 0


def cmd_statusline(args) -> int:
    from brainfreeze.statusline import statusline
    try:
        data = json.loads(sys.stdin.read() or "{}")
        data = data if isinstance(data, dict) else {}
    except ValueError:
        data = {}
    try:
        print(statusline(data, load_config(), args.wrap, now()))
    except Exception:  # a broken statusline must never break the terminal
        print("🧊 –")
    return 0


def cmd_hook(args) -> int:
    cfg = load_config()
    try:
        raw = sys.stdin.read()
        try:
            payload = json.loads(raw or "{}")
        except ValueError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        from brainfreeze import hooks
        out = None
        if args.event == "session-start":
            ensure_launcher()
            out = hooks.handle_session_start(cfg, payload, now())
        elif args.event == "prompt-submit":
            out = hooks.handle_prompt_submit(cfg, payload, now())
        elif args.event in ("session-end", "pre-compact"):
            hooks.handle_breadcrumb(cfg, payload, now())
        if out:
            print(json.dumps(out))
    except Exception as e:  # hooks must never fail the session
        vault.log_error(cfg, f"hook:{args.event}", e)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="brainfreeze", description="Freeze session state into your vault, /clear, thaw.")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup", help="point brainfreeze at your vault")
    s.add_argument("vault", nargs="+")
    s.add_argument("--folder", default="brainfreeze")
    s.set_defaults(fn=cmd_setup)
    s = sub.add_parser("freeze", help="save state from stdin Markdown")
    s.add_argument("--cwd")
    s.set_defaults(fn=cmd_freeze)
    s = sub.add_parser("thaw", help="print the state block for this checkout")
    s.add_argument("--cwd")
    s.set_defaults(fn=cmd_thaw)
    s = sub.add_parser("find", help="search the vault")
    s.add_argument("query", nargs="+")
    s.set_defaults(fn=cmd_find)
    s = sub.add_parser("report", help="token report for recent sessions")
    s.add_argument("--days", type=int, default=7)
    s.add_argument("--projects-dir")
    s.set_defaults(fn=cmd_report)
    s = sub.add_parser("statusline", help="status bar segment (reads Claude Code statusline JSON)")
    s.add_argument("--wrap")
    s.set_defaults(fn=cmd_statusline)
    s = sub.add_parser("hook", help="Claude Code hook entry point")
    s.add_argument("event")
    s.set_defaults(fn=cmd_hook)
    args = p.parse_args(argv)
    return args.fn(args)
