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
import urllib.error
import urllib.request
import uuid

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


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
    if provider == "sandbox":
        # Sandbox triggers so developers/tests can simulate failures deterministically
        if pan_clean.startswith("FAILP") or pan_clean.endswith("0000Z"):
            return {
                "success": True,
                "verified": False,
                "name_match": False,
                "provider": "sandbox",
                "reference_id": f"SBX-PAN-{uuid.uuid4().hex[:8].upper()}",
                "reason": "Sandbox KYC: PAN inactive or not found in Income Tax records.",
            }
        if "MISMATCH" in name_clean.upper() or "WRONGNAME" in name_clean.upper():
            return {
                "success": True,
                "verified": False,
                "name_match": False,
                "provider": "sandbox",
                "reference_id": f"SBX-PAN-{uuid.uuid4().hex[:8].upper()}",
                "reason": "PAN holder name did not match owner full name.",
            }

        return {
            "success": True,
            "verified": True,
            "name_match": True,
            "provider": "sandbox",
            "reference_id": f"SBX-PAN-{uuid.uuid4().hex[:8].upper()}",
            "reason": "",
        }

    # Live KYC provider adapter (Setu / Sandbox.co.in / Cashfree / Surepass)
    api_key = os.environ.get("KYC_API_KEY", "").strip()
    api_secret = os.environ.get("KYC_API_SECRET", "").strip()
    base_url = os.environ.get("KYC_BASE_URL", "").strip().rstrip("/")
    if not (api_key and base_url):
        return {
            "success": False,
            "verified": False,
            "name_match": False,
            "provider": provider,
            "reference_id": "",
            "reason": f"Live KYC provider '{provider}' is missing KYC_API_KEY or KYC_BASE_URL.",
        }

    try:
        headers = {
            "Content-Type": "application/json",
            "x-api-key": api_key,
        }
        if api_secret:
            headers["x-api-secret"] = api_secret

        req = urllib.request.Request(
            f"{base_url}/pan/verify",
            data=json.dumps({"pan": pan_clean, "name": name_clean}).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))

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


def send_aadhaar_otp(aadhaar_number):
    """
    Validate 12-digit Aadhaar using Verhoeff checksum and initiate OTP.
    Returns only the last 4 digits and a transaction ID (never stores full Aadhaar).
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

    if provider == "sandbox":
        txn_id = f"SBX-OTP-{uuid.uuid4().hex[:10].upper()}"
        return {
            "success": True,
            "last4": last4,
            "txn_id": txn_id,
            "provider": "sandbox",
            "demo_otp": "123456",
            "reason": "",
        }

    api_key = os.environ.get("KYC_API_KEY", "").strip()
    api_secret = os.environ.get("KYC_API_SECRET", "").strip()
    base_url = os.environ.get("KYC_BASE_URL", "").strip().rstrip("/")
    if not (api_key and base_url):
        return {
            "success": False,
            "last4": last4,
            "txn_id": "",
            "provider": provider,
            "reason": f"Live KYC provider '{provider}' is missing KYC_API_KEY or KYC_BASE_URL.",
        }

    try:
        headers = {"Content-Type": "application/json", "x-api-key": api_key}
        if api_secret:
            headers["x-api-secret"] = api_secret
        req = urllib.request.Request(
            f"{base_url}/aadhaar/otp",
            data=json.dumps({"aadhaar_number": clean_num}).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        txn_id = str(data.get("reference_id") or data.get("transaction_id") or uuid.uuid4().hex[:10])
        return {"success": True, "last4": last4, "txn_id": txn_id, "provider": provider, "reason": ""}
    except Exception as exc:
        return {
            "success": False,
            "last4": last4,
            "txn_id": "",
            "provider": provider,
            "reason": f"Aadhaar OTP send failed: {str(exc)}",
        }


def verify_aadhaar_otp(txn_id, otp_code, last4):
    """
    Verify the Aadhaar OTP with the provider.
    In sandbox mode, OTP '123456' succeeds; any other OTP fails.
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
    if provider == "sandbox":
        if otp_clean == "123456":
            ref_id = f"SBX-AADHAAR-{str(txn_id or uuid.uuid4().hex)[:10].upper()}"
            return {
                "success": True,
                "verified": True,
                "reference_id": ref_id,
                "last4": last4,
                "provider": "sandbox",
                "reason": "",
            }
        return {
            "success": True,
            "verified": False,
            "reference_id": f"SBX-FAIL-{uuid.uuid4().hex[:8].upper()}",
            "last4": last4,
            "provider": "sandbox",
            "reason": "Incorrect Aadhaar OTP. (Use 123456 in Sandbox mode.)",
        }

    api_key = os.environ.get("KYC_API_KEY", "").strip()
    api_secret = os.environ.get("KYC_API_SECRET", "").strip()
    base_url = os.environ.get("KYC_BASE_URL", "").strip().rstrip("/")
    if not (api_key and base_url):
        return {
            "success": False,
            "verified": False,
            "reference_id": "",
            "provider": provider,
            "reason": f"Live KYC provider '{provider}' is not configured.",
        }

    try:
        headers = {"Content-Type": "application/json", "x-api-key": api_key}
        if api_secret:
            headers["x-api-secret"] = api_secret
        req = urllib.request.Request(
            f"{base_url}/aadhaar/verify",
            data=json.dumps({"reference_id": txn_id, "otp": otp_clean}).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))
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
