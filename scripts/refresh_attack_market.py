"""Run one requested attack-market refresh from the Mac mini."""

import argparse
import json
from pathlib import Path
from time import perf_counter

import requests

from app.services.attack_market import collect_snapshot, parse_profile
from app.services.player_datacenter import DatacenterError


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--key-file', type=Path, required=True)
    args = parser.parse_args()
    base = args.url.rstrip('/')
    headers = {'Authorization': f"Bearer {args.key_file.read_text().strip()}"}
    with requests.Session() as session:
        try:
            release = session.post(f'{base}/claim', headers=headers, timeout=(3, 8), allow_redirects=False)
            if release.status_code == 204:
                return 0
            if release.status_code != 200:
                raise RuntimeError(f'Attack market claim returned HTTP {release.status_code}')
            ticket = release.json()
            profile = parse_profile(ticket['profile'])
            started = perf_counter()
            packed, colors = collect_snapshot(profile, ticket['issued_at'])
            publish = session.post(f'{base}/snapshot', data=packed,
                                   params={'profile': profile.key, 'issued_at': ticket['issued_at']},
                                   headers={**headers, 'X-Attack-Refresh': ticket['token'], 'Content-Type': 'text/plain'},
                                   timeout=(3, 12), allow_redirects=False)
            if publish.status_code != 204:
                raise RuntimeError(f'Attack market publication returned HTTP {publish.status_code}')
            print(json.dumps({'profile': profile.key, 'team_colors': colors, 'bytes': len(packed),
                              'published': True, 'seconds': round(perf_counter() - started, 2)}), flush=True)
        except (DatacenterError, ValueError, KeyError, RuntimeError, requests.RequestException) as error:
            parser.exit(1, f'{error}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
