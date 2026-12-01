import json
import sys
from datetime import datetime, timedelta, timezone

from brainfreeze.hooks import handle_prompt_submit
from brainfreeze.statusline import statusline
from tests.helpers import TempDirCase, assistant, write_jsonl

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
BIG = "claude-test[1m]"


class NudgeTests(TempDirCase):
    def payload(self, tokens, model=BIG, sid="s1", **extra):
        t = write_jsonl(self.tmp / f"{sid}.jsonl", [assistant(n, model=model) for n in tokens])
        d = {"session_id": sid, "transcript_path": str(t), "cwd": str(self.tmp)}
        d.update(extra)
        return d

    def ctx(self, out):
        return out.get("hookSpecificOutput", {}).get("additionalContext", "")

    def test_no_nudge_below_threshold(self):
        self.assertEqual(handle_prompt_submit(self.cfg, self.payload([90000, 150000]), T0), {})

    def test_nudge_once_per_band(self):
        out = handle_prompt_submit(self.cfg, self.payload([90000, 195000]), T0)
        self.assertIn("context has grown by 105k tokens", self.ctx(out))
        self.assertIn("/brainfreeze:freeze then /clear", self.ctx(out))
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
        self.assertEqual(handle_prompt_submit(self.cfg, self.payload([90000, 210000]), T0), {})
        self.assertIn("grown by 150k", self.ctx(handle_prompt_submit(self.cfg, self.payload([90000, 240000]), T0)))
        self.assertEqual(handle_prompt_submit(self.cfg, self.payload([90000, 260000]), T0), {})

    def test_percent_trigger_on_small_window(self):
        # the window size is only known from the statusline record, never guessed from the model id
        statusline({"session_id": "s1", "context_window": {"used_percentage": 55, "context_window_size": 200000,
                    "current_usage": {"input_tokens": 110000}}}, self.cfg, None, T0)
        out = handle_prompt_submit(self.cfg, self.payload([80000, 110000], model="claude-test"), T0)
        self.assertIn("55% of window", self.ctx(out))

    def test_subagent_never_nudged(self):
        self.assertEqual(handle_prompt_submit(self.cfg, self.payload([1, 900000], agent_id="a"), T0), {})

    def test_missing_transcript_silent(self):
        self.assertEqual(handle_prompt_submit(self.cfg, {"session_id": "x", "transcript_path": "/nope"}, T0), {})

    def test_uses_fresh_statusline_record(self):
        statusline({"session_id": "s1", "context_window": {
            "used_percentage": 12, "context_window_size": 1000000,
            "current_usage": {"input_tokens": 10, "cache_read_input_tokens": 89990,
                              "cache_creation_input_tokens": 0}}}, self.cfg, None, T0)
        statusline({"session_id": "s1", "context_window": {
            "used_percentage": 21, "context_window_size": 1000000,
            "current_usage": {"input_tokens": 10, "cache_read_input_tokens": 209990,
                              "cache_creation_input_tokens": 0}}}, self.cfg, None, T0)
        # transcript says nothing big; the fresh statusline record drives the nudge
        out = handle_prompt_submit(self.cfg, self.payload([1000, 2000]), T0 + timedelta(minutes=2))
        self.assertIn("grown by 120k", self.ctx(out))


class StatuslineTests(TempDirCase):
    def test_statusline_records_and_formats(self):
        first = statusline({"session_id": "s2", "context_window": {
            "used_percentage": 9, "context_window_size": 1000000,
            "current_usage": {"input_tokens": 0, "cache_read_input_tokens": 90000,
                              "cache_creation_input_tokens": 0}}}, self.cfg, None, T0)
        self.assertEqual(first, "🧊 9% +0k")
        seg = statusline({"session_id": "s2", "context_window": {
            "used_percentage": 15, "context_window_size": 1000000,
            "current_usage": {"input_tokens": 0, "cache_read_input_tokens": 152000,
                              "cache_creation_input_tokens": 0}}}, self.cfg, None, T0)
        self.assertEqual(seg, "🧊 15% +62k")
        rec = json.loads((self.cfg.data_dir / "ctx" / "s2.json").read_text())
        self.assertEqual(rec["first_tokens"], 90000)
        self.assertEqual(rec["tokens"], 152000)

    def test_statusline_handles_nulls(self):
        self.assertEqual(statusline({"session_id": "s3", "context_window": {"used_percentage": None,
                                     "current_usage": None}}, self.cfg, None, T0), "🧊 –")
        self.assertEqual(statusline({}, self.cfg, None, T0), "🧊 –")

    def test_wrap_appends_segment(self):
        cmd = f"{sys.executable} -c \"import sys,json; print('mybar ' + json.load(sys.stdin)['model'])\""
        out = statusline({"session_id": "s4", "model": "opus"}, self.cfg, cmd, T0)
        self.assertEqual(out, "mybar opus · 🧊 –")


class NudgeCommandTests(TempDirCase):
    def test_custom_nudge_command(self):
        self.cfg.nudge_command = "/checkpoint"
        t = write_jsonl(self.tmp / "s.jsonl", [assistant(90000), assistant(195000)])
        out = handle_prompt_submit(self.cfg, {"session_id": "s", "transcript_path": str(t)}, T0, env={})
        self.assertIn("suggest /checkpoint then /clear", out["hookSpecificOutput"]["additionalContext"])

    def test_nudge_command_from_env(self):
        from brainfreeze.config import load_config
        self.assertEqual(load_config({"HOME": str(self.tmp), "BRAINFREEZE_NUDGE_COMMAND": "/checkpoint"}).nudge_command,
                         "/checkpoint")
        self.assertEqual(load_config({"HOME": str(self.tmp)}).nudge_command, "/brainfreeze:freeze")
