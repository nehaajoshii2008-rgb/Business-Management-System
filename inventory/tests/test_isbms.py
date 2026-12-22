"""Comprehensive pytest suite for VyaparSetu (Parts 1-4):
- Part 1: KYC validation (PAN, Aadhaar Verhoeff, GSTIN), Fernet encryption, last-4-only Aadhaar, rate limit
- Part 2: Razorpay webhook signature verification, idempotent invoice creation, owner manual fallback audit log
- Part 3: Pack-size unit conversion (stock / pack_size * cost_price), POS GST math, Khata part-payments, exports
- Part 4: Per-shop isolation & auth protection
"""

import hmac
import hashlib
import json
import re
from decimal import Decimal
from datetime import timedelta
import pytest
from django.contrib.auth.models import User
from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from inventory.models import (
    StoreProfile,
    Product,
    Batch,
    Customer,
    Invoice,
    KhataLedger,
    UpiPaymentSession,
    ManualPaymentAuditLog,
    KycVerificationAttempt,
    Expense,
    ActivityLog,
    DailyClosingReport,
)
from inventory.services.audit import record_activity
from inventory.services.kyc import (
    validate_pan_card,
    validate_aadhaar_verhoeff,
    validate_gstin,
    encrypt_pan,
    decrypt_pan,
    mask_pan,
)


def _verhoeff_aadhaar(prefix11: str) -> str:
    """Compute a valid Verhoeff 12-digit Aadhaar test number from an 11-digit prefix."""
    from inventory.services.kyc import VERHOEFF_D, VERHOEFF_P

    inv_table = [0, 4, 3, 2, 1, 5, 6, 7, 8, 9]
    c = 0
    for i, digit in enumerate(reversed([int(x) for x in prefix11])):
        c = VERHOEFF_D[c][VERHOEFF_P[(i + 1) % 8][digit]]
    return prefix11 + str(inv_table[c])


VALID_AADHAAR = _verhoeff_aadhaar("23456789012")
BAD_AADHAAR = VALID_AADHAAR[:-1] + ("0" if VALID_AADHAAR[-1] != "0" else "1")


def _gstin_checksum(prefix14: str) -> str:
    """Compute Mod-36 GSTIN check digit for valid test GSTIN strings."""
    alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    total = 0
    for idx, ch in enumerate(prefix14):
        factor = 1 if idx % 2 == 0 else 2
        prod = alphabet.index(ch) * factor
        total += (prod // 36) + (prod % 36)
    return alphabet[(36 - (total % 36)) % 36]


@pytest.mark.django_db
class TestKycValidationAndPrivacy:
    def test_pan_aadhaar_gstin_validators(self):
        assert validate_pan_card("abcpk1234f")[0] is True
        assert validate_pan_card("ABCDE1234F")[0] is False  # 'D' invalid 4th char
        assert validate_pan_card("12345ABCDE")[0] is False

        # Verhoeff valid vs invalid Aadhaar
        assert validate_aadhaar_verhoeff(VALID_AADHAAR) is True
        assert validate_aadhaar_verhoeff(BAD_AADHAAR) is False
        assert validate_aadhaar_verhoeff("12345") is False

        # Valid checksum GSTIN vs invalid checksum GSTIN
        valid_gstin = "27ABCPK1234F1Z" + _gstin_checksum("27ABCPK1234F1Z")
        assert validate_gstin(valid_gstin)[0] is True
        bad_last = "0" if valid_gstin[-1] != "0" else "1"
        assert validate_gstin("27ABCPK1234F1Z" + bad_last)[0] is False

    def test_pan_encryption_and_no_full_aadhaar_field(self):
        token = encrypt_pan("ABCPK1234F")
        assert token != "ABCPK1234F"
        assert decrypt_pan(token) == "ABCPK1234F"
        assert mask_pan("ABCPK1234F") == "ABCPK****F"

        field_names = {f.name for f in StoreProfile._meta.get_fields()}
        assert "aadhaar_number" not in field_names
        assert "pan_number" not in field_names
        assert "aadhaar_last4" in field_names
        assert "pan_encrypted" in field_names

    def test_registration_requires_consent_and_encrypts_kyc(self):
        client = Client()
        # Missing consent must be rejected
        resp = client.post(reverse("register"), {
            "username": "shop_kyc_1",
            "password": "StrongPassword!123",
            "shop_name": "Kiran Kirana",
            "owner_full_name": "Ramesh Patil",
            "pan_number": "ABCPK1234F",
            "aadhaar_number": VALID_AADHAAR,
        })
        assert resp.status_code == 200
        assert not User.objects.filter(username="shop_kyc_1").exists()

        # With consent -> user + encrypted PAN + last-4 Aadhaar created
        resp_ok = client.post(reverse("register"), {
            "username": "shop_kyc_1",
            "password": "StrongPassword!123",
            "shop_name": "Kiran Kirana",
            "owner_full_name": "Ramesh Patil",
            "pan_number": "ABCPK1234F",
            "aadhaar_number": VALID_AADHAAR,
            "kyc_consent": "on",
        })
        assert resp_ok.status_code == 302
        store = StoreProfile.objects.get(owner__username="shop_kyc_1")
        assert store.aadhaar_last4 == VALID_AADHAAR[-4:]
        assert store.pan_masked == "ABCPK****F"
        assert decrypt_pan(store.pan_encrypted) == "ABCPK1234F"
        assert store.kyc_consent_given is True

    def test_kyc_otp_rate_limiting(self, settings):
        settings.DEBUG = True
        client = Client()
        for idx in range(5):
            r = client.post(
                reverse("api_kyc_send_otp"),
                data=json.dumps({"aadhaar_number": VALID_AADHAAR}),
                content_type="application/json",
            )
            assert r.status_code == 200, f"Attempt {idx + 1} failed: {r.content}"

        r6 = client.post(
            reverse("api_kyc_send_otp"),
            data=json.dumps({"aadhaar_number": VALID_AADHAAR}),
            content_type="application/json",
        )
        assert r6.status_code == 429
        assert KycVerificationAttempt.objects.count() >= 5

    def test_real_email_otp_and_attempt_lockout_security(self, monkeypatch):
        monkeypatch.setenv("KYC_PROVIDER", "email_otp")
        client = Client()

        # 1. Requires valid email in email_otp mode
        no_email = client.post(
            reverse("api_kyc_send_otp"),
            data=json.dumps({"aadhaar_number": VALID_AADHAAR}),
            content_type="application/json",
        )
        assert no_email.status_code == 400

        # 2. Sends random cryptographic OTP to email and NEVER returns demo_otp in JSON
        mail.outbox.clear()
        sent = client.post(
            reverse("api_kyc_send_otp"),
            data=json.dumps({"aadhaar_number": VALID_AADHAAR, "email": "owner@vyapar.test"}),
            content_type="application/json",
        )
        assert sent.status_code == 200
        sent_data = sent.json()
        assert "demo_otp_hint" not in sent_data
        assert len(mail.outbox) == 1
        match = re.search(r"\b(\d{6})\b", mail.outbox[0].body)
        assert match is not None
        real_otp = match.group(1)

        # 3. Wrong OTP decrements attempts & rejects; correct OTP succeeds once and cannot be replayed
        wrong = client.post(
            reverse("api_kyc_verify_otp"),
            data=json.dumps({"otp": "000000"}),
            content_type="application/json",
        )
        assert wrong.status_code == 400
        assert "2 attempt(s) left" in wrong.json()["error"]

        good = client.post(
            reverse("api_kyc_verify_otp"),
            data=json.dumps({"otp": real_otp}),
            content_type="application/json",
        )
        assert good.status_code == 200
        assert good.json()["verified"] is True

        # Replay of the same OTP must be rejected
        replay = client.post(
            reverse("api_kyc_verify_otp"),
            data=json.dumps({"otp": real_otp}),
            content_type="application/json",
        )
        assert replay.status_code == 400

    def test_brevo_https_email_otp_and_no_random_otp_in_prod(self, monkeypatch, settings):
        from unittest.mock import patch

        client = Client()

        # 1. Production (DEBUG=False) in sandbox mode must NOT generate or leak random OTPs
        settings.DEBUG = False
        monkeypatch.setenv("KYC_PROVIDER", "sandbox")
        blocked = client.post(
            reverse("api_kyc_send_otp"),
            data=json.dumps({"aadhaar_number": VALID_AADHAAR, "email": "shop@example.com"}),
            content_type="application/json",
        )
        assert blocked.status_code == 400
        assert "demo_otp_hint" not in blocked.json()

        # 2. Configuring BREVO_API_KEY auto-switches to real email_otp via HTTPS Port 443
        monkeypatch.setenv("BREVO_API_KEY", "xkeysib-test-123")
        monkeypatch.setenv("BREVO_SENDER_EMAIL", "sender@example.com")
        captured = {}

        def fake_brevo_http(url, payload, headers, timeout=12):
            captured["url"] = url
            captured["payload"] = payload
            captured["headers"] = headers
            return {"messageId": "<brevo-msg-1>"}

        with patch("inventory.services.kyc._http_json", side_effect=fake_brevo_http):
            res = client.post(
                reverse("api_kyc_send_otp"),
                data=json.dumps({"aadhaar_number": VALID_AADHAAR, "email": "owner@shop.in"}),
                content_type="application/json",
            )
            assert res.status_code == 200
            assert "demo_otp_hint" not in res.json()
            assert res.json()["provider"] == "email_otp"

        assert captured["url"] == "https://api.brevo.com/v3/smtp/email"
        assert captured["headers"]["api-key"] == "xkeysib-test-123"
        m = re.search(r"\b(\d{6})\b", captured["payload"]["textContent"])
        assert m is not None
        ok = client.post(
            reverse("api_kyc_verify_otp"),
            data=json.dumps({"otp": m.group(1)}),
            content_type="application/json",
        )
        assert ok.status_code == 200
        assert ok.json()["verified"] is True

    def test_real_sms_otp_dispatch_and_verification(self, monkeypatch):
        from unittest.mock import patch

        monkeypatch.setenv("KYC_PROVIDER", "sms_otp")
        monkeypatch.setenv("FAST2SMS_API_KEY", "test_fast2sms_secret")
        client = Client()

        # 1. Invalid phone rejected clearly
        bad_phone = client.post(
            reverse("api_kyc_send_otp"),
            data=json.dumps({"aadhaar_number": VALID_AADHAAR, "phone": "12345"}),
            content_type="application/json",
        )
        assert bad_phone.status_code == 400

        # 2. Valid Indian mobile dispatches real SMS gateway call and never leaks OTP in response JSON
        captured = {}

        def fake_http_json(url, payload, headers, timeout=12):
            captured["url"] = url
            captured["payload"] = payload
            captured["headers"] = headers
            return {"return": True}

        with patch("inventory.services.kyc._http_json", side_effect=fake_http_json):
            sent = client.post(
                reverse("api_kyc_send_otp"),
                data=json.dumps({"aadhaar_number": VALID_AADHAAR, "phone": "+91 9876543210"}),
                content_type="application/json",
            )
        assert sent.status_code == 200
        sent_json = sent.json()
        assert "demo_otp_hint" not in sent_json
        assert "XXXXXX3210" in sent_json["message"]
        assert captured["payload"]["numbers"] == "9876543210"
        real_sms_otp = captured["payload"]["variables_values"]

        # 3. Verify using dispatched SMS OTP -> succeeds & marks session verified
        verified = client.post(
            reverse("api_kyc_verify_otp"),
            data=json.dumps({"otp": real_sms_otp}),
            content_type="application/json",
        )
        assert verified.status_code == 200
        assert verified.json()["verified"] is True

    def test_live_uidai_sandbox_in_aadhaar_and_pan_adapter(self, monkeypatch):
        from unittest.mock import patch

        monkeypatch.setenv("KYC_PROVIDER", "sandbox_in")
        monkeypatch.setenv("KYC_API_KEY", "key_live_123")
        monkeypatch.setenv("KYC_API_SECRET", "sec_live_456")

        calls = []

        def fake_uidai_http(url, payload, headers, timeout=12):
            calls.append((url, payload, headers))
            if url.endswith("/authenticate"):
                return {"access_token": "jwt_tok_999"}
            if url.endswith("/kyc/aadhaar/okyc/otp"):
                return {"data": {"reference_id": "UIDAI-TXN-777"}}
            if url.endswith("/kyc/aadhaar/okyc/otp/verify"):
                return {"data": {"status": "VALID", "reference_id": "UIDAI-TXN-777", "name": "Ramesh Patil"}}
            if url.endswith("/kyc/pan/verify"):
                return {"data": {"status": "VALID", "name_as_per_pan_match": True}, "transaction_id": "PAN-TXN-888"}
            return {}

        client = Client()
        with patch("inventory.services.kyc._http_json", side_effect=fake_uidai_http):
            s = client.post(
                reverse("api_kyc_send_otp"),
                data=json.dumps({"aadhaar_number": VALID_AADHAAR}),
                content_type="application/json",
            )
            assert s.status_code == 200
            assert s.json()["txn_id"] == "UIDAI-TXN-777"
            assert "demo_otp_hint" not in s.json()

            v = client.post(
                reverse("api_kyc_verify_otp"),
                data=json.dumps({"otp": "654321"}),
                content_type="application/json",
            )
            assert v.status_code == 200
            assert v.json()["verified"] is True

        assert any(c[0].endswith("/kyc/aadhaar/okyc/otp") for c in calls)
        assert any(c[0].endswith("/kyc/aadhaar/okyc/otp/verify") for c in calls)

    def test_digilocker_oauth_pkce_state_security_and_live_exchange(self, monkeypatch):
        from unittest.mock import patch
        from urllib.parse import urlparse, parse_qs

        # 1. Sandbox DigiLocker OAuth start sets CSRF state + PKCE verifier
        client = Client()
        start_resp = client.get(reverse("kyc_digilocker_start") + "?next=register")
        assert start_resp.status_code == 200
        oauth_sess = client.session["digilocker_oauth"]
        state = oauth_sess["state"]
        assert len(oauth_sess["code_verifier"]) >= 40

        # Tampered state must be rejected cleanly
        bad_cb = client.get(reverse("kyc_digilocker_callback"), {"code": "DIGI-OK", "state": "wrong-state"})
        assert bad_cb.status_code == 302
        assert "kyc_aadhaar_verified" not in client.session

        # Fresh start -> valid callback -> Zero Aadhaar Exposure registration works
        client.get(reverse("kyc_digilocker_start") + "?next=register")
        state = client.session["digilocker_oauth"]["state"]
        good_cb = client.get(reverse("kyc_digilocker_callback"), {"code": "DIGI-OK", "state": state})
        assert good_cb.status_code == 302
        assert client.session["kyc_aadhaar_verified"]["digilocker_verified"] is True

        # Register without entering raw 12-digit Aadhaar (Zero Aadhaar Exposure)
        reg_resp = client.post(
            reverse("register"),
            data={
                "shop_name": "DigiLocker Store",
                "owner_full_name": "Ramesh Joshi",
                "store_type": "GENERAL",
                "username": "9811223344",
                "password": "StrongPassword!123",
                "upi_id": "ramesh@upi",
                "pan_number": "ABCPE1234F",
                "kyc_consent": "on",
            },
        )
        assert reg_resp.status_code == 302
        created_store = StoreProfile.objects.get(owner__username="9811223344")
        assert created_store.kyc_status == "VERIFIED"

        # 2. Live DigiLocker OAuth 2.0 mode redirects to DigiLocker with PKCE S256 & exchanges code
        monkeypatch.setenv("DIGILOCKER_CLIENT_ID", "dl_client_999")
        monkeypatch.setenv("DIGILOCKER_CLIENT_SECRET", "dl_secret_999")

        live_start = client.get(reverse("kyc_digilocker_start") + "?next=kyc_verify")
        assert live_start.status_code == 302
        parsed = urlparse(live_start["Location"])
        qs = parse_qs(parsed.query)
        assert parsed.path == "/public/oauth2/1/authorize"
        assert qs["code_challenge_method"] == ["S256"]
        assert qs["client_id"] == ["dl_client_999"]
        live_state = qs["state"][0]

        with patch(
            "inventory.services.kyc._http_form_json",
            return_value={"access_token": "dl_access_tok_123"},
        ) as mock_tok, patch(
            "inventory.services.kyc._http_get_json",
            return_value={"digilockerid": "DL-USER-8877", "name": "Ramesh Joshi", "masked_aadhaar": "XXXX-XXXX-4740"},
        ):
            live_cb = client.get(
                reverse("kyc_digilocker_callback"),
                {"code": "AUTH-CODE-XYZ", "state": live_state},
            )
            assert live_cb.status_code == 302
            assert mock_tok.call_count == 1
            created_store.refresh_from_db()
            assert created_store.kyc_status == "VERIFIED"
            assert created_store.aadhaar_last4 == "4740"
            assert created_store.kyc_provider == "digilocker_oauth2"


@pytest.mark.django_db
class TestPosBillingUnitConversionKhata:
    def setup_method(self):
        self.user = User.objects.create_user(username="pos_owner", password="OwnerPassword!123")
        self.store = StoreProfile.objects.create(owner=self.user, name="Perfume & Kirana")
        self.product = Product.objects.create(
            store=self.store,
            name="Attar Bottle 500ml",
            sku="ATTAR500",
            unit="ml",
            pack_size=Decimal("500.000"),
            gst_rate=Decimal("18.00"),
            min_stock_alert=3,
        )
        self.batch = Batch.objects.create(
            product=self.product,
            batch_number="B1",
            selling_price=Decimal("300.00"),
            mrp=Decimal("350.00"),
            cost_price=Decimal("200.00"),
            current_stock=1000,  # 1000 ml = 2 bottles (each cost 200 => total ₹400.00)
        )
        self.client = Client()
        assert self.client.login(username="pos_owner", password="OwnerPassword!123")

    def test_pack_size_unit_conversion_and_dead_stock_capital(self):
        assert self.product.total_stock == 1000
        assert self.product.total_packs == Decimal("2.00")
        assert self.product.stock_cost_value() == Decimal("400.00")
        assert self.product.is_low_stock is True  # 2 packs <= min_stock_alert 3

        # Analytics dead-stock blocked capital should convert 1000ml / 500 * 200 = ₹400.00
        resp = self.client.get(reverse("analytics_dashboard"))
        assert resp.status_code == 200
        assert resp.context["total_blocked_capital"] == Decimal("400.00")

    def test_pos_checkout_gst_and_unit_stock_deduction(self):
        payload = {
            "client_invoice_id": "cli-gst-1",
            "payment_mode": "CASH",
            "is_gst": True,
            "discount_amount": 0,
            "items": [
                {
                    "product_id": self.product.id,
                    "batch_id": self.batch.id,
                    "quantity": 1,
                    "unit_price": "300.00",
                }
            ],
        }
        resp = self.client.post(
            reverse("api_create_invoice"),
            data=json.dumps(payload),
            content_type="application/json",
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["success"] is True

        inv = Invoice.objects.get(id=data["invoice_id"])
        assert inv.grand_total == Decimal("300.00")
        # 18% GST inclusive: tax = 300 - (300 / 1.18) = 45.76
        assert inv.tax_amount == Decimal("45.76")
        assert inv.subtotal == Decimal("254.24")

        # 1 bottle * 500 ml pack_size => 500 ml deducted -> 500 ml remaining
        self.batch.refresh_from_db()
        assert self.batch.current_stock == 500

    def test_khata_udhaar_part_payment_and_history(self):
        # 1. Sell ₹300 on KHATA
        resp = self.client.post(
            reverse("api_create_invoice"),
            data=json.dumps({
                "client_invoice_id": "cli-khata-1",
                "payment_mode": "KHATA",
                "is_gst": False,
                "customer_phone": "9876501234",
                "customer_name": "Suresh Kale",
                "items": [{"product_id": self.product.id, "batch_id": self.batch.id, "quantity": 1, "unit_price": "300.00"}],
            }),
            content_type="application/json",
        )
        assert resp.status_code == 200
        cust = Customer.objects.get(store=self.store, phone="9876501234")
        assert cust.khata_balance == Decimal("300.00")

        # 2. Attempt overpayment -> 400
        bad_pay = self.client.post(
            reverse("api_settle_khata"),
            data=json.dumps({"customer_id": cust.id, "amount": 500, "payment_mode": "CASH"}),
            content_type="application/json",
        )
        assert bad_pay.status_code == 400

        # 3. Valid part-payment ₹100
        part_pay = self.client.post(
            reverse("api_settle_khata"),
            data=json.dumps({
                "customer_id": cust.id,
                "amount": 100,
                "payment_mode": "UPI",
                "notes": "First part payment",
            }),
            content_type="application/json",
        )
        assert part_pay.status_code == 200
        assert part_pay.json()["is_partial"] is True
        cust.refresh_from_db()
        assert cust.khata_balance == Decimal("200.00")

        # 4. Customer payment history shows both debit & credit
        hist = self.client.get(reverse("api_khata_customer_history", args=[cust.id]))
        assert hist.status_code == 200
        entries = hist.json()["entries"]
        assert len(entries) == 2
        assert {e["entry_type"] for e in entries} == {"DEBIT", "CREDIT"}

    def test_sales_exports_excel_and_pdf(self):
        excel_resp = self.client.get(reverse("analytics_export_excel"))
        assert excel_resp.status_code == 200
        assert "spreadsheetml" in excel_resp["Content-Type"]

        pdf_resp = self.client.get(reverse("analytics_export_pdf"))
        assert pdf_resp.status_code == 200
        assert pdf_resp["Content-Type"] == "application/pdf"


@pytest.mark.django_db
class TestWebhookIdempotencyAndSecurityIsolation:
    def setup_method(self):
        self.user_a = User.objects.create_user(username="shop_a", password="PasswordA!123")
        self.store_a = StoreProfile.objects.create(
            owner=self.user_a,
            name="Store A",
            payment_gateway="RAZORPAY",
            razorpay_key_id="rzp_test_key",
            razorpay_key_secret="rzp_test_secret",
        )
        self.prod_a = Product.objects.create(
            store=self.store_a,
            name="Store A Item",
            sku="SKU_A_1",
        )
        self.batch_a = Batch.objects.create(
            product=self.prod_a,
            batch_number="BA1",
            selling_price=Decimal("100.00"),
            mrp=Decimal("100.00"),
            cost_price=Decimal("70.00"),
            current_stock=10,
        )

        self.user_b = User.objects.create_user(username="shop_b", password="PasswordB!123")
        self.store_b = StoreProfile.objects.create(owner=self.user_b, name="Store B")

    def test_razorpay_webhook_signature_and_idempotent_bill_creation(self, monkeypatch):
        monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "whsec_test_123")
        session = UpiPaymentSession.objects.create(
            store=self.store_a,
            qr_id="qr_test_12345",
            client_invoice_id="cli-wh-1",
            amount=Decimal("100.00"),
            gateway="RAZORPAY",
            status="PENDING",
            pending_cart_json=json.dumps({
                "client_invoice_id": "cli-wh-1",
                "payment_mode": "UPI",
                "is_gst": False,
                "items": [{"product_id": self.prod_a.id, "batch_id": self.batch_a.id, "quantity": 1, "unit_price": "100.00"}],
            }),
        )
        event_payload = {
            "event": "qr_code.credited",
            "payload": {
                "qr_code": {"entity": {"id": "qr_test_12345"}},
                "payment": {
                    "entity": {
                        "id": "pay_rzp_999",
                        "notes": {"qr_id": "qr_test_12345", "client_invoice_id": "cli-wh-1"},
                    }
                }
            },
        }
        raw_body = json.dumps(event_payload).encode("utf-8")
        client = Client()

        # 1. Bad signature rejected
        bad = client.post(
            reverse("api_razorpay_webhook"),
            data=raw_body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE="invalid_sig",
        )
        assert bad.status_code == 400

        # 2. Valid signature creates invoice once & marks PAID
        sig = hmac.new(b"whsec_test_123", raw_body, hashlib.sha256).hexdigest()
        good1 = client.post(
            reverse("api_razorpay_webhook"),
            data=raw_body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=sig,
            HTTP_X_RAZORPAY_EVENT_ID="evt_unique_1",
        )
        assert good1.status_code == 200
        session.refresh_from_db()
        assert session.status == "PAID"
        assert session.razorpay_payment_id == "pay_rzp_999"
        assert Invoice.objects.filter(store=self.store_a).count() == 1
        self.batch_a.refresh_from_db()
        assert self.batch_a.current_stock == 9

        # 3. Duplicate webhook delivery must NOT create a second invoice or deduct stock again
        good2 = client.post(
            reverse("api_razorpay_webhook"),
            data=raw_body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=sig,
            HTTP_X_RAZORPAY_EVENT_ID="evt_unique_1",
        )
        assert good2.status_code == 200
        assert good2.json().get("idempotent") is True
        assert Invoice.objects.filter(store=self.store_a).count() == 1
        self.batch_a.refresh_from_db()
        assert self.batch_a.current_stock == 9

    def test_manual_upi_override_requires_owner_password_and_logs_audit(self):
        client = Client()
        assert client.login(username="shop_a", password="PasswordA!123")

        # Wrong password -> 403
        bad = client.post(
            reverse("api_upi_manual_confirm"),
            data=json.dumps({
                "client_invoice_id": "qr_manual_1",
                "amount": "150.00",
                "owner_password": "WrongPassword",
                "reason": "Customer GPay SMS verified",
            }),
            content_type="application/json",
        )
        assert bad.status_code == 403

        # Correct password -> creates audit log
        ok = client.post(
            reverse("api_upi_manual_confirm"),
            data=json.dumps({
                "client_invoice_id": "qr_manual_1",
                "amount": "150.00",
                "owner_password": "PasswordA!123",
                "reason": "Customer GPay SMS verified",
            }),
            content_type="application/json",
        )
        assert ok.status_code == 200
        assert ok.json()["success"] is True
        assert ManualPaymentAuditLog.objects.filter(store=self.store_a, client_invoice_id="qr_manual_1").count() == 1

    def test_per_shop_isolation_and_unauthenticated_protection(self):
        anon = Client()
        assert anon.post(reverse("api_create_invoice"), data="{}", content_type="application/json").status_code == 302
        assert anon.get(reverse("api_product_search") + "?q=Store").status_code == 302

        client_b = Client()
        assert client_b.login(username="shop_b", password="PasswordB!123")

        # Store B cannot see Store A product in search or delete it
        search = client_b.get(reverse("api_product_search") + "?q=Store%20A")
        assert search.status_code == 200
        assert search.json()["products"] == []

        del_attempt = client_b.post(reverse("api_delete_product", args=[self.prod_a.id]))
        assert del_attempt.status_code == 404
        assert Product.objects.filter(id=self.prod_a.id, is_active=True).exists()


@pytest.mark.django_db
class TestExpensesActivityLogAndDailyClosing:
    def setup_method(self):
        self.owner = User.objects.create_user(username="p5_owner", password="OwnerP5!123")
        self.store = StoreProfile.objects.create(owner=self.owner, name="Part 5 Mart", phone="9876543210")
        self.other_user = User.objects.create_user(username="p5_other", password="OtherP5!123")
        self.other_store = StoreProfile.objects.create(owner=self.other_user, name="Other Mart")

        self.product = Product.objects.create(store=self.store, name="Soap Bar", sku="SOAP1", min_stock_alert=10)
        self.batch = Batch.objects.create(
            product=self.product,
            batch_number="SB1",
            selling_price=Decimal("50.00"),
            mrp=Decimal("55.00"),
            cost_price=Decimal("30.00"),
            current_stock=20,
        )
        self.client = Client()
        assert self.client.login(username="p5_owner", password="OwnerP5!123")

    def test_expense_crud_recurring_exports_isolation_and_net_profit(self):
        today = timezone.localdate()

        # 1. Sale: 4 qty @ 50 (revenue=200, cost=120 -> Gross Profit = 80)
        sale_resp = self.client.post(
            reverse("api_create_invoice"),
            data=json.dumps({
                "client_invoice_id": "p5-sale-1",
                "payment_mode": "CASH",
                "is_gst": False,
                "items": [{"product_id": self.product.id, "batch_id": self.batch.id, "quantity": 4, "unit_price": "50.00"}],
            }),
            content_type="application/json",
        )
        assert sale_resp.status_code == 200

        # 2. Add CASH expense (Rs. 25) & UPI expense (Rs. 15) => Total Expenses = 40
        r1 = self.client.post(
            reverse("api_expense_save"),
            data=json.dumps({"date": str(today), "category": "ELECTRICITY", "amount": "25.00", "payment_mode": "CASH", "note": "Light bill"}),
            content_type="application/json",
        )
        r2 = self.client.post(
            reverse("api_expense_save"),
            data=json.dumps({"date": str(today), "category": "TRANSPORT", "amount": "15.00", "payment_mode": "UPI", "note": "Tempo"}),
            content_type="application/json",
        )
        assert r1.status_code == 200 and r2.status_code == 200

        # 3. Recurring template created in previous month on day=1 auto-materializes for this month
        prev_month_day1 = (today.replace(day=1) - timedelta(days=5)).replace(day=1)
        Expense.objects.create(
            store=self.store,
            date=prev_month_day1,
            category="RENT",
            amount=Decimal("10.00"),
            payment_mode="CASH",
            note="Monthly Rent",
            is_recurring=True,
            recurring_day=1,
            created_by=self.owner,
        )

        # Open analytics for today..today? Recurring materializer creates on day=1 of current month; check full month range
        month_start = today.replace(day=1)
        analytics_resp = self.client.get(reverse("analytics_dashboard") + f"?date_from={month_start}&date_to={today}")
        assert analytics_resp.status_code == 200
        # Total expenses in current month = 25 + 15 + 10 (auto-recurring) = 50.00
        assert analytics_resp.context["gross_profit_30d"] == Decimal("80.00")
        assert analytics_resp.context["total_expenses"] == Decimal("50.00")
        assert analytics_resp.context["net_profit"] == Decimal("30.00")

        # Exports return 200
        assert self.client.get(reverse("expenses_export_excel")).status_code == 200
        assert self.client.get(reverse("expenses_export_pdf")).status_code == 200

        # Isolation: other_store cannot delete self.store expense
        exp_id = r1.json()["expense_id"]
        other_client = Client()
        assert other_client.login(username="p5_other", password="OtherP5!123")
        assert other_client.post(reverse("api_expense_delete", args=[exp_id])).status_code == 404

    def test_activity_log_created_with_old_new_values_and_no_sensitive_data(self):
        # Failed login creates LOGIN_FAILED log
        anon = Client()
        anon.post(reverse("login"), {"username": "p5_owner", "password": "WrongPassword123"})
        assert ActivityLog.objects.filter(store=self.store, action="LOGIN_FAILED").exists()

        # Product edit logs old vs new price & stock
        self.client.post(reverse("api_edit_product", args=[self.product.id]), {
            "name": "Soap Bar Deluxe",
            "sku": "SOAP1",
            "unit": "Pcs",
            "pack_size": "1",
            "selling_price": "60.00",
            "cost_price": "35.00",
            "stock_quantity": "25",
            "batch_number": "SB1",
        })
        edit_log = ActivityLog.objects.filter(store=self.store, action="PRODUCT_EDIT").first()
        assert edit_log is not None
        assert "50.00" in edit_log.old_value
        assert "60.00" in edit_log.new_value

        # Activity Log page renders and scrubs sensitive keys when called via record_activity
        record_activity(
            self.store, self.owner, "TEST_AUDIT", "StoreProfile", self.store.id,
            new_value={"password": "SuperSecretPassword", "pan_number": "ABCPK1234F", "safe_note": "ok"},
        )
        sanitized_log = ActivityLog.objects.filter(store=self.store, action="TEST_AUDIT").first()
        assert "SuperSecretPassword" not in sanitized_log.new_value
        assert "ABCPK1234F" not in sanitized_log.new_value
        assert "[REDACTED]" in sanitized_log.new_value

        page_resp = self.client.get(reverse("activity_log"))
        assert page_resp.status_code == 200

    def test_daily_closing_report_reconciliation_day_lock_and_pdf(self):
        today = timezone.localdate()

        # 1. Create Cash sale (100), UPI sale (50), and Cash expense (20) => Expected cash = 100 - 20 = 80
        r_cash = self.client.post(
            reverse("api_create_invoice"),
            data=json.dumps({
                "client_invoice_id": "close-cash-1",
                "payment_mode": "CASH",
                "is_gst": False,
                "items": [{"product_id": self.product.id, "batch_id": self.batch.id, "quantity": 2, "unit_price": "50.00"}],
            }),
            content_type="application/json",
        )
        r_upi = self.client.post(
            reverse("api_create_invoice"),
            data=json.dumps({
                "client_invoice_id": "close-upi-1",
                "payment_mode": "UPI",
                "is_gst": False,
                "items": [{"product_id": self.product.id, "batch_id": self.batch.id, "quantity": 1, "unit_price": "50.00"}],
            }),
            content_type="application/json",
        )
        assert r_cash.status_code == 200 and r_upi.status_code == 200
        cash_bill_id = r_cash.json()["invoice_id"]

        self.client.post(
            reverse("api_expense_save"),
            data=json.dumps({"date": str(today), "category": "OTHER", "amount": "20.00", "payment_mode": "CASH", "note": "Tea"}),
            content_type="application/json",
        )

        # 2. Close Day with actual cash = 75.00 => difference = -5.00 (short)
        close_resp = self.client.post(
            reverse("api_close_day"),
            data=json.dumps({"closing_date": str(today), "actual_cash_counted": "75.00", "notes": "Register closed"}),
            content_type="application/json",
        )
        assert close_resp.status_code == 200
        assert close_resp.json()["cash_difference"] == -5.0

        report = DailyClosingReport.objects.get(store=self.store, closing_date=today)
        assert report.total_sales == Decimal("150.00")
        assert report.bills_count == 2
        assert report.expected_cash_in_hand == Decimal("80.00")
        assert report.cash_difference == Decimal("-5.00")
        assert report.is_locked is True

        # 3. Cancelling a bill on the locked day is blocked without owner password (403), succeeds with owner password & logs override
        blocked = self.client.post(
            reverse("api_cancel_invoice", args=[cash_bill_id]),
            data=json.dumps({"reason": "Customer return"}),
            content_type="application/json",
        )
        assert blocked.status_code == 403

        allowed = self.client.post(
            reverse("api_cancel_invoice", args=[cash_bill_id]),
            data=json.dumps({"reason": "Customer return", "owner_password": "OwnerP5!123"}),
            content_type="application/json",
        )
        assert allowed.status_code == 200
        assert Invoice.objects.get(id=cash_bill_id).status == "CANCELLED"
        assert ActivityLog.objects.filter(store=self.store, action="LOCKED_DAY_BILL_OVERRIDE").exists()

        # 4. Closing page, history page & PDF export return 200
        assert self.client.get(reverse("daily_closing") + f"?date={today}").status_code == 200
        assert self.client.get(reverse("closing_history")).status_code == 200
        pdf_resp = self.client.get(reverse("closing_export_pdf") + f"?date={today}")
        assert pdf_resp.status_code == 200
        assert pdf_resp["Content-Type"] == "application/pdf"

        # 5. Printable Barcode SVG & labels sheet work for own store only
        svg_resp = self.client.get(reverse("api_product_barcode_svg", args=[self.product.id]))
        assert svg_resp.status_code == 200
        assert b"<svg" in svg_resp.content
        labels_resp = self.client.get(reverse("barcode_labels_print") + f"?ids={self.product.id}")
        assert labels_resp.status_code == 200
        assert b"SOAP1" in labels_resp.content

    def test_login_bruteforce_lockout_and_supabase_pooler_config(self, monkeypatch):
        from django.conf import settings as dj_settings
        import importlib
        import isbms.settings as settings_mod

        # 1. Cookie & header security flags active
        assert dj_settings.SESSION_COOKIE_HTTPONLY is True
        assert dj_settings.SESSION_COOKIE_SAMESITE == "Lax"
        assert dj_settings.SECURE_CONTENT_TYPE_NOSNIFF is True

        # 2. Supabase Transaction Pooler URL configures PgBouncer-safe Django DB settings
        monkeypatch.setenv(
            "SUPABASE_DB_URL",
            "postgresql://postgres.proj123:secret@aws-0-ap-south-1.pooler.supabase.com:6543/postgres",
        )
        reloaded = importlib.reload(settings_mod)
        try:
            db_cfg = reloaded.DATABASES["default"]
            assert "postgresql" in db_cfg["ENGINE"]
            assert db_cfg["CONN_MAX_AGE"] == 0
            assert db_cfg["DISABLE_SERVER_SIDE_CURSORS"] is True
        finally:
            monkeypatch.delenv("SUPABASE_DB_URL", raising=False)
            importlib.reload(settings_mod)

        # 3. 5 failed login attempts lock out the 6th attempt even with right password
        anon = Client()
        for _ in range(5):
            r = anon.post(reverse("login"), data={"username": "p5_owner", "password": "WrongPassword"})
            assert r.status_code == 200

        locked_resp = anon.post(reverse("login"), data={"username": "p5_owner", "password": "OwnerP5!123"})
        assert locked_resp.status_code == 429
        assert ActivityLog.objects.filter(action="LOGIN_LOCKED").exists()

        # 4. WhiteNoise serves static assets cleanly even when DEBUG=False
        assert dj_settings.WHITENOISE_USE_FINDERS is True
        from django.contrib.staticfiles.finders import find as find_static
        assert find_static("vendor/bootstrap.min.css")
        assert find_static("images/vyaparsetu_icon.png")
        assert find_static("images/bms_logo.png")
        assert find_static("images/bms_icon.svg")

    def test_bulk_csv_import_uses_batch_queries_and_updates_stock(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        csv_lines = ["Product Name,SKU / Barcode,Category,Unit,Selling Price,Cost Price,Stock Quantity,Batch Number"]
        for i in range(1, 281):
            csv_lines.append(f"Attar Item {i},SKU{i:04d},Perfume / Attar,ml,120.00,70.00,100,B1")
        csv_bytes = "\n".join(csv_lines).encode("utf-8")

        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.post(
                reverse("api_import_excel_stock"),
                {"file": SimpleUploadedFile("joshi_sugandhalay.csv", csv_bytes, content_type="text/csv"), "update_mode": "add"},
            )
        assert resp.status_code == 200
        assert resp.json()["imported_count"] == 280
        # Batch SQL prevents Render/Supabase 30s timeouts (constant query count vs 1,500+ round-trips)
        assert len(ctx) <= 25
        assert Product.objects.filter(store=self.store).count() == 281  # +1 setup product
        first_p = Product.objects.get(store=self.store, sku="SKU0001")
        assert first_p.batches.first().cost_price == Decimal("70.00")
        assert first_p.batches.first().current_stock == 100

        # Re-upload with update_mode=add increases stock cleanly in batch
        resp2 = self.client.post(
            reverse("api_import_excel_stock"),
            {"file": SimpleUploadedFile("joshi_sugandhalay.csv", csv_bytes, content_type="text/csv"), "update_mode": "add"},
        )
        assert resp2.status_code == 200
        assert resp2.json()["updated_count"] == 280
        first_p.refresh_from_db()
        assert first_p.batches.first().current_stock == 200

