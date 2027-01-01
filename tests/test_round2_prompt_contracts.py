import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
AUTOCOACH = (ROOT / 'AutoCoach.ps1').read_text(encoding='utf-8')


class Round2PromptContractTests(unittest.TestCase):
    def knowledge(self, path):
        return (ROOT / 'knowledge' / path).read_text(encoding='utf-8')

    def test_invade_advice_never_claims_unobserved_camp_state(self):
        rules = self.knowledge('decision/DECISION_ENGINE.md')
        self.assertIn('UP/DEAD states and respawn timers', rules)
        self.assertIn('UNKNOWN, never stated as fact: waves, wards, positions, camp states, recalls, cooldowns (yours and theirs)', rules)
        self.assertIn('CS is not a camp count', rules)
        self.assertIn('not that a camp is up', self.knowledge('jungle/ADVANCED_JUNGLE.md'))

    def test_player_ultimate_requires_observed_readiness(self):
        rules = self.knowledge('decision/DECISION_ENGINE.md')
        self.assertIn('A learned ultimate is not a ready ultimate', rules)
        self.assertIn('ABSTAIN: <missing field>', rules)

    def test_every_call_gets_the_decision_rules(self):
        self.assertIn("Get-KnowledgeText 'knowledge/decision/DECISION_ENGINE.md')", AUTOCOACH)

    def test_fixed_text_stays_small(self):
        # 37,000 characters of general text once drowned out the champion and the game.
        total = sum(len(self.knowledge(p)) for p in ('decision/DECISION_ENGINE.md', 'macro/SHARED_GAME_SENSE.md',
                                                    'jungle/ADVANCED_JUNGLE.md'))
        self.assertLess(total, 8000)

    def test_historical_record_is_snapshot_based_not_prompt_based(self):
        self.assertIn('function Get-DecisionSnapshot', AUTOCOACH)
        self.assertIn('function Normalize-DecisionRecord', AUTOCOACH)
        self.assertIn('===DECISION===', AUTOCOACH)
        self.assertIn('no_live_champion_coordinates', AUTOCOACH)
        self.assertIn('no_jungle_camp_availability', AUTOCOACH)
        self.assertIn('no_ability_cooldowns', AUTOCOACH)
        self.assertIn('NOT private chain-of-thought', AUTOCOACH)


if __name__ == '__main__':
    unittest.main()
