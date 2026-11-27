from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from threading import BoundedSemaphore, local
from urllib.parse import urlsplit
from uuid import uuid4

import requests

from app.services.cache import CacheClient, shared_coach_state_required


LOCAL_MODEL = 'qwen3.5:4b'
REMOTE_MODEL = 'Qwen/Qwen3.5-4B'
_cache = CacheClient()
_local_slots = BoundedSemaphore(4)
_http = local()


class CoachUnavailable(Exception):
    def __init__(self, reason: str):
        super().__init__('코치 답변을 불러오지 못했습니다. 잠시 후 다시 시도해주세요.')
        self.reason = reason


def remote_enabled() -> bool:
    return os.getenv('HABIT_LAB_ENABLE_REMOTE_SCOUT_COACH') == '1'


def model_name(remote: bool | None = None) -> str:
    if remote is None:
        remote = remote_enabled()
    if remote:
        default = LOCAL_MODEL if _uses_ollama(remote) else REMOTE_MODEL
        return os.getenv('HABIT_LAB_SCOUT_MODEL_NAME', '').strip() or default
    return LOCAL_MODEL


def _uses_ollama(remote: bool) -> bool:
    return not remote or os.getenv('HABIT_LAB_SCOUT_MODEL_TRANSPORT') == 'ollama'


def _remote_url(native: bool) -> str:
    base = os.getenv('HABIT_LAB_SCOUT_MODEL_URL', '').strip().rstrip('/')
    try:
        url = urlsplit(base)
        if (url.scheme == 'https' and url.hostname and url.username is None and url.password is None
                and not url.query and not url.fragment):
            if native and not url.path and url.port in (None, 443):
                return f'{base}/api/chat'
            if not native and url.path.endswith('/v1'):
                return f'{base}/chat/completions'
    except ValueError:
        pass
    raise CoachUnavailable('configuration')


@contextmanager
def _model_slot(remote: bool):
    if os.getenv('HABIT_LAB_SCOUT_MODEL_DISABLED') == '1':
        raise CoachUnavailable('model_disabled')
    token = uuid4().hex
    slot = _cache.acquire_model_slot(token, limit=4, ttl_sec=20) if remote else None
    if slot == -1:
        raise CoachUnavailable('model_disabled')
    if slot == 0:
        raise CoachUnavailable('model_busy')
    using_local_slot = slot is None
    if using_local_slot:
        if remote and shared_coach_state_required():
            raise CoachUnavailable('shared_state_unavailable')
        if not _local_slots.acquire(blocking=False):
            raise CoachUnavailable('model_busy')
    try:
        yield
    finally:
        if using_local_slot:
            _local_slots.release()
        else:
            _cache.release_model_slot(token)


def infer(messages: list[dict], schema: dict, *, remote: bool) -> tuple[dict, dict]:
    headers = {}
    body = {'model': model_name(remote), 'stream': False, 'messages': messages}
    native = _uses_ollama(remote)
    if remote:
        url = _remote_url(native)
        if native:
            client_id = os.getenv('HABIT_LAB_SCOUT_ACCESS_CLIENT_ID', '').strip()
            secret = os.getenv('HABIT_LAB_SCOUT_ACCESS_CLIENT_SECRET', '').strip()
            if not client_id or not secret:
                raise CoachUnavailable('configuration')
            headers = {'CF-Access-Client-Id': client_id, 'CF-Access-Client-Secret': secret}
        else:
            key = os.getenv('HABIT_LAB_SCOUT_MODEL_API_KEY', '').strip()
            if not key:
                raise CoachUnavailable('configuration')
            headers['Authorization'] = f'Bearer {key}'
    else:
        port = os.getenv('HABIT_LAB_SCOUT_OLLAMA_PORT', '11434')
        if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
            raise CoachUnavailable('configuration')
        url = f'http://127.0.0.1:{port}/api/chat'
    if native:
        body.update(think=False, keep_alive='10m', format=schema,
                    options={'temperature': 0, 'num_ctx': 2048, 'num_predict': 144})
    else:
        body.update(temperature=0, max_tokens=144, chat_template_kwargs={'enable_thinking': False},
                    response_format={'type': 'json_schema', 'json_schema': {
                        'name': 'fcoach_intent', 'strict': True, 'schema': schema}})

    if not hasattr(_http, 'session'):
        _http.session = requests.Session()
    started = time.perf_counter()
    try:
        with _model_slot(remote):
            response = _http.session.post(url, timeout=(2, 8), headers=headers, json=body, allow_redirects=False)
    except requests.Timeout:
        raise CoachUnavailable('upstream_timeout') from None
    except requests.RequestException:
        raise CoachUnavailable('upstream_connection') from None
    if response.status_code in (429, 503):
        raise CoachUnavailable('model_busy')
    if response.status_code != 200:
        raise CoachUnavailable(f'upstream_http_{response.status_code}')

    timings = {'model_roundtrip': round((time.perf_counter() - started) * 1000)}
    try:
        payload = response.json()
        content = payload['message']['content'] if native else payload['choices'][0]['message']['content']
        intent = json.loads(content)
        if isinstance(intent, dict) and intent.get('emphasis') == 'auto':
            intent['emphasis'] = 'stats'
        if (not isinstance(intent, dict) or intent.keys() != schema['properties'].keys()
                or type(intent['candidate']) is not int
                or any(intent[key] not in allowed['enum'] for key, allowed in schema['properties'].items())):
            raise ValueError('invalid model reply')
    except (ValueError, KeyError, IndexError, TypeError):
        raise CoachUnavailable('invalid_model_reply') from None

    timings.update({key: round(payload[key] / 1e6) for key in ('total_duration', 'load_duration', 'eval_duration')
                    if native and isinstance(payload.get(key), int)})
    return intent, timings
