"""Collect all official classes into a local, resumable card and price catalog."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from dataclasses import astuple, dataclass, replace
import fcntl
from itertools import batched
import json
from pathlib import Path
import sqlite3
from time import monotonic, sleep, time

import requests

from app.services.analysis_constants import SPID_META_URL
from app.services.attack_market import PRICE_TTL
from app.services.player_datacenter import DatacenterError, POSITIONS, _markup, _parse_attack_cards


_CLASS_URL = SPID_META_URL.replace('/spid.json', '/class.json')
_SCHEMA = """
CREATE TABLE run (started_at INTEGER NOT NULL, scope TEXT NOT NULL);
CREATE TABLE cards (
    sp_id INTEGER PRIMARY KEY, class_id INTEGER NOT NULL, name TEXT NOT NULL,
    in_metadata INTEGER NOT NULL DEFAULT 1, listed_at INTEGER, quote TEXT
);
CREATE INDEX cards_class ON cards (class_id);
CREATE TABLE classes (
    class_id INTEGER PRIMARY KEY, label TEXT NOT NULL,
    completed_at INTEGER, requests INTEGER, leaves TEXT
);
"""


@dataclass(frozen=True)
class PriceRange:
    salary_min: int = 1
    salary_max: int = 99
    ovr_min: int = 1
    ovr_max: int = 255
    birth_year_min: int = 1850
    birth_year_max: int = 2100

    def filters(self) -> dict:
        keys = ('n4SalaryMin', 'n4SalaryMax', 'n4OvrMin', 'n4OvrMax', 'n4BirthYearMin', 'n4BirthYearMax')
        return {key: value for key, value, default in zip(keys, astuple(self), astuple(PriceRange())) if value != default}

    def split(self, rows: list[tuple[int | None, int | None]]) -> tuple['PriceRange', 'PriceRange']:
        if self.salary_min < self.salary_max:
            middle = _split_at(rows, 0, self.salary_min, self.salary_max)
            return replace(self, salary_max=middle), replace(self, salary_min=middle + 1)
        if self.ovr_min < self.ovr_max:
            middle = _split_at(rows, 1, self.ovr_min, self.ovr_max)
            return replace(self, ovr_max=middle), replace(self, ovr_min=middle + 1)
        if self.birth_year_min < self.birth_year_max:
            middle = (self.birth_year_min + self.birth_year_max) // 2
            if self.birth_year_min < 1999 < self.birth_year_max:
                middle = 1999
            return replace(self, birth_year_max=middle), replace(self, birth_year_min=middle + 1)
        raise DatacenterError(f'같은 급여·OVR·출생년도에 200장이 표시됐습니다. {self}')


def _split_at(rows: list[tuple[int | None, int | None]], index: int, low: int, high: int) -> int:
    known = sorted(row[index] for row in rows if row[index] is not None)
    median = known[len(known) // 2] if known else (low + high) // 2
    return max(low, min(median, high - 1))


def _metadata(selected: tuple[int, ...]) -> tuple[list[tuple], list[tuple]]:
    responses = []
    with requests.Session() as session:
        for url in (SPID_META_URL, _CLASS_URL):
            response = session.get(url, timeout=(4, 12))
            response.raise_for_status()
            responses.append(response.json())
    players, classes = responses
    labels = {int(row['class']): str(row['className']) for row in classes}
    cards = {int(row['id']): str(row['name']) for row in players}
    if not cards or not labels:
        raise ValueError('공식 카드 또는 클래스 목록이 비어 있습니다.')
    all_classes = set(labels) | {card_id // 1_000_000 for card_id in cards}
    if set(selected) - all_classes:
        raise ValueError('공식 목록에서 요청한 클래스를 찾지 못했습니다.')
    scope = set(selected) or all_classes
    return ([(class_id, labels.get(class_id, str(class_id))) for class_id in sorted(scope)],
            [(card_id, card_id // 1_000_000, name) for card_id, name in cards.items()
             if card_id // 1_000_000 in scope])


def _open_stage(path: Path, selected: tuple[int, ...]) -> sqlite3.Connection:
    scope = json.dumps(selected)
    if path.exists():
        with closing(sqlite3.connect(path)) as db:
            row = db.execute('SELECT started_at, scope FROM run').fetchone()
            if row and row[1] != scope:
                raise ValueError('진행 중인 수집의 클래스 범위가 다릅니다. 별도 DB를 지정하세요.')
            if row and int(time()) - row[0] < PRICE_TTL:
                return sqlite3.connect(path)
        path.unlink()
    classes, cards = _metadata(selected)
    # Seed the manifest atomically so an interruption never leaves a half-created staging DB.
    seed = path.with_suffix('.seed')
    if seed.exists():
        seed.unlink()
    with closing(sqlite3.connect(seed)) as db:
        db.executescript(_SCHEMA)
        with db:
            db.execute('INSERT INTO run VALUES (?, ?)', (int(time()), scope))
            db.executemany('INSERT INTO classes (class_id, label) VALUES (?, ?)', classes)
            db.executemany('INSERT INTO cards (sp_id, class_id, name) VALUES (?, ?, ?)', cards)
    seed.replace(path)
    return sqlite3.connect(path)


def _prior_ranges(path: Path) -> dict[int, list[PriceRange]]:
    if not path.exists():
        return {}
    with closing(sqlite3.connect(f'file:{path}?mode=ro', uri=True)) as db:
        return {class_id: [PriceRange(*row) for row in json.loads(leaves)]
                for class_id, leaves in db.execute('SELECT class_id, leaves FROM classes WHERE leaves IS NOT NULL')}


def _collect_class(class_id: int, ranges: list[PriceRange], deadline: float) -> tuple[dict, dict, list, int]:
    listed, quotes, leaves, requests_made = {}, {}, [], 0

    def visit(price_range: PriceRange) -> set[int]:
        nonlocal requests_made
        if monotonic() >= deadline:
            raise TimeoutError('이번 수집의 실행 시간 한도에 도달했습니다.')
        checked_at = int(time())
        requests_made += 1
        markup = _markup('/datacenter/PlayerList', {'n4PageNo': 1, 'n1Strong': 8, 'n1Grow': 0, 'n1TeamColor': 0,
                                                   'strSeason': f',{class_id},', **price_range.filters()})
        page = _parse_attack_cards(markup, 8, tuple(POSITIONS), audit_listing=True)
        ids = set(page['listing'])
        if any(card_id // 1_000_000 != class_id for card_id in ids):
            raise DatacenterError(f'데이터센터가 요청한 클래스 {class_id} 외 카드를 반환했습니다.')
        if page['limit_reached']:
            lower, upper = price_range.split(list(page['listing'].values()))
            union = visit(lower) | visit(upper)
            if ids - union:
                raise DatacenterError(f'클래스 {class_id}의 분할 조회에서 기존 카드 일부가 누락됐습니다.')
            return union
        if ids.intersection(listed):
            raise DatacenterError(f'클래스 {class_id}의 분할 구간이 겹쳤습니다.')
        listed.update(dict.fromkeys(ids, checked_at))
        quotes.update((card['sp_id'], card) for card in page['cards'])
        leaves.append(astuple(price_range))
        return ids

    for price_range in ranges or [PriceRange()]:
        visit(price_range)
    return listed, quotes, leaves, requests_made


def _save_class(db: sqlite3.Connection, class_id: int, listed: dict, quotes: dict, leaves: list, calls: int) -> None:
    with db:
        db.executemany("""
            INSERT INTO cards (sp_id, class_id, name, in_metadata, listed_at, quote)
            VALUES (?, ?, ?, 0, ?, ?)
            ON CONFLICT(sp_id) DO UPDATE SET listed_at = excluded.listed_at, quote = excluded.quote
        """, ((sp_id, class_id, quotes.get(sp_id, {}).get('name', ''), checked_at,
               json.dumps(quotes[sp_id], ensure_ascii=False, separators=(',', ':')) if sp_id in quotes else None)
              for sp_id, checked_at in listed.items()))
        db.execute('UPDATE classes SET completed_at = ?, requests = ?, leaves = ? WHERE class_id = ?',
                   (int(time()), calls, json.dumps(leaves), class_id))


def _refresh(path: Path, selected: tuple[int, ...], seconds: int, workers: int) -> bool:
    stage = path.with_suffix('.building')
    deadline = monotonic() + seconds
    plans = _prior_ranges(path)
    with closing(_open_stage(stage, selected)) as db, ThreadPoolExecutor(max_workers=workers) as pool:
        pending = db.execute('SELECT class_id, label FROM classes WHERE completed_at IS NULL ORDER BY class_id').fetchall()
        errors = []
        for group in batched(pending, workers):
            if monotonic() >= deadline or len(errors) >= 5:
                break
            jobs = {pool.submit(_collect_class, class_id, plans.get(class_id, []), deadline): (class_id, label)
                    for class_id, label in group}
            for job in as_completed(jobs):
                class_id, label = jobs[job]
                try:
                    _save_class(db, class_id, *job.result())
                except TimeoutError:
                    continue
                except DatacenterError as error:
                    errors.append(class_id)
                    print(json.dumps({'class_id': class_id, 'class': label, 'error': str(error)}, ensure_ascii=False), flush=True)
                    sleep(2)
        complete, total, calls, started = db.execute("""
            SELECT count(completed_at), count(*), coalesce(sum(requests), 0), (SELECT started_at FROM run) FROM classes
        """).fetchone()
        metadata, listed, priced = db.execute('SELECT sum(in_metadata), count(listed_at), count(quote) FROM cards').fetchone()
    elapsed = int(time()) - started
    ready = complete == total and elapsed < PRICE_TTL
    if ready:
        stage.replace(path)
    print(json.dumps({'complete_classes': complete, 'classes': total, 'metadata_cards': metadata,
                      'listed_cards': listed, 'priced_cards': priced, 'completed_requests': calls,
                      'seconds': elapsed, 'published_locally': ready, 'failed_classes': errors}), flush=True)
    return ready


def refresh_locked(path: Path, selected: tuple[int, ...], seconds: int, workers: int) -> bool:
    with path.with_suffix('.lock').open('a') as locked:
        fcntl.flock(locked, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return _refresh(path, selected, seconds, workers)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--class-id', type=int, action='append', default=[])
    parser.add_argument('--seconds', type=int, default=1200)
    parser.add_argument('--workers', type=int, default=1, choices=(1, 2, 3, 4),
                        help='classes collected concurrently; pages within each class are sequential')
    args = parser.parse_args()
    if not 0 < args.seconds < PRICE_TTL:
        parser.error(f'--seconds must be between 1 and {PRICE_TTL - 1}')
    path = args.db.expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        return 0 if refresh_locked(path, tuple(sorted(set(args.class_id))), args.seconds, args.workers) else 1
    except BlockingIOError:
        parser.exit(1, '같은 카드 수집 작업이 이미 실행 중입니다.\n')
    except (requests.RequestException, ValueError, sqlite3.Error) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
