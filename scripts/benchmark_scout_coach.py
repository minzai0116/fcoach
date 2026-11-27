#!/usr/bin/env python3
"""Measure the authenticated synthetic Qwen workload through the FCOACH API."""

from __future__ import annotations

import argparse
import json
import math
import os
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


CASE_COUNT = 5


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def sample(base_url: str, headers: dict, case: int) -> dict:
    request = Request(f'{base_url}/internal/scout-coach/benchmark/{case}', headers=headers, method='POST')
    started = time.perf_counter()
    result = {'case': case}
    try:
        with build_opener(NoRedirect()).open(request, timeout=45) as response:
            payload = json.load(response)
        result.update(status=200, model=payload['model'], region=payload['region'], api_ms=payload['api_ms'],
                      model_roundtrip_ms=payload['timings_ms']['model_roundtrip'],
                      matches_expected=payload['matches_expected'])
    except HTTPError as error:
        result.update(status=error.code)
        with error:
            if error.code == 503:
                try:
                    detail = json.loads(error.read(8192)).get('detail')
                    if detail in {'configuration', 'upstream_timeout', 'upstream_connection', 'invalid_model_reply'} or (
                            isinstance(detail, str) and detail.startswith('upstream_http_') and detail[14:].isdigit()):
                        result['error'] = detail
                except (ValueError, AttributeError):
                    pass
    except URLError as error:
        result['status'] = 'client_timeout' if isinstance(error.reason, TimeoutError) else 'connection_error'
    except TimeoutError:
        result['status'] = 'client_timeout'
    except OSError:
        result['status'] = 'connection_error'
    except (ValueError, TypeError, KeyError):
        result['status'] = 'invalid_api_reply'
    result['client_ms'] = round((time.perf_counter() - started) * 1000)
    return result


def distribution(values: list[int]) -> dict | None:
    if not values:
        return None
    ordered = sorted(values)
    return {f'p{p}': ordered[math.ceil(len(ordered) * p / 100) - 1] for p in (50, 95)}


def run_stage(base_url: str, headers: dict, concurrency: int, count: int) -> dict:
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        responses = list(pool.map(lambda index: sample(base_url, headers, index % CASE_COUNT), range(count)))
    duration = time.perf_counter() - started
    successes = [row for row in responses if row['status'] == 200]
    errors = Counter(str(row.get('error') or row['status']) for row in responses if row['status'] != 200)
    return {
        'concurrency': concurrency,
        'requests': count,
        'successes': len(successes),
        'correct_intent': sum(row['matches_expected'] for row in successes),
        'errors': dict(errors),
        'successful_requests_per_second': round(len(successes) / duration, 2),
        'client_ms': distribution([row['client_ms'] for row in successes]),
        'api_ms': distribution([row['api_ms'] for row in successes]),
        'model_roundtrip_ms': distribution([row['model_roundtrip_ms'] for row in successes]),
        'responses': responses,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', required=True)
    parser.add_argument('--concurrency', type=int, nargs='+', default=[1, 4, 8, 16, 32])
    parser.add_argument('--samples', type=int, default=20, help='Minimum requests per stage')
    parser.add_argument('--output', type=Path, help='Save a JSON report with per-request timings')
    args = parser.parse_args()
    url = urlsplit(args.base_url)
    local = url.hostname in {'localhost', '127.0.0.1', '::1'}
    if (not url.hostname or url.username is not None or url.password is not None or url.path.strip('/')
            or url.query or url.fragment or (url.scheme != 'https' and not (url.scheme == 'http' and local))):
        parser.error('use an HTTPS deployment origin or HTTP loopback origin')
    if not 1 <= args.samples <= 64 or not 1 <= len(args.concurrency) <= 5 or any(
            not 1 <= level <= 32 for level in args.concurrency):
        parser.error('use at most five stages, concurrency 1–32 and 1–64 samples per stage')
    key = os.getenv('HABIT_LAB_SCOUT_BENCHMARK_KEY', '').strip()
    if not key:
        parser.error('set HABIT_LAB_SCOUT_BENCHMARK_KEY in the environment')
    headers = {'Authorization': f'Bearer {key}'}
    if token := os.getenv('VERCEL_AUTOMATION_BYPASS_SECRET', '').strip():
        headers['x-vercel-protection-bypass'] = token

    base_url = args.base_url.rstrip('/')
    started_at = datetime.now(timezone.utc).isoformat()
    first = sample(base_url, headers, 0)
    report = {'started_at_utc': started_at, 'base_url': base_url, 'first_request': first,
              'warmup_retries': [], 'stages': []}
    readiness = first
    for _ in range(2):
        if readiness.get('error') != 'upstream_timeout' and readiness['status'] not in (504, 'client_timeout'):
            break
        time.sleep(3)
        readiness = sample(base_url, headers, 0)
        report['warmup_retries'].append(readiness)
    if readiness['status'] == 200:
        for level in args.concurrency:
            result = run_stage(base_url, headers, level, max(args.samples, 2 * level))
            report['stages'].append(result)
            if not result['successes']:
                break
    print(json.dumps({**report, 'stages': [{k: v for k, v in stage.items() if k != 'responses'}
                                          for stage in report['stages']]}, ensure_ascii=False, indent=2))
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return int(first['status'] != 200 or not first['matches_expected'] or any(
        stage['correct_intent'] != stage['requests'] for stage in report['stages']))


if __name__ == '__main__':
    raise SystemExit(main())
