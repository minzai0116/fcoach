from threading import Lock
from time import monotonic
from typing import Callable

import requests

from app.services.analysis_constants import SEASON_META_URL, SPPOSITION_META_URL
from app.services.analysis_utils import to_int


def position_names(payload: list) -> dict[int, str]:
    result = {}
    for row in payload:
        if not isinstance(row, dict):
            continue
        position = to_int(row.get('spposition'))
        name = str(row.get('desc', '')).strip()
        if position is not None and name:
            result[position] = name
    return result


def season_metadata(payload: list) -> dict[int, dict[str, str]]:
    result = {}
    for row in payload:
        if not isinstance(row, dict):
            continue
        season = to_int(row.get('seasonId'))
        if season is not None:
            result[season] = {'name': str(row.get('className', '')).strip() or f'시즌 {season}',
                              'image': str(row.get('seasonImg', '')).strip()}
    return result


class MetadataCatalog:
    def __init__(self, url: str, parse: Callable, *, clock: Callable = monotonic):
        self._url, self._parse, self._clock = url, parse, clock
        self._data = {}
        self._refresh_at = 0.0
        self._lock = Lock()

    def get(self) -> dict:
        with self._lock:
            now = self._clock()
            if now < self._refresh_at:
                return self._data
            try:
                response = requests.get(self._url, timeout=5)
                response.raise_for_status()
                payload = response.json()
                data = self._parse(payload) if isinstance(payload, list) else {}
            except (requests.RequestException, ValueError):
                data = {}
            if data:
                self._data = data
            # 실패·빈 응답에서는 마지막 정상 자료를 유지하고 짧은 간격으로 재시도한다.
            self._refresh_at = now + (3600 if data else 60)
            return self._data


_POSITIONS = MetadataCatalog(SPPOSITION_META_URL, position_names)
_SEASONS = MetadataCatalog(SEASON_META_URL, season_metadata)


def position_name_map() -> dict[int, str]:
    return _POSITIONS.get()


def season_meta_map() -> dict[int, dict[str, str]]:
    return _SEASONS.get()
