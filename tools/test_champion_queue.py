import datetime
import unittest

from tools import champion_queue as queue

TODAY = datetime.date(2027, 1, 1)


def pack(pack_id="x", rules=3, retrieved="2026-12-31", note="short"):
    return {"schema": "leaguehelper.pack.v2", "packId": pack_id, "champion": "X",
            "roles": ["middle"], "patch": "p", "retrieved": retrieved,
            "decisionRules": [{"rule": note, "preconditions": ["p"], "source": "https://a"}] * rules,
            "mechanics": [{"name": "Q", "value": "v", "source": "https://a"}] * 2,
            "heuristics": [{"name": "Win plan", "note": "n", "source": "https://a"}]}


class ChampionQueueTests(unittest.TestCase):
    def check(self, item, record=None, changed=False):
        return queue.problems(item, record or {"evidence": {"level": "strong"}, "ownerReviewed": "2027-01-01"},
                              TODAY, 60, changed)

    def test_each_problem_is_found(self):
        self.assertEqual(self.check(pack()), [])
        self.assertEqual(self.check(None), ["missing"])
        self.assertIn("thin", self.check(pack(rules=1)))
        self.assertIn("cut off", self.check(pack(rules=8, note="long rule " * 40)))
        self.assertIn("stale", self.check(pack(retrieved="2026-06-01")))
        self.assertIn("stale", self.check(pack(retrieved="")))
        self.assertIn("patch changed", self.check(pack(), changed=True))
        self.assertEqual(self.check(pack(), {"evidence": {"level": "weak"}}),
                         ["weak evidence", "not reviewed by owner"])

    def test_missing_first_then_owner_priority(self):
        pool = {"champions": [{"champion": "Low", "role": "middle", "priority": 3},
                              {"champion": "Gone", "role": "middle", "priority": 2},
                              {"champion": "Top", "role": "middle", "priority": 1}]}
        rows = queue.rank(pool, {}, TODAY,
                          select=lambda champ, role: None if champ == "Gone" else pack(champ))
        self.assertEqual([row["champion"] for row in rows], ["Gone", "Top", "Low"])

    def test_real_pool_is_complete_and_nothing_is_missing(self):
        pool = queue.read_json(queue.POOL_FILE)
        names = [(item["champion"], item["role"]) for item in pool["champions"]]
        self.assertEqual(len(names), len(set(names)))
        rows = queue.rank(pool, queue.read_json(queue.SOURCE_FILE)["packs"], TODAY)
        self.assertEqual([row["champion"] for row in rows if "missing" in row["problems"]], [])


if __name__ == "__main__":
    unittest.main()
