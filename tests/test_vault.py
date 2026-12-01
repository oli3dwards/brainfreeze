import json
from pathlib import Path

from brainfreeze import vault
from brainfreeze.config import Config, load_config
from tests.helpers import TempDirCase, all_files


class ConfigTests(TempDirCase):
    def test_config_precedence(self):
        home = self.tmp / "home"
        cfg_file = home / ".config" / "brainfreeze" / "config.json"
        cfg_file.parent.mkdir(parents=True)
        cfg_file.write_text(json.dumps({"vault_path": "/from/file", "folder": "filefolder",
                                        "nudge_percent": 70}))
        env = {"HOME": str(home)}
        c = load_config(env)
        self.assertEqual(c.vault_path, Path("/from/file"))
        self.assertEqual(c.folder, "filefolder")
        self.assertEqual(c.nudge_percent, 70)
        self.assertEqual(c.nudge_growth_tokens, 100000)  # default

        env["BRAINFREEZE_VAULT_PATH"] = "/from/env"
        self.assertEqual(load_config(env).vault_path, Path("/from/env"))

        env["CLAUDE_PLUGIN_OPTION_VAULT_PATH"] = "/from/plugin"
        self.assertEqual(load_config(env).vault_path, Path("/from/plugin"))

        env["CLAUDE_PLUGIN_OPTION_VAULT_PATH"] = ""  # empty plugin option is ignored
        self.assertEqual(load_config(env).vault_path, Path("/from/env"))

    def test_unconfigured_has_no_vault(self):
        c = load_config({"HOME": str(self.tmp / "nohome")})
        self.assertIsNone(c.vault_path)
        self.assertEqual(c.folder, "brainfreeze")
        self.assertEqual(c.inject_max_chars, 6000)
        self.assertTrue(c.breadcrumb_excerpt)

    def test_data_dir_is_stable_across_entry_points(self):
        # hooks get CLAUDE_PLUGIN_DATA, the statusline and skill Bash calls do not: all must agree
        c = load_config({"HOME": str(self.tmp), "CLAUDE_PLUGIN_DATA": str(self.tmp / "pd")})
        self.assertEqual(c.data_dir, self.tmp / ".local" / "state" / "brainfreeze")
        c = load_config({"HOME": str(self.tmp), "XDG_STATE_HOME": str(self.tmp / "st")})
        self.assertEqual(c.data_dir, self.tmp / "st" / "brainfreeze")

    def test_boolean_option_parsing(self):
        c = load_config({"HOME": str(self.tmp), "BRAINFREEZE_BREADCRUMB_EXCERPT": "false"})
        self.assertFalse(c.breadcrumb_excerpt)


class VaultWriteTests(TempDirCase):
    def test_write_inside_root_with_spaces_and_unicode(self):
        p = vault.root(self.cfg) / "projects" / "café app" / "note é.md"
        vault.write_text(self.cfg, p, "hello\n")
        self.assertEqual(p.read_text(), "hello\n")
        vault.append_text(self.cfg, p, "more\n")
        self.assertEqual(p.read_text(), "hello\nmore\n")

    def test_write_outside_root_raises(self):
        bad = vault.root(self.cfg) / ".." / "escape.md"
        with self.assertRaises(vault.ContainmentError):
            vault.write_text(self.cfg, bad, "x")
        with self.assertRaises(vault.ContainmentError):
            vault.append_text(self.cfg, self.vault / "users-own-note.md", "x")
        self.assertEqual(all_files(self.vault), [])

    def test_atomic_write_leaves_no_temp_files(self):
        p = vault.root(self.cfg) / "a.md"
        for i in range(5):
            vault.write_text(self.cfg, p, f"v{i}")
        self.assertEqual(all_files(vault.root(self.cfg)), ["a.md"])
        self.assertEqual(p.read_text(), "v4")


class SanitiseTests(TempDirCase):
    def test_sanitise_strips_code_and_secrets(self):
        text = ("We fixed the login flow.\n```python\nprint('secret code')\n```\n"
                "Key was sk-abcdefghijklmnopqrstuvwxyz123 and AKIAABCDEFGHIJKLMNOP.\n"
                "api_key = hunter2hunter2\n<private>my diary</private>\nDone.")
        out = vault.sanitise(text)
        self.assertIn("We fixed the login flow.", out)
        self.assertIn("Done.", out)
        self.assertIn("[code omitted]", out)
        for gone in ("print('secret code')", "sk-abcdefghij", "AKIAABCDEFGHIJKLMNOP",
                     "hunter2", "my diary"):
            self.assertNotIn(gone, out)

    def test_sanitise_keeps_inline_code_and_wikilinks(self):
        out = vault.sanitise("Run `make test` then see [[Auth notes]].")
        self.assertEqual(out, "Run `make test` then see [[Auth notes]].")


class ErrorLogTests(TempDirCase):
    def test_log_error_one_line_no_payload(self):
        vault.log_error(self.cfg, "session-start", ValueError("payload with secrets"))
        log = (self.cfg.data_dir / "errors.log").read_text()
        self.assertEqual(len(log.strip().splitlines()), 1)
        self.assertIn("session-start ValueError", log)
        self.assertNotIn("payload with secrets", log)
