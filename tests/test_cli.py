import json
import os
import subprocess
import sys
from pathlib import Path

from tests.helpers import TempDirCase, make_repo
from tests.test_freeze import GOOD

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "bin" / "brainfreeze"


class CliTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("XDG_", "BRAINFREEZE_", "CLAUDE_PLUGIN_"))}
        self.env["HOME"] = str(self.home)
        self.repo = make_repo(self.tmp / "shop-app")

    def run_cli(self, *args, stdin="", cwd=None):
        return subprocess.run([sys.executable, str(BIN), *args], input=stdin, capture_output=True,
                              text=True, env=self.env, cwd=str(cwd or self.tmp), timeout=30)

    def setup_vault(self):
        r = self.run_cli("setup", str(self.vault))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def test_hook_never_fails(self):
        for event in ("session-start", "prompt-submit", "session-end", "pre-compact", "nonsense"):
            r = self.run_cli("hook", event, stdin="garbage {")
            self.assertEqual(r.returncode, 0, event)
            self.assertEqual(r.stderr, "", event)

    def test_setup_prints_snippets_and_writes_only_its_files(self):
        (self.vault / "Daily.md").write_text("mine")
        r = self.setup_vault()
        self.assertIn('"statusLine"', r.stdout)
        self.assertIn("AGENTS.md", r.stdout)
        cfg = json.loads((self.home / ".config" / "brainfreeze" / "config.json").read_text())
        self.assertEqual(Path(cfg["vault_path"]), self.vault.resolve())
        self.assertTrue((self.vault / "brainfreeze" / "README.md").exists())
        self.assertEqual((self.vault / "Daily.md").read_text(), "mine")
        self.assertFalse((self.home / ".claude").exists())  # never touches Claude settings

    def test_setup_rejects_missing_vault(self):
        r = self.run_cli("setup", str(self.tmp / "nope"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a folder", r.stderr)

    def test_end_to_end_freeze_thaw(self):
        self.setup_vault()
        r = self.run_cli("freeze", stdin=GOOD, cwd=self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Now type /clear.", r.stdout)
        r = self.run_cli("hook", "session-start",
                         stdin=json.dumps({"cwd": str(self.repo), "source": "clear", "session_id": "x"}))
        out = json.loads(r.stdout)
        self.assertIn("Wire the submit button", out["hookSpecificOutput"]["additionalContext"])
        r = self.run_cli("thaw", cwd=self.repo)
        self.assertIn("Wire the submit button", r.stdout)

    def test_freeze_error_exit_code(self):
        self.setup_vault()
        r = self.run_cli("freeze", stdin="## Goal\nno next step", cwd=self.repo)
        self.assertEqual(r.returncode, 1)
        self.assertIn("Next step", r.stderr)

    def test_session_start_writes_launcher(self):
        self.setup_vault()
        self.run_cli("freeze", stdin=GOOD, cwd=self.repo)
        self.run_cli("hook", "session-start", stdin=json.dumps({"cwd": str(self.repo)}))
        launcher = self.home / ".local" / "state" / "brainfreeze" / "bin" / "brainfreeze"
        self.assertTrue(os.access(launcher, os.X_OK))
        r = subprocess.run([str(launcher), "thaw"], capture_output=True, text=True, env=self.env,
                           cwd=str(self.repo), timeout=30)
        self.assertIn("Wire the submit button", r.stdout)

    def test_find_and_report_commands(self):
        self.setup_vault()
        (self.vault / "Pricing.md").write_text("pricing ideas")
        self.assertIn("Pricing.md", self.run_cli("find", "pricing").stdout)
        r = self.run_cli("report", "--days", "3", "--projects-dir", str(self.tmp / "none"))
        self.assertEqual(r.returncode, 0)
        self.assertIn("No sessions", r.stdout)

    def test_statusline_command(self):
        payload = {"session_id": "s", "context_window": {"used_percentage": 40, "context_window_size": 200000,
                   "current_usage": {"input_tokens": 80000}}}
        r = self.run_cli("statusline", stdin=json.dumps(payload))
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "🧊 40% +0k")
        self.assertEqual(self.run_cli("statusline", stdin="junk").returncode, 0)
