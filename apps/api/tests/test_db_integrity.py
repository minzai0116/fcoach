import json
import os
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from app.db import connect, init_db, purge_stale_nexon_api_data, upsert_matches, utc_now_iso
from app.db_migrations import INTEGRITY_VERSION
from app.services.analysis import get_latest_actions, get_latest_analysis, run_analysis
from app.services.team_history_coaching import VERSION
from test_position_coaching import sample, POSITIONS


_LEGACY_SCHEMA = '''
CREATE TABLE matches_raw (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ouid TEXT NOT NULL, match_type INTEGER NOT NULL,
    match_id TEXT NOT NULL, match_date TEXT, payload_json TEXT NOT NULL, payload_hash TEXT NOT NULL,
    created_at TEXT NOT NULL, UNIQUE(match_id, payload_hash)
);
CREATE TABLE user_metrics_snapshot (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ouid TEXT NOT NULL, match_type INTEGER NOT NULL,
    window_size INTEGER NOT NULL, match_count INTEGER NOT NULL, win_rate REAL NOT NULL,
    goals_for REAL NOT NULL, goals_against REAL NOT NULL, xg_for REAL NOT NULL, xg_against REAL NOT NULL,
    issue_scores_json TEXT NOT NULL, kpis_json TEXT NOT NULL, coaching_json TEXT,
    created_at TEXT NOT NULL, analysis_json TEXT
);
CREATE TABLE action_cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ouid TEXT NOT NULL, match_type INTEGER NOT NULL,
    window_size INTEGER NOT NULL, action_rank INTEGER NOT NULL, action_code TEXT NOT NULL,
    title TEXT NOT NULL, description TEXT NOT NULL, evidence_json TEXT NOT NULL,
    tactic_direction TEXT NOT NULL, tactic_delta_json TEXT NOT NULL,
    confidence REAL NOT NULL, created_at TEXT NOT NULL
);
'''


def snapshot(conn, ouid='owner', mode=50, window=5, at=None):
    return conn.execute('''INSERT INTO user_metrics_snapshot (
        ouid, match_type, window_size, match_count, win_rate, goals_for, goals_against,
        xg_for, xg_against, issue_scores_json, kpis_json, coaching_json, created_at, analysis_json
    ) VALUES (?, ?, ?, 5, .5, 1, 1, 1, 1, '{}', '{}', '{}', ?, ?)''',
        (ouid, mode, window, at or utc_now_iso(), json.dumps({'coaching_version': VERSION}))).lastrowid


def action(conn, analysis_id, ouid='owner', mode=50, window=5, at=None):
    return conn.execute('''INSERT INTO action_cards (
        analysis_id, ouid, match_type, window_size, action_rank, action_code, title,
        description, evidence_json, tactic_direction, tactic_delta_json, confidence, created_at
    ) VALUES (?, ?, ?, ?, 1, 'passing', 'passing', 'check', '{}', 'support', '{}', 0, ?)''',
        (analysis_id, ouid, mode, window, at or utc_now_iso())).lastrowid


class DatabaseIntegrityTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'test.sqlite3'
        self.env = patch.dict(os.environ, {'HABIT_LAB_DB_PATH': str(self.path)})
        self.env.start()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.env.stop)

    def _legacy(self, unmatched=False):
        at = utc_now_iso()
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.executescript(_LEGACY_SCHEMA)
            original = snapshot(conn, at=at)
            conn.execute('''INSERT INTO action_cards VALUES (
                7, 'owner', 50, 5, 1, 'passing', 'passing', 'check', '{}', 'support', '{}', 0, ?
            )''', ('unmatched' if unmatched else at,))
            for payload, digest in (('old', 'first'), ('new', 'second')):
                conn.execute('''INSERT INTO matches_raw (
                    ouid, match_type, match_id, match_date, payload_json, payload_hash, created_at
                ) VALUES ('owner', 50, 'shared-match', ?, ?, ?, ?)''', (at, payload, digest, at))
        return original

    def test_same_raw_match_is_independent_for_each_owner_and_mode_and_updates_in_place(self):
        init_db()
        raw = {'match_id': 'shared', 'payload_hash': 'same', 'payload': {'version': 1}}
        for owner, mode in (('a', 50), ('b', 50), ('a', 60)):
            self.assertEqual(upsert_matches(owner, mode, [raw, raw]), 1)
        with closing(connect()) as conn, conn:
            before = conn.execute("SELECT id FROM matches_raw WHERE ouid='a' AND match_type=50").fetchone()[0]
        changed = {**raw, 'payload_hash': 'changed', 'payload': {'version': 2}}
        self.assertEqual(upsert_matches('a', 50, [changed]), 0)
        with closing(connect()) as conn, conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM matches_raw').fetchone()[0], 3)
            row = conn.execute("SELECT id, payload_json FROM matches_raw WHERE ouid='a' AND match_type=50").fetchone()
            self.assertEqual(row['id'], before)
            self.assertEqual(json.loads(row['payload_json']), {'version': 2})
            self.assertEqual(conn.execute("SELECT payload_hash FROM matches_raw WHERE ouid='b'").fetchone()[0], 'same')

    def test_foreign_keys_reject_missing_or_mismatched_analysis_and_experiment(self):
        init_db()
        with closing(connect()) as conn, conn:
            self.assertEqual(conn.execute('PRAGMA foreign_keys').fetchone()[0], 1)
            parent = snapshot(conn)
            for analysis_id, context in ((999, {}), (None, {}), (parent, {'ouid': 'other'}),
                                         (parent, {'mode': 60}), (parent, {'window': 30})):
                with self.subTest(context=context, analysis_id=analysis_id), self.assertRaises(sqlite3.IntegrityError):
                    action(conn, analysis_id, **context)
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute('''INSERT INTO experiment_eval (
                    experiment_id, ouid, match_type, pre_window_json, post_window_json, delta_json, evaluated_at
                ) VALUES ('missing', 'owner', 50, '{}', '{}', '{}', ?)''', (utc_now_iso(),))

    def test_concurrent_refreshes_keep_one_row_and_report_one_new_match(self):
        init_db()
        raw = {'match_id': 'shared', 'payload_hash': 'same', 'payload': {}}
        with ThreadPoolExecutor(max_workers=2) as pool:
            inserted = list(pool.map(lambda _: upsert_matches('owner', 50, [raw]), range(2)))
        self.assertEqual(sorted(inserted), [0, 1])
        with closing(connect()) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM matches_raw').fetchone()[0], 1)

    def test_concurrent_startups_only_apply_the_upgrade_once(self):
        self._legacy()
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda _: init_db(), range(2)))
        with closing(connect()) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM schema_migrations').fetchone()[0], 1)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM action_cards').fetchone()[0], 1)
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_deleting_analysis_only_deletes_its_own_coaching(self):
        init_db()
        with closing(connect()) as conn, conn:
            first, second = snapshot(conn), snapshot(conn)
            action(conn, first)
            action(conn, second)
            conn.execute('DELETE FROM user_metrics_snapshot WHERE id=?', (first,))
            self.assertEqual([r[0] for r in conn.execute('SELECT analysis_id FROM action_cards')], [second])
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_legacy_upgrade_links_exact_analysis_and_preserves_latest_match_and_indexes(self):
        original = self._legacy()
        init_db()
        init_db()
        with closing(connect()) as conn, conn:
            row = conn.execute('SELECT id, analysis_id FROM action_cards').fetchone()
            self.assertEqual(tuple(row), (7, original))
            self.assertEqual(conn.execute('SELECT payload_json FROM matches_raw').fetchone()[0], 'new')
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM schema_migrations WHERE version=?', (INTEGRITY_VERSION,)).fetchone()[0], 1)
            names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
            self.assertTrue({'idx_actions_analysis', 'idx_metrics_identity', 'idx_matches_raw_ouid_type_date'} <= names)
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])
        self.assertEqual(get_latest_actions('owner', 50, 5)[0]['analysis_id'], original)
        self.assertEqual(upsert_matches('another-owner', 50, [
            {'match_id': 'shared-match', 'payload_hash': 'second', 'payload': 'new'}]), 1)

    def test_ambiguous_legacy_links_abort_without_partial_table_replacement(self):
        self._legacy(unmatched=True)
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'Cannot link 1 legacy coaching'):
            init_db()
        with closing(connect()) as conn, conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM matches_raw').fetchone()[0], 2)
            self.assertNotIn('analysis_id', {r[1] for r in conn.execute('PRAGMA table_info(action_cards)')})
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM action_cards').fetchone()[0], 1)
            self.assertIsNone(conn.execute("SELECT 1 FROM sqlite_master WHERE name='matches_raw_upgrade'").fetchone())

    def test_original_foreign_key_violations_abort_the_upgrade_without_data_loss(self):
        self._legacy()
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.executescript('''CREATE TABLE experiment_runs (
                    id TEXT PRIMARY KEY, ouid TEXT, match_type INTEGER, started_at TEXT);
                CREATE TABLE experiment_eval (id INTEGER PRIMARY KEY, experiment_id TEXT NOT NULL,
                    FOREIGN KEY(experiment_id) REFERENCES experiment_runs(id));
                INSERT INTO experiment_eval VALUES (1, 'missing');''')
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'invalid foreign key references'):
            init_db()
        with closing(connect()) as conn, conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM matches_raw').fetchone()[0], 2)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM experiment_eval').fetchone()[0], 1)

    def test_legacy_actions_with_two_exact_parents_are_not_assigned_arbitrarily(self):
        self._legacy()
        with closing(sqlite3.connect(self.path)) as conn, conn:
            at = conn.execute('SELECT created_at FROM user_metrics_snapshot').fetchone()[0]
            snapshot(conn, at=at)
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'Cannot link 1 legacy coaching'):
            init_db()
        with closing(connect()) as conn, conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM user_metrics_snapshot').fetchone()[0], 2)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM action_cards').fetchone()[0], 1)

    def test_retention_expires_old_report_details_and_its_actions_only(self):
        init_db()
        old = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()
        with closing(connect()) as conn, conn:
            first, second = snapshot(conn, at=old), snapshot(conn)
            action(conn, first, at=old)
            action(conn, second)
        purge_stale_nexon_api_data()
        with closing(connect()) as conn, conn:
            self.assertEqual([r[0] for r in conn.execute('SELECT analysis_id FROM action_cards')], [second])
            report = conn.execute('SELECT coaching_json, analysis_json FROM user_metrics_snapshot WHERE id=?', (first,)).fetchone()
            self.assertEqual(tuple(report), (None, None))
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])

    @patch('app.services.ranker_benchmark.get_ranker_benchmark', return_value={'status': 'unavailable'})
    @patch('app.services.analysis._spid_name_map', return_value={})
    @patch('app.services.analysis._position_name_map', return_value=POSITIONS)
    @patch('app.services.analysis._season_meta_map', return_value={})
    @patch('app.services.analysis._load_rows_for_analysis', return_value=([sample()] * 5, 0, None, False))
    def test_same_time_analyses_keep_separate_actions_and_failed_save_rolls_back(self, *_):
        init_db()
        proposal = {'rank': 1, 'action_code': 'passing', 'title': 'first', 'description': 'check',
                    'evidence': {}, 'tactic_direction': 'support', 'tactic_delta': {}, 'confidence': 0}
        empirical = {'benchmark': {}, 'benchmark_meta': {}, 'metric_gap_table': [], 'issues': {},
                     'comparisons': {}, 'actions': [proposal]}
        with patch('app.services.analysis.build_team_history_coaching', return_value=empirical), \
             patch('app.services.analysis.utc_now_iso', return_value=utc_now_iso()):
            first = run_analysis('owner', 50, 5)
            proposal['title'] = 'second'
            second = run_analysis('owner', 50, 5)
            self.assertNotEqual(first['analysis_id'], second['analysis_id'])
            self.assertEqual(get_latest_analysis('owner', 50, 5)['analysis_id'], second['analysis_id'])
            latest = get_latest_actions('owner', 50, 5)
            self.assertEqual([(row['analysis_id'], row['title']) for row in latest], [(second['analysis_id'], 'second')])
            proposal['title'] = None
            with self.assertRaises(sqlite3.IntegrityError):
                run_analysis('owner', 50, 5)
            self.assertEqual(get_latest_analysis('owner', 50, 5)['analysis_id'], second['analysis_id'])
            empirical['actions'] = []
            third = run_analysis('owner', 50, 5)
            self.assertEqual(get_latest_actions('owner', 50, 5), [])
            with closing(connect()) as conn, conn:
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM user_metrics_snapshot').fetchone()[0], 3)
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM action_cards').fetchone()[0], 2)
                self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])
                self.assertGreater(third['analysis_id'], second['analysis_id'])
