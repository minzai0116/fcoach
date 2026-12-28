from unittest import TestCase
from unittest.mock import patch

from app.services import scout_coach as coach, scout_card_compare as cards, scout_squad_chat as squads
from app.services import scout_player_questions as questions
from app.services.scout_inference import CoachUnavailable
from app.services.scout_squad_history import REAL_2017


CATALOG = {1: '호나우두', 2: '리오넬 메시', 840000001: '호나우두', 827000001: '호나우두', 900000002: '리오넬 메시'}
SEASONS = {'LE': (840,), 'BDO': (827,), 'UC': (900,)}


class December28QuestionsTest(TestCase):
    def setUp(self):
        self.names = patch.object(cards.player_name_catalog, 'get', return_value=CATALOG)
        self.names.start(); self.addCleanup(self.names.stop)
        self.seasons = patch.object(cards, '_season_codes', return_value=SEASONS)
        self.seasons.start(); self.addCleanup(self.seasons.stop)

    def test_spaced_conjunction_keeps_the_requested_player_when_a_card_does_not_exist(self):
        with patch.object(cards, '_card') as ability, patch.object(coach, '_ask_model') as model:
            reply = coach.answer(None, None, 'le 호나우두 와 bdo 메시 중 11카 어느것이 장기적으로 투자물건으로 좋을까?')
        self.assertIn('BDO 시즌 리오넬 메시', reply['answer'])
        self.assertIn('확인하지 못했어요', reply['answer'])
        self.assertIn('가격 상승', reply['answer'])
        ability.assert_not_called(); model.assert_not_called()

    def test_explicit_named_recommendation_retains_eleven_grade_in_the_followup(self):
        card = {'name': '호나우두', 'season_code': 'LE', 'grade': 11, 'positions': {'ST': 140},
                'salary': 31, 'bp': '500000000', 'attributes': {'골 결정력': 145}, 'gold_traits': []}
        with patch.object(questions, '_card', return_value=card) as ability, patch.object(coach, '_ask_model') as model:
            first = coach.answer(None, None, 'le 호나우두 11카 추천')
            second = coach.answer(None, None, 'le 호나우두가 현재 투톱 중 한자리로 좋지? 바르셀로나야', first['conversation'])
        self.assertIn('LE 호나우두 11강', first['answer'])
        self.assertIn('LE 호나우두 11강', second['answer'])
        self.assertEqual([call.args for call in ability.call_args_list], [(840000001, 11), (840000001, 11)])
        model.assert_not_called()

    def test_unavailable_classifier_produces_a_specific_question_instead_of_a_503(self):
        with patch.object(coach, '_ask_model', side_effect=CoachUnavailable('upstream_connection')):
            reply = coach.answer(None, None, '호나우두 추천')
        self.assertIn('호나우두', reply['answer'])
        self.assertIn('BP 예산과 포지션', reply['answer'])

    def test_manager_squad_asks_only_for_missing_constraints_and_remembers_brazil(self):
        with patch.object(squads, 'affiliation_colors', return_value=[{'id': 1, 'name': '브라질'}]):
            first = coach.answer(None, None, '브라질 감독모드 슈챔 스쿼드')
            second = coach.answer(None, None, '41212 호나우두 쓰는 중이야', first['conversation'])
        self.assertIn('포메이션과 전체 BP 예산', first['answer'])
        self.assertIn('전체 BP 예산만', second['answer'])
        state = coach._load(second['conversation'])['squad_builder']['settings']
        self.assertEqual((state['team'], state['formation'], state['mode']), ('브라질', '4-1-2-1-2', 'manager'))
        self.assertEqual(state['pins'][0]['name'], '호나우두')

    def test_historical_roster_pins_all_eleven_and_keeps_the_budget(self):
        names = {i: name for i, name in enumerate(REAL_2017.values(), 1)}
        names.update({840000000 + i: name for i, name in enumerate(REAL_2017.values(), 1)})
        with (patch.object(cards.player_name_catalog, 'get', return_value=names),
              patch.object(squads, 'affiliation_colors', return_value=[{'id': 1, 'name': '레알 마드리드'}]),
              patch.object(squads, 'build_squad', return_value=(None, '고정 선수 예산을 확인해주세요.')) as build):
            first = coach.answer(None, None, '3억 스쿼드 1617시즌 레알마드리드 짜줘')
            second = coach.answer(None, None, '17시즌 레알마드리드', first['conversation'])
            third = coach.answer(None, None, '호날두', second['conversation'])
        settings = build.call_args.args[0]
        self.assertEqual((settings['budget'], settings['formation']), (300_000_000, '4-3-3'))
        self.assertEqual({p['name'] for p in settings['pins']}, set(REAL_2017.values()))
        self.assertIn('3억 BP', third['answer'])
        self.assertIn('크리스티아누 호날두', third['answer'])
