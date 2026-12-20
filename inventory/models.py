import uuid
from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone
from datetime import timedelta
from decimal import Decimal


class StoreProfile(models.Model):
    """Universal Store Profile for any retail business type (Perfumes, Clothing, Electronics, Kirana, Pharma)."""
    STORE_TYPE_CHOICES = [
        ('PERFUME', 'Perfumes, Fragrances & Cosmetics'),
        ('CLOTHING', 'Apparel, Fashion & Footwear'),
        ('ELECTRONICS', 'Mobiles, Gadgets & Electronics'),
        ('GROCERY', 'Kirana, Staples & Supermarket'),
        ('PHARMA', 'Pharmacy & Medical Store'),
        ('HARDWARE', 'Hardware, Electrical & Plumbing'),
        ('GENERAL', 'General Retail & Gift Shop'),
    ]

    owner = models.OneToOneField(User, on_delete=models.CASCADE, related_name='store', null=True, blank=True)
    name = models.CharField(max_length=150, default="Retail Shop & Boutique")
    store_type = models.CharField(max_length=30, choices=STORE_TYPE_CHOICES, default='GENERAL')
    tagline = models.CharField(max_length=255, blank=True, default="Your Trusted Retail Store")
    address = models.TextField(default="Main Road, Market Square, City")
    phone = models.CharField(max_length=15, default="+91 9876543210")
    email = models.EmailField(blank=True, default="contact@retail.local")
    gstin = models.CharField(max_length=15, blank=True, null=True, help_text="GST Identification Number")
    upi_id = models.CharField(max_length=100, default="store@upi", help_text="Store VPA for dynamic QR billing (GPay/Paytm/PhonePe)")
    payment_gateway = models.CharField(
        max_length=20,
        choices=[('NONE', 'Manual UPI'), ('PAYTM', 'Paytm for Business'), ('RAZORPAY', 'Razorpay')],
        default='NONE'
    )
    paytm_mid = models.CharField(max_length=100, blank=True, default='', help_text="Paytm Merchant ID (MID)")
    paytm_merchant_key = models.CharField(max_length=120, blank=True, default='', help_text="Paytm Merchant Key")
    paytm_is_staging = models.BooleanField(default=False, help_text="Use Paytm staging environment for testing")
    razorpay_key_id = models.CharField(max_length=120, blank=True, default='', help_text="Razorpay Key ID for automatic UPI QR detection")
    razorpay_key_secret = models.CharField(max_length=120, blank=True, default='', help_text="Razorpay Key Secret for automatic UPI QR detection")
    # Merchant KYC fields: full Aadhaar is NEVER stored; PAN is encrypted at rest and masked in UI
    owner_full_name = models.CharField(max_length=150, blank=True, default='', help_text="Owner legal name used for PAN matching")
    pan_encrypted = models.TextField(blank=True, default='', help_text="Fernet-encrypted PAN stored safely at rest")
    pan_masked = models.CharField(max_length=10, blank=True, default='', help_text="Masked PAN (e.g. ABCDE****F)")
    pan_hash = models.CharField(max_length=64, blank=True, default='', db_index=True, help_text="HMAC-SHA256 hash for duplicate PAN lookup")
    aadhaar_last4 = models.CharField(max_length=4, blank=True, default='', help_text="Only last 4 digits of Aadhaar are stored")
    kyc_status = models.CharField(
        max_length=20,
        choices=[('PENDING', 'Pending'), ('VERIFIED', 'Verified'), ('FAILED', 'Failed')],
        default='PENDING'
    )
    kyc_provider = models.CharField(max_length=40, blank=True, default='sandbox')
    kyc_reference_id = models.CharField(max_length=120, blank=True, default='', help_text="Provider reference ID for KYC audit")
    kyc_failure_reason = models.CharField(max_length=255, blank=True, default='')
    kyc_consent_given = models.BooleanField(default=False)
    kyc_consent_at = models.DateTimeField(null=True, blank=True)
    kyc_verified_at = models.DateTimeField(null=True, blank=True)
    gst_enabled = models.BooleanField(default=True)
    default_tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('18.00'), help_text="Default GST %")
    thermal_printer_width = models.IntegerField(default=58, help_text="58 or 80 mm")
    updated_at = models.DateTimeField(auto_now=True)

    def set_pan(self, raw_pan):
        """Encrypt and mask PAN before saving; never keep plaintext PAN in DB."""
        from .services.kyc import encrypt_pan, hash_pan, mask_pan
        clean = str(raw_pan or '').strip().upper()
        self.pan_encrypted = encrypt_pan(clean)
        self.pan_masked = mask_pan(clean)
        self.pan_hash = hash_pan(clean)

    def get_pan_decrypted(self):
        """Decrypt PAN only when needed internally."""
        from .services.kyc import decrypt_pan
        return decrypt_pan(self.pan_encrypted)

    @property
    def pan_number(self):
        """Return masked PAN so templates never accidentally print raw PAN."""
        return self.pan_masked

    @property
    def aadhaar_display(self):
        """Display only masked last-4 Aadhaar digits."""
        return f"XXXX-XXXX-{self.aadhaar_last4}" if self.aadhaar_last4 else "N/A"

    @property
    def is_kyc_verified(self):
        return self.kyc_status == 'VERIFIED'

    def __str__(self):
        return f"{self.name} [{self.get_store_type_display()}] (Owner: {self.owner.username if self.owner else 'Default'})"

    class Meta:
        verbose_name = "Store Profile"
        verbose_name_plural = "Store Profiles"


class Category(models.Model):
    """Product category grouping per store."""
    store = models.ForeignKey(StoreProfile, on_delete=models.CASCADE, related_name='categories', null=True, blank=True)
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.store.name if self.store else 'Global'})"

    class Meta:
        verbose_name_plural = "Categories"
        ordering = ['name']
        unique_together = ['store', 'name']


class Product(models.Model):
    """Universal master product catalog tracking items across all retail industries."""
    UNIT_CHOICES = [
        ('Bottle', 'Bottle (Perfume/Liquids)'),
        ('Ml', 'Milliliters (Ml)'),
        ('Pcs', 'Pieces (Pcs)'),
        ('Pair', 'Pair (Footwear/Items)'),
        ('Set', 'Set / Combo'),
        ('Box', 'Box'),
        ('Pack', 'Pack'),
        ('Kg', 'Kilograms (Kg)'),
        ('Gm', 'Grams (Gm)'),
        ('Ltr', 'Liters (Ltr)'),
        ('Strip', 'Strip (Pharma)'),
    ]

    store = models.ForeignKey(StoreProfile, on_delete=models.CASCADE, related_name='products', null=True, blank=True)
    sku = models.CharField(max_length=100, db_index=True, help_text="Barcode or SKU Code")
    name = models.CharField(max_length=200, db_index=True)
    category = models.ForeignKey(Category, on_delete=models.SET_NULL, null=True, blank=True, related_name='products')
    hsn_code = models.CharField(max_length=20, blank=True, default="3303")
    unit = models.CharField(max_length=20, choices=UNIT_CHOICES, default='Pcs')
    pack_size = models.DecimalField(
        max_digits=10,
        decimal_places=3,
        default=Decimal('1.000'),
        help_text="Stock units per 1 priced pack (e.g. 100 if stock is in ml and price is per 100ml bottle)"
    )
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('18.00'), help_text="GST percentage e.g. 0, 5, 12, 18, 28")
    min_stock_alert = models.IntegerField(default=5, help_text="Reorder threshold trigger (in packs/bottles)")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.sku})"

    class Meta:
        unique_together = ['store', 'sku']

    @property
    def effective_pack_size(self):
        """Return safe positive pack_size (defaults to 1 when not divided into ml/gm)."""
        if self.pack_size and self.pack_size > 0:
            return self.pack_size
        return Decimal('1.000')

    @property
    def total_stock(self):
        """Aggregate available stock across all active batches."""
        total = self.batches.aggregate(total=models.Sum('current_stock'))['total']
        return total or 0

    @property
    def total_packs(self):
        """Convert raw stock (e.g. ml) into priced packs/bottles: stock / pack_size."""
        return Decimal(self.total_stock) / self.effective_pack_size

    def stock_cost_value(self):
        """Calculate total cost value across active batches using (stock / pack_size) * cost_price."""
        pack_div = self.effective_pack_size
        total_val = Decimal('0.00')
        for b in self.batches.all():
            if b.current_stock > 0:
                total_val += (Decimal(b.current_stock) / pack_div) * b.cost_price
        return total_val

    @property
    def active_batch(self):
        """Return the active FIFO batch with stock > 0, or the most recently created batch."""
        batches = list(self.batches.all())
        if not batches:
            return None
        in_stock = [b for b in batches if b.current_stock > 0]
        if in_stock:
            return in_stock[0]
        return max(batches, key=lambda b: (b.created_at, b.id))

    @property
    def selling_price(self):
        batch = self.active_batch
        return batch.selling_price if batch else Decimal('0.00')

    @property
    def cost_price(self):
        batch = self.active_batch
        return batch.cost_price if batch else Decimal('0.00')

    @property
    def mrp(self):
        batch = self.active_batch
        return batch.mrp if batch else Decimal('0.00')

    @property
    def is_low_stock(self):
        """Compare available packs (stock / pack_size) against min_stock_alert."""
        return self.total_packs <= Decimal(self.min_stock_alert)

    @property
    def has_expiring_soon(self):
        return any(b.current_stock > 0 and b.is_expiring_soon for b in self.batches.all())

    @property
    def has_expired(self):
        return any(b.current_stock > 0 and b.is_expired for b in self.batches.all())


class Batch(models.Model):
    """Batch-level tracking for pricing, FIFO management, and expiry dates."""
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='batches')
    batch_number = models.CharField(max_length=100, default='DEFAULT')
    mfg_date = models.DateField(null=True, blank=True)
    expiry_date = models.DateField(null=True, blank=True, db_index=True)
    cost_price = models.DecimalField(max_digits=10, decimal_places=2, help_text="Purchase price per unit")
    selling_price = models.DecimalField(max_digits=10, decimal_places=2, help_text="Actual POS billing price")
    mrp = models.DecimalField(max_digits=10, decimal_places=2, help_text="Maximum Retail Price")
    current_stock = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['expiry_date', 'created_at']
        verbose_name_plural = "Batches"

    def __str__(self):
        exp_str = self.expiry_date.strftime('%Y-%m') if self.expiry_date else 'N/A'
        return f"{self.product.name} | Batch: {self.batch_number} | Exp: {exp_str} | Stock: {self.current_stock}"

    @property
    def is_expiring_soon(self):
        if not self.expiry_date:
            return False
        today = timezone.now().date()
        return today <= self.expiry_date <= today + timedelta(days=30)

    @property
    def is_expired(self):
        if not self.expiry_date:
            return False
        return self.expiry_date < timezone.now().date()


class Customer(models.Model):
    """Customer profile and Khata balance ledger owner per store."""
    store = models.ForeignKey(StoreProfile, on_delete=models.CASCADE, related_name='customers', null=True, blank=True)
    name = models.CharField(max_length=150, db_index=True)
    phone = models.CharField(max_length=15, db_index=True)
    email = models.EmailField(blank=True, null=True)
    address = models.TextField(blank=True, default='')
    khata_balance = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'), help_text="Positive value means customer owes money to store")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.phone}) - Khata: ₹{self.khata_balance}"

    class Meta:
        ordering = ['name']
        unique_together = ['store', 'phone']


class Invoice(models.Model):
    """Sales invoice header representing a POS transaction per store."""
    PAYMENT_MODES = [
        ('CASH', 'Cash'),
        ('UPI', 'UPI / QR Code'),
        ('KHATA', 'Digital Khata (Udhaari)'),
        ('CARD', 'Debit/Credit Card'),
        ('MIXED', 'Mixed Payment'),
    ]

    STATUS_CHOICES = [
        ('PAID', 'Fully Paid'),
        ('PENDING', 'Pending Khata'),
        ('CANCELLED', 'Cancelled'),
    ]

    store = models.ForeignKey(StoreProfile, on_delete=models.CASCADE, related_name='invoices', null=True, blank=True)
    client_invoice_id = models.CharField(max_length=100, db_index=True, help_text="Client side UUID for offline sync idempotency")
    invoice_number = models.CharField(max_length=50, db_index=True)
    customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, null=True, blank=True, related_name='invoices')
    payment_mode = models.CharField(max_length=20, choices=PAYMENT_MODES, default='CASH')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PAID')
    
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    tax_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    grand_total = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    amount_paid = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    khata_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    
    is_gst = models.BooleanField(default=True)
    synced_from_offline = models.BooleanField(default=False)
    payment_id = models.CharField(max_length=120, blank=True, default='', db_index=True, help_text="Gateway payment ID or manual reference")
    payment_timestamp = models.DateTimeField(null=True, blank=True, help_text="Exact time when payment was confirmed")
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    def __str__(self):
        return f"Invoice #{self.invoice_number} - ₹{self.grand_total} ({self.get_payment_mode_display()})"

    class Meta:
        ordering = ['-created_at']


class InvoiceItem(models.Model):
    """Line item in a POS invoice."""
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    batch = models.ForeignKey(Batch, on_delete=models.SET_NULL, null=True, blank=True)
    quantity = models.IntegerField(default=1)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    cost_price = models.DecimalField(max_digits=10, decimal_places=2)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.00'))
    tax_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    total_amount = models.DecimalField(max_digits=10, decimal_places=2)

    def __str__(self):
        return f"{self.product.name} x {self.quantity} = ₹{self.total_amount}"


class KhataLedger(models.Model):
    """Ledger history tracking credit given and payments received for Digital Khata."""
    ENTRY_TYPES = [
        ('DEBIT', 'Udhaar Given (Credit Sales)'),
        ('CREDIT', 'Payment Received (Settlement)'),
    ]

    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='ledger_entries')
    entry_type = models.CharField(max_length=10, choices=ENTRY_TYPES)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    invoice = models.ForeignKey(Invoice, on_delete=models.SET_NULL, null=True, blank=True, related_name='khata_entries')
    payment_mode = models.CharField(max_length=20, default='CASH')
    notes = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.customer.name} - {self.entry_type}: ₹{self.amount} at {self.created_at.strftime('%Y-%m-%d %H:%M')}"

    class Meta:
        ordering = ['-created_at']


class UpiPaymentSession(models.Model):
    """Tracks dynamic Razorpay / Paytm UPI QR & payment link sessions for auto-confirmation."""
    STATUS_CHOICES = [
        ('PENDING', 'Waiting'),
        ('PAID', 'Paid'),
        ('FAILED', 'Failed'),
        ('EXPIRED', 'Expired'),
    ]

    store = models.ForeignKey(StoreProfile, on_delete=models.CASCADE, related_name='upi_sessions')
    gateway = models.CharField(max_length=20, default='RAZORPAY')
    qr_id = models.CharField(max_length=100, unique=True, db_index=True)
    order_id = models.CharField(max_length=100, blank=True, default='', db_index=True)
    client_invoice_id = models.CharField(max_length=100, blank=True, default='', db_index=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    razorpay_payment_id = models.CharField(max_length=100, blank=True, default='')
    customer_vpa = models.CharField(max_length=120, blank=True, default='')
    image_url = models.URLField(max_length=500, blank=True, default='')
    payment_link_url = models.URLField(max_length=500, blank=True, default='')
    failure_reason = models.CharField(max_length=255, blank=True, default='')
    webhook_event_id = models.CharField(max_length=120, blank=True, default='')
    invoice = models.ForeignKey(Invoice, on_delete=models.SET_NULL, null=True, blank=True, related_name='upi_sessions')
    pending_cart_json = models.TextField(blank=True, default='', help_text="Cart snapshot so webhook can auto-create bill idempotently")
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"QR {self.qr_id} - ₹{self.amount} ({self.status})"

    class Meta:
        ordering = ['-created_at']


class ManualPaymentAuditLog(models.Model):
    """Audit trail whenever an owner manually overrides UPI QR confirmation."""
    store = models.ForeignKey(StoreProfile, on_delete=models.CASCADE, related_name='manual_payment_audits')
    invoice = models.ForeignKey(Invoice, on_delete=models.SET_NULL, null=True, blank=True, related_name='manual_payment_audits')
    authorized_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    client_invoice_id = models.CharField(max_length=100, blank=True, default='', db_index=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    reason = models.CharField(max_length=255, blank=True, default='')
    ip_address = models.CharField(max_length=64, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Manual Override ₹{self.amount} by {self.authorized_by} ({self.created_at:%Y-%m-%d %H:%M})"

    class Meta:
        ordering = ['-created_at']


class KycVerificationAttempt(models.Model):
    """Tracks KYC verification attempts for rate-limiting and admin review (no full Aadhaar/PAN stored)."""
    ATTEMPT_TYPES = [
        ('PAN_CHECK', 'PAN Check'),
        ('AADHAAR_OTP_SEND', 'Aadhaar OTP Send'),
        ('AADHAAR_OTP_VERIFY', 'Aadhaar OTP Verify'),
        ('DIGILOCKER', 'DigiLocker Verify'),
        ('REGISTER_KYC', 'Registration KYC'),
    ]
    STATUS_CHOICES = [
        ('SUCCESS', 'Success'),
        ('FAILED', 'Failed'),
        ('RATE_LIMITED', 'Rate Limited'),
    ]

    store = models.ForeignKey(StoreProfile, on_delete=models.CASCADE, related_name='kyc_attempts', null=True, blank=True)
    ip_address = models.CharField(max_length=64, blank=True, default='', db_index=True)
    attempt_type = models.CharField(max_length=30, choices=ATTEMPT_TYPES, default='REGISTER_KYC')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='SUCCESS')
    pan_masked = models.CharField(max_length=10, blank=True, default='')
    aadhaar_last4 = models.CharField(max_length=4, blank=True, default='')
    provider = models.CharField(max_length=40, blank=True, default='sandbox')
    reference_id = models.CharField(max_length=120, blank=True, default='')
    failure_reason = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    def __str__(self):
        return f"{self.attempt_type} ({self.status}) - {self.pan_masked or self.ip_address}"

    class Meta:
        ordering = ['-created_at']


class Expense(models.Model):
    """Daily and recurring store expenses tracked per shop."""
    CATEGORY_CHOICES = [
        ('RENT', 'Rent'),
        ('SALARY', 'Salary'),
        ('ELECTRICITY', 'Electricity'),
        ('TRANSPORT', 'Transport'),
        ('PURCHASE', 'Purchase'),
        ('MAINTENANCE', 'Maintenance'),
        ('OTHER', 'Other'),
    ]

    PAYMENT_MODES = [
        ('CASH', 'Cash'),
        ('UPI', 'UPI'),
        ('CARD', 'Card'),
    ]

    store = models.ForeignKey(StoreProfile, on_delete=models.CASCADE, related_name='expenses')
    date = models.DateField(default=timezone.localdate, db_index=True)
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default='OTHER', db_index=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    payment_mode = models.CharField(max_length=15, choices=PAYMENT_MODES, default='CASH')
    note = models.CharField(max_length=255, blank=True, default='')
    is_recurring = models.BooleanField(default=False, help_text="Repeat automatically every month")
    recurring_day = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Day of month (1-28) for auto-adding")
    recurring_source = models.ForeignKey(
        'self', on_delete=models.SET_NULL, null=True, blank=True, related_name='generated_occurrences'
    )
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.get_category_display()} - ₹{self.amount} ({self.date})"

    class Meta:
        ordering = ['-date', '-created_at']


class ActivityLog(models.Model):
    """Immutable audit log of shop operations (read-only from UI)."""
    store = models.ForeignKey(StoreProfile, on_delete=models.CASCADE, related_name='activity_logs', null=True, blank=True)
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    username_snapshot = models.CharField(max_length=150, blank=True, default='')
    action = models.CharField(max_length=60, db_index=True)
    entity_type = models.CharField(max_length=50, db_index=True)
    entity_id = models.CharField(max_length=64, blank=True, default='')
    old_value = models.TextField(blank=True, default='')
    new_value = models.TextField(blank=True, default='')
    ip_address = models.CharField(max_length=64, blank=True, default='')
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)

    def __str__(self):
        actor = self.username_snapshot or (self.user.username if self.user else 'System')
        return f"[{self.timestamp:%Y-%m-%d %H:%M}] {actor}: {self.action} ({self.entity_type} #{self.entity_id})"

    class Meta:
        ordering = ['-timestamp']


class DailyClosingReport(models.Model):
    """End-of-day register summary, cash reconciliation, and day-lock status per shop."""
    store = models.ForeignKey(StoreProfile, on_delete=models.CASCADE, related_name='closing_reports')
    closing_date = models.DateField(db_index=True)
    total_sales = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    bills_count = models.IntegerField(default=0)
    cash_sales = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    upi_sales = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    card_sales = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    khata_sales = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    total_expenses = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    cash_expenses = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    khata_collected = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    cash_khata_collected = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    expected_cash_in_hand = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    actual_cash_counted = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    cash_difference = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    top_products_json = models.TextField(blank=True, default='[]')
    low_stock_json = models.TextField(blank=True, default='[]')
    notes = models.CharField(max_length=255, blank=True, default='')
    is_locked = models.BooleanField(default=True)
    closed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    closed_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.store.name} Closing ({self.closing_date}) - ₹{self.total_sales}"

    class Meta:
        ordering = ['-closing_date', '-closed_at']
        unique_together = ['store', 'closing_date']
