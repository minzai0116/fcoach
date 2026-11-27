"""Collect official 1v1 rankers on the Mac and publish only aggregate data."""

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import requests

from app.env import load_local_env


KST = ZoneInfo('Asia/Seoul')
PUBLISH_HOUR = 4


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--key-file', type=Path, required=True)
    parser.add_argument('--state-file', type=Path, required=True)
    parser.add_argument('--republish', action='store_true')
    args = parser.parse_args()
    url = urlsplit(args.url)
    if url.scheme != 'https' or not url.hostname or url.path != '/internal/rankers/snapshot' or url.username or url.query or url.fragment:
        parser.error('Use the HTTPS ranker publication endpoint.')

    run_at = datetime.now(KST)
    window_start = (run_at - timedelta(hours=PUBLISH_HOUR)).replace(hour=PUBLISH_HOUR, minute=0, second=0, microsecond=0)
    day = window_start.date().isoformat()
    if not args.republish and args.state_file.exists() and args.state_file.read_text().strip() == day:
        return 0

    load_local_env()
    from app.db import init_db
    from app.services.ranker_benchmark import get_ranker_benchmark
    from app.services.ranker_source import ensure_official_rankers

    init_db()
    snapshot = get_ranker_benchmark()
    fetched_at = snapshot.get('ranking_fetched_at')
    refreshed = not fetched_at or datetime.fromisoformat(fetched_at) < window_start
    if refreshed:
        result = ensure_official_rankers(pages=1, max_rankers=20, per_ranker_matches=30, force_refresh=True)
        snapshot = get_ranker_benchmark()
        if snapshot.get('ranking_fetched_at') != result.get('fetched_at'):
            raise SystemExit('A new ranker benchmark could not be collected.')
    if snapshot.get('status') != 'available':
        raise SystemExit('No ranker benchmark is available.')

    key = args.key_file.read_text().strip()
    try:
        response = requests.post(args.url, json=snapshot, headers={'Authorization': f'Bearer {key}'},
                                 timeout=(5, 15), allow_redirects=False)
    except requests.RequestException as error:
        raise SystemExit(f'Ranker publication request failed ({type(error).__name__}).') from None
    if response.status_code != 204:
        raise SystemExit(f'Ranker publication failed ({response.status_code}).')
    with NamedTemporaryFile(mode='w', dir=args.state_file.parent, delete=False) as marker:
        marker.write(day)
    Path(marker.name).replace(args.state_file)
    print(json.dumps({'production_published': True, 'refreshed': refreshed, 'rankers': snapshot['ranker_count'],
                      'records': snapshot['record_count'], 'fetched_at': snapshot['ranking_fetched_at']}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
