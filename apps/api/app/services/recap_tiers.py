"""Verified, dated official achievements supplement tiers observed in matches."""
from datetime import datetime, timedelta, timezone
from heapq import merge
import json
import requests

from app.services.season_recap_stats import KST


def _timestamp(value):
    if not isinstance(value, str) or 'T' not in value:
        return None
    try:
        at = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except ValueError:
        return None


def peak_history(ouid, client, database):
    now = datetime.now(timezone.utc)
    with database() as db:
        row = db.execute('SELECT expires, events FROM recap_tiers WHERE ouid=?', (ouid,)).fetchone()
    events = json.loads(row[1]) if row else []
    if row and row[0] > now.timestamp():
        return events
    valid = False
    try:
        payload = client._get('/fconline/v1/user/maxdivision', {'ouid': ouid})
        item = next((row for row in payload if isinstance(row, dict) and row.get('matchType') == 50), {}) if isinstance(payload, list) else {}
        at, code = _timestamp(item.get('achievementDate')), item.get('division')
        if at is not None and at <= now and type(code) is int and code > 0:
            event = {'division': code, 'at': at.isoformat()}
            if event not in events:
                events.append(event)
            valid = True
    except (requests.RequestException, RuntimeError, ValueError, TypeError):
        pass
    cutoff = now - timedelta(days=180)
    events = [event for event in events if (at := _timestamp(event.get('at'))) and at >= cutoff]
    expires = now.timestamp() + (6 * 3600 if valid else 30)
    with database() as db:
        db.execute('''INSERT INTO recap_tiers VALUES (?, ?, ?, ?) ON CONFLICT (ouid)
                      DO UPDATE SET checked=excluded.checked, expires=excluded.expires, events=excluded.events''',
                   (ouid, now.isoformat(), expires, json.dumps(events, separators=(',', ':'))))
    return events


def tier_timeline(observations, last_at, achievements, bounds, checked, names):
    first, following = bounds
    ranks = {code: rank for rank, code in enumerate(sorted(names))}
    games = [{'at': at, 'division': code, 'source': 'match'} for at, code in observations if code in ranks]
    if games and last_at and last_at != games[-1]['at']:
        games.append({**games[-1], 'at': last_at})
    peaks = []
    for event in achievements:
        at = _timestamp(event.get('at'))
        if at and at <= checked and first <= at.astimezone(KST).date() < following and event.get('division') in ranks:
            peaks.append({**event, 'at': at.isoformat(), 'source': 'achievement'})
    order = lambda event: (event['at'], event['source'] == 'achievement')
    best, points = None, []
    for event in merge(games, sorted(peaks, key=order), key=order):
        code = event['division']
        # A highest-tier achievement is evidence of a new peak, not evidence of a demotion.
        if event['source'] == 'achievement' and best is not None and code >= best:
            continue
        best = min(best if best is not None else code, code)
        points.append({'at': event['at'], 'rank': ranks[code], 'name': names[code],
                       **({'source': 'achievement'} if event['source'] == 'achievement' else {})})
    return best, points
