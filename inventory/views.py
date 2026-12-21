import json
import uuid
import io
import csv
import re
import os
import hmac
import hashlib
import base64
import secrets
import urllib.parse
import urllib.request
import urllib.error
from decimal import Decimal, InvalidOperation
from datetime import timedelta, date, datetime

from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse, HttpResponse
from django.conf import settings
from django.urls import reverse
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Sum, F, Q, Count, ProtectedError
from django.utils import timezone
from django.contrib import messages
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required, user_passes_test
from django.views.decorators.http import require_http_methods
from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie
from django.core.exceptions import PermissionDenied
import qrcode
import openpyxl

from .models import (
    StoreProfile, Category, Product, Batch, Customer,
    Invoice, InvoiceItem, KhataLedger, UpiPaymentSession, KycVerificationAttempt,
    ManualPaymentAuditLog, Expense, ActivityLog, DailyClosingReport
)
from .services.audit import record_activity
from .services.kyc import (
    OTP_MAX_ATTEMPTS,
    OTP_TTL_SECONDS,
    validate_aadhaar_verhoeff,
    validate_pan_card,
    validate_gstin,
    mask_pan,
    hash_pan,
    verify_pan_with_provider,
    send_aadhaar_otp,
    verify_aadhaar_otp,
    verify_digilocker_sandbox,
    is_digilocker_live,
    generate_pkce_pair,
    build_digilocker_auth_url,
    exchange_digilocker_code,
    get_kyc_provider,
)


# ==========================================
# KYC RATE LIMITING & IP HELPERS
# ==========================================

def _get_client_ip(request):
    """Read client IP safely behind Render's proxy headers."""
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if forwarded:
        return forwarded.split(',')[0].strip()[:64]
    return (request.META.get('REMOTE_ADDR') or '127.0.0.1')[:64]


def _check_kyc_rate_limit(request, store=None, limit=5, window_minutes=10):
    """
    Allow at most `limit` KYC verification calls within `window_minutes` per IP/store.
    Returns (allowed: bool, retry_message: str).
    """
    cutoff = timezone.now() - timedelta(minutes=window_minutes)
    ip_addr = _get_client_ip(request)
    qs = KycVerificationAttempt.objects.filter(created_at__gte=cutoff).exclude(status='RATE_LIMITED')
    if store is not None:
        recent_count = qs.filter(Q(store=store) | Q(ip_address=ip_addr)).count()
    else:
        recent_count = qs.filter(ip_address=ip_addr).count()

    if recent_count >= limit:
        KycVerificationAttempt.objects.create(
            store=store,
            ip_address=ip_addr,
            attempt_type='REGISTER_KYC',
            status='RATE_LIMITED',
            provider=get_kyc_provider(),
            failure_reason=f"Exceeded {limit} attempts in {window_minutes} minutes.",
        )
        return False, f"Too many KYC verification attempts. Please wait {window_minutes} minutes and try again."
    return True, ""


def _check_login_rate_limit(request, username='', limit=5, window_minutes=10):
    """
    Block brute-force password guessing after `limit` failed logins in `window_minutes`.
    Counts failures since the latest LOGIN_SUCCESS for that IP/username.
    """
    cutoff = timezone.now() - timedelta(minutes=window_minutes)
    ip_addr = _get_client_ip(request)
    match_filter = Q(ip_address=ip_addr)
    if username:
        match_filter = match_filter | Q(username_snapshot__iexact=username)

    last_ok = (
        ActivityLog.objects.filter(action='LOGIN_SUCCESS', timestamp__gte=cutoff)
        .filter(match_filter)
        .order_by('-timestamp')
        .first()
    )
    window_start = max(cutoff, last_ok.timestamp) if last_ok else cutoff
    failed_count = (
        ActivityLog.objects.filter(action='LOGIN_FAILED', timestamp__gt=window_start)
        .filter(match_filter)
        .count()
    )
    if failed_count >= limit:
        record_activity(
            None, None, 'LOGIN_LOCKED', 'User', '',
            new_value={'attempted_username': username, 'ip': ip_addr},
            request=request, username_snapshot=username or ip_addr,
        )
        return False, f"Too many failed login attempts ({limit}+ tries). Locked for {window_minutes} minutes for security."
    return True, ""


def is_admin(user):
    """Helper to check if logged-in user is Super Admin."""
    return user.is_authenticated and (user.is_superuser or user.is_staff or user.username.lower() == 'admin')


def _is_store_owner(request, store):
    """Allow access only to the shop owner or Super Admin."""
    if not request.user.is_authenticated:
        return False
    if is_admin(request.user):
        return True
    return bool(store and store.owner_id == request.user.id)


def _verify_owner_password(request, store, raw_password):
    """Verify shop owner password (used for manual UPI override and locked-day overrides)."""
    if not raw_password:
        return False
    owner_user = store.owner if (store and store.owner) else request.user
    if owner_user and owner_user.check_password(raw_password):
        return True
    if request.user.is_superuser and request.user.check_password(raw_password):
        return True
    return False


def _is_day_locked(store, target_date):
    """Return True if a DailyClosingReport has locked the given date for this shop."""
    return DailyClosingReport.objects.filter(store=store, closing_date=target_date, is_locked=True).exists()


def get_user_store(request):
    """Fetch or create store linked to current logged-in shopkeeper user.
    Raises PermissionDenied for anonymous callers so no store data leaks.
    """
    if not request.user.is_authenticated:
        raise PermissionDenied("Authentication required to access store data.")

    if request.user.is_superuser or request.user.username.lower() == 'admin':
        store, _ = StoreProfile.objects.get_or_create(id=1, defaults={'name': 'Super Admin Master Portal', 'store_type': 'GENERAL'})
        return store

    store, _ = StoreProfile.objects.get_or_create(
        owner=request.user,
        defaults={
            'name': f"{request.user.first_name or request.user.username}'s Store",
            'upi_id': f"{request.user.username}@upi",
            'phone': request.user.username if request.user.username.isdigit() else "+91 9876543210"
        }
    )
    return store


# ==========================================
# AUTHENTICATION VIEWS (SHOPKEEPER & ADMIN)
# ==========================================

@ensure_csrf_cookie
def register_view(request):
    """Shopkeeper Registration Page with PAN encryption, Aadhaar OTP/last-4 storage, GSTIN check & consent."""
    if request.user.is_authenticated:
        return redirect('pos')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()
        shop_name = request.POST.get('shop_name', '').strip()
        owner_full_name = request.POST.get('owner_full_name', '').strip()
        store_type = request.POST.get('store_type', 'GENERAL').strip()
        phone = request.POST.get('phone', '').strip()
        upi_id = request.POST.get('upi_id', '').strip()
        gstin = request.POST.get('gstin', '').strip().upper()
        pan_number = request.POST.get('pan_number', '').strip().upper()
        aadhaar_number = request.POST.get('aadhaar_number', '').strip().replace(' ', '').replace('-', '')
        kyc_consent = request.POST.get('kyc_consent') == 'on'

        form_ctx = {
            'form_data': {
                'shop_name': shop_name,
                'owner_full_name': owner_full_name,
                'store_type': store_type,
                'username': username,
                'upi_id': upi_id,
                'gstin': gstin,
            }
        }

        session_aadhaar = request.session.get('kyc_aadhaar_verified') or {}
        digilocker_ok = bool(session_aadhaar.get('verified') and session_aadhaar.get('digilocker_verified'))
        extra_ctx = {
            **form_ctx,
            'kyc_provider': get_kyc_provider(),
            'digilocker_live': is_digilocker_live(),
            'digilocker_verified': session_aadhaar if digilocker_ok else None,
        }

        if not username or not password or not shop_name or not owner_full_name:
            return render(request, 'register.html', {**extra_ctx, 'error': 'Shop Name, Owner Full Name, Username, and Password are required.'})

        if not kyc_consent:
            return render(request, 'register.html', {**extra_ctx, 'error': 'Please accept the KYC verification & privacy consent checkbox to proceed.'})

        # Format validations BEFORE calling any external/sandbox KYC API
        is_pan_valid, pan_msg = validate_pan_card(pan_number)
        if not is_pan_valid:
            return render(request, 'register.html', {**extra_ctx, 'error': f"PAN Format Check Failed: {pan_msg}"})

        if aadhaar_number:
            if not validate_aadhaar_verhoeff(aadhaar_number):
                return render(request, 'register.html', {**extra_ctx, 'error': "Aadhaar Format Check Failed: Invalid 12-digit Aadhaar checksum."})
            aadhaar_last4 = aadhaar_number[-4:]
        elif digilocker_ok:
            # Zero Aadhaar Exposure: user authenticated directly on DigiLocker without typing 12 digits
            aadhaar_last4 = str(session_aadhaar.get('last4', '') or '')[:4]
        else:
            return render(request, 'register.html', {**extra_ctx, 'error': "Aadhaar Format Check Failed: Enter a valid 12-digit Aadhaar or verify via DigiLocker."})

        is_gst_valid, gst_msg = validate_gstin(gstin)
        if not is_gst_valid:
            return render(request, 'register.html', {**extra_ctx, 'error': f"GSTIN Check Failed: {gst_msg}"})

        if User.objects.filter(username=username).exists():
            return render(request, 'register.html', {**extra_ctx, 'error': 'Username/Mobile number already registered. Please login.'})

        # Never store or log the full 12 digits
        aadhaar_number = ''

        allowed, rate_msg = _check_kyc_rate_limit(request)
        if not allowed:
            return render(request, 'register.html', {**extra_ctx, 'error': rate_msg})

        pan_res = verify_pan_with_provider(pan_number, owner_full_name)
        ip_addr = _get_client_ip(request)
        masked_pan = mask_pan(pan_number)
        pan_digest = hash_pan(pan_number)

        # Check if user already completed Aadhaar OTP / DigiLocker in the current browser session
        aadhaar_verified_now = (
            session_aadhaar.get('verified') is True
            and (digilocker_ok or session_aadhaar.get('last4') == aadhaar_last4)
        )

        if not pan_res.get('verified'):
            kyc_status = 'FAILED'
            failure_reason = pan_res.get('reason') or 'PAN verification failed.'
            ref_id = pan_res.get('reference_id') or ''
            verified_at = None
        elif aadhaar_verified_now:
            kyc_status = 'VERIFIED'
            failure_reason = ''
            ref_id = f"{pan_res.get('reference_id')} | {session_aadhaar.get('reference_id', '')}".strip(' |')
            verified_at = timezone.now()
        else:
            kyc_status = 'PENDING'
            failure_reason = ''
            ref_id = pan_res.get('reference_id') or ''
            verified_at = None

        with transaction.atomic():
            user = User.objects.create_user(
                username=username,
                password=password,
                email=request.POST.get('email', '').strip(),
                first_name=shop_name
            )

            store = StoreProfile(
                owner=user,
                name=shop_name,
                owner_full_name=owner_full_name,
                store_type=store_type,
                phone=phone or username,
                upi_id=upi_id or f"{username}@upi",
                gstin=gstin,
                aadhaar_last4=aadhaar_last4,
                kyc_status=kyc_status,
                kyc_provider=pan_res.get('provider', get_kyc_provider()),
                kyc_reference_id=ref_id,
                kyc_failure_reason=failure_reason,
                kyc_consent_given=True,
                kyc_consent_at=timezone.now(),
                kyc_verified_at=verified_at,
            )
            store.set_pan(pan_number)
            store.save()

            KycVerificationAttempt.objects.create(
                store=store,
                ip_address=ip_addr,
                attempt_type='REGISTER_KYC',
                status='FAILED' if kyc_status == 'FAILED' else 'SUCCESS',
                pan_masked=masked_pan,
                aadhaar_last4=aadhaar_last4,
                provider=store.kyc_provider,
                reference_id=ref_id,
                failure_reason=failure_reason,
            )

        request.session.pop('kyc_aadhaar_verified', None)
        login(request, user)
        if kyc_status in ('PENDING', 'FAILED'):
            return redirect('kyc_verify')
        return redirect('pos')

    session_aadhaar = request.session.get('kyc_aadhaar_verified') or {}
    digilocker_ok = bool(session_aadhaar.get('verified') and session_aadhaar.get('digilocker_verified'))
    return render(request, 'register.html', {
        'kyc_provider': get_kyc_provider(),
        'digilocker_live': is_digilocker_live(),
        'digilocker_verified': session_aadhaar if digilocker_ok else None,
        'digilocker_error': request.session.pop('digilocker_error', ''),
    })


@require_http_methods(["POST"])
def api_kyc_send_otp(request):
    """Rate-limited endpoint to validate Aadhaar (Verhoeff) and send OTP without storing full Aadhaar."""
    store = get_user_store(request) if request.user.is_authenticated and not is_admin(request.user) else None
    allowed, rate_msg = _check_kyc_rate_limit(request, store=store)
    if not allowed:
        return JsonResponse({'error': rate_msg}, status=429)

    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON payload'}, status=400)

    if not settings.DEBUG and get_kyc_provider() == 'sandbox':
        return JsonResponse({
            'error': 'Demo random OTP is disabled on live production. Please use "Verify with DigiLocker" above or add BREVO_API_KEY / SMS / UIDAI keys in Render.'
        }, status=400)

    aadhaar_raw = str(data.get('aadhaar_number', '')).strip().replace(' ', '').replace('-', '')
    email = str(data.get('email', '')).strip() or (request.user.email if request.user.is_authenticated else '')
    phone = str(data.get('phone', '')).strip() or (store.phone if store else '')
    ip_addr = _get_client_ip(request)
    res = send_aadhaar_otp(aadhaar_raw, recipient_email=email, recipient_phone=phone)
    aadhaar_raw = ''  # Clear immediately from local scope

    KycVerificationAttempt.objects.create(
        store=store,
        ip_address=ip_addr,
        attempt_type='AADHAAR_OTP_SEND',
        status='SUCCESS' if res.get('success') else 'FAILED',
        aadhaar_last4=res.get('last4', ''),
        provider=res.get('provider', 'sandbox'),
        reference_id=res.get('txn_id', ''),
        failure_reason=res.get('reason', ''),
    )

    if not res.get('success'):
        return JsonResponse({'error': res.get('reason') or 'Failed to send Aadhaar OTP'}, status=400)

    request.session['kyc_otp_pending'] = {
        'txn_id': res['txn_id'],
        'last4': res['last4'],
        'provider': res['provider'],
        'otp_hash': res.get('otp_hash', ''),
        'expires_at': int(timezone.now().timestamp()) + OTP_TTL_SECONDS,
        'attempts_left': OTP_MAX_ATTEMPTS,
    }
    request.session.modified = True

    if res['provider'] == 'sms_otp':
        msg = f"Real SMS OTP sent to mobile {res.get('sent_to')} (valid for 5 mins)."
    elif res['provider'] == 'email_otp':
        msg = f"Real OTP sent to {res.get('sent_to')} (valid for 5 mins)."
    elif res['provider'] == 'sandbox':
        msg = f"Sandbox OTP generated for Aadhaar ending in {res['last4']}."
    else:
        msg = f"UIDAI OTP sent to phone linked with Aadhaar ending in {res['last4']}."

    resp_payload = {
        'success': True,
        'txn_id': res['txn_id'],
        'last4': res['last4'],
        'provider': res['provider'],
        'message': msg,
    }
    if settings.DEBUG and res['provider'] == 'sandbox' and res.get('demo_otp'):
        resp_payload['demo_otp_hint'] = f"Sandbox Random OTP: {res['demo_otp']}"
    return JsonResponse(resp_payload)


@require_http_methods(["POST"])
def api_kyc_verify_otp(request):
    """Rate-limited endpoint to verify Aadhaar/Email OTP with expiry & attempt limits."""
    store = get_user_store(request) if request.user.is_authenticated and not is_admin(request.user) else None
    allowed, rate_msg = _check_kyc_rate_limit(request, store=store)
    if not allowed:
        return JsonResponse({'error': rate_msg}, status=429)

    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON payload'}, status=400)

    otp_code = str(data.get('otp', '')).strip()
    pending = request.session.get('kyc_otp_pending') or {}
    txn_id = str(data.get('txn_id') or pending.get('txn_id') or '').strip()
    last4 = str(pending.get('last4') or (store.aadhaar_last4 if store else '')).strip()

    if not txn_id or not last4 or not pending:
        return JsonResponse({'error': 'Please send an OTP first.'}, status=400)

    now_ts = int(timezone.now().timestamp())
    if pending.get('expires_at') and now_ts > int(pending['expires_at']):
        request.session.pop('kyc_otp_pending', None)
        return JsonResponse({'error': 'OTP expired after 5 minutes. Please request a new OTP.'}, status=400)

    attempts_left = int(pending.get('attempts_left', OTP_MAX_ATTEMPTS))
    if attempts_left <= 0:
        request.session.pop('kyc_otp_pending', None)
        return JsonResponse({'error': 'Too many wrong OTP attempts. Please request a new OTP.'}, status=400)

    res = verify_aadhaar_otp(txn_id, otp_code, last4, expected_hash=pending.get('otp_hash', ''))
    ip_addr = _get_client_ip(request)
    ok = bool(res.get('success') and res.get('verified'))

    KycVerificationAttempt.objects.create(
        store=store,
        ip_address=ip_addr,
        attempt_type='AADHAAR_OTP_VERIFY',
        status='SUCCESS' if ok else 'FAILED',
        pan_masked=store.pan_masked if store else '',
        aadhaar_last4=last4,
        provider=res.get('provider', 'sandbox'),
        reference_id=res.get('reference_id', ''),
        failure_reason=res.get('reason', ''),
    )

    if not ok:
        remaining = attempts_left - 1
        if remaining <= 0:
            request.session.pop('kyc_otp_pending', None)
            err_msg = 'Incorrect OTP. Maximum attempts reached — please request a new OTP.'
        else:
            pending['attempts_left'] = remaining
            request.session['kyc_otp_pending'] = pending
            request.session.modified = True
            err_msg = f"{res.get('reason') or 'Incorrect OTP.'} ({remaining} attempt(s) left)"
        if store:
            store.kyc_status = 'FAILED'
            store.kyc_failure_reason = err_msg
            store.save(update_fields=['kyc_status', 'kyc_failure_reason'])
        return JsonResponse({'error': err_msg}, status=400)

    request.session['kyc_aadhaar_verified'] = {
        'verified': True,
        'last4': last4,
        'reference_id': res.get('reference_id', ''),
    }
    request.session.pop('kyc_otp_pending', None)

    if store:
        # Also confirm PAN + owner name before marking VERIFIED
        raw_pan = str(data.get('pan_number', '')).strip().upper() or store.get_pan_decrypted()
        owner_name = str(data.get('owner_full_name', '')).strip() or store.owner_full_name
        pan_res = verify_pan_with_provider(raw_pan, owner_name)
        if pan_res.get('verified'):
            if raw_pan:
                store.set_pan(raw_pan)
            store.owner_full_name = owner_name
            store.aadhaar_last4 = last4
            store.kyc_status = 'VERIFIED'
            store.kyc_failure_reason = ''
            store.kyc_provider = res.get('provider', get_kyc_provider())
            store.kyc_reference_id = f"{pan_res.get('reference_id')} | {res.get('reference_id')}".strip(' |')
            store.kyc_verified_at = timezone.now()
            store.save()
        else:
            store.kyc_status = 'FAILED'
            store.kyc_failure_reason = pan_res.get('reason') or 'PAN verification failed.'
            store.save(update_fields=['kyc_status', 'kyc_failure_reason'])
            return JsonResponse({'error': store.kyc_failure_reason}, status=400)

    return JsonResponse({
        'success': True,
        'verified': True,
        'last4': last4,
        'reference_id': res.get('reference_id', ''),
        'message': f"Aadhaar (XXXX-XXXX-{last4}) verified successfully!",
    })


@require_http_methods(["POST"])
def api_kyc_digilocker(request):
    """Sandbox DigiLocker verification option (rate-limited, never stores full Aadhaar)."""
    store = get_user_store(request) if request.user.is_authenticated and not is_admin(request.user) else None
    allowed, rate_msg = _check_kyc_rate_limit(request, store=store)
    if not allowed:
        return JsonResponse({'error': rate_msg}, status=429)

    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON payload'}, status=400)

    auth_code = str(data.get('auth_code', '')).strip()
    owner_name = str(data.get('owner_full_name', '')).strip() or (store.owner_full_name if store else '')
    aadhaar_raw = str(data.get('aadhaar_number', '')).strip().replace(' ', '').replace('-', '')
    last4 = aadhaar_raw[-4:] if validate_aadhaar_verhoeff(aadhaar_raw) else (store.aadhaar_last4 if store else '')
    aadhaar_raw = ''

    if not last4:
        return JsonResponse({'error': 'Enter a valid 12-digit Aadhaar number before DigiLocker verification.'}, status=400)

    res = verify_digilocker_sandbox(auth_code, owner_name)
    ok = bool(res.get('success') and res.get('verified'))
    KycVerificationAttempt.objects.create(
        store=store,
        ip_address=_get_client_ip(request),
        attempt_type='DIGILOCKER',
        status='SUCCESS' if ok else 'FAILED',
        pan_masked=store.pan_masked if store else '',
        aadhaar_last4=last4,
        provider=res.get('provider', 'sandbox_digilocker'),
        reference_id=res.get('reference_id', ''),
        failure_reason=res.get('reason', ''),
    )
    if not ok:
        if store:
            store.kyc_status = 'FAILED'
            store.kyc_failure_reason = res.get('reason') or 'DigiLocker verification failed.'
            store.save(update_fields=['kyc_status', 'kyc_failure_reason'])
        return JsonResponse({'error': res.get('reason') or 'DigiLocker verification failed.'}, status=400)

    request.session['kyc_aadhaar_verified'] = {
        'verified': True,
        'last4': last4,
        'reference_id': res.get('reference_id', ''),
    }
    if store:
        raw_pan = store.get_pan_decrypted()
        pan_res = verify_pan_with_provider(raw_pan, owner_name)
        if pan_res.get('verified'):
            store.owner_full_name = owner_name
            store.aadhaar_last4 = last4
            store.kyc_status = 'VERIFIED'
            store.kyc_failure_reason = ''
            store.kyc_provider = 'sandbox_digilocker'
            store.kyc_reference_id = f"{pan_res.get('reference_id')} | {res.get('reference_id')}".strip(' |')
            store.kyc_verified_at = timezone.now()
            store.save()
        else:
            store.kyc_status = 'FAILED'
            store.kyc_failure_reason = pan_res.get('reason') or 'PAN verification failed.'
            store.save(update_fields=['kyc_status', 'kyc_failure_reason'])
            return JsonResponse({'error': store.kyc_failure_reason}, status=400)

    return JsonResponse({
        'success': True,
        'verified': True,
        'last4': last4,
        'reference_id': res.get('reference_id', ''),
        'message': 'DigiLocker KYC verified successfully!',
    })


@require_http_methods(["GET"])
def kyc_digilocker_start(request):
    """
    Start OAuth 2.0 + PKCE DigiLocker authentication (Zero Aadhaar Exposure).
    Redirects to official MeriPehchaan / DigiLocker when DIGILOCKER_CLIENT_ID is configured,
    or shows the built-in PKCE OAuth consent simulator in sandbox mode.
    """
    store = get_user_store(request) if request.user.is_authenticated and not is_admin(request.user) else None
    requested_next = request.GET.get('next', '').strip()
    if requested_next in ('register', 'kyc_verify'):
        next_target = requested_next
    else:
        next_target = 'kyc_verify' if store else 'register'

    allowed, rate_msg = _check_kyc_rate_limit(request, store=store)
    if not allowed:
        if next_target == 'kyc_verify' and store:
            messages.error(request, rate_msg)
            return redirect('kyc_verify')
        request.session['digilocker_error'] = rate_msg
        return redirect('register')

    oauth_state = secrets.token_urlsafe(24)
    code_verifier, code_challenge = generate_pkce_pair()
    request.session['digilocker_oauth'] = {
        'state': oauth_state,
        'code_verifier': code_verifier,
        'next': next_target,
        'expires_at': int(timezone.now().timestamp()) + 600,
    }
    request.session.modified = True

    redirect_uri = request.build_absolute_uri(reverse('kyc_digilocker_callback'))
    if is_digilocker_live():
        return redirect(build_digilocker_auth_url(redirect_uri, oauth_state, code_challenge))

    return render(request, 'digilocker_consent.html', {
        'oauth_state': oauth_state,
        'code_challenge': code_challenge,
        'next_target': next_target,
    })


@require_http_methods(["GET"])
def kyc_digilocker_callback(request):
    """
    OAuth 2.0 + PKCE callback handler for DigiLocker.
    Verifies CSRF state with constant-time comparison, pops one-time session state,
    and exchanges the authorization code without ever saving full 12-digit Aadhaar.
    """
    store = get_user_store(request) if request.user.is_authenticated and not is_admin(request.user) else None
    oauth_sess = request.session.pop('digilocker_oauth', None) or {}
    request.session.modified = True

    next_target = oauth_sess.get('next') if oauth_sess.get('next') in ('register', 'kyc_verify') else ('kyc_verify' if store else 'register')

    def _fail_redirect(err_msg):
        if next_target == 'kyc_verify' and store:
            messages.error(request, err_msg)
            return redirect('kyc_verify')
        request.session['digilocker_error'] = err_msg
        return redirect('register')

    returned_state = str(request.GET.get('state', '')).strip()
    expected_state = str(oauth_sess.get('state', '')).strip()
    now_ts = int(timezone.now().timestamp())

    if not oauth_sess or not expected_state or not hmac.compare_digest(returned_state, expected_state):
        KycVerificationAttempt.objects.create(
            store=store,
            ip_address=_get_client_ip(request),
            attempt_type='DIGILOCKER',
            status='FAILED',
            provider='digilocker_oauth2' if is_digilocker_live() else 'sandbox_digilocker',
            failure_reason='Invalid or expired OAuth state token.',
        )
        return _fail_redirect('DigiLocker security check failed (invalid OAuth state). Please try again.')

    if oauth_sess.get('expires_at') and now_ts > int(oauth_sess['expires_at']):
        return _fail_redirect('DigiLocker verification session expired. Please try again.')

    oauth_err = str(request.GET.get('error', '')).strip()
    if oauth_err:
        reason = str(request.GET.get('error_description') or f'DigiLocker consent was cancelled ({oauth_err}).').strip()
        KycVerificationAttempt.objects.create(
            store=store,
            ip_address=_get_client_ip(request),
            attempt_type='DIGILOCKER',
            status='FAILED',
            provider='digilocker_oauth2' if is_digilocker_live() else 'sandbox_digilocker',
            failure_reason=reason,
        )
        return _fail_redirect(reason)

    auth_code = str(request.GET.get('code', '')).strip()
    if not auth_code:
        return _fail_redirect('Missing DigiLocker authorization code.')

    redirect_uri = request.build_absolute_uri(reverse('kyc_digilocker_callback'))
    if is_digilocker_live():
        res = exchange_digilocker_code(auth_code, redirect_uri, oauth_sess.get('code_verifier', ''))
    else:
        owner_name = store.owner_full_name if store else 'Sandbox Owner'
        res = verify_digilocker_sandbox(auth_code, owner_name)
        res.setdefault('last4', '')
        res.setdefault('verified_name', '')

    ok = bool(res.get('success') and res.get('verified'))
    last4 = str(res.get('last4', '') or (store.aadhaar_last4 if store else ''))[:4]
    ref_id = str(res.get('reference_id', '') or '')
    provider_name = str(res.get('provider', 'digilocker_oauth2'))

    KycVerificationAttempt.objects.create(
        store=store,
        ip_address=_get_client_ip(request),
        attempt_type='DIGILOCKER',
        status='SUCCESS' if ok else 'FAILED',
        pan_masked=store.pan_masked if store else '',
        aadhaar_last4=last4,
        provider=provider_name,
        reference_id=ref_id,
        failure_reason=res.get('reason', ''),
    )

    if not ok:
        if store:
            store.kyc_status = 'FAILED'
            store.kyc_failure_reason = res.get('reason') or 'DigiLocker verification failed.'
            store.save(update_fields=['kyc_status', 'kyc_failure_reason'])
        return _fail_redirect(res.get('reason') or 'DigiLocker verification failed.')

    request.session['kyc_aadhaar_verified'] = {
        'verified': True,
        'digilocker_verified': True,
        'last4': last4,
        'reference_id': ref_id,
        'provider': provider_name,
        'verified_name': res.get('verified_name', ''),
    }
    request.session.modified = True

    if store and next_target == 'kyc_verify':
        if last4:
            store.aadhaar_last4 = last4
        store.kyc_consent_given = True
        if not store.kyc_consent_at:
            store.kyc_consent_at = timezone.now()
        store.kyc_provider = provider_name
        raw_pan = store.get_pan_decrypted()
        if raw_pan:
            pan_res = verify_pan_with_provider(raw_pan, store.owner_full_name)
            if pan_res.get('verified'):
                prev_status = store.kyc_status
                store.kyc_status = 'VERIFIED'
                store.kyc_failure_reason = ''
                store.kyc_reference_id = f"{pan_res.get('reference_id')} | {ref_id}".strip(' |')
                store.kyc_verified_at = timezone.now()
                store.save()
                record_activity(
                    store, request.user, 'KYC_STATUS_CHANGE', 'StoreProfile', store.id,
                    old_value={'kyc_status': prev_status},
                    new_value={'kyc_status': 'VERIFIED', 'provider': provider_name},
                    request=request,
                )
                messages.success(request, f'Verified via DigiLocker ({ref_id})! Merchant KYC is now VERIFIED.')
            else:
                store.kyc_status = 'FAILED'
                store.kyc_failure_reason = pan_res.get('reason') or 'PAN verification failed.'
                store.save()
                messages.error(request, store.kyc_failure_reason)
        else:
            store.kyc_status = 'PENDING'
            store.kyc_reference_id = ref_id
            store.save()
            messages.success(request, f'DigiLocker verified ({ref_id})! Now complete Step 1 PAN verification above.')
        return redirect('kyc_verify')

    return redirect(f"{reverse('register')}?digilocker=verified")


@login_required
def kyc_verify_view(request):
    """Merchant KYC Status & Re-verification page for logged-in shopkeepers."""
    store = get_user_store(request)
    if request.method == 'POST':
        allowed, rate_msg = _check_kyc_rate_limit(request, store=store)
        if not allowed:
            messages.error(request, rate_msg)
            return redirect('kyc_verify')

        owner_full_name = request.POST.get('owner_full_name', '').strip() or store.owner_full_name
        pan_number = request.POST.get('pan_number', '').strip().upper() or store.get_pan_decrypted()
        gstin = request.POST.get('gstin', '').strip().upper()
        aadhaar_raw = request.POST.get('aadhaar_number', '').strip().replace(' ', '').replace('-', '')
        consent = request.POST.get('kyc_consent') == 'on' or store.kyc_consent_given

        if not consent:
            messages.error(request, 'Please accept the KYC consent checkbox.')
            return redirect('kyc_verify')

        is_pan_ok, pan_msg = validate_pan_card(pan_number)
        if not is_pan_ok:
            messages.error(request, pan_msg)
            return redirect('kyc_verify')

        is_gst_ok, gst_msg = validate_gstin(gstin)
        if not is_gst_ok:
            messages.error(request, gst_msg)
            return redirect('kyc_verify')

        if aadhaar_raw:
            if not validate_aadhaar_verhoeff(aadhaar_raw):
                messages.error(request, 'Invalid 12-digit Aadhaar number (Verhoeff checksum failed).')
                return redirect('kyc_verify')
            store.aadhaar_last4 = aadhaar_raw[-4:]
            aadhaar_raw = ''

        pan_res = verify_pan_with_provider(pan_number, owner_full_name)
        store.owner_full_name = owner_full_name
        store.gstin = gstin
        store.set_pan(pan_number)
        store.kyc_consent_given = True
        if not store.kyc_consent_at:
            store.kyc_consent_at = timezone.now()
        store.kyc_provider = pan_res.get('provider', get_kyc_provider())

        if not pan_res.get('verified'):
            store.kyc_status = 'FAILED'
            store.kyc_failure_reason = pan_res.get('reason') or 'PAN/Name verification failed.'
            store.kyc_reference_id = pan_res.get('reference_id') or ''
            store.save()
            KycVerificationAttempt.objects.create(
                store=store,
                ip_address=_get_client_ip(request),
                attempt_type='PAN_CHECK',
                status='FAILED',
                pan_masked=store.pan_masked,
                aadhaar_last4=store.aadhaar_last4,
                provider=store.kyc_provider,
                reference_id=store.kyc_reference_id,
                failure_reason=store.kyc_failure_reason,
            )
            record_activity(
                store, request.user, 'KYC_STATUS_CHANGE', 'StoreProfile', store.id,
                old_value={'kyc_status': 'PENDING'},
                new_value={'kyc_status': 'FAILED', 'reason': store.kyc_failure_reason},
                request=request,
            )
            messages.error(request, f"KYC Failed: {store.kyc_failure_reason}")
        else:
            prev_status = store.kyc_status
            store.kyc_status = 'PENDING' if store.kyc_status != 'VERIFIED' else 'VERIFIED'
            store.kyc_failure_reason = ''
            store.kyc_reference_id = pan_res.get('reference_id') or ''
            store.save()
            KycVerificationAttempt.objects.create(
                store=store,
                ip_address=_get_client_ip(request),
                attempt_type='PAN_CHECK',
                status='SUCCESS',
                pan_masked=store.pan_masked,
                aadhaar_last4=store.aadhaar_last4,
                provider=store.kyc_provider,
                reference_id=store.kyc_reference_id,
            )
            record_activity(
                store, request.user, 'KYC_STATUS_CHANGE', 'StoreProfile', store.id,
                old_value={'kyc_status': prev_status},
                new_value={'kyc_status': store.kyc_status, 'provider': store.kyc_provider},
                request=request,
            )
            messages.success(request, 'PAN details verified! Now verify Aadhaar OTP or DigiLocker below to earn the Verified Merchant badge.')
        return redirect('kyc_verify')

    attempts = KycVerificationAttempt.objects.filter(store=store)[:10]
    return render(request, 'kyc_verify.html', {
        'store': store,
        'attempts': attempts,
        'kyc_provider': get_kyc_provider(),
        'digilocker_live': is_digilocker_live(),
    })


def login_view(request):
    """Regular Shopkeeper Login Page."""
    if request.user.is_authenticated:
        if is_admin(request.user):
            return redirect('admin_dashboard')
        return redirect('pos')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()

        allowed, lock_msg = _check_login_rate_limit(request, username=username)
        if not allowed:
            return render(request, 'login.html', {'error': lock_msg}, status=429)

        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            if user.is_superuser or user.is_staff or user.username.lower() == 'admin':
                record_activity(None, user, 'LOGIN_SUCCESS', 'User', user.id, new_value={'role': 'admin'}, request=request)
                return redirect('admin_dashboard')
            st = get_user_store(request)
            record_activity(st, user, 'LOGIN_SUCCESS', 'User', user.id, new_value={'store': st.name}, request=request)
            return redirect('pos')
        else:
            matched_store = StoreProfile.objects.filter(owner__username=username).first()
            record_activity(
                matched_store, None, 'LOGIN_FAILED', 'User', '',
                new_value={'attempted_username': username},
                request=request, username_snapshot=username,
            )
            return render(request, 'login.html', {'error': 'Invalid Shopkeeper Username or Password.'})

    return render(request, 'login.html')


def admin_login_view(request):
    """
    Dedicated Super Admin Login Page.
    Checks real Django password instead of unconditionally resetting it.
    """
    if request.user.is_authenticated and is_admin(request.user):
        return redirect('admin_dashboard')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()

        allowed, lock_msg = _check_login_rate_limit(request, username=username)
        if not allowed:
            return render(request, 'admin_login.html', {'error': lock_msg}, status=429)

        # Bootstrap initial Admin user only if no Admin account exists yet
        if username.lower() == 'admin' and not User.objects.filter(username__iexact='admin').exists():
            configured_pw = os.environ.get('ADMIN_DEFAULT_PASSWORD', '').strip()
            default_pw = configured_pw or ('Admin@123' if os.environ.get('DEBUG', 'True').lower() == 'true' else '')
            if default_pw and password == default_pw:
                admin_user = User.objects.create_superuser(
                    username='Admin',
                    email='admin@vyapaarsetu.local',
                    password=default_pw,
                )
                login(request, admin_user)
                record_activity(None, admin_user, 'LOGIN_SUCCESS', 'User', admin_user.id, new_value={'role': 'admin_bootstrap'}, request=request)
                return redirect('admin_dashboard')

        matched = User.objects.filter(username__iexact=username).first()
        lookup_username = matched.username if matched else username
        user = authenticate(request, username=lookup_username, password=password)
        if user is not None and (user.is_superuser or user.is_staff):
            login(request, user)
            record_activity(None, user, 'LOGIN_SUCCESS', 'User', user.id, new_value={'role': 'admin'}, request=request)
            return redirect('admin_dashboard')
        else:
            record_activity(
                None, None, 'LOGIN_FAILED', 'User', '',
                new_value={'attempted_admin_username': username},
                request=request, username_snapshot=username,
            )
            return render(request, 'admin_login.html', {'error': 'Access Denied: Invalid Super Admin credentials.'})

    return render(request, 'admin_login.html')


def logout_view(request):
    """Logout endpoint with audit trail logging."""
    if request.user.is_authenticated:
        st = None if is_admin(request.user) else getattr(request.user, 'store', None)
        record_activity(st, request.user, 'LOGOUT', 'User', request.user.id, request=request)
    logout(request)
    return redirect('landing')


@login_required
def delete_account_view(request):
    """Shopkeeper Account Deletion View."""
    if request.method == 'POST':
        user = request.user
        if not user.is_superuser and user.username.lower() != 'admin':
            store = getattr(user, 'store', None)
            logout(request)
            _delete_user_and_store_cascade(user=user, store=store)
            return redirect('landing')
    return render(request, 'confirm_delete_account.html')


# ==========================================
# SUPER ADMIN DASHBOARD
# ==========================================

@user_passes_test(is_admin)
def admin_dashboard(request):
    """
    Super Admin Master Dashboard.
    Overview of all registered shopkeeper users, stores, login activity, KYC details, and sales analytics.
    """
    query = request.GET.get('q', '').strip()

    users_qs = User.objects.filter(is_superuser=False).exclude(username__iexact='admin').select_related('store').order_by('-last_login', '-date_joined')
    if query:
        users_qs = users_qs.filter(
            Q(username__icontains=query)
            | Q(email__icontains=query)
            | Q(first_name__icontains=query)
            | Q(store__name__icontains=query)
            | Q(store__owner_full_name__icontains=query)
            | Q(store__phone__icontains=query)
            | Q(store__pan_masked__icontains=query)
        )

    stores_data = []
    total_system_revenue = Decimal('0.00')
    total_system_invoices = 0
    total_system_products = 0

    for usr in users_qs:
        store = getattr(usr, 'store', None)
        if store:
            prod_count = Product.objects.filter(store=store).count()
            inv_count = Invoice.objects.filter(store=store).count()
            rev = Invoice.objects.filter(store=store, status='PAID').aggregate(total=Sum('grand_total'))['total'] or Decimal('0.00')
        else:
            prod_count = 0
            inv_count = 0
            rev = Decimal('0.00')

        total_system_revenue += rev
        total_system_invoices += inv_count
        total_system_products += prod_count

        stores_data.append({
            'store': store,
            'owner': usr,
            'product_count': prod_count,
            'invoice_count': inv_count,
            'revenue': rev,
        })

    failed_kyc_count = StoreProfile.objects.filter(kyc_status='FAILED').exclude(owner__username__iexact='admin').count()
    pending_kyc_count = StoreProfile.objects.filter(kyc_status='PENDING', owner__isnull=False).exclude(owner__username__iexact='admin').count()

    context = {
        'stores_data': stores_data,
        'total_stores': len(stores_data),
        'total_system_revenue': total_system_revenue,
        'total_system_invoices': total_system_invoices,
        'total_system_products': total_system_products,
        'failed_kyc_count': failed_kyc_count,
        'pending_kyc_count': pending_kyc_count,
        'query': query,
    }
    return render(request, 'admin_dashboard.html', context)


@user_passes_test(is_admin)
def admin_kyc_review(request):
    """Dedicated Admin page to review failed and pending merchant KYC cases."""
    status_filter = request.GET.get('status', 'FAILED').upper()
    if status_filter not in ('FAILED', 'PENDING', 'ALL'):
        status_filter = 'FAILED'

    stores_qs = StoreProfile.objects.filter(owner__isnull=False).exclude(owner__username__iexact='admin').select_related('owner')
    if status_filter == 'ALL':
        stores_qs = stores_qs.filter(kyc_status__in=['FAILED', 'PENDING'])
    else:
        stores_qs = stores_qs.filter(kyc_status=status_filter)

    recent_attempts = KycVerificationAttempt.objects.select_related('store')[:30]
    return render(request, 'admin_kyc_review.html', {
        'kyc_stores': stores_qs.order_by('-updated_at'),
        'recent_attempts': recent_attempts,
        'status_filter': status_filter,
    })


def _delete_user_and_store_cascade(user=None, store=None):
    """Safely delete a user and all store data in dependency order."""
    with transaction.atomic():
        if store is not None:
            InvoiceItem.objects.filter(Q(invoice__store=store) | Q(product__store=store)).delete()
            KhataLedger.objects.filter(customer__store=store).delete()
            Invoice.objects.filter(store=store).delete()
            Customer.objects.filter(store=store).delete()
            Batch.objects.filter(product__store=store).delete()
            Product.objects.filter(store=store).delete()
            Category.objects.filter(store=store).delete()
            UpiPaymentSession.objects.filter(store=store).delete()
            store.delete()
        if user is not None and not user.is_superuser and user.username.lower() != 'admin':
            user.delete()


@user_passes_test(is_admin)
@require_http_methods(["POST"])
def api_admin_verify_kyc(request, store_id):
    """Admin approve or mark failed KYC status for a shopkeeper store."""
    store = get_object_or_404(StoreProfile, id=store_id)
    status = request.POST.get('status', 'VERIFIED').upper()
    if status == 'REJECTED':
        status = 'FAILED'
    if status not in ('VERIFIED', 'PENDING', 'FAILED'):
        status = 'FAILED'
    reason = request.POST.get('failure_reason', '').strip()

    old_kyc_status = store.kyc_status
    store.kyc_status = status
    if status == 'VERIFIED':
        store.kyc_failure_reason = ''
        store.kyc_verified_at = timezone.now()
    elif status == 'FAILED':
        store.kyc_failure_reason = reason or store.kyc_failure_reason or 'Marked as failed during Admin KYC review.'
    store.save()
    record_activity(
        store, request.user, 'KYC_STATUS_CHANGE', 'StoreProfile', store.id,
        old_value={'kyc_status': old_kyc_status},
        new_value={'kyc_status': store.kyc_status, 'reason': store.kyc_failure_reason},
        request=request,
    )

    next_url = request.POST.get('next', '').strip()
    if next_url == 'kyc_review':
        return redirect('admin_kyc_review')
    return redirect('admin_dashboard')


@user_passes_test(is_admin)
@require_http_methods(["POST"])
def api_admin_delete_user(request, user_id):
    """Admin delete a single non-admin shopkeeper user and their store."""
    usr = get_object_or_404(User, id=user_id)
    if usr.is_superuser or usr.username.lower() == 'admin':
        messages.error(request, 'Cannot delete Super Admin account.')
        return redirect('admin_dashboard')

    username = usr.username
    store = getattr(usr, 'store', None)
    _delete_user_and_store_cascade(user=usr, store=store)
    messages.success(request, f'Removed user "{username}" and all associated store data.')
    return redirect('admin_dashboard')


@user_passes_test(is_admin)
@require_http_methods(["POST"])
def api_admin_delete_all_users(request):
    """Admin delete all non-admin shopkeeper users and their stores."""
    non_admin_users = list(User.objects.filter(is_superuser=False).exclude(username__iexact='admin').select_related('store'))
    removed_count = 0
    for usr in non_admin_users:
        store = getattr(usr, 'store', None)
        _delete_user_and_store_cascade(user=usr, store=store)
        removed_count += 1

    # Also clean up any orphaned non-admin stores (keeping id=1 Super Admin portal store)
    orphaned_stores = list(StoreProfile.objects.filter(owner__isnull=True).exclude(id=1))
    for st in orphaned_stores:
        _delete_user_and_store_cascade(user=None, store=st)

    messages.success(request, f'Removed {removed_count} user account(s). Any new user login/registration will appear here with full details.')
    return redirect('admin_dashboard')


# ==========================================
# POS & BILLING VIEWS (UNIVERSAL MULTI-STORE)
# ==========================================

def landing_page_view(request):
    """Sleek SaaS Public Landing Page."""
    store = get_user_store(request) if request.user.is_authenticated else None
    return render(request, 'landing.html', {'store': store})


@login_required
@ensure_csrf_cookie
def pos_view(request):
    """Render POS Billing interface for logged-in shopkeeper."""
    store = get_user_store(request)
    categories = Category.objects.filter(store=store)
    rzp_id, rzp_secret = _get_razorpay_credentials(store)
    paytm_mid, paytm_key, paytm_staging = _get_paytm_credentials(store)
    active_gateway = _get_active_gateway(store)
    context = {
        'store': store,
        'categories': categories,
        'payment_modes': Invoice.PAYMENT_MODES,
        'active_gateway': active_gateway,
        'has_paytm': bool(paytm_mid and paytm_key),
        'paytm_mid': paytm_mid,
        'paytm_is_staging': paytm_staging,
        'has_razorpay': bool(rzp_id and rzp_secret),
        'razorpay_key_id': rzp_id,
    }
    return render(request, 'pos.html', context)


@login_required
def api_product_search(request):
    """
    High-Speed Product & Barcode Search API.
    Supports ?preload=1 to warm the POS client-side barcode cache on page load.
    """
    store = get_user_store(request)
    query = request.GET.get('q', '').strip()
    preload = request.GET.get('preload') == '1'

    if preload:
        products_qs = Product.objects.filter(store=store, is_active=True).prefetch_related('batches')[:500]
    elif not query:
        return JsonResponse({'products': []})
    else:
        products_qs = Product.objects.filter(store=store, is_active=True).filter(
            Q(sku__iexact=query) | Q(name__icontains=query)
        ).prefetch_related('batches')[:20]

    results = []
    for prod in products_qs:
        active_batches = [
            {
                'id': b.id,
                'batch_number': b.batch_number,
                'mfg_date': b.mfg_date.strftime('%Y-%m-%d') if b.mfg_date else None,
                'expiry_date': b.expiry_date.strftime('%Y-%m-%d') if b.expiry_date else None,
                'cost_price': float(b.cost_price),
                'selling_price': float(b.selling_price),
                'mrp': float(b.mrp),
                'stock': b.current_stock,
                'is_expiring_soon': b.is_expiring_soon,
            }
            for b in prod.batches.filter(current_stock__gt=0).order_by('expiry_date', 'created_at')
        ]

        default_batch = active_batches[0] if active_batches else None
        selling_price = default_batch['selling_price'] if default_batch else 0.0
        mrp = default_batch['mrp'] if default_batch else 0.0

        results.append({
            'id': prod.id,
            'sku': prod.sku,
            'name': prod.name,
            'unit': prod.unit,
            'pack_size': float(prod.effective_pack_size),
            'hsn_code': prod.hsn_code,
            'gst_rate': float(prod.gst_rate),
            'total_stock': int(prod.total_packs) if prod.effective_pack_size > 1 else prod.total_stock,
            'raw_stock': prod.total_stock,
            'is_low_stock': prod.is_low_stock,
            'selling_price': selling_price,
            'mrp': mrp,
            'batches': active_batches,
        })

    return JsonResponse({'products': results})


def _create_invoice_from_payload(store, data, user=None):
    """
    Create an Invoice atomically and idempotently from a checkout payload.
    Shared by POS checkout and the automated Razorpay webhook handler.
    """
    client_invoice_id = str(data.get('client_invoice_id') or uuid.uuid4())

    with transaction.atomic():
        existing_invoice = Invoice.objects.select_for_update().filter(
            store=store, client_invoice_id=client_invoice_id
        ).first()
        if existing_invoice:
            return existing_invoice, True

        items_data = data.get('items', [])
        if not items_data:
            raise ValueError('Cannot process invoice with empty cart')

        customer_phone = str(data.get('customer_phone', '')).strip()
        customer_name = str(data.get('customer_name', 'Walk-in Customer')).strip()
        payment_mode = str(data.get('payment_mode', 'CASH')).strip().upper()
        discount_amount = Decimal(str(data.get('discount_amount', 0) or 0))
        is_gst = bool(data.get('is_gst', True))
        synced_from_offline = bool(data.get('synced_from_offline', False))
        payment_id = str(data.get('payment_id') or '').strip()

        # If a verified UPI session exists for this client_invoice_id, pull its gateway payment_id
        upi_session = UpiPaymentSession.objects.select_for_update().filter(
            store=store, client_invoice_id=client_invoice_id
        ).first()
        if upi_session and upi_session.razorpay_payment_id and not payment_id:
            payment_id = upi_session.razorpay_payment_id

        customer = None
        if customer_phone:
            customer, _ = Customer.objects.get_or_create(
                store=store,
                phone=customer_phone,
                defaults={'name': customer_name or 'Valued Customer'}
            )

        today_str = timezone.now().strftime('%Y%m%d')
        daily_count = Invoice.objects.filter(store=store, created_at__date=timezone.now().date()).count() + 1
        invoice_number = f"INV-{today_str}-{daily_count:04d}"

        invoice = Invoice.objects.create(
            store=store,
            client_invoice_id=client_invoice_id,
            invoice_number=invoice_number,
            customer=customer,
            payment_mode=payment_mode,
            discount_amount=discount_amount,
            is_gst=is_gst,
            synced_from_offline=synced_from_offline,
            created_by=user if (user and getattr(user, 'is_authenticated', False)) else None,
        )

        calculated_subtotal = Decimal('0.00')
        calculated_tax = Decimal('0.00')
        calculated_grand_total = Decimal('0.00')

        for item in items_data:
            product_id = item['product_id']
            quantity = int(item['quantity'])
            batch_id = item.get('batch_id')

            product = Product.objects.get(id=product_id, store=store)
            # Convert sold packs/bottles into raw stock units (e.g. 1 bottle * 100 ml = 100 ml)
            deduct_units = max(1, int((Decimal(quantity) * product.effective_pack_size).quantize(Decimal('1'))))

            batch = None
            if batch_id:
                batch = Batch.objects.select_for_update().get(id=batch_id, product=product)
            else:
                batch = Batch.objects.select_for_update().filter(
                    product=product, current_stock__gte=deduct_units
                ).order_by('expiry_date', 'created_at').first()

            if not batch or batch.current_stock < deduct_units:
                avail_packs = int(Decimal(batch.current_stock) / product.effective_pack_size) if batch else 0
                raise ValueError(f"Insufficient stock for {product.name}. Available: {avail_packs} {product.unit}")

            unit_price = Decimal(str(item['unit_price'])) if item.get('unit_price') is not None else batch.selling_price
            batch.current_stock -= deduct_units
            batch.save()

            gst_rate = product.gst_rate if is_gst else Decimal('0.00')
            line_raw_total = unit_price * quantity

            if is_gst and gst_rate > 0:
                item_tax = line_raw_total * (gst_rate / (Decimal('100.00') + gst_rate))
            else:
                item_tax = Decimal('0.00')

            calculated_subtotal += line_raw_total - item_tax
            calculated_tax += item_tax
            calculated_grand_total += line_raw_total

            InvoiceItem.objects.create(
                invoice=invoice,
                product=product,
                batch=batch,
                quantity=quantity,
                unit_price=unit_price,
                cost_price=batch.cost_price,
                gst_rate=gst_rate,
                tax_amount=item_tax,
                total_amount=line_raw_total
            )

        final_grand_total = max(Decimal('0.00'), calculated_grand_total - discount_amount)
        invoice.subtotal = calculated_subtotal
        invoice.tax_amount = calculated_tax
        invoice.grand_total = final_grand_total

        if payment_mode == 'KHATA':
            if not customer:
                raise ValueError("Customer phone number is required for Digital Khata billing.")

            invoice.amount_paid = Decimal('0.00')
            invoice.khata_amount = final_grand_total
            invoice.status = 'PENDING'
            invoice.payment_id = payment_id or f"KHATA-{invoice.invoice_number}"
            invoice.payment_timestamp = None

            customer.khata_balance = F('khata_balance') + final_grand_total
            customer.save()
            customer.refresh_from_db()

            KhataLedger.objects.create(
                customer=customer,
                entry_type='DEBIT',
                amount=final_grand_total,
                invoice=invoice,
                payment_mode='KHATA',
                notes=f"Invoice #{invoice.invoice_number} Udhaari",
                created_by=user if (user and getattr(user, 'is_authenticated', False)) else None,
            )
        else:
            invoice.amount_paid = final_grand_total
            invoice.khata_amount = Decimal('0.00')
            invoice.status = 'PAID'
            invoice.payment_id = payment_id or f"{payment_mode}-{invoice.invoice_number}"
            invoice.payment_timestamp = (upi_session.paid_at if (upi_session and upi_session.paid_at) else timezone.now())

        invoice.save()

        if upi_session and not upi_session.invoice_id:
            upi_session.invoice = invoice
            upi_session.save(update_fields=['invoice'])

        # Link any unlinked manual audit log created just before invoice generation
        ManualPaymentAuditLog.objects.filter(
            store=store, client_invoice_id=client_invoice_id, invoice__isnull=True
        ).update(invoice=invoice)

        # Save ActivityLog for bill creation (and Khata debit if on credit)
        record_activity(
            store, user, 'BILL_CREATED', 'Invoice', invoice.id,
            new_value={
                'invoice_number': invoice.invoice_number,
                'grand_total': str(invoice.grand_total),
                'payment_mode': invoice.payment_mode,
                'status': invoice.status,
                'payment_id': invoice.payment_id,
            },
        )
        if payment_mode == 'KHATA' and customer:
            record_activity(
                store, user, 'KHATA_DEBIT', 'Customer', customer.id,
                old_value={'khata_balance': str(customer.khata_balance - final_grand_total)},
                new_value={'khata_balance': str(customer.khata_balance), 'invoice_number': invoice.invoice_number},
            )

        return invoice, False


@login_required
@require_http_methods(["POST"])
def api_create_invoice(request):
    """
    Atomic POS Checkout API with stock deduction scoped per store.
    """
    store = get_user_store(request)

    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON format'}, status=400)

    today = timezone.localdate()
    if _is_day_locked(store, today):
        owner_password = str(data.get('owner_password') or '')
        if not _verify_owner_password(request, store, owner_password):
            return JsonResponse({
                'error': f'Daily closing report for {today} is locked. Enter owner password to modify/create bills for this day.'
            }, status=403)
        record_activity(
            store, request.user, 'LOCKED_DAY_BILL_OVERRIDE', 'DailyClosingReport', str(today),
            new_value={'client_invoice_id': data.get('client_invoice_id', ''), 'action': 'new_bill_on_locked_day'},
            request=request,
        )

    try:
        invoice, was_idempotent = _create_invoice_from_payload(store, data, user=request.user)
        return JsonResponse({
            'success': True,
            'idempotent': was_idempotent,
            'invoice_id': invoice.id,
            'invoice_number': invoice.invoice_number,
            'grand_total': float(invoice.grand_total),
            'payment_mode': invoice.payment_mode,
            'payment_id': invoice.payment_id,
            'payment_timestamp': invoice.payment_timestamp.isoformat() if invoice.payment_timestamp else None,
            'status': invoice.status,
            'customer_khata_balance': float(invoice.customer.khata_balance) if invoice.customer else 0.0,
            'message': 'Invoice previously synced' if was_idempotent else 'Invoice generated successfully'
        })
    except ValueError as ve:
        return JsonResponse({'error': str(ve)}, status=400)
    except Exception as e:
        return JsonResponse({'error': f'Transaction failed: {str(e)}'}, status=500)


def _get_paytm_credentials(store):
    """Return (mid, merchant_key, is_staging) from store profile or environment variables."""
    mid = (getattr(store, 'paytm_mid', '') or '').strip() or os.environ.get('PAYTM_MID', '').strip()
    merchant_key = (getattr(store, 'paytm_merchant_key', '') or '').strip() or os.environ.get('PAYTM_MERCHANT_KEY', '').strip()
    env_staging = os.environ.get('PAYTM_IS_STAGING', '').strip().lower() == 'true'
    is_staging = bool(getattr(store, 'paytm_is_staging', False) or env_staging)
    return mid, merchant_key, is_staging


def _get_razorpay_credentials(store):
    """Return (key_id, key_secret) from store profile or environment variables."""
    key_id = (getattr(store, 'razorpay_key_id', '') or '').strip() or os.environ.get('RAZORPAY_KEY_ID', '').strip()
    key_secret = (getattr(store, 'razorpay_key_secret', '') or '').strip() or os.environ.get('RAZORPAY_KEY_SECRET', '').strip()
    return key_id, key_secret


def _get_active_gateway(store):
    """Determine active automatic payment gateway: PAYTM, RAZORPAY, or NONE."""
    selected = (getattr(store, 'payment_gateway', '') or 'NONE').upper()
    paytm_mid, paytm_key, _ = _get_paytm_credentials(store)
    rzp_id, rzp_secret = _get_razorpay_credentials(store)

    if selected == 'PAYTM' and paytm_mid and paytm_key:
        return 'PAYTM'
    if selected == 'RAZORPAY' and rzp_id and rzp_secret:
        return 'RAZORPAY'
    if selected == 'NONE':
        if paytm_mid and paytm_key:
            return 'PAYTM'
        if rzp_id and rzp_secret:
            return 'RAZORPAY'
    return 'NONE'


def _get_paytm_checksum():
    """Import PaytmChecksum utility regardless of module casing."""
    try:
        import paytmchecksum
        return paytmchecksum
    except ImportError:
        import PaytmChecksum
        return PaytmChecksum


def _paytm_post(base_url, path, payload):
    """Send JSON POST request to Paytm Payment Services API."""
    url = f"{base_url}{path}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'User-Agent': 'VyaparSetu-POS/1.0'},
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as err:
        raw_body = err.read().decode('utf-8', errors='replace')
        try:
            err_json = json.loads(raw_body)
        except Exception:
            err_json = {'body': {'resultInfo': {'resultMsg': raw_body or str(err)}}}
        return err.code, err_json


def _qr_data_to_data_uri(qr_data):
    """Render raw UPI qrData string into a base64 PNG data URI."""
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(qr_data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    b64 = base64.b64encode(buffer.getvalue()).decode('ascii')
    return f"data:image/png;base64,{b64}"


def _razorpay_request(method, path, key_id, key_secret, payload=None):
    """Perform an authenticated HTTP request to Razorpay REST API using stdlib."""
    url = f"https://api.razorpay.com{path}"
    auth_token = base64.b64encode(f"{key_id}:{key_secret}".encode('utf-8')).decode('ascii')
    headers = {
        'Authorization': f'Basic {auth_token}',
        'Content-Type': 'application/json',
        'User-Agent': 'VyaparSetu-POS/1.0',
    }
    data = json.dumps(payload).encode('utf-8') if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            return resp.status, json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as err:
        raw_body = err.read().decode('utf-8', errors='replace')
        try:
            err_json = json.loads(raw_body)
        except Exception:
            err_json = {'error': {'description': raw_body or str(err)}}
        return err.code, err_json


@login_required
@require_http_methods(["POST"])
def api_save_payment_settings(request):
    """Save store UPI ID and Paytm / Razorpay API credentials for automatic QR detection."""
    store = get_user_store(request)
    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON payload'}, status=400)

    upi_id = data.get('upi_id', '').strip()
    gateway = data.get('payment_gateway', '').strip().upper()
    if gateway not in ('NONE', 'PAYTM', 'RAZORPAY'):
        gateway = store.payment_gateway or 'NONE'

    paytm_mid = data.get('paytm_mid', '').strip()
    paytm_merchant_key = data.get('paytm_merchant_key', '').strip()
    paytm_is_staging = bool(data.get('paytm_is_staging', False))

    razorpay_key_id = data.get('razorpay_key_id', '').strip()
    razorpay_key_secret = data.get('razorpay_key_secret', '').strip()
    clear_gateway = bool(data.get('clear_gateway', data.get('clear_razorpay', False)))

    if upi_id:
        store.upi_id = upi_id

    if clear_gateway:
        store.payment_gateway = 'NONE'
        store.paytm_mid = ''
        store.paytm_merchant_key = ''
        store.paytm_is_staging = False
        store.razorpay_key_id = ''
        store.razorpay_key_secret = ''
    else:
        store.payment_gateway = gateway
        store.paytm_is_staging = paytm_is_staging
        if paytm_mid:
            store.paytm_mid = paytm_mid
        if paytm_merchant_key:
            store.paytm_merchant_key = paytm_merchant_key
        if razorpay_key_id:
            store.razorpay_key_id = razorpay_key_id
        if razorpay_key_secret:
            store.razorpay_key_secret = razorpay_key_secret

    store.save()
    active_gw = _get_active_gateway(store)
    return JsonResponse({
        'success': True,
        'active_gateway': active_gw,
        'upi_id': store.upi_id,
        'message': f"Payment settings saved ({active_gw if active_gw != 'NONE' else 'Manual UPI'})!"
    })


@login_required
@require_http_methods(["POST"])
def api_create_upi_qr_session(request):
    """
    Create a dynamic Paytm or Razorpay UPI QR session if credentials are configured,
    or return fallback static-VPA QR URL for manual confirmation.
    """
    store = get_user_store(request)
    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON payload'}, status=400)

    amount = _parse_decimal(data.get('amount'), '0.00')
    if amount <= Decimal('0.00'):
        return JsonResponse({'error': 'Amount must be greater than 0'}, status=400)

    client_invoice_id = str(data.get('client_invoice_id') or uuid.uuid4())
    active_gateway = _get_active_gateway(store)

    if active_gateway == 'PAYTM':
        mid, merchant_key, is_staging = _get_paytm_credentials(store)
        base_url = "https://securestage.paytmpayments.com" if is_staging else "https://secure.paytmpayments.com"
        order_id = f"VS_{store.id}_{int(timezone.now().timestamp())}_{uuid.uuid4().hex[:6].upper()}"
        body = {
            'mid': mid,
            'orderId': order_id,
            'amount': f"{amount:.2f}",
            'businessType': 'UPI_QR_CODE',
            'posId': f"POS_{store.id}",
            'displayName': (store.name or 'VyaparSetu Store')[:50],
            'orderDetails': f"POS Bill #{order_id}",
        }
        try:
            checksum_mod = _get_paytm_checksum()
            body_str = json.dumps(body, separators=(',', ':'))
            signature = checksum_mod.generateSignature(body_str, merchant_key)
        except Exception as exc:
            return JsonResponse({'error': f'Paytm checksum error: {str(exc)}'}, status=500)

        envelope = {
            'head': {
                'version': 'v1',
                'channelId': 'WEB',
                'signature': signature,
            },
            'body': body,
        }

        try:
            status_code, resp_data = _paytm_post(base_url, '/paymentservices/qr/create', envelope)
        except Exception as exc:
            return JsonResponse({'error': f'Could not reach Paytm API: {str(exc)}'}, status=502)

        resp_body = resp_data.get('body') or {}
        result_info = resp_body.get('resultInfo') or {}
        result_status = str(result_info.get('resultStatus') or '').upper()
        if status_code not in (200, 201) or result_status not in ('SUCCESS', 'S'):
            err_msg = result_info.get('resultMsg') or 'Paytm rejected QR creation. Check your MID & Merchant Key.'
            return JsonResponse({'error': err_msg}, status=400)

        qr_code_id = resp_body.get('qrCodeId') or order_id
        image_b64 = resp_body.get('image') or ''
        qr_data = resp_body.get('qrData') or ''
        if image_b64:
            image_url = image_b64 if image_b64.startswith('data:') else f"data:image/png;base64,{image_b64}"
        elif qr_data:
            image_url = _qr_data_to_data_uri(qr_data)
        else:
            return JsonResponse({'error': 'Paytm did not return QR image or qrData.'}, status=400)

        UpiPaymentSession.objects.create(
            store=store,
            gateway='PAYTM',
            qr_id=qr_code_id,
            order_id=order_id,
            client_invoice_id=client_invoice_id,
            amount=amount,
            status='PENDING',
        )

        return JsonResponse({
            'success': True,
            'mode': 'paytm',
            'gateway': 'PAYTM',
            'qr_id': qr_code_id,
            'order_id': order_id,
            'image_url': image_url,
            'amount': float(amount),
            'client_invoice_id': client_invoice_id,
        })

    if active_gateway == 'RAZORPAY':
        key_id, key_secret = _get_razorpay_credentials(store)
        amount_paise = int((amount * Decimal('100')).quantize(Decimal('1')))
        close_by = int(timezone.now().timestamp()) + 900
        cart_payload = data.get('cart_payload')
        pending_cart_json = json.dumps(cart_payload) if cart_payload else ''
        qr_payload = {
            'type': 'upi_qr',
            'name': (store.name or 'VyaparSetu Store')[:80],
            'usage': 'single_use',
            'fixed_amount': True,
            'payment_amount': amount_paise,
            'description': f"Bill payment for {(store.name or 'Store')[:60]}",
            'close_by': close_by,
            'notes': {
                'store_id': str(store.id),
                'client_invoice_id': client_invoice_id,
            }
        }

        try:
            status_code, resp_data = _razorpay_request('POST', '/v1/payments/qr_codes', key_id, key_secret, qr_payload)
        except Exception as exc:
            return JsonResponse({'error': f'Could not reach Razorpay API: {str(exc)}'}, status=502)

        qr_id = resp_data.get('id') if status_code in (200, 201) else None
        image_url = resp_data.get('image_url') or ''
        payment_link_url = ''

        # Fallback to Razorpay Payment Link (works on every Razorpay test-mode account)
        if not qr_id:
            plink_payload = {
                'amount': amount_paise,
                'currency': 'INR',
                'description': f"Bill payment for {(store.name or 'Store')[:60]}",
                'expire_by': close_by + 120,
                'notes': {
                    'store_id': str(store.id),
                    'client_invoice_id': client_invoice_id,
                }
            }
            try:
                p_status, p_data = _razorpay_request('POST', '/v1/payment_links', key_id, key_secret, plink_payload)
            except Exception as exc:
                return JsonResponse({'error': f'Could not reach Razorpay API: {str(exc)}'}, status=502)

            if p_status not in (200, 201) or not p_data.get('id'):
                err_msg = (
                    (p_data.get('error') or {}).get('description')
                    or (resp_data.get('error') or {}).get('description')
                    or 'Razorpay rejected QR/Payment Link creation. Check your Key ID & Secret.'
                )
                return JsonResponse({'error': err_msg}, status=400)

            qr_id = p_data['id']
            payment_link_url = p_data.get('short_url') or ''
            image_url = _qr_data_to_data_uri(payment_link_url)

        UpiPaymentSession.objects.create(
            store=store,
            gateway='RAZORPAY',
            qr_id=qr_id,
            client_invoice_id=client_invoice_id,
            amount=amount,
            status='PENDING',
            image_url=image_url if not image_url.startswith('data:') else '',
            payment_link_url=payment_link_url,
            pending_cart_json=pending_cart_json,
        )

        return JsonResponse({
            'success': True,
            'mode': 'razorpay',
            'gateway': 'RAZORPAY',
            'qr_id': qr_id,
            'image_url': image_url,
            'payment_link_url': payment_link_url,
            'amount': float(amount),
            'client_invoice_id': client_invoice_id,
        })

    return JsonResponse({
        'success': True,
        'mode': 'manual_upi',
        'gateway': 'NONE',
        'qr_id': None,
        'image_url': f"/api/pos/upi-qr/?amount={amount:.2f}&t={int(timezone.now().timestamp() * 1000)}",
        'amount': float(amount),
        'client_invoice_id': client_invoice_id,
    })


@login_required
def api_check_upi_qr_status(request):
    """Poll payment status for an active Paytm or Razorpay UPI QR session."""
    store = get_user_store(request)
    qr_id = request.GET.get('qr_id', '').strip()
    if not qr_id:
        return JsonResponse({'error': 'qr_id is required'}, status=400)

    session = UpiPaymentSession.objects.filter(store=store, qr_id=qr_id).first()
    if not session:
        return JsonResponse({'error': 'QR session not found'}, status=404)

    if session.status == 'PAID':
        return JsonResponse({
            'paid': True,
            'status': 'PAID',
            'payment_id': session.razorpay_payment_id,
            'vpa': session.customer_vpa,
            'invoice_id': session.invoice_id,
            'invoice_number': session.invoice.invoice_number if session.invoice else None,
        })
    if session.status in ('FAILED', 'EXPIRED'):
        return JsonResponse({
            'paid': False,
            'status': session.status,
            'failure_reason': session.failure_reason,
        })

    if session.gateway == 'PAYTM':
        mid, merchant_key, is_staging = _get_paytm_credentials(store)
        if not (mid and merchant_key):
            return JsonResponse({'paid': False, 'status': session.status})
        base_url = "https://securestage.paytmpayments.com" if is_staging else "https://secure.paytmpayments.com"
        body = {
            'mid': mid,
            'orderId': session.order_id or session.qr_id,
        }
        try:
            checksum_mod = _get_paytm_checksum()
            body_str = json.dumps(body, separators=(',', ':'))
            signature = checksum_mod.generateSignature(body_str, merchant_key)
            envelope = {
                'head': {'signature': signature},
                'body': body,
            }
            status_code, resp_data = _paytm_post(base_url, '/v3/order/status', envelope)
            if status_code == 200:
                resp_body = resp_data.get('body') or {}
                result_status = str((resp_body.get('resultInfo') or {}).get('resultStatus') or '').upper()
                if result_status == 'TXN_SUCCESS':
                    session.status = 'PAID'
                    session.razorpay_payment_id = resp_body.get('txnId') or resp_body.get('bankTxnId') or ''
                    session.customer_vpa = resp_body.get('paymentMode') or 'Paytm UPI'
                    session.paid_at = timezone.now()
                    session.save(update_fields=['status', 'razorpay_payment_id', 'customer_vpa', 'paid_at'])
                    return JsonResponse({
                        'paid': True,
                        'status': 'PAID',
                        'payment_id': session.razorpay_payment_id,
                        'vpa': session.customer_vpa,
                    })
                elif result_status == 'TXN_FAILURE':
                    session.status = 'FAILED'
                    session.failure_reason = (resp_body.get('resultInfo') or {}).get('resultMsg') or 'Payment failed.'
                    session.save(update_fields=['status', 'failure_reason'])
                    return JsonResponse({'paid': False, 'status': 'FAILED', 'failure_reason': session.failure_reason})
        except Exception:
            pass
        return JsonResponse({'paid': False, 'status': session.status})

    key_id, key_secret = _get_razorpay_credentials(store)
    if not (key_id and key_secret):
        return JsonResponse({'paid': False, 'status': session.status})

    try:
        # Handle Razorpay Payment Links (plink_...)
        if qr_id.startswith('plink_'):
            p_status, p_obj = _razorpay_request('GET', f'/v1/payment_links/{qr_id}', key_id, key_secret)
            if p_status == 200:
                plink_state = str(p_obj.get('status') or '').lower()
                if plink_state == 'paid':
                    payments_list = p_obj.get('payments') or []
                    pay_id = payments_list[0].get('payment_id', '') if payments_list else ''
                    session.status = 'PAID'
                    session.razorpay_payment_id = pay_id or session.razorpay_payment_id
                    session.paid_at = timezone.now()
                    session.save(update_fields=['status', 'razorpay_payment_id', 'paid_at'])
                    return JsonResponse({
                        'paid': True,
                        'status': 'PAID',
                        'payment_id': session.razorpay_payment_id,
                        'vpa': session.customer_vpa,
                    })
                if plink_state == 'expired':
                    session.status = 'EXPIRED'
                    session.save(update_fields=['status'])
                    return JsonResponse({'paid': False, 'status': 'EXPIRED'})
                if plink_state == 'cancelled':
                    session.status = 'FAILED'
                    session.failure_reason = 'Payment link was cancelled.'
                    session.save(update_fields=['status', 'failure_reason'])
                    return JsonResponse({'paid': False, 'status': 'FAILED', 'failure_reason': session.failure_reason})
            return JsonResponse({'paid': False, 'status': session.status})

        status_code, resp_data = _razorpay_request('GET', f'/v1/payments/qr_codes/{qr_id}/payments', key_id, key_secret)
        if status_code == 200:
            for payment in resp_data.get('items', []):
                p_status = payment.get('status')
                if p_status in ('captured', 'authorized'):
                    session.status = 'PAID'
                    session.razorpay_payment_id = payment.get('id', '')
                    session.customer_vpa = payment.get('vpa', '') or ''
                    session.paid_at = timezone.now()
                    session.save(update_fields=['status', 'razorpay_payment_id', 'customer_vpa', 'paid_at'])
                    return JsonResponse({
                        'paid': True,
                        'status': 'PAID',
                        'payment_id': session.razorpay_payment_id,
                        'vpa': session.customer_vpa,
                    })
                if p_status == 'failed':
                    session.status = 'FAILED'
                    session.failure_reason = payment.get('error_description') or 'UPI payment failed.'
                    session.save(update_fields=['status', 'failure_reason'])
                    return JsonResponse({'paid': False, 'status': 'FAILED', 'failure_reason': session.failure_reason})

        qr_code_status, qr_obj = _razorpay_request('GET', f'/v1/payments/qr_codes/{qr_id}', key_id, key_secret)
        if qr_code_status == 200:
            expected_paise = int((session.amount * Decimal('100')).quantize(Decimal('1')))
            received_paise = int(qr_obj.get('payments_amount_received') or 0)
            if qr_obj.get('status') == 'closed' and received_paise >= expected_paise:
                session.status = 'PAID'
                session.paid_at = timezone.now()
                session.save(update_fields=['status', 'paid_at'])
                return JsonResponse({
                    'paid': True,
                    'status': 'PAID',
                    'payment_id': session.razorpay_payment_id,
                    'vpa': session.customer_vpa,
                })
            if qr_obj.get('status') == 'closed' and received_paise == 0:
                session.status = 'EXPIRED'
                session.save(update_fields=['status'])
                return JsonResponse({'paid': False, 'status': 'EXPIRED'})
    except Exception:
        pass

    return JsonResponse({'paid': False, 'status': session.status})


@csrf_exempt
@require_http_methods(["POST"])
def api_paytm_webhook(request):
    """Optional Paytm callback/webhook endpoint for instant TXN_SUCCESS updates."""
    try:
        if request.content_type and 'json' in request.content_type:
            payload = json.loads(request.body.decode('utf-8') or '{}')
            body = payload.get('body') or payload
        else:
            body = request.POST.dict()
    except Exception:
        return JsonResponse({'error': 'Invalid payload'}, status=400)

    order_id = body.get('ORDERID') or body.get('orderId') or ''
    status = str(body.get('STATUS') or (body.get('resultInfo') or {}).get('resultStatus') or '').upper()
    if order_id and status == 'TXN_SUCCESS':
        session = UpiPaymentSession.objects.filter(order_id=order_id, gateway='PAYTM').first()
        if session and session.status != 'PAID':
            _, merchant_key, _ = _get_paytm_credentials(session.store)
            checksum = body.get('CHECKSUMHASH') or ''
            if checksum and merchant_key:
                try:
                    verify_params = {k: v for k, v in body.items() if k != 'CHECKSUMHASH'}
                    if not _get_paytm_checksum().verifySignature(verify_params, merchant_key, checksum):
                        return JsonResponse({'error': 'Invalid checksum'}, status=400)
                except Exception:
                    return JsonResponse({'error': 'Checksum verification failed'}, status=400)
            session.status = 'PAID'
            session.razorpay_payment_id = body.get('TXNID') or body.get('txnId') or ''
            session.customer_vpa = body.get('PAYMENTMODE') or 'Paytm UPI'
            session.paid_at = timezone.now()
            session.save(update_fields=['status', 'razorpay_payment_id', 'customer_vpa', 'paid_at'])

    return JsonResponse({'status': 'ok'})


@csrf_exempt
@require_http_methods(["POST"])
def api_razorpay_webhook(request):
    """
    Idempotent Razorpay webhook endpoint.
    Verifies X-Razorpay-Signature, confirms payment, and avoids duplicate bills.
    """
    webhook_secret = os.environ.get('RAZORPAY_WEBHOOK_SECRET', '').strip()
    if webhook_secret:
        signature = request.headers.get('X-Razorpay-Signature', '')
        expected_sig = hmac.new(webhook_secret.encode('utf-8'), request.body, hashlib.sha256).hexdigest()
        if not signature or not hmac.compare_digest(signature, expected_sig):
            return JsonResponse({'error': 'Invalid webhook signature'}, status=400)

    try:
        event = json.loads(request.body.decode('utf-8') or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)

    event_name = event.get('event', '')
    event_id = str(request.headers.get('X-Razorpay-Event-Id') or event.get('event_id') or '')
    payload = event.get('payload', {})
    qr_entity = (payload.get('qr_code') or {}).get('entity') or {}
    plink_entity = (payload.get('payment_link') or {}).get('entity') or {}
    payment_entity = (payload.get('payment') or {}).get('entity') or {}
    notes = payment_entity.get('notes') or qr_entity.get('notes') or plink_entity.get('notes') or {}

    qr_id = qr_entity.get('id') or plink_entity.get('id') or payment_entity.get('qr_code_id') or notes.get('qr_id') or ''
    client_inv_id = str(notes.get('client_invoice_id') or '')

    with transaction.atomic():
        session = None
        if qr_id:
            session = UpiPaymentSession.objects.select_for_update().filter(qr_id=qr_id).first()
        if not session and client_inv_id:
            session = UpiPaymentSession.objects.select_for_update().filter(client_invoice_id=client_inv_id).first()

        if not session:
            return JsonResponse({'status': 'ignored', 'reason': 'No matching UPI session'})

        # Idempotent guard: already processed this event or already paid + invoiced
        if event_id and session.webhook_event_id == event_id:
            return JsonResponse({'status': 'ok', 'idempotent': True})

        if event_name in ('qr_code.credited', 'payment_link.paid', 'payment.captured'):
            if session.status == 'PAID' and session.invoice_id:
                return JsonResponse({'status': 'ok', 'idempotent': True, 'invoice_id': session.invoice_id})

            session.status = 'PAID'
            session.razorpay_payment_id = payment_entity.get('id', '') or session.razorpay_payment_id
            session.customer_vpa = payment_entity.get('vpa', '') or session.customer_vpa
            session.paid_at = session.paid_at or timezone.now()
            if event_id:
                session.webhook_event_id = event_id
            session.save()

            # Auto-create the invoice idempotently if cart payload was stored on the session
            if not session.invoice_id and session.pending_cart_json:
                try:
                    cart_data = json.loads(session.pending_cart_json)
                    cart_data['client_invoice_id'] = session.client_invoice_id
                    cart_data['payment_id'] = session.razorpay_payment_id
                    cart_data['payment_mode'] = 'UPI'
                    invoice, _ = _create_invoice_from_payload(session.store, cart_data, user=session.store.owner)
                    session.invoice = invoice
                    session.save(update_fields=['invoice'])
                except Exception:
                    pass

        elif event_name == 'payment.failed':
            if session.status != 'PAID':
                session.status = 'FAILED'
                session.failure_reason = payment_entity.get('error_description') or 'Payment failed at gateway.'
                if event_id:
                    session.webhook_event_id = event_id
                session.save(update_fields=['status', 'failure_reason', 'webhook_event_id'])

        elif event_name in ('qr_code.expired', 'qr_code.closed', 'payment_link.expired'):
            if session.status == 'PENDING':
                session.status = 'EXPIRED'
                if event_id:
                    session.webhook_event_id = event_id
                session.save(update_fields=['status', 'webhook_event_id'])

    return JsonResponse({'status': 'ok'})


@login_required
@require_http_methods(["POST"])
def api_upi_manual_confirm(request):
    """
    Owner-only manual fallback when gateway/webhook confirmation is delayed.
    Verifies the store owner's password and writes a ManualPaymentAuditLog entry.
    """
    store = get_user_store(request)
    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON payload'}, status=400)

    owner_password = str(data.get('owner_password', ''))
    reason = str(data.get('reason', '')).strip()
    client_invoice_id = str(data.get('client_invoice_id', '')).strip()
    amount = _parse_decimal(data.get('amount'), '0.00')
    qr_id = str(data.get('qr_id', '')).strip()

    if not owner_password:
        return JsonResponse({'error': 'Owner password is required for manual payment fallback.'}, status=400)
    if len(reason) < 3:
        return JsonResponse({'error': 'Please enter a short reason for the manual override audit log.'}, status=400)

    # Verify owner permission (store owner or superuser)
    if not _verify_owner_password(request, store, owner_password):
        return JsonResponse({'error': 'Owner authorization failed: incorrect password.'}, status=403)

    manual_ref = f"MANUAL-{uuid.uuid4().hex[:8].upper()}"
    with transaction.atomic():
        ManualPaymentAuditLog.objects.create(
            store=store,
            authorized_by=request.user,
            client_invoice_id=client_invoice_id,
            amount=amount,
            reason=reason,
            ip_address=_get_client_ip(request),
        )
        if qr_id:
            session = UpiPaymentSession.objects.filter(store=store, qr_id=qr_id).first()
            if session and session.status != 'PAID':
                session.status = 'PAID'
                session.razorpay_payment_id = manual_ref
                session.paid_at = timezone.now()
                session.save(update_fields=['status', 'razorpay_payment_id', 'paid_at'])

    record_activity(
        store, request.user, 'MANUAL_UPI_OVERRIDE', 'UpiPaymentSession', qr_id or client_invoice_id,
        new_value={'amount': str(amount), 'reason': reason, 'payment_id': manual_ref},
        request=request,
    )

    return JsonResponse({
        'success': True,
        'payment_id': manual_ref,
        'message': 'Owner override authorized and logged in audit trail.',
    })


@login_required
def api_generate_upi_qr(request):
    """
    Dynamic UPI QR Code Generator View.
    """
    store = get_user_store(request)
    amount = request.GET.get('amount', '0.00')
    upi_id = store.upi_id or 'shop@upi'
    store_name = store.name or 'Retail Store'

    try:
        amt_decimal = Decimal(amount)
    except Exception:
        amt_decimal = Decimal('0.00')

    encoded_name = urllib.parse.quote(store_name)
    upi_payload = f"upi://pay?pa={upi_id}&pn={encoded_name}&am={amt_decimal:.2f}&cu=INR"

    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(upi_payload)
    qr.make(fit=True)

    img = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    buffer.seek(0)

    return HttpResponse(buffer.getvalue(), content_type="image/png")


# ==========================================
# INVENTORY STOCK MANAGEMENT & EXCEL / CSV IMPORT
# ==========================================

def _parse_decimal(val, default='0.00'):
    """Safely parse numeric text (including currency symbols/commas) into Decimal."""
    if val is None:
        return Decimal(default)
    val_str = str(val).strip().replace(',', '')
    if not val_str:
        return Decimal(default)
    match = re.search(r'-?\d+(?:\.\d+)?', val_str)
    if not match:
        return Decimal(default)
    try:
        return Decimal(match.group(0))
    except (InvalidOperation, ValueError):
        return Decimal(default)


def _parse_int(val, default=0):
    """Safely parse numeric text into integer."""
    dec_val = _parse_decimal(val, str(default))
    try:
        return int(dec_val)
    except (ValueError, TypeError):
        return default


def _build_inventory_context(store, query='', category_id='', sort_by='newest', page_num=1):
    """Build inventory list context with unit-converted stock value, filtering, sorting & pagination."""
    categories = Category.objects.filter(store=store)
    all_products = list(
        Product.objects.filter(store=store, is_active=True)
        .select_related('category')
        .prefetch_related('batches')
        .order_by('-created_at')
    )

    total_stock_units = 0
    total_stock_cost = Decimal('0.00')
    low_stock_count = 0
    for prod in all_products:
        batches = list(prod.batches.all())
        prod_stock = sum(b.current_stock for b in batches)
        total_stock_units += prod_stock
        if prod.is_low_stock:
            low_stock_count += 1
        # Convert raw stock units (e.g. ml) into packs before multiplying by cost per pack
        total_stock_cost += prod.stock_cost_value()

    filtered = all_products
    if query:
        q_lower = query.lower()
        filtered = [
            p for p in filtered
            if q_lower in p.name.lower()
            or q_lower in p.sku.lower()
            or (p.category and q_lower in p.category.name.lower())
        ]

    if category_id:
        filtered = [p for p in filtered if str(p.category_id or '') == str(category_id)]

    if sort_by == 'name_asc':
        filtered.sort(key=lambda p: p.name.lower())
    elif sort_by == 'name_desc':
        filtered.sort(key=lambda p: p.name.lower(), reverse=True)
    elif sort_by == 'stock_asc':
        filtered.sort(key=lambda p: p.total_stock)
    elif sort_by == 'stock_desc':
        filtered.sort(key=lambda p: p.total_stock, reverse=True)
    elif sort_by == 'price_asc':
        filtered.sort(key=lambda p: p.selling_price)
    elif sort_by == 'price_desc':
        filtered.sort(key=lambda p: p.selling_price, reverse=True)

    paginator = Paginator(filtered, 20)
    page_obj = paginator.get_page(page_num)

    return {
        'store': store,
        'categories': categories,
        'products': page_obj.object_list,
        'page_obj': page_obj,
        'query': query,
        'selected_category': str(category_id),
        'selected_sort': sort_by,
        'unit_choices': Product.UNIT_CHOICES,
        'total_products_count': len(all_products),
        'filtered_count': len(filtered),
        'total_stock_units': total_stock_units,
        'total_stock_cost': total_stock_cost,
        'low_stock_count': low_stock_count,
    }


@login_required
def inventory_list_view(request):
    """Inventory Stock Control Page with pagination, sorting, category filter & search."""
    store = get_user_store(request)
    query = request.GET.get('q', '').strip()
    category_id = request.GET.get('category', '').strip()
    sort_by = request.GET.get('sort', 'newest').strip()
    page_num = request.GET.get('page', 1)
    context = _build_inventory_context(
        store, query=query, category_id=category_id, sort_by=sort_by, page_num=page_num
    )
    return render(request, 'inventory_list.html', context)


@login_required
@require_http_methods(["POST"])
def api_add_product_manual(request):
    """Manual form to add a single product & batch stock."""
    store = get_user_store(request)

    try:
        name = request.POST.get('name', '').strip()
        sku = request.POST.get('sku', '').strip()
        category_id = request.POST.get('category_id', '').strip()
        new_category = request.POST.get('new_category', '').strip()
        unit = request.POST.get('unit', 'Pcs').strip() or 'Pcs'
        pack_size = max(Decimal('0.001'), _parse_decimal(request.POST.get('pack_size'), '1.000'))
        hsn_code = request.POST.get('hsn_code', '').strip() or '3303'
        gst_rate = _parse_decimal(request.POST.get('gst_rate'), '18.00')
        min_stock_alert = max(0, _parse_int(request.POST.get('min_stock_alert'), 5))

        if not name or not sku:
            messages.error(request, 'Product Name and SKU / Barcode are required.')
            return redirect('inventory_list')

        batch_number = request.POST.get('batch_number', '').strip() or 'DEFAULT'
        selling_price = max(Decimal('0.00'), _parse_decimal(request.POST.get('selling_price'), '0.00'))
        mrp_raw = request.POST.get('mrp', '').strip()
        mrp = max(Decimal('0.00'), _parse_decimal(mrp_raw, str(selling_price))) if mrp_raw else selling_price
        cost_price = max(Decimal('0.00'), _parse_decimal(request.POST.get('cost_price'), '0.00'))
        stock_qty = max(0, _parse_int(request.POST.get('stock_quantity'), 0))
        expiry_str = request.POST.get('expiry_date', '').strip()

        expiry_date = None
        if expiry_str:
            try:
                expiry_date = datetime.strptime(expiry_str, '%Y-%m-%d').date()
            except ValueError:
                pass

        category = None
        if new_category:
            category, _ = Category.objects.get_or_create(store=store, name=new_category)
        elif category_id:
            category = Category.objects.filter(id=category_id, store=store).first()

        with transaction.atomic():
            product, created = Product.objects.get_or_create(
                store=store,
                sku=sku,
                defaults={
                    'name': name,
                    'category': category,
                    'unit': unit,
                    'pack_size': pack_size,
                    'hsn_code': hsn_code,
                    'gst_rate': gst_rate,
                    'min_stock_alert': min_stock_alert,
                }
            )

            if not created:
                product.is_active = True
                product.name = name
                if category:
                    product.category = category
                product.unit = unit
                product.pack_size = pack_size
                product.hsn_code = hsn_code
                product.gst_rate = gst_rate
                product.min_stock_alert = min_stock_alert
                product.save()

            existing_batch = Batch.objects.filter(
                product=product,
                batch_number=batch_number,
                expiry_date=expiry_date
            ).first()

            if existing_batch:
                existing_batch.selling_price = selling_price
                existing_batch.mrp = mrp
                existing_batch.cost_price = cost_price
                existing_batch.current_stock += stock_qty
                existing_batch.save()
            else:
                Batch.objects.create(
                    product=product,
                    batch_number=batch_number,
                    expiry_date=expiry_date,
                    selling_price=selling_price,
                    mrp=mrp,
                    cost_price=cost_price,
                    current_stock=stock_qty
                )

        record_activity(
            store, request.user, 'PRODUCT_ADD' if created else 'PRODUCT_EDIT', 'Product', product.id,
            new_value={'name': name, 'sku': sku, 'selling_price': str(selling_price), 'cost_price': str(cost_price), 'stock': stock_qty},
            request=request,
        )
        messages.success(request, f'Saved "{name}" (Stock: {stock_qty}, Pack Size: {pack_size}, Cost: ₹{cost_price:.2f}, Sell: ₹{selling_price:.2f}).')
        return redirect('inventory_list')
    except Exception as e:
        messages.error(request, f'Failed to add product: {str(e)}')
        return redirect('inventory_list')


@login_required
@require_http_methods(["POST"])
def api_edit_product(request, product_id):
    """Update product details and active batch pricing/cost/stock."""
    store = get_user_store(request)
    product = get_object_or_404(Product, id=product_id, store=store)

    try:
        name = request.POST.get('name', '').strip() or product.name
        sku = request.POST.get('sku', '').strip() or product.sku
        category_id = request.POST.get('category_id', '').strip()
        new_category = request.POST.get('new_category', '').strip()
        unit = request.POST.get('unit', product.unit).strip() or product.unit
        pack_size = max(Decimal('0.001'), _parse_decimal(request.POST.get('pack_size'), str(product.effective_pack_size)))
        hsn_code = request.POST.get('hsn_code', product.hsn_code).strip() or product.hsn_code
        gst_rate = _parse_decimal(request.POST.get('gst_rate'), str(product.gst_rate))
        min_stock_alert = max(0, _parse_int(request.POST.get('min_stock_alert'), product.min_stock_alert))

        selling_price = max(Decimal('0.00'), _parse_decimal(request.POST.get('selling_price'), '0.00'))
        mrp_raw = request.POST.get('mrp', '').strip()
        mrp = max(Decimal('0.00'), _parse_decimal(mrp_raw, str(selling_price))) if mrp_raw else selling_price
        cost_price = max(Decimal('0.00'), _parse_decimal(request.POST.get('cost_price'), '0.00'))
        stock_qty = max(0, _parse_int(request.POST.get('stock_quantity'), 0))
        batch_number = request.POST.get('batch_number', '').strip() or 'DEFAULT'
        expiry_str = request.POST.get('expiry_date', '').strip()

        expiry_date = None
        if expiry_str:
            try:
                expiry_date = datetime.strptime(expiry_str, '%Y-%m-%d').date()
            except ValueError:
                pass

        category = product.category
        if new_category:
            category, _ = Category.objects.get_or_create(store=store, name=new_category)
        elif category_id:
            category = Category.objects.filter(id=category_id, store=store).first()
        elif category_id == '':
            category = None

        old_snapshot = {
            'name': product.name,
            'sku': product.sku,
            'pack_size': str(product.effective_pack_size),
            'selling_price': str(product.selling_price),
            'cost_price': str(product.cost_price),
            'total_stock': product.total_stock,
        }

        with transaction.atomic():
            product.name = name
            product.sku = sku
            product.category = category
            product.unit = unit
            product.pack_size = pack_size
            product.hsn_code = hsn_code
            product.gst_rate = gst_rate
            product.min_stock_alert = min_stock_alert
            product.save()

            batch_action = request.POST.get('batch_action', 'update').strip()
            batch_id = request.POST.get('batch_id', '').strip()
            batch = None
            if batch_id:
                batch = Batch.objects.filter(id=batch_id, product=product).first()
            if not batch:
                batch = product.active_batch

            if batch_action == 'new_batch' or not batch:
                Batch.objects.create(
                    product=product,
                    batch_number=batch_number,
                    expiry_date=expiry_date,
                    selling_price=selling_price,
                    mrp=mrp,
                    cost_price=cost_price,
                    current_stock=stock_qty
                )
            else:
                batch.batch_number = batch_number
                batch.expiry_date = expiry_date
                batch.selling_price = selling_price
                batch.mrp = mrp
                batch.cost_price = cost_price
                if batch_action == 'add_stock':
                    batch.current_stock += stock_qty
                else:
                    batch.current_stock = stock_qty
                batch.save()

        new_snapshot = {
            'name': product.name,
            'sku': product.sku,
            'pack_size': str(product.effective_pack_size),
            'selling_price': str(selling_price),
            'cost_price': str(cost_price),
            'total_stock': product.total_stock,
        }
        record_activity(
            store, request.user, 'PRODUCT_EDIT', 'Product', product.id,
            old_value=old_snapshot, new_value=new_snapshot, request=request,
        )
        messages.success(request, f'Updated "{product.name}" successfully.')
    except Exception as e:
        messages.error(request, f'Failed to update product: {str(e)}')

    return redirect('inventory_list')


def _delete_or_archive_product(product):
    """Delete unbilled product completely, or soft-archive if referenced by past invoices."""
    product.batches.all().delete()
    try:
        with transaction.atomic():
            product.delete()
        return 'deleted'
    except ProtectedError:
        product.is_active = False
        product.save(update_fields=['is_active'])
        return 'archived'


@login_required
@require_http_methods(["POST"])
def api_delete_product(request, product_id):
    """API endpoint to delete a product from shopkeeper's store."""
    store = get_user_store(request)
    product = get_object_or_404(Product, id=product_id, store=store)

    try:
        prod_name = product.name
        prod_sku = product.sku
        outcome = _delete_or_archive_product(product)
        record_activity(
            store, request.user, 'PRODUCT_DELETE', 'Product', product_id,
            old_value={'name': prod_name, 'sku': prod_sku, 'outcome': outcome},
            request=request,
        )
        msg = 'Product deleted successfully' if outcome == 'deleted' else 'Product removed from inventory (invoice history preserved)'
        return JsonResponse({'success': True, 'outcome': outcome, 'message': msg})
    except Exception as e:
        return JsonResponse({'error': f'Failed to delete product: {str(e)}'}, status=500)


@login_required
@require_http_methods(["POST"])
def api_delete_selected_products(request):
    """API endpoint to delete multiple selected products from shopkeeper's store."""
    store = get_user_store(request)
    try:
        data = json.loads(request.body or '{}')
        product_ids = data.get('product_ids', [])
        if not product_ids:
            return JsonResponse({'error': 'No products selected'}, status=400)

        products_qs = Product.objects.filter(store=store, is_active=True, id__in=product_ids)
        deleted_count = 0
        archived_count = 0
        for prod in products_qs:
            if _delete_or_archive_product(prod) == 'deleted':
                deleted_count += 1
            else:
                archived_count += 1

        total = deleted_count + archived_count
        record_activity(
            store, request.user, 'PRODUCT_DELETE', 'Product', ','.join(str(x) for x in product_ids[:20]),
            old_value={'deleted': deleted_count, 'archived': archived_count, 'count': total},
            request=request,
        )
        return JsonResponse({
            'success': True,
            'deleted_count': deleted_count,
            'archived_count': archived_count,
            'message': f'Removed {total} selected product(s) from inventory.'
        })
    except Exception as e:
        return JsonResponse({'error': f'Failed to delete selected products: {str(e)}'}, status=500)


@login_required
@require_http_methods(["POST"])
def api_delete_all_products(request):
    """API endpoint to delete all active products from shopkeeper's store."""
    store = get_user_store(request)
    try:
        products_qs = list(Product.objects.filter(store=store, is_active=True))
        deleted_count = 0
        archived_count = 0
        for prod in products_qs:
            if _delete_or_archive_product(prod) == 'deleted':
                deleted_count += 1
            else:
                archived_count += 1

        total = deleted_count + archived_count
        record_activity(
            store, request.user, 'PRODUCT_DELETE', 'Product', 'ALL',
            old_value={'deleted': deleted_count, 'archived': archived_count, 'count': total},
            request=request,
        )
        return JsonResponse({
            'success': True,
            'deleted_count': deleted_count,
            'archived_count': archived_count,
            'message': f'All {total} product(s) removed from inventory.'
        })
    except Exception as e:
        return JsonResponse({'error': f'Failed to delete all products: {str(e)}'}, status=500)


@login_required
@require_http_methods(["POST"])
def api_import_excel_stock(request):
    """
    Bulletproof Bulk Excel (.xlsx) & CSV Stock Import Engine.
    """
    store = get_user_store(request)

    if 'file' not in request.FILES:
        return JsonResponse({'error': 'No file uploaded'}, status=400)

    uploaded_file = request.FILES['file']
    filename = uploaded_file.name.lower()
    update_mode = request.POST.get('update_mode', 'add').strip()
    if update_mode not in ('add', 'replace', 'prices_only'):
        update_mode = 'add'

    imported_count = 0
    updated_count = 0

    try:
        rows = []
        if filename.endswith('.xlsx'):
            wb = openpyxl.load_workbook(uploaded_file, data_only=True)
            sheet = wb.active
            for row in sheet.iter_rows(values_only=True):
                if row and any(cell is not None and str(cell).strip() != '' for cell in row):
                    rows.append(row)
            
            if not rows:
                return JsonResponse({'error': 'Excel file is empty'}, status=400)

            header_raw = [str(cell).strip() if cell is not None else '' for cell in rows[0]]
            data_rows = rows[1:]

        elif filename.endswith('.xls'):
            try:
                wb = openpyxl.load_workbook(uploaded_file, data_only=True)
                sheet = wb.active
                for row in sheet.iter_rows(values_only=True):
                    if row and any(cell is not None and str(cell).strip() != '' for cell in row):
                        rows.append(row)
                if not rows:
                    return JsonResponse({'error': 'Excel file is empty'}, status=400)
                header_raw = [str(cell).strip() if cell is not None else '' for cell in rows[0]]
                data_rows = rows[1:]
            except Exception:
                return JsonResponse({'error': 'Legacy .xls binary format is not supported. Please save the sheet as .xlsx or .csv and upload again.'}, status=400)

        elif filename.endswith('.csv'):
            raw_bytes = uploaded_file.read()
            decoded_text = None
            for enc in ('utf-8-sig', 'cp1252', 'latin-1'):
                try:
                    decoded_text = raw_bytes.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            if decoded_text is None:
                return JsonResponse({'error': 'Unable to decode CSV file encoding. Please save as UTF-8 CSV.'}, status=400)

            lines = decoded_text.splitlines()
            sample = '\n'.join(lines[:10])
            delimiter = ','
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=',;\t|')
                delimiter = dialect.delimiter
            except csv.Error:
                pass

            reader = csv.reader(lines, delimiter=delimiter)
            raw_rows = [r for r in reader if r and any(str(c).strip() != '' for c in r)]
            if not raw_rows:
                return JsonResponse({'error': 'CSV file is empty'}, status=400)
            
            header_raw = [cell.strip() for cell in raw_rows[0]]
            data_rows = raw_rows[1:]

        else:
            return JsonResponse({'error': 'Unsupported file format. Please upload .xlsx or .csv stock sheet.'}, status=400)

        def clean_num(val, default="0"):
            if val is None:
                return default
            val_str = str(val).strip().replace(',', '')
            if not val_str:
                return default
            match = re.search(r'\d+(?:\.\d+)?', val_str)
            return match.group(0) if match else default

        def find_col_val(row_items, keywords, exclude_keywords=()):
            """
            Match columns in keyword-priority order so exact and specific headers
            always beat generic substrings regardless of CSV column order.
            """
            # Pass 1: exact normalized header match in keyword priority order
            for kw in keywords:
                kw_clean = re.sub(r'[^a-z0-9]', '', kw.lower())
                for raw_key, val in row_items:
                    if val is None or str(val).strip() == '':
                        continue
                    key_clean = re.sub(r'[^a-z0-9]', '', str(raw_key).lower())
                    if not key_clean:
                        continue
                    if key_clean == kw_clean:
                        return str(val).strip(), val

            # Pass 2: token or substring match in keyword priority order
            for kw in keywords:
                kw_clean = re.sub(r'[^a-z0-9]', '', kw.lower())
                for raw_key, val in row_items:
                    if val is None or str(val).strip() == '':
                        continue
                    raw_lower = str(raw_key).lower()
                    key_clean = re.sub(r'[^a-z0-9]', '', raw_lower)
                    if not key_clean:
                        continue
                    if any(ex in key_clean for ex in exclude_keywords):
                        continue
                    tokens = re.findall(r'[a-z0-9]+', raw_lower)
                    if kw_clean in tokens or (len(kw_clean) >= 3 and kw_clean in key_clean):
                        return str(val).strip(), val

            return '', None

        # Parse all rows in Python memory first so we hit PostgreSQL/Supabase with batch queries
        # instead of 1,000+ slow per-row network round-trips.
        parsed_items = []
        for idx, r in enumerate(data_rows, start=2):
            if not r or not any(cell is not None and str(cell).strip() != '' for cell in r):
                continue

            row_items = [(header_raw[i], r[i]) for i in range(min(len(header_raw), len(r)))]

            prod_name_str, _ = find_col_val(
                row_items,
                ['productname', 'itemname', 'producttitle', 'itemtitle', 'name', 'product', 'item', 'description', 'title', 'perfume'],
                exclude_keywords=('code', 'sku', 'barcode', 'category', 'group', 'type', 'price', 'cost', 'unit', 'batch')
            )
            sku_str, _ = find_col_val(
                row_items,
                ['skubarcode', 'sku', 'barcode', 'productcode', 'itemcode', 'upc', 'ean', 'code', 'hsn'],
                exclude_keywords=('price', 'cost', 'name', 'stock', 'qty')
            )
            cat_str, _ = find_col_val(row_items, ['category', 'categoryname', 'group', 'producttype', 'type'])
            unit_str, _ = find_col_val(
                row_items,
                ['unit', 'uom', 'unitofmeasure', 'pack', 'bottle'],
                exclude_keywords=('price', 'cost', 'rate', 'stock', 'qty', 'quantity', 'count')
            )

            cost_price_str, _ = find_col_val(
                row_items,
                ['costprice', 'purchaseprice', 'purchaserate', 'purchasecost', 'buyingprice', 'buyprice', 'unitcost', 'landingcost', 'wholesaleprice', 'costrate', 'cost', 'cp']
            )
            sell_price_str, _ = find_col_val(
                row_items,
                ['sellingprice', 'saleprice', 'sellprice', 'retailprice', 'unitprice', 'sellingrate', 'salerate', 'price', 'rate', 'sp', 'mrp'],
                exclude_keywords=('cost', 'purchase', 'buy', 'buying', 'landing', 'wholesale')
            )
            mrp_str, _ = find_col_val(row_items, ['mrp', 'maxretailprice', 'maximumretailprice'])

            stock_str, _ = find_col_val(
                row_items,
                ['stockquantity', 'stockqty', 'currentstock', 'openingstock', 'quantity', 'qty', 'stock', 'count', 'units']
            )
            batch_str, _ = find_col_val(row_items, ['batchnumber', 'batchno', 'batch', 'lotnumber', 'lotno', 'lot'])
            exp_str, raw_exp_val = find_col_val(row_items, ['expirydate', 'expdate', 'expiry', 'exp'])
            hsn_str, _ = find_col_val(row_items, ['hsncode', 'hsn', 'sac'])
            gst_str, _ = find_col_val(row_items, ['gstrate', 'gst', 'taxrate', 'tax'])
            pack_str, _ = find_col_val(row_items, ['packsize', 'packqty', 'unitsize', 'mlperbottle'])

            if not prod_name_str and len(r) > 0 and r[0]:
                prod_name_str = str(r[0]).strip()

            if not prod_name_str or prod_name_str.lower() in ('product name', 'item name', 'name'):
                continue

            if not sku_str:
                sku_str = f"AUTO-{idx:04d}"

            unit = unit_str or 'Pcs'
            batch_number = batch_str or 'DEFAULT'

            selling_price = Decimal(clean_num(sell_price_str, "0.00"))
            mrp = Decimal(clean_num(mrp_str, str(selling_price))) if mrp_str else selling_price
            cost_price = Decimal(clean_num(cost_price_str, "0.00"))
            stock_qty = int(float(clean_num(stock_str, "0")))
            gst_rate = Decimal(clean_num(gst_str, "18.00")) if gst_str else Decimal('18.00')
            pack_size = max(Decimal('0.001'), Decimal(clean_num(pack_str, "1.000"))) if pack_str else Decimal('1.000')
            hsn_code = hsn_str or '3303'

            expiry_date = None
            if isinstance(raw_exp_val, (date, datetime)):
                expiry_date = raw_exp_val.date() if isinstance(raw_exp_val, datetime) else raw_exp_val
            elif exp_str:
                exp_clean = exp_str.split(' ')[0]
                for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%Y/%m/%d', '%d.%m.%Y'):
                    try:
                        expiry_date = datetime.strptime(exp_clean, fmt).date()
                        break
                    except ValueError:
                        pass

            parsed_items.append({
                'prod_name_str': prod_name_str,
                'sku_str': sku_str,
                'cat_str': cat_str,
                'unit': unit,
                'unit_str': unit_str,
                'pack_size': pack_size,
                'pack_str': pack_str,
                'hsn_code': hsn_code,
                'hsn_str': hsn_str,
                'gst_rate': gst_rate,
                'gst_str': gst_str,
                'batch_number': batch_number,
                'selling_price': selling_price,
                'sell_price_str': sell_price_str,
                'mrp': mrp,
                'mrp_str': mrp_str,
                'cost_price': cost_price,
                'cost_price_str': cost_price_str,
                'stock_qty': stock_qty,
                'expiry_date': expiry_date,
            })

        with transaction.atomic():
            # 1. Batch preload & create Categories
            cat_map = {c.name: c for c in Category.objects.filter(store=store)}
            missing_cats = sorted({it['cat_str'] for it in parsed_items if it['cat_str'] and it['cat_str'] not in cat_map})
            if missing_cats:
                Category.objects.bulk_create([Category(store=store, name=n) for n in missing_cats], ignore_conflicts=True)
                cat_map = {c.name: c for c in Category.objects.filter(store=store)}

            # 2. Batch preload, create & update Products
            all_skus = list({it['sku_str'] for it in parsed_items})
            prod_map = {p.sku: p for p in Product.objects.filter(store=store, sku__in=all_skus)}
            prods_to_create = {}
            prods_to_update = {}

            for it in parsed_items:
                sku = it['sku_str']
                cat_obj = cat_map.get(it['cat_str']) if it['cat_str'] else None
                if sku in prod_map:
                    prod = prod_map[sku]
                    prod.is_active = True
                    prod.name = it['prod_name_str']
                    if cat_obj:
                        prod.category = cat_obj
                    if it['unit_str']:
                        prod.unit = it['unit_str']
                    if it['pack_str']:
                        prod.pack_size = it['pack_size']
                    if it['hsn_str']:
                        prod.hsn_code = it['hsn_str']
                    if it['gst_str']:
                        prod.gst_rate = it['gst_rate']
                    prods_to_update[sku] = prod
                    updated_count += 1
                elif sku in prods_to_create:
                    prod = prods_to_create[sku]
                    prod.name = it['prod_name_str']
                    if cat_obj:
                        prod.category = cat_obj
                    if it['unit_str']:
                        prod.unit = it['unit_str']
                    if it['pack_str']:
                        prod.pack_size = it['pack_size']
                    if it['hsn_str']:
                        prod.hsn_code = it['hsn_str']
                    if it['gst_str']:
                        prod.gst_rate = it['gst_rate']
                else:
                    prods_to_create[sku] = Product(
                        store=store,
                        sku=sku,
                        name=it['prod_name_str'],
                        category=cat_obj,
                        unit=it['unit'],
                        pack_size=it['pack_size'],
                        hsn_code=it['hsn_code'],
                        gst_rate=it['gst_rate'],
                    )
                    imported_count += 1

            if prods_to_create:
                Product.objects.bulk_create(list(prods_to_create.values()), batch_size=500)
            if prods_to_update:
                Product.objects.bulk_update(
                    list(prods_to_update.values()),
                    ['is_active', 'name', 'category', 'unit', 'pack_size', 'hsn_code', 'gst_rate'],
                    batch_size=500,
                )

            # Reload products so every SKU has a populated DB primary key
            if all_skus:
                prod_map = {p.sku: p for p in Product.objects.filter(store=store, sku__in=all_skus)}

            # 3. Batch preload, create & update Batches
            prod_ids = [p.id for p in prod_map.values()]
            existing_batches = {
                (b.product_id, b.batch_number, b.expiry_date): b
                for b in Batch.objects.filter(product_id__in=prod_ids)
            } if prod_ids else {}

            batches_to_create = {}
            batches_to_update = {}

            for it in parsed_items:
                prod = prod_map[it['sku_str']]
                bkey = (prod.id, it['batch_number'], it['expiry_date'])
                was_existing_prod = it['sku_str'] in prods_to_update

                if bkey in existing_batches:
                    batch = existing_batches[bkey]
                    if it['cost_price_str']:
                        batch.cost_price = it['cost_price']
                    if it['sell_price_str']:
                        batch.selling_price = it['selling_price']
                    if it['mrp_str'] or it['sell_price_str']:
                        batch.mrp = it['mrp']
                    if update_mode == 'replace':
                        batch.current_stock = it['stock_qty']
                    elif update_mode == 'add':
                        batch.current_stock += it['stock_qty']
                    batches_to_update[bkey] = batch
                elif bkey in batches_to_create:
                    batch = batches_to_create[bkey]
                    if it['cost_price_str']:
                        batch.cost_price = it['cost_price']
                    if it['sell_price_str']:
                        batch.selling_price = it['selling_price']
                    if it['mrp_str'] or it['sell_price_str']:
                        batch.mrp = it['mrp']
                    if update_mode == 'replace':
                        batch.current_stock = it['stock_qty']
                    elif update_mode == 'add':
                        batch.current_stock += it['stock_qty']
                else:
                    batches_to_create[bkey] = Batch(
                        product=prod,
                        batch_number=it['batch_number'],
                        expiry_date=it['expiry_date'],
                        cost_price=it['cost_price'],
                        selling_price=it['selling_price'],
                        mrp=it['mrp'],
                        current_stock=0 if (was_existing_prod and update_mode == 'prices_only') else it['stock_qty'],
                    )

            if batches_to_create:
                Batch.objects.bulk_create(list(batches_to_create.values()), batch_size=500)
            if batches_to_update:
                Batch.objects.bulk_update(
                    list(batches_to_update.values()),
                    ['cost_price', 'selling_price', 'mrp', 'current_stock'],
                    batch_size=500,
                )

        record_activity(
            store, request.user, 'INVENTORY_IMPORT', 'Batch', '',
            new_value={'imported': imported_count, 'updated': updated_count, 'mode': update_mode, 'file': uploaded_file.name},
            request=request,
        )
        return JsonResponse({
            'success': True,
            'imported_count': imported_count,
            'updated_count': updated_count,
            'message': f"Import successful! Added {imported_count} new product(s) and updated {updated_count} product(s)."
        })

    except Exception as e:
        return JsonResponse({'error': f"Failed to parse stock sheet: {str(e)}"}, status=500)


@login_required
def api_download_sample_excel(request):
    """Generates downloadable sample Excel sheet template."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Stock Import Template"

    headers = [
        "Product Name", "SKU / Barcode", "Category", "Unit", 
        "Selling Price", "MRP", "Cost Price", "Stock Quantity", 
        "Batch Number", "Expiry Date (YYYY-MM-DD)"
    ]
    ws.append(headers)

    sample_rows = [
        ["Chanel Bleu De Perfume 100ml", "8903333111111", "Perfumes", "Bottle", 4500.00, 5000.00, 3800.00, 20, "LOT-PERF-01", "2029-12-31"],
        ["Men Slim Fit Denim Shirt (Blue)", "8904444222222", "Apparel", "Pcs", 1299.00, 1599.00, 850.00, 30, "LOT-DENIM-26", ""],
        ["Fortune Sunflower Oil 1L", "8901234567890", "Grocery", "Ltr", 145.00, 160.00, 125.00, 50, "B-OIL-2026", "2027-06-30"]
    ]
    for row in sample_rows:
        ws.append(row)

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)

    response = HttpResponse(buffer.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response['Content-Disposition'] = 'attachment; filename="vyapaarsetu_sample_stock_template.xlsx"'
    return response


@login_required
def api_download_sample_csv(request):
    """Generates downloadable sample CSV template."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Product Name", "SKU / Barcode", "Category", "Unit",
        "Selling Price", "MRP", "Cost Price", "Stock Quantity",
        "Batch Number", "Expiry Date (YYYY-MM-DD)"
    ])
    writer.writerow(["Chanel Bleu De Perfume 100ml", "8903333111111", "Perfumes", "Bottle", "4500.00", "5000.00", "3800.00", "20", "LOT-PERF-01", "2029-12-31"])
    writer.writerow(["Men Slim Fit Denim Shirt (Blue)", "8904444222222", "Apparel", "Pcs", "1299.00", "1599.00", "850.00", "30", "LOT-DENIM-26", ""])
    writer.writerow(["Fortune Sunflower Oil 1L", "8901234567890", "Grocery", "Ltr", "145.00", "160.00", "125.00", "50", "B-OIL-2026", "2027-06-30"])

    response = HttpResponse(output.getvalue(), content_type="text/csv; charset=utf-8")
    response['Content-Disposition'] = 'attachment; filename="vyapaarsetu_sample_stock_template.csv"'
    return response


# ==========================================
# DIGITAL KHATA (UDHAARI) VIEWS
# ==========================================

@login_required
def khata_dashboard(request):
    """Digital Khata (Udhaari) Ledger View with part-payment & per-customer history."""
    store = get_user_store(request)
    query = request.GET.get('q', '').strip()
    filter_mode = request.GET.get('filter', 'pending').strip().lower()

    base_qs = Customer.objects.filter(store=store)
    total_pending_udhaar = base_qs.filter(khata_balance__gt=0).aggregate(total=Sum('khata_balance'))['total'] or Decimal('0.00')

    customers_qs = base_qs if filter_mode == 'all' else base_qs.filter(khata_balance__gt=0)
    if query:
        customers_qs = customers_qs.filter(Q(name__icontains=query) | Q(phone__icontains=query))

    customers_data = []
    for cust in customers_qs.prefetch_related('ledger_entries__invoice'):
        clean_phone = ''.join(filter(str.isdigit, cust.phone))
        if len(clean_phone) == 10:
            clean_phone = '91' + clean_phone

        upi_payload = f"upi://pay?pa={store.upi_id}&pn={urllib.parse.quote(store.name)}&am={cust.khata_balance:.2f}&cu=INR"
        message_text = (
            f"Namaste {cust.name} ji 🙏,\n\n"
            f"Your pending bill balance at *{store.name}* is *₹{cust.khata_balance:.2f}*.\n\n"
            f"Please click here to pay instantly via UPI:\n{upi_payload}\n\n"
            f"Thank you for your business!"
        )
        whatsapp_url = f"https://api.whatsapp.com/send?phone={clean_phone}&text={urllib.parse.quote(message_text)}"

        customers_data.append({
            'customer': cust,
            'whatsapp_url': whatsapp_url,
            'upi_uri': upi_payload,
            'recent_entries': cust.ledger_entries.all()[:5],
            'entry_count': cust.ledger_entries.count(),
        })

    context = {
        'store': store,
        'customers_data': customers_data,
        'total_pending_udhaar': total_pending_udhaar,
        'query': query,
        'filter_mode': filter_mode,
    }
    return render(request, 'khata.html', context)


@login_required
def api_khata_customer_history(request, customer_id):
    """Return full debit/credit payment history for one customer."""
    store = get_user_store(request)
    customer = get_object_or_404(Customer, id=customer_id, store=store)
    entries = []
    for entry in customer.ledger_entries.select_related('invoice').all():
        entries.append({
            'id': entry.id,
            'entry_type': entry.entry_type,
            'amount': float(entry.amount),
            'payment_mode': entry.payment_mode,
            'notes': entry.notes or '',
            'invoice_number': entry.invoice.invoice_number if entry.invoice else None,
            'invoice_id': entry.invoice_id,
            'created_at': timezone.localtime(entry.created_at).strftime('%d %b %Y, %I:%M %p'),
        })
    return JsonResponse({
        'success': True,
        'customer_name': customer.name,
        'customer_phone': customer.phone,
        'khata_balance': float(customer.khata_balance),
        'entries': entries,
    })


@login_required
@require_http_methods(["POST"])
def api_settle_khata(request):
    """API endpoint to record partial or full customer Khata payment settlement."""
    store = get_user_store(request)

    try:
        data = json.loads(request.body)
        customer_id = data.get('customer_id')
        amount = Decimal(str(data.get('amount', 0)))
        payment_mode = data.get('payment_mode', 'CASH')
        notes = str(data.get('notes', '')).strip()

        if amount <= 0:
            return JsonResponse({'error': 'Amount must be greater than zero'}, status=400)

        with transaction.atomic():
            customer = Customer.objects.select_for_update().get(id=customer_id, store=store)
            if customer.khata_balance <= 0:
                return JsonResponse({'error': 'Customer has no pending Khata balance.'}, status=400)
            if amount > customer.khata_balance:
                return JsonResponse({'error': f'Amount cannot exceed pending balance (₹{customer.khata_balance:.2f}).'}, status=400)

            is_partial = amount < customer.khata_balance
            prev_balance = customer.khata_balance
            customer.khata_balance = max(Decimal('0.00'), customer.khata_balance - amount)
            customer.save()

            default_note = 'Part Payment Received' if is_partial else 'Full Khata Settlement'
            KhataLedger.objects.create(
                customer=customer,
                entry_type='CREDIT',
                amount=amount,
                payment_mode=payment_mode,
                notes=notes or default_note,
                created_by=request.user if request.user.is_authenticated else None,
            )
            record_activity(
                store, request.user, 'KHATA_PAYMENT', 'Customer', customer.id,
                old_value={'khata_balance': str(prev_balance)},
                new_value={'khata_balance': str(customer.khata_balance), 'paid_amount': str(amount), 'mode': payment_mode},
                request=request,
            )

            return JsonResponse({
                'success': True,
                'new_balance': float(customer.khata_balance),
                'is_partial': is_partial,
                'message': f"{'Part-payment' if is_partial else 'Full settlement'} of ₹{amount:.2f} recorded for {customer.name}. Remaining: ₹{customer.khata_balance:.2f}"
            })
    except Customer.DoesNotExist:
        return JsonResponse({'error': 'Customer not found'}, status=404)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


# ==========================================
# BILL HISTORY VIEW
# ==========================================

@login_required
def bill_history_view(request):
    """Searchable & filterable Bill History page with reprint links."""
    store = get_user_store(request)
    query = request.GET.get('q', '').strip()
    payment_mode = request.GET.get('payment_mode', '').strip().upper()
    status = request.GET.get('status', '').strip().upper()
    date_from_str = request.GET.get('date_from', '').strip()
    date_to_str = request.GET.get('date_to', '').strip()

    invoices_qs = Invoice.objects.filter(store=store).select_related('customer').order_by('-created_at')
    if query:
        invoices_qs = invoices_qs.filter(
            Q(invoice_number__icontains=query)
            | Q(payment_id__icontains=query)
            | Q(customer__name__icontains=query)
            | Q(customer__phone__icontains=query)
        )
    if payment_mode in ('CASH', 'UPI', 'KHATA', 'CARD', 'MIXED'):
        invoices_qs = invoices_qs.filter(payment_mode=payment_mode)
    if status in ('PAID', 'PENDING', 'CANCELLED'):
        invoices_qs = invoices_qs.filter(status=status)

    if date_from_str:
        try:
            d_from = datetime.strptime(date_from_str, '%Y-%m-%d').date()
            invoices_qs = invoices_qs.filter(created_at__date__gte=d_from)
        except ValueError:
            pass
    if date_to_str:
        try:
            d_to = datetime.strptime(date_to_str, '%Y-%m-%d').date()
            invoices_qs = invoices_qs.filter(created_at__date__lte=d_to)
        except ValueError:
            pass

    totals = invoices_qs.aggregate(
        total_amount=Sum('grand_total'),
        total_paid=Sum('amount_paid'),
        total_khata=Sum('khata_amount'),
    )

    paginator = Paginator(invoices_qs, 20)
    page_obj = paginator.get_page(request.GET.get('page', 1))

    return render(request, 'bill_history.html', {
        'store': store,
        'invoices': page_obj.object_list,
        'page_obj': page_obj,
        'query': query,
        'payment_mode': payment_mode,
        'status': status,
        'date_from': date_from_str,
        'date_to': date_to_str,
        'total_bills': invoices_qs.count(),
        'total_amount': totals['total_amount'] or Decimal('0.00'),
        'total_paid': totals['total_paid'] or Decimal('0.00'),
        'total_khata': totals['total_khata'] or Decimal('0.00'),
    })


# ==========================================
# ANALYTICS, SALES REPORT & EXPORT VIEWS
# ==========================================

def _parse_report_dates(request):
    """Parse date_from and date_to query parameters (defaulting to last 30 days)."""
    today = timezone.now().date()
    default_from = today - timedelta(days=30)
    date_from_str = request.GET.get('date_from', '').strip()
    date_to_str = request.GET.get('date_to', '').strip()

    try:
        date_from = datetime.strptime(date_from_str, '%Y-%m-%d').date() if date_from_str else default_from
    except ValueError:
        date_from = default_from
    try:
        date_to = datetime.strptime(date_to_str, '%Y-%m-%d').date() if date_to_str else today
    except ValueError:
        date_to = today

    if date_from > date_to:
        date_from, date_to = date_to, date_from
    return date_from, date_to


def _materialize_recurring_expenses(store, up_to_date=None):
    """Auto-create due monthly recurring expenses without duplicating the same month."""
    if not store:
        return
    ref_date = up_to_date or timezone.localdate()
    year_month_start = ref_date.replace(day=1)

    templates = Expense.objects.filter(store=store, is_recurring=True, recurring_source__isnull=True)
    for tpl in templates:
        day_num = min(max(1, tpl.recurring_day or tpl.date.day or 1), 28)
        due_date = year_month_start.replace(day=day_num)
        # Only auto-add once the recurring day in this month has arrived and is not before original template date
        if due_date > ref_date or due_date <= tpl.date:
            continue
        already_exists = Expense.objects.filter(
            store=store,
            date__year=ref_date.year,
            date__month=ref_date.month,
            recurring_source=tpl,
        ).exists()
        if not already_exists:
            Expense.objects.create(
                store=store,
                date=due_date,
                category=tpl.category,
                amount=tpl.amount,
                payment_mode=tpl.payment_mode,
                note=f"{tpl.note or tpl.get_category_display()} (Auto-Recurring)",
                is_recurring=False,
                recurring_source=tpl,
                created_by=tpl.created_by,
            )


def _build_sales_analytics_data(store, date_from, date_to):
    """Compute dead-stock (unit-converted), expiry risk, low stock, expenses, gross & net profit."""
    _materialize_recurring_expenses(store, up_to_date=date_to)
    today = timezone.now().date()
    days_30_ago = today - timedelta(days=30)

    recent_sold_product_ids_30 = InvoiceItem.objects.filter(
        invoice__store=store,
        invoice__created_at__date__gte=days_30_ago
    ).values_list('product_id', flat=True).distinct()

    dead_stock_30 = Product.objects.filter(
        store=store,
        is_active=True
    ).exclude(id__in=recent_sold_product_ids_30).prefetch_related('batches')

    dead_stock_list = []
    total_blocked_capital = Decimal('0.00')

    for prod in dead_stock_30:
        total_stock = prod.total_stock
        if total_stock > 0:
            # Convert raw stock (e.g. ml) to packs/bottles before multiplying by cost_price
            pack_div = prod.effective_pack_size
            val = Decimal('0.00')
            for b in prod.batches.filter(current_stock__gt=0):
                val += (Decimal(b.current_stock) / pack_div) * b.cost_price

            total_blocked_capital += val
            dead_stock_list.append({
                'product': prod,
                'stock': total_stock,
                'packs': prod.total_packs,
                'capital_blocked': val,
                'days_inactive': '30+ Days'
            })

    dead_stock_list.sort(key=lambda x: x['capital_blocked'], reverse=True)

    expiring_batches = Batch.objects.filter(
        product__store=store,
        current_stock__gt=0,
        expiry_date__isnull=False,
        expiry_date__gte=today,
        expiry_date__lte=today + timedelta(days=30)
    ).select_related('product').order_by('expiry_date')

    total_expiry_risk_capital = Decimal('0.00')
    expiring_batches_list = []
    for b in expiring_batches:
        pack_div = b.product.effective_pack_size
        risk_val = (Decimal(b.current_stock) / pack_div) * b.cost_price
        total_expiry_risk_capital += risk_val
        expiring_batches_list.append({
            'batch': b,
            'risk_capital': risk_val,
            'days_left': (b.expiry_date - today).days
        })

    all_products = Product.objects.filter(store=store, is_active=True).prefetch_related('batches')
    low_stock_products = [p for p in all_products if p.is_low_stock]

    sales_invoices = Invoice.objects.filter(
        store=store,
        created_at__date__gte=date_from,
        created_at__date__lte=date_to,
        status='PAID'
    ).select_related('customer').order_by('-created_at')

    total_revenue = sales_invoices.aggregate(total=Sum('grand_total'))['total'] or Decimal('0.00')
    total_tax_collected = sales_invoices.aggregate(total=Sum('tax_amount'))['total'] or Decimal('0.00')

    cogs_query = InvoiceItem.objects.filter(
        invoice__store=store,
        invoice__created_at__date__gte=date_from,
        invoice__created_at__date__lte=date_to,
        invoice__status='PAID'
    )
    total_cogs = Decimal('0.00')
    for item in cogs_query:
        total_cogs += Decimal(item.quantity) * item.cost_price

    gross_profit = total_revenue - total_cogs
    profit_margin_pct = (gross_profit / total_revenue * 100) if total_revenue > 0 else 0.0

    # Part 5: Net Profit = Gross Profit - Store Expenses in the selected date range
    total_expenses = (
        Expense.objects.filter(store=store, date__gte=date_from, date__lte=date_to)
        .aggregate(total=Sum('amount'))['total']
        or Decimal('0.00')
    )
    net_profit = gross_profit - total_expenses
    net_margin_pct = (net_profit / total_revenue * 100) if total_revenue > 0 else 0.0

    return {
        'store': store,
        'date_from': date_from,
        'date_to': date_to,
        'dead_stock_list': dead_stock_list[:15],
        'total_blocked_capital': total_blocked_capital,
        'expiring_batches_list': expiring_batches_list,
        'total_expiry_risk_capital': total_expiry_risk_capital,
        'low_stock_products': low_stock_products,
        'sales_invoices': sales_invoices,
        'sales_count': sales_invoices.count(),
        'total_revenue_30d': total_revenue,
        'total_tax_collected': total_tax_collected,
        'total_cogs_30d': total_cogs,
        'gross_profit_30d': gross_profit,
        'profit_margin_pct': profit_margin_pct,
        'total_expenses': total_expenses,
        'net_profit': net_profit,
        'net_margin_pct': net_margin_pct,
    }


@login_required
def analytics_dashboard(request):
    """Dead-Stock, Expiry Risk & Date-Filtered Sales Report Dashboard."""
    store = get_user_store(request)
    date_from, date_to = _parse_report_dates(request)
    context = _build_sales_analytics_data(store, date_from, date_to)
    return render(request, 'analytics.html', context)


@login_required
def analytics_export_excel(request):
    """Export date-filtered sales & profit report as an Excel (.xlsx) workbook."""
    store = get_user_store(request)
    date_from, date_to = _parse_report_dates(request)
    data = _build_sales_analytics_data(store, date_from, date_to)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sales Report"

    ws.append([f"{store.name} - Sales & Profit Report ({date_from} to {date_to})"])
    ws.append(["Total Revenue (INR)", float(data['total_revenue_30d']), "Total COGS (INR)", float(data['total_cogs_30d'])])
    ws.append(["Gross Profit (INR)", float(data['gross_profit_30d']), "Total Expenses (INR)", float(data['total_expenses']), "Net Profit (INR)", float(data['net_profit'])])
    ws.append(["GST Tax Collected (INR)", float(data['total_tax_collected'])])
    ws.append([])
    ws.append(["Invoice #", "Date & Time", "Customer", "Mode", "Payment ID", "Subtotal", "GST Tax", "Grand Total"])

    for inv in data['sales_invoices']:
        ws.append([
            inv.invoice_number,
            timezone.localtime(inv.created_at).strftime('%Y-%m-%d %H:%M'),
            inv.customer.name if inv.customer else 'Walk-in',
            inv.get_payment_mode_display(),
            inv.payment_id or '-',
            float(inv.subtotal),
            float(inv.tax_amount),
            float(inv.grand_total),
        ])

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    response = HttpResponse(buffer.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response['Content-Disposition'] = f'attachment; filename="sales_report_{date_from}_{date_to}.xlsx"'
    return response


@login_required
def analytics_export_pdf(request):
    """Export date-filtered sales & profit report as a formatted PDF file."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    store = get_user_store(request)
    date_from, date_to = _parse_report_dates(request)
    data = _build_sales_analytics_data(store, date_from, date_to)

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4)
    styles = getSampleStyleSheet()
    elements = [
        Paragraph(f"<b>{store.name} - Sales Report</b>", styles['Title']),
        Paragraph(f"Period: {date_from} to {date_to} | Invoices: {data['sales_count']}", styles['Normal']),
        Spacer(1, 12),
        Paragraph(
            f"Gross Revenue: Rs. {data['total_revenue_30d']:.2f} | "
            f"COGS: Rs. {data['total_cogs_30d']:.2f} | "
            f"Gross Profit: Rs. {data['gross_profit_30d']:.2f} | "
            f"Expenses: Rs. {data['total_expenses']:.2f} | "
            f"Net Profit: Rs. {data['net_profit']:.2f}",
            styles['Heading4']
        ),
        Spacer(1, 12),
    ]

    table_rows = [["Invoice #", "Date", "Customer", "Mode", "Tax (Rs.)", "Total (Rs.)"]]
    for inv in data['sales_invoices'][:200]:
        table_rows.append([
            inv.invoice_number,
            timezone.localtime(inv.created_at).strftime('%d-%m-%Y %H:%M'),
            (inv.customer.name if inv.customer else 'Walk-in')[:22],
            inv.payment_mode,
            f"{inv.tax_amount:.2f}",
            f"{inv.grand_total:.2f}",
        ])

    tbl = Table(table_rows, repeatRows=1)
    tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0f172a')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
        ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('ALIGN', (4, 1), (5, -1), 'RIGHT'),
    ]))
    elements.append(tbl)
    doc.build(elements)

    buffer.seek(0)
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="sales_report_{date_from}_{date_to}.pdf"'
    return response


@login_required
def invoice_print_view(request, invoice_id):
    """View to print A4 or 58mm thermal invoice."""
    store = get_user_store(request)
    invoice = get_object_or_404(Invoice.objects.prefetch_related('items__product', 'items__batch'), id=invoice_id, store=store)
    if request.GET.get('reprint') == '1':
        record_activity(
            store, request.user, 'BILL_REPRINT', 'Invoice', invoice.id,
            new_value={'invoice_number': invoice.invoice_number, 'grand_total': str(invoice.grand_total)},
            request=request,
        )
    return render(request, 'invoice_print.html', {'invoice': invoice, 'store': store})


# ==========================================
# PART 5: EXPENSES, ACTIVITY LOG & DAILY CLOSING REPORT
# ==========================================

def _parse_expense_filters(request):
    """Read date range, category, and search query filters cleanly for expense pages/exports."""
    today = timezone.localdate()
    default_from = today.replace(day=1)
    q = request.GET.get('q', '').strip()
    cat = request.GET.get('category', '').strip().upper()
    from_str = request.GET.get('date_from', '').strip()
    to_str = request.GET.get('date_to', '').strip()
    try:
        date_from = datetime.strptime(from_str, '%Y-%m-%d').date() if from_str else default_from
    except ValueError:
        date_from = default_from
    try:
        date_to = datetime.strptime(to_str, '%Y-%m-%d').date() if to_str else today
    except ValueError:
        date_to = today
    if date_from > date_to:
        date_from, date_to = date_to, date_from
    return q, cat, date_from, date_to


@login_required
def expenses_view(request):
    """Store Expense Tracker with pagination, filters, and monthly category summary chart."""
    store = get_user_store(request)
    _materialize_recurring_expenses(store)
    q, cat, date_from, date_to = _parse_expense_filters(request)

    qs = Expense.objects.filter(store=store, date__gte=date_from, date__lte=date_to)
    if cat:
        qs = qs.filter(category=cat)
    if q:
        qs = qs.filter(Q(note__icontains=q) | Q(category__icontains=q))

    filtered_total = qs.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    paginator = Paginator(qs.select_related('created_by'), 20)
    page_obj = paginator.get_page(request.GET.get('page', 1))

    # Monthly summary for current month grouped by category (for cards and chart)
    today = timezone.localdate()
    month_start = today.replace(day=1)
    month_qs = Expense.objects.filter(store=store, date__gte=month_start, date__lte=today)
    month_total = month_qs.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

    label_map = dict(Expense.CATEGORY_CHOICES)
    cat_totals_raw = month_qs.values('category').annotate(total=Sum('amount')).order_by('-total')
    category_summary = [
        {
            'code': row['category'],
            'label': label_map.get(row['category'], row['category']),
            'total': float(row['total'] or 0),
        }
        for row in cat_totals_raw
    ]

    return render(request, 'expenses.html', {
        'store': store,
        'page_obj': page_obj,
        'filtered_total': filtered_total,
        'filtered_count': qs.count(),
        'month_total': month_total,
        'category_summary_json': json.dumps(category_summary),
        'category_summary': category_summary,
        'category_choices': Expense.CATEGORY_CHOICES,
        'payment_modes': Expense.PAYMENT_MODES,
        'query': q,
        'selected_category': cat,
        'date_from': date_from.strftime('%Y-%m-%d'),
        'date_to': date_to.strftime('%Y-%m-%d'),
    })


@login_required
@require_http_methods(["POST"])
def api_expense_save(request):
    """Create or edit an expense entry scoped to the logged-in store."""
    store = get_user_store(request)
    try:
        data = json.loads(request.body) if 'application/json' in (request.content_type or '') else request.POST
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON payload'}, status=400)

    expense_id = str(data.get('expense_id', '')).strip()
    date_str = str(data.get('date', '')).strip()
    category = str(data.get('category', 'OTHER')).strip().upper()
    payment_mode = str(data.get('payment_mode', 'CASH')).strip().upper()
    note = str(data.get('note', '')).strip()[:255]
    amount = _parse_decimal(data.get('amount'), '0.00')
    is_recurring = str(data.get('is_recurring', '')).lower() in ('true', '1', 'on', 'yes')

    if category not in dict(Expense.CATEGORY_CHOICES):
        category = 'OTHER'
    if payment_mode not in dict(Expense.PAYMENT_MODES):
        payment_mode = 'CASH'
    if amount <= Decimal('0.00'):
        return JsonResponse({'error': 'Expense amount must be greater than zero.'}, status=400)

    try:
        exp_date = datetime.strptime(date_str, '%Y-%m-%d').date() if date_str else timezone.localdate()
    except ValueError:
        return JsonResponse({'error': 'Invalid expense date format (use YYYY-MM-DD).'}, status=400)

    rec_day = None
    if is_recurring:
        raw_day = _parse_int(data.get('recurring_day'), exp_date.day)
        rec_day = min(max(1, raw_day), 28)

    if expense_id:
        exp = get_object_or_404(Expense, id=expense_id, store=store)
        old_val = {
            'date': str(exp.date),
            'category': exp.category,
            'amount': str(exp.amount),
            'payment_mode': exp.payment_mode,
            'note': exp.note,
        }
        exp.date = exp_date
        exp.category = category
        exp.amount = amount
        exp.payment_mode = payment_mode
        exp.note = note
        exp.is_recurring = is_recurring
        exp.recurring_day = rec_day
        exp.save()
        record_activity(
            store, request.user, 'EXPENSE_EDIT', 'Expense', exp.id,
            old_value=old_val,
            new_value={'date': str(exp.date), 'category': exp.category, 'amount': str(exp.amount), 'payment_mode': exp.payment_mode, 'note': exp.note},
            request=request,
        )
        msg = 'Expense updated successfully.'
    else:
        exp = Expense.objects.create(
            store=store,
            date=exp_date,
            category=category,
            amount=amount,
            payment_mode=payment_mode,
            note=note,
            is_recurring=is_recurring,
            recurring_day=rec_day,
            created_by=request.user,
        )
        record_activity(
            store, request.user, 'EXPENSE_ADD', 'Expense', exp.id,
            new_value={'date': str(exp.date), 'category': exp.category, 'amount': str(exp.amount), 'payment_mode': exp.payment_mode, 'note': exp.note},
            request=request,
        )
        msg = 'Expense recorded successfully.'

    return JsonResponse({'success': True, 'expense_id': exp.id, 'message': msg})


@login_required
@require_http_methods(["POST"])
def api_expense_delete(request, expense_id):
    """Delete an expense belonging to the current store and log it."""
    store = get_user_store(request)
    exp = get_object_or_404(Expense, id=expense_id, store=store)
    old_val = {'date': str(exp.date), 'category': exp.category, 'amount': str(exp.amount), 'note': exp.note}
    exp.delete()
    record_activity(
        store, request.user, 'EXPENSE_DELETE', 'Expense', expense_id,
        old_value=old_val, request=request,
    )
    return JsonResponse({'success': True, 'message': 'Expense deleted.'})


@login_required
def expenses_export_excel(request):
    """Export filtered expenses to an Excel (.xlsx) workbook."""
    store = get_user_store(request)
    q, cat, date_from, date_to = _parse_expense_filters(request)
    qs = Expense.objects.filter(store=store, date__gte=date_from, date__lte=date_to)
    if cat:
        qs = qs.filter(category=cat)
    if q:
        qs = qs.filter(Q(note__icontains=q) | Q(category__icontains=q))

    total = qs.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Expenses"
    ws.append([f"{store.name} - Expenses ({date_from} to {date_to})"])
    ws.append(["Total Expenses (INR)", float(total)])
    ws.append([])
    ws.append(["Date", "Category", "Payment Mode", "Amount (INR)", "Recurring", "Note"])
    for exp in qs:
        ws.append([str(exp.date), exp.get_category_display(), exp.payment_mode, float(exp.amount), "Yes" if exp.is_recurring else "No", exp.note])

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    response = HttpResponse(buffer.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response['Content-Disposition'] = f'attachment; filename="expenses_{date_from}_{date_to}.xlsx"'
    return response


@login_required
def expenses_export_pdf(request):
    """Export filtered expenses as a formatted PDF file."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    store = get_user_store(request)
    q, cat, date_from, date_to = _parse_expense_filters(request)
    qs = Expense.objects.filter(store=store, date__gte=date_from, date__lte=date_to)
    if cat:
        qs = qs.filter(category=cat)
    if q:
        qs = qs.filter(Q(note__icontains=q) | Q(category__icontains=q))

    total = qs.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4)
    styles = getSampleStyleSheet()
    elements = [
        Paragraph(f"<b>{store.name} - Expense Report</b>", styles['Title']),
        Paragraph(f"Period: {date_from} to {date_to} | Total Expenses: Rs. {total:.2f}", styles['Normal']),
        Spacer(1, 12),
    ]
    rows = [["Date", "Category", "Mode", "Note", "Amount (Rs.)"]]
    for exp in qs[:250]:
        rows.append([str(exp.date), exp.get_category_display(), exp.payment_mode, (exp.note or '-')[:35], f"{exp.amount:.2f}"])
    tbl = Table(rows, repeatRows=1)
    tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0f172a')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
        ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('ALIGN', (4, 1), (4, -1), 'RIGHT'),
    ]))
    elements.append(tbl)
    doc.build(elements)
    buffer.seek(0)
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="expenses_{date_from}_{date_to}.pdf"'
    return response


@login_required
@require_http_methods(["POST"])
def api_cancel_invoice(request, invoice_id):
    """Cancel/refund a store bill, restock units, and enforce day-lock owner verification."""
    store = get_user_store(request)
    invoice = get_object_or_404(Invoice.objects.prefetch_related('items__product', 'items__batch'), id=invoice_id, store=store)
    if invoice.status == 'CANCELLED':
        return JsonResponse({'error': 'Bill is already cancelled.'}, status=400)

    try:
        data = json.loads(request.body) if 'application/json' in (request.content_type or '') else request.POST
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON payload'}, status=400)

    bill_date = timezone.localtime(invoice.created_at).date()
    reason = str(data.get('reason', '')).strip() or 'Cancelled/Refunded by store'
    if _is_day_locked(store, bill_date):
        owner_password = str(data.get('owner_password', ''))
        if not _verify_owner_password(request, store, owner_password):
            return JsonResponse({
                'error': f'Day {bill_date} is closed & locked. Owner password is required to cancel or refund this bill.',
                'requires_owner_password': True,
            }, status=403)
        record_activity(
            store, request.user, 'LOCKED_DAY_BILL_OVERRIDE', 'DailyClosingReport', str(bill_date),
            new_value={'invoice_number': invoice.invoice_number, 'reason': reason},
            request=request,
        )

    old_status = invoice.status
    with transaction.atomic():
        for item in invoice.items.all():
            if item.batch:
                restore_units = max(1, int((Decimal(item.quantity) * item.product.effective_pack_size).quantize(Decimal('1'))))
                item.batch.current_stock += restore_units
                item.batch.save(update_fields=['current_stock'])

        if invoice.payment_mode == 'KHATA' and invoice.customer and invoice.khata_amount > 0:
            cust = invoice.customer
            cust.khata_balance = max(Decimal('0.00'), cust.khata_balance - invoice.khata_amount)
            cust.save(update_fields=['khata_balance'])
            KhataLedger.objects.create(
                customer=cust,
                entry_type='CREDIT',
                amount=invoice.khata_amount,
                invoice=invoice,
                payment_mode='CASH',
                notes=f"Reversal for cancelled {invoice.invoice_number}: {reason}",
                created_by=request.user,
            )

        invoice.status = 'CANCELLED'
        invoice.save(update_fields=['status'])

    record_activity(
        store, request.user, 'BILL_REFUNDED', 'Invoice', invoice.id,
        old_value={'status': old_status, 'grand_total': str(invoice.grand_total)},
        new_value={'status': 'CANCELLED', 'reason': reason},
        request=request,
    )
    return JsonResponse({'success': True, 'message': f'Invoice {invoice.invoice_number} cancelled and stock restored.'})


@login_required
def activity_log_view(request):
    """Owner-only read-only Activity Log page with filters, search, and pagination."""
    store = get_user_store(request)
    if not _is_store_owner(request, store):
        raise PermissionDenied("Only the shop owner can view the Activity Log.")

    q = request.GET.get('q', '').strip()
    action = request.GET.get('action', '').strip().upper()
    user_id = request.GET.get('user_id', '').strip()
    from_str = request.GET.get('date_from', '').strip()
    to_str = request.GET.get('date_to', '').strip()

    qs = ActivityLog.objects.filter(store=store).select_related('user')
    if action:
        qs = qs.filter(action=action)
    if user_id:
        qs = qs.filter(user_id=user_id)
    if from_str:
        try:
            qs = qs.filter(timestamp__date__gte=datetime.strptime(from_str, '%Y-%m-%d').date())
        except ValueError:
            pass
    if to_str:
        try:
            qs = qs.filter(timestamp__date__lte=datetime.strptime(to_str, '%Y-%m-%d').date())
        except ValueError:
            pass
    if q:
        qs = qs.filter(
            Q(username_snapshot__icontains=q)
            | Q(entity_type__icontains=q)
            | Q(entity_id__icontains=q)
            | Q(old_value__icontains=q)
            | Q(new_value__icontains=q)
            | Q(action__icontains=q)
        )

    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get('page', 1))

    distinct_actions = ActivityLog.objects.filter(store=store).values_list('action', flat=True).distinct().order_by('action')
    distinct_user_ids = ActivityLog.objects.filter(store=store, user__isnull=False).values_list('user_id', flat=True).distinct()
    log_users = User.objects.filter(id__in=distinct_user_ids).order_by('username')

    return render(request, 'activity_log.html', {
        'store': store,
        'page_obj': page_obj,
        'total_logs': qs.count(),
        'distinct_actions': distinct_actions,
        'log_users': log_users,
        'query': q,
        'selected_action': action,
        'selected_user_id': user_id,
        'date_from': from_str,
        'date_to': to_str,
    })


def _build_daily_closing_data(store, target_date):
    """Compute sales, mode breakdown, expenses, Khata recovery, cash in hand, top 5, and low stock for a day."""
    _materialize_recurring_expenses(store, up_to_date=target_date)

    day_invoices = Invoice.objects.filter(
        store=store,
        created_at__date=target_date,
    ).exclude(status='CANCELLED')

    total_sales = day_invoices.aggregate(total=Sum('grand_total'))['total'] or Decimal('0.00')
    bills_count = day_invoices.count()
    cash_sales = day_invoices.filter(payment_mode='CASH').aggregate(total=Sum('grand_total'))['total'] or Decimal('0.00')
    upi_sales = day_invoices.filter(payment_mode='UPI').aggregate(total=Sum('grand_total'))['total'] or Decimal('0.00')
    card_sales = day_invoices.filter(payment_mode='CARD').aggregate(total=Sum('grand_total'))['total'] or Decimal('0.00')
    khata_sales = day_invoices.filter(payment_mode='KHATA').aggregate(total=Sum('grand_total'))['total'] or Decimal('0.00')

    day_expenses_qs = Expense.objects.filter(store=store, date=target_date)
    total_expenses = day_expenses_qs.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    cash_expenses = day_expenses_qs.filter(payment_mode='CASH').aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

    khata_credits = KhataLedger.objects.filter(
        customer__store=store,
        entry_type='CREDIT',
        created_at__date=target_date,
        invoice__isnull=True,
    )
    khata_collected = khata_credits.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    cash_khata_collected = khata_credits.filter(payment_mode='CASH').aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

    expected_cash_in_hand = cash_sales + cash_khata_collected - cash_expenses

    top_items_qs = (
        InvoiceItem.objects.filter(invoice__in=day_invoices)
        .values('product__name', 'product__sku')
        .annotate(total_qty=Sum('quantity'), total_amt=Sum('total_amount'))
        .order_by('-total_qty', '-total_amt')[:5]
    )
    top_products = [
        {
            'name': row['product__name'],
            'sku': row['product__sku'],
            'qty': int(row['total_qty'] or 0),
            'revenue': float(row['total_amt'] or 0),
        }
        for row in top_items_qs
    ]

    all_active = Product.objects.filter(store=store, is_active=True).prefetch_related('batches')
    low_stock_items = [
        {
            'id': p.id,
            'name': p.name,
            'sku': p.sku,
            'stock': p.total_stock,
            'unit': p.unit,
            'min_alert': p.min_stock_alert,
        }
        for p in all_active
        if p.is_low_stock
    ][:15]

    return {
        'closing_date': target_date,
        'total_sales': total_sales,
        'bills_count': bills_count,
        'cash_sales': cash_sales,
        'upi_sales': upi_sales,
        'card_sales': card_sales,
        'khata_sales': khata_sales,
        'total_expenses': total_expenses,
        'cash_expenses': cash_expenses,
        'khata_collected': khata_collected,
        'cash_khata_collected': cash_khata_collected,
        'expected_cash_in_hand': expected_cash_in_hand,
        'top_products': top_products,
        'low_stock_items': low_stock_items,
    }


@login_required
def daily_closing_view(request):
    """Daily Closing Report ('Close Day') page with cash reconciliation, print & WhatsApp share."""
    store = get_user_store(request)
    date_str = request.GET.get('date', '').strip()
    try:
        target_date = datetime.strptime(date_str, '%Y-%m-%d').date() if date_str else timezone.localdate()
    except ValueError:
        target_date = timezone.localdate()

    data = _build_daily_closing_data(store, target_date)
    existing_report = DailyClosingReport.objects.filter(store=store, closing_date=target_date).first()

    # Build WhatsApp summary text for instant 1-click owner share (no paid API required)
    wa_lines = [
        f"*{store.name} - Daily Closing ({target_date})*",
        f"Total Sales: Rs.{data['total_sales']:.2f} ({data['bills_count']} bills)",
        f"Cash: Rs.{data['cash_sales']:.2f} | UPI: Rs.{data['upi_sales']:.2f} | Card: Rs.{data['card_sales']:.2f} | Khata: Rs.{data['khata_sales']:.2f}",
        f"Khata Collected: Rs.{data['khata_collected']:.2f} | Expenses: Rs.{data['total_expenses']:.2f}",
        f"Expected Cash in Hand: Rs.{data['expected_cash_in_hand']:.2f}",
    ]
    if existing_report:
        wa_lines.append(
            f"Actual Cash: Rs.{existing_report.actual_cash_counted:.2f} (Diff: Rs.{existing_report.cash_difference:+.2f}) [LOCKED]"
        )
    wa_text = urllib.parse.quote("\n".join(wa_lines))
    owner_phone = ''.join(filter(str.isdigit, store.phone or ''))
    if len(owner_phone) == 10:
        owner_phone = f"91{owner_phone}"
    whatsapp_url = f"https://wa.me/{owner_phone}?text={wa_text}" if owner_phone else f"https://wa.me/?text={wa_text}"

    return render(request, 'daily_closing.html', {
        'store': store,
        'target_date': target_date.strftime('%Y-%m-%d'),
        'data': data,
        'existing_report': existing_report,
        'whatsapp_url': whatsapp_url,
        'summary_share_text': "\n".join(wa_lines),
    })


@login_required
@require_http_methods(["POST"])
def api_close_day(request):
    """Save reconciliation count and lock the closing report for a given date."""
    store = get_user_store(request)
    try:
        payload = json.loads(request.body) if 'application/json' in (request.content_type or '') else request.POST
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON payload'}, status=400)

    date_str = str(payload.get('closing_date', '')).strip()
    try:
        target_date = datetime.strptime(date_str, '%Y-%m-%d').date() if date_str else timezone.localdate()
    except ValueError:
        return JsonResponse({'error': 'Invalid closing date.'}, status=400)

    existing = DailyClosingReport.objects.filter(store=store, closing_date=target_date).first()
    if existing and existing.is_locked:
        owner_password = str(payload.get('owner_password', ''))
        if not _verify_owner_password(request, store, owner_password):
            return JsonResponse({
                'error': f'{target_date} is already closed & locked. Enter owner password to re-close/update.',
                'requires_owner_password': True,
            }, status=403)

    actual_cash = _parse_decimal(payload.get('actual_cash_counted'), '0.00')
    notes = str(payload.get('notes', '')).strip()[:255]
    data = _build_daily_closing_data(store, target_date)
    cash_diff = actual_cash - data['expected_cash_in_hand']

    report, created = DailyClosingReport.objects.update_or_create(
        store=store,
        closing_date=target_date,
        defaults={
            'total_sales': data['total_sales'],
            'bills_count': data['bills_count'],
            'cash_sales': data['cash_sales'],
            'upi_sales': data['upi_sales'],
            'card_sales': data['card_sales'],
            'khata_sales': data['khata_sales'],
            'total_expenses': data['total_expenses'],
            'cash_expenses': data['cash_expenses'],
            'khata_collected': data['khata_collected'],
            'cash_khata_collected': data['cash_khata_collected'],
            'expected_cash_in_hand': data['expected_cash_in_hand'],
            'actual_cash_counted': actual_cash,
            'cash_difference': cash_diff,
            'top_products_json': json.dumps(data['top_products']),
            'low_stock_json': json.dumps(data['low_stock_items']),
            'notes': notes,
            'is_locked': True,
            'closed_by': request.user,
        },
    )

    record_activity(
        store, request.user, 'DAY_CLOSED', 'DailyClosingReport', report.id,
        new_value={
            'date': str(target_date),
            'total_sales': str(data['total_sales']),
            'expected_cash': str(data['expected_cash_in_hand']),
            'actual_cash': str(actual_cash),
            'difference': str(cash_diff),
        },
        request=request,
    )
    return JsonResponse({
        'success': True,
        'report_id': report.id,
        'cash_difference': float(cash_diff),
        'message': f'Day {target_date} closed & locked successfully!',
    })


@login_required
def closing_history_view(request):
    """Paginated list of past daily closing reports for this shop."""
    store = get_user_store(request)
    qs = DailyClosingReport.objects.filter(store=store).select_related('closed_by')
    paginator = Paginator(qs, 20)
    page_obj = paginator.get_page(request.GET.get('page', 1))
    return render(request, 'closing_history.html', {'store': store, 'page_obj': page_obj})


@login_required
def closing_export_pdf(request):
    """Export daily closing report summary as a printable PDF."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    store = get_user_store(request)
    date_str = request.GET.get('date', '').strip()
    try:
        target_date = datetime.strptime(date_str, '%Y-%m-%d').date() if date_str else timezone.localdate()
    except ValueError:
        target_date = timezone.localdate()

    data = _build_daily_closing_data(store, target_date)
    report = DailyClosingReport.objects.filter(store=store, closing_date=target_date).first()

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4)
    styles = getSampleStyleSheet()
    elements = [
        Paragraph(f"<b>{store.name} - Daily Closing Report</b>", styles['Title']),
        Paragraph(f"Date: {target_date} | Status: {'LOCKED' if (report and report.is_locked) else 'OPEN'}", styles['Normal']),
        Spacer(1, 12),
    ]

    summary_rows = [
        ["Metric", "Value"],
        ["Total Sales (Bills)", f"Rs. {data['total_sales']:.2f} ({data['bills_count']} bills)"],
        ["Cash Sales", f"Rs. {data['cash_sales']:.2f}"],
        ["UPI Sales", f"Rs. {data['upi_sales']:.2f}"],
        ["Card Sales", f"Rs. {data['card_sales']:.2f}"],
        ["Khata Credit Sales", f"Rs. {data['khata_sales']:.2f}"],
        ["Khata Collected (Cash / Total)", f"Rs. {data['cash_khata_collected']:.2f} / Rs. {data['khata_collected']:.2f}"],
        ["Expenses (Cash / Total)", f"Rs. {data['cash_expenses']:.2f} / Rs. {data['total_expenses']:.2f}"],
        ["Expected Net Cash in Hand", f"Rs. {data['expected_cash_in_hand']:.2f}"],
    ]
    if report:
        summary_rows.append(["Actual Cash Counted", f"Rs. {report.actual_cash_counted:.2f}"])
        summary_rows.append(["Cash Difference (Short/Excess)", f"Rs. {report.cash_difference:+.2f}"])

    tbl = Table(summary_rows, repeatRows=1)
    tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0f172a')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
        ('FONTSIZE', (0, 0), (-1, -1), 9),
    ]))
    elements.append(tbl)

    if data['top_products']:
        elements.append(Spacer(1, 14))
        elements.append(Paragraph("<b>Top 5 Selling Products</b>", styles['Heading4']))
        top_rows = [["Product", "Qty Sold", "Revenue (Rs.)"]]
        for tp in data['top_products']:
            top_rows.append([tp['name'][:35], str(tp['qty']), f"{tp['revenue']:.2f}"])
        top_tbl = Table(top_rows, repeatRows=1)
        top_tbl.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#16a34a')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
            ('FONTSIZE', (0, 0), (-1, -1), 8),
        ]))
        elements.append(top_tbl)

    doc.build(elements)
    buffer.seek(0)
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="daily_closing_{target_date}.pdf"'
    return response


# ==========================================
# BARCODE GENERATOR & PRINTABLE STICKERS
# ==========================================

def _generate_code128_svg(code_value):
    """Render a crisp Code-128 barcode SVG string for a product SKU."""
    from reportlab.graphics.barcode import createBarcodeDrawing

    safe_val = ''.join(ch for ch in str(code_value or 'VS0001') if 32 <= ord(ch) <= 126)[:48] or 'VS0001'
    drawing = createBarcodeDrawing('Code128', value=safe_val, barWidth=1.35, barHeight=46, humanReadable=False)
    svg_raw = drawing.asString('svg')
    if isinstance(svg_raw, bytes):
        svg_raw = svg_raw.decode('utf-8', errors='ignore')
    # Strip XML declaration so SVG embeds cleanly inside HTML templates
    return re.sub(r'^<\?xml[^>]*\?>\s*<!DOCTYPE[^>]*>\s*', '', svg_raw).strip()


@login_required
def api_product_barcode_svg(request, product_id):
    """Return vector SVG Code-128 barcode image for a store's product SKU."""
    store = get_user_store(request)
    product = get_object_or_404(Product, id=product_id, store=store)
    svg_markup = _generate_code128_svg(product.sku)
    return HttpResponse(svg_markup, content_type='image/svg+xml')


@login_required
def barcode_labels_print_view(request):
    """Render printable A4 barcode sticker sheet for selected or all active products."""
    store = get_user_store(request)
    ids_raw = request.GET.get('ids', '').strip()
    qs = Product.objects.filter(store=store, is_active=True).prefetch_related('batches').order_by('name')
    if ids_raw:
        id_list = [int(x) for x in ids_raw.split(',') if x.strip().isdigit()]
        if id_list:
            qs = qs.filter(id__in=id_list)

    labels = [
        {'product': prod, 'barcode_svg': _generate_code128_svg(prod.sku)}
        for prod in qs[:200]
    ]
    return render(request, 'barcode_labels.html', {'store': store, 'labels': labels})
