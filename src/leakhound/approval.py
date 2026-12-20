"""Signed, expiring one-click approval links (HMAC-SHA256)."""

from __future__ import annotations

import hashlib
import hmac
import time
from urllib.parse import urlencode


def sign(secret: str, finding_id: str, expires: int) -> str:
    msg = f"{finding_id}.{expires}".encode()
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


def make_link(base_url: str, secret: str, finding_id: str, ttl_hours: int = 72, now: float | None = None) -> str:
    expires = int((now or time.time()) + ttl_hours * 3600)
    query = urlencode({"f": finding_id, "exp": expires, "sig": sign(secret, finding_id, expires)})
    return f"{base_url.rstrip('/')}/approve?{query}"


def verify(secret: str, finding_id: str, expires: str | int, sig: str, now: float | None = None) -> tuple[bool, str]:
    try:
        expires = int(expires)
    except (TypeError, ValueError):
        return False, "bad expiry"
    if (now or time.time()) > expires:
        return False, "link expired"
    if not hmac.compare_digest(sign(secret, finding_id, expires), sig or ""):
        return False, "bad signature"
    return True, "ok"
