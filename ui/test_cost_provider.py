"""Regression tests for provider-aware dashboard cost reporting."""
import sqlite3
import unittest
from unittest.mock import patch

import server


class CostProviderTests(unittest.TestCase):
    def test_gemini_active_does_not_query_opencode_database(self):
        context = {
            "start": 1798789939793,
            "end": 1798791536431,
            "session": "test-session",
            "source": "timeline",
        }
        with patch.object(server, "game_context", return_value=context), \
             patch.object(server.gemini, "has_key", return_value=True), \
             patch.object(server, "_db_connect", side_effect=AssertionError("OpenCode DB must not be queried")):
            result = server.build_cost()

        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "provider_untracked")
        self.assertEqual(result["provider"], "gemini")
        self.assertEqual(result["sessionId"], "test-session")
        self.assertIn("not recorded", result["error"])

    def test_no_provider_is_not_reported_as_a_database_error(self):
        context = {"start": 1798789939793, "end": 1798791536431, "session": "s", "source": "timeline"}
        with patch.object(server, "game_context", return_value=context), \
             patch.object(server.gemini, "has_key", return_value=False), \
             patch.object(server.shutil, "which", return_value=None), \
             patch.object(server, "_db_connect", side_effect=AssertionError("unused DB must not be queried")):
            self.assertEqual(server.build_cost()["status"], "no_provider")
            self.assertEqual(server.db_health()["status"], "not_used")
            self.assertNotIn("db", server.build_health()["problems"])

    def test_active_opencode_still_reports_a_broken_database(self):
        context = {"start": 1798789939793, "end": 1798791536431, "session": "s", "source": "timeline"}
        with patch.object(server, "game_context", return_value=context), \
             patch.object(server.gemini, "has_key", return_value=False), \
             patch.object(server.shutil, "which", return_value="opencode"), \
             patch.object(server, "_db_connect", side_effect=lambda: sqlite3.connect(":memory:")):
            self.assertEqual(server.build_cost()["status"], "schema_error")
            self.assertEqual(server.db_health()["status"], "schema_error")

    def test_local_only_reason_names_the_cause(self):
        for quiet, expected in ((True, "quiet"), (False, "no_provider")):
            with patch.object(server, "read_coach_modes", return_value={"modes": {"quiet": quiet}}):
                self.assertEqual(server.local_only_reason("local_only"), expected)
                self.assertIsNone(server.local_only_reason("ok"))

    def test_no_game_status_is_preserved(self):
        with patch.object(server, "game_context", return_value={"start": None, "source": "no_game"}), \
             patch.object(server.gemini, "has_key", side_effect=AssertionError("provider check is unnecessary")):
            result = server.build_cost()

        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "no_game")


if __name__ == "__main__":
    unittest.main()
