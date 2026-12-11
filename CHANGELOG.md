# Changelog

## 3.0.0 (in development) — Phase 1: Foundation
- Version, name and tagline in one place (`core/version.py`); banner uses the official tagline.
- Database upgrades: verified backup first (SQLite online backup API, `integrity_check`, single self-contained file, timestamped, never overwritten); upgrade refused if the backup cannot be verified; each migration rolled back on error; schema verified afterwards (integrity, foreign keys, version, required tables); duplicate migration numbers and databases newer than the app are refused without touching them. Clear message and exit code 1 instead of a traceback.
- `database/backup.py`: manual verified backup (`Database.backup_now`) and `restore()` that first saves the current database.
- Migration `002_events`: `app_events` table and indexes on `message_events(message_ref)`, `scheduled_messages(account_id,status)`, `scheduled_messages(scheduled_at)`, `error_logs(at)`. Additive only.
- `Database.transaction()` is nesting-safe (savepoints); `on_commit()` callbacks run only after a successful commit.
- Message status and its history row are written atomically; the `registering` claim is now recorded in history; writable columns are allow-listed.
- Event bus (`core/event_bus.py`) with isolated subscriber errors; `EventStore` persists sanitized events; accounts, messages and services publish events.
- Service registry and `Application.build()` replace hand wiring in `main.py`.
- Structured JSON-lines log with redaction of message, fields and tracebacks; `sanitize()` drops secret keys.
- Dependency check includes `aiofiles`; unused imports removed.
- Tests: 60 → 84.

## 2.1.0
- Multi-account manager (independent session file, client, lock and data per account); login, logout (server), disconnect (local), reconnect, rename, remove with typed confirmation, switch, start/stop per account.
- SQLite storage with migrations (accounts, groups, scheduled messages, message events, poll config/history, settings, error logs); automatic backup before upgrades.
- Reconciliation engine: paged listing, one-to-one matching, statuses `missing_on_server` / `unknown` / `due_unconfirmed`; nothing deleted on absence.
- Bulk Scheduler: drafts persisted, per-message account/group/time, preview/edit/remove, per-message results, per-account rate pacing, filters by account/group/date/status.
- Background services: one task per account, backoff reconnect, expired session isolates to one account.
- CZX Auto Poll (dry-run by default, fail-closed, one vote per poll).
- Windows `.bat` and Termux `.sh` scripts, single-instance lock, structured redacted logging, original import errors shown.
- v1 session/config imported by copy. v1 `Config` JSON class removed (replaced by SQLite).
- 60 automated tests (mocked server + real darkob client over a fake transport).
- Bug fixes: see `docs/BUGS_AND_API.md`.

## 1.0.0
Initial single-account release.
