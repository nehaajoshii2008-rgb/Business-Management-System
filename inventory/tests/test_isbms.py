"""Comprehensive pytest suite for VyaparSetu (Parts 1-4):
- Part 1: KYC validation (PAN, Aadhaar Verhoeff, GSTIN), Fernet encryption, last-4-only Aadhaar, rate limit
- Part 2: Razorpay webhook signature verification, idempotent invoice creation, owner manual fallback audit log
- Part 3: Pack-size unit conversion (stock / pack_size * cost_price), POS GST math, Khata part-payments, exports
- Part 4: Per-shop isolation & auth protection
"""

import hmac
import hashlib
import json
from decimal import Decimal
import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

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
)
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

    def test_kyc_otp_rate_limiting(self):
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
