import time
from datetime import datetime, timezone

from brainfreeze import freeze as fz
from brainfreeze.vault import root
from tests.helpers import TempDirCase, all_files, make_repo

NOW = datetime(2026, 12, 1, 14, 30, tzinfo=timezone.utc)

GOOD = """## Goal
Ship the login page.

## Where we are
Form renders; validation half done. Checked Auth notes.

## Next step
Wire the submit button to POST /api/login and run the e2e test.

## Traps
Dev server caches env; restart it after editing .env.

## Do not redo
Tried client-side JWT parsing; rejected because the cookie is httpOnly.

## Done when
e2e login test passes.

## Links
[[Auth notes]]

## Log
- changed: added form
- failed: JWT parsing approach
- next: submit wiring
"""


class FreezeTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.repo = make_repo(self.tmp / "shop-app")

    def test_freeze_writes_lane_hub_log(self):
        res = fz.freeze(self.cfg, self.repo, GOOD, NOW)
        lane_text = res.lane_path.read_text()
        self.assertEqual(res.lane_path, root(self.cfg) / "projects/shop-app/lanes/main.md")
        self.assertIn("frozen: ", lane_text)
        self.assertIn("Project: [[shop-app]]", lane_text)
        self.assertIn("Wire the submit button", lane_text)
        self.assertNotIn("## Log", lane_text)
        hub = res.hub_path.read_text()
        self.assertEqual(res.hub_path, root(self.cfg) / "projects/shop-app/shop-app.md")
        self.assertIn("## Lanes", hub)
        self.assertIn("[[brainfreeze/projects/shop-app/lanes/main|main]]", hub)
        self.assertIn("Wire the submit button", hub)
        self.assertIn("## My notes", hub)
        log = res.log_path.read_text()
        self.assertEqual(res.log_path.name, "2026-12-01.md")
        self.assertIn("· freeze · lane: main", log)
        self.assertIn("failed: JWT parsing approach", log)
        self.assertIn("[[shop-app]]", log)

    def test_my_notes_survive_refreeze(self):
        res = fz.freeze(self.cfg, self.repo, GOOD, NOW)
        hub = res.hub_path.read_text()
        res.hub_path.write_text(hub + "\nMy own thoughts about pricing.\n")
        fz.freeze(self.cfg, self.repo, GOOD.replace("Ship the login page", "Ship v2"), NOW)
        hub2 = res.hub_path.read_text()
        self.assertIn("My own thoughts about pricing.", hub2)
        self.assertEqual(hub2.count("## My notes"), 1)

    def test_word_cap_refuses(self):
        long = GOOD.replace("Ship the login page.", "word " * 320)
        with self.assertRaises(fz.FreezeError) as cm:
            fz.freeze(self.cfg, self.repo, long, NOW)
        self.assertIn("the limit is 300", str(cm.exception))
        self.assertFalse((root(self.cfg) / "projects").exists())

    def test_missing_next_step_refuses(self):
        with self.assertRaises(fz.FreezeError):
            fz.freeze(self.cfg, self.repo, GOOD.replace("## Next step", "## Later"), NOW)

    def test_sanitises_code_and_secrets(self):
        md = GOOD.replace("Form renders;", "Form renders with key sk-abcdefghijklmnopqrstuvwx;\n```js\nx()\n```\n")
        res = fz.freeze(self.cfg, self.repo, md, NOW)
        text = res.lane_path.read_text()
        self.assertNotIn("sk-abcdefghij", text)
        self.assertNotIn("x()", text)

    def test_related_suggests_existing_titles_and_caps_at_5(self):
        for title in ["Auth notes", "Login", "Submit", "Pricing", "Checkout flow", "button", "env", "page"]:
            (self.vault / f"{title}.md").write_text("x")
        res = fz.freeze(self.cfg, self.repo, GOOD, NOW)
        hub = res.hub_path.read_text()
        related = hub.split("## Related", 1)[1].split("## My notes", 1)[0]
        lines = [l for l in related.splitlines() if l.startswith("- [[")]
        self.assertLessEqual(len(lines), 5)
        self.assertIn("- [[Login]] (suggested)", related)
        self.assertNotIn("[[Auth notes]] (suggested)", related)  # already linked
        self.assertNotIn("[[env]]", related)  # under 4 chars
        self.assertNotIn("[[Pricing]]", related)  # not mentioned

    def test_related_bounded_on_large_vault(self):
        big = self.vault / "notes"
        big.mkdir()
        for i in range(3000):
            (big / f"note number {i}.md").write_text("x")
        start = time.monotonic()
        fz.freeze(self.cfg, self.repo, GOOD, NOW)
        self.assertLess(time.monotonic() - start, 2.0)

    def test_two_quick_freezes_same_lane(self):
        fz.freeze(self.cfg, self.repo, GOOD, NOW)
        res = fz.freeze(self.cfg, self.repo, GOOD.replace("Ship the login page", "Ship it now"), NOW)
        text = res.lane_path.read_text()
        self.assertIn("Ship it now", text)
        self.assertTrue(text.rstrip().endswith("`"))  # footer intact => complete write
        self.assertEqual(res.log_path.read_text().count("· freeze · lane: main"), 2)

    def test_nothing_written_outside_root(self):
        (self.vault / "Daily.md").write_text("mine")
        before = [f for f in all_files(self.vault) if not f.startswith("brainfreeze/")]
        fz.freeze(self.cfg, self.repo, GOOD, NOW)
        after = [f for f in all_files(self.vault) if not f.startswith("brainfreeze/")]
        self.assertEqual(before, after)
        self.assertEqual((self.vault / "Daily.md").read_text(), "mine")

    def test_second_lane_listed_in_hub(self):
        from tests.helpers import git
        fz.freeze(self.cfg, self.repo, GOOD, NOW)
        git(self.repo, "checkout", "-q", "-b", "feat/pay")
        fz.freeze(self.cfg, self.repo, GOOD.replace("Wire the submit button", "Add Stripe"), NOW)
        hub = (root(self.cfg) / "projects/shop-app/shop-app.md").read_text()
        self.assertIn("lanes/feat__pay|feat__pay]]", hub)
        self.assertIn("lanes/main|main]]", hub)
        self.assertIn("Add Stripe", hub)
