import json
import os
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException
import requests

from app.main import benchmark_scout_coach
from app.services import scout_coach, scout_inference


MODEL_ENV = {
    'HABIT_LAB_SCOUT_MODEL_URL': 'https://gpu.example/v2/test/openai/v1',
    'HABIT_LAB_SCOUT_MODEL_API_KEY': 'test-provider-key',
}
DECISION = {'intent': 'explain', 'candidate': 0, 'emphasis': 'stats',
            'focus': 'auto', 'review_metric': 'auto'}


class ScoutInferenceTests(unittest.TestCase):
    def test_remote_uses_production_chat_schema_without_enabling_the_public_coach(self):
        payload = {'choices': [{'message': {'content': json.dumps(DECISION)}}]}
        response = Mock(status_code=200)
        response.json.return_value = payload
        with patch.dict(os.environ, MODEL_ENV, clear=True), patch.object(
                scout_inference.requests.Session, 'post', return_value=response) as post:
            self.assertFalse(scout_coach.enabled())
            decision, timings = scout_coach._ask_model('추천 이유가 뭐야?', [], [], [], remote=True)
        self.assertEqual(decision, DECISION)
        self.assertIn('model_roundtrip', timings)
        args, options = post.call_args
        self.assertEqual(args[0], 'https://gpu.example/v2/test/openai/v1/chat/completions')
        self.assertEqual(options['headers']['Authorization'], 'Bearer test-provider-key')
        self.assertEqual(options['json']['model'], 'Qwen/Qwen3.5-4B')
        self.assertEqual(options['json']['response_format']['type'], 'json_schema')
        self.assertEqual(options['json']['chat_template_kwargs'], {'enable_thinking': False})
        self.assertFalse(options['allow_redirects'])

    def test_timeout_and_bad_response_are_classified(self):
        response = Mock(status_code=200)
        response.json.return_value = {'choices': []}
        with patch.dict(os.environ, MODEL_ENV, clear=True), patch.object(
                scout_inference.requests.Session, 'post', side_effect=[requests.Timeout(), response]):
            for reason in ('upstream_timeout', 'invalid_model_reply'):
                with self.assertRaises(scout_inference.CoachUnavailable) as error:
                    scout_coach._ask_model('질문', [], [], [], remote=True)
                self.assertEqual(error.exception.reason, reason)

    def test_mac_mini_transport_uses_server_credentials_and_native_schema(self):
        settings = {
            'HABIT_LAB_SCOUT_MODEL_TRANSPORT': 'ollama',
            'HABIT_LAB_SCOUT_MODEL_URL': 'https://inference.example',
            'HABIT_LAB_SCOUT_ACCESS_CLIENT_ID': 'example.access',
            'HABIT_LAB_SCOUT_ACCESS_CLIENT_SECRET': 'example-secret',
        }
        response = Mock(status_code=200)
        response.json.return_value = {
            'message': {'content': json.dumps(DECISION)}, 'eval_duration': 1_000_000,
        }
        with patch.dict(os.environ, settings, clear=True), patch.object(
                scout_inference.requests.Session, 'post', return_value=response) as post:
            decision, timings = scout_coach._ask_model('추천 이유가 뭐야?', [], [], [], remote=True)
        self.assertEqual(decision, DECISION)
        self.assertEqual(timings['eval_duration'], 1)
        args, options = post.call_args
        self.assertEqual(args[0], 'https://inference.example/api/chat')
        self.assertEqual(options['headers'], {
            'CF-Access-Client-Id': 'example.access', 'CF-Access-Client-Secret': 'example-secret',
        })
        self.assertFalse(options['allow_redirects'])
        self.assertFalse(options['json']['think'])
        self.assertEqual(options['json']['model'], 'qwen3.5:4b')
        self.assertIn('properties', options['json']['format'])

    def test_mac_mini_transport_refuses_insecure_urls_or_missing_credentials(self):
        with patch.dict(os.environ, {'HABIT_LAB_SCOUT_MODEL_TRANSPORT': 'ollama'}, clear=True), patch.object(
                scout_inference.requests.Session, 'post') as post:
            for url in ('http://inference.example', 'https://inference.example/api/chat', 'https://inference.example'):
                with patch.dict(os.environ, {'HABIT_LAB_SCOUT_MODEL_URL': url}):
                    with self.assertRaises(scout_inference.CoachUnavailable) as error:
                        scout_coach._ask_model('질문', [], [], [], remote=True)
                    self.assertEqual(error.exception.reason, 'configuration')
        post.assert_not_called()

    def test_remote_refuses_calls_during_overload_or_redis_outage_in_strict_mode(self):
        with (patch.dict(os.environ, {**MODEL_ENV, 'HABIT_LAB_REQUIRE_SHARED_COACH_STATE': '1'}, clear=True),
              patch.object(scout_inference, '_cache') as cache,
              patch.object(scout_inference.requests.Session, 'post') as post):
            for slot, reason in ((0, 'model_busy'), (-1, 'model_disabled'), (None, 'shared_state_unavailable')):
                cache.acquire_model_slot.return_value = slot
                with self.assertRaises(scout_inference.CoachUnavailable) as error:
                    scout_coach._ask_model('질문', [], [], [], remote=True)
                self.assertEqual(error.exception.reason, reason)
            post.assert_not_called()
            cache.release_model_slot.assert_not_called()

    def test_coach_state_is_shared_via_redis_when_remote_is_enabled(self):
        shared = {}
        cache = Mock(redis_enabled=True)
        cache.set_json.side_effect = lambda key, value, ttl_sec: shared.update({key: value})
        cache.get_json.side_effect = shared.get
        with patch.dict(os.environ, {'HABIT_LAB_ENABLE_REMOTE_SCOUT_COACH': '1'}), patch.object(
                scout_coach, '_cache', cache):
            key = scout_coach._store({'compare_cards': [1, 2]})
            self.assertNotIn(key, scout_coach._contexts)
            self.assertEqual(scout_coach._load(key), {'compare_cards': [1, 2]})
        self.assertEqual(cache.set_json.call_args.kwargs['ttl_sec'], 1800)

    def test_benchmark_requires_its_own_key_and_a_known_case(self):
        request = Mock()
        with patch.dict(os.environ, {'HABIT_LAB_SCOUT_BENCHMARK_KEY': 'test-benchmark-key'}, clear=True):
            for case, header, status in ((0, 'Bearer wrong', 404), (5, 'Bearer test-benchmark-key', 400)):
                with self.assertRaises(HTTPException) as error:
                    benchmark_scout_coach(request, case, header)
                self.assertEqual(error.exception.status_code, status)
