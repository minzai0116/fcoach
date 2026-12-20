from unittest import TestCase
from unittest.mock import patch

from app.services import scout_coach, scout_training
from app.services.scout_training_choices import alternative, gold_advice, legal_training


_CHART = {'updated_at': '2026-12-20T10:00:00+09:00', 'combinations': [
    {'rank': 1, 'codes': [12, 30, 44], 'ratio': .1339},
    {'rank': 2, 'codes': [12, 2, 30], 'ratio': .097},
    {'rank': 3, 'codes': [12, 13, 44], 'ratio': .0836},
    {'rank': 4, 'codes': [2, 30, 6], 'ratio': .0684},
    {'rank': 5, 'codes': [12, 2, 38], 'ratio': .048},
]}


class TrainingChoicesTest(TestCase):
    def test_real_training_followups_keep_position_and_choose_an_alternative(self):
        with (patch.object(scout_training, 'training_coach_usages', side_effect=lambda slots: dict.fromkeys(slots, _CHART)),
              patch.object(scout_coach, '_ask_model') as model):
            first = scout_coach.answer(None, None, '랭커 수미 훈코 뭐 씀?')
            optional = scout_coach.answer(None, None, '능몸이 필수야?', first['conversation'])
            alternative_reply = scout_coach.answer(None, None, '퍼터 안쓰면 어떤데?', optional['conversation'])
            state = scout_coach._load(alternative_reply['conversation'])['training_coach']
            centerback = scout_coach.answer(None, None, '그럼 센터백은?', alternative_reply['conversation'])
        self.assertEqual((state['position'], state['excluded']), ('DM', [30]))
        self.assertIn('필수인 것은 아니에요', optional['answer'])
        self.assertIn('코치 제안', optional['answer'])
        self.assertIn('CDM·LDM·RDM 추천 · 능숙한 몸 싸움 + 스탠딩 태클 향상 + 재정비', alternative_reply['answer'])
        self.assertIn('공식 공개 인기 조합 3위', alternative_reply['answer'])
        self.assertIn('신규 특성 방향 · 2개의 심장 + 와일드 태클러', alternative_reply['answer'])
        self.assertIn('CB 추천', centerback['answer'])
        self.assertIn('프레데터 + 파이터', centerback['answer'])
        model.assert_not_called()

    def test_multiple_exclusions_survive_style_changes_and_explicit_reinclusion(self):
        with patch.object(scout_training, 'training_coach_usages', side_effect=lambda slots: dict.fromkeys(slots, _CHART)):
            first = scout_coach.answer(None, None, '수미 훈코 추천해줘')
            removed = scout_coach.answer(None, None, '능몸이랑 퍼터 둘 다 빼줘', first['conversation'])
            passing = scout_coach.answer(None, None, '그럼 빌드업 위주로는?', removed['conversation'])
            state = scout_coach._load(passing['conversation'])['training_coach']
            self.assertEqual((state['position'], state['focus'], state['excluded']), ('DM', 'pass', [12, 30]))
            codes, official = alternative('CDM', 'pass', state, _CHART)
            self.assertEqual(len(set(codes)), 3)
            self.assertTrue({12, 30}.isdisjoint(codes))
            self.assertIsNone(official)
            added = scout_coach.answer(None, None, '퍼터는 다시 넣어줘', passing['conversation'])
        state = scout_coach._load(added['conversation'])['training_coach']
        self.assertEqual((state['excluded'], state['included']), ([12], [30]))

    def test_no_usage_data_still_gives_a_labelled_legal_coach_proposal(self):
        with patch.object(scout_training, 'training_coach_usages', side_effect=lambda slots: dict.fromkeys(slots)):
            first = scout_coach.answer(None, None, '수미 훈코 추천해줘')
            second = scout_coach.answer(None, None, '재정비 말고는?', first['conversation'])
        self.assertIn('CDM·LDM·RDM 추천', second['answer'])
        self.assertIn('코치 제안', second['answer'])
        self.assertNotIn('%', second['answer'])
        state = scout_coach._load(second['conversation'])['training_coach']
        self.assertIn(44, state['excluded'])

    def test_position_is_the_only_missing_detail_for_a_short_question(self):
        with patch.object(scout_training, 'training_coach_usages', side_effect=lambda slots: dict.fromkeys(slots)):
            first = scout_coach.answer(None, None, '능몸 필수야?')
            second = scout_coach.answer(None, None, '수미', first['conversation'])
        self.assertIn('어느 자리', first['answer'])
        self.assertIn('CDM·LDM·RDM 추천', second['answer'])

    def test_new_traits_are_distinct_from_training_coaches_and_off_topic_resets_context(self):
        with (patch.object(scout_training, 'training_coach_usages', side_effect=lambda slots: dict.fromkeys(slots, _CHART)) as usage,
              patch.object(scout_coach, '_ask_model') as model):
            first = scout_coach.answer(None, None, '수미 훈코 추천해줘')
            traits = scout_coach.answer(None, None, '그럼 신특 조합은?', first['conversation'])
            definition = scout_coach.answer(None, None, '퍼터 발동 조건 알려줘', traits['conversation'])
        self.assertEqual(usage.call_count, 1)
        self.assertIn('와일드 태클러', traits['answer'])
        self.assertIn('고유 특성', traits['answer'])
        self.assertIn('퍼스트 터치', definition['answer'])
        self.assertNotIn('training_coach', scout_coach._load(definition['conversation']))
        model.assert_not_called()

    def test_position_and_slot_limits_are_respected_for_every_fallback(self):
        for slot in ('CDM', 'CM', 'CAM', 'CB', 'LB', 'RW', 'ST', 'GK'):
            for focus in (None, 'defence', 'pass', 'shoot', 'cross', 'run'):
                with self.subTest(slot=slot, focus=focus):
                    codes, _ = alternative(slot, focus, {'excluded': [12, 30]}, None)
                    self.assertEqual(len(set(codes)), 3)
                    self.assertTrue(all(legal_training(code, slot) for code in codes))
                    self.assertTrue({12, 30}.isdisjoint(codes))

    def test_gold_suggestions_keep_an_existing_trait_and_respect_enhancement(self):
        text, _ = gold_advice('CDM', None, [{'code': 67}], 8)
        self.assertIn('프레데터', text)
        self.assertIn('2개의 심장', text)
        text, _ = gold_advice('CDM', None, [], 8)
        self.assertIn('두 특성을 완성할 수는 없어요', text)
        text, _ = gold_advice('CDM', None, [{'code': 67}], 7)
        self.assertIn('8강 미만', text)
        text, _ = gold_advice('CB', None, [{'code': 55}, {'code': 53}], 8)
        self.assertIn('2개의 심장', text)
        self.assertIn('와일드 태클러', text)

    def test_new_trait_exclusion_keeps_the_position_and_does_not_filter_training(self):
        first = scout_coach.answer(None, None, '수미 신특 조합 추천해줘')
        second = scout_coach.answer(None, None, '두심은 빼줘', first['conversation'])
        state = scout_coach._load(second['conversation'])['training_coach']
        self.assertEqual((state['position'], state['excluded_traits']), ('DM', [55]))
        self.assertNotIn('2개의 심장', second['answer'])
        self.assertIn('와일드 태클러', second['answer'])
        self.assertNotIn('excluded', state)

    def test_generic_fullback_and_specific_wing_followups_use_the_correct_roles(self):
        with patch.object(scout_training, 'training_coach_usages', side_effect=lambda slots: dict.fromkeys(slots, _CHART)) as usage:
            first = scout_coach.answer(None, None, '풀백 훈코 추천해줘')
            self.assertEqual(usage.call_args.args[0], ('LB', 'RB'))
            second = scout_coach.answer(None, None, '그럼 오른쪽 윙은?', first['conversation'])
            self.assertEqual(usage.call_args.args[0], ('RW',))
        self.assertIn('RW', second['answer'])
