"""
Audit trail helper for VyaparSetu (Part 5).
Saves immutable ActivityLog entries while scrubbing any sensitive fields
like passwords, PAN numbers, Aadhaar numbers, or API secrets.
"""
import json


SENSITIVE_TOKENS = (
    "password",
    "pass",
    "pan",
    "aadhaar",
    "aadhar",
    "secret",
    "token",
    "api_key",
    "key_secret",
    "merchant_key",
)


def _sanitize_value(value):
    """Remove or redact sensitive values before saving them to ActivityLog."""
    if value is None or value == "":
        return ""

    if isinstance(value, dict):
        cleaned = {}
        for k, v in value.items():
            key_lower = str(k).lower()
            if any(tok in key_lower for tok in SENSITIVE_TOKENS):
                cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = _sanitize_value(v)
        return json.dumps(cleaned, ensure_ascii=False, default=str)

    if isinstance(value, (list, tuple)):
        return json.dumps([_sanitize_value(item) for item in value], ensure_ascii=False, default=str)

    text = str(value)
    return text[:1000]


def get_request_ip(request):
    """Extract client IP address safely from a Django HTTP request."""
    if not request:
        return ""
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return str(request.META.get("REMOTE_ADDR", ""))[:64]


def record_activity(
    store,
    user,
    action,
    entity_type,
    entity_id="",
    old_value=None,
    new_value=None,
    request=None,
    username_snapshot="",
):
    """Write a safe, immutable ActivityLog row. Never raises on logging error."""
    from inventory.models import ActivityLog

    try:
        resolved_user = user if (user and getattr(user, "is_authenticated", False)) else None
        uname = username_snapshot or (resolved_user.username if resolved_user else "")
        ActivityLog.objects.create(
            store=store,
            user=resolved_user,
            username_snapshot=str(uname)[:150],
            action=str(action).upper()[:60],
            entity_type=str(entity_type)[:50],
            entity_id=str(entity_id or "")[:64],
            old_value=_sanitize_value(old_value),
            new_value=_sanitize_value(new_value),
            ip_address=get_request_ip(request),
        )
    except Exception:
        # Audit logging must never crash a live POS or inventory transaction
        pass
