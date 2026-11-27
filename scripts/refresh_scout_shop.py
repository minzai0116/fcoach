"""Publish official shop sources to the configured Redis cache."""

import json
import os
from pathlib import Path

import requests


if __name__ == '__main__':
    # Initialize the upstream request caches locally before connecting the publisher.
    from app.services.cache import CacheClient
    from app.services.scout_shop import refresh_shop_sources

    config = Path.home() / '.config/fcoach-preview'
    target_file = os.getenv('HABIT_LAB_SHOP_PUBLISH_REDIS_FILE')
    target_namespace = os.getenv('HABIT_LAB_SHOP_PUBLISH_NAMESPACE')
    if bool(target_file) != bool(target_namespace):
        raise SystemExit('Set the Redis credential file and target namespace together.')
    os.environ['REDIS_URL'] = (Path(target_file) if target_file else config / 'shop-redis-url').read_text().strip()
    os.environ['HABIT_LAB_CACHE_NAMESPACE'] = target_namespace or 'fcoach-nov27-scout'
    local_path = None if target_file else config / 'shop-snapshot'
    publish_url = os.getenv('HABIT_LAB_SHOP_PRODUCTION_PUBLISH_URL')
    publish_key_file = os.getenv('HABIT_LAB_SHOP_PRODUCTION_PUBLISH_KEY_FILE')
    if bool(publish_url) != bool(publish_key_file):
        raise SystemExit('Set the production publish URL and key file together.')

    def publish(encoded: str) -> None:
        key = Path(publish_key_file).read_text().strip()
        response = requests.post(publish_url, data=encoded,
                                 headers={'Authorization': f'Bearer {key}', 'Content-Type': 'text/plain'},
                                 timeout=(3, 8), allow_redirects=False)
        if response.status_code != 204:
            raise SystemExit(f'Production shop publication failed ({response.status_code}).')

    stats = refresh_shop_sources(CacheClient(), local_path=local_path,
                                 publish_production=publish if publish_url else None)
    print(json.dumps({**stats, 'production_published': bool(publish_url)}, ensure_ascii=False))
