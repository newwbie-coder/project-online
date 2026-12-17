from __future__ import annotations

import hashlib
import hmac


def verify_woocommerce_signature(body: bytes, signature: str | None, secret: str) -> bool:
    """Verify X-WC-Webhook-Signature (base64 HMAC-SHA256)."""
    if not secret:
        return False
    if not signature:
        return False
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).digest()
    import base64

    expected = base64.b64encode(digest).decode("utf-8")
    return hmac.compare_digest(expected, signature.strip())
