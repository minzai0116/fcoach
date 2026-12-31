"""Collect the latest 30 days locally from the 28th through the following 2nd."""
import argparse
import logging
import os
from pathlib import Path
from time import time

import requests

from app.services.recap_period import recap_month
from app.services.season_recap import enabled_accounts, prune_old_seasons, reports_for, sync_account


def refresh_production(url: str, key_file: Path) -> int:
    retry_file = Path(os.environ['HABIT_LAB_SEASON_RECAP_DIR']) / 'publication-retry-at'
    try:
        if 0 < int(retry_file.read_text()) - time() <= 900:
            logging.info('Production publication is cooling down after a failed request')
            return 0
    except (OSError, ValueError):
        pass
    try:
        result = _refresh_production(url, key_file)
    except requests.RequestException as error:
        retry_file.parent.mkdir(parents=True, exist_ok=True)
        retry_file.write_text(str(int(time()) + 300))
        logging.warning('Production request failed (%s); retrying after 5 minutes', type(error).__name__)
        return 1
    retry_file.unlink(missing_ok=True)
    return result


def _refresh_production(url: str, key_file: Path) -> int:
    season = recap_month()
    if season is None:
        logging.info('Monthly recap collection opens on the 28th')
        return 0
    with requests.Session() as session:
        session.headers['Authorization'] = 'Bearer ' + key_file.read_text().strip()
        reply = session.post(f'{url}/claim', params={'active': season}, timeout=(4, 15), allow_redirects=False)
        reply.raise_for_status()
        work = reply.json()
        accounts = work['accounts']
        failures = 0
        pending = []
        for ouid in accounts:
            try:
                sync_account(ouid, season)
                reports = [report for report in reports_for(ouid, season) if report['matches']]
                pending.append({'ouid': ouid, 'active': season, 'reports': reports})
            except Exception as error:
                logging.warning('Month %s refresh/publication failed: %s', season, type(error).__name__)
                if isinstance(error, requests.HTTPError) and error.response is not None and error.response.status_code in (429, 503):
                    raise
                failures += 1
        if pending:
            reply = session.post(f'{url}/snapshots', json=pending, timeout=(4, 20), allow_redirects=False)
            if reply.status_code in (400, 404):
                # Single publication remains available for rollback and isolates a malformed account.
                for payload in pending:
                    individual = session.post(f'{url}/snapshot', json=payload, timeout=(4, 20), allow_redirects=False)
                    if individual.status_code in (429, 503):
                        individual.raise_for_status()
                    failures += int(not individual.ok)
            else:
                reply.raise_for_status()
    prune_old_seasons()
    logging.info('Month %s refreshed %s/%s production accounts', season, len(accounts) - failures, len(accounts))
    return int(failures > 0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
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
    season = recap_month()
    if season is None:
        logging.info('Monthly recap collection opens on the 28th')
        return 0
    failures = 0
    for ouid, _ in accounts:
        try:
            sync_account(ouid, season)
        except Exception as error:
            logging.warning('Month %s refresh failed: %s', season, type(error).__name__)
            failures += 1
    logging.info('Month %s refreshed %s/%s registered accounts', season, len(accounts) - failures, len(accounts))
    return int(failures > 0)


if __name__ == '__main__':
    raise SystemExit(main())
