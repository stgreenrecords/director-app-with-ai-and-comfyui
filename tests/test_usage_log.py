from pathlib import Path
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import assistant
import usage_log as u


class UsageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_completed_turns_do_not_double_count_cache_or_reasoning(self):
        event = json.dumps(dict(type="turn.completed", usage=dict(input_tokens=14, cached_input_tokens=10,
                            output_tokens=7, cache_write_input_tokens=0, reasoning_output_tokens=3)))
        with u.scope("private-project", "writer", "trial"):
            with u.attempt(self.dir, "codex", "model", "high", False):
                u.capture("codex", "\n".join([event, '{"type":"item.completed","text":"private-text"}', event]))
            with self.assertRaises(RuntimeError), u.attempt(self.dir, "codex", "model", "high", True):
                raise RuntimeError("usage limit private-secret")
        row, = u.summary(self.dir, "private-project")
        self.assertEqual((row["input"], row["uncached"], row["output"], row["reasoning"]), (28, 8, 14, 6))
        self.assertEqual((row["known"]["input"], row["failed"], row["retries"]), (1, 1, 1))
        self.assertEqual(row["cache_write"], 0)
        run, = u.summary(self.dir, "private-project", "run")
        self.assertEqual(run["outcomes"], {"ok": 1, "limit": 1})
        self.assertEqual(run["profiles"], [["codex", "model", "high"]])
        self.assertEqual(run["stages"], ["writer"])
        self.assertEqual(u.summary(self.dir, "other"), [])
        self.assertNotIn(b"private-", (self.dir / "assistant-usage.sqlite3").read_bytes())

    def test_partial_turns_and_unknown(self):
        event = '{"type":"turn.completed","usage":{"input_tokens":0,"output_tokens":2}}'
        with u.scope("p", "editor"):
            with u.attempt(self.dir, "codex", None, None, False):
                u.capture("codex", event + '\n{"type":"turn.completed","usage":{"output_tokens":5}}')
            with self.assertRaises(subprocess.TimeoutExpired), u.attempt(self.dir, "codex", None, None, False):
                raise subprocess.TimeoutExpired("private", 2, output=event.encode())
        row, = u.summary(self.dir, "p")
        self.assertEqual(row["output"], 9)
        self.assertEqual(row["input"], 0)
        self.assertEqual(row["known"]["input"], 1)
        self.assertIsNone(row["uncached"])
        self.assertEqual(row["failed"], 1)

    def test_claude_separate_cache_fields_and_unavailable(self):
        result = u.counters("claude", dict(input_tokens=3, cache_creation_input_tokens=4,
                                            cache_read_input_tokens=18, output_tokens=9))
        self.assertEqual((result["input"], result["uncached"]), (25, 3))
        self.assertIsNone(u.counters("claude", {"input_tokens": 23})["input"])

    def test_assistant_result_unchanged_and_project_scoped(self):
        cli = assistant.Assistant(dict(data_dir=str(self.dir)))
        cli._paths = {"codex": "codex"}
        def mock(cmd, **kwargs):
            Path(cmd[cmd.index("--output-last-message")+1]).write_text('{"reply":"private-text"}')
            return subprocess.CompletedProcess(cmd, 0, stdout=b'{"type":"turn.completed","usage":{"input_tokens":25}}')
        with u.scope("p", "first_read"), patch("assistant.subprocess.run", mock):
            data = cli.run("codex", "private-request", [], {}, profile=dict(model="demo", reasoning_effort="high"))
        self.assertEqual(data["data"]["reply"], "private-text")
        self.assertEqual(u.summary(self.dir, "p")[0]["input"], 25)
        self.assertNotIn(b"private-", (self.dir / "assistant-usage.sqlite3").read_bytes())


if __name__ == "__main__":
    unittest.main()
