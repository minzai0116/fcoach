"""Keep a requested historical roster separate from a card's class label."""

import re

from app.services.scout_card_compare import _find_ids
from app.services.scout_notices import normalized


REAL_2017 = {'GK': '케일러 나바스', 'RB': '다니 카르바할', 'RCB': '라파엘 바란',
             'LCB': '세르히오 라모스', 'LB': '마르셀루', 'CM': '카세미루',
             'RCM': '루카 모드리치', 'LCM': '토니 크로스', 'RW': '가레스 베일',
             'ST': '카림 벤제마', 'LW': '크리스티아누 호날두'}
_REAL_IDENTITIES = {'케일러 나바스': 193041, '다니 카르바할': 204963, '라파엘 바란': 201535, '마르셀루': 176676}


def historical_roster(message):
    text = normalized(message)
    return REAL_2017 if '레알' in text and re.search(r'(?:2016|16)(?:2017|17)시즌|201617|2017시즌|17시즌', text) else None


def historical_pins(roster, catalog):
    pins, missing = [], []
    for slot, name in roster.items():
        ids = set(pid % 1_000_000 for pid in _find_ids(name, catalog))
        if _REAL_IDENTITIES.get(name) in ids:
            ids = {_REAL_IDENTITIES[name]}
        if len(ids) != 1:
            missing.append(name)
            continue
        pins.append({'name': name, 'player': next(iter(ids)), 'sp_id': None, 'grade': None, 'classes': [], 'slot': slot})
    return pins, missing
