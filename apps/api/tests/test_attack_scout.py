import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock, patch

from app.services import attack_scout as scout
from app.services import attack_search, scout_attack_chat, scout_coach
from app.services.player_datacenter import DatacenterError
from app.services import player_datacenter


def card(sp_id, bp, salary, **positions):
    return {'sp_id': sp_id, 'name': str(sp_id), 'season_code': 'PTG',
            'bp': str(bp), 'salary': salary, 'positions': positions}


class AttackScoutTest(unittest.TestCase):
    def setUp(self):
        self.pick_rates = self.enterContext(patch.object(scout, 'attack_ranker_pick_rates', return_value=(None, {})))
        self.pick_counts = self.enterContext(patch.object(scout, 'attack_ranker_counts', return_value={}))

    def test_chat_applies_position_trait_alternatives_and_includes_both_center_backs(self):
        message = ('42211 공격진 LM,RM 스피드스터 or 2개의심장 특성 보유 / '
                   'ST,CAM 크로스포처 or 아크로바틱 보유 / CB 2명 파이터 보유중인 110억 팀 추천')
        teams = [{'id': 1, 'name': '비교 팀'}, {'id': 2, 'name': '센터백 1명'}]
        names = {
            'LM': (1, 63), 'RM': (2, 55), 'CAM': (3, 50), 'ST': (4, 51),
            'LCB': (5, 56), 'RCB': (6, 56),
        }
        records = [(card(881_000_000 + i, 10**9, 27, **{'CB' if slot.endswith('CB') else slot: 137}), trait)
                   for slot, (i, trait) in names.items()]

        def fetch(team, grade, positions, trait):
            rows = [player for player, intrinsic in records
                    if (team == 1 or player['sp_id'] != 881_000_006) and set(positions) & player['positions'].keys()
                    and (trait is None or trait == intrinsic)]
            return {'cards': rows, 'limit_reached': False}

        with (patch.object(scout_attack_chat, 'comparison_colors', return_value={'colors': teams, 'defaults': [1, 2]}),
              patch.object(scout_coach, 'start_search', return_value={'id': 'wide'}) as search,
              patch.object(scout, 'comparison_colors', return_value={'colors': teams, 'defaults': [1, 2]}),
              patch.object(scout, 'attack_cards', side_effect=fetch)):
            scout_coach.answer(None, None, message)
            settings = search.call_args.kwargs
            self.assertEqual(settings['slot_traits']['LM'], {'codes': [63, 55], 'match': 'any'})
            self.assertEqual(settings['slot_traits']['RCB'], {'codes': [56], 'match': 'any'})
            search_result = scout.recommend_attack(**{**settings, 'color_ids': [1, 2]})
        lineup, = search_result['lineups']
        self.assertEqual((lineup['id'], search_result['slot_count'], lineup['dual']), (1, 6, 0))
        for player in lineup['players']:
            self.assertEqual(player['intrinsic_traits'], [names[player['slot']][1]])
            self.assertIsNone(player['additional_trait'])

    def test_total_squad_value_trait_question_uses_all_team_colors_and_reports_progress(self):
        colors = {'colors': [{'id': 1, 'name': '비교 팀'}], 'defaults': [1]}
        tracking = '1' * 32
        with (patch.object(scout_attack_chat, 'comparison_colors', return_value=colors),
              patch.object(scout_coach, 'start_search', return_value={'id': 'wide', 'status': 'searching'}) as search,
              patch.object(scout_coach, '_ask_model') as model):
            reply = scout_coach.answer(None, None, '구단가치400억이면 두심스스를 쓴다면 어디가 효율이 제일좋아?',
                                       tracking_id=tracking)
        self.assertIn('공식 소속 팀컬러 전체', reply['answer'])
        self.assertEqual(search.call_args.kwargs['tracking_id'], tracking)
        self.assertEqual(search.call_args.kwargs['squad_budget'], 40_000_000_000)
        self.assertEqual(search.call_args.kwargs['budget'], 16_000_000_000)
        self.assertEqual(search.call_args.kwargs['trait_codes'], [55, 63])
        model.assert_not_called()

    def test_both_traits_need_inherent_trait_and_a_single_attachment(self):
        base = card(881000001, 10**9, 26, LB=138)
        rule = {'traits': (52, 65), 'requirement': 'all'}
        self.assertIsNone(scout._option(base, 'LB', 8, None, frozenset(), scout.DEFENCE_SLOTS, **rule))
        self.assertEqual(scout._option(base, 'LB', 8, None, frozenset({65}), scout.DEFENCE_SLOTS, **rule).additional, 52)

    def test_casual_winger_team_questions_use_two_slots_and_keep_both_traits(self):
        colors = {'colors': [{'id': 1, 'name': '비교 팀'}], 'defaults': [1]}
        with (patch.object(scout_attack_chat, 'comparison_colors', return_value=colors),
              patch.object(scout_coach, 'start_search', return_value={'id': 'wide'}) as search,
              patch.object(scout_coach, '_ask_model') as model):
            for ending in ('어디있을까여?', '추천좀'):
                with self.subTest(ending=ending):
                    first = scout_coach.answer(None, None, f'300억 쯤으로 두심 스스 윙어 되는 팀 {ending}')
                    self.assertEqual(first['attack_search'], {'id': 'wide'})
                    self.assertIn('양쪽 윙 합산 300억 BP', first['answer'])
                    settings = search.call_args.kwargs
                    self.assertEqual(settings['formation'], scout.WING_PAIR_SCOPE)
                    self.assertEqual(settings['budget'], 30_000_000_000)
                    self.assertIsNone(settings['color_ids'])
                    self.assertEqual(settings['trait_codes'], [scout.HEARTS, scout.SPEED])
                    self.assertTrue(settings['wing_dual_traits'])
                    self.assertNotIn('wing_min_weak_foot', settings)
                    scout_coach.answer(None, None, '그럼 약발4 이상', first['conversation'])
                    self.assertEqual(search.call_args.kwargs['formation'], scout.WING_PAIR_SCOPE)
                    self.assertEqual(search.call_args.kwargs['wing_min_weak_foot'], 4)
            model.assert_not_called()

    def test_winger_team_search_needs_no_striker_and_uses_its_own_market_profile(self):
        teams = [{'id': 1, 'name': '두 윙 보유'}, {'id': 2, 'name': '한쪽만 보유'}]
        left = card(100000001, 150, 26, LW=136)
        right = card(100000002, 250, 27, RW=139)
        profile = attack_search.market_profile(scout.WING_PAIR_SCOPE, 8, [scout.HEARTS, scout.SPEED])
        positions = ('LW', 'LM', 'RW', 'RM')
        self.assertEqual(profile.queries([1])[0], (1, 8, positions, None))

        def fetch(team, grade, roles, trait):
            self.assertEqual(roles, positions)
            rows = [left] if trait != scout.HEARTS else []
            if team == 1 and trait != scout.SPEED:
                rows.append(right)
            return {'cards': rows, 'limit_reached': False}

        with (patch.object(scout, 'affiliation_colors', return_value=teams),
              patch.object(scout, 'attack_cards', side_effect=fetch)):
            result = scout.recommend_attack(500, 8, 'both', [1, 2], scout.WING_PAIR_SCOPE,
                                            trait_codes=[scout.HEARTS, scout.SPEED], wing_dual_traits=True)
        self.assertTrue(result['wing_pair_only'])
        self.assertEqual(result['slot_count'], 2)
        lineup, = result['lineups']
        self.assertEqual(lineup['id'], 1)
        self.assertEqual(lineup['dual'], 2)
        self.assertEqual(lineup['total_bp'], '400')
        self.assertEqual([player['slot'] for player in lineup['players']], ['LW', 'RW'])

    def test_crossing_team_chat_keeps_the_whole_budget_separate_and_supports_followups(self):
        prompt = ('총 구단가치는 600억 좀 넘을거같고 포메이션은 42211에 주로 크로스 좋아합니다. '
                  '양쪽 윙 모두 약발4 이상에 두심스스 가능한 밸런스 좋은 팀 어디어디 있을까요?')
        colors = {'colors': [{'id': 1, 'name': '비교 팀'}], 'defaults': [1]}
        with (patch.object(scout_attack_chat, 'comparison_colors', return_value=colors),
              patch.object(scout_coach, 'start_search', return_value={'id': 'wide'}) as search,
              patch.object(scout_coach, '_ask_model') as model):
            first = scout_coach.answer(None, None, prompt)
            self.assertEqual(first['attack_search'], {'id': 'wide'})
            settings = search.call_args.kwargs
            self.assertEqual((settings['formation'], settings['squad_budget'], settings['budget']),
                             ('4-2-2-1-1', 60_000_000_000, 24_000_000_000))
            self.assertTrue(settings['estimated_attack_budget'] and settings['crossing'] and settings['wing_dual_traits'])
            self.assertIsNone(settings['color_ids'])
            self.assertEqual((settings['wing_min_weak_foot'], settings['trait_codes']), (4, [scout.HEARTS, scout.SPEED]))
            narrower = scout_coach.answer(None, None, '그럼 약발5 이상', first['conversation'])
            self.assertEqual(search.call_args.kwargs['wing_min_weak_foot'], 5)
            scout_coach.answer(None, None, '그럼 공격진 예산 180억으로', narrower['conversation'])
            self.assertEqual(search.call_args.kwargs['budget'], 18_000_000_000)
            self.assertEqual(search.call_args.kwargs['wing_min_weak_foot'], 5)
            self.assertNotIn('estimated_attack_budget', search.call_args.kwargs)
            model.assert_not_called()

    def test_both_wings_need_the_requested_weak_foot_and_two_active_traits(self):
        formation = '4-2-2-1-1'
        teams = [{'id': 1, 'name': '조건 충족'}, {'id': 2, 'name': '약발 조건 미달'}]

        def wing(pid, role, weak, overall):
            return {**card(pid, 150, 26, **{role: overall}), 'feet': {'left_foot': weak, 'right_foot': 5}}

        left = wing(100000001, 'LM', 4, 136)
        right = wing(100000002, 'RM', 4, 137)
        low_foot = wing(100000003, 'RM', 3, 149)
        no_intrinsic = wing(100000004, 'RM', 5, 150)
        center = [card(100000005, 100, 24, CAM=139), card(100000006, 200, 28, ST=138)]

        def fetch(team, grade, positions, trait):
            rows = {None: [left, low_foot, no_intrinsic, *center],
                    scout.SPEED: [left], scout.HEARTS: [low_foot]}
            if team == 1 and trait in (None, scout.HEARTS):
                rows[trait].append(right)
            return {'cards': rows[trait], 'limit_reached': False}

        with (patch.object(scout, 'affiliation_colors', return_value=teams),
              patch.object(scout, 'attack_cards', side_effect=fetch),
              patch.object(scout, 'card_ability', return_value={'attributes': {'크로스': 142, '커브': 141, '헤더': 147}})):
            result = scout.recommend_attack(800, 8, 'both', [1, 2], formation,
                                            wing_min_weak_foot=4, wing_dual_traits=True, crossing=True)
        lineup, = result['lineups']
        self.assertEqual([(p['slot'], p['sp_id']) for p in lineup['players']],
                         [('LM', left['sp_id']), ('CAM', center[0]['sp_id']), ('ST', center[1]['sp_id']), ('RM', right['sp_id'])])
        self.assertEqual(lineup['dual'], 2)
        self.assertEqual(lineup['players'][0]['role_stats'], {'크로스': 142, '커브': 141})
        self.assertEqual(lineup['players'][2]['role_stats'], {'헤더': 147})

    def test_blocking_host_reports_live_progress_to_both_matching_requests(self):
        with patch.dict(os.environ, {'VERCEL': '1', 'REDIS_URL': '', 'HABIT_LAB_REQUIRE_SHARED_COACH_STATE': '0'}):
            cache = attack_search.CacheClient()
            def recommend(*, progress, **kwargs):
                progress(0, 303)
                self.assertEqual(attack_search.get_tracked_search('first')['total'], 303)
                joined = attack_search.start_search(tracking_id='second', budget=100)
                self.assertEqual(joined['status'], 'searching')
                progress(303, 303)
                self.assertEqual(attack_search.get_tracked_search('second')['checked'], 303)
                return {'lineups': []}

            with (patch.object(attack_search, '_cache', cache),
                  patch.object(attack_search, 'recommend_attack', side_effect=recommend) as run):
                result = attack_search.start_search(tracking_id='first', budget=100)
                self.assertEqual(attack_search.get_tracked_search('first'), result)
                self.assertEqual(attack_search.get_tracked_search('second'), result)
                self.assertEqual(result['status'], 'complete')
                run.assert_called_once()

    def test_progress_estimates_remaining_time_only_after_observing_a_scan(self):
        cache = attack_search.CacheClient()
        elapsed = 100.0

        def clock():
            return elapsed

        def recommend(*, progress, **kwargs):
            nonlocal elapsed
            progress(0, 303)
            self.assertNotIn('eta_seconds', attack_search.get_tracked_search('estimate'))
            elapsed += 12
            progress(101, 303)
            self.assertEqual(attack_search.get_tracked_search('estimate')['eta_seconds'], 24)
            elapsed += 18
            progress(303, 303)
            self.assertNotIn('eta_seconds', attack_search.get_tracked_search('estimate'))
            return {'lineups': []}

        with (patch.dict(os.environ, {'VERCEL': '1', 'HABIT_LAB_REQUIRE_SHARED_COACH_STATE': '0'}),
              patch.object(attack_search, '_cache', cache),
              patch.object(attack_search, 'monotonic', side_effect=clock),
              patch.object(attack_search, 'recommend_attack', side_effect=recommend)):
            self.assertEqual(attack_search.start_search(tracking_id='estimate', budget=100)['status'], 'complete')

    def test_card_detail_supplies_gold_and_regular_intrinsic_traits(self):
        page = player_datacenter.BeautifulSoup('''
          <div class="skill_wrap">
            <img src="/traits/trait_icon_65.png" alt="트릭스터">
            <img src="/traits/trait_icon_13.png" alt="예리한 감아차기">
            <img src="/traits/trait_icon_13.png" alt="예리한 감아차기">
            <img src="/trainingTrait/training_trait_icon_065.png" alt="훈련 특성">
          </div>
          <img src="/traits/trait_icon_55.png" alt="다른 카드 특성">
        ''', 'html.parser')
        traits = player_datacenter._card_traits(page)
        self.assertEqual([(trait['code'], trait['is_gold'], trait['label']) for trait in traits],
                         [(65, True, '트릭스터'), (13, False, '예리한 감아차기')])

    def test_analysis_warmup_reuses_base_lists_for_all_colors(self):
        teams = [{'id': 2002}, {'id': 40399}]

        def fetch(color, grade, positions, trait):
            if color == 40399 and trait is None:
                raise DatacenterError('unavailable')
            return {'cards': []}

        with (patch.object(scout, 'affiliation_colors', return_value=teams),
              patch.object(scout, 'attack_cards', side_effect=fetch) as load):
            result = scout.warm_default_attack_cards()
        self.assertEqual(result, {'team_colors': 2, 'failed_lists': 1})
        self.assertEqual({(call.args[0], call.args[1], call.args[3]) for call in load.call_args_list},
                         {(2002, 8, None), (2002, 8, scout.SPEED), (2002, 8, scout.HEARTS), (40399, 8, None)})
        self.assertTrue(all({'ST', 'LW', 'RW'}.issubset(call.args[2]) for call in load.call_args_list))

    def test_card_batch_reads_cached_pages_and_flushes_only_successful_misses(self):
        cache = attack_search.CacheClient()
        redis = MagicMock()
        cache._redis = redis
        cached = {'cards': [], 'limit_reached': False}
        redis.mget.return_value = [json.dumps(player_datacenter._pack_attack_page(cached)), None, None]
        pipeline = redis.pipeline.return_value.__enter__.return_value
        grade, positions = 8, ('ST',)
        queries = [(color, grade, positions, None) for color in (1, 2, 3)]
        fresh = {'cards': [card(100001002, 200, 20, ST=130)], 'limit_reached': False}

        with (patch.object(player_datacenter, '_cache', cache),
              patch.object(player_datacenter, '_fetch_attack_cards', side_effect=[fresh, DatacenterError('failed')]) as fetch,
              ThreadPoolExecutor(max_workers=1) as pool,
              player_datacenter.attack_card_batch(queries)):
            for query, expected in zip(queries[:2], (cached, fresh)):
                self.assertEqual(scout.submit_profiled(pool, player_datacenter.attack_cards, *query).result(), expected)
            with self.assertRaises(DatacenterError):
                scout.submit_profiled(pool, player_datacenter.attack_cards, *queries[2]).result()

        redis.mget.assert_called_once()
        redis.get.assert_not_called()
        redis.setex.assert_not_called()
        self.assertEqual([call.args[0] for call in fetch.call_args_list], [2, 3])
        pipeline.setex.assert_called_once()
        self.assertIn(':2:8:ST:None', pipeline.setex.call_args.args[0])
        self.assertLessEqual(pipeline.setex.call_args.args[1], 300)
        self.assertEqual(player_datacenter._unpack_attack_page(json.loads(pipeline.setex.call_args.args[2])), fresh)
        pipeline.execute.assert_called_once()

    def test_player_list_parses_position_variant_and_reports_valid_empty_result(self):
        markup = """
        <div class="tr">
          <div class="info_top"><div class="name">선수</div><input name="Strong100001001" value="8/17"></div>
          <div class="info_middle"><span class="position fw"><span class="txt">ST</span>
            <span class="skillData_100001001">130</span></span><div class="foot">L4 - <strong>R5</strong></div></div>
          <span class="pay">25</span><span class="span_bp8" title="100,000">10만</span>
        </div>"""
        with (patch.object(player_datacenter._cache, 'get_json', return_value=None) as lookup,
              patch.object(player_datacenter._cache, 'set_json'),
              patch.object(player_datacenter, 'time', return_value=1700000000),
              patch.object(player_datacenter, '_markup', side_effect=[markup, '<div class="tr empty">검색 결과가 없습니다.</div>'])):
            rows = player_datacenter.attack_cards(1001, 8, ('ST',), None)['cards']
            empty = player_datacenter.attack_cards(1001, 8, ('ST',), scout.HEARTS)
        self.assertEqual(rows[0]['positions'], {'ST': 130})
        self.assertEqual(rows[0]['grade_prices'], {'8': '100000'})
        self.assertEqual(rows[0]['feet']['dominant_foot'], 'R')
        self.assertEqual(empty, {'cards': [], 'limit_reached': False, 'price_checked_at': 1700000000})
        self.assertEqual(lookup.call_count, 2)

    def test_new_trait_slot_adds_only_one_and_prioritizes_missing_trait(self):
        row = card(10, 100, 24, LM=133, LW=136)
        high = scout._option(row, 'LM', 8, scout.SPEED, frozenset({scout.SPEED}))
        low = scout._option(row, 'LM', 7, scout.SPEED, frozenset({scout.SPEED}))
        empty = scout._option(row, 'LM', 8, scout.HEARTS, frozenset())
        self.assertEqual((high.position, high.overall, high.additional, high.score[:3]),
                         ('LM', 133, scout.HEARTS, (1, 1, 1)))
        self.assertIsNone(low.additional)
        self.assertEqual((empty.additional, empty.score[:3]), (scout.HEARTS, (1, 1, 0)))
        self.assertIsNone(scout._option(row, 'RS', 8, None, frozenset()))

    def test_best_lineup_uses_budget_and_blocks_same_player_in_another_class(self):
        cards = [card(100001001, 60, 32, ST=141), card(200001001, 10, 37, RM=150),
                 card(100001002, 17, 24, CF=132), card(100001003, 19, 24, ST=134),
                 card(100001004, 30, 27, LB=150, LW=128), card(100001005, 20, 20, RM=129),
                 card(100001006, 12, 19, LM=114)]
        team = [{'id': 1018, 'name': '레알 마드리드'}]

        def search(color, grade, positions, trait):
            if trait == scout.SPEED:
                return {'cards': cards[:5]}
            return {'cards': [] if trait else cards}

        with (patch.object(scout, 'affiliation_colors', return_value=team),
              patch.object(scout, 'attack_cards', side_effect=search)):
            lineup = scout.recommend_attack(80, 8, 'both', [1018])['lineups'][0]
            empty = scout.recommend_attack(29, 8, 'both', [1018])
        self.assertEqual({p['sp_id'] for p in lineup['players']}, {200001001, 100001002, 100001003, 100001004})
        self.assertEqual((lineup['total_bp'], lineup['total_salary'], lineup['covered'], lineup['dual']), ('76', 112, 4, 4))
        self.assertEqual(empty['checked'][0]['status'], 'no_lineup')

    def test_budget_concentration_is_penalized_and_weak_striker_can_be_upgraded(self):
        budget = 10_000_000_000
        mbappe = card(100001001, 2_340_000_000, 31, ST=137)
        owen = card(100001002, 55_000_000, 30, ST=133)
        left = card(100001003, 468_000_000, 31, LM=138)
        expensive_right = card(100001004, 5_990_000_000, 32, RM=139)
        balanced_right = card(100001005, 208_000_000, 29, RM=136)
        eto = card(100001006, 833_000_000, 32, ST=140)
        duplicate = card(200001001, 100_000_000, 35, ST=144)
        expensive_striker = card(100001007, 8_500_000_000, 35, ST=146)
        dual = [mbappe, owen, left, expensive_right, balanced_right]
        pages = {None: {'cards': [*dual, eto, duplicate, expensive_striker]},
                 scout.SPEED: {'cards': dual}, scout.HEARTS: {'cards': []}}
        with (patch.object(scout, 'affiliation_colors', return_value=[{'id': 1018, 'name': '레알 마드리드'}]),
              patch.object(scout, 'attack_cards', side_effect=lambda *args: pages[args[-1]]) as fetch):
            lineup = scout.recommend_attack(budget, 8, 'speed', [1018])['lineups'][0]
        self.assertEqual(lineup['dual'], 4)
        self.assertEqual(lineup['total_overall'], 544)
        self.assertEqual(lineup['players'][-1]['sp_id'], balanced_right['sp_id'])
        original = next(player for player in lineup['players'] if player['sp_id'] == owen['sp_id'])
        upgrade = lineup['weak_slot_upgrade']
        self.assertEqual((upgrade['player']['sp_id'], upgrade['player']['slot']), (eto['sp_id'], original['slot']))
        self.assertEqual((upgrade['player']['overall'], upgrade['player']['additional_trait']), (140, scout.SPEED))
        self.assertEqual((upgrade['dual'], upgrade['total_bp']), (3, '3849000000'))
        self.assertEqual(fetch.call_count, 3)

    def test_invalid_team_and_partial_lookup_have_separate_outcomes(self):
        teams = [{'id': 1018, 'name': '레알 마드리드'}, {'id': 2002, 'name': '프랑스'}]

        def search(color, grade, positions, trait):
            if color == 1018:
                raise DatacenterError('upstream unavailable')
            return {'cards': []}

        with (patch.object(scout, 'affiliation_colors', return_value=teams),
              patch.object(scout, 'attack_cards', side_effect=search)):
            status = scout.recommend_attack(100, 8, 'both', [1018, 2002])['checked']
            self.assertEqual([team['status'] for team in status], ['unavailable', 'no_lineup'])
            with self.assertRaises(ValueError):
                scout.recommend_attack(100, 8, 'both', [1])
            with self.assertRaises(DatacenterError):
                scout.recommend_attack(100, 8, 'both', [1018])

    def test_bound_moment_is_excluded_from_base_and_trait_searches(self):
        team = [{'id': 1016, 'name': 'FC 바르셀로나'}]
        normal = card(100190042, 55, 43, ST=142)
        bound = card(110190042, 1, 43, ST=142)
        wings = [card(200001001, 12, 24, LW=130), card(200001002, 14, 24, RW=131)]
        pages = {None: {'cards': [normal, bound, *wings]},
                 scout.SPEED: {'cards': [normal, bound, card(110166124, 1, 41, LW=150)]},
                 scout.HEARTS: {'cards': []}}
        with (patch.object(scout, 'affiliation_colors', return_value=team),
              patch.object(scout, 'attack_cards', side_effect=lambda *args: pages[args[-1]])):
            result = scout.recommend_attack(100, 8, 'both', [1016], '4-1-2-3')
            too_cheap = scout.recommend_attack(50, 8, 'both', [1016], '4-1-2-3')
        lineup = result['lineups'][0]
        self.assertEqual([row['sp_id'] for row in lineup['players']], [200001001, 100190042, 200001002])
        self.assertEqual(lineup['total_bp'], '81')
        self.assertEqual(too_cheap['checked'][0]['status'], 'no_lineup')

    def test_chat_carries_named_team_grade_and_focus_until_budget_is_given(self):
        catalog = {'colors': [{'id': 1016, 'name': 'FC 바르셀로나'}, {'id': 2002, 'name': '프랑스'}],
                   'defaults': [1016, 2002]}
        reply_value = {'lineups': []}
        model = ({'intent': 'lineup', 'candidate': 0, 'emphasis': 'stats'}, {})
        with (patch.object(scout_attack_chat, 'comparison_colors', return_value=catalog),
              patch.object(scout_coach, 'recommend_attack', return_value=reply_value) as recommend,
              patch.object(scout_coach, '_ask_model', return_value=model)):
            first = scout_coach.answer(None, None, '4-2-2-2 바르사 공격진 추천, 9강 두심 우선')
            self.assertIn('구매 예산', first['answer'])
            recommend.assert_not_called()
            partial = scout_coach.answer(None, None, '1조 500억 이하', first['conversation'])
            self.assertEqual(partial['attack'], reply_value)
            recommend.assert_called_once_with(budget=1_050_000_000_000, grade=9, focus='both', color_ids=[1016],
                                              formation='4-2-2-2', trait_codes=[scout.HEARTS], preferred_trait=scout.HEARTS)
            changed = scout_coach.answer(None, None, '그럼 프랑스 11카로 다시', partial['conversation'])
            self.assertEqual(changed['attack'], reply_value)
            self.assertEqual(recommend.call_args.kwargs,
                             {'budget': 1_050_000_000_000, 'grade': 11, 'focus': 'both', 'color_ids': [2002], 'formation': '4-2-2-2',
                              'trait_codes': [scout.HEARTS], 'preferred_trait': scout.HEARTS})

    def test_new_attack_requests_reset_inherited_conditions_and_card_prices_do_not_research(self):
        catalog = {'colors': [{'id': 1016, 'name': 'FC 바르셀로나'}], 'defaults': [1016]}
        with (patch.object(scout_attack_chat, 'comparison_colors', return_value=catalog),
              patch.object(scout_coach, 'recommend_attack', return_value={'lineups': []}) as recommend,
              patch.object(scout_coach, 'card_market_answer', side_effect=lambda message: {
                  'answer': '호나우두 11강의 시즌을 알려주세요.', '_market_question': message,
              } if '시세' in message else None),
              patch.object(scout_coach, '_ask_model', return_value=({'intent': 'unknown'}, {}))):
            first = scout_coach.answer(None, None, '4-2-2-2 바르사 공격진 9강 두심 우선으로 100억에 짜줘')
            scout_coach.answer(None, None, '그럼 4-1-2-3으로 바꿔줘', first['conversation'])
            switched = scout_coach.answer(None, None, '11강 호돈 시세 알려줘', first['conversation'])
            fresh = scout_coach.answer(None, None, '4-1-2-3 공격진을 추천해줘', first['conversation'])
            reset = scout_coach.answer(None, None, '앞 질문과 별개로, 같은 조건에서 공격진 다시 추천해줘', first['conversation'])
        self.assertEqual(scout_coach._load(switched['conversation']), {'market_question': '11강 호돈 시세 알려줘'})
        self.assertNotIn('attack', switched)
        self.assertIn('구매 예산', fresh['answer'])
        self.assertIn('구매 예산', reset['answer'])
        self.assertEqual(recommend.call_count, 2)
        self.assertEqual(recommend.call_args.kwargs['formation'], '4-1-2-3')
        self.assertEqual(recommend.call_args.kwargs['grade'], 9)
        self.assertEqual(recommend.call_args.kwargs['budget'], 10_000_000_000)

    def test_trait_team_availability_questions_do_not_require_a_budget(self):
        catalog = {'colors': [{'id': 1018, 'name': '레알 마드리드'}], 'defaults': [1018]}
        with (patch.object(scout_attack_chat, 'comparison_colors', return_value=catalog),
              patch.object(scout_coach, 'start_search', return_value={'id': 'wide'}) as search,
              patch.object(scout_coach, '_ask_model') as model):
            previous = scout_coach.answer(None, None, '4-2-2-2 공격진 100억 두심스스 팀컬러 추천')
            for question in ('공격진 4명 두심스스 쓸수있는팀 알려줘', '4222 두심스스 쓸수있는팀 알려줘'):
                with self.subTest(question=question):
                    result = scout_coach.answer(None, None, question, previous['conversation'])
                    self.assertEqual(result['attack_search'], {'id': 'wide'})
                    self.assertIsNone(search.call_args.kwargs['budget'])
                    self.assertEqual(search.call_args.kwargs['formation'], '4-2-2-2')
                    self.assertEqual(set(search.call_args.kwargs['trait_codes']), {scout.SPEED, scout.HEARTS})
            scout_coach.answer(None, None, '100억 이하로 다시', result['conversation'])
            self.assertEqual(search.call_args.kwargs['budget'], 10_000_000_000)
            self.assertTrue(search.call_args.kwargs['find_trait_teams'])
            model.assert_not_called()

    def test_budgetless_team_search_picks_cheapest_full_trait_lineup_with_distinct_players(self):
        rows = [
            card(100001001, 10, 25, LM=130, ST=130),
            card(101001001, 15, 25, LM=131),
            card(100001002, 25, 25, LM=132),
            card(100001003, 40, 25, ST=132),
            card(100001004, 50, 25, ST=132),
            card(100001005, 60, 25, RM=132),
            card(100001006, 1, 25, RM=155),
        ]
        pages = {None: {'cards': rows}, scout.SPEED: {'cards': rows[:-1]}, scout.HEARTS: {'cards': []}}
        with (patch.object(scout, 'attack_cards', side_effect=lambda *args: pages[args[-1]]),
              patch.object(scout, 'comparison_colors', return_value={'colors': [{'id': 1018, 'name': '레알'}], 'defaults': [1018]}),
              patch.object(scout, 'attack_ranker_counts', return_value={}),
              patch.object(scout, 'attack_ranker_pick_rates', return_value=(None, {}))):
            result = scout.recommend_attack(budget=None, grade=8, focus='both', color_ids=[1018])
            capped = scout.recommend_attack(budget=135, grade=8, focus='both', color_ids=[1018], find_trait_teams=True)
            too_low = scout.recommend_attack(budget=134, grade=8, focus='both', color_ids=[1018], find_trait_teams=True)
        self.assertIsNone(result['budget_bp'])
        lineup = result['lineups'][0]
        self.assertEqual((lineup['total_bp'], lineup['dual']), ('135', 4))
        self.assertEqual(len({row['sp_id'] % 1_000_000 for row in lineup['players']}), 4)
        self.assertEqual(capped['lineups'], result['lineups'])
        self.assertEqual(too_low['lineups'], [])

    def test_hearts_only_question_favors_registered_positions_without_speedster(self):
        team = [{'id': 1003, 'name': '첼시'}]
        rows = [
            card(100001001, 200_000_000, 30, LM=150),
            card(100001002, 300_000_000, 30, LW=141),
            card(100001003, 200_000_000, 30, CF=152),
            card(100001004, 300_000_000, 30, ST=144),
            card(100001005, 300_000_000, 30, RW=141),
        ]
        pages = {None: {'cards': rows}, scout.HEARTS: {'cards': rows[:1]}}
        with (patch.object(scout, 'affiliation_colors', return_value=team),
              patch.object(scout, 'popular_team_colors', return_value=[1003]),
              patch.object(scout, 'attack_cards', side_effect=lambda *args: pages[args[-1]]) as fetch):
            settings, error = scout_attack_chat.attack_settings(
                '4-1-2-3 금카팀 공격진을 100억 이하로 짜줘. 두심 우선, 팀컬러는 알아서', None)
            result = scout.recommend_attack(**settings)
        self.assertIsNone(error)
        lineup = result['lineups'][0]
        self.assertEqual(lineup['trait_counts'], {str(scout.HEARTS): 3})
        self.assertEqual([p['sp_id'] for p in lineup['players']], [100001002, 100001004, 100001005])
        self.assertEqual({call.args[-1] for call in fetch.call_args_list}, {None, scout.HEARTS})

    def test_wide_comparison_preserves_scope_and_named_trait_followup(self):
        catalog = {'colors': [{'id': 1018, 'name': '레알 마드리드'}], 'defaults': [1018]}
        with (patch.object(scout_attack_chat, 'comparison_colors', return_value=catalog),
              patch.object(scout_coach, 'start_search', return_value={'id': 'wide'}) as search,
              patch.object(scout_coach, '_ask_model') as classify):
            first = scout_coach.answer(None, None, '전체 소속 팀컬러에서 4-1-2-3 공격진을 100억 이하, 8~10강, 두심 우선으로 짜줘. 레알보다 좋은 조합 있어?')
            self.assertEqual(first['attack_search'], {'id': 'wide'})
            self.assertIsNone(search.call_args.kwargs['color_ids'])
            self.assertEqual((search.call_args.kwargs['budget'], search.call_args.kwargs['max_grade']), (10_000_000_000, 10))
            scout_coach.answer(None, None, '그럼 크로스포처를 우선하고 트릭스터도', first['conversation'])
            self.assertEqual(search.call_args.kwargs['trait_codes'], [51, 65])
            self.assertEqual(search.call_args.kwargs['preferred_trait'], 51)
            classify.assert_not_called()
        self.assertEqual(scout_coach._clear_intent('4-1-2-3 공격진을 100억으로 파워 헤더와 크포 기준으로 추천해줘', 0), 'attack_compare')

    def test_regular_traits_are_counted_only_on_cards_that_have_them(self):
        team = [{'id': 1018, 'name': '레알 마드리드'}]
        cards = [card(100001001, 20, 25, LW=132), card(100001002, 20, 25, ST=140), card(100001003, 20, 25, RW=135)]
        pages = {None: {'cards': cards}, 0: {'cards': cards[:1]}, 51: {'cards': []}}
        with (patch.object(scout, 'affiliation_colors', return_value=team),
              patch.object(scout, 'attack_cards', side_effect=lambda *args: pages[args[-1]])):
            result = scout.recommend_attack(100, 8, 'both', [1018], '4-1-2-3', trait_codes=[0, 51], preferred_trait=0)
        lineup = result['lineups'][0]
        self.assertEqual(lineup['trait_counts'], {'0': 1, '51': 3})
        self.assertEqual(lineup['dual'], 1)
        self.assertEqual([player['additional_trait'] for player in lineup['players']], [51, 51, 51])
        eligible = {trait['code']: trait['can_equip'] for trait in scout.attack_trait_catalog()}
        self.assertFalse(eligible[0])
        self.assertTrue(eligible[51])
        self.assertNotIn(68, eligible)

    def test_chat_rejects_grades_outside_8_to_11_and_preserves_feed_questions(self):
        self.assertIn('8강부터 11강', scout_attack_chat.attack_settings('4222 공격진 7강, 예산 1000억', None)[1])
        self.assertIn('8강부터 11강', scout_attack_chat.attack_settings('4222 공격진 8~12강, 예산 1000억', None)[1])
        with patch.object(scout_attack_chat, 'comparison_colors', return_value={'colors': [], 'defaults': []}):
            settings, error = scout_attack_chat.attack_settings('4222 공격진 8~11강, 예산 1000억, 트릭스터 우선에 라인 브레이커', None)
        self.assertIsNone(error)
        self.assertEqual((settings['grade'], settings['max_grade'], settings['trait_codes'], settings['preferred_trait']), (8, 11, [65, 52], 65))
        self.assertIn('4-2-2-2', scout_attack_chat.attack_settings('5-3-2 공격진, 예산 500억', None)[1])
        self.assertEqual(scout_coach._clear_intent('4222포메이션으로 위 4명에서 두심 활용할 수 있는 팀컬러가 뭔지 알려줘', 0), 'lineup')

    def test_gold_team_prefers_8_to_10_and_falls_back_only_when_needed(self):
        team = [{'id': 1018, 'name': '레알 마드리드'}]
        striker = {**card(100001001, 200_000_000, 28, ST=137), 'grade_prices': {'10': '200000000', '11': '250000000'}}
        wings = [card(100001002, 180_000_000, 25, LW=133), card(100001003, 180_000_000, 25, RW=133)]
        rows = [striker, *wings]

        def search(*args):
            return {'cards': rows if args[-1] in (None, scout.SPEED) else []}

        with (patch.object(scout, 'affiliation_colors', return_value=team),
              patch.object(scout, 'attack_cards', side_effect=search) as lookup):
            settings, message = scout_attack_chat.attack_settings('100억 레알 4123 공격진 금카팀 추천', None)
            self.assertIsNone(message)
            self.assertEqual((settings['grade'], settings['max_grade']), (8, 10))
            preferred = scout.recommend_attack(**settings)['lineups'][0]
            self.assertFalse(preferred['uses_gold_fallback'])
            self.assertEqual(preferred['players'][1]['grade'], 10)
            self.assertEqual(lookup.call_count, 3)
            striker['grade_prices'].pop('10')
            fallback = scout.recommend_attack(**settings)['lineups'][0]
            self.assertTrue(fallback['uses_gold_fallback'])
            self.assertEqual(fallback['players'][1]['grade'], 11)
            explicit, _ = scout_attack_chat.attack_settings('그럼 10강만', settings)
            self.assertNotIn('allow_11_fallback', explicit)

    def test_auto_colors_and_4123_only_fill_three_front_slots(self):
        team = [{'id': 1018, 'name': '레알 마드리드'}, {'id': 1003, 'name': '첼시'}]
        rows = [card(100001001, 20, 25, ST=141), card(100001002, 17, 24, LW=132), card(100001003, 19, 24, RW=134)]
        with (patch.object(scout, 'affiliation_colors', return_value=team),
              patch.object(scout, 'popular_team_colors', return_value=[1003, 1018, 999]),
              patch.object(scout, 'attack_cards', return_value={'cards': rows})):
            result = scout.recommend_attack(80, 8, 'both', formation='4-1-2-3')
        self.assertEqual(result['team_scope'], 'daily')
        self.assertEqual([color['id'] for color in result['checked']], [1003, 1018])
        self.assertEqual(result['slot_count'], 3)
        self.assertEqual([row['slot'] for row in result['lineups'][0]['players']], ['LW', 'ST', 'RW'])

    def test_large_unused_budget_can_upgrade_three_gold_slots_to_11_without_more_lookups(self):
        team = [{'id': 1018, 'name': '레알 마드리드'}]
        rows = [{**card(100001000 + index, 400_000_000, 28, **{role: 135}),
                 'grade_prices': {'10': '400000000', '11': '2600000000'}}
                for index, role in enumerate(('LW', 'ST', 'RW'), 1)]
        rows.append(card(213001001, 2_500_000_000, 33, ST=160))
        rows.append(card(100001004, 5_200_000_000, 32, RW=135))

        with (patch.object(scout, 'affiliation_colors', return_value=team),
              patch.object(scout, 'attack_cards', return_value={'cards': rows}) as lookup):
            settings, error = scout_attack_chat.attack_settings('4123 레알 100억 금카 공격진 추천', None)
            self.assertIsNone(error)
            settings['trait_codes'] = []
            lineup = scout.recommend_attack(**settings)['lineups'][0]
            self.assertEqual(lookup.call_count, 1)
            capped, _ = scout_attack_chat.attack_settings('그럼 8~10강만', settings)
            baseline = scout.recommend_attack(**capped)['lineups'][0]

        self.assertEqual((lineup['total_bp'], lineup['total_overall']), ('7800000000', 423))
        self.assertEqual((baseline['total_bp'], baseline['total_overall']), ('1200000000', 417))
        self.assertEqual(lineup['budget_upgrade']['previous_bp'], baseline['total_bp'])
        self.assertEqual([player['grade'] for player in lineup['players']], [11, 11, 11])
        self.assertTrue(lineup['uses_gold_fallback'])
        self.assertNotIn('budget_upgrade', baseline)

    def test_grade_range_keeps_card_unique_and_spends_more_on_equal_quality(self):
        team = [{'id': 1016, 'name': 'FC 바르셀로나'}]
        rows = [
            {**card(100001001, 20, 27, LW=130), 'grade_prices': {'8': '20', '9': '31', '10': '75', '11': '99'}},
            {**card(100001002, 20, 27, ST=132), 'grade_prices': {'8': '20', '10': '48', '11': '120'}},
            {**card(100001003, 20, 27, RW=130), 'grade_prices': {'8': '20', '9': '70'}},
            {**card(100001004, 21, 27, RW=130), 'grade_prices': {'8': '21'}},
        ]
        stats = {'percent': 0.5, 'position': 'ST', 'grade_specific': True}
        self.pick_rates.return_value = ({'date': '2026.11.24'}, {(100001002, 10, 'ST'): stats})
        pages = {None: {'cards': rows}, 65: {'cards': rows}, 52: {'cards': []}}
        with (patch.object(scout, 'affiliation_colors', return_value=team),
              patch.object(scout, 'attack_cards', side_effect=lambda *args: pages[args[-1]]) as fetch):
            result = scout.recommend_attack(100, 8, 'both', [1016], '4-1-2-3', max_grade=11, trait_codes=[65, 52])
        lineup = result['lineups'][0]
        self.assertEqual([(p['sp_id'], p['grade'], p['overall']) for p in lineup['players']],
                         [(100001001, 9, 132), (100001002, 10, 136), (100001004, 8, 130)])
        self.assertEqual(lineup['total_bp'], '100')
        self.assertEqual(lineup['trait_counts'], {'65': 3, '52': 3})
        self.assertEqual(lineup['players'][1]['ranker_pick'], stats)
        self.assertIsNone(lineup['players'][0]['ranker_pick'])
        self.assertEqual({call.args[-1] for call in fetch.call_args_list}, {None, 65, 52})
        self.assertEqual({call.args[1] for call in fetch.call_args_list}, {8})

    def test_wide_search_includes_less_popular_team_and_reuses_season_count(self):
        teams = [{'id': 1000 + index, 'name': str(index)} for index in range(9)]
        rows = [card(100001001, 20, 25, ST=140), card(100001002, 17, 24, LW=132), card(100001003, 19, 24, RW=134)]
        rows[0]['feet'] = {'left_foot': 4, 'right_foot': 5, 'dominant_foot': 'R'}
        self.pick_counts.return_value = {rows[0]['sp_id']: {'date': '2026-11-24', 'appearances': 124}}
        progress = []
        def search(color, grade, positions, trait):
            return {'cards': rows if color == 1008 else [], 'limit_reached': False}
        with (patch.object(scout, 'affiliation_colors', return_value=teams),
              patch.object(scout, 'popular_team_colors', return_value=list(range(1000, 1006))),
              patch.object(scout, 'attack_cards', side_effect=search) as fetch):
            result = scout.recommend_attack(80, 8, 'both', formation='4-1-2-3',
                                            all_colors=True, progress=lambda checked, total: progress.append((checked, total)))
        self.assertEqual((result['team_scope'], len(result['checked']), result['lineups'][0]['id']), ('all', 9, 1008))
        self.assertEqual(progress, [(0, 9), (8, 9), (9, 9)])
        self.assertEqual(fetch.call_count, 11)
        starter = result['lineups'][0]['players'][1]
        self.assertEqual(starter['feet']['right_foot'], 5)
        self.assertIsNone(starter['ranker_pick'])
        self.assertEqual(starter['ranker_appearances']['appearances'], 124)

    def test_wide_value_lineups_require_affordable_realistic_cards_near_the_leading_quality(self):
        teams = [{'id': i, 'name': str(i)} for i in range(1, 7)]
        roles = ('LW', 'ST', 'RW')
        def team_cards(team, price, overall, season=100):
            return [card(season * 1_000_000 + 1000 * team + index, price, 29, **{role: overall})
                    for index, role in enumerate(roles)]
        rows = {
            1: team_cards(1, 30_300, 117, 213),
            2: team_cards(2, 100_000, 139),
            3: team_cards(3, 200_000_000, 119),
            4: team_cards(4, 100_000_000, 125),
            5: team_cards(5, 1_700_000_000, 137),
            6: team_cards(6, 1_000_000_000, 140),
        }
        self.assertFalse(player_datacenter.is_recruitable_card(216247396))
        self.assertFalse(player_datacenter.is_recruitable_card(213247396))
        with (patch.object(scout, 'affiliation_colors', return_value=teams),
              patch.object(scout, 'popular_team_colors', return_value=[]),
              patch.object(scout, 'attack_cards', side_effect=lambda color, *args: {'cards': rows[color]})):
            result = scout.recommend_attack(10_000_000_000, 10, 'hearts', formation='4-1-2-3', all_colors=True,
                                            trait_codes=[scout.HEARTS])
        self.assertEqual({lineup['id'] for lineup in result['lineups']}, {4, 5, 6})
        self.assertEqual([lineup['id'] for lineup in result['value_lineups']], [5])
        self.assertEqual(result['value_lineups'][0]['total_bp'], '5100000000')
        rows[5] = team_cards(5, 300_000_000, 137)
        with (patch.object(scout, 'affiliation_colors', return_value=teams),
              patch.object(scout, 'popular_team_colors', return_value=[]),
              patch.object(scout, 'attack_cards', side_effect=lambda color, *args: {'cards': rows[color]})):
            fallback = scout.recommend_attack(10_000_000_000, 10, 'hearts', formation='4-1-2-3', all_colors=True,
                                              trait_codes=[scout.HEARTS])
        self.assertEqual([lineup['id'] for lineup in fallback['value_lineups']], [6])

    def test_value_search_checks_higher_spend_without_second_source_lookup(self):
        prices = [(500_000_000, 2_200_000_000)] * 3
        cards = [card(100000000 + i * 2 + tier + 1, prices[i][tier], 30,
                      **{role: 141 - tier}) for i, role in enumerate(('LW', 'ST', 'RW')) for tier in range(2)]
        teams = [{'id': 1001, 'name': '팀'}]
        def query(color, grade, positions, trait):
            return {'cards': cards if trait is None else cards[::2], 'limit_reached': False}
        with (patch.object(scout, 'affiliation_colors', return_value=teams),
              patch.object(scout, 'popular_team_colors', return_value=[]),
              patch.object(scout, 'attack_cards', side_effect=query) as lookup):
            result = scout.recommend_attack(10_000_000_000, 10, 'hearts', formation='4-1-2-3', all_colors=True,
                                            trait_codes=[scout.HEARTS])
        self.assertEqual(result['lineups'][0]['total_bp'], '1500000000')
        self.assertEqual(result['value_lineups'][0]['total_bp'], '6600000000')
        self.assertEqual(result['lineups'][0]['players'][0]['intrinsic_traits'], [scout.HEARTS])
        self.assertEqual(result['value_lineups'][0]['players'][0]['additional_trait'], scout.HEARTS)
        self.assertEqual(lookup.call_count, 2)
