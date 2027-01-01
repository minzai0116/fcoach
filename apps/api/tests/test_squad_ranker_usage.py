from datetime import date
from unittest.mock import patch
import unittest

from bs4 import BeautifulSoup

from app.services import scout_squad, squad_evidence
from app.services.ranker_squad_profiles import summarize_lineups
from test_scout_squad import market_card


class SquadRankerUsageTest(unittest.TestCase):
    def settings(self):
        return {'formation': '4-2-2-2', 'team': '레알 마드리드', 'color_id': 1018, 'budget': 55_000_000_000,
                'salary': 315, 'pins': [], 'style': 'balanced', 'min_grade': 8, 'max_grade': 8}

    def options(self, cards, evidence, settings=None, slot='LCB'):
        settings = settings or self.settings()
        profile = summarize_lineups({}, '4-2-2-2', (slot,), settings['team'], settings['budget'])
        return scout_squad._option_pools(cards, (slot,), settings, evidence, profile, {})[slot]

    def test_same_season_usage_outweighs_an_unsupported_moment_ovr_advantage(self):
        used = market_card(100, '사용 확인', 'CB', ovr=135)
        moment = market_card(101, '미확인 모먼트', 'CB', season=100, ovr=143)
        moment[2] = 'ICONTM'
        evidence = {'ranker': {'positions': {'CB': {f'{used[0]}:11': .3}}, 'cards': {'CB': {str(used[0]): .8}}}}
        options = self.options([used, moment], evidence)
        confirmed, unconfirmed = options
        self.assertGreater(confirmed.fit, unconfirmed.fit)
        self.assertIsNone(confirmed.rank_share)
        self.assertEqual(confirmed.ranker_card_share, .8)
        self.assertIsNone(unconfirmed.ranker_card_share)
        settings = self.settings()
        settings['pins'] = [{'name': moment[1], 'player': 101, 'sp_id': moment[0]}]
        pinned = self.options([moment], evidence, settings)[0]
        self.assertGreater(pinned.fit, unconfirmed.fit)

    def test_no_ranker_data_does_not_mean_zero_usage_or_ban_a_card(self):
        card = market_card(101, '모먼트', 'CB', season=100)
        card[2] = 'ICONTM'
        option = self.options([card], {})[0]
        self.assertIsNone(option.rank_share)
        self.assertIsNone(option.ranker_card_share)

    def test_same_card_usage_in_a_different_position_is_not_transferred(self):
        card = market_card(100, '수비수', 'CB')
        evidence = {'ranker': {'positions': {}, 'cards': {'CDM': {str(card[0]): 20}}}}
        option = self.options([card], evidence)[0]
        self.assertIsNone(option.ranker_card_share)
        self.assertIsNone(option.ranker_player_share)

    def test_evidence_keeps_exact_grade_and_all_grade_usage_as_separate_fields(self):
        raw = {'ranker': {'date': '2026-12-31', 'rank_to': 1000, 'positions': {'CB': {'870000100:11': .3}},
                          'cards': {'CB': {'870000100': .8}, 'CDM': {'invalid': 5}}}}
        result = squad_evidence.current_evidence(raw, date(2027, 1, 1))['ranker']
        self.assertEqual(result['positions']['CB']['870000100:11'], .3)
        self.assertEqual(result['cards'], {'CB': {'870000100': .8}})
        self.assertEqual(squad_evidence.current_evidence(raw, date(2027, 1, 10)), {})

    def test_collector_reads_both_official_charts_outside_the_recommendation_request(self):
        page = BeautifulSoup('<input id="strDate" value="2026.12.31"><input id="hidType" value="50">', 'html.parser')
        def chart(filters, position, grouped):
            return {'870000100' if grouped else '870000100:11': {'percent': .8 if grouped else .3}}
        with patch.object(squad_evidence, '_page', return_value=page), patch.object(squad_evidence, '_position_pick_chart', side_effect=chart) as read:
            result = squad_evidence._ranker_snapshot()
        self.assertEqual(read.call_count, len(squad_evidence._RANK_FIELDS) * 2)
        self.assertEqual(result['positions']['CB'], {'870000100:11': .3})
        self.assertEqual(result['cards']['CB'], {'870000100': .8})

    def test_trait_logos_use_verified_codes_and_keep_intrinsic_and_added_sources(self):
        option = self.options([market_card(100, '선수', 'CB', traits=(53,))], {})[0]
        result = scout_squad.lineup_player(option, scout_squad.labels()['traits'])
        icons = result['new_traits']['icons']
        self.assertEqual(icons[0]['code'], 53)
        self.assertEqual(icons[0]['source'], 'intrinsic')
        self.assertEqual(icons[1]['source'], 'additional')
        self.assertTrue(all(icon['icon_url'].endswith(f"trait_icon_{icon['code']:02d}.png") for icon in icons))
