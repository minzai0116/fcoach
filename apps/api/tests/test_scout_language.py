from unittest import TestCase
from unittest.mock import patch

from app.services import scout_card_compare, scout_coach, scout_shop, scout_training, scout_upgrade


class ScoutLanguageTest(TestCase):
    def test_compact_comparison_resolves_season_aliases_and_preserves_explicit_grades(self):
        catalog = {777000001: '마르코 반바스텐', 778000001: '마르코 반바스텐'}
        metadata = {777: {'image': '/24TS.png'}, 778: {'image': '/25UCL.png'}}

        def compare(message, *_args, confirmed_cards=None):
            cards, note = (confirmed_cards, None) if confirmed_cards else scout_card_compare._card_refs(message)
            self.assertIsNone(note)
            return {'answer': '비교', 'card_comparison': {'cards': [{'sp_id': sp_id, 'grade': grade} for sp_id, grade in cards]}}

        with (patch.object(scout_card_compare, '_season_meta_map', return_value=metadata),
              patch.object(scout_card_compare.player_name_catalog, 'get', return_value=catalog),
              patch.object(scout_coach, 'compare_cards', side_effect=compare),
              patch.object(scout_coach, '_ask_model') as model):
            for question in ('24토츠 반바금카vs25챔 반바 은카', '24토츠 반바 금카랑25챔스 반바 은카 뭐 씀?'):
                with self.subTest(question=question):
                    first = scout_coach.answer(None, None, question)
                    again = scout_coach.answer(None, None, '그럼 둘다 10카?', first['conversation'])
                    self.assertEqual([card['grade'] for card in first['card_comparison']['cards']], [8, 5])
                    self.assertEqual(again['card_comparison']['cards'],
                                     [{'sp_id': 777000001, 'grade': 10}, {'sp_id': 778000001, 'grade': 10}])
            model.assert_not_called()

    def test_new_shop_or_training_question_ignores_earlier_card_comparison(self):
        prior = scout_coach._store({'compare_question': '26FSL 호돈 8카 vs UC 카카 8카', 'compare_cards': [1, 2]})
        with (patch.object(scout_coach, 'shop_answer', side_effect=lambda msg: {'answer': str(scout_shop._shop_budget(msg))}),
              patch.object(scout_training, 'training_coach_usages', side_effect=lambda slots: dict.fromkeys(slots)),
              patch.object(scout_coach, '_ask_model') as model,
              patch.object(scout_coach, 'compare_cards') as compare):
            shop = scout_coach.answer(None, None, '5500fc로 뭐삼?', prior)
            training = scout_coach.answer(None, None, '요즘 수미훈코 뭐 씀?', prior)
            rules = scout_coach.answer(None, None, '키퍼 집훈 속가 어케 찍음?', prior)
            self.assertEqual(shop['answer'], "('FC', 5500)")
            self.assertEqual(scout_coach._load(training['conversation'])['training_coach']['position'], 'DM')
            self.assertIn('GK 반응속도', rules['answer'])
            self.assertIn('n4ArticleSN=5511', rules['sources'][0]['url'])
            compare.assert_not_called()
            model.assert_not_called()

    def test_community_season_list_resolves_a_shared_player_and_asks_for_grade(self):
        catalog = {777000001: '디에고 포를란', 778000001: '디에고 포를란'}
        metadata = {777: {'image': '/WG.png'}, 778: {'image': '/DR.png'}}
        question = '포를란 대장시즌 wg,dr 뭐가 나음?'
        with (patch.object(scout_card_compare, '_season_meta_map', return_value=metadata),
              patch.object(scout_card_compare.player_name_catalog, 'get', return_value=catalog),
              patch.object(scout_coach, '_ask_model') as model):
            reply = scout_coach.answer(None, None, question)
            self.assertIn('WG·DR 각각 몇 강으로 비교할까요?', reply['answer'])
            refined = scout_card_compare.refine_comparison(question, '10카')
            self.assertEqual(scout_card_compare._card_refs(refined)[0], [(777000001, 10), (778000001, 10)])
            self.assertFalse(scout_card_compare.comparison_question('CAM, CM 중에 뭐 씀?'))
            model.assert_not_called()

    def test_formation_and_crossing_shorthand_keep_distinct_intents(self):
        with patch.object(scout_coach, '_ask_model') as model:
            result = scout_coach.answer(None, None, '4141이랑 4123 뭐가 나음?')
            self.assertIn('4-1-4-1', result['answer'])
            self.assertIn('4-1-2-3', result['answer'])
            crossing = scout_coach.answer(None, None, '4222 뚝배기 세팅 어케함?')
            self.assertEqual(crossing['tactics']['formation'], '4-2-2-2')
            model.assert_not_called()

    def test_whole_squad_is_not_silently_reinterpreted_as_attack_only(self):
        with (patch.object(scout_coach, 'start_search') as search, patch.object(scout_coach, '_ask_model') as model):
            team = scout_coach.answer(None, None, '4123 100억 팀갈 추천')
            self.assertIn('공격진에 쓸 BP', team['answer'])
            search.assert_not_called()
            model.assert_not_called()

    def test_attack_shorthand_keeps_formation_budget_and_trait_priority(self):
        with (patch('app.services.scout_attack_chat.comparison_colors', return_value={'colors': [], 'defaults': []}),
              patch.object(scout_coach, 'start_search', return_value={'id': 'pending'}) as search,
              patch.object(scout_coach, '_ask_model') as model):
            scout_coach.answer(None, None, '4123 금카 공격진 100억 이하, 전체 팀컬러에서 스스트릭 우선으로 짜줘')
            self.assertEqual(search.call_args.kwargs['formation'], '4-1-2-3')
            self.assertEqual(search.call_args.kwargs['budget'], 10_000_000_000)
            self.assertEqual(search.call_args.kwargs['trait_codes'], [63, 65])
            model.assert_not_called()

    def test_my_defensive_midfield_shorthand_selects_only_the_defensive_slot(self):
        players = [{'position': position, 'lineup_role': 'starter', 'sp_id': sp_id, 'name': name, 'grade': 10}
                   for sp_id, position, name in ((1, 'CDM', '선수 가'), (2, 'CAM', '선수 나'))]
        with (patch.object(scout_coach, 'get_public_feed', return_value={'players': players}),
              patch.object(scout_upgrade, 'named_affiliation', return_value=None),
              patch.object(scout_coach, '_recommend', return_value={'grade_range': (8, 10), 'candidates': []}) as recommend):
            scout_coach.answer('my-feed', None, '내 볼란치 뭐 씀 30억')
        self.assertEqual(recommend.call_args.args[0]['position'], 'CDM')
        self.assertEqual(recommend.call_args.args[0]['budget'], 3_000_000_000)
