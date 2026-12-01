"""Regression tests for findings from the independent pre-release reviews."""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from brainfreeze import freeze as fz
from brainfreeze import transcript as tr
from brainfreeze import vault
from brainfreeze.config import Config
from brainfreeze.hooks import handle_breadcrumb
from brainfreeze.thaw import thaw_block
from tests.helpers import TempDirCase, all_files, assistant, git, make_repo, write_jsonl
from tests.test_freeze import GOOD

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
BIN = Path(__file__).resolve().parents[1] / "bin" / "brainfreeze"


class ContainmentFixes(TempDirCase):
    def test_folder_cannot_escape_vault(self):
        for folder in ("../outside", "/abs/elsewhere", "a/../../b"):
            cfg = Config(vault_path=self.vault, folder=folder, data_dir=self.tmp / "d")
            with self.assertRaises(vault.ContainmentError, msg=folder):
                vault.write_text(cfg, vault.root(cfg) / "x.md", "x")
        self.assertFalse((self.tmp / "outside").exists())

    def test_symlinked_folder_pointing_outside_is_refused(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (self.vault / "brainfreeze").symlink_to(outside)
        with self.assertRaises(vault.ContainmentError):
            vault.write_text(self.cfg, vault.root(self.cfg) / "x.md", "x")
        self.assertEqual(all_files(outside), [])


class SecretFixes(TempDirCase):
    def test_remote_credentials_stripped(self):
        repo = make_repo(self.tmp / "app")
        git(repo, "remote", "add", "origin", "https://oauth2:SUPERSECRET@example.com/team/app.git")
        res = fz.freeze(self.cfg, repo, GOOD, T0)
        hub = res.hub_path.read_text()
        self.assertNotIn("SUPERSECRET", hub)
        self.assertIn("example.com/team/app.git", hub)

    def test_sanitiser_realistic_secrets(self):
        cases = {
            '{"api_key": "MYSECRET1234567890"}': "MYSECRET1234567890",
            "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcDEF123_-x": "eyJhbGci",
            "password: correct horse battery staple": "horse battery",
            "the JWT eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.sig_part-1 leaked": "eyJhbGci",
        }
        for text, secret in cases.items():
            self.assertNotIn(secret, vault.sanitise(text), text)

    def test_unclosed_fence_is_stripped(self):
        out = vault.sanitise("Before\n```python\nsecret_code()\nmore()\n")
        self.assertIn("Before", out)
        self.assertNotIn("secret_code", out)


class SameNameRepoFixes(TempDirCase):
    def test_same_basename_repos_do_not_overwrite(self):
        a = make_repo(self.tmp / "one" / "api")
        b = make_repo(self.tmp / "two" / "api")
        fz.freeze(self.cfg, a, GOOD.replace("Wire the submit button", "STEP-A"), T0)
        fz.freeze(self.cfg, b, GOOD.replace("Wire the submit button", "STEP-B"), T0)
        self.assertIn("STEP-A", thaw_block(self.cfg, a, T0))
        self.assertNotIn("STEP-B", thaw_block(self.cfg, a, T0))
        self.assertIn("STEP-B", thaw_block(self.cfg, b, T0))

    def test_moved_repo_keeps_its_key(self):
        a = make_repo(self.tmp / "old" / "api")
        fz.freeze(self.cfg, a, GOOD.replace("Wire the submit button", "STEP-A"), T0)
        moved = self.tmp / "new" / "api"
        moved.parent.mkdir()
        a.rename(moved)
        self.assertIn("STEP-A", thaw_block(self.cfg, moved, T0))


class FreezeDetectionFixes(TempDirCase):
    def _freeze_call(self, ok: bool):
        call = assistant(tools=[("Bash", {"command": "brainfreeze freeze <<'EOF'\n## Next step\nx\nEOF"})])
        call["message"]["content"][-1]["id"] = "toolu_1"
        result = {"type": "user", "message": {"role": "user", "content": [{
            "type": "tool_result", "tool_use_id": "toolu_1", "is_error": not ok,
            "content": "Frozen app/main → x.md. Now type /clear." if ok else
            "brainfreeze: Lane note is 400 words; the limit is 300."}]}}
        return [call, result]

    def test_failed_freeze_does_not_count(self):
        recs = [assistant(tools=[("Edit", {})]), *self._freeze_call(ok=False)]
        self.assertTrue(tr.work_since_last_freeze(recs))

    def test_successful_freeze_counts(self):
        recs = [assistant(tools=[("Edit", {})]), *self._freeze_call(ok=True)]
        self.assertFalse(tr.work_since_last_freeze(recs))


class LargeTranscriptFixes(TempDirCase):
    def test_oversized_transcript_reads_tail(self):
        p = write_jsonl(self.tmp / "big.jsonl",
                        [assistant(text="x" * 500) for _ in range(50)] + [assistant(tools=[("Edit", {})])])
        recs = list(tr.read_records(p, max_bytes=2000))
        self.assertTrue(recs)
        self.assertTrue(tr.work_since_last_freeze(recs))


class BreadcrumbDedupFixes(TempDirCase):
    def test_precompact_then_sessionend_counts_one_session(self):
        repo = make_repo(self.tmp / "app")
        fz.freeze(self.cfg, repo, GOOD, T0)
        t = write_jsonl(self.tmp / "s.jsonl", [assistant(tools=[("Edit", {})]), assistant(text="wip")])
        for event, dt in (("PreCompact", 1), ("SessionEnd", 2)):
            handle_breadcrumb(self.cfg, {"session_id": "same", "transcript_path": str(t), "cwd": str(repo),
                                         "hook_event_name": event}, T0 + timedelta(hours=dt))
        block = thaw_block(self.cfg, repo, T0 + timedelta(hours=3))
        self.assertIn("1 session(s) ended", block)


class SetupArgFixes(TempDirCase):
    def test_setup_vault_path_with_spaces_unquoted(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "BRAINFREEZE_"))}
        env["HOME"] = str(self.tmp / "home")
        parts = str(self.vault).split(" ")  # "My Vault é" arrives as separate argv items
        r = subprocess.run([sys.executable, str(BIN), "setup", *parts], capture_output=True, text=True,
                           env=env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        cfg = json.loads((self.tmp / "home" / ".config" / "brainfreeze" / "config.json").read_text())
        self.assertEqual(Path(cfg["vault_path"]), self.vault.resolve())

    def test_setup_rejects_escaping_folder(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "BRAINFREEZE_"))}
        env["HOME"] = str(self.tmp / "home")
        r = subprocess.run([sys.executable, str(BIN), "setup", str(self.vault), "--folder", "../x"],
                           capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(r.returncode, 1)
