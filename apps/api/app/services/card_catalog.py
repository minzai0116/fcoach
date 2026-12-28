"""Published grade-one card details and verified enhancement bonuses."""

from datetime import datetime, timedelta
import json
from time import time
from zoneinfo import ZoneInfo

from app.services.cache import CacheClient
from app.services.attack_timing import measure


GRADE_OVR = dict(enumerate((0, 1, 2, 4, 6, 8, 11, 15, 17, 19, 21, 24, 27), 1))
_ENHANCEMENT_COLORS = ((3, 10003), (5, 10002), (8, 10001), (11, 10004))
_KEY = 'scout-card-catalog:v1:'
_KST = ZoneInfo('Asia/Seoul')
MAX_CARDS = 128
MAX_PUBLICATION_BYTES = 512 * 1024
_cache = CacheClient()

_PUBLISH = """
local now = tonumber(redis.call('TIME')[1])
local count = 0
for i, key in ipairs(KEYS) do
    local ttl = tonumber(ARGV[3*i-1]) - now
    if ttl > 0 then
        local prior = redis.call('GET', key)
        if not prior or cjson.decode(prior).checked_at <= tonumber(ARGV[3*i-2]) then
            redis.call('SET', key, ARGV[3*i], 'EX', ttl)
        end
        count = count + 1
    end
end
return count
"""


def catalog_expires_at(checked_at: int) -> int:
    # Refresh records across the weekly maintenance window.
    checked = datetime.fromtimestamp(checked_at, _KST)
    days = (3 - checked.weekday()) % 7 or 7
    return int((checked + timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())


def valid_base_ability(ability: object) -> bool:
    if not isinstance(ability, dict) or not isinstance(ability.get('name'), str) or not ability['name']:
        return False
    if not all(type(ability.get(key)) is int for key in ('overall', 'salary')):
        return False
    for key in ('attributes', 'positions'):
        values = ability.get(key)
        if (not isinstance(values, dict) or (key == 'attributes' and not values)
                or not all(type(value) is int for value in values.values())):
            return False
    if not isinstance(ability.get('profile'), dict) or not isinstance(ability.get('season_code'), str):
        return False
    summary = ability.get('summary')
    if not isinstance(summary, list) or not all(isinstance(row, dict) and isinstance(row.get('label'), str)
                                                 and type(row.get('value')) is int for row in summary):
        return False
    colors = ability.get('color_ids')
    if not isinstance(colors, list) or not all(type(color) is int for color in colors):
        return False
    return all(isinstance(ability.get(key), list)
               and all(isinstance(row, dict) and type(row.get('code')) is int and isinstance(row.get('label'), str)
                       for row in ability[key]) for key in ('gold_traits', 'intrinsic_traits'))


def publish_cards(cards: object) -> int | None:
    if not isinstance(cards, list) or not 1 <= len(cards) <= MAX_CARDS:
        raise ValueError('Invalid card catalog batch')
    now = int(time())
    keys, arguments = [], []
    for card in cards:
        if not isinstance(card, dict):
            raise ValueError('Invalid card catalog record')
        sp_id, checked_at, ability = (card.get(key) for key in ('sp_id', 'checked_at', 'ability'))
        if (type(sp_id) is not int or not 100_000_000 <= sp_id < 1_000_000_000
                or type(checked_at) is not int or not now - 7 * 86400 <= checked_at <= now + 60
                or not valid_base_ability(ability)):
            raise ValueError('Invalid card catalog record')
        keys.append(f'{_KEY}{sp_id}')
        arguments.extend((checked_at, catalog_expires_at(checked_at), json.dumps({'checked_at': checked_at, 'ability': ability})))
    if len(set(keys)) != len(keys):
        raise ValueError('Duplicate card catalog record')
    result = _cache.run_script(_PUBLISH, keys, *arguments)
    if result is not None:
        _cache.invalidate_json(*keys)
    return result


def enhanced_ability(base: dict, grade: int) -> dict:
    if grade == 1:
        return base
    boost = GRADE_OVR[grade]
    return {**base, 'overall': base['overall'] + boost,
            'attributes': {key: value + boost for key, value in base['attributes'].items()},
            'positions': {key: value + boost for key, value in base['positions'].items()},
            'summary': [{**row, 'value': row['value'] + boost} for row in base['summary']],
            'color_ids': sorted(set(base['color_ids']) | {color for minimum, color in _ENHANCEMENT_COLORS if grade >= minimum})}


def _published_field(card_ids: set[int], field: str, field_type: type) -> dict:
    keys = {f'{_KEY}{card}': card for card in card_ids}
    abilities = {keys[key]: row.get('ability') for key, row in _cache.get_many_json(list(keys), local_ttl_sec=60).items()
                 if isinstance(row, dict) and type(row.get('checked_at')) is int and catalog_expires_at(row['checked_at']) > time()}
    return {card: value for card, ability in abilities.items()
            if isinstance(ability, dict) and isinstance(value := ability.get(field), field_type)}


def published_attributes(card_ids: set[int]) -> dict[int, dict]:
    return _published_field(card_ids, 'attributes', dict)


def published_gold_traits(card_ids: set[int]) -> dict[int, list[dict]]:
    return _published_field(card_ids, 'gold_traits', list)


def published_ability(sp_id: int, grade: int) -> dict | None:
    if grade not in GRADE_OVR or not _cache.redis_enabled:
        return None
    with measure('card_catalog_read'):
        cached = _cache.get_json(f'{_KEY}{sp_id}', local_ttl_sec=60)
    if cached is None or catalog_expires_at(cached['checked_at']) <= time():
        return None
    return enhanced_ability(cached['ability'], grade)
