import json
import os
import stat
import sys
import tempfile
import unittest
from unittest import mock

from ui import ai

FAKE = """#!%s
import json, os, sys
text = sys.stdin.buffer.read().decode("utf-8")
if "FAIL" in text:
    sys.stderr.write("\\x1b[91mError: \\x1b[0mModel unavailable: x/y\\n")
    sys.exit(1)
if "SLOW" in text:
    import time
    time.sleep(30)
if sys.argv[1] == "models":
    print("claude-agent/haiku\\nother/m")
    sys.exit(0)
print(json.dumps({"args": sys.argv[1:], "text": text, "agent": os.path.isfile(".opencode/agents/lol-coach.md")}))
"""


class AiProviderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        env = mock.patch.dict(os.environ, {"LEAGUEHELPER_DATA_DIR": self.folder})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("LEAGUEHELPER_MODEL", None)

    def _fake_opencode(self):
        path = os.path.join(self.folder, "fake-opencode")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(FAKE % sys.executable)
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        return mock.patch.object(ai, "find_opencode", return_value=path)

    def test_choice_wins_over_a_saved_key_and_missing_file_keeps_old_rule(self):
        with mock.patch.object(ai.gemini, "has_key", return_value=True):
            self.assertEqual(ai.active(), "gemini")
            ai.write_settings({"provider": "opencode", "model": ""})
            self.assertEqual(ai.active(), "opencode")
            self.assertEqual(ai.model_name(), "claude-agent/haiku")
        with mock.patch.object(ai.gemini, "has_key", return_value=False), \
                mock.patch.object(ai, "find_opencode", return_value="opencode"):
            ai.write_settings({"provider": "gemini"})
            self.assertIsNone(ai.active())
            os.remove(ai.settings_path())
            self.assertEqual(ai.active(), "opencode")

    def test_bad_settings_are_refused_and_broken_files_ignored(self):
        for bad in ({}, {"provider": "x"}, {"provider": "opencode", "model": "a b"}, {"provider": "opencode", "model": "--help"}):
            with self.assertRaises(ValueError):
                ai.write_settings(bad)
        with open(ai.settings_path(), "w", encoding="utf-8") as handle:
            handle.write("not json")
        self.assertEqual(ai.read_settings()["provider"], "auto")

    def test_model_order(self):
        self.assertEqual(ai.opencode_model("p/from-worker"), "p/from-worker")
        os.environ["LEAGUEHELPER_MODEL"] = "p/env#low"
        self.assertEqual(ai.opencode_model("p/from-worker"), "p/env#low")
        ai.write_settings({"provider": "opencode", "model": "claude-agent/sonnet#low"})
        self.assertEqual(ai.opencode_model("p/from-worker"), "claude-agent/sonnet#low")

    @unittest.skipIf(os.name == "nt", "uses a script as the program")
    def test_long_prompt_arrives_unchanged(self):
        ai.write_settings({"provider": "opencode", "model": "claude-agent/haiku"})
        prompt = 'Say "go" \u2014 now\n' + "x" * 40000
        with self._fake_opencode():
            answer = json.loads(ai.generate(prompt, timeout=20))
        self.assertEqual(answer["text"], prompt)
        self.assertTrue(answer["agent"])
        self.assertNotIn("--variant", answer["args"])
        self.assertNotIn("--dir", answer["args"])
        self.assertEqual(answer["args"][answer["args"].index("--model") + 1], "claude-agent/haiku")

    @unittest.skipIf(os.name == "nt", "uses a script as the program")
    def test_errors_are_readable(self):
        ai.write_settings({"provider": "opencode", "model": "claude-agent/haiku"})
        with self._fake_opencode():
            with self.assertRaisesRegex(RuntimeError, r"^OpenCode: Error: Model unavailable"):
                ai.generate("FAIL", timeout=20)
            with self.assertRaisesRegex(RuntimeError, "did not answer within 1 seconds"):
                ai.generate("SLOW", timeout=1)
            with mock.patch.object(ai, "TEST_PROMPT", "FAIL"), \
                    self.assertRaisesRegex(RuntimeError, "Available: claude-agent/haiku$"):
                ai.test_opencode()
        with mock.patch.object(ai, "find_opencode", return_value=None), \
                self.assertRaisesRegex(RuntimeError, "not installed"):
            ai.generate("x")


if __name__ == "__main__":
    unittest.main()
