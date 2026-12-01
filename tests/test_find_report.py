import os
import time
from datetime import datetime, timezone

from brainfreeze.find import find
from brainfreeze.report import report
from tests.helpers import TempDirCase, assistant, freeze_ok, write_jsonl

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


class FindTests(TempDirCase):
    def test_find_ranks_title_match_first(self):
        (self.vault / "Auth design.md").write_text("# Auth design\nWe use cookies for auth.")
        (self.vault / "Misc.md").write_text("Mentions auth once.")
        (self.vault / ".obsidian").mkdir()
        (self.vault / ".obsidian" / "auth.md").write_text("auth auth auth")
        out = find(self.cfg, "auth", NOW)
        lines = out.splitlines()
        self.assertEqual(lines[0], "## Top matches (auth)")
        self.assertTrue(lines[1].startswith("1. Auth design.md"))
        self.assertIn("Misc.md", out)
        self.assertNotIn(".obsidian", out)
        self.assertIn("> # Auth design", out)

    def test_find_no_matches(self):
        (self.vault / "a.md").write_text("nothing here")
        self.assertEqual(find(self.cfg, "zebra", NOW), "## Top matches (zebra)\n_no matches_")

    def test_find_limit(self):
        for i in range(20):
            (self.vault / f"n{i}.md").write_text("pricing")
        out = find(self.cfg, "pricing", NOW)
        self.assertEqual(len([l for l in out.splitlines() if l[:1].isdigit()]), 8)

    def test_find_bounded_on_large_vault(self):
        d = self.vault / "many"
        d.mkdir()
        for i in range(3000):
            (d / f"note {i}.md").write_text("ordinary words about nothing in particular\n" * 5)
        start = time.monotonic()
        find(self.cfg, "particular words", NOW)
        self.assertLess(time.monotonic() - start, 3.0)

    def test_find_unconfigured(self):
        self.cfg.vault_path = None
        self.assertIn("not set up", find(self.cfg, "x", NOW))


class ReportTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.projects = self.tmp / "projects"
        cwd = {"type": "user", "cwd": "/work/shop-app"}
        write_jsonl(self.projects / "-work-shop-app" / "a.jsonl",
                    [cwd, assistant(80000), assistant(300000), assistant(120000)])
        write_jsonl(self.projects / "-work-shop-app" / "b.jsonl",
                    [cwd, assistant(90000), assistant(150000), *freeze_ok()])
        old = write_jsonl(self.projects / "-work-old" / "c.jsonl", [cwd, assistant(1)])
        t = NOW.timestamp() - 30 * 86400
        os.utime(old, (t, t))
        (self.projects / "-work-shop-app" / "broken.jsonl").write_text("garbage\n")

    def test_report_table_and_totals(self):
        out = report(self.projects, 7, NOW)
        self.assertIn("| shop-app | 80k | 300k | 3 | no |", out)
        self.assertIn("| shop-app | 90k | 150k | 3 | yes |", out)  # the freeze is a turn
        self.assertIn("Sessions: 2 · median start 85k · median peak 225k · frozen 50%", out)
        self.assertLessEqual(len(out.splitlines()), 40)

    def test_report_skips_unreadable_and_old(self):
        out = report(self.projects, 7, NOW)
        self.assertNotIn("broken", out)
        self.assertEqual(out.count("| shop-app |"), 2)

    def test_report_empty(self):
        self.assertIn("No sessions", report(self.tmp / "none", 7, NOW))


class ReportSdkTests(TempDirCase):
    def test_report_excludes_sdk_sessions(self):
        p = self.tmp / "projects"
        write_jsonl(p / "x" / "auto.jsonl", [{"type": "user", "cwd": "/w/bot", "entrypoint": "sdk-cli"}, assistant(5000)])
        write_jsonl(p / "x" / "me.jsonl", [{"type": "user", "cwd": "/w/app"}, assistant(5000)])
        out = report(p, 7, datetime.now(timezone.utc))
        self.assertNotIn("| bot |", out)
        self.assertIn("| app |", out)
