import unittest
from unittest.mock import patch

from app.services import scout_coach, scout_tactics


def feed(name, depth, formation='4-2-2-2'):
    return {'author': name, 'formation': formation, 'mode': 1,
            'source_url': f'https://fconline.nexon.com/SquadMaker/feed/all?feedId={name}',
            'team_tactics': [{'key': 'defdepth', 'label': '수비 깊이', 'value': depth, 'status': 'present'}]}


class ScoutTacticsTest(unittest.TestCase):
    def test_only_same_formation_fsl_record_provides_an_observed_setting(self):
        archive = [
            {'name': 'other', 'player_id': 2, 'formation': '4-1-2-3'},
            {'name': 'Navy', 'player_id': 4, 'formation': '4-2-2-2'},
        ]
        for entry in archive:
            entry.update(date='2026-09-06', league='2026 FSL SUMMER', round='결승', opponent='Light',
                         image_url='https://ssl.nexon.com/tactics.png', team={'defdepth': 4})
        finding = {'id': 'defending:shots_against', 'family': 'defense', 'score': 2,
                   'mine': {'value': 6.2, 'matches': 30}, 'reference': {'value': 4.1}}
        profile = {'feed_id': 'my_feed', 'ranker': {'by_group': {'defending': {'weaknesses': [finding]}}}}
        with (patch.object(scout_tactics, '_archive', return_value=archive),
              patch.object(scout_tactics, 'get_public_feed', return_value=feed('my_feed', 7)),
              patch.object(scout_coach, '_ask_model') as model):
            analysis_key = scout_coach._store(profile)
            reply = scout_coach.answer('my_feed', None, '내 전술 좀 추천해줘', analysis_key=analysis_key)
            text, data = reply['answer'], reply['tactics']
            unavailable, mismatch = scout_tactics.recommend_tactics('my_feed', profile, 'other FSL 전술 추천')
        model.assert_not_called()
        self.assertEqual(text, '')
        self.assertEqual(data['source_count'], 1)
        result, = data['changes']
        self.assertEqual((result['before'], result['after'], result['source']['name']), (7, 4, 'Navy'))
        self.assertEqual(result['metric'], finding['mine'])
        self.assertEqual(result['source']['image_url'], archive[1]['image_url'])
        self.assertIsNone(mismatch)
        self.assertIn('FSL', unavailable)

    def test_tactic_chat_checks_analysis_connection_before_requesting_sources(self):
        with (patch.object(scout_tactics, 'get_public_feed') as provider,
              patch.object(scout_coach, '_ask_model') as model):
            result = scout_coach.answer('wrong_feed', None, '내 랭커 전술 추천해줘')
        provider.assert_not_called()
        model.assert_not_called()
        self.assertIsNone(result['tactics'])
        self.assertIn('경기 분석을 다시', result['answer'])

    def test_explicit_formation_uses_same_formation_archive_before_any_personal_feed(self):
        archive = [
            {'name': 'A', 'formation': '4-1-2-3', 'date': '2026-08-01', 'team': {'offwidth': 7, 'defdepth': 4}},
            {'name': 'B', 'formation': '4-1-2-3', 'date': '2026-08-02', 'team': {'offwidth': 7, 'defdepth': 4}},
            {'name': 'C', 'formation': '4-1-2-3', 'date': '2026-09-03', 'team': {'offwidth': 6, 'defdepth': 3}},
            {'name': 'D', 'formation': '4-2-2-2', 'date': '2026-09-04', 'team': {'offwidth': 9, 'defdepth': 1}},
        ]
        for index, entry in enumerate(archive, 1):
            entry.update(player_id=index, league='FSL', round='결승', opponent='Light', image_url='https://ssl.nexon.com/tactics.png')
        analysis = scout_coach._store({'feed_id': 'my_feed', 'formation': '4-2-2-2'})
        with (patch.object(scout_tactics, '_archive', return_value=archive),
              patch.object(scout_tactics, 'get_public_feed') as provider,
              patch.object(scout_coach, '_ask_model') as model):
            personal = scout_coach.answer('my_feed', None, '4123전술 추천해줘ㅜ', analysis_key=analysis)
            standalone = scout_coach.answer(None, None, '4-1-2-3 세팅 뭐가 좋아?')
            focused = scout_coach.answer(None, None, '4123 수비 안정 전술 추천')
            missing = scout_coach.answer('my_feed', None, '442 역습 전술 추천해줘', analysis_key=analysis)
        self.assertEqual(personal['formation_tactics'], standalone['formation_tactics'])
        data = personal['formation_tactics']
        self.assertEqual((data['kind'], data['formation'], data['source']['name']), ('formation_plan', '4-1-2-3', 'B'))
        self.assertEqual(data['settings'], [{'label': '수비 깊이', 'value': 4}, {'label': '공격 폭', 'value': 7}])
        self.assertIn('3건 중 2건', data['selection_reason'])
        self.assertEqual(focused['formation_tactics']['source']['name'], 'C')
        self.assertIn('4-1-2-3 FSL 팀 전술', personal['answer'])
        self.assertEqual(personal['sources'][0]['url'], data['source']['image_url'])
        self.assertNotIn('formation_tactics', missing)
        preset = missing['coach_tactics']
        self.assertEqual((preset['kind'], preset['formation']), ('coach_plan', '4-4-2'))
        buildup = next(row for row in preset['settings'] if row['label'] == '빌드업')
        self.assertEqual(buildup['value'], '긴 패스')
        self.assertIn('상대 라인이 높을 때', buildup['reason'])
        self.assertEqual(preset['personal'][0]['label'], '두 중앙 공격수 중 한 명')
        self.assertTrue(any('전술 가이드' in source['title'] for source in missing['sources']))
        provider.assert_not_called()
        model.assert_not_called()

    def test_play_style_followup_retains_formation_until_the_user_changes_it(self):
        analysis = scout_coach._store({'formation': '4-2-2-2'})
        with (patch.object(scout_tactics, '_archive', return_value=[]),
              patch.object(scout_coach, '_ask_model') as model):
            initial = scout_coach.answer(None, None, '442 역습 전술 추천해줘', analysis_key=analysis)
            linked = scout_coach.answer(None, None, '그럼 크로스 위주로는?', initial['conversation'], analysis)
            changed = scout_coach.answer(None, None, '그럼 433 크로스 위주로는?', linked['conversation'], analysis)
            reset = scout_coach.answer(None, None, '새 질문: 크로스 전술 추천해줘', changed['conversation'], analysis)

        self.assertEqual(initial['coach_tactics']['formation'], '4-4-2')
        plan = linked['tactics']
        self.assertEqual(plan['formation'], '4-4-2')
        self.assertIsNone(plan['fsl_reference'])
        settings = {row['label']: row for row in plan['coach_settings']}
        self.assertEqual((settings['공격 폭']['value'], settings['박스 안 선수']['value']), (8, 7))
        self.assertIn('8~10', settings['공격 폭']['reason'])
        self.assertIn('4~7', settings['박스 안 선수']['reason'])
        self.assertTrue(any('LM·RM' in step['label'] for step in plan['steps']))
        self.assertTrue(any('먼 포스트' in step['play'] for step in plan['steps']))
        self.assertIn('헤딩 슈팅', plan['check'])
        self.assertEqual(changed['tactics']['formation'], '4-3-3')
        self.assertEqual(reset['tactics']['formation'], '4-2-2-2')
        self.assertIsNone(scout_tactics.tactic_style_request('크로스포처 있는 선수 추천해줘'))
        model.assert_not_called()

    def test_two_target_men_crossing_request_wins_over_unrelated_weaknesses(self):
        heading = {'id': 'shooting:heading', 'value': .25, 'success': 3, 'trials': 12, 'matches': 9,
                   'usage_share': .2, 'usage_sample': {'success': 10, 'trials': 50, 'observed_matches': 8}}
        profile = {'formation': '4-2-2-2', 'own_groups': [{'metrics': [heading]}],
                   'ranker': {'weaknesses': [{'id': 'shooting:shot_type_8', 'family': 'finishing', 'score': 3}]}}
        with (patch.object(scout_tactics, 'get_public_feed') as provider,
              patch.object(scout_coach, '_ask_model') as model):
            question = '톱 두 명을 타깃으로 두고 윙으로 크로스해서 헤딩으로 득점하고 싶어. 전술 추천해줘.'
            analysis_key = scout_coach._store(profile)
            reply = scout_coach.answer(None, None, question, analysis_key=analysis_key)
            explicit = scout_coach.answer(None, None, question + ' FSL 기록을 참고해줘.', analysis_key=analysis_key)
        plan = reply['tactics']
        self.assertEqual(plan['fsl_reference'], explicit['tactics']['fsl_reference'])
        self.assertEqual(plan['kind'], 'crossing_plan')
        self.assertIn('두 공격수 모두 타겟맨', plan['steps'][0]['setting'])
        self.assertEqual(plan['metric'], heading)
        self.assertEqual(plan['heading_share'], {'shots': 10, 'total_shots': 50, 'matches': 8, 'value': .2})
        self.assertEqual(plan['fsl_reference']['source_count'], 9)
        self.assertEqual([setting['value'] for setting in plan['fsl_reference']['settings']], [6, 6])
        self.assertIn('5건에서 확인', plan['fsl_reference']['selection_reason'])
        provider.assert_not_called()
        model.assert_not_called()

    def test_crossing_plan_accepts_explicit_formation_and_works_without_a_feed(self):
        reply = scout_coach.answer(None, None, '433 고정인데 뚝배기랑 쌍타깃터 전술 알려줘')
        plan = reply['tactics']
        self.assertEqual(plan['formation'], '4-3-3')
        self.assertIn('중앙 톱 한 명', plan['intro'])
        self.assertIsNone(plan['metric'])
        self.assertIsNone(plan['fsl_reference'])
        self.assertEqual(next(row['value'] for row in plan['coach_settings'] if row['label'] == '공격 폭'), 8)
        self.assertIn('타겟맨', plan['steps'][0]['setting'])

    def test_crossing_reference_preserves_one_match_settings_and_scope(self):
        archive = [
            {'name': name, 'formation': shape, 'team': team, 'player_id': index}
            for index, (name, shape, team) in enumerate((
                ('WIDTH', '4-2-2-2', {'offwidth': 9, 'offplayerinbox': 4}),
                ('BOX', '4-2-2-2', {'offwidth': 4, 'offplayerinbox': 9}),
                ('BALANCED', '4-2-2-2', {'offwidth': 6, 'offplayerinbox': 7}),
                ('PARTIAL', '4-2-2-2', {'offwidth': 10}),
                ('OTHER', '4-2-3-1', {'offwidth': 9, 'offplayerinbox': 9}),
            ), start=1)
        ]
        for entry in archive:
            entry.update(date='2026-09-06', league='FSL', round='결승', opponent='opponent',
                         image_url='https://ssl.nexon.com/tactics.png')
        snapshot = {'feed_id': 'my_feed', 'formation': '4-2-2-2',
                    'team_tactics': [{'key': 'offwidth', 'status': 'present', 'value': 5},
                                     {'key': 'offplayerinbox', 'status': 'missing', 'value': None}]}
        analysis_key = scout_coach.remember_analysis({'coaching': {'squad_feed': {
            'author_status': 'matched', 'mode_status': 'matched', 'snapshot': snapshot,
        }}})
        with patch.object(scout_tactics, '_archive', return_value=archive):
            answer = scout_coach.answer('my_feed', None, '투톱 헤딩 전술 추천', analysis_key=analysis_key)
            no_match = scout_coach.answer('my_feed', None, 'OTHER 4222 헤딩 전술 추천', analysis_key=analysis_key)
        reference = answer['tactics']['fsl_reference']
        self.assertEqual(reference['source_count'], 3)
        self.assertEqual(reference['source']['name'], 'BALANCED')
        self.assertEqual([(row['value'], row['current']) for row in reference['settings']], [(6, 5), (7, None)])
        self.assertIsNone(no_match['tactics']['fsl_reference'])

    def test_numeric_tactic_chooses_smallest_useful_change_and_latest_match(self):
        def ref(target, date):
            return {**dict.fromkeys(scout_tactics._SOURCE_FIELDS, 'source'), 'date': date, 'settings': {'defdepth': target}}
        refs = [ref(3, '2026-09-06'), ref(5, '2026-08-09'), ref(5, '2026-08-12'), ref(7, '2026-09-07')]
        _, choice = next(scout_tactics._setting_options(scout_tactics._DEFENCE, {'defdepth': ('수비 깊이', 6)}, refs, set()))
        self.assertEqual((choice['after'], choice['source']['date']), (5, '2026-08-12'))
        self.assertIn('3건', choice['selection_reason'])

    def test_crossing_mention_does_not_override_defence_patch_and_card_comparison(self):
        for message, expected in (
            ('상대 크로스 막는 전술 추천해줘', 'tactics'),
            ('크로스 수비 전술 추천해줘', 'tactics'),
            ('헤딩 패치 내용 알려줘', 'patch'),
            ('크로스 전술 관련 패치 내용 알려줘', 'patch'),
            ('내 크로스 시도랑 헤딩 슈팅 비중 봐줘', 'crossing_tactics'),
            ('최근 경기 추이에서 내 헤딩 슈팅 비중 알려줘', 'trend_insight'),
            ('호돈 vs 케인 크로스 전술 마무리 비교해줘', 'card_compare'),
        ):
            with self.subTest(message=message):
                self.assertEqual(scout_coach._clear_intent(message, 0), expected)

    def test_focused_tactics_use_matching_records_and_observed_fsl_values(self):
        snapshot = feed('my_feed', 5)
        snapshot['team_tactics'].extend([
            {'key': 'offensive_style_chancecreation', 'label': '기회 만들기', 'value': '밸런스', 'status': 'present'},
            {'key': 'offensive_style_buildup', 'label': '빌드업', 'value': '긴 패스', 'status': 'present'},
        ])
        through = {'id': 'passing:through:success', 'value': .6, 'matches': 9}
        short = {'id': 'passing:short:success', 'value': .8, 'matches': 9}
        shots_against = {'id': 'defending:shots_against', 'value': 5.2, 'matches': 9}
        unrelated = {'id': 'shooting:conversion', 'value': .29, 'matches': 9}
        weakness = {'id': through['id'], 'reference': {'value': .7}}
        profile = {'feed_id': 'my_feed', 'own_groups': [{'metrics': [unrelated, through, short, shots_against]}],
                   'ranker': {'weaknesses': [weakness]}}
        cases = (
            ('수비 뒷공간으로 침투하는 전술 추천', '침투 전개', through, '긴 패스'),
            ('티키타카 세팅 추천', '패스 연결', short, '밸런스'),
            ('상대 역습 막는 전술 추천', '수비 안정', shots_against, 4),
        )
        with patch.object(scout_tactics, 'get_public_feed', return_value=snapshot):
            for message, title, metric, setting in cases:
                with self.subTest(message=message):
                    self.assertEqual(scout_coach._clear_intent(message, 0), 'tactics')
                    _, plan = scout_tactics.recommend_tactics('my_feed', profile, message)
                    self.assertEqual(plan['focus']['title'], title)
                    self.assertIn(metric, plan['focus']['metrics'])
                    self.assertNotIn(unrelated, plan['focus']['metrics'])
                    self.assertEqual(plan['changes'][0]['after'], setting)
            _, plan = scout_tactics.recommend_tactics('my_feed', {'feed_id': 'my_feed'}, '침투 전술 추천')
            self.assertEqual((plan['focus']['metrics'], plan['changes']), ([], []))
