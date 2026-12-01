import statistics
import time
from datetime import datetime, timedelta, timezone

from brainfreeze import freeze as fz
from brainfreeze.hooks import handle_breadcrumb, handle_session_start
from brainfreeze.thaw import thaw_block
from brainfreeze.vault import root
from tests.helpers import TempDirCase, assistant, git, make_repo, write_jsonl
from tests.test_freeze import GOOD

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


class ThawTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.repo = make_repo(self.tmp / "shop-app")

    def test_thaw_includes_lane_and_footer(self):
        fz.freeze(self.cfg, self.repo, GOOD, T0)
        block = thaw_block(self.cfg, self.repo, T0 + timedelta(hours=2))
        self.assertTrue(block.startswith("# brainfreeze · shop-app/main"))
        self.assertIn("Wire the submit button", block)
        self.assertIn("Do not redo", block)
        self.assertNotIn("tags:", block)  # frontmatter stripped
        self.assertIn("brainfreeze: shop-app/main · frozen 2h ago · /brainfreeze:find", block)

    def test_now_md_included_and_capped(self):
        (root(self.cfg)).mkdir(parents=True, exist_ok=True)
        (root(self.cfg) / "NOW.md").write_text("Priority: launch. " + "x" * 2000)
        fz.freeze(self.cfg, self.repo, GOOD, T0)
        block = thaw_block(self.cfg, self.repo, T0)
        self.assertIn("Priority: launch.", block)
        self.assertLess(block.count("x"), 700)

    def test_lanes_do_not_leak(self):
        fz.freeze(self.cfg, self.repo, GOOD.replace("Wire the submit button", "LANE-A-STEP"), T0)
        git(self.repo, "checkout", "-q", "-b", "feat/pay")
        fz.freeze(self.cfg, self.repo, GOOD.replace("Wire the submit button", "LANE-B-STEP")
                  .replace("Dev server caches env", "LANE-B-TRAP"), T0)
        block_b = thaw_block(self.cfg, self.repo, T0)
        self.assertIn("LANE-B-TRAP", block_b)
        git(self.repo, "checkout", "-q", "main")
        block_a = thaw_block(self.cfg, self.repo, T0)
        self.assertIn("# brainfreeze · shop-app/main", block_a)
        self.assertNotIn("LANE-B-TRAP", block_a)
        other = block_a.split("## Other lanes", 1)[1]
        self.assertIn("feat__pay", other)  # listed as a one-line summary only

    def test_breadcrumb_notice_only_when_newer(self):
        fz.freeze(self.cfg, self.repo, GOOD, T0)
        self.assertNotIn("Unfrozen work", thaw_block(self.cfg, self.repo, T0))
        t = write_jsonl(self.tmp / "s.jsonl", [assistant(tools=[("Edit", {})]), assistant(text="half-done refactor")])
        handle_breadcrumb(self.cfg, {"session_id": "s9", "transcript_path": str(t), "cwd": str(self.repo),
                                     "hook_event_name": "SessionEnd"}, T0 + timedelta(hours=1))
        block = thaw_block(self.cfg, self.repo, T0 + timedelta(hours=2))
        self.assertIn("## Unfrozen work", block)
        self.assertIn("half-done refactor", block)
        fz.freeze(self.cfg, self.repo, GOOD, T0 + timedelta(hours=3))
        self.assertNotIn("Unfrozen work", thaw_block(self.cfg, self.repo, T0 + timedelta(hours=4)))

    def test_breadcrumb_for_other_lane_not_shown(self):
        fz.freeze(self.cfg, self.repo, GOOD, T0)
        git(self.repo, "checkout", "-q", "-b", "other")
        t = write_jsonl(self.tmp / "s.jsonl", [assistant(tools=[("Edit", {})])])
        handle_breadcrumb(self.cfg, {"session_id": "s9", "transcript_path": str(t), "cwd": str(self.repo)},
                          T0 + timedelta(hours=1))
        git(self.repo, "checkout", "-q", "main")
        self.assertNotIn("Unfrozen work", thaw_block(self.cfg, self.repo, T0 + timedelta(hours=2)))

    def test_cap_respected_with_huge_inputs(self):
        self.cfg.inject_max_chars = 1500
        (root(self.cfg)).mkdir(parents=True, exist_ok=True)
        (root(self.cfg) / "NOW.md").write_text("n" * 600)
        fz.freeze(self.cfg, self.repo, GOOD.replace("Ship the login page.", "goal " * 250), T0)
        for i in range(8):
            git(self.repo, "checkout", "-q", "-b", f"l{i}")
            fz.freeze(self.cfg, self.repo, GOOD, T0)
        git(self.repo, "checkout", "-q", "main")
        block = thaw_block(self.cfg, self.repo, T0)
        self.assertLessEqual(len(block), 1500)
        self.assertIn("brainfreeze: shop-app/main", block)  # footer survives

    def test_no_lane_note_one_line(self):
        block = thaw_block(self.cfg, self.repo, T0)
        self.assertEqual(block, "brainfreeze: shop-app/main has no frozen state yet. "
                                "Run /brainfreeze:freeze before /clear.")

    def test_unconfigured_one_line(self):
        self.cfg.vault_path = None
        self.assertEqual(thaw_block(self.cfg, self.repo, T0),
                         "brainfreeze: not set up. Run /brainfreeze:setup <path to your vault>.")


class SessionStartTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.repo = make_repo(self.tmp / "shop-app")
        fz.freeze(self.cfg, self.repo, GOOD, T0)

    def test_session_start_json_shape(self):
        out = handle_session_start(self.cfg, {"cwd": str(self.repo), "source": "clear"}, T0)
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertIn("Wire the submit button", out["hookSpecificOutput"]["additionalContext"])

    def test_session_start_skips_subagent_and_sdk(self):
        self.assertEqual(handle_session_start(self.cfg, {"cwd": str(self.repo), "agent_id": "x"}, T0), {})
        t = write_jsonl(self.tmp / "sdk.jsonl", [{"type": "user", "entrypoint": "sdk-cli"}])
        self.assertEqual(handle_session_start(self.cfg, {"cwd": str(self.repo), "transcript_path": str(t)}, T0), {})

    def test_session_start_fast(self):
        times = []
        for _ in range(5):
            s = time.monotonic()
            handle_session_start(self.cfg, {"cwd": str(self.repo), "source": "startup"}, T0)
            times.append(time.monotonic() - s)
        self.assertLess(statistics.median(times), 0.3)


class SameNameRepoTests(TempDirCase):
    def test_worktree_shares_state(self):
        a = make_repo(self.tmp / "api")
        fz.freeze(self.cfg, a, GOOD, T0)
        wt = self.tmp / "api-wt"
        git(a, "worktree", "add", "-q", "-b", "x", str(wt))
        block = thaw_block(self.cfg, wt, T0)
        self.assertIn("api/x has no frozen state yet", block)  # same project key, its own lane
