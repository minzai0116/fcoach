from unittest import TestCase

from app.services.season_recap_insights import add_insights, blank_insights, merge_insights
from app.services.season_recap_stats import add_match, blank_summary, fold_days


def shot(minute, *, goal=True, x=.9, y=.5):
    period = 0 if minute < 45 else 1 if minute < 90 else 2
    return {'result': 3 if goal else 1, 'goalTime': period * 2**24 + (minute - (0, 45, 90)[period]) * 60,
            'x': x, 'y': y, 'spId': 300000001}


def participant(goals, shots, *, result='승'):
    return {'ouid': 'mine', 'shoot': {'goalTotalDisplay': goals}, 'shootDetail': shots,
            'matchDetail': {'matchResult': result, 'matchEndType': 0}}


class RecapInsightsTest(TestCase):
    def test_two_goal_deficit_is_verified_from_both_complete_timelines(self):
        value = blank_insights()
        add_insights(value, participant(3, [shot(40), shot(60), shot(80), shot(82, goal=False)]),
                     participant(2, [shot(10), shot(20)]), '2026-12-01T00:00:00Z')
        self.assertEqual(value['comeback_wins'], 1)
        self.assertEqual(value['biggest_comeback']['deficit'], 2)
        self.assertEqual((value['shots'], value['goals']), (4, 3))
        self.assertEqual(value['timing'][4], [1, 0])
        self.assertEqual(sum(c[0] for c in value['shot_cells']), 4)

    def test_missing_opponent_goals_do_not_produce_a_comeback(self):
        value = blank_insights()
        add_insights(value, participant(3, [shot(40), shot(60), shot(80)]),
                     participant(2, [shot(10)]), '2026-12-01T00:00:00Z')
        self.assertEqual(value['timeline_matches'], 0)
        self.assertEqual(value['comeback_wins'], 0)
        self.assertEqual(value['goals'], 3)

    def test_equal_goal_times_do_not_invent_an_order_and_shootouts_are_excluded(self):
        value = blank_insights()
        penalty = {**shot(10), 'goalTime': 4 * 2**24}
        add_insights(value, participant(2, [shot(10), shot(50), penalty]),
                     participant(1, [shot(10)]), '2026-12-01T00:00:00Z')
        self.assertEqual(value['timeline_matches'], 1)
        self.assertEqual(value['comeback_wins'], 0)
        self.assertEqual(value['shots'], 2)

    def test_invalid_coordinates_do_not_fill_a_zone_and_edge_coordinates_are_counted(self):
        value = blank_insights()
        invalid = {**shot(20), 'x': 2}
        unknown = {**shot(30), 'goalTime': None}
        add_insights(value, participant(3, [shot(10, x=1, y=1), invalid, unknown]),
                     participant(0, []), '2026-12-01T00:00:00Z')
        self.assertEqual(value['shot_cells'][-1], [1, 1])
        self.assertEqual(sum(c[0] for c in value['shot_cells']), 2)
        self.assertEqual(value['timeline_matches'], 0)

    def test_daily_merge_keeps_totals_and_accepts_older_daily_summaries(self):
        one, two = blank_insights(), blank_insights()
        add_insights(one, participant(1, [shot(70)]), participant(0, []), '2026-12-01T00:00:00Z')
        add_insights(two, participant(2, [shot(80), shot(90)]), participant(1, [shot(20)]), '2026-12-02T00:00:00Z')
        combined = blank_insights()
        merge_insights(combined, one); merge_insights(combined, two); merge_insights(combined, None)
        self.assertEqual((combined['shots'], combined['goals'], combined['comeback_wins']), (3, 3, 1))
        day = blank_summary()
        day.pop('insights')
        self.assertEqual(fold_days([day])['insights']['matches'], 0)

    def test_forfeit_matches_are_not_added_to_insight_totals(self):
        mine = participant(4, [shot(10)])
        mine['matchDetail']['matchEndType'] = 1
        summary = blank_summary()
        add_match(summary, {'matchDate': '2026-12-01T00:00:00', 'matchInfo': [mine]}, mine, {})
        self.assertEqual(summary['insights']['matches'], 0)
