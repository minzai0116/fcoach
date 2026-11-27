from unittest import TestCase
from unittest.mock import patch

from app.services import scout_coach
from app.services.scout_game_guide import guide_answer


class ScoutGameGuideTest(TestCase):
    def test_training_question_returns_official_trigger_without_model_or_feed(self):
        with (patch.object(scout_coach, '_ask_model') as model,
              patch.object(scout_coach, 'get_public_feed') as feed):
            result = scout_coach.answer(None, None, '티키타카 훈련코치에 대해 알려줘')
        self.assertTrue(result['game_guide'])
        self.assertIn('세 번째 볼 터치 전에 짧은 패스', result['answer'])
        self.assertEqual([row['url'].split('=')[-1] for row in result['sources']], ['2562', '6367'])
        model.assert_not_called()
        feed.assert_not_called()

    def test_compares_training_traits_and_tactical_settings(self):
        comparison = guide_answer('티키타카 전술 이해 vs 다이렉트 패스 전술 이해 차이')
        self.assertIn('세 번째 볼 터치', comparison['answer'])
        self.assertIn('후방이나 중앙', comparison['answer'])
        settings = guide_answer('빠른 빌드업이랑 느린 빌드업 차이 알려줘')
        self.assertIn('빠른 빌드업', settings['answer'])
        self.assertIn('느린 빌드업', settings['answer'])
        self.assertEqual(len(settings['sources']), 1)

    def test_general_gameplay_questions_use_topic_sources(self):
        cases = (
            ('박스 안 선수 수치는 뭐야?', '4~7', 'note_FCO_202307'),
            ('11카 훈련코치 추가 슬롯을 중복으로 달 수 있어?', '중복 장착', '6006'),
            ('11월 훈련코치 모집 뭐가 바뀌었어?', '최대 10성', '6367'),
            ('7강에서 8강 강화 확률이 부스트 게이지 50%면 몇 퍼센트야?', '3.5%', '5106'),
            ('7강 강화 실패하면 복구 확률이 어떻게 돼?', '동일한 선수를 재료', '5106'),
            ('크리티컬 강화 확률은 무슨 뜻이야?', '강화에 성공한 시도 중', '5106'),
            ('팀컬러는 어떻게 적용돼?', '강화 팀컬러', 'datacenter/teamcolor'),
            ('감독모드는 어떻게 하는 거야?', 'AI가 경기를 진행', 'n4articlesn=245'),
            ('이적시장 수수료 쿠폰은 언제 써?', '판매 대금', 'n4articlesn=95'),
        )
        for question, phrase, source in cases:
            with self.subTest(question=question):
                result = guide_answer(question)
                self.assertIn(phrase, result['answer'])
                self.assertTrue(any(source in item['url'] for item in result['sources']))

    def test_existing_card_tactic_ranker_and_patch_questions_keep_their_routes(self):
        for message in ('4-2-2-2 크로스 전술 추천해줘', '티키타카 전술 추천해줘', '수비 역습 막는 전술 추천해줘',
                        '모먼트 반바 금카 vs FSL 반바 10카 중 뭐가 나아?', '최근 패치 내용 알려줘',
                        '스피드스터 무슨 효과야?', '내 스쿼드에 어떤 팀컬러가 적용돼?', '랭커 비교에서 패스 설명해줘',
                        '반가워'):
            with self.subTest(message=message):
                self.assertIsNone(guide_answer(message))
