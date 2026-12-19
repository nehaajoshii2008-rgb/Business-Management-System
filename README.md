# VyaparSetu — Indian Smart Business Management System (ISBMS)

A multi-tenant Django retail POS, GST Billing, Batch Inventory (with Excel/CSV import), Digital Khata (Udhaari), Capital Risk Analytics, and Aadhaar/PAN Merchant KYC application built for Indian kirana, medical, cosmetic, and retail stores.

## Key Features

- **Merchant KYC Onboarding & Encryption (Part 1)**
  - Format + checksum validation for **PAN** (`AAAAA9999A`), **Aadhaar** (12 digits + Verhoeff checksum), and **GSTIN** (15-character Mod-36 checksum).
  - Pluggable KYC API layer (`sandbox` mock mode built-in, ready for `surepass` / `sandbox_in` / `karza` / `setu` via env vars).
  - **Privacy-first storage**: Full Aadhaar number is never persisted (only last 4 digits + reference ID); PAN is encrypted at rest with Fernet (`cryptography`) and masked as `ABCDE****F` in the UI.
  - Rate-limiting (`5` attempts per `10` minutes), mandatory consent checkbox, **Verified Merchant** badge on dashboard & printed receipts, and an **Admin Failed KYC Review** console.
- **Automated UPI Payment Confirmation (Part 2)**
  - Razorpay (Test/Live) QR & Payment Link fallback + Paytm MID/Merchant Key support.
  - Signature-verified (`HMAC-SHA256` with `RAZORPAY_WEBHOOK_SECRET`), idempotent webhook that marks sessions `PAID` and creates the invoice once without duplicates.
  - Live POS status badge (`Waiting` / `Paid` / `Failed` / `Expired`) with automatic thermal receipt printing when `Paid`.
  - Owner-authorized manual confirmation fallback (requires shop owner password + reason) logged in `ManualPaymentAuditLog`.
- **Inventory, POS, Khata & Analytics (Part 3)**
  - **Unit Conversion Fix**: Supports `pack_size` (e.g., `500` ml bottle) so Dead-Stock Blocked Capital, Inventory Cost Value, Low-Stock alerts, and POS stock deduction convert accurately (`stock / pack_size * cost_price`).
  - Product pagination, search, category filter, sorting, low-stock / expiry badges, edit modal, and confirmation modal on delete.
  - Searchable **Bill History** with payment IDs and 1-click A4/Thermal reprint.
  - **Digital Khata** with part-payments (`25%`, `50%`, `Full`), WhatsApp UPI reminders, and per-customer transaction history modal.
  - **Sales & GST Analytics** with date filters and **Excel (`.xlsx`) / PDF** export.
  - Full **English / Hindi / Marathi** UI switcher (`i18n.js`) + Offline IndexedDB POS queue (`offline_sync.js`).

## Local Setup

1. Clone the repository and create a Python 3.11 virtual environment:
   ```bash
   python -m venv .venv
   .venv\Scripts\activate  # Windows
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and set your secrets:
   ```bash
   copy .env.example .env
   ```
3. Apply database migrations and start the server:
   ```bash
   python manage.py migrate
   python manage.py runserver
   ```

## Running Tests

```bash
pytest
```

## Switching Render Deployment to PostgreSQL (Zero Data Loss)

Render's free tier uses an ephemeral filesystem for SQLite, so restarting or redeploying can reset local files. `render.yaml` already provisions a PostgreSQL database (`vyapaarsetu-db`) and sets `DATABASE_URL`:

1. Backup existing SQLite data before switching `DATABASE_URL`:
   ```bash
   python manage.py dumpdata --natural-foreign --natural-primary -e contenttypes -e auth.Permission --indent 2 > backup_data.json
   ```
2. Ensure `DATABASE_URL` is linked to your Render PostgreSQL instance and run migrations:
   ```bash
   python manage.py migrate
   ```
3. Restore the backed-up JSON data into PostgreSQL:
   ```bash
   python manage.py loaddata backup_data.json
   ```

## Screenshots (Placeholders)

- `[Placeholder: POS Billing & Live UPI QR Status Screenshot]`
- `[Placeholder: Stock Inventory with Pack-Size & Expiry Badges Screenshot]`
- `[Placeholder: Merchant KYC Verification & Admin Review Screenshot]`
- `[Placeholder: Digital Khata History & Part-Payment Modal Screenshot]`
- `[Placeholder: Sales & Dead-Stock Analytics Export Screenshot]`
