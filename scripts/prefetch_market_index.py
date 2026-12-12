"""Keep reusable affiliation and inherent-trait records for the full market."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import sqlite3
from time import time

from app.services.attack_scout import MIN_ATTACK_OVR
from app.services.card_catalog import GRADE_OVR
from app.services.player_datacenter import DatacenterError, card_ability, is_recruitable_card

_DETAIL_MAX_AGE = 30 * 86400
_DETAIL_RECHECK = 7 * 86400
_WORKERS = 12
_KEEP_FIELDS = ('color_ids', 'intrinsic_traits')


def candidate_quotes(path: Path):
    minimum = MIN_ATTACK_OVR - GRADE_OVR[11] + GRADE_OVR[8]
    with closing(sqlite3.connect(path)) as db:
        for sp_id, checked_at, packed in db.execute('SELECT sp_id, listed_at, quote FROM cards WHERE quote IS NOT NULL'):
            if is_recruitable_card(sp_id):
                card = json.loads(packed)
                if max(card['positions'].values(), default=0) >= minimum:
                    yield sp_id, checked_at, card


def _metadata(ability: dict) -> tuple[list[int], list[int]] | None:
    colors, traits = (ability.get(field) for field in _KEEP_FIELDS)
    if (not isinstance(colors, list) or not colors or any(type(color) is not int for color in colors)
            or not isinstance(traits, list)
            or any(not isinstance(trait, dict) or type(trait.get('code')) is not int for trait in traits)):
        return None
    return sorted(set(colors)), sorted({trait['code'] for trait in traits})


def _fetch(sp_id: int):
    try:
        raw = _metadata(card_ability(sp_id, 1, fresh=True))
    except DatacenterError:
        return None
    return (sp_id, int(time()), json.dumps(raw, separators=(',', ':'))) if raw is not None else None


def refresh_index(price_path: Path, index_path: Path, seed_path: Path, batch: int) -> dict:
    now = int(time())
    candidates = {sp_id for sp_id, _, _ in candidate_quotes(price_path)}
    with index_path.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with closing(sqlite3.connect(index_path)) as db:
            db.execute('CREATE TABLE IF NOT EXISTS membership (sp_id INTEGER PRIMARY KEY, checked_at INTEGER, data TEXT)')
            if seed_path.is_file():
                with closing(sqlite3.connect(seed_path)) as seed, db:
                    for sp_id, checked_at, packed in seed.execute(
                            'SELECT sp_id, checked_at, ability FROM cards WHERE ability IS NOT NULL AND checked_at >= ?',
                            (now - _DETAIL_MAX_AGE,)):
                        if sp_id in candidates and (data := _metadata(json.loads(packed))) is not None:
                            db.execute('INSERT OR IGNORE INTO membership VALUES (?, ?, ?)',
                                       (sp_id, checked_at, json.dumps(data, separators=(',', ':'))))
            seen = dict(db.execute('SELECT sp_id, checked_at FROM membership'))
            missing = sorted(candidates - seen.keys())
            recheck = sorted((sp_id for sp_id in candidates & seen.keys() if seen[sp_id] < now - _DETAIL_RECHECK),
                             key=seen.__getitem__)
            todo = (missing + recheck)[:batch]
            completed = 0
            with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
                for offset in range(0, len(todo), 96):
                    rows = [data for data in pool.map(_fetch, todo[offset:offset + 96]) if data]
                    with db:
                        db.executemany('INSERT OR REPLACE INTO membership VALUES (?, ?, ?)', rows)
                    completed += len(rows)
                    if len(todo) > 500 and offset % 480 == 0:
                        print(json.dumps({'detail_attempted': min(offset + 96, len(todo)), 'detail_target': len(todo)}), flush=True)
            covered = sum(sp_id in candidates for sp_id, in db.execute(
                'SELECT sp_id FROM membership WHERE checked_at >= ?', (now - _DETAIL_MAX_AGE,)))
    return {'candidates': len(candidates), 'covered': covered, 'fetched': completed, 'failed': len(todo) - completed}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--batch', type=int, default=360)
    args = parser.parse_args()
    os.umask(0o077)
    folder = args.db.parent
    print(json.dumps(refresh_index(args.db, folder / 'full-card-index.sqlite3',
                                   folder / 'card-catalog.sqlite3', args.batch)), flush=True)


if __name__ == '__main__':
    main()
