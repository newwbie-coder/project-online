# Backup and recovery

Perform these **separately for each business instance**.

## Backup

1. **Database** — nightly `pg_dump` of that instance’s database only  
   (`tallywc_toys` or `tallywc_balloon`).
2. **Images** — copy `IMAGE_ROOT` to offline storage.
3. **Config** — back up the machine-local `.env` into a secrets vault (not git).
4. **Sync evidence** — optional export of recent `sync_runs` / `audit_logs`.

## Recovery

1. Restore Postgres from the correct business dump (never restore Toys into Balloon).
2. Restore `IMAGE_ROOT`.
3. Restore `.env` and verify `INSTANCE_ID` / `TALLY_COMPANY` / WC URL.
4. Start API + worker; call `GET /health` and `GET /api/connections/tally`.
5. Run a **dry-run** sync before a live sync.

## Monitoring

`GET /api/monitoring/summary` (authenticated) returns failed jobs, failed syncs,
last sync, and recent audit events. Alert when `failed_jobs` or `failed_syncs`
increases unexpectedly.
