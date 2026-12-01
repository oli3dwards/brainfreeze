"""Shared test helpers. Synthetic data only."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from brainfreeze.config import Config


class TempDirCase(unittest.TestCase):
    """Gives each test a temp dir with a vault whose path has spaces and unicode."""

    def setUp(self):
        self._entrypoint = os.environ.pop("CLAUDE_CODE_ENTRYPOINT", None)
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.vault = self.tmp / "My Vault é"
        self.vault.mkdir()
        self.cfg = Config(vault_path=self.vault, data_dir=self.tmp / "data")

    def tearDown(self):
        self._tmp.cleanup()
        if self._entrypoint is not None:
            os.environ["CLAUDE_CODE_ENTRYPOINT"] = self._entrypoint


def git(cwd, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")
    return subprocess.run(["git", "-C", str(cwd), *args], check=True,
                          capture_output=True, text=True, env=env).stdout.strip()


def make_repo(path, branch="main"):
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q", "-b", branch)
    (path / "README.md").write_text("x\n")
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "init")
    return path


def write_jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        for r in records:
            f.write((r if isinstance(r, str) else json.dumps(r)) + "\n")
    return path


def assistant(tokens=1000, tools=(), text="", sidechain=False, model="claude-test"):
    """A synthetic assistant transcript record."""
    content = [{"type": "text", "text": text}] if text else []
    for name, inp in tools:
        content.append({"type": "tool_use", "name": name, "input": inp})
    return {"type": "assistant", "isSidechain": sidechain,
            "message": {"model": model, "content": content,
                        "usage": {"input_tokens": 10, "cache_read_input_tokens": tokens - 10,
                                  "cache_creation_input_tokens": 0, "output_tokens": 5}}}


def all_files(root):
    return sorted(str(p.relative_to(root)) for p in Path(root).rglob("*") if p.is_file())


def freeze_ok(tool_id="toolu_f"):
    """A successful freeze: the Bash tool_use plus its tool_result carrying the CLI's success line."""
    call = assistant(tools=[("Bash", {"command": "brainfreeze freeze <<'EOF'\n## Next step\nx\nEOF"})])
    call["message"]["content"][-1]["id"] = tool_id
    result = {"type": "user", "message": {"role": "user", "content": [{
        "type": "tool_result", "tool_use_id": tool_id, "is_error": False,
        "content": "Frozen app/main → x.md. Now type /clear."}]}}
    return [call, result]
