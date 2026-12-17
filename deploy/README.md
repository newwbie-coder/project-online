# Deployment profiles

Each business is a **separate** Windows service / process pair (API + worker)
with its own `.env` copied from the examples below.

| File | Business | Port (suggested) | QuickSell migration |
| --- | --- | --- | --- |
| `bunty-toys.env.example` | Bunty Toys | 8080 | on |
| `bunty-balloon-house.env.example` | Bunty Balloon House | 8081 | off |

## Balloon House checklist

1. Copy `bunty-balloon-house.env.example` → machine-local `.env` (or systemd/NSSM env).
2. Create Postgres database `tallywc_balloon` (never reuse the Toys DB).
3. Point `TALLY_COMPANY` at the Balloon House Tally company on **its** license/PC.
4. Set `WC_BASE_URL=https://buntyballoonhouse.in` and WooCommerce REST keys.
5. Load `tally_tdl/integration-hub.tdl` on that Tally PC.
6. `alembic upgrade head` then start API on 8081 + worker.
7. Keep `ENABLE_QUICKSELL_MIGRATION=false` — catalogue is created in Tally/WP.

## Toys checklist

Same as above using `bunty-toys.env.example`, plus:

- `ENABLE_QUICKSELL_MIGRATION=true`
- `ENABLE_BULK_IMAGE_IMPORT=true`
- Place SKU-named photos under `IMAGE_ROOT`
- Run `/api/migration/quicksell` (dry-run first) then image match
