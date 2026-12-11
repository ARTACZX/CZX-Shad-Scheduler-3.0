# CZX Shad Scheduler v2.1.0 — Code Audit

Method: every file in the ZIP was read; the suite was run in clean virtual environments; darkob 1.20.0 was installed and inspected with `inspect`; suspected defects were reproduced with scripts where possible. Each finding states whether it was **confirmed** (reproduced or unambiguous in source) or is a **risk** (plausible, not reproduced).

## 1. Verified environment results

| Check | Result |
|---|---|
| Tests, Python 3.10 / 3.11 / 3.12 / 3.13 (Linux, clean venvs) | 60/60 pass on each |
| `python -m compileall` | OK |
| `python main.py --check` | "Dependencies OK." |
| pyflakes | 5 unused imports, no real errors |
| darkob methods used by the app | All 12 exist with compatible signatures |
| Secrets in the ZIP | None (`data/` contains only `.gitkeep`) |
| Windows `.bat` / Termux `.sh` | **Not executed** (no Windows or Android here) |
| Real Shad server | **Not contacted** (no authorized test account) |

Overall: v2.1.0 is a careful, well-tested codebase. Its reliability invariants (never resend an uncertain registration, never delete a record because the server omitted it, fail closed on unknown response shapes) are sound and must be preserved. Most v3 work is **new capability**, not repair.

## 2. Findings

### High

**H1 — Auto Poll auto-votes "present" in attendance polls (policy conflict).** Confirmed. Default keyword is «حاضر» with a 19:00–20:30 window; with `auto_vote` on, the app answers attendance polls on the user's behalf while they are away. Marking attendance for someone who is not present misrepresents attendance, which the v3 brief forbids ("Do not implement … deceptive voting behavior"; "Do not automatically vote without explicit user confirmation"). The one-time per-account opt-in in v2.1.0 is a standing permission, not per-vote confirmation. Recommendation: v3 Poll Watcher detects and notifies only; voting is a per-poll user action. See the open question in `DEVELOPMENT_STATUS.md`.

**H2 — Pending work is not resumed after restart.** Confirmed (`main.py`). Startup converts `registering` → `unknown` and prints how many records are queued, but `ServiceEngine` only starts when the user selects *Start All Services*. If the app restarts unattended (crash, reboot, Termux killed), queued messages can silently become `missed`. Fix in Phase 2: optional auto-start of services for `logged_in` accounts, with a setting, defaulting to on.

**H3 — Migration backup is not validated.** Confirmed. `_migrate` copies the DB file but never opens the copy or runs `PRAGMA integrity_check`; each retry replaces the same `scheduler.db.vN.bak`. Rollback on a failed migration works (verified: version and schema unchanged after a deliberately broken `002`). Fix in Phase 1: use the SQLite online backup API to a timestamped file, run `integrity_check` on the copy, refuse to migrate if it fails, verify the expected schema after migrating.

### Medium

**M1 — Status change and its event are not atomic.** Confirmed (`MessageManager._set`): the `UPDATE` and the `INSERT INTO message_events` run as two autocommit statements. A crash between them leaves a status with no history entry. Analytics in v3 will be built on events, so this matters. Fix: wrap both in one transaction (savepoint-aware, because some callers already hold a transaction).

**M2 — The `registering` claim writes no event.** Confirmed. The atomic claim is a bare `UPDATE`, so history shows `queued → registered` with the in-flight step missing. Needed for recovery reports and performance analytics.

**M3 — Auto Poll `voting` state is never surfaced after a crash.** Confirmed. A crash between recording `voting` and the server reply leaves the poll in `voting` forever. This is safe (never retried) but never reported. Phase 2 recovery should report such records for manual review.

**M4 — No account health beyond `auth_state`.** Confirmed. There is no record of last successful contact, consecutive failures or rate-limit state per account, so a dashboard cannot show health honestly. Phase 2.

**M5 — Termux has no update script; installers never executed.** Confirmed. Windows has `update_windows.bat`; Termux does not. Neither platform's scripts have been run. Phase 7 adds `update_termux.sh` and a shell-level test of script syntax; real-device testing remains a stated limitation.

**M6 — GUI login is not possible with the current login path.** Confirmed. `interactive_login` relies on darkob `start()`, which calls `input()` six times. A GUI needs either (a) a login flow built on the verified `send_code` / `sign_in` / `register_device` methods, mirroring `start()`, tested against darkob's own code with the fake transport already used in `test_darkob_integration.py`; or (b) running `start()` with the module-level `input` name in `darkob.client.base.start` substituted by a GUI prompt, one login at a time. Option (b) reuses darkob's exact logic and is preferred; decided in Phase 5.

### Low

**L1 — Version string duplicated** in `main.py` docstring, `utils/terminal.VERSION`, README, CHANGELOG. Single source in `core/version.py`.

**L2 — Unused imports** (pyflakes): `database/db.py` (`re`), `core/client.py` (`Callable`), `tests/helpers.py`, `tests/test_poll_matcher.py`.

**L3 — Logging is unstructured text, file only.** Works and redacts, but v3 asks for structured logging. Move to key=value (or JSON-lines) records with account and operation fields; keep the redacting formatter.

**L4 — Dynamic SQL column names** in `MessageManager._set` and `AutoPoll.set_config` come from `**kwargs`. All current callers pass fixed names, so not exploitable today, but plugins in v3 must never reach these. Add an allow-list.

**L5 — Test noise.** `test_interactive_login_saves_an_independent_session` prints darkob's prompts to the console (the prompt thread is not covered by the `sys.stdout` patch), and asyncio debug "took 0.4 s" warnings appear. Cosmetic.

**L6 — `main.py` dependency check omits `aiofiles`**, a darkob dependency; a missing `aiofiles` surfaces only as a darkob import failure (still with the original traceback, so diagnosable).

### Risks (not reproduced)

**R1 — WAL on Android shared storage.** If a Termux user points `CZX_DATA_DIR` at `/sdcard`, WAL mode can fail on FUSE file systems. Default location (inside the project in Termux home) is fine. Add an environment diagnostic.

**R2 — Unverified server shapes.** Scheduled-message item fields, paging fields, poll message layout and `poll_status` semantics are assumed; parsing fails closed. Still unverified; `tools/diagnose_shad.py` exists for this and requires a real account.

**R3 — Empty chat list is treated as inconclusive** (registration skips the group check when `get_chats` returns `[]`). Deliberate and documented, but it means a message to a group the user has left is attempted and then fails server-side rather than locally.

### Found during Phase 1

**P1-1 — `Database.transaction()` could not be nested.** Confirmed: calling it inside another transaction raised `cannot start a transaction within a transaction`. No v2.1.0 path nested it, but any combination of existing operations (for example from the GUI or plugins) would have crashed. Fixed with savepoints; regression test added.

**P1-2 — No indexes on hot lookup columns.** Confirmed in `001_initial.sql`: `message_events(message_ref)` (read for every history view) and `scheduled_messages(account_id, status)` had none. Added in `002_events.sql`.

**P1-3 — `Database.transaction()` rollback did not discard pending side effects** (there were none in v2.1.0; relevant now that events are published after commit). Handled by `on_commit` bookkeeping.

## 3. Duplicated or weak structure

- Error-to-action logic (`auth_expired` → `mark_expired`, `network` → disconnect/stop) is repeated in `scheduler.py`, `message_manager.register_many`, `message_manager.sync_account` and `auto_poll.tick`. A single policy object (Phase 2) removes the repetition.
- `cli/` both renders and decides (for example `act()` decides which statuses are retryable). Those rules belong in services so the GUI can reuse them.
- `Context` is a hand-rolled service container; the v3 service registry replaces it while keeping `Context` as a thin CLI adapter.

## 4. Missing tests (relative to the v3 brief)

Present: database upgrade, legacy import, redaction, accounts, logout/disconnect isolation, scheduling, bulk, reconcile, paging, restart, rate limit, missed, interrupted registration, matcher, Auto Poll logic, darkob payloads and errors, Jalali.

Missing: failed-migration rollback and backup validation; atomic status+event; recurrence and no-duplicate-after-restart; recovery reports; notifications; analytics; plugins; CLI command smoke tests; GUI startup (headless); script syntax checks.

## 5. What must not change

1. Uncertain registrations (`unknown`) are never resent automatically.
2. A record is never deleted or downgraded because a server listing is missing or partial.
3. `send_message` is never called for a record not moved out of `queued` by the atomic claim.
4. Existing databases open and migrate in place; schema changes are additive.
5. Termux installs without GUI dependencies.
