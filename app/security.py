"""Webhook signature check.

The CRM signs each request body with a shared secret (HMAC-SHA256) and sends
it in the `X-Signature: sha256=<hex>` header. We recompute it and compare,
so random people on the internet can't post fake messages to our endpoint.
"""

import hashlib
import hmac


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def is_valid_signature(secret: str, body: bytes, header_value: str | None) -> bool:
    if not header_value:
        return False
    # compare_digest takes the same time whether or not the strings match (prevents timing attacks).
    return hmac.compare_digest(sign(secret, body), header_value)
