"""Refresh daily season totals for registered accounts on the local collector."""
import argparse
import logging
import os
from pathlib import Path

import requests

from app.services.season_recap import enabled_accounts, official_season, prune_old_seasons, reports_for, sync_account


def refresh_production(url: str, key_file: Path) -> int:
    with requests.Session() as session:
        session.headers['Authorization'] = 'Bearer ' + key_file.read_text().strip()
        season = official_season()
        reply = session.post(f'{url}/claim', params={'active': season}, timeout=(4, 15), allow_redirects=False)
        reply.raise_for_status()
        work = reply.json()
        accounts = work['accounts']
        previous = work.get('previous')
        failures = 0
        for ouid in accounts:
            try:
                sync_account(ouid, season, previous=previous)
                reports = [report for report in reports_for(ouid, season, False) if report['matches']]
                reply = session.post(f'{url}/snapshot', json={'ouid': ouid, 'active': season, 'reports': reports},
                                     timeout=(4, 20), allow_redirects=False)
                reply.raise_for_status()
            except Exception as error:
                logging.warning('Season %s refresh/publication failed: %s', season, type(error).__name__)
                failures += 1
    prune_old_seasons()
    logging.info('Season %s refreshed %s/%s production accounts', season, len(accounts) - failures, len(accounts))
    return int(failures > 0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--after-season', default='', help='대상 시즌이 이 ID를 넘어갈 때부터 갱신')
    parser.add_argument('--publish-url', help='운영 시즌결산 발행 경로')
    parser.add_argument('--key-file', type=Path)
    parser.add_argument('--state-dir', type=Path)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    if args.publish_url:
        if not args.key_file or not args.state_dir:
            parser.error('--publish-url requires --key-file and --state-dir')
        os.environ['HABIT_LAB_SEASON_RECAP_DIR'] = str(args.state_dir)
        return refresh_production(args.publish_url.rstrip('/'), args.key_file)
    accounts = enabled_accounts()
    if not accounts:
        logging.info('No registered season recaps')
        return 0
    season = official_season()
    if season <= args.after_season:
        logging.info('Waiting for the season after %s (official season %s)', args.after_season, season)
        return 0
    failures = 0
    for ouid, _ in accounts:
        try:
            sync_account(ouid, season)
        except Exception as error:
            logging.warning('Season %s refresh failed: %s', season, type(error).__name__)
            failures += 1
    logging.info('Season %s refreshed %s/%s registered accounts', season, len(accounts) - failures, len(accounts))
    return int(failures > 0)


if __name__ == '__main__':
    raise SystemExit(main())
