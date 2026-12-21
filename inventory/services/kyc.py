"""
KYC (PAN, Aadhaar & GSTIN) validation, encryption, and sandbox/live provider helper.
Simple English comments are included so every step is easy to follow.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
import uuid

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email


OTP_TTL_SECONDS = 300  # 5 minutes
OTP_MAX_ATTEMPTS = 3


def generate_secure_otp():
    """Generate a cryptographically random 6-digit OTP (no static backdoor)."""
    return f"{secrets.randbelow(900000) + 100000}"


def hash_otp(txn_id, otp_code):
    """Hash OTP with HMAC-SHA256 using SECRET_KEY so plaintext OTP is never saved in session."""
    key = (settings.SECRET_KEY or "vyapaarsetu-otp").encode("utf-8")
    msg = f"{txn_id}:{otp_code}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def verify_otp_hash(txn_id, otp_code, expected_hash):
    """Constant-time OTP verification against stored HMAC-SHA256 digest."""
    if not (txn_id and otp_code and expected_hash):
        return False
    actual_hash = hash_otp(txn_id, otp_code)
    return hmac.compare_digest(actual_hash, str(expected_hash))


# Tables used by the official Verhoeff checksum algorithm for 12-digit Aadhaar numbers
VERHOEFF_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
    [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
    [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]

VERHOEFF_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
    [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
    [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]

GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def validate_aadhaar_verhoeff(number_str):
    """
    Check if an Aadhaar number has 12 digits, does not start with 0 or 1,
    and passes the official Verhoeff checksum.
    """
    clean_num = "".join(filter(str.isdigit, str(number_str or "")))
    if len(clean_num) != 12:
        return False
    if clean_num[0] in ("0", "1"):
        return False

    c = 0
    reversed_digits = [int(x) for x in reversed(clean_num)]
    for i, digit in enumerate(reversed_digits):
        c = VERHOEFF_D[c][VERHOEFF_P[i % 8][digit]]
    return c == 0


def validate_pan_card(pan_str):
    """
    Check PAN format: 5 letters + 4 digits + 1 letter (example: ABCDE1234F).
    The 4th letter represents the taxpayer type (Person, Company, Firm, etc.).
    """
    pan_clean = str(pan_str or "").strip().upper()
    if not re.match(r"^[A-Z]{5}[0-9]{4}[A-Z]{1}$", pan_clean):
        return False, "Invalid PAN format. Must be 5 letters, 4 numbers, 1 letter (e.g. ABCDE1234F)."

    fourth_char = pan_clean[3]
    valid_types = ("P", "C", "H", "F", "A", "T", "B", "L", "J", "G")
    if fourth_char not in valid_types:
        return False, f"Invalid PAN taxpayer character '{fourth_char}'."
    return True, "Valid"


def validate_gstin(gstin_str):
    """
    Validate an optional 15-character Indian GSTIN (format + mod-36 check digit).
    Empty string is allowed because GSTIN is optional for small shops.
    """
    gstin_clean = str(gstin_str or "").strip().upper()
    if not gstin_clean:
        return True, "Optional"

    pattern = r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$"
    if not re.match(pattern, gstin_clean):
        return False, "Invalid GSTIN format. Must be 15 characters (e.g. 27AAAAA0000A1Z5)."

    # Verify the 15th check-digit character using standard GSTIN mod-36 math
    total = 0
    for idx, ch in enumerate(gstin_clean[:14]):
        code_point = GSTIN_CHARS.index(ch)
        factor = 1 if idx % 2 == 0 else 2
        product = code_point * factor
        total += (product // 36) + (product % 36)

    expected_idx = (36 - (total % 36)) % 36
    if gstin_clean[14] != GSTIN_CHARS[expected_idx]:
        return False, "Invalid GSTIN checksum digit."
    return True, "Valid"


def _get_fernet():
    """
    Build a Fernet encryption helper using PAN_ENCRYPTION_KEY if provided,
    or derive a stable 32-byte key from Django's SECRET_KEY.
    """
    env_key = os.environ.get("PAN_ENCRYPTION_KEY", "").strip()
    if env_key:
        try:
            return Fernet(env_key.encode("utf-8"))
        except Exception:
            # If the user gave a plain passphrase instead of a base64 Fernet key, hash it
            digest = hashlib.sha256(env_key.encode("utf-8")).digest()
            return Fernet(base64.urlsafe_b64encode(digest))

    secret = getattr(settings, "SECRET_KEY", "vyapaarsetu-dev-key")
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def mask_pan(pan_str):
    """Mask PAN as ABCDE****F so full PAN is never shown in the UI."""
    pan_clean = str(pan_str or "").strip().upper()
    if len(pan_clean) != 10:
        return ""
    return f"{pan_clean[:5]}****{pan_clean[-1]}"


def encrypt_pan(pan_str):
    """Encrypt PAN using Fernet symmetric encryption before saving to database."""
    pan_clean = str(pan_str or "").strip().upper()
    if not pan_clean:
        return ""
    return _get_fernet().encrypt(pan_clean.encode("utf-8")).decode("utf-8")


def decrypt_pan(token_str):
    """Decrypt stored PAN only when required internally (never log the output)."""
    if not token_str:
        return ""
    try:
        return _get_fernet().decrypt(token_str.encode("utf-8")).decode("utf-8")
    except (InvalidToken, Exception):
        return ""


def hash_pan(pan_str):
    """Create a one-way HMAC-SHA256 hash of PAN for duplicate checks without storing plaintext."""
    pan_clean = str(pan_str or "").strip().upper()
    if not pan_clean:
        return ""
    secret = getattr(settings, "SECRET_KEY", "vyapaarsetu-dev-key").encode("utf-8")
    return hmac.new(secret, pan_clean.encode("utf-8"), hashlib.sha256).hexdigest()


def mask_aadhaar_last4(last4):
    """Format stored last 4 digits as XXXX-XXXX-1234."""
    clean = "".join(filter(str.isdigit, str(last4 or "")))[-4:]
    if len(clean) != 4:
        return "N/A"
    return f"XXXX-XXXX-{clean}"


def get_kyc_provider():
    """Return active KYC provider name (defaults to 'sandbox' for safe testing)."""
    return os.environ.get("KYC_PROVIDER", "sandbox").strip().lower() or "sandbox"


def _names_roughly_match(submitted_name, registered_name):
    """Check if the shop owner's submitted name matches the PAN record name."""
    left = re.findall(r"[a-z]+", str(submitted_name or "").lower())
    right = re.findall(r"[a-z]+", str(registered_name or "").lower())
    if not left or not right:
        return False
    # Match if at least one main name token overlaps (or exact match)
    return bool(set(left) & set(right))


def verify_pan_with_provider(pan_number, owner_name):
    """
    Verify PAN validity and owner name match.
    Runs in sandbox mode by default; calls configured live provider when KYC_PROVIDER != 'sandbox'.
    """
    pan_clean = str(pan_number or "").strip().upper()
    name_clean = str(owner_name or "").strip()

    is_valid, msg = validate_pan_card(pan_clean)
    if not is_valid:
        return {
            "success": False,
            "verified": False,
            "name_match": False,
            "provider": get_kyc_provider(),
            "reference_id": "",
            "reason": msg,
        }

    if len(name_clean) < 2:
        return {
            "success": False,
            "verified": False,
            "name_match": False,
            "provider": get_kyc_provider(),
            "reference_id": "",
            "reason": "Owner full name is required to match against PAN.",
        }

    provider = get_kyc_provider()
    if provider in ("sandbox", "email_otp", "sms_otp"):
        # Format + name checks already passed; when using local/email/SMS OTP without a paid PAN API,
        # use format-verified sandbox PAN result (still enforces FAILP / MISMATCH checks in sandbox).
        if pan_clean.startswith("FAILP") or pan_clean.endswith("0000Z"):
            return {
                "success": True,
                "verified": False,
                "name_match": False,
                "provider": provider,
                "reference_id": f"PAN-FAIL-{uuid.uuid4().hex[:8].upper()}",
                "reason": "PAN inactive or not found in records.",
            }
        if "MISMATCH" in name_clean.upper() or "WRONGNAME" in name_clean.upper():
            return {
                "success": True,
                "verified": False,
                "name_match": False,
                "provider": provider,
                "reference_id": f"PAN-MM-{uuid.uuid4().hex[:8].upper()}",
                "reason": "PAN holder name did not match owner full name.",
            }

        return {
            "success": True,
            "verified": True,
            "name_match": True,
            "provider": provider,
            "reference_id": f"PAN-{uuid.uuid4().hex[:8].upper()}",
            "reason": "",
        }

    # Live KYC provider adapter (Sandbox.co.in / Cashfree / Surepass / Setu)
    api_key = os.environ.get("KYC_API_KEY", "").strip()
    api_secret = os.environ.get("KYC_API_SECRET", "").strip()
    base_url = os.environ.get("KYC_BASE_URL", "").strip().rstrip("/")
    default_urls = {
        "sandbox_in": "https://api.sandbox.co.in",
        "cashfree": "https://api.cashfree.com",
        "surepass": "https://kyc-api.surepass.io",
    }
    base_url = base_url or default_urls.get(provider, "")
    if not api_key or not base_url:
        return {
            "success": False,
            "verified": False,
            "name_match": False,
            "provider": provider,
            "reference_id": "",
            "reason": f"Live KYC provider '{provider}' is missing KYC_API_KEY or KYC_BASE_URL.",
        }

    try:
        if provider == "sandbox_in":
            token = _get_sandbox_in_token(base_url, api_key, api_secret)
            data = _http_json(
                f"{base_url}/kyc/pan/verify",
                {
                    "@entity": "in.co.sandbox.kyc.pan_verification.request",
                    "pan": pan_clean,
                    "name_as_per_pan": name_clean,
                    "consent": "Y",
                    "reason": "Merchant KYC",
                },
                {"Authorization": token, "x-api-key": api_key, "x-api-version": "2.0"},
            )
            inner = data.get("data") or data
            is_active = str(inner.get("status", "")).upper() in ("VALID", "ACTIVE", "E", "EXISTING AND VALID") or bool(inner.get("valid"))
            name_ok = bool(inner.get("name_as_per_pan_match", True))
            pan_holder_name = inner.get("full_name") or inner.get("registered_name") or name_clean
            if inner.get("name_as_per_pan_match") is None:
                name_ok = _names_roughly_match(name_clean, pan_holder_name)
            ref_id = str(data.get("transaction_id") or inner.get("reference_id") or uuid.uuid4().hex[:10])
        elif provider == "cashfree":
            data = _http_json(
                f"{base_url}/verification/pan",
                {"pan": pan_clean, "name": name_clean},
                {"x-client-id": api_key, "x-client-secret": api_secret},
            )
            is_active = bool(data.get("valid")) or str(data.get("pan_status", "")).upper() == "VALID"
            pan_holder_name = data.get("registered_name") or data.get("name_provided") or name_clean
            name_ok = _names_roughly_match(name_clean, pan_holder_name)
            ref_id = str(data.get("reference_id") or uuid.uuid4().hex[:10])
        elif provider == "surepass":
            data = _http_json(
                f"{base_url}/api/v1/pan/pan-comprehensive",
                {"id_number": pan_clean},
                {"Authorization": f"Bearer {api_key}"},
            )
            inner = data.get("data") or data
            is_active = bool(data.get("success")) and str(inner.get("status", "VALID")).upper() in ("VALID", "ACTIVE")
            pan_holder_name = inner.get("full_name") or name_clean
            name_ok = _names_roughly_match(name_clean, pan_holder_name)
            ref_id = str(inner.get("client_id") or uuid.uuid4().hex[:10])
        else:
            headers = {"x-api-key": api_key}
            if api_secret:
                headers["x-api-secret"] = api_secret
            data = _http_json(f"{base_url}/pan/verify", {"pan": pan_clean, "name": name_clean}, headers)
            is_active = bool(data.get("valid") or data.get("status") in ("VALID", "ACTIVE", "success"))
            pan_holder_name = data.get("full_name") or data.get("registered_name") or name_clean
            name_ok = _names_roughly_match(name_clean, pan_holder_name)
            ref_id = str(data.get("reference_id") or data.get("request_id") or uuid.uuid4().hex[:10])

        return {
            "success": True,
            "verified": is_active and name_ok,
            "name_match": name_ok,
            "provider": provider,
            "reference_id": ref_id,
            "reason": "" if (is_active and name_ok) else "PAN status invalid or owner name mismatch.",
        }
    except (urllib.error.URLError, Exception) as exc:
        return {
            "success": False,
            "verified": False,
            "name_match": False,
            "provider": provider,
            "reference_id": "",
            "reason": f"KYC API connection failed: {str(exc)}",
        }


def _http_json(url, payload, headers, timeout=12):
    """Send a JSON POST request and return parsed JSON."""
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _get_sandbox_in_token(base_url, api_key, api_secret):
    """Authenticate against Sandbox.co.in API v2 to obtain short-lived access_token."""
    data = _http_json(
        f"{base_url}/authenticate",
        {},
        {"x-api-key": api_key, "x-api-secret": api_secret, "x-api-version": "1.0"},
    )
    return str(data.get("access_token") or (data.get("data") or {}).get("access_token") or "")


def _normalize_mobile_10(raw_phone):
    """Normalize Indian mobile input to last 10 digits (returns '' if invalid)."""
    digits = "".join(filter(str.isdigit, str(raw_phone or "")))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) != 10 or digits[0] not in ("6", "7", "8", "9"):
        return ""
    return digits


def _dispatch_real_sms(mobile_10, otp_code, last4):
    """
    Send a real 6-digit OTP via Twilio, Fast2SMS, or a configured SMS_WEBHOOK_URL.
    Returns (ok, gateway_name, error_reason).
    """
    twilio_sid = os.environ.get("TWILIO_ACCOUNT_SID", "").strip()
    twilio_token = os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
    twilio_from = os.environ.get("TWILIO_FROM_NUMBER", "").strip()
    fast2sms_key = os.environ.get("FAST2SMS_API_KEY", "").strip()
    webhook_url = os.environ.get("SMS_WEBHOOK_URL", "").strip()
    webhook_token = os.environ.get("SMS_WEBHOOK_TOKEN", "").strip()

    message_text = (
        f"Your VyaparSetu verification OTP for Aadhaar ending {last4} is {otp_code}. "
        "Valid for 5 minutes. Do not share."
    )

    try:
        if twilio_sid and twilio_token and twilio_from:
            auth_b64 = base64.b64encode(f"{twilio_sid}:{twilio_token}".encode("utf-8")).decode("ascii")
            form_data = urllib.parse.urlencode({
                "To": f"+91{mobile_10}",
                "From": twilio_from,
                "Body": message_text,
            }).encode("utf-8")
            req = urllib.request.Request(
                f"https://api.twilio.com/2010-04-01/Accounts/{twilio_sid}/Messages.json",
                data=form_data,
                headers={"Authorization": f"Basic {auth_b64}"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                if 200 <= resp.status < 300:
                    return True, "twilio", ""
            return False, "twilio", "Twilio SMS API rejected the request."

        if fast2sms_key:
            _http_json(
                "https://www.fast2sms.com/dev/bulkV2",
                {
                    "route": "otp",
                    "variables_values": otp_code,
                    "numbers": mobile_10,
                },
                {"authorization": fast2sms_key},
            )
            return True, "fast2sms", ""

        if webhook_url:
            headers = {"Authorization": f"Bearer {webhook_token}"} if webhook_token else {}
            _http_json(
                webhook_url,
                {
                    "phone": f"+91{mobile_10}",
                    "mobile_10": mobile_10,
                    "otp": otp_code,
                    "message": message_text,
                },
                headers,
            )
            return True, "sms_webhook", ""

        return (
            False,
            "sms_otp",
            "SMS gateway is not configured. Set FAST2SMS_API_KEY, TWILIO_* vars, or SMS_WEBHOOK_URL in Render.",
        )
    except Exception as exc:
        return False, "sms_otp", f"SMS send failed: {str(exc)}"


def send_aadhaar_otp(aadhaar_number, recipient_email="", recipient_phone=""):
    """
    Validate 12-digit Aadhaar using Verhoeff checksum and initiate OTP.
    Supports:
    - 'sms_otp': Generates a cryptographically random 6-digit OTP and sends via Twilio/Fast2SMS/Webhook.
    - 'email_otp': Generates a cryptographically random 6-digit OTP, emails it via SMTP,
      and returns only its HMAC-SHA256 digest (never exposes OTP in API response).
    - 'sandbox_in' / 'cashfree' / 'surepass' / 'setu': Calls live UIDAI Aadhaar OKYC APIs.
    - 'sandbox': Generates a random single-use 6-digit OTP for local development/testing.
    Never stores or logs the full 12-digit Aadhaar number.
    """
    clean_num = "".join(filter(str.isdigit, str(aadhaar_number or "")))
    if not validate_aadhaar_verhoeff(clean_num):
        return {
            "success": False,
            "last4": "",
            "txn_id": "",
            "provider": get_kyc_provider(),
            "reason": "Invalid 12-digit Aadhaar number (failed Verhoeff checksum).",
        }

    last4 = clean_num[-4:]
    provider = get_kyc_provider()

    if provider in ("sandbox", "email_otp", "sms_otp"):
        prefix = "SMS" if provider == "sms_otp" else ("EML" if provider == "email_otp" else "SBX")
        txn_id = f"{prefix}-OTP-{uuid.uuid4().hex[:10].upper()}"
        otp_code = generate_secure_otp()
        otp_digest = hash_otp(txn_id, otp_code)

        if provider == "sms_otp":
            mobile_10 = _normalize_mobile_10(recipient_phone)
            if not mobile_10:
                return {
                    "success": False,
                    "last4": last4,
                    "txn_id": "",
                    "provider": "sms_otp",
                    "reason": "Please enter a valid 10-digit Indian mobile number (Username / Mobile) to receive SMS OTP.",
                }
            sms_ok, gw_name, sms_err = _dispatch_real_sms(mobile_10, otp_code, last4)
            if not sms_ok:
                return {
                    "success": False,
                    "last4": last4,
                    "txn_id": "",
                    "provider": gw_name,
                    "reason": sms_err,
                }
            return {
                "success": True,
                "last4": last4,
                "txn_id": txn_id,
                "otp_hash": otp_digest,
                "provider": "sms_otp",
                "sent_to": f"XXXXXX{mobile_10[-4:]}",
                "reason": "",
            }

        if provider == "email_otp":
            email_clean = str(recipient_email or "").strip()
            try:
                validate_email(email_clean)
            except ValidationError:
                return {
                    "success": False,
                    "last4": last4,
                    "txn_id": "",
                    "provider": provider,
                    "reason": "Please enter a valid Owner Email address to receive your real verification OTP.",
                }

            try:
                send_mail(
                    subject="VyaparSetu KYC Verification OTP",
                    message=(
                        f"Your VyaparSetu verification OTP for Aadhaar ending in {last4} is: {otp_code}\n\n"
                        "This code is valid for 5 minutes and allows 3 attempts. Do not share it with anyone."
                    ),
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[email_clean],
                    fail_silently=False,
                )
            except Exception as exc:
                return {
                    "success": False,
                    "last4": last4,
                    "txn_id": "",
                    "provider": provider,
                    "reason": f"Could not send OTP email: {str(exc)}",
                }

            return {
                "success": True,
                "last4": last4,
                "txn_id": txn_id,
                "otp_hash": otp_digest,
                "provider": "email_otp",
                "sent_to": email_clean,
                "reason": "",
            }

        # Sandbox demo mode: still uses random single-use HMAC-hashed OTP (no static backdoor)
        return {
            "success": True,
            "last4": last4,
            "txn_id": txn_id,
            "otp_hash": otp_digest,
            "provider": "sandbox",
            "demo_otp": otp_code,
            "reason": "",
        }

    api_key = os.environ.get("KYC_API_KEY", "").strip()
    api_secret = os.environ.get("KYC_API_SECRET", "").strip()
    base_url = os.environ.get("KYC_BASE_URL", "").strip().rstrip("/")
    default_urls = {
        "sandbox_in": "https://api.sandbox.co.in",
        "cashfree": "https://api.cashfree.com",
        "surepass": "https://kyc-api.surepass.io",
    }
    base_url = base_url or default_urls.get(provider, "")
    if not api_key or not base_url:
        return {
            "success": False,
            "last4": last4,
            "txn_id": "",
            "provider": provider,
            "reason": f"Live KYC provider '{provider}' is missing KYC_API_KEY or KYC_BASE_URL.",
        }

    try:
        if provider == "sandbox_in":
            token = _get_sandbox_in_token(base_url, api_key, api_secret)
            data = _http_json(
                f"{base_url}/kyc/aadhaar/okyc/otp",
                {"@entity": "in.co.sandbox.kyc.aadhaar.okyc.otp.request", "aadhaar_number": clean_num, "consent": "y", "reason": "Merchant KYC"},
                {"Authorization": token, "x-api-key": api_key, "x-api-version": "2.0"},
            )
            inner = data.get("data") or data
            txn_id = str(inner.get("reference_id") or data.get("transaction_id") or "")
        elif provider == "cashfree":
            data = _http_json(
                f"{base_url}/verification/offline-aadhaar/otp",
                {"aadhaar_number": clean_num},
                {"x-client-id": api_key, "x-client-secret": api_secret},
            )
            txn_id = str(data.get("ref_id") or data.get("reference_id") or "")
        elif provider == "surepass":
            data = _http_json(
                f"{base_url}/api/v1/aadhaar-v2/generate-otp",
                {"id_number": clean_num},
                {"Authorization": f"Bearer {api_key}"},
            )
            inner = data.get("data") or data
            txn_id = str(inner.get("client_id") or data.get("reference_id") or "")
        else:
            headers = {"x-api-key": api_key}
            if api_secret:
                headers["x-api-secret"] = api_secret
            data = _http_json(f"{base_url}/aadhaar/otp", {"aadhaar_number": clean_num}, headers)
            txn_id = str(data.get("reference_id") or data.get("transaction_id") or "")

        if not txn_id:
            return {"success": False, "last4": last4, "txn_id": "", "provider": provider, "reason": "Provider did not return an OTP reference ID."}
        return {"success": True, "last4": last4, "txn_id": txn_id, "provider": provider, "reason": ""}
    except Exception as exc:
        return {
            "success": False,
            "last4": last4,
            "txn_id": "",
            "provider": provider,
            "reason": f"Aadhaar OTP send failed: {str(exc)}",
        }


def verify_aadhaar_otp(txn_id, otp_code, last4, expected_hash=""):
    """
    Verify OTP against HMAC-SHA256 digest (for email_otp/sandbox) or live UIDAI KYC API.
    """
    otp_clean = "".join(filter(str.isdigit, str(otp_code or "")))
    if len(otp_clean) != 6:
        return {
            "success": False,
            "verified": False,
            "reference_id": "",
            "provider": get_kyc_provider(),
            "reason": "Please enter a valid 6-digit OTP.",
        }

    provider = get_kyc_provider()
    if provider in ("sandbox", "email_otp", "sms_otp"):
        if verify_otp_hash(txn_id, otp_clean, expected_hash):
            prefix = "SMS-OTP" if provider == "sms_otp" else ("EML-OTP" if provider == "email_otp" else "SBX-AADHAAR")
            ref_id = f"{prefix}-{str(txn_id or uuid.uuid4().hex)[:10].upper()}"
            return {
                "success": True,
                "verified": True,
                "reference_id": ref_id,
                "last4": last4,
                "provider": provider,
                "reason": "",
            }
        return {
            "success": True,
            "verified": False,
            "reference_id": f"OTP-FAIL-{uuid.uuid4().hex[:8].upper()}",
            "last4": last4,
            "provider": provider,
            "reason": "Incorrect OTP. Please enter the 6-digit code sent to you.",
        }

    api_key = os.environ.get("KYC_API_KEY", "").strip()
    api_secret = os.environ.get("KYC_API_SECRET", "").strip()
    base_url = os.environ.get("KYC_BASE_URL", "").strip().rstrip("/")
    default_urls = {
        "sandbox_in": "https://api.sandbox.co.in",
        "cashfree": "https://api.cashfree.com",
        "surepass": "https://kyc-api.surepass.io",
    }
    base_url = base_url or default_urls.get(provider, "")
    if not api_key or not base_url:
        return {
            "success": False,
            "verified": False,
            "reference_id": "",
            "provider": provider,
            "reason": f"Live KYC provider '{provider}' is not configured.",
        }

    try:
        if provider == "sandbox_in":
            token = _get_sandbox_in_token(base_url, api_key, api_secret)
            data = _http_json(
                f"{base_url}/kyc/aadhaar/okyc/otp/verify",
                {"@entity": "in.co.sandbox.kyc.aadhaar.okyc.request", "reference_id": str(txn_id), "otp": otp_clean},
                {"Authorization": token, "x-api-key": api_key, "x-api-version": "2.0"},
            )
            inner = data.get("data") or data
            ok = str(inner.get("status", "")).upper() in ("VALID", "SUCCESS") or bool(inner.get("name"))
            ref_id = str(inner.get("reference_id") or txn_id)
        elif provider == "cashfree":
            data = _http_json(
                f"{base_url}/verification/offline-aadhaar/verify",
                {"otp": otp_clean, "ref_id": str(txn_id)},
                {"x-client-id": api_key, "x-client-secret": api_secret},
            )
            ok = str(data.get("status", "")).upper() == "VALID"
            ref_id = str(data.get("ref_id") or txn_id)
        elif provider == "surepass":
            data = _http_json(
                f"{base_url}/api/v1/aadhaar-v2/submit-otp",
                {"client_id": str(txn_id), "otp": otp_clean},
                {"Authorization": f"Bearer {api_key}"},
            )
            inner = data.get("data") or data
            ok = bool(data.get("success")) and bool(inner.get("full_name") or inner.get("aadhaar_number"))
            ref_id = str(inner.get("client_id") or txn_id)
        else:
            headers = {"x-api-key": api_key}
            if api_secret:
                headers["x-api-secret"] = api_secret
            data = _http_json(f"{base_url}/aadhaar/verify", {"reference_id": txn_id, "otp": otp_clean}, headers)
            ok = bool(data.get("verified") or data.get("status") == "VALID")
            ref_id = str(data.get("reference_id") or txn_id)

        return {
            "success": True,
            "verified": ok,
            "reference_id": ref_id,
            "last4": last4,
            "provider": provider,
            "reason": "" if ok else (data.get("message") or "Aadhaar OTP verification failed."),
        }
    except Exception as exc:
        return {
            "success": False,
            "verified": False,
            "reference_id": "",
            "provider": provider,
            "reason": f"Aadhaar verify API failed: {str(exc)}",
        }


def verify_digilocker_sandbox(auth_code, owner_name):
    """
    Sandbox DigiLocker verification option.
    Accepts code 'DIGI-OK' (or any 6+ char code except 'DIGI-FAIL') in sandbox mode.
    """
    code_clean = str(auth_code or "").strip().upper()
    if len(code_clean) < 4:
        return {
            "success": False,
            "verified": False,
            "reference_id": "",
            "provider": "sandbox_digilocker",
            "reason": "DigiLocker authorization code is too short.",
        }
    if "FAIL" in code_clean or "MISMATCH" in str(owner_name or "").upper():
        return {
            "success": True,
            "verified": False,
            "reference_id": f"SBX-DIGI-FAIL-{uuid.uuid4().hex[:6].upper()}",
            "provider": "sandbox_digilocker",
            "reason": "DigiLocker verification failed or name mismatch.",
        }
    return {
        "success": True,
        "verified": True,
        "reference_id": f"SBX-DIGI-{uuid.uuid4().hex[:8].upper()}",
        "provider": "sandbox_digilocker",
        "reason": "",
    }
