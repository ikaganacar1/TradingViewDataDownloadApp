import redis
import json
from functools import wraps
from typing import Callable
import hashlib

class CacheManager:
    def __init__(self, redis_url: str):
        try:
            self.redis = redis.from_url(redis_url, decode_responses=True)
            self._connected = True
        except Exception:
            self.redis = None
            self._connected = False

    def is_connected(self) -> bool:
        if not self._connected or not self.redis:
            return False
        try:
            self.redis.ping()
            return True
        except Exception:
            return False

    def get(self, key: str):
        if not self.is_connected():
            return None
        try:
            return self.redis.get(key)
        except Exception:
            return None

    def setex(self, key: str, ttl: int, value: str):
        if not self.is_connected():
            return
        try:
            self.redis.setex(key, ttl, value)
        except Exception:
            pass

    def cache(self, ttl: int = 300):
        def decorator(func: Callable):
            @wraps(func)
            async def wrapper(*args, **kwargs):
                if not self.is_connected():
                    return await func(*args, **kwargs)

                # Create cache key from function name and arguments
                key_data = f"{func.__name__}:{str(args)}:{str(kwargs)}"
                cache_key = hashlib.md5(key_data.encode()).hexdigest()

                # Try cache
                cached = self.get(cache_key)
                if cached:
                    return json.loads(cached)

                # Call function
                result = await func(*args, **kwargs)

                # Store in cache
                self.setex(cache_key, ttl, json.dumps(result))
                return result
            return wrapper
        return decorator
