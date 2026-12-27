import hashlib
import hmac
import os
from functools import lru_cache


def secret():
    key = os.environ.get("HMAC_KEY", "").encode()
    if len(key) < 32:
        raise ValueError("Configure a strong HMAC_KEY of at least 32 bytes")
    return key


@lru_cache(maxsize=32768)
def token(key, domain, value):
    return hmac.new(key, domain.encode() + b"\0" + value.encode(), hashlib.sha256).hexdigest()


def release(count):
    return {"suppressed": True} if count < 10 else {"suppressed": False, "patients": count}
