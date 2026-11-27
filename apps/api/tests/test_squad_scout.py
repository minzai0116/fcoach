import unittest
from unittest.mock import patch

from app.services.squad_scout import PRIORITIES, recommend_replacements, scout_squad


class SquadScoutTest(unittest.TestCase):
    def test_bound_moment_is_skipped_before_details_and_prices(self):
        normal, bound = 100190042, 110190042
        feed = {'players': [{'sp_id': 1, 'grade': 8, 'position': 'LM', 'lineup_role': 'starter'}],
                'team_colors': [{'id': 1016, 'category': 'affiliation', 'member_ids': [1], 'players': 11}]}
        candidates = [{'sp_id': bound, 'bp': '1', 'stat_total': 500},
                      {'sp_id': normal, 'bp': '50', 'stat_total': 410}]

        def ability(sp_id, grade):
            return {'salary': 28, 'color_ids': [1016],
                    'attributes': {name: 100 if sp_id == 1 else 105 for name, _ in PRIORITIES['dribble']}}

        with (patch('app.services.squad_scout.get_public_feed', return_value=feed),
              patch('app.services.squad_scout.card_ability', side_effect=ability) as details,
              patch('app.services.squad_scout.card_price', return_value={'bp': '50'}) as price,
              patch('app.services.squad_scout.search_cards', return_value=candidates),
              patch('app.services.squad_scout.ranker_appearances', return_value=None)):
            result = recommend_replacements('feed', 1, 'LM', 90, 'dribble', True, allow_higher_grade=False)
        self.assertEqual([row['sp_id'] for row in result['candidates']], [normal])
        self.assertEqual([call.args[0] for call in details.call_args_list], [1, normal])
        self.assertEqual([call.args for call in price.call_args_list], [(1, 8), (normal, 8)])

    def test_feature_toggle_never_relaxes_affiliation_budget_or_salary(self):
        feed = {
            'players': [{'sp_id': 1, 'grade': 10, 'position': 'LM', 'lineup_role': 'starter'}],
            'team_colors': [
                {'id': 1018, 'category': 'affiliation', 'member_ids': [1], 'players': 11, 'name': '레알 마드리드'},
                {'id': 40785, 'category': 'feature', 'member_ids': [1], 'players': 8, 'name': '26-27 레알 마드리드'},
            ],
        }
        colors = {1: [1018, 40785], 2: [1018, 40785], 3: [1018], 4: [40785], 5: [1018, 40785], 6: [1018, 40785], 7: [1018, 40785]}
        def abilities(sp_id, grade):
            return {'salary': {6: 32, 7: 24}.get(sp_id, 28), 'color_ids': colors[sp_id],
                    'attributes': {name: 100 + 4 * sp_id for name, _ in PRIORITIES['dribble']}}
        def price(sp_id, grade):
            return {'bp': '91' if sp_id == 5 else '50'}
        candidates = [{'sp_id': i, 'bp': '50', 'stat_total': 410} for i in range(2, 8)]
        with (patch('app.services.squad_scout.get_public_feed', return_value=feed),
              patch('app.services.squad_scout.card_ability', side_effect=abilities),
              patch('app.services.squad_scout.card_price', side_effect=price),
              patch('app.services.squad_scout.search_cards', return_value=candidates),
              patch('app.services.squad_scout.ranker_appearances', return_value=None)):
            keep = recommend_replacements('feed', 1, 'LM', 90, 'dribble', True)
            allow = recommend_replacements('feed', 1, 'LM', 90, 'dribble', False)
        self.assertEqual([c['sp_id'] for c in keep['candidates']], [2])
        self.assertEqual([c['sp_id'] for c in allow['candidates']], [3, 2])
        self.assertEqual(allow['candidates'][0]['feature_changes'][0]['remaining'], 7)

    def test_adjusted_ability_and_relevant_gold_traits_affect_recommendations(self):
        affiliation = {'id': 1018, 'level': 4}
        feature = {'id': 40785, 'level': 1}
        source = {'adaptation': 5,
                  'players': [{'sp_id': 1, 'grade': 10, 'position': 'LM', 'lineup_role': 'starter',
                               'ability_team_colors': {'affiliation': affiliation, 'feature': feature}}],
                  'team_colors': [
                      {**affiliation, 'category': 'affiliation', 'member_ids': [1], 'players': 11},
                      {**feature, 'category': 'feature', 'member_ids': [1], 'players': 8, 'name': '레알 마드리드'}]}
        def ability(sp_id, grade, setup):
            self.assertEqual(setup['adaptation'], 5)
            self.assertEqual(setup['colors']['affiliation'], affiliation)
            stats = {name: 140 for name, _ in PRIORITIES['dribble']}
            stats['드리블'] += {1: 0, 2: 5, 3: 4}[sp_id]
            if sp_id == 3 and 'feature' in setup['colors']:
                stats['드리블'] += 8
            return {'salary': 28, 'attributes': stats, 'color_ids': [1018] if sp_id == 3 else [1018, 40785],
                    'gold_traits': [{'code': 63, 'label': '스피드스터'}] if sp_id == 3 else []}
        with (patch('app.services.squad_scout.get_public_feed', return_value=source),
              patch('app.services.squad_scout.card_ability', side_effect=ability),
              patch('app.services.squad_scout.card_price', return_value={'bp': '50'}),
              patch('app.services.squad_scout.search_cards', return_value=[
                  {'sp_id': 2, 'bp': '50', 'stat_total': 410}, {'sp_id': 3, 'bp': '50', 'stat_total': 410}]),
              patch('app.services.squad_scout.ranker_appearances', return_value=None)):
            self.assertTrue(scout_squad('feed', 1, 10)['cards'][0]['adjusted'])
            result = recommend_replacements('feed', 1, 'LM', 90, 'dribble', False)
        first = result['candidates'][0]
        self.assertEqual((first['sp_id'], first['score']), (3, 4))
        self.assertEqual(first['relevant_traits'][0]['label'], '스피드스터')

    def test_replacement_recomputes_enhancement_team_color_from_starters(self):
        from app.services.squad_scout import _enhancement_color

        self.assertEqual(_enhancement_color(10, [10] * 7), {'id': 10001, 'level': 2})
        self.assertEqual(_enhancement_color(11, [11] * 4 + [10] * 5), {'id': 10004, 'level': 1})
        self.assertEqual(_enhancement_color(11, [10] * 10), {'id': 10001, 'level': 2})
        self.assertIsNone(_enhancement_color(8, [2] * 10))

    def test_higher_grade_search_rechecks_budget_and_keeps_distinct_players(self):
        current, alternative, alternate_season = 100000001, 200000002, 300000002
        feed = {'players': [{'sp_id': current, 'grade': 10, 'position': 'LM', 'lineup_role': 'starter'}],
                'team_colors': [{'id': 1018, 'category': 'affiliation', 'member_ids': [current], 'players': 11}]}
        prices = {current: 15, alternative: 14, alternate_season: 13}

        def search(position, grade, *_):
            return [{'sp_id': sp_id, 'bp': str(price * (grade - 9)), 'stat_total': grade * 10}
                    for sp_id, price in prices.items()]

        def abilities(sp_id, grade):
            value = 100 + (grade - 10) * 3 + (3 if sp_id == alternative else 1 if sp_id == alternate_season else 0)
            return {'salary': 28, 'color_ids': [1018], 'attributes': {name: value for name, _ in PRIORITIES['dribble']}}

        def price(sp_id, grade):
            return {'bp': str(100 if (sp_id, grade) == (alternative, 11) else prices[sp_id] * (grade - 9))}

        with (patch('app.services.squad_scout.get_public_feed', return_value=feed),
              patch('app.services.squad_scout.card_ability', side_effect=abilities),
              patch('app.services.squad_scout.card_price', side_effect=price),
              patch('app.services.squad_scout.search_cards', side_effect=search),
              patch('app.services.squad_scout.ranker_appearances', return_value=None)):
            same = recommend_replacements('feed', current, 'LM', 50, 'dribble', False)
            result = recommend_replacements('feed', current, 'LM', 50, 'dribble', False, allow_higher_grade=True)

        self.assertEqual(same['grade_range'], [10, 10])
        self.assertEqual([c['grade'] for c in same['candidates']], [10])
        self.assertEqual(result['grade_range'], [10, 11])
        self.assertEqual([(c['sp_id'], c['grade'], c['base_grade']) for c in result['candidates']],
                         [(alternate_season, 11, 10), (current, 11, 10)])

    def test_trait_fallback_respects_constraints_and_reuses_verified_cards(self):
        feed = {'players': [{'sp_id': 1, 'grade': 12, 'position': 'LM', 'lineup_role': 'starter'}],
                'team_colors': [{'id': 1018, 'category': 'affiliation', 'member_ids': [1], 'players': 11}]}
        traits = {2: (63, '스피드스터'), 3: (65, '트릭스터'), 5: (65, '트릭스터'), 6: (65, '트릭스터')}

        def search(position, grade, color, codes, min_salary, max_salary, required=None):
            self.assertEqual(grade, 11)
            ids = [2, 3] if required == 63 else [2, 3, 4, 5, 6]
            return [{'sp_id': sp_id, 'bp': '45', 'stat_total': 500} for sp_id in ids]

        def abilities(sp_id, grade):
            trait = traits.get(sp_id)
            return {'salary': 28, 'color_ids': [] if sp_id == 5 else [1018],
                    'gold_traits': [{'code': trait[0], 'label': trait[1]}] if trait else [],
                    'attributes': {name: 100 + sp_id for name, _ in PRIORITIES['dribble']}}

        with (patch('app.services.squad_scout.get_public_feed', return_value=feed),
              patch('app.services.squad_scout.card_ability', side_effect=abilities) as lookup,
              patch('app.services.squad_scout.card_price', side_effect=lambda sp_id, grade: {'bp': '100' if sp_id == 6 else '45'}),
              patch('app.services.squad_scout.search_cards', side_effect=search),
              patch('app.services.squad_scout.ranker_appearances', return_value=None)):
            result = recommend_replacements('feed', 1, 'LM', 50, 'dribble', True, 63, allow_higher_grade=True)
        self.assertEqual(result['grade_range'], [11, 11])
        self.assertEqual([(c['sp_id'], c['trait_alternative']) for c in result['candidates']], [(2, False), (3, True)])
        self.assertEqual(lookup.call_args_list.count(unittest.mock.call(3, 11)), 1)
        self.assertEqual(result['candidates'][0]['base_grade'], 12)

    def test_optional_budget_uses_current_price_range_and_meaningful_gains(self):
        feed = {'players': [{'sp_id': 1, 'grade': 11, 'position': 'LM', 'lineup_role': 'starter'}],
                'team_colors': [{'id': 1018, 'category': 'affiliation', 'member_ids': [1], 'players': 11}]}
        limited = 820183907
        prices = {1: '247', 2: '80', 3: '10', 4: '610', 5: '205', 6: '400', 7: '220', limited: '300'}

        def ability(sp_id, grade):
            stats = {name: 130 for name, _ in PRIORITIES['dribble']}
            stats['드리블'] += {1: 0, 2: 12, 3: 8, 5: 20, 6: 28, 7: 3}[sp_id]
            return {'salary': 28, 'color_ids': [1018], 'attributes': stats}

        with (patch('app.services.squad_scout.get_public_feed', return_value=feed),
              patch('app.services.squad_scout.card_ability', side_effect=ability) as details,
              patch('app.services.squad_scout.card_price', side_effect=lambda sp_id, grade: {'bp': prices[sp_id]}),
              patch('app.services.squad_scout.search_cards', return_value=[
                  {'sp_id': spid, 'bp': bp, 'stat_total': 520} for spid, bp in prices.items() if spid != 1]) as lookup,
              patch('app.services.squad_scout.ranker_appearances', return_value=None)):
            result = recommend_replacements('feed', 1, 'LM', None, 'dribble', True, max_grade=10)
            explicit = recommend_replacements('feed', 1, 'LM', 600, 'dribble', True, max_grade=10)
            smaller = recommend_replacements('feed', 1, 'LM', 100, 'dribble', True, max_grade=10)
        self.assertIsNone(result['budget_bp'])
        self.assertEqual((result['auto_min_budget_bp'], result['auto_budget_bp']), ('197', '592'))
        self.assertEqual(result['grade_range'], [8, 10])
        self.assertEqual({call.args[1] for call in lookup.call_args_list}, {8, 9, 10})
        self.assertEqual([card['sp_id'] for card in result['candidates']], [6, 5])
        self.assertEqual([card['sp_id'] for card in explicit['candidates']], [6, 5])
        self.assertEqual(explicit['min_budget_bp'], '197')
        self.assertEqual([card['sp_id'] for card in smaller['candidates']], [2, 3])
        self.assertIsNone(smaller['min_budget_bp'])
        self.assertFalse({limited, 4} & {call.args[0] for call in details.call_args_list})

    def test_same_card_lower_grade_is_selected_when_upgrade_and_savings_are_both_substantial(self):
        feed = {'players': [{'sp_id': 1, 'grade': 10, 'position': 'LM', 'lineup_role': 'starter'}],
                'team_colors': [{'id': 1018, 'category': 'affiliation', 'member_ids': [1], 'players': 11}]}
        prices = {8: '6000000000', 10: '9000000000'}

        def ability(sp_id, grade):
            value = 100 if sp_id == 1 else {8: 108, 10: 111}[grade]
            return {'salary': 28, 'color_ids': [1018], 'attributes': {name: value for name, _ in PRIORITIES['dribble']}}

        with (patch('app.services.squad_scout.get_public_feed', return_value=feed),
              patch('app.services.squad_scout.card_ability', side_effect=ability),
              patch('app.services.squad_scout.card_price', side_effect=lambda sp_id, grade: {'bp': '1000000000' if sp_id == 1 else prices[grade]}),
              patch('app.services.squad_scout.search_cards', side_effect=lambda pos, grade, *_: [
                  {'sp_id': 2, 'bp': prices[grade], 'stat_total': 500}] if grade in prices else []),
              patch('app.services.squad_scout.ranker_appearances', return_value=None)):
            result = recommend_replacements('feed', 1, 'LM', 10_000_000_000, 'dribble', True, max_grade=10)
        self.assertEqual([(card['grade'], card['price']['bp']) for card in result['candidates']], [(8, prices[8])])

    def test_no_11_grade_options_and_missing_price_are_distinct(self):
        feed = {'players': [{'sp_id': 1, 'grade': 11, 'position': 'LM', 'lineup_role': 'starter'}],
                'team_colors': [{'id': 1018, 'category': 'affiliation', 'member_ids': [1], 'players': 11}]}
        rows = [{'sp_id': 2, 'bp': None, 'stat_total': 410}, {'sp_id': 3, 'bp': '40', 'stat_total': 410}]

        def abilities(sp_id, grade):
            return {'salary': 28, 'color_ids': [1018],
                    'attributes': {name: 100 + sp_id for name, _ in PRIORITIES['dribble']}}

        with (patch('app.services.squad_scout.get_public_feed', return_value=feed),
              patch('app.services.squad_scout.card_ability', side_effect=abilities),
              patch('app.services.squad_scout.card_price') as prices,
              patch('app.services.squad_scout.search_cards', return_value=[]) as search,
              patch('app.services.squad_scout.ranker_appearances', return_value=None)):
            def recommend():
                return recommend_replacements('feed', 1, 'LM', 50, 'dribble', True, allow_higher_grade=True)

            empty = recommend()
            search.return_value = rows
            prices.return_value = {'bp': None}
            unresolved = recommend()
            prices.side_effect = lambda sp_id, grade: (
                {'bp': '49'} if sp_id == 2 else {'bp': None})
            partly_priced = recommend()

        self.assertEqual(empty['grade_range'], [11, 11])
        self.assertEqual(empty['candidates'], [])
        self.assertEqual(empty['missing_prices'], 0)
        self.assertFalse(empty['search_partial'])
        self.assertEqual(unresolved['candidates'], [])
        self.assertEqual(unresolved['missing_prices'], 2)
        self.assertEqual([c['sp_id'] for c in partly_priced['candidates']], [2])
        self.assertEqual(partly_priced['missing_prices'], 1)
