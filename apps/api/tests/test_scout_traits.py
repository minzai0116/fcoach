from itertools import combinations
from unittest import TestCase
from unittest.mock import patch

from app.services import scout_coach
from app.services.feed_features import GOLD_TRAIT_CODES
from app.services.scout_notices import trait_name
from app.services.scout_traits import trait_question_answer


class ScoutTraitTests(TestCase):
    def test_all_new_traits_explain_effects_and_pairwise_differences(self):
        names = [trait_name(code) for code in sorted(GOLD_TRAIT_CODES)]
        catalog = trait_question_answer('신규 특성 17종 전부 설명해줘')
        self.assertEqual(len(catalog['answer'].splitlines()), len(names) + 1)
        for name in names:
            with self.subTest(trait=name):
                answer = trait_question_answer(f'{name} 발동 조건 알려줘')
                self.assertIn(f'• {name} · ', catalog['answer'])
                self.assertIn(f'• {name} · ', answer['answer'])
                self.assertTrue(answer['sources'])
        for left, right in combinations(names, 2):
            with self.subTest(left=left, right=right):
                answer = trait_question_answer(f'{left} vs {right} 뭐가 더 나아?')['answer']
                self.assertIn(f'• {left} · ', answer)
                self.assertIn(f'• {right} · ', answer)

    def test_community_combos_use_trait_explanations_before_card_comparison(self):
        with patch.object(scout_coach, '_ask_model') as model:
            for message, first, second in (
                ('두심스스 랑 라브트릭 비교하면 뭐가 더 나아?',
                 '2개의 심장 + 스피드스터', '라인 브레이커 + 트릭스터'),
                ('윙은 두심스스랑 라브트릭 중 뭐가 나아?',
                 '2개의 심장 + 스피드스터', '라인 브레이커 + 트릭스터'),
                ('프파랑프와중 뭐가 더 나아?', '프레데터 + 파이터', '프레데터 + 와일드 태클러'),
                ('프레데터 고정 파이터 vs 와태', '프레데터 + 파이터', '프레데터 + 와일드 태클러'),
                ('두심이랑 파이터 체력 차이', '2개의 심장', '파이터'),
            ):
                with self.subTest(message=message):
                    reply = scout_coach.answer(None, None, message)
                    left, right, *_ = reply['answer'].splitlines()
                    self.assertTrue(left.startswith(first))
                    self.assertTrue(right.startswith(second))
                    self.assertTrue(reply['sources'])
            model.assert_not_called()

    def test_other_requests_keep_their_specific_routing(self):
        for message in (
            'FSL 호돈 8카 두심 vs UC 카카 10카 라브',
            '300억으로 윙에 두심 스스 가능한 팀컬러 추천',
            '8카 스스 특성 장착 슬롯 몇 개야?',
            '센백 훈련코치 추천',
            '체이서 12월 10일 패치 알려줘',
        ):
            with self.subTest(message=message):
                self.assertIsNone(trait_question_answer(message))
