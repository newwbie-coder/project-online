# Operations runbook

## Start one instance (example: Bunty Toys)

```powershell
cd D:\PROJECT_ONLINE
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy deploy\bunty-toys.env.example .env
# edit .env — database, Tally company, WooCommerce keys, secrets

# create DB then migrate
alembic upgrade head

# API
python scripts\run_api.py

# Worker (separate terminal)
python scripts\run_worker.py
```

Balloon House uses `deploy\bunty-balloon-house.env.example`, a **different** database,
**different** port (`8081`), and `ENABLE_QUICKSELL_MIGRATION=false`.

## Health

`GET /health` — instance id, DB, feature flags.

## Sync

`POST /api/sync/tally-to-wc` with Basic auth or Bearer token from `/api/auth/login`.

Body examples:

```json
{"mode": "manual", "dry_run": true}
{"mode": "manual", "incremental": true, "dry_run": false}
{"async_job": true, "incremental": true}
```

## Confirm order → Tally voucher

1. WooCommerce webhook `POST /api/webhooks/woocommerce` stores enquiry (`status=enquiry`).
2. Staff: `POST /api/orders/{id}/confirm` with optional `tally_ledger_name`.
3. Voucher posts only after confirm; idempotency key prevents duplicates.

## Backups (per instance)

1. `pg_dump` the instance database nightly.
2. Copy `IMAGE_ROOT` to backup storage.
3. Keep `.env` in a secrets vault — never in git.

## Security checklist

- Tally gateway bound to localhost / LAN only — never public internet.
- WooCommerce over HTTPS only.
- Rotate `SECRET_KEY`, admin password, WC keys per business.
- Webhook signature secret set in both WC and `.env`.
- Review `GET` sync run failures weekly.