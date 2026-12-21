"""Transactional upgrades for the shared analysis database schema."""
import sqlite3


INTEGRITY_VERSION = '2026-12-analysis-integrity-v1'

MATCH_COLUMNS = 'id, ouid, match_type, match_id, match_date, payload_json, payload_hash, created_at'
ACTION_COLUMNS = ('id, ouid, match_type, window_size, action_rank, action_code, title, description, '
                  'evidence_json, tactic_direction, tactic_delta_json, confidence, created_at')


def _unique_columns(conn: sqlite3.Connection, table: str) -> set[tuple[str, ...]]:
    return {tuple(row[0] for row in conn.execute('SELECT name FROM pragma_index_info(?) ORDER BY seqno', (index[0],)))
            for index in conn.execute('SELECT name FROM pragma_index_list(?) WHERE "unique"=1', (table,))}


def _upgrade_matches(conn: sqlite3.Connection) -> None:
    if ('ouid', 'match_type', 'match_id') in _unique_columns(conn, 'matches_raw'):
        return
    conn.execute('''CREATE TABLE matches_raw_upgrade (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ouid TEXT NOT NULL, match_type INTEGER NOT NULL, match_id TEXT NOT NULL,
        match_date TEXT, payload_json TEXT NOT NULL, payload_hash TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (datetime('now')),
        UNIQUE(ouid, match_type, match_id)
    )''')
    conn.execute(f'''INSERT INTO matches_raw_upgrade ({MATCH_COLUMNS})
        SELECT {MATCH_COLUMNS} FROM matches_raw WHERE id IN (
            SELECT MAX(id) FROM matches_raw GROUP BY ouid, match_type, match_id
        )''')
    conn.execute('DROP TABLE matches_raw')
    conn.execute('ALTER TABLE matches_raw_upgrade RENAME TO matches_raw')


def _upgrade_actions(conn: sqlite3.Connection) -> None:
    if any(row[1] == 'analysis_id' for row in conn.execute('PRAGMA table_info(action_cards)')):
        return
    unmatched = conn.execute('''SELECT COUNT(*) FROM action_cards a WHERE (
        SELECT COUNT(*) FROM user_metrics_snapshot s WHERE s.ouid=a.ouid AND s.match_type=a.match_type
        AND s.window_size=a.window_size AND s.created_at=a.created_at
    ) != 1''').fetchone()[0]
    if unmatched:
        raise sqlite3.IntegrityError(f'Cannot link {unmatched} legacy coaching rows to their original analysis')
    conn.execute('''CREATE TABLE action_cards_upgrade (
        id INTEGER PRIMARY KEY AUTOINCREMENT, analysis_id INTEGER NOT NULL,
        ouid TEXT NOT NULL, match_type INTEGER NOT NULL, window_size INTEGER NOT NULL,
        action_rank INTEGER NOT NULL, action_code TEXT NOT NULL, title TEXT NOT NULL,
        description TEXT NOT NULL, evidence_json TEXT NOT NULL, tactic_direction TEXT NOT NULL,
        tactic_delta_json TEXT NOT NULL, confidence REAL NOT NULL, created_at TEXT NOT NULL,
        FOREIGN KEY(analysis_id, ouid, match_type, window_size)
          REFERENCES user_metrics_snapshot(id, ouid, match_type, window_size) ON DELETE CASCADE
    )''')
    selected = ', '.join(f'a.{name.strip()}' for name in ACTION_COLUMNS.split(','))
    conn.execute(f'''INSERT INTO action_cards_upgrade ({ACTION_COLUMNS}, analysis_id)
        SELECT {selected}, (
            SELECT MAX(s.id) FROM user_metrics_snapshot s WHERE s.ouid=a.ouid
            AND s.match_type=a.match_type AND s.window_size=a.window_size AND s.created_at=a.created_at
        ) FROM action_cards a''')
    conn.execute('DROP TABLE action_cards')
    conn.execute('ALTER TABLE action_cards_upgrade RENAME TO action_cards')


def migrate_analysis_integrity(conn: sqlite3.Connection) -> None:
    conn.execute('BEGIN IMMEDIATE')
    try:
        conn.execute('''CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT (datetime('now'))
        )''')
        if conn.execute('SELECT 1 FROM schema_migrations WHERE version=?', (INTEGRITY_VERSION,)).fetchone():
            conn.commit()
            return
        _upgrade_matches(conn)
        conn.execute('''CREATE UNIQUE INDEX IF NOT EXISTS idx_metrics_identity
            ON user_metrics_snapshot(id, ouid, match_type, window_size)''')
        _upgrade_actions(conn)
        if conn.execute('PRAGMA foreign_key_check').fetchone():
            raise sqlite3.IntegrityError('Existing database contains invalid foreign key references')
        conn.execute('INSERT INTO schema_migrations(version) VALUES (?)', (INTEGRITY_VERSION,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
