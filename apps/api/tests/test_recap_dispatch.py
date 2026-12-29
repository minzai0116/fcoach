import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from fastapi import BackgroundTasks, HTTPException, Request
import requests

from app.services import recap_dispatch, season_recap_store as store
from app.services.scout_feedback import FeedbackDestination
from scripts.recap_receiver import RecapDispatcher, RecapRequest, recap_router


class RecapDispatchTest(unittest.TestCase):
    def setUp(self):
        self.key = 'a' * 64
        self.job = RecapRequest(ouid='test-ouid', active='2026-12')

    def test_receiver_entrypoint_wires_immediate_collection_and_private_state(self):
        from scripts.coach_feedback import main
        with TemporaryDirectory() as folder:
            root = Path(folder)
            state = root / 'feedback'; state.mkdir()
            (state / 'receiver.key').write_text(self.key)
            (root / 'ranker-publish-key').write_text('b' * 64)
            with (patch('sys.argv', ['coach_feedback.py', '--state-dir', str(state), 'serve']),
                  patch.dict('os.environ'), patch('scripts.coach_feedback.logging.basicConfig'),
                  patch('scripts.recap_receiver.RecapDispatcher') as dispatcher,
                  patch('scripts.coach_feedback.uvicorn.run') as run):
                main()
                dispatcher.assert_called_once_with('https://api.fcoach.fun/internal/season-recap', root / 'ranker-publish-key')
                messages = []
                async def receive():
                    return {'type': 'http.request', 'body': b''}
                async def send(message):
                    messages.append(message)
                scope = {'type': 'http', 'http_version': '1.1', 'method': 'POST', 'scheme': 'http',
                         'path': recap_dispatch.RECAP_REQUEST_PATH, 'raw_path': recap_dispatch.RECAP_REQUEST_PATH.encode(),
                         'root_path': '', 'query_string': b'', 'headers': [], 'server': ('test', 80), 'client': ('test', 1)}
                asyncio.run(run.call_args.args[0](scope, receive, send))
                self.assertEqual(messages[0]['status'], 401)

    def test_new_recap_schedules_notification_after_return_and_cached_reports_skip_it(self):
        from app.main import start_season_recap
        from app.models import UserSearchResponse
        request = Request({'type': 'http', 'headers': []})
        with (patch('app.main._resolve_user', return_value=UserSearchResponse(ouid='test-ouid', nickname='테스트', source='cache')),
              patch.object(store, 'enabled', return_value=True), patch.object(store, 'preview_enabled', return_value=False),
              patch('app.services.recap_period.recap_month', return_value='2026-12'),
              patch.object(store, 'reports', return_value=[]) as reports,
              patch.object(store, 'request_report', return_value='job'), patch('app.main.notify_recap') as notify):
            tasks = BackgroundTasks()
            self.assertEqual(start_season_recap(request, tasks, '테스트'), {'job': 'job'})
            notify.assert_not_called()
            asyncio.run(tasks())
            notify.assert_called_once_with('test-ouid', '2026-12')
            reports.return_value = [{'matches': 6}]
            tasks = BackgroundTasks()
            self.assertEqual(start_season_recap(request, tasks, '테스트')['status'], 'ready')
            self.assertFalse(tasks.tasks)

    def test_notification_reuses_private_route_and_timeout_does_not_break_fallback(self):
        destination = FeedbackDestination('https://receiver.example/internal/coach-feedback', self.key)
        with (patch.object(recap_dispatch, 'feedback_destination', return_value=destination),
              patch.object(recap_dispatch.requests, 'post', side_effect=requests.Timeout) as send,
              self.assertLogs(recap_dispatch.__name__, level='WARNING')):
            recap_dispatch.notify_recap('test-ouid', '2026-12')
        self.assertEqual(send.call_args.args[0], 'https://receiver.example/internal/season-recap/request')
        self.assertFalse(send.call_args.kwargs['allow_redirects'])
        self.assertEqual(send.call_args.kwargs['json'], self.job.model_dump())

    def test_receiver_authenticates_and_rejects_invalid_or_closed_jobs(self):
        dispatcher = Mock()
        dispatcher.submit.return_value = True
        receive = recap_router(self.key, dispatcher).routes[0].endpoint
        def post(payload, *, authorized=True, raw=None):
            async def body():
                return {'type': 'http.request', 'body': raw if raw is not None else json.dumps(payload).encode()}
            headers = [(b'authorization', ('Bearer ' + self.key).encode())] if authorized else []
            try:
                return asyncio.run(receive(Request({'type': 'http', 'headers': headers}, body))).status_code
            except HTTPException as error:
                return error.status_code
        with patch('scripts.recap_receiver.recap_month', return_value='2026-12'):
            self.assertEqual(post(self.job.model_dump(), authorized=False), 401)
            for payload in ({**self.job.model_dump(), 'url': 'http://untrusted'}, {**self.job.model_dump(), 'active': '2026-11'},
                            {**self.job.model_dump(), 'ouid': 'bad'}):
                self.assertEqual(post(payload), 400)
            self.assertEqual(post({}, raw=b'x' * 1025), 413)
            dispatcher.submit.assert_not_called()
            self.assertEqual(post(self.job.model_dump()), 202)
            dispatcher.submit.return_value = False
            self.assertEqual(post(self.job.model_dump()), 429)

    def test_mac_deduplicates_jobs_and_bounds_waiting_work(self):
        with TemporaryDirectory() as folder, patch('scripts.recap_receiver.ThreadPoolExecutor') as pool:
            key = Path(folder) / 'key'; key.write_text(self.key)
            worker = RecapDispatcher('https://api.example/internal/season-recap', key)
            self.assertTrue(worker.submit(self.job))
            self.assertTrue(worker.submit(self.job))
            pool.return_value.submit.assert_called_once()
            for i in range(15):
                self.assertTrue(worker.submit(RecapRequest(ouid=f'test-ouid-{i}', active='2026-12')))
            self.assertFalse(worker.submit(RecapRequest(ouid='test-ouid-full', active='2026-12')))

    def test_mac_publishes_progress_and_clears_deduplication_after_success_or_failure(self):
        with TemporaryDirectory() as folder, patch('scripts.recap_receiver.ThreadPoolExecutor'):
            key = Path(folder) / 'key'; key.write_text(self.key)
            worker = RecapDispatcher('https://api.example/internal/season-recap', key)
            session = Mock()
            session.headers = {}
            worker.pending.add(('test-ouid', '2026-12'))
            def collect(ouid, month, progress):
                progress(32)
            with (patch('scripts.recap_receiver.requests.Session') as factory,
                  patch('scripts.recap_receiver.sync_account', side_effect=collect),
                  patch('scripts.recap_receiver.reports_for', return_value=[{'matches': 32}])):
                factory.return_value.__enter__.return_value = session
                worker._run(self.job)
            self.assertEqual(session.post.call_args.args[0], worker.url + '/snapshot')
            self.assertEqual(session.post.call_args.kwargs['json']['reports'], [{'matches': 32}])
            progress = [call.kwargs['json'] for call in session.post.call_args_list if call.args[0].endswith('/progress')]
            self.assertEqual(progress[-1]['stage'], 'summarizing')
            self.assertEqual(progress[-1]['collected'], 32)
            self.assertFalse(worker.pending)
            with (patch('scripts.recap_receiver.requests.Session'), patch('scripts.recap_receiver.sync_account', side_effect=RuntimeError),
                  self.assertLogs('scripts.recap_receiver', level='WARNING')):
                worker._run(self.job)
            self.assertFalse(worker.pending)

    def test_progress_validation_does_not_store_invalid_counts_or_stale_periods(self):
        base = {**self.job.model_dump(), 'stage': 'collecting', 'collected': 32}
        with (patch.object(store, 'recap_month', return_value='2026-12'),
              patch.object(store._CACHE, 'run_script', return_value=1) as redis):
            for change in ({'active': None}, {'active': '2026-11'}, {'stage': 'ready'}, {'collected': True}, {'collected': -1}):
                with self.assertRaises(ValueError): store.publish_progress({**base, **change})
            redis.assert_not_called()
            store.publish_progress(base)
            self.assertEqual(json.loads(redis.call_args.args[-1]), {'active': '2026-12', 'stage': 'collecting', 'collected': 32})
