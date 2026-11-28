import json
import unittest
from unittest.mock import Mock, patch

import requests
from fastapi import HTTPException
from starlette.requests import Request

from app.services.openapi_client import NexonOpenApiClient, UserNotFoundError


def upstream_error(code, status=400):
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps({'error': {'name': code}}).encode()
    return requests.HTTPError(response=response)


class SearchFeedbackTest(unittest.TestCase):
    def test_invalid_nickname_is_distinct_from_api_key_and_maintenance_errors(self):
        client = object.__new__(NexonOpenApiClient)
        for code in ('OPENAPI00003', 'OPENAPI00004'):
            with self.subTest(code=code), patch.object(client, '_get', side_effect=upstream_error(code)):
                with self.assertRaisesRegex(UserNotFoundError, '감독명.*찾을 수 없습니다'):
                    client.find_user_by_nickname('없는감독명')
        for code in ('OPENAPI00005', 'OPENAPI00009', 'OPENAPI00010'):
            with self.subTest(code=code), patch.object(client, '_get', side_effect=upstream_error(code)):
                with self.assertRaises(requests.HTTPError):
                    client.find_user_by_nickname('정상감독명')

    def test_search_route_returns_korean_not_found_without_raw_upstream_url(self):
        from app.main import users_search
        request = Request({'type': 'http', 'headers': [], 'client': ('test', 1)})
        cache = Mock()
        cache.get_json.return_value = None
        cache.acquire_lock.return_value = 'test-lock'
        with patch('app.main.cache', cache), patch('app.main.get_user_lookup', return_value=None), \
             patch('app.main._enforce_rate_limit'), patch('app.main.NexonOpenApiClient') as factory:
            factory.cooldown_remaining_sec.return_value = 0
            factory.return_value.find_user_by_nickname.side_effect = UserNotFoundError('해당 감독명의 구단주를 찾을 수 없습니다. 감독명을 다시 확인해주세요.')
            with self.assertRaises(HTTPException) as raised:
                users_search(request, '없는감독명')
            self.assertEqual(raised.exception.status_code, 404)
            self.assertIn('감독명을 다시 확인', raised.exception.detail)
            self.assertNotIn('http', raised.exception.detail)
            cache.release_lock.assert_called_once()

    def test_empty_recent_matches_keep_valid_user_and_explicit_empty_message(self):
        from app.services.analysis import get_recent_matches
        with patch('app.services.analysis._load_rows_for_analysis', return_value=([], 0, '이 경기 모드에서 조회할 수 있는 경기 내역이 없습니다.', False)):
            result = get_recent_matches('valid-ouid', 60)
        self.assertEqual(result['items'], [])
        self.assertIn('경기 내역이 없습니다', result['sync_warning'])

    def test_analysis_resolves_nickname_and_runs_the_same_ouid_workflow(self):
        from app.main import analysis_run
        from app.models import AnalysisRunRequest, UserSearchResponse

        request = Request({'type': 'http', 'headers': [], 'client': ('test', 1)})
        user = UserSearchResponse(ouid='resolved-ouid', nickname='정상감독명')
        with (patch('app.main.users_search', return_value=user) as lookup,
              patch('app.main._enforce_rate_limit'),
              patch('app.main._analysis_run', return_value={'sample_count': 30}) as run):
            result = analysis_run(request, AnalysisRunRequest(nickname='정상감독명', match_type=0))
            lookup.assert_called_once_with(request, '정상감독명')
            converted = run.call_args.args[0]
            self.assertEqual((converted.nickname, converted.ouid), (None, 'resolved-ouid'))
            self.assertEqual(result, {'sample_count': 30, 'resolved_user': user.model_dump()})

    def test_combined_request_preserves_nickname_error_status(self):
        from app.main import analysis_run
        from app.models import AnalysisRunRequest

        request = Request({'type': 'http', 'headers': [], 'client': ('test', 1)})
        with (patch('app.main.users_search', side_effect=HTTPException(404, '감독명을 찾을 수 없습니다.')),
              patch('app.main._enforce_rate_limit'), patch('app.main._analysis_run') as run):
            with self.assertRaises(HTTPException) as raised:
                analysis_run(request, AnalysisRunRequest(nickname='없는감독명', match_type=0))
            self.assertEqual((raised.exception.status_code, raised.exception.detail['code']), (404, 'analysis_user_search'))
            run.assert_not_called()

    def test_empty_analysis_never_creates_a_zero_statistics_snapshot(self):
        from app.services.analysis import run_analysis
        with patch('app.services.analysis.purge_stale_nexon_api_data'), \
             patch('app.services.analysis._load_rows_for_analysis', return_value=([], 0, '조회할 수 있는 경기 내역이 없습니다.', False)), \
             patch('app.services.analysis.connect') as save:
            with self.assertRaisesRegex(ValueError, '경기 내역이 없습니다'):
                run_analysis('valid-ouid', 60, None)
            save.assert_not_called()


if __name__ == '__main__':
    unittest.main()
