"""
Inventory App URL Configuration.
"""
from django.urls import path
from . import views

urlpatterns = [
    # Public Landing Page & Auth
    path('', views.landing_page_view, name='landing'),
    path('accounts/register/', views.register_view, name='register'),
    path('accounts/login/', views.login_view, name='login'),
    path('admin-login/', views.admin_login_view, name='admin_login'),
    path('accounts/logout/', views.logout_view, name='logout'),
    path('accounts/delete-account/', views.delete_account_view, name='delete_account'),

    # Merchant KYC Verification & Rate-Limited OTP/DigiLocker APIs
    path('kyc/verify/', views.kyc_verify_view, name='kyc_verify'),
    path('kyc/digilocker/start/', views.kyc_digilocker_start, name='kyc_digilocker_start'),
    path('kyc/digilocker/callback/', views.kyc_digilocker_callback, name='kyc_digilocker_callback'),
    path('api/kyc/send-otp/', views.api_kyc_send_otp, name='api_kyc_send_otp'),
    path('api/kyc/verify-otp/', views.api_kyc_verify_otp, name='api_kyc_verify_otp'),
    path('api/kyc/digilocker/', views.api_kyc_digilocker, name='api_kyc_digilocker'),

    # Super Admin Dashboard & KYC Approval
    path('admin-dashboard/', views.admin_dashboard, name='admin_dashboard'),
    path('admin-dashboard/kyc-review/', views.admin_kyc_review, name='admin_kyc_review'),
    path('api/admin/verify-kyc/<int:store_id>/', views.api_admin_verify_kyc, name='api_admin_verify_kyc'),
    path('api/admin/delete-user/<int:user_id>/', views.api_admin_delete_user, name='api_admin_delete_user'),
    path('api/admin/delete-all-users/', views.api_admin_delete_all_users, name='api_admin_delete_all_users'),

    # POS Billing Terminal
    path('pos/', views.pos_view, name='pos'),

    # Inventory Stock Control & Bulk Excel/CSV Import
    path('inventory/', views.inventory_list_view, name='inventory_list'),
    path('api/inventory/add-manual/', views.api_add_product_manual, name='api_add_product_manual'),
    path('api/inventory/edit-product/<int:product_id>/', views.api_edit_product, name='api_edit_product'),
    path('api/inventory/delete-product/<int:product_id>/', views.api_delete_product, name='api_delete_product'),
    path('api/inventory/delete-selected/', views.api_delete_selected_products, name='api_delete_selected_products'),
    path('api/inventory/delete-all/', views.api_delete_all_products, name='api_delete_all_products'),
    path('api/inventory/import-excel/', views.api_import_excel_stock, name='api_import_excel_stock'),
    path('api/inventory/sample-excel/', views.api_download_sample_excel, name='api_download_sample_excel'),
    path('api/inventory/sample-csv/', views.api_download_sample_csv, name='api_download_sample_csv'),
    path('api/inventory/barcode-svg/<int:product_id>/', views.api_product_barcode_svg, name='api_product_barcode_svg'),
    path('inventory/barcodes/print/', views.barcode_labels_print_view, name='barcode_labels_print'),

    # API Endpoints for POS
    path('api/products/search/', views.api_product_search, name='api_product_search'),
    path('api/pos/checkout/', views.api_create_invoice, name='api_create_invoice'),
    path('api/pos/upi-qr/', views.api_generate_upi_qr, name='api_generate_upi_qr'),
    path('api/pos/upi-qr/create/', views.api_create_upi_qr_session, name='api_create_upi_qr_session'),
    path('api/pos/upi-qr/status/', views.api_check_upi_qr_status, name='api_check_upi_qr_status'),
    path('api/pos/upi-manual-confirm/', views.api_upi_manual_confirm, name='api_upi_manual_confirm'),
    path('api/pos/razorpay-webhook/', views.api_razorpay_webhook, name='api_razorpay_webhook'),
    path('api/pos/paytm-webhook/', views.api_paytm_webhook, name='api_paytm_webhook'),
    path('api/store/payment-settings/', views.api_save_payment_settings, name='api_save_payment_settings'),

    # Digital Khata (Udhaari Ledger)
    path('khata/', views.khata_dashboard, name='khata_dashboard'),
    path('api/khata/settle/', views.api_settle_khata, name='api_settle_khata'),
    path('api/khata/customer/<int:customer_id>/history/', views.api_khata_customer_history, name='api_khata_customer_history'),

    # Bill History & Analytics / Sales Report Exports
    path('bills/', views.bill_history_view, name='bill_history'),
    path('api/bills/<int:invoice_id>/cancel/', views.api_cancel_invoice, name='api_cancel_invoice'),
    path('analytics/', views.analytics_dashboard, name='analytics_dashboard'),
    path('analytics/export-excel/', views.analytics_export_excel, name='analytics_export_excel'),
    path('analytics/export-pdf/', views.analytics_export_pdf, name='analytics_export_pdf'),

    # Expense Tracking
    path('expenses/', views.expenses_view, name='expenses'),
    path('api/expenses/save/', views.api_expense_save, name='api_expense_save'),
    path('api/expenses/<int:expense_id>/delete/', views.api_expense_delete, name='api_expense_delete'),
    path('expenses/export-excel/', views.expenses_export_excel, name='expenses_export_excel'),
    path('expenses/export-pdf/', views.expenses_export_pdf, name='expenses_export_pdf'),

    # Activity Log (Owner Only)
    path('activity-log/', views.activity_log_view, name='activity_log'),

    # Daily Closing Report & History
    path('closing/', views.daily_closing_view, name='daily_closing'),
    path('api/closing/close/', views.api_close_day, name='api_close_day'),
    path('closing/history/', views.closing_history_view, name='closing_history'),
    path('closing/export-pdf/', views.closing_export_pdf, name='closing_export_pdf'),

    # Invoice Print View
    path('invoice/<int:invoice_id>/print/', views.invoice_print_view, name='invoice_print'),
]
