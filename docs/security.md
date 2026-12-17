# Security notes

## Isolation

- Separate PostgreSQL databases and credentials per business.
- Separate WooCommerce consumer keys / webhook secrets.
- Separate `SECRET_KEY` and admin passwords.
- No shared tables, no cross-instance queries.

## Tally

- Keep the Tally XML gateway on localhost or private LAN only.
- Never publish port 9000 to the public internet.
- Company name is set per deployment (`TALLY_COMPANY`).

## Application

- Ops APIs require HTTP Basic or Bearer JWT scoped to `instance_id`.
- WooCommerce webhooks verify `X-WC-Webhook-Signature` when `WC_WEBHOOK_SECRET` is set.
- Audit log records confirmations, setting changes, sync triggers, migrations.
- Order vouchers use a unique idempotency key (`instance_id + wc_order_id`).

## Secrets handling

- Store production secrets in `.env` outside git (see `.gitignore`).
- Rotate keys when staff leave or a site is compromised.
- Do not put Tally or WooCommerce secrets in the database.