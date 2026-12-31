"""Demand-based refresh of exact Data Center queries used by attack scouting."""

from base64 import b64decode, b64encode
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import chain
import json
from time import time
from uuid import uuid4
import zlib

from app.services.cache import CacheClient
from app.services.card_catalog import catalog_expires_at
from app.services.player_datacenter import DatacenterError, _attack_card_key, _fetch_attack_cards, affiliation_colors


MAX_PUBLICATION_BYTES = 3_500_000
_MAX_DECOMPRESSED = 32_000_000
PRICE_TTL = 12 * 3600
PRICE_WORKERS = 32
_MIN_LIFE = 15
# Leave time for the Mac to collect and publish a snapshot.
_INTERVAL = 165
_DAILY_LIMIT = 16
_DAILY_READ_BYTES = 80_000_000
_BUCKET_SECONDS = 300
_POLL_SECONDS = 3600
_INTEREST_TTL = 2 * 3600
_HISTORY_BUCKETS = _INTEREST_TTL // _BUCKET_SECONDS + 1
_MIN_INTEREST = 2
_PREFIX = 'attack-market:v1:'
_PENDING = _PREFIX + 'pending'
_COOLDOWN = _PREFIX + 'cooldown'
_cache = CacheClient()

_RECORD = """
redis.call('HINCRBY', KEYS[1], ARGV[1], 1)
redis.call('EXPIRE', KEYS[1], ARGV[2])
return 1
"""
_HISTORY = """
if redis.call('EXISTS', KEYS[1]) == 1 or
    tonumber(redis.call('GET', KEYS[2]) or '0') >= tonumber(ARGV[1]) then return {} end
local result = {}
for i=3,#KEYS do result[#result+1] = redis.call('HGETALL', KEYS[i]) end
return result
"""
_CLAIM = """
if redis.call('EXISTS', KEYS[1]) == 1 or
    tonumber(redis.call('GET', KEYS[2]) or '0') >= tonumber(ARGV[1]) then return 0 end
redis.call('SET', KEYS[1], '1', 'EX', ARGV[2])
redis.call('SET', KEYS[3], ARGV[3], 'EX', ARGV[2])
redis.call('INCR', KEYS[2])
redis.call('EXPIRE', KEYS[2], 172800)
return 1
"""
_PUBLISH = """
local ttl = tonumber(ARGV[2]) - tonumber(redis.call('TIME')[1])
if redis.call('GET', KEYS[1]) ~= ARGV[1] or ttl <= 0 then return 0 end
redis.call('SET', KEYS[2], ARGV[3], 'EX', ttl)
redis.call('SET', KEYS[3], ARGV[4], 'EX', ttl)
redis.call('DEL', KEYS[1])
return 1
"""
_READ = """
if redis.call('TTL', KEYS[1]) < tonumber(ARGV[1]) then return false end
local size = redis.call('STRLEN', KEYS[1])
if size == 0 or tonumber(redis.call('GET', KEYS[2]) or '0') + size > tonumber(ARGV[2]) then return false end
if redis.call('INCRBY', KEYS[2], size) == size then redis.call('EXPIRE', KEYS[2], 172800) end
return redis.call('GET', KEYS[1])
"""


@dataclass(frozen=True)
class MarketProfile:
    formation: str
    grade: int
    traits: tuple[int, ...]

    @property
    def key(self) -> str:
        return f'{self.formation}:{self.grade}:{",".join(map(str, self.traits))}'

    def base(self) -> 'MarketProfile':
        return MarketProfile(self.formation, self.grade, ())

    def queries(self, color_ids: list[int]):
        from app.services.attack_scout import SEARCH_SLOTS

        positions = tuple(dict.fromkeys(chain.from_iterable(SEARCH_SLOTS[self.formation].values())))
        return [(color_id, self.grade, positions, trait)
                for color_id in sorted(color_ids) for trait in (None, *self.traits)]


def market_profile(formation: str, grade: int, trait_codes=None) -> MarketProfile | None:
    from app.services.attack_scout import ATTACK_TRAITS, DEFAULT_TRAITS, SEARCH_SLOTS

    traits = tuple(sorted(DEFAULT_TRAITS if trait_codes is None else trait_codes))
    if (formation in SEARCH_SLOTS and 8 <= grade <= 11 and len(traits) <= 2
            and len(set(traits)) == len(traits) and set(traits) <= ATTACK_TRAITS):
        return MarketProfile(formation, grade, traits)
    return None


def parse_profile(key: str) -> MarketProfile:
    formation, grade, traits = key.split(':')
    profile = market_profile(formation, int(grade), [int(trait) for trait in traits.split(',')] if traits else [])
    if profile is None or profile.key != key:
        raise ValueError('Invalid attack market profile')
    return profile


def _bucket(index: int) -> str:
    return f'{_PREFIX}demand:{index}'


def _snapshot(profile: MarketProfile) -> str:
    return f'{_PREFIX}snapshot:{profile.key}'


def _version(profile: MarketProfile) -> str:
    return f'{_PREFIX}version:{profile.key}'


def snapshot_versions(profile: MarketProfile | None) -> tuple[int, ...]:
    if not profile:
        return ()
    keys = [_version(profile)]
    if profile.traits:
        keys.append(_version(profile.base()))
    values = _cache.get_many_json(keys)
    return tuple(values.get(key, 0) for key in keys)


def _trait_index_key(profile: MarketProfile) -> str:
    return f'{_PREFIX}traits:{profile.key}'


def _trait_index(profile: MarketProfile, data: dict) -> dict:
    teams = {}
    stride = len(profile.traits) + 1
    for offset, color in enumerate(data['colors']):
        base, *filtered = data['pages'][offset * stride:(offset + 1) * stride]
        if base['limit_reached'] or any(page['limit_reached'] for page in filtered):
            continue
        members = {card['sp_id']: card for card in base['cards']}
        if len(members) != len(base['cards']):
            continue
        codes = {}
        for trait, page in zip(profile.traits, filtered):
            ids = [card['sp_id'] for card in page['cards']]
            if any(card != members.get(card['sp_id']) for card in page['cards']):
                break
            codes[str(trait)] = ids
        else:
            teams[str(color)] = [sorted(members), codes]
    return teams


def read_trait_index(profile: MarketProfile) -> dict:
    if not profile.traits:
        return {}
    blob = _cache.get_json(_trait_index_key(profile))
    if not isinstance(blob, str):
        return {}
    try:
        data = json.loads(zlib.decompress(b64decode(blob)))
        return {int(team): (frozenset(ids), {int(code): tuple(matches) for code, matches in codes.items()})
                for team, (ids, codes) in data.items()}
    except (AttributeError, TypeError, ValueError, zlib.error):
        return {}


def _day(now: int) -> str:
    return datetime.fromtimestamp(now, timezone.utc).date().isoformat()


def record_interest(profile: MarketProfile) -> None:
    _cache.run_script(_RECORD, [_bucket(int(time()) // _BUCKET_SECONDS)], profile.key,
                      (_HISTORY_BUCKETS + 1) * _BUCKET_SECONDS)


def claim_refresh() -> dict | None:
    now = int(time())
    day_key = f'{_PREFIX}daily:{_day(now)}'
    bucket = now // _BUCKET_SECONDS
    history = _cache.run_script(_HISTORY, [_COOLDOWN, day_key,
                               *(_bucket(bucket - age) for age in range(_HISTORY_BUCKETS))], _DAILY_LIMIT)
    if not history:
        return None
    scores = Counter()
    for rows in history:
        scores.update({key: int(count) for key, count in zip(rows[::2], rows[1::2])})
    if not scores:
        return None
    shared = Counter()
    strongest = Counter()
    for key, count in scores.items():
        base, _, _ = key.rpartition(':')
        base += ':'
        shared[base] += count
        strongest[base] = max(strongest[base], count)
    # Different trait requests can share the same unfiltered market pages.
    for base, count in shared.items():
        if count >= _MIN_INTEREST and (strongest[base] < _MIN_INTEREST or count - strongest[base] >= _MIN_INTEREST):
            scores[base] = count
    eligible = {parse_profile(key): count for key, count in scores.items() if count >= _MIN_INTEREST}
    if not eligible:
        return None
    version_keys = {_version(profile): profile for profile in eligible}
    versions = _cache.get_many_json(list(version_keys))
    expires = {profile: versions[key] + PRICE_TTL if key in versions else 0 for key, profile in version_keys.items()}
    due = [profile for profile, expiry in expires.items() if expiry <= now + _POLL_SECONDS + _INTERVAL]
    if not due:
        return None
    # Favor missing snapshots, then the profiles that can save the most foreground queries.
    profile = max(due, key=lambda item: (expires[item] <= now + _MIN_LIFE,
                                         eligible[item] * (1 + len(item.traits)), -expires[item], item.key))
    key = profile.key
    token = uuid4().hex
    ticket = f'{key}|{now}|{token}'
    if _cache.run_script(_CLAIM, [_COOLDOWN, day_key, _PENDING], _DAILY_LIMIT, _INTERVAL, json.dumps(ticket)) != 1:
        return None
    return {'profile': key, 'issued_at': now, 'token': token}


def collect_snapshot(profile: MarketProfile, issued_at: int) -> tuple[str, int]:
    # The same filter and parser are used for foreground searches. Abandon partial snapshots.
    colors = sorted(color['id'] for color in affiliation_colors())
    with ThreadPoolExecutor(max_workers=PRICE_WORKERS) as pool:
        pages = list(pool.map(lambda query: _fetch_attack_cards(*query), profile.queries(colors)))
    data = {'colors': colors, 'pages': pages, 'issued_at': issued_at}
    payload = json.dumps(data, separators=(',', ':'), ensure_ascii=False).encode()
    packed = b64encode(zlib.compress(payload, 3)).decode('ascii')
    if len(packed) > MAX_PUBLICATION_BYTES or len(payload) > _MAX_DECOMPRESSED:
        raise DatacenterError('공격진 시세 자료가 갱신 한도를 초과했습니다.')
    return packed, len(colors)


def _unpack(packed: str) -> dict:
    if len(packed) > MAX_PUBLICATION_BYTES:
        raise ValueError('Attack market snapshot is too large')
    try:
        stream = zlib.decompressobj()
        plain = stream.decompress(b64decode(packed, validate=True), _MAX_DECOMPRESSED)
        if not stream.eof or stream.unused_data:
            raise ValueError('Invalid attack market snapshot stream')
        data = json.loads(plain)
    except (ValueError, zlib.error) as error:
        raise ValueError('Invalid attack market snapshot') from error
    if (not isinstance(data, dict) or type(data.get('issued_at')) is not int or not isinstance(data.get('colors'), list)
            or not all(type(color) is int for color in data['colors']) or not isinstance(data.get('pages'), list)):
        raise ValueError('Invalid attack market snapshot shape')
    return data


def snapshot_card_candidates(packed: str) -> Counter:
    return Counter(card['sp_id'] for page in _unpack(packed)['pages'] for card in page['cards'])


def publish_snapshot(profile: MarketProfile, issued_at: int, token: str, packed: str) -> bool:
    ticket = f'{profile.key}|{issued_at}|{token}'
    if _cache.get_json(_PENDING) != ticket:
        return False
    expires = issued_at + PRICE_TTL
    if expires - time() < _MIN_LIFE:
        return False
    data = _unpack(packed)
    colors = sorted(color['id'] for color in affiliation_colors())
    if (data['issued_at'] != issued_at or data['colors'] != colors
            or len(data['pages']) != len(colors) * (len(profile.traits) + 1)
            or not all(isinstance(page, dict) and isinstance(page.get('cards'), list)
                       and isinstance(page.get('limit_reached'), bool)
                       and all(isinstance(card, dict) and type(card.get('sp_id')) is int for card in page['cards'])
                       for page in data['pages'])):
        raise ValueError('Incomplete attack market snapshot')
    accepted = _cache.run_script(_PUBLISH, [_PENDING, _snapshot(profile), _version(profile)], json.dumps(ticket), expires,
                                 json.dumps(packed), issued_at) == 1
    if accepted and profile.traits:
        teams = _trait_index(profile, data)
        if teams:
            packed_index = b64encode(zlib.compress(json.dumps(teams, separators=(',', ':')).encode())).decode('ascii')
            ttl = min(86400, catalog_expires_at(issued_at) - int(time()))
            if ttl > 0:
                _cache.set_json(_trait_index_key(profile), packed_index, ttl_sec=ttl)
    return accepted


def read_snapshot(profile: MarketProfile, color_ids: list[int]) -> tuple[dict, int] | None:
    quota = f'{_PREFIX}read-bytes:{_day(int(time()))}'
    raw = _cache.run_script(_READ, [_snapshot(profile), quota], _MIN_LIFE, _DAILY_READ_BYTES)
    if not isinstance(raw, str):
        return None
    try:
        data = _unpack(json.loads(raw))
    except (ValueError, TypeError):
        return None
    expires = data['issued_at'] + PRICE_TTL
    queries = profile.queries(color_ids)
    if (expires - time() < _MIN_LIFE or data['colors'] != sorted(color_ids)
            or len(data['pages']) != len(queries)):
        return None
    return {_attack_card_key(*query): page for query, page in zip(queries, data['pages'])}, expires
