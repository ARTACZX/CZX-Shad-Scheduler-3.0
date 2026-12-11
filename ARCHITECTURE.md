# CZX Shad Scheduler — Architecture (verified v2.1.0 baseline)

> راحت بخوابید که ربات CZX بیداره

This document describes what the v2.1.0 source **actually does**, verified by reading every file and running the test suite. It is the baseline for the v3.0.0 upgrade. The target architecture is in `DEVELOPMENT_ROADMAP.md`.

## 1. The most important fact: who sends the message

Shad's **server** delivers scheduled messages. The app calls `send_message(..., schedule_time=...)` once, the server stores the message, and the server sends it at the scheduled time even if the app is closed.

So the app's job is **registration and reconciliation**, not delivery. This shapes every reliability feature in v3:

- "Registered" means the server accepted the scheduled message. It does **not** mean the message was delivered.
- "Sent" can only be inferred afterwards, by finding the message in the chat history (`get_last_messages`) near its scheduled time with matching text. v2.1.0 already does this in `MessageManager._was_sent`.
- Analytics must report registered and sent separately. A registered message whose time has passed and that was not found in history is `due_unconfirmed`, not `sent`.

## 2. Layout and responsibilities

| Path | Lines | Responsibility |
|---|---|---|
| `main.py` | 100 | Dependency check (shows the original import traceback), single-instance lock, wiring, startup recovery, CLI loop |
| `core/client.py` | 260 | **Only** module that touches darkob. `ShadAdapter` wraps one darkob client per account; defensive response parsing; non-interactive connect; interactive login in a separate thread and event loop |
| `core/errors.py` | 60 | `AppError(kind, maybe_executed)`; `classify()` maps darkob/aiohttp exceptions by class name |
| `core/account_manager.py` | 230 | Accounts, per-account runtime (adapter + lock), connect/disconnect/reconnect, login, logout (server-confirmed), forget session, remove |
| `core/message_manager.py` | 350 | Scheduled-message state machine, duplicate protection, registration, reconciliation, cancel, send-now, retry |
| `core/scheduler.py` | 90 | `ServiceEngine`: one asyncio task per account; registers due queued records, syncs every 5 min, runs Auto Poll, exponential backoff |
| `core/legacy.py` | 55 | One-time copy (never move) of a v1 session and `config.json` |
| `modules/auto_poll.py` | 160 | Poll detection in selected groups inside a daily window; optional auto-vote |
| `modules/poll_matcher.py` | 45 | Keyword matching with Persian normalization, negation and hedge rejection, ambiguity detection |
| `modules/group_manager.py` | 70 | Group discovery (`get_chats`), send-permission parsing, selection flags |
| `database/db.py` + `migrations/001_initial.sql` | 80 + 77 | SQLite (WAL, foreign keys ON), `PRAGMA user_version` migrations, file backup before upgrade, settings, error log |
| `cli/*.py` | 540 | Numbered Persian/English menus: accounts, messages, bulk scheduler, groups, Auto Poll, settings |
| `utils/*.py` | 300 | Jalali conversion, time zones, Persian shaping (terminal only), text normalization, redacting logger, instance lock, async input |
| `tools/diagnose_shad.py` | 80 | Opt-in live diagnostic producing a secret-free report of server response shapes |
| `tests/` | 850 | 60 tests: mocked server (`FakeServer`/`FakeClient`) plus the real darkob client over a fake HTTP transport |
| `scripts/` | — | Windows `.bat` install/run/update; Termux `.sh` install/run (no Termux update script) |

There is no GUI, plugin system, event bus, notification store, calendar, recurrence or analytics in v2.1.0.

## 3. Runtime model

- One asyncio event loop runs everything. CLI input runs in a daemon thread per prompt (`utils.terminal.aask`), so background services keep running while the user types.
- One `ShadAdapter` per account, created lazily by `AccountManager.connect` under a per-account `asyncio.Lock`.
- `MessageManager` holds a second per-account lock so registration, sync and server actions for the same account never interleave. Different accounts run concurrently.
- `ServiceEngine` keeps exactly one task per account. Failure in one account is logged and backed off (`tick * 2^n`, max 300 s); `auth_expired` stops only that account's task.
- Interactive login runs darkob's own `start()` (which calls `input()`) in a separate thread with its own event loop, so other accounts keep running.
- **Services do not auto-start.** After launch, queued messages wait until the user selects *Start All Services*. Startup only converts interrupted `registering` records to `unknown` and prints a count.

## 4. Message state machine (as implemented)

| Status | Meaning | Set by |
|---|---|---|
| `draft` | Saved locally, not queued | `create` |
| `queued` | Waiting for registration; `next_attempt_at` controls backoff | `queue`, rate-limit/offline retry |
| `registering` | Claimed atomically (`UPDATE … WHERE status='queued'`), request in flight | `_register_one` |
| `registered` | Server accepted it (id known, or later matched in the listing) | registration, sync |
| `unknown` | Reply lost or call may have executed; **never auto-resent** | `maybe_executed` errors, cancellation, crash recovery |
| `missing_on_server` | Future message not in a *complete* server listing; record kept | sync |
| `due_unconfirmed` | Time passed, not in listing, not found in history | sync |
| `sent` | Found in chat history near its time, or send-now accepted | sync, `send_now` |
| `failed` | Rejected, group not sendable, or rate-limited 5 times | registration |
| `missed` | Time passed before it could be registered; not sent late | registration |
| `cancelled` | Cancelled locally or deleted on the server | `cancel` |

Mapping to the v3 requested vocabulary: Registered = `registered`; Queued = `queued` (+ `draft`); Processing = `registering`; Sent = `sent`; Failed = `failed` + `missed`; Unknown = `unknown` + `due_unconfirmed` + `missing_on_server`; Cancelled = `cancelled`. v3 keeps the existing finer-grained names for backward compatibility and adds a derived "category" for display and analytics.

Duplicate protection: `fingerprint = sha256(scheduled_at | wire_text)` plus `dup_seq`, enforced by a partial unique index; a server `message_id` can never attach to two records (unique index).

## 5. Database (schema version 1)

Tables: `accounts`, `groups`, `scheduled_messages`, `message_events`, `poll_configs`, `poll_history`, `app_settings` (JSON values), `error_logs`.

- All timestamps are integer Unix seconds (UTC). Display converts to the configured zone. This already matches the v3 requirement.
- Foreign keys cascade from `accounts`. `scheduled_messages.group_guid` is not a foreign key to `groups` (deliberate: groups may be unknown locally).
- Migrations: numbered `NNN_name.sql`, applied in one `BEGIN … COMMIT` script each; failure rolls back (verified experimentally). A file copy `scheduler.db.v<N>.bak` is made first.

## 6. darkob integration (verified against installed darkob 1.20.0)

Every method the app calls exists with a compatible signature (verified with `inspect.signature`): `start`, `close`, `logout(confirm)`, `get_me(refresh)`, `get_chats(all_pages)`, `send_message(chat, text, schedule_time)`, `get_scheduled_messages(chat, start_id)`, `delete_message(chat, message_id, type="Scheduled")`, `send_now_scheduled_message`, `get_last_messages(chat, limit)`, `get_poll_status(poll_id)`, `vote_poll(poll_id, selection_index)`.

Available but **unused** methods relevant to v3 (exist in the library; server behaviour unverified):

- Login without `input()`: `send_code(phone_number, pass_key)`, `sign_in(phone_number, phone_code, phone_code_hash, public_key)`, `register_device`. `start()` contains 6 `input()` calls.
- Account security: `get_my_sessions`, `terminate_session(session_key)`, `terminate_other_sessions`.
- Push updates: `run()` → `get_updates()` (WebSocket, with built-in de-duplication and bounded concurrency), decorators `on_new_message`, `on_message`, `on_scheduled_message`.
- Incremental fetch: `get_messages_updates(chat, state)`, `get_chats_updates(state)`, `iter_messages`.

darkob requires Python ≥ 3.10 (package metadata) and depends on `aiohttp`, `aiofiles`, `pycryptodome`.

## 7. Phase 1 additions (v3.0.0 development)

- `core/application.py` — `Application.build(directory)` creates every service and registers it in `core/service_registry.py`; `main.py` only handles the lock, logging and the CLI.
- `core/event_bus.py` — synchronous publish; subscriber errors are logged and counted, never raised to the publisher; coroutine handlers become tracked tasks.
- `core/event_store.py` — subscribes to all events and writes sanitized rows to `app_events`.
- Published events: `message.status_changed` (after commit only), `account.added`, `account.auth_state`, `account.removed`, `service.started`, `service.stopped`, `service.error`.
- `database/backup.py` — verified backup/restore. `database/db.py` — verified migrations, nesting-safe transactions, `on_commit`.
- `utils/logger.py` — JSON-lines formatter and `sanitize()`.

## 8. Security properties already present

- Session files live in `data/sessions/<account-id>.max`; `data/` is git-ignored. darkob's session encryption key is built into the library, so session files must be treated as passwords.
- The logger redacts phone numbers, 32-letter auth tokens, private keys and `key=value` secrets; darkob's logger is routed through the same redacting formatter.
- `plain()` strips `client`, `auth`, `private_key` from darkob responses before parsing.
- Logout deletes the local session only after the server confirms.
