from datetime import datetime, timezone

from brainfreeze import transcript as tr
from brainfreeze.freeze import log_path
from brainfreeze.hooks import handle_breadcrumb
from tests.helpers import TempDirCase, assistant, freeze_ok, make_repo, write_jsonl

NOW = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)
FREEZE = ("Bash", {"command": "brainfreeze freeze <<'EOF'\n## Next step\nx\nEOF"})


class ParseTests(TempDirCase):
    def test_usage_series_ignores_sidechain(self):
        p = write_jsonl(self.tmp / "t.jsonl", [
            {"type": "user"}, assistant(1000), assistant(99999, sidechain=True), assistant(5000)])
        self.assertEqual(tr.usage_series(tr.read_records(p)), [1000, 5000])

    def test_bad_lines_and_missing_file_are_silent(self):
        p = write_jsonl(self.tmp / "t.jsonl", ["not json", "{\"type\": \"assistant\"", assistant(42)])
        self.assertEqual(tr.usage_series(tr.read_records(p)), [42])
        self.assertEqual(list(tr.read_records(self.tmp / "missing.jsonl")), [])
        self.assertEqual(list(tr.read_records(None)), [])

    def test_is_sdk_and_model(self):
        recs = [{"type": "user", "entrypoint": "sdk-cli"}, assistant(1, model="claude-x[1m]")]
        self.assertTrue(tr.is_sdk(recs))
        self.assertEqual(tr.model_id(recs), "claude-x[1m]")
        self.assertFalse(tr.is_sdk([{"type": "user", "entrypoint": "cli"}]))

    def test_work_after_freeze_detected(self):
        recs = [assistant(tools=[("Edit", {})]), *freeze_ok(), assistant(tools=[("Write", {})])]
        self.assertTrue(tr.work_since_last_freeze(recs))

    def test_no_work_after_freeze(self):
        recs = [assistant(tools=[("Edit", {})]), *freeze_ok(), assistant(text="Frozen. Type /clear.")]
        self.assertFalse(tr.work_since_last_freeze(recs))

    def test_trivial_session_is_not_work(self):
        recs = [assistant(text="hi"), assistant(text="ok")]
        self.assertFalse(tr.work_since_last_freeze(recs))

    def test_many_turns_count_as_work_but_split_blocks_do_not(self):
        many = [assistant(text=f"t{i}") for i in range(8)]
        self.assertTrue(tr.work_since_last_freeze(many))
        split = []
        for i in range(8):  # one message written as several records shares an id
            r = assistant(text=f"part{i}")
            r["message"]["id"] = "msg_same"
            split.append(r)
        self.assertFalse(tr.work_since_last_freeze(split))

    def test_last_assistant_text(self):
        recs = [assistant(text="first"), assistant(tools=[("Bash", {"command": "ls"})]), assistant(text="final words")]
        self.assertEqual(tr.last_assistant_text(recs), "final words")


class BreadcrumbTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.repo = make_repo(self.tmp / "shop-app")

    def payload(self, records, **extra):
        p = write_jsonl(self.tmp / "s.jsonl", records)
        d = {"session_id": "sess-1", "transcript_path": str(p), "cwd": str(self.repo),
             "hook_event_name": "SessionEnd", "reason": "clear"}
        d.update(extra)
        return d

    def log_text(self):
        p = log_path(self.cfg, "shop-app", "2026-12-01")
        return p.read_text() if p.exists() else ""

    def test_breadcrumb_written_for_unfrozen_work(self):
        handle_breadcrumb(self.cfg, self.payload(
            [assistant(tools=[("Edit", {})]), assistant(text="Fixed it with key sk-abcdefghijklmnopqrstuvwx")]), NOW)
        log = self.log_text()
        self.assertIn("· breadcrumb · lane: main · session: sess-1", log)
        self.assertIn("- at: 2026-12-01T15:00:00+00:00", log)
        self.assertIn("Fixed it with key", log)
        self.assertNotIn("sk-abcdefghij", log)

    def test_no_breadcrumb_after_clean_freeze(self):
        handle_breadcrumb(self.cfg, self.payload([assistant(tools=[("Edit", {})]), *freeze_ok()]), NOW)
        self.assertEqual(self.log_text(), "")

    def test_trivial_session_no_breadcrumb(self):
        handle_breadcrumb(self.cfg, self.payload([assistant(text="hello")]), NOW)
        self.assertEqual(self.log_text(), "")

    def test_breadcrumb_excerpt_off(self):
        self.cfg.breadcrumb_excerpt = False
        handle_breadcrumb(self.cfg, self.payload([assistant(tools=[("Edit", {})]), assistant(text="secret plan")]), NOW)
        self.assertIn("breadcrumb", self.log_text())
        self.assertNotIn("secret plan", self.log_text())

    def test_excerpt_capped(self):
        handle_breadcrumb(self.cfg, self.payload([assistant(tools=[("Edit", {})]), assistant(text="w" * 5000)]), NOW)
        self.assertLess(self.log_text().count("w"), 650)

    def test_subagent_and_sdk_skipped(self):
        handle_breadcrumb(self.cfg, self.payload([assistant(tools=[("Edit", {})])], agent_id="a1"), NOW)
        handle_breadcrumb(self.cfg, self.payload([{"type": "user", "entrypoint": "sdk-cli"},
                                                  assistant(tools=[("Edit", {})])]), NOW)
        self.assertEqual(self.log_text(), "")

    def test_unconfigured_is_silent(self):
        self.cfg.vault_path = None
        handle_breadcrumb(self.cfg, self.payload([assistant(tools=[("Edit", {})])]), NOW)
