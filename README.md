# Tally–WooCommerce Integration Platform

Production integration engine connecting **Tally Prime 7** to **WooCommerce**.

One codebase. **Independent deployments per business** (separate database, secrets,
Tally company, WooCommerce site, images, logs). Never share accounting data
between Bunty Toys and Bunty Balloon House.

## Stack

- Python 3.11+ / FastAPI / SQLAlchemy / Alembic / PostgreSQL
- Tally XML/HTTP gateway (LAN only) + optional TDL reports
- WooCommerce REST API + signed webhooks
- DB-backed job worker (no Redis required)

## Quick start (dev)

```powershell
cd D:\PROJECT_ONLINE
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
# defaults to SQLite for local smoke tests
python -c "from app.core.db import init_db; init_db()"
python scripts\run_api.py
```

Open http://127.0.0.1:8080/docs

## Deployments

| Business | Env example | QuickSell migration |
| --- | --- | --- |
| Bunty Toys | `deploy/bunty-toys.env.example` | enabled |
| Bunty Balloon House | `deploy/bunty-balloon-house.env.example` | disabled |

See [docs/operations.md](docs/operations.md) and [docs/architecture.md](docs/architecture.md).

## Tests

```powershell
pytest -q
```
