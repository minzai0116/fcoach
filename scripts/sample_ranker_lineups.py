"""Collect complete public ranker lineups for the Mac market publisher."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

import requests

from app.services.openapi_client import NexonOpenApiClient, OpenApiRateLimitError, UserNotFoundError
from app.services.player_datacenter import POSITIONS
from app.services.ranker_source import fetch_official_rankers
from app.services.ranker_squad_profiles import current_lineups


_KST = ZoneInfo('Asia/Seoul')


def sample(record: dict) -> dict | None:
    client = NexonOpenApiClient(timeout_sec=6, retries=1)
    try:
        ouid = client.find_user_by_nickname(record['nickname'])['ouid']
        for match_id in client.fetch_match_ids(ouid, 50, limit=3):
            match = client.fetch_match_detail(match_id)
            if not (played := match.get('matchDate')):
                continue
            when = datetime.fromisoformat(played)
            if when.tzinfo is None:
                when = when.replace(tzinfo=_KST)
            if not 0 <= (datetime.now(_KST) - when).days <= 6:
                continue
            for team in match.get('matchInfo', ()):
                if team['ouid'] != ouid or team.get('matchDetail', {}).get('matchEndType') != 0:
                    continue
                cards = [[POSITIONS[player['spPosition']], player['spId'], player['spGrade'], 0]
                         for player in team.get('player', ()) if 0 <= player.get('spPosition', 99) < len(POSITIONS)]
                if len(cards) == len({card[0] for card in cards}) == 11:
                    return {'color': re.sub(r'\s*\(\d+명\)$', '', record['team_color']),
                            'formation': record['formation'], 'listed_bp': record['club_value_bp'], 'cards': cards}
    except (requests.RequestException, OpenApiRateLimitError, UserNotFoundError):
        return None
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--team', default='레알 마드리드')
    parser.add_argument('--formation', default='4-2-2-2')
    parser.add_argument('--budget-eok', type=int, default=550)
    args = parser.parse_args()
    budget = args.budget_eok * 10**8
    rankers = {row['rank_no']: row for row in fetch_official_rankers(pages=50) if 1 <= row['rank_no'] <= 1000}
    near = [row for row in rankers.values() if .4 * budget <= row['club_value_bp'] <= 2.6 * budget]
    team = [row for row in near if re.sub(r'\s*\(\d+명\)$', '', row['team_color']) == args.team]
    chosen = sorted(team, key=lambda row: (row['formation'] != args.formation, abs(row['club_value_bp'] - budget)))[:20]
    chosen.extend(sorted((row for row in near if row not in team and row['formation'] == args.formation),
                         key=lambda row: abs(row['club_value_bp'] - budget))[:12])
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = [row for row in pool.map(sample, chosen) if row]
    today = datetime.now(_KST).date()
    result = current_lineups({'date': today.isoformat(), 'rows': rows}, today)
    if not result:
        parser.exit(1, '조건에 맞는 선발 11명을 수집하지 못했습니다.\n')
    with NamedTemporaryFile(mode='w', dir=args.output.parent, delete=False) as stage:
        json.dump(result, stage, ensure_ascii=False, separators=(',', ':'))
    Path(stage.name).replace(args.output)
    print(json.dumps({'ranking_rows': len(rankers), 'sampled': len(chosen), 'complete': len(result['rows'])}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
