"""Regression tests for provider-aware dashboard cost reporting."""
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

    def test_no_game_status_is_preserved(self):
        with patch.object(server, "game_context", return_value={"start": None, "source": "no_game"}), \
             patch.object(server.gemini, "has_key", side_effect=AssertionError("provider check is unnecessary")):
            result = server.build_cost()

        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "no_game")


if __name__ == "__main__":
    unittest.main()
