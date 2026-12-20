from django.contrib import admin
from .models import (
    StoreProfile, Category, Product, Batch, Customer,
    Invoice, InvoiceItem, KhataLedger, KycVerificationAttempt, ManualPaymentAuditLog,
    Expense, ActivityLog, DailyClosingReport
)


@admin.register(StoreProfile)
class StoreProfileAdmin(admin.ModelAdmin):
    list_display = ('name', 'owner_full_name', 'phone', 'upi_id', 'gstin', 'pan_masked', 'aadhaar_last4', 'kyc_status')
    readonly_fields = ('pan_encrypted', 'pan_masked', 'pan_hash', 'aadhaar_last4', 'kyc_reference_id')


@admin.register(KycVerificationAttempt)
class KycVerificationAttemptAdmin(admin.ModelAdmin):
    list_display = ('attempt_type', 'status', 'pan_masked', 'aadhaar_last4', 'provider', 'reference_id', 'created_at')
    list_filter = ('status', 'attempt_type', 'provider')
    search_fields = ('pan_masked', 'reference_id', 'ip_address')


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'description', 'created_at')
    search_fields = ('name',)


class BatchInline(admin.TabularInline):
    model = Batch
    extra = 1


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ('name', 'sku', 'category', 'unit', 'gst_rate', 'total_stock', 'min_stock_alert', 'is_active')
    list_filter = ('category', 'unit', 'is_active')
    search_fields = ('name', 'sku', 'hsn_code')
    inlines = [BatchInline]


@admin.register(Batch)
class BatchAdmin(admin.ModelAdmin):
    list_display = ('product', 'batch_number', 'selling_price', 'mrp', 'cost_price', 'current_stock', 'expiry_date')
    list_filter = ('expiry_date',)
    search_fields = ('batch_number', 'product__name', 'product__sku')


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ('name', 'phone', 'khata_balance', 'created_at')
    search_fields = ('name', 'phone')


class InvoiceItemInline(admin.TabularInline):
    model = InvoiceItem
    readonly_fields = ('total_amount',)
    extra = 0


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ('invoice_number', 'customer', 'payment_mode', 'grand_total', 'status', 'synced_from_offline', 'created_at')
    list_filter = ('payment_mode', 'status', 'synced_from_offline', 'created_at')
    search_fields = ('invoice_number', 'customer__name', 'customer__phone', 'client_invoice_id')
    readonly_fields = ('client_invoice_id', 'invoice_number', 'created_at')
    inlines = [InvoiceItemInline]


@admin.register(KhataLedger)
class KhataLedgerAdmin(admin.ModelAdmin):
    list_display = ('customer', 'entry_type', 'amount', 'payment_mode', 'notes', 'created_at')
    list_filter = ('entry_type', 'payment_mode', 'created_at')
    search_fields = ('customer__name', 'customer__phone', 'notes')


@admin.register(ManualPaymentAuditLog)
class ManualPaymentAuditLogAdmin(admin.ModelAdmin):
    list_display = ('store', 'amount', 'authorized_by', 'reason', 'ip_address', 'created_at')
    list_filter = ('created_at',)
    search_fields = ('client_invoice_id', 'reason', 'authorized_by__username')


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ('store', 'date', 'category', 'amount', 'payment_mode', 'is_recurring', 'created_by')
    list_filter = ('category', 'payment_mode', 'is_recurring', 'date')
    search_fields = ('note', 'store__name')


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    """Read-only admin view so audit logs cannot be modified or deleted."""
    list_display = ('timestamp', 'store', 'username_snapshot', 'action', 'entity_type', 'entity_id', 'ip_address')
    list_filter = ('action', 'entity_type', 'timestamp')
    search_fields = ('username_snapshot', 'entity_type', 'entity_id', 'old_value', 'new_value')
    readonly_fields = ('store', 'user', 'username_snapshot', 'action', 'entity_type', 'entity_id', 'old_value', 'new_value', 'ip_address', 'timestamp')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(DailyClosingReport)
class DailyClosingReportAdmin(admin.ModelAdmin):
    list_display = ('store', 'closing_date', 'total_sales', 'bills_count', 'expected_cash_in_hand', 'actual_cash_counted', 'cash_difference', 'is_locked')
    list_filter = ('is_locked', 'closing_date')
    search_fields = ('store__name', 'notes')
