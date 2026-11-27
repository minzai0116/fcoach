import unittest
from types import SimpleNamespace

from app.services.play_style import diagnose_play_style


def match(mode=60, end=0, possession=54, players=()):
    return SimpleNamespace(match_type=mode, match_end_type=end, possession=possession,
                           player_stats=players, pass_breakdown={'short': {'trials': 70}, 'overall': {'trials': 100}})


class PlayStyleTest(unittest.TestCase):
    def test_friendly_short_pass_style_uses_only_completed_matches(self):
        rows = [match() for _ in range(6)] + [match(end=2, possession=2), match(mode=52, possession=2)]
        style = diagnose_play_style(rows, {})
        self.assertEqual((style['title'], style['friendly'], style['official']), ('티키타카', 6, 0))
        self.assertEqual(style['evidence'][0]['count'], 420)
        self.assertEqual(style['evidence'][1]['value'], .54)

    def test_conflicting_or_small_samples_can_be_left_undetermined(self):
        self.assertEqual(diagnose_play_style([match()] * 4 + [match(end=1)], {})['status'], 'insufficient')
        rows = [match(possession=45, players=[{'sp_position': 1, 'pass_try': 50}])] * 6
        style = diagnose_play_style(rows, {1: 'LW'})
        self.assertEqual(style['status'], 'undetermined')

    def test_wing_and_attacking_midfield_observations(self):
        players = [{'sp_position': 1, 'pass_try': 20, 'shots': 0}, {'sp_position': 2, 'pass_try': 40, 'shots': 0}]
        rows = [match(players=players)] * 6
        self.assertEqual(diagnose_play_style(rows, {1: 'LM', 2: 'RM'})['title'], '우측면 선호')
        players = [{'sp_position': 1, 'pass_try': 25, 'shots': 5}, {'sp_position': 2, 'pass_try': 20, 'shots': 3}]
        rows = [match(players=players)] * 6
        self.assertEqual(diagnose_play_style(rows, {1: 'CAM', 2: 'ST'})['title'], '2선 활용')
