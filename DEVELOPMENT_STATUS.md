# Development Status

Target: v3.0.0 · Baseline: v2.1.0 · Current build: 3.0.0.dev1 · Last updated: 2026-12-11

| Phase | State |
|---|---|
| 0 — Audit | Complete |
| 1 — Foundation | **Complete** |
| 2 — Reliability | Not started (next) |
| 3 — Smart management | Not started; Poll Watcher voting scope awaits one decision (below) |
| 4 — Analytics | Not started |
| 5 — Desktop GUI | Not started |
| 6 — Plugins | Not started |
| 7 — Release | Not started |

## Phase 1 — completed work

1. `core/version.py` is the single source of name, version and tagline.
2. Verified database backups and upgrades (audit H3): online backup, `integrity_check`, single file, UTC-timestamped, never overwritten; upgrade refused without a verified backup; per-migration rollback; post-upgrade schema verification; duplicate migration numbers and newer-than-app databases refused untouched; user-facing message + exit code 1.
3. Manual backup (`Database.backup_now`) and `backup.restore()` (saves the current DB first). No CLI menu yet — planned for Phase 2 (recovery menu).
4. Migration `002_events.sql` (additive): `app_events` + indexes (P1-2).
5. Nesting-safe `transaction()` (P1-1) and `on_commit()`.
6. Atomic status + history (M1), `registering` claim recorded (M2), column allow-list (L4).
7. Event bus, event store, service registry, `Application` container; `main.py` uses it.
8. Structured JSON logging with redaction (L3); `aiofiles` in dependency check (L6); unused imports removed (L2); version string de-duplicated (L1).

## Test results

| Environment | Result |
|---|---|
| Python 3.10, Linux, clean venv | 84 tests, OK |
| Python 3.11, Linux, clean venv | 84 tests, OK |
| Python 3.12.3, Linux, clean venv | 84 tests, OK |
| Python 3.13, Linux, clean venv | 84 tests, OK |
| pyflakes | clean |
| `main.py --check` | OK |
| End-to-end: DB created by the original v2.1.0 code, opened by this build | migrated to v2, account and queued message intact, one verified backup file |
| End-to-end: DB newer than the app | refused, file untouched, exit 1, JSON log entry |

Not tested: Windows, Termux/Android, the real Shad server.

## Changed files

Added: `core/version.py`, `core/event_bus.py`, `core/event_store.py`, `core/service_registry.py`, `core/application.py`, `database/backup.py`, `database/migrations/002_events.sql`, `tests/test_foundation.py`.
Modified: `main.py`, `database/db.py`, `core/message_manager.py`, `core/account_manager.py`, `core/scheduler.py`, `core/client.py`, `utils/logger.py`, `utils/terminal.py`, `tests/test_database.py` (backup file name expectation), `tests/helpers.py`, `tests/test_poll_matcher.py` (unused imports), `.gitignore`, `README.md`, `CHANGELOG.md`, `ARCHITECTURE.md`, `CODE_AUDIT.md`.

## Behaviour changes users may notice

- `data/logs/app.log` is now JSON lines instead of plain text.
- Backups are named `scheduler.db.v<N>.<UTC time>.bak` instead of `scheduler.db.v<N>.bak`.
- The banner shows the tagline «راحت بخوابید که ربات CZX بیداره» and version 3.0.0.dev1.

## Known limitations

- Directory restructuring toward the target tree (`accounts/`, `scheduler/`, `integrations/`) is deferred; modules stay in place so imports and tests remain stable. It will be done together with the code that needs it.
- `restore()` requires the application to be closed; nothing enforces that yet. Phase 2 exposes it only from a menu that stops services and closes the database first.
- Items in `CODE_AUDIT.md` §2 not listed above (H1, H2, M3–M6, R1–R3) remain open.

## Open decision (blocks Phase 3 Poll Watcher only)

Proposed: Poll Watcher detects and notifies only; each vote is confirmed by the user; the unattended auto-vote of «حاضر» (audit H1) is removed and existing configs migrate to notify-only. Awaiting the owner's explicit approval because it removes an existing feature.

## Exact next steps (Phase 2 — Reliability)

1. `scheduler/recovery.py`: startup scan (stale `registering`, stale poll `voting` (M3), overdue `queued`, impossible states, DB `integrity_check`, expired sessions) → stored report (`003_recovery.sql`), manual approval for risky actions; never retry `unknown` automatically.
2. Retry policy object (exponential backoff + jitter) replacing the four duplicated error-handling blocks.
3. Account health (`004_account_health.sql`, M4) fed by bus events.
4. Optional auto-start of services after launch (H2), default on, with setting.
5. CLI: Recovery & backup menu (report, approve items, manual backup, restore with services stopped).
6. Crash-at-every-step duplicate-prevention tests; full suite on 3.10–3.13; update this file.
