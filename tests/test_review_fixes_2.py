"""Regression tests for the second (Opus) pre-release review."""
import json
import shutil
from datetime import datetime, timedelta, timezone

from brainfreeze import freeze as fz
from brainfreeze import transcript as tr
from brainfreeze import vault
from brainfreeze.hooks import handle_breadcrumb, handle_prompt_submit, handle_session_start
from brainfreeze.project import locate
from brainfreeze.statusline import statusline
from brainfreeze.thaw import thaw_block
from tests.helpers import TempDirCase, all_files, assistant, freeze_ok, git, make_repo, write_jsonl
from tests.test_freeze import GOOD

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
REAL_MODEL = "claude-opus-5-5"


class SdkGuardFixes(TempDirCase):
    def test_sdk_entrypoint_env_skips_session_start(self):
        repo = make_repo(self.tmp / "app")
        fz.freeze(self.cfg, repo, GOOD, T0)
        for ep in ("sdk-cli", "sdk-ts", "sdk-py"):
            out = handle_session_start(self.cfg, {"cwd": str(repo), "source": "startup"}, T0,
                                       env={"CLAUDE_CODE_ENTRYPOINT": ep})
            self.assertEqual(out, {}, ep)
        out = handle_session_start(self.cfg, {"cwd": str(repo)}, T0, env={"CLAUDE_CODE_ENTRYPOINT": "cli"})
        self.assertIn("Wire the submit button", out["hookSpecificOutput"]["additionalContext"])

    def test_headless_opt_in(self):
        repo = make_repo(self.tmp / "app")
        fz.freeze(self.cfg, repo, GOOD, T0)
        out = handle_session_start(self.cfg, {"cwd": str(repo)}, T0,
                                   env={"CLAUDE_CODE_ENTRYPOINT": "sdk-cli", "BRAINFREEZE_HEADLESS": "1"})
        self.assertIn("Wire the submit button", out["hookSpecificOutput"]["additionalContext"])

    def test_transcript_sdk_variants(self):
        for ep in ("sdk-ts", "sdk-py"):
            self.assertTrue(tr.is_sdk([{"entrypoint": ep}]))


class NudgeWindowFixes(TempDirCase):
    def payload(self, tokens, sid="s1"):
        t = write_jsonl(self.tmp / f"{sid}.jsonl", [assistant(n, model=REAL_MODEL) for n in tokens])
        return {"session_id": sid, "transcript_path": str(t), "cwd": str(self.tmp)}

    def ctx(self, out):
        return out.get("hookSpecificOutput", {}).get("additionalContext", "")

    def test_no_percent_trigger_without_known_window(self):
        # a 1M-window session that started big: no statusline record, so no window guess
        self.assertEqual(handle_prompt_submit(self.cfg, self.payload([120000, 122000]), T0, env={}), {})

    def test_stale_record_still_supplies_window(self):
        statusline({"session_id": "s1", "context_window": {"used_percentage": 1, "context_window_size": 1000000,
                    "current_usage": {"input_tokens": 10000}}}, self.cfg, None, T0)
        later = T0 + timedelta(hours=2)  # record is stale: tokens come from the transcript
        self.assertEqual(handle_prompt_submit(self.cfg, self.payload([120000, 160000]), later, env={}), {})

    def test_percent_band_does_not_swallow_growth(self):
        statusline({"session_id": "s1", "context_window": {"used_percentage": 40, "context_window_size": 200000,
                    "current_usage": {"input_tokens": 80000}}}, self.cfg, None, T0)
        statusline({"session_id": "s1", "context_window": {"used_percentage": 55, "context_window_size": 200000,
                    "current_usage": {"input_tokens": 110000}}}, self.cfg, None, T0)
        self.assertIn("55% of window", self.ctx(handle_prompt_submit(self.cfg, self.payload([1, 2]), T0, env={})))
        statusline({"session_id": "s1", "context_window": {"used_percentage": 59, "context_window_size": 200000,
                    "current_usage": {"input_tokens": 185000}}}, self.cfg, None, T0)
        self.assertIn("grown by 105k", self.ctx(handle_prompt_submit(self.cfg, self.payload([1, 2]), T0, env={})))

    def test_sdk_env_never_nudged(self):
        self.assertEqual(handle_prompt_submit(self.cfg, self.payload([1, 900000]), T0,
                                              env={"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}), {})


class UnbornHeadFixes(TempDirCase):
    def test_repo_without_commits_is_its_own_project(self):
        repo = self.tmp / "fresh-idea"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "start")
        self.assertEqual(locate(repo), ("fresh-idea", "start"))


class BreadcrumbWorkFixes(TempDirCase):
    def test_subagent_work_counts(self):
        self.assertTrue(tr.work_since_last_freeze([assistant(tools=[("Task", {})])]))
        self.assertTrue(tr.work_since_last_freeze([assistant(tools=[("Agent", {})])]))

    def test_own_read_only_commands_are_not_work(self):
        recs = [assistant(tools=[("Bash", {"command": "brainfreeze find auth"})]),
                assistant(tools=[("Bash", {"command": "brainfreeze thaw"})]),
                assistant(tools=[("Bash", {"command": "brainfreeze report --days 7"})])]
        self.assertFalse(tr.work_since_last_freeze(recs))

    def test_own_compaction_crumb_not_reported_as_ended_session(self):
        repo = make_repo(self.tmp / "app")
        fz.freeze(self.cfg, repo, GOOD, T0)
        t = write_jsonl(self.tmp / "s.jsonl", [assistant(tools=[("Edit", {})])])
        handle_breadcrumb(self.cfg, {"session_id": "live", "transcript_path": str(t), "cwd": str(repo),
                                     "hook_event_name": "PreCompact"}, T0 + timedelta(hours=1), env={})
        out = handle_session_start(self.cfg, {"cwd": str(repo), "source": "compact", "session_id": "live"},
                                   T0 + timedelta(hours=1), env={})
        self.assertNotIn("Unfrozen work", out["hookSpecificOutput"]["additionalContext"])
        other = thaw_block(self.cfg, repo, T0 + timedelta(hours=2), session_id="next")
        self.assertIn("Unfrozen work", other)


class MyNotesFixes(TempDirCase):
    def setUp(self):
        super().setUp()
        self.repo = make_repo(self.tmp / "app")
        self.hub = fz.freeze(self.cfg, self.repo, GOOD, T0).hub_path

    def _edit(self, old, new):
        self.hub.write_text(self.hub.read_text().replace(old, new))

    def test_renamed_heading_keeps_notes(self):
        self._edit("## My notes\n", "## Notes\nPricing thoughts I must not lose.\n")
        fz.freeze(self.cfg, self.repo, GOOD, T0)
        self.assertIn("Pricing thoughts I must not lose.", self.hub.read_text())

    def test_case_changed_heading_keeps_notes(self):
        self._edit("## My notes\n", "## My Notes\nKeep me.\n")
        fz.freeze(self.cfg, self.repo, GOOD, T0)
        text = self.hub.read_text()
        self.assertIn("Keep me.", text)
        self.assertEqual(text.lower().count("## my notes"), 1)

    def test_next_step_mentioning_heading_does_not_duplicate_sections(self):
        md = GOOD.replace("Wire the submit button", "Tidy the ## My notes section, then wire the button")
        for _ in range(3):
            fz.freeze(self.cfg, self.repo, md, T0)
        self.assertEqual(self.hub.read_text().count("## Related"), 1)

    def test_unrecognised_hub_is_backed_up_not_lost(self):
        self.hub.write_text("I rewrote this whole file by hand.\n")
        fz.freeze(self.cfg, self.repo, GOOD, T0)
        backups = [f for f in all_files(self.hub.parent) if "backup" in f]
        self.assertEqual(len(backups), 1)
        self.assertIn("I rewrote this whole file by hand.", (self.hub.parent / backups[0]).read_text())


class EnvSecretFixes(TempDirCase):
    def test_env_style_and_provider_secrets(self):
        cases = {
            "DB_PASSWORD=hunter2hunter2": "hunter2",
            "export AWS_SECRET_ACCESS_KEY=abcd1234abcd1234abcd": "abcd1234",
            "STRIPE_SECRET_KEY=sk_live_51Habcdefghijklmnop": "sk_live_51H",
            "use sk_test_51Habcdefghijklmnop for tests": "sk_test_51H",
            "token glpat-abcdefghijklmnopqrst1234": "glpat-abcdefghij",
            "clone https://deploy:s3cr3tpass@git.example.com/x.git": "s3cr3tpass",
        }
        for text, secret in cases.items():
            self.assertNotIn(secret, vault.sanitise(text), text)


class FenceNextStepFixes(TempDirCase):
    def test_next_step_lost_to_code_stripping_refuses(self):
        repo = make_repo(self.tmp / "app")
        md = GOOD.replace("## Where we are\n", "## Where we are\n```\n")  # stray fence eats the rest
        with self.assertRaises(fz.FreezeError) as cm:
            fz.freeze(self.cfg, repo, md, T0)
        self.assertIn("inline backticks", str(cm.exception))


class MissingVaultFixes(TempDirCase):
    def test_missing_vault_is_not_recreated(self):
        repo = make_repo(self.tmp / "app")
        shutil.rmtree(self.vault)
        with self.assertRaises(fz.FreezeError) as cm:
            fz.freeze(self.cfg, repo, GOOD, T0)
        self.assertIn("vault", str(cm.exception).lower())
        t = write_jsonl(self.tmp / "s.jsonl", [assistant(tools=[("Edit", {})])])
        try:
            handle_breadcrumb(self.cfg, {"session_id": "x", "transcript_path": str(t), "cwd": str(repo)}, T0, env={})
        except vault.ContainmentError:
            pass
        self.assertFalse(self.vault.exists())


class SanitiserKeepsProse(TempDirCase):
    def test_ordinary_prose_survives(self):
        keep = ["max_tokens: 4096", "tokens: 1500", "- token: refresh flow half done",
                "basic validation works", "the secret: ship small and often",
                "password reset flow is done", "API key rotation is next", "Bearer of bad news"]
        for line in keep:
            self.assertEqual(vault.sanitise(line), line, line)


class CompactOnlyExclusion(TempDirCase):
    def test_same_session_crumb_still_shown_after_clear(self):
        repo = make_repo(self.tmp / "app")
        fz.freeze(self.cfg, repo, GOOD, T0)
        t = write_jsonl(self.tmp / "s.jsonl", [assistant(tools=[("Edit", {})])])
        handle_breadcrumb(self.cfg, {"session_id": "same", "transcript_path": str(t), "cwd": str(repo),
                                     "hook_event_name": "SessionEnd", "reason": "clear"},
                          T0 + timedelta(hours=1), env={})
        out = handle_session_start(self.cfg, {"cwd": str(repo), "source": "clear", "session_id": "same"},
                                   T0 + timedelta(hours=1), env={})
        self.assertIn("Unfrozen work", out["hookSpecificOutput"]["additionalContext"])


class LiveNudgeFixes(TempDirCase):
    def test_baseline_found_after_large_opening_records(self):
        big = {"type": "user", "message": {"role": "user", "content": "x" * 400_000}}
        t = write_jsonl(self.tmp / "s.jsonl", [big, assistant(60000, model=REAL_MODEL),
                                                assistant(170000, model=REAL_MODEL)])
        out = handle_prompt_submit(self.cfg, {"session_id": "s", "transcript_path": str(t)}, T0, env={})
        self.assertIn("grown by 110k", out.get("hookSpecificOutput", {}).get("additionalContext", ""))

    def test_headless_opt_in_allows_nudge_on_sdk_transcript(self):
        t = write_jsonl(self.tmp / "s.jsonl", [{"type": "user", "entrypoint": "sdk-cli"},
                                                assistant(60000, model=REAL_MODEL), assistant(170000, model=REAL_MODEL)])
        env = {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli", "BRAINFREEZE_HEADLESS": "1"}
        out = handle_prompt_submit(self.cfg, {"session_id": "s", "transcript_path": str(t)}, T0, env=env)
        self.assertIn("grown by 110k", out.get("hookSpecificOutput", {}).get("additionalContext", ""))
