import json
from pathlib import Path
import unittest
from unittest.mock import patch

from app.services.analysis import _player_report_summary
from app.services.analysis_models import MatchStats
from app.services.player_report import build_player_report


class PlayerReportContractTest(unittest.TestCase):
    def test_analysis_wrapper_still_uses_its_shared_metadata_loaders(self):
        fixture = json.loads((Path(__file__).parent / 'fixtures/player_report_contract.json').read_text())
        mapping = lambda name: {int(key): value for key, value in fixture[name].items()}
        with (patch('app.services.analysis._spid_name_map', return_value=mapping('names')),
              patch('app.services.analysis._position_name_map', return_value=mapping('positions')),
              patch('app.services.analysis._season_meta_map', return_value=mapping('seasons'))):
            self.assertEqual(_player_report_summary([MatchStats(**row) for row in fixture['matches']]), fixture['expected'])

    def test_extracted_report_preserves_existing_stats_roles_ratings_and_goal_links(self):
        fixture = json.loads((Path(__file__).parent / 'fixtures/player_report_contract.json').read_text())
        rows = [MatchStats(**row) for row in fixture['matches']]
        mapping = lambda name: {int(key): value for key, value in fixture[name].items()}
        positions, seasons, names = (mapping(key) for key in ('positions', 'seasons', 'names'))
        result = build_player_report(rows, names, position_names=positions, season_meta=seasons)
        self.assertEqual(result, fixture['expected'])
        with (patch('app.services.analysis._position_name_map', side_effect=AssertionError('already loaded')),
              patch('app.services.analysis._season_meta_map', side_effect=AssertionError('already loaded'))):
            self.assertEqual(_player_report_summary(rows, names, positions=positions, seasons=seasons), result)

    def test_empty_report_preserves_the_response_shape(self):
        result = build_player_report([], {}, position_names={}, season_meta={})
        self.assertEqual(result['players'], [])
        self.assertEqual(result['chemistry_pairs'], [])
        self.assertEqual(result['sample_matches'], 0)
