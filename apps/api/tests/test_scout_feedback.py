import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import BackgroundTasks, HTTPException, Request
from requests import Timeout

from app.main import standalone_scout_coach
from app.models import ScoutCoachRequest
from app.services.scout_feedback import FEEDBACK_PATH, FeedbackDestination, FeedbackEvent
from scripts.coach_feedback import create_receiver, deployment_boundary, initialize, prune, record, report


class ScoutFeedbackTest(unittest.TestCase):
    def test_report_excludes_predeployment_questions_and_labels_its_count_scope(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'questions.sqlite3'
            initialize(path)
            now = 1796500000
            record(path, FeedbackEvent(category='training', outcome='clarification', question='배포 전 질문'), now - 50)
            record(path, FeedbackEvent(category='training', outcome='answered', question='배포 후 질문'), now)
            record(path, FeedbackEvent(category='training', outcome='answered'), now)
            result = report(path, now + 1, 100, since=now - 10)
            self.assertEqual([row['question'] for row in result['questions']], ['배포 후 질문'])
            self.assertEqual(result['counts'], [{'category': 'training', 'outcome': 'answered', 'count': 1}])
            self.assertEqual(result['counts_scope'], 'shared_questions_since_deployment')
            self.assertEqual(len(report(path, now + 1, 100)['questions']), 2)
            state_dir = Path(directory)
            self.assertIsNone(deployment_boundary(state_dir))
            (state_dir / 'latest-deployment.json').write_text(json.dumps({'at': now - 10, 'commit': 'a' * 40}))
            self.assertEqual(deployment_boundary(state_dir)['at'], now - 10)

    def setUp(self):
        self.key = 'a' * 64
        self.destination = FeedbackDestination('http://127.0.0.1:8769' + FEEDBACK_PATH, self.key)

    def ask(self, message, **options):
        tasks = BackgroundTasks()
        reply = standalone_scout_coach(None, ScoutCoachRequest(message=message, **options), tasks)
        asyncio.run(tasks())
        return reply

    def test_api_records_categories_and_only_sends_consented_text(self):
        with (patch('app.main._enable_squad_scout'), patch('app.main.scout_coach.enabled', return_value=True),
              patch('app.main.feedback_destination', return_value=self.destination),
              patch('app.services.scout_attack_chat.comparison_colors', return_value={'colors': [], 'defaults': []}),
              patch('app.main.scout_coach.start_search', return_value={'status': 'searching'}),
              patch.object(FeedbackDestination, 'send', autospec=True) as send):
            question = '300억으로 두심 스스 윙어 되는 팀 추천좀'
            self.assertIn('attack_search', self.ask(question))
            self.assertEqual(send.call_args.args[1], FeedbackEvent(category='team_color', outcome='answered'))

            self.assertIn('answer', self.ask('4123 공격진 팀컬러 추천해줘 abc@example.com', share_question=True))
            event = send.call_args.args[1]
            self.assertEqual((event.category, event.outcome), ('team_color', 'clarification'))
            self.assertEqual(event.question, '4123 공격진 팀컬러 추천해줘 [가림]')

            self.ask('BP가 뭐야?', share_question=True, option_update=True)
            self.assertEqual(send.call_count, 2)

    def test_recording_failure_keeps_the_coach_reply(self):
        with (patch('app.main._enable_squad_scout'), patch('app.main.scout_coach.enabled', return_value=True),
              patch('app.main.feedback_destination', return_value=self.destination),
              patch('app.services.scout_feedback.requests.post', side_effect=Timeout) as send):
            reply = self.ask('BP가 뭐야?')
        self.assertIn('answer', reply)
        self.assertNotIn('question', send.call_args.kwargs['json'])

    def test_mac_receiver_authentication_aggregation_and_retention(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'questions.sqlite3'
            now = 1796500000
            event = {'category': 'player_comparison', 'outcome': 'answered'}
            receive = create_receiver(path, self.key).routes[0].endpoint
            initialize(path)

            def post(data, authorized=True):
                async def receive_body():
                    return {'type': 'http.request', 'body': json.dumps(data).encode()}
                headers = [(b'authorization', f'Bearer {self.key}'.encode())] if authorized else []
                request = Request({'type': 'http', 'headers': headers}, receive_body)
                return asyncio.run(receive(request))

            with patch('scripts.coach_feedback.time', return_value=now):
                with self.assertRaises(HTTPException) as unauthorized:
                    post(event, authorized=False)
                self.assertEqual(unauthorized.exception.status_code, 401)
                with self.assertRaises(HTTPException) as invalid:
                    post({**event, 'ip': 'private-data'})
                self.assertEqual(invalid.exception.status_code, 400)
                self.assertNotIn('private-data', str(invalid.exception.detail))
                self.assertEqual(post(event).status_code, 204)
                saved = post({**event, 'question': '가상 선수 A와 B 중 누가 나아?'})
                self.assertEqual(saved.status_code, 204)
                data = report(path, now, 10)
                self.assertEqual(data['counts'], [{**event, 'count': 2}])
                self.assertEqual(len(data['questions']), 1)
                self.assertIn('가상 선수', data['questions'][0]['question'])
                record(path, FeedbackEvent(**event, question='오래된 질문'), now - 31 * 86400)
                prune(path, now + 7 * 86400)
                self.assertEqual(report(path, now + 7 * 86400, 10)['questions'], [])
                self.assertEqual(report(path, now + 7 * 86400, 10)['counts'], [{**event, 'count': 2}])
