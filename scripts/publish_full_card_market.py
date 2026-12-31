"""Refresh the Mac market, join card details, and publish a complete generation."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from time import perf_counter, sleep, time

import requests

from app.services import full_card_market as market
from app.services.attack_market import PRICE_TTL
from app.services.player_datacenter import DatacenterError, affiliation_colors
from app.services.squad_evidence import current_evidence, refresh_evidence
from prefetch_market_index import _DETAIL_MAX_AGE, candidate_quotes, refresh_index


def build_snapshot(price_path: Path, index_path: Path) -> tuple[dict, dict]:
    with closing(sqlite3.connect(price_path)) as db, closing(sqlite3.connect(index_path)) as index:
        generation, scope = db.execute('SELECT started_at, scope FROM run').fetchone()
        incomplete = db.execute('SELECT count(*) FROM classes WHERE completed_at IS NULL').fetchone()[0]
        if scope != '[]' or incomplete or db.execute('SELECT 1 FROM cards WHERE listed_at IS NULL LIMIT 1').fetchone():
            raise ValueError('전체 클래스의 시세 수집을 끝내야 발행할 수 있습니다.')
        details = {sp_id: json.loads(data) for sp_id, data in index.execute(
            'SELECT sp_id, data FROM membership WHERE checked_at >= ?', (generation - _DETAIL_MAX_AGE,))}
        shards = [{} for _ in range(market.PRICE_SHARDS)]
        priced = 0
        for sp_id, checked_at, quote in db.execute('SELECT sp_id, listed_at, quote FROM cards'):
            prices = json.loads(quote)['grade_prices'] if quote is not None else {}
            priced += bool(prices)
            shards[sp_id % len(shards)][str(sp_id)] = [checked_at, *(int(prices.get(level, 0)) for level in market.PRICE_LEVELS)]
        expected = 0
        missing = []
        rows = []
        colors = sorted({row['id'] for row in affiliation_colors()})
        color_ids = set(colors)
        for sp_id, checked_at, card in candidate_quotes(price_path):
            expected += 1
            if sp_id not in details:
                missing.append(sp_id)
                continue
            memberships, traits = details[sp_id]
            rows.append([sp_id, card['name'], card['season_code'], card['salary'], card['feet'], card['positions'],
                         card['grade_prices'], sorted(color_ids.intersection(memberships)), traits, checked_at])
    if missing:
        raise ValueError(f'추천 후보 {expected}장 중 팀컬러·특성 확인이 필요한 카드가 {len(missing)}장 남았습니다.')
    counts = {'generation': generation, 'team_colors': len(colors), 'indexed_cards': len(rows),
              'listed_cards': sum(map(len, shards)), 'priced_cards': priced}
    return ({'generation': generation, 'colors': colors, 'expected': expected, 'scout': market.pack(rows),
             'prices': [market.pack(shard) for shard in shards]}, counts)


def lineup_evidence(path: Path, price_path: Path) -> dict:
    if not path.is_file():
        return {}
    evidence = current_evidence({'lineups': json.loads(path.read_text())}).get('lineups', {})
    if not evidence:
        return {}
    cards = [card for row in evidence['rows'] for card in row['cards']]
    ids = sorted({card[1] for card in cards})
    marks = ','.join('?' for _ in ids)
    with closing(sqlite3.connect(f'file:{price_path}?mode=ro', uri=True)) as db:
        grades = {sp_id: json.loads(quote)['grade_prices'] for sp_id, quote in db.execute(
            f'SELECT sp_id, quote FROM cards WHERE sp_id IN ({marks}) AND quote IS NOT NULL', ids)}
    for card in cards:
        card[3] = int(grades.get(card[1], {}).get(str(card[2]), 0))
    return evidence


def publish(snapshot: dict, url: str, key_path: Path) -> tuple[int, str | None]:
    payload = json.dumps(snapshot, separators=(',', ':')).encode()
    if len(payload) > market.MAX_PUBLICATION_BYTES:
        raise ValueError(f'시세 발행 자료가 허용 크기를 넘었습니다. {len(payload)} bytes')
    headers = {'Authorization': f'Bearer {key_path.read_text().strip()}', 'Content-Type': 'application/json'}
    response = requests.post(url, headers=headers, data=payload, timeout=(4, 20), allow_redirects=False)
    if response.status_code != 204:
        raise RuntimeError(f'시세 발행 HTTP {response.status_code}')
    return len(payload), response.headers.get('Server-Timing')


def _recent_collection(path: Path) -> bool:
    if not path.is_file() or path.with_suffix('.building').exists():
        return False
    with closing(sqlite3.connect(f'file:{path}?mode=ro', uri=True)) as db:
        generation, scope = db.execute('SELECT started_at, scope FROM run').fetchone()
    return scope == '[]' and 0 <= time() - generation < PRICE_TTL


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--url', required=True)
    parser.add_argument('--key-file', type=Path, required=True)
    parser.add_argument('--publish-only', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    index_path = args.db.parent / 'full-card-index.sqlite3'
    started = perf_counter()
    try:
        collect = not args.publish_only and not _recent_collection(args.db)
        if collect:
            from refresh_full_card_market import refresh_locked
            if not refresh_locked(args.db, (), 1800, 3):
                sleep(10)
                if not refresh_locked(args.db, (), 600, 3):
                    return 1
        print(json.dumps(refresh_index(args.db, index_path, args.db.parent / 'card-catalog.sqlite3', 600)), flush=True)
        snapshot, counts = build_snapshot(args.db, index_path)
        evidence = refresh_evidence(args.db.parent / 'squad-evidence.json')
        try:
            if lineups := lineup_evidence(args.db.parent / 'squad-lineups.json', args.db):
                evidence['lineups'] = lineups
        except (OSError, ValueError) as error:
            print(f'랭커 선발 표본을 읽지 못했습니다. {error}', flush=True)
        if evidence:
            snapshot['squad_evidence'] = evidence
        bytes_sent, timing = publish(snapshot, args.url, args.key_file)
    except (DatacenterError, requests.RequestException, ValueError, sqlite3.Error, RuntimeError, OSError) as error:
        parser.exit(1, f'{error}\n')
    print(json.dumps({**counts, 'collected': collect, 'bytes': bytes_sent, 'seconds': round(perf_counter() - started, 2),
                      'published': True, 'server_timing': timing}), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
