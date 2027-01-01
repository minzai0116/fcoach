"""Versioned market prices and an indexed candidate catalog published by the Mac."""

from base64 import b64decode, b64encode
from functools import lru_cache
from hashlib import sha256
import json
from time import time
import zlib

from app.services.attack_timing import measure
from app.services.cache import CacheClient
from app.services.card_catalog import GRADE_OVR


PRICE_LEVELS = ('8', '9', '10', '11')
PRICE_SHARDS = 64
MAX_PUBLICATION_BYTES = 4_000_000
_MAX_SCOUT_BYTES = 8_000_000
_MAX_PRICE_BYTES = 225_000
_PREFIX = 'full-card-market:v1:'
_MANIFEST = _PREFIX + 'manifest'
_cache = CacheClient()
_PUBLISH = """
local now = tonumber(redis.call('TIME')[1])
local ttl = tonumber(ARGV[1]) - now
if ttl <= 0 then return 0 end
local current = redis.call('GET', KEYS[1])
if current and tonumber(cjson.decode(current).generation) > tonumber(ARGV[2]) then return 0 end
for i=2,#KEYS do redis.call('SET', KEYS[i], ARGV[i+2], 'EX', ttl) end
redis.call('SET', KEYS[1], ARGV[3], 'EX', ttl)
return 1
"""


class CatalogUnavailable(Exception):
    pass


def pack(value: object) -> str:
    return b64encode(zlib.compress(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode(), 3)).decode()


def _unpack(value: str, limit: int):
    decoder = zlib.decompressobj()
    data = decoder.decompress(b64decode(value, validate=True), limit)
    if not decoder.eof or decoder.unused_data:
        raise ValueError('Invalid market archive')
    return json.loads(data)


def _archive_prefix(generation: int, revision: str | None) -> str:
    return f'{_PREFIX}{generation}' + (f':{revision}' if revision else '')


def _scout_key(generation: int, revision: str | None = None) -> str:
    return f'{_archive_prefix(generation, revision)}:scout'


def _price_key(generation: int, shard: int, revision: str | None = None) -> str:
    return f'{_archive_prefix(generation, revision)}:price:{shard}'


def _evidence_key(generation: int, revision: str | None = None) -> str:
    return f'{_archive_prefix(generation, revision)}:squad-evidence'


def catalog_version(active: dict) -> tuple[int, str | None]:
    return active['generation'], active.get('revision')


def publish(snapshot: dict, price_ttl: int) -> bool | None:
    from app.services.squad_evidence import current_evidence

    if not isinstance(snapshot, dict):
        raise ValueError('Invalid market archive')
    generation, colors, expected, scout, prices = (snapshot.get(key) for key in
                                                    ('generation', 'colors', 'expected', 'scout', 'prices'))
    now = int(time())
    if (type(generation) is not int or not now - price_ttl < generation <= now + 60
            or not isinstance(colors, list) or not colors or len(colors) > 1000
            or any(type(k) is not int for k in colors) or colors != sorted(set(colors))
            or type(expected) is not int or expected < 1 or not isinstance(scout, str)
            or not isinstance(prices, list) or len(prices) != PRICE_SHARDS
            or any(not isinstance(shard, str) for shard in prices)):
        raise ValueError('Invalid market archive manifest')
    rows = _unpack(scout, _MAX_SCOUT_BYTES)
    if not isinstance(rows, list) or len(rows) != expected:
        raise ValueError('Incomplete candidate index')
    for shard in prices:
        if not isinstance(_unpack(shard, _MAX_PRICE_BYTES), dict):
            raise ValueError('Invalid market price shard')
    expires = generation + price_ttl
    payloads = [json.dumps(scout), *(json.dumps(shard) for shard in prices)]
    evidence = current_evidence(snapshot.get('squad_evidence'))
    if evidence:
        payloads.append(json.dumps(evidence, separators=(',', ':')))
    # 시세 확인 시각은 유지하고 수정된 자료에는 독립된 키를 부여한다.
    if 'feature_memberships' in snapshot and type(snapshot['feature_memberships']) is not bool:
        raise ValueError('Invalid feature membership scope')
    revision = sha256(json.dumps([colors, expected, payloads, snapshot.get('feature_memberships', False)], separators=(',', ':')).encode()).hexdigest()
    manifest = {'generation': generation, 'revision': revision, 'expires_at': expires,
                'colors': colors, 'cards': expected}
    if snapshot.get('feature_memberships'):
        manifest['feature_memberships'] = True
    keys = [_MANIFEST, _scout_key(generation, revision),
            *(_price_key(generation, i, revision) for i in range(PRICE_SHARDS))]
    if evidence:
        manifest['squad_evidence'] = True
        keys.append(_evidence_key(generation, revision))
    written = _cache.run_script(_PUBLISH, keys, expires, generation, json.dumps(manifest),
                                *payloads)
    if written == 1:
        _active_manifest.cache_clear()
    return written == 1 if written is not None else None


@lru_cache(maxsize=1)
def _active_manifest(cache, window: int) -> dict | None:
    return cache.get_json(_MANIFEST)


def manifest() -> dict | None:
    if not _cache.redis_enabled:
        return None
    # Card-by-card price checks share this pointer without extending the published snapshot's lifetime.
    active = _active_manifest(_cache, int(time() // 30))
    return active if isinstance(active, dict) and active['expires_at'] - time() >= 15 else None


@lru_cache(maxsize=2)
def _rows(generation: int, revision: str | None = None) -> list:
    packed = _cache.get_json(_scout_key(generation, revision))
    if not isinstance(packed, str):
        raise CatalogUnavailable
    return _unpack(packed, _MAX_SCOUT_BYTES)


def indexed_cards(card_ids: set[int]) -> list:
    if not card_ids or not (catalog := lineup_catalog()):
        return []
    _, rows = catalog
    return [row for row in rows if row[0] in card_ids]


def lineup_catalog() -> tuple[dict, list] | None:
    if not (active := manifest()):
        return None
    try:
        rows = _rows(*catalog_version(active))
    except (CatalogUnavailable, ValueError, zlib.error):
        return None
    return (active, rows) if len(rows) == active['cards'] else None


def lineup_evidence(active: dict) -> dict:
    from app.services.squad_evidence import current_evidence

    return current_evidence(_cache.get_json(_evidence_key(*catalog_version(active)))) if active.get('squad_evidence') else {}


def prepared_pages(active: dict, colors: list[int], grade: int, queries: tuple) -> dict | None:
    from app.services.player_datacenter import _attack_card_key

    if grade not in (8, 9, 10, 11) or not set(colors).issubset(active['colors']):
        return None
    generation = active['generation']
    try:
        with measure('full_market_read'):
            rows = _rows(*catalog_version(active))
    except (CatalogUnavailable, ValueError, zlib.error):
        return None
    if len(rows) != active['cards']:
        return None
    groups = {positions: set() for positions, _ in queries}
    pages = {(color, positions, trait): [] for color in colors for positions, trait in queries}
    for positions, trait in queries:
        groups[positions].add(trait)
    wanted_colors = set(colors)
    boost = GRADE_OVR[grade] - GRADE_OVR[8]
    for sp_id, name, season, salary, feet, positions, prices, memberships, traits, checked_at in rows:
        matches = wanted_colors.intersection(memberships)
        if not matches:
            continue
        available = set(traits)
        for roles, filters in groups.items():
            stats = {role: positions[role] + boost for role in roles if role in positions}
            if not stats:
                continue
            card = {'sp_id': sp_id, 'name': name, 'season_code': season, 'salary': salary, 'feet': feet,
                    'positions': stats, 'grade_prices': prices, 'bp': prices.get(str(grade))}
            for trait in available.intersection(filters) | (filters & {None}):
                for color in matches:
                    pages[color, roles, trait].append(card)
    return {_attack_card_key(color, grade, positions, trait): {
                'cards': cards, 'limit_reached': False, 'price_checked_at': generation}
            for (color, positions, trait), cards in pages.items()}


@lru_cache(maxsize=8)
def _price_rows(generation: int, shard: int, revision: str | None = None) -> dict:
    packed = _cache.get_json(_price_key(generation, shard, revision))
    if not isinstance(packed, str):
        raise CatalogUnavailable
    return _unpack(packed, _MAX_PRICE_BYTES)


def card_quote(sp_id: int, grade: int) -> dict | None:
    from datetime import datetime, timezone

    if str(grade) not in PRICE_LEVELS or not (active := manifest()):
        return None
    try:
        row = _price_rows(active['generation'], sp_id % PRICE_SHARDS, active.get('revision')).get(str(sp_id))
    except (CatalogUnavailable, ValueError, zlib.error):
        return None
    if row is None:
        return None
    bp = row[grade - 7]
    return {'bp': str(bp) if bp else None,
            'checked_at': datetime.fromtimestamp(row[0], timezone.utc).isoformat() if bp else None}
