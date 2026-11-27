"""Publish official shop sources to the configured Redis cache."""

import json
import os
from pathlib import Path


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
    print(json.dumps(refresh_shop_sources(CacheClient(), local_path=local_path), ensure_ascii=False))
