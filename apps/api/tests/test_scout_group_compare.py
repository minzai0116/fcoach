from datetime import datetime
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from app.services import scout_coach, scout_group_compare as group
from app.services.scout_currency import currency_answer
from app.services.scout_language import normalize_question


class GroupComparisonTest(unittest.TestCase):
    def test_structured_player_comparison_keeps_exact_values_and_missing_candidates(self):
        ids = (861001625, 855000005, 851243580)
        players = ('티에리 앙리', '이언 러시', '로이스 오펜다')
        groups = [[group.Candidate(name, (card_id,), 10, True)] for name, card_id in zip(players, ids)]
        data = [{'sp_id': card_id, 'grade': 10, 'name': name, 'bp': bp, 'salary': 32,
                 'positions': {'ST': 140}, 'color_ids': [9], 'season_code': season,
                 'attributes': {'골 결정력': finish, '속력': speed}}
                for card_id, name, bp, season, finish, speed in zip(ids, players, ('400000000', '857000000', '826000000'),
                                                                   ('WG', 'FAC', '25DP'), (143, 144, 137), (148, 144, 144))]
        with (patch.object(group, 'affiliation_colors', return_value=[{'id': 9, 'name': '유벤투스'}]),
              patch.object(group, '_card', side_effect=lambda card_id, grade: dict(zip(ids[:2], data[:2])).get(card_id))):
            reply, saved = group.compare_groups('유벤 원톱 10억 이하', groups, None)
        view = reply['group_comparison']
        self.assertEqual(view['scope'], ['예산 10억 BP 이하', '유벤투스'])
        self.assertEqual(view['preferred'], 1)
        self.assertEqual(view['options'][0]['bp'], '400000000')
        self.assertEqual(view['options'][0]['cards'][0]['metrics'], [{'label': '골 결정력', 'value': 143}, {'label': '속력', 'value': 148}])
        self.assertEqual(view['options'][2]['cards'], [])
        self.assertTrue(view['options'][2]['issues'])
        self.assertEqual(len(saved), 2)

    def test_mixed_positions_keep_platinum_default_and_report_off_position_card(self):
        players = {868138449: '카카', 850138449: '카카', 877138449: '카카',
                   848226161: '마르코스 요렌테', 868045674: '마이클 에시앙'}
        seasons = {'FSL': (850, 868), '25FSL': (850,), '26FSL': (868,), 'WS': (848,), 'UC': (877,)}
        roles = {848226161: {'CM': 145}, 868045674: {'CDM': 145}}

        def ability(card, grade):
            return {'sp_id': card, 'grade': grade, 'name': players[card], 'bp': '1000000000', 'salary': 29,
                    'positions': roles.get(card, {'CAM': 145}), 'color_ids': [1018],
                    'season_code': next(code for code, ids in seasons.items() if ids == (card // 1000000,)),
                    'attributes': {'짧은 패스': 141, '가로채기': 138, '시야': 145}}

        question = ('레알마드리드 하고있어. 백금캐미 할거고 cam에 fsl카카11카+ cdm ws마르코스요렌테 '
                    'vs cam uc카카 9카 + cdm fsl 에시앙 11카 비교해줘')
        with (patch.object(group.player_name_catalog, 'get', return_value=players),
              patch.object(group, '_season_codes', return_value=seasons),
              patch.object(group, '_card', side_effect=ability),
              patch.object(group, 'affiliation_colors', return_value=[{'id': 1018, 'name': '레알 마드리드'}])):
            groups, note = group.request_groups(question)
            result, saved = group.compare_groups(question, groups, None)
        self.assertIsNone(note)
        self.assertEqual([(card[0], card[1], card[3]) for row in saved for card in row],
                         [(868138449, 11, 'CAM'), (848226161, 11, 'CDM'), (877138449, 9, 'CAM'), (868045674, 11, 'CDM')])
        self.assertIn('포지션 조합 비교', result['answer'])
        self.assertIn('백금 1/2명', result['answer'])
        self.assertIn('등록 포지션은 CM', result['answer'])
        self.assertEqual(group.saved_groups(saved), groups)
        view = result['group_comparison']
        self.assertTrue(view['is_lineup'])
        self.assertIn('등록 포지션을 우선하면 2번', view['notice'])
        self.assertEqual([card['position'] for card in view['options'][0]['cards']], ['CAM', 'CDM'])

    def test_forum_evolution_request_answers_whether_a_trait_is_added(self):
        message = normalize_question('FSL 진화 안 된 거 사서 진화시키면 신특도 붙는건가요?')
        result = currency_answer(message, now=datetime(2026, 12, 12, tzinfo=ZoneInfo('Asia/Seoul')))
        self.assertIn('신규 특성이 부여된 EVO 카드', result['answer'])
        self.assertIn('스피드스터', result['answer'])
        self.assertIn('6418', result['sources'][0]['url'])

    def test_forum_three_player_question_keeps_the_dominant_player_identity(self):
        players = {839001625: '티에리 앙리', 852000005: '이언 러시',
                   839243580: '로이스 오펜다', 852243580: '로이스 오펜다', 841070001: '로이스 오펜다'}
        with (patch.object(group.player_name_catalog, 'get', return_value=players),
              patch.object(group, '_season_codes', return_value={})):
            groups, note = group.request_groups('유벤 10억 있는데 원톱 앙리? 러시? 오펜다?')
        self.assertIsNone(note)
        self.assertEqual([items[0].name for items in groups], ['티에리 앙리', '이언 러시', '로이스 오펜다'])
        self.assertEqual(groups[-1][0].ids, (839243580, 852243580))

    def test_forum_pair_compares_four_cards_and_checks_total_constraints(self):
        players = {839020801: '크리스티아누 호날두', 846020801: '크리스티아누 호날두',
                   852016523: '카림 벤제마'}
        seasons = {'NO7': (839,), 'DCB': (846,), 'FAC': (852,)}
        market = [[852016523, '카림 벤제마', 'FAC', 30, [5, 4], {'ST': 140},
                   {'9': 140000000, '10': 300000000}, [7], [], 1]]
        def card(sp_id, grade):
            price = {839020801: 960000000, 846020801: 600000000, 852016523: market[0][6][str(grade)]
                     if sp_id == 852016523 else 0}[sp_id]
            return {'sp_id': sp_id, 'grade': grade, 'name': players[sp_id], 'bp': str(price),
                    'season_code': next(code for code, ids in seasons.items() if sp_id // 1000000 in ids),
                    'positions': {'ST': 150}, 'color_ids': [7], 'salary': 39 if sp_id == 839020801 else 30,
                    'attributes': {'속력': grade + 130, '가속력': grade + 130, '위치 선정': 140, '골 결정력': 140}}

        message = normalize_question('레알 10억 이하, 급여 65 이하, 침투 위주. '
                                     '넘세두 백금 + 벤제마 9카 vs BCD두 백금 + 벤제마 10카 이거 조합 고민인데')
        with (patch.object(group.player_name_catalog, 'get', return_value=players),
              patch.object(group, '_season_codes', return_value=seasons),
              patch.object(group, 'indexed_cards', return_value=market),
              patch.object(group, 'affiliation_colors', return_value=[{'id': 7, 'name': '레알 마드리드'}]),
              patch.object(group, '_card', side_effect=card) as quote):
            candidates, note = group.request_groups(message)
            result, saved = group.compare_groups(message, candidates, None)
        self.assertIsNone(note)
        self.assertEqual([[row[:2] for row in side] for side in saved],
                         [[[839020801, 11], [852016523, 9]], [[846020801, 11], [852016523, 10]]])
        self.assertEqual(len(result['sources']), 4)
        self.assertEqual(quote.call_count, 4)
        self.assertIn('레알 마드리드 자격 2/2', result['answer'])
        self.assertIn('예산 초과 · 급여 초과', result['answer'])
        self.assertIn('조건 충족 · DCB', result['answer'])

    def test_style_followup_uses_exact_cards_from_previous_two_card_comparison(self):
        first = {'answer': '비교', 'card_comparison': {'cards': [
            {'sp_id': 820037576, 'grade': 10, 'name': '호나우두'},
            {'sp_id': 820023981, 'grade': 11, 'name': '펠레'},
        ]}}
        original = 'Wg호나우두 10카랑 wg 펠레 11카 비교해줘'
        followup = '침투 위주의 플레이에도 펠레가 나아?'
        with (patch.object(scout_coach, 'compare_cards', return_value=first) as compare,
              patch.object(group.player_name_catalog, 'get', return_value={37576: '호나우두', 23981: '펠레'})):
            result = scout_coach.answer(None, None, original)
            scout_coach.answer(None, None, followup, result['conversation'])
        self.assertEqual(compare.call_args.args[0], original)
        self.assertEqual(compare.call_args.kwargs['confirmed_cards'], [(820037576, 10), (820023981, 11)])
        self.assertEqual(compare.call_args.kwargs['style_message'], followup)
