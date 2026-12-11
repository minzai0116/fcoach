"""Keep a bounded queue of grade-one details on the Mac."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from time import time

from app.services.card_catalog import catalog_expires_at, valid_base_ability
from app.services.player_datacenter import DatacenterError, card_ability, is_recruitable_card


_BATCH_SIZE = 96
_SCHEMA = """
CREATE TABLE IF NOT EXISTS cards (
    sp_id INTEGER PRIMARY KEY,
    priority INTEGER NOT NULL,
    last_seen INTEGER NOT NULL,
    attempted_at INTEGER NOT NULL DEFAULT 0,
    checked_at INTEGER NOT NULL DEFAULT 0,
    published_at INTEGER NOT NULL DEFAULT 0,
    ability TEXT
);
"""


def _load_card(sp_id: int) -> tuple:
    try:
        ability = card_ability(sp_id, 1, fresh=True)
    except DatacenterError:
        return sp_id, None, None
    if not valid_base_ability(ability):
        return sp_id, None, None
    return sp_id, int(time()), json.dumps(ability, ensure_ascii=False)


def refresh_cards(path: Path, candidates: Counter, session, url: str, headers: dict) -> dict:
    now = int(time())
    week_start = catalog_expires_at(now) - 7 * 86400
    with closing(sqlite3.connect(path)) as db:
        db.execute(_SCHEMA)
        path.chmod(0o600)
        with db:
            db.executemany("""
                INSERT INTO cards (sp_id, priority, last_seen) VALUES (?, ?, ?)
                ON CONFLICT(sp_id) DO UPDATE SET priority = excluded.priority, last_seen = excluded.last_seen
            """, ((sp_id, priority, now) for sp_id, priority in candidates.items() if is_recruitable_card(sp_id)))
            db.execute("DELETE FROM cards WHERE last_seen < ?", (now - 30 * 86400,))
            queued = [row[0] for row in db.execute("""
                SELECT sp_id FROM cards
                WHERE (ability IS NULL OR checked_at < ?) AND attempted_at < ?
                ORDER BY attempted_at >= ?, priority DESC, attempted_at, sp_id LIMIT ?
            """, (week_start, now - 600, week_start, _BATCH_SIZE))]
            db.executemany("UPDATE cards SET attempted_at = ? WHERE sp_id = ?", ((now, sp_id) for sp_id in queued))
        with ThreadPoolExecutor(max_workers=4) as pool:
            fetched = [(checked, ability, sp_id) for sp_id, checked, ability in pool.map(_load_card, queued) if ability]
        with db:
            db.executemany("UPDATE cards SET checked_at = ?, ability = ?, published_at = 0 WHERE sp_id = ?", fetched)
        ready = [{'sp_id': sp_id, 'checked_at': checked, 'ability': json.loads(ability)}
                 for sp_id, checked, ability in db.execute("""
                     SELECT sp_id, checked_at, ability FROM cards
                     WHERE ability IS NOT NULL AND checked_at >= ? AND published_at < checked_at
                     ORDER BY priority DESC, attempted_at, sp_id LIMIT ?
                 """, (week_start, _BATCH_SIZE))]
        if ready:
            reply = session.post(url, headers=headers, json=ready, timeout=(3, 12), allow_redirects=False)
            if reply.status_code != 200 or reply.json().get('published') != len(ready):
                raise RuntimeError(f'Card catalog publication returned HTTP {reply.status_code}')
            with db:
                db.executemany("UPDATE cards SET published_at = checked_at WHERE sp_id = ? AND checked_at = ?",
                               ((row['sp_id'], row['checked_at']) for row in ready))
        return {'card_catalog': {'fetched': len(fetched), 'failed': len(queued) - len(fetched), 'published': len(ready),
                                 'tracked': db.execute("SELECT COUNT(*) FROM cards").fetchone()[0]}}
