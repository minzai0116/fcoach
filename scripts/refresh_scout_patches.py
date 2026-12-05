"""Publish recently completed official maintenance notices."""

import argparse
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from app.services.scout_notices import fetch_recent_updates


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--key-file', type=Path, required=True)
    args = parser.parse_args()
    key = args.key_file.read_text().strip()
    if not key:
        raise SystemExit('The publication key file is empty.')
    try:
        updates = fetch_recent_updates(require_latest=True)
    except RuntimeError as error:
        raise SystemExit(str(error)) from error
    try:
        payload = json.dumps(updates, ensure_ascii=False).encode()
        response = requests.post(args.url, data=payload,
                                 headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'},
                                 timeout=(3, 10), allow_redirects=False)
    except requests.RequestException as error:
        raise SystemExit('Production notice publication could not be reached.') from error
    if response.status_code != 204:
        raise SystemExit(f'Production notice publication failed ({response.status_code}).')
    now = datetime.now(ZoneInfo('Asia/Seoul')).isoformat(timespec='seconds')
    print(f"{now} published {len(updates)} notices, latest {updates[0]['date']} ({updates[0]['article_id']})")


if __name__ == '__main__':
    main()
