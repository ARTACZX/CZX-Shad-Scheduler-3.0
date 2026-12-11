# CZX Shad Scheduler — Roadmap to v3.0.0

Principle: evolve v2.1.0 in place. Its reliability invariants (see `CODE_AUDIT.md` §5) are kept, all 60 existing tests must keep passing at every phase, and schema changes are additive migrations.

## 1. Target structure (adapted to the real code)

The brief's suggested tree is adopted with one change: existing modules are **moved behind compatibility shims** rather than rewritten, so imports like `from core.message_manager import MessageManager` keep working during the transition.

```
core/            application.py (wiring, replaces main.py body), config.py, event_bus.py,
                 service_registry.py, logging.py (structured + redaction), exceptions.py
                 (= current errors.py), version.py
integrations/    darkob_adapter.py (= current core/client.py), darkob_login.py (GUI-capable login)
accounts/        manager.py, session_manager.py, account_health.py
scheduler/       engine.py, queue.py (state machine + registration), recurrence.py, recovery.py
modules/         notifications/, calendar/, analytics/, poll_watcher/ (+ existing matcher, groups)
plugins/         manager.py, registry.py, permissions.py, runtime.py (subprocess host)
database/        connection.py, backup.py, migrations/00N_*.sql, repositories/
cli/             commands/ (existing menus + non-interactive subcommands)
gui/             PySide6 + qasync, optional install
tests/  docs/  scripts/  tools/
```

Dependency files: `requirements.txt` (core, Termux-safe, unchanged pins), `requirements-gui.txt` (PySide6, qasync), `requirements-dev.txt` (test tooling).

## 2. Planned schema additions (migrations 002+)

| Migration | Adds |
|---|---|
| 002_events | `app_events` (typed event log: account, entity, type, payload JSON without secrets, at); index on (type, at) and (account_id, at) |
| 003_recovery | `recovery_runs`, `recovery_items` (finding, proposed action, approval state) |
| 004_account_health | columns on `accounts`: last_ok_at, last_error_at, consecutive_failures, rate_limited_until |
| 005_recurrence | `recurrence_rules` (RRULE subset, zone, account, group, text, active); `scheduled_messages.recurrence_id` + `occurrence_at` with **unique (recurrence_id, occurrence_at)** — this is what makes restarts unable to duplicate instances |
| 006_notifications | `notifications` (category, title, body, read, at), `notification_prefs` |
| 007_poll_watcher | `poll_watch_rules` (keywords per account/group), extends `poll_history` with detected_at, notified |
| 008_plugins | `plugins` (id, version, enabled, granted permissions), `plugin_logs` |

## 3. Phases and exit criteria

**Phase 1 — Foundation.** Version module; structured redacting logging; event bus (in-process, typed, sync and async subscribers, subscriber errors isolated); service registry; `database/backup.py` (online backup API → timestamped file → `integrity_check` → refuse migration on failure → post-migration schema verification); atomic status+event (M1, M2); `002_events`. *Exit:* old 60 tests + new tests for backup validation, failed-migration rollback, atomic events, event bus isolation all pass on 3.10–3.13.

**Phase 2 — Reliability.** `scheduler/recovery.py`: startup scan for `registering`, stale `voting`, queued-but-overdue, records with impossible state combinations, DB `integrity_check`, expired sessions; produces a stored report; actions needing a decision (e.g. retry an `unknown`) wait for approval. Retry policy object with exponential backoff + jitter, never applied to `unknown`. Account health tracking. Optional auto-start of services (H2). *Exit:* regression tests for H2, M3, M4; duplicate-prevention tests under crash-at-every-step simulation.

**Phase 3 — Smart management.** Recurrence (daily/weekly/monthly/interval, Jalali-aware monthly), generator that materialises a bounded horizon of occurrences idempotently; calendar query service (day/week/month, Jalali and Gregorian, zone-aware, conflict detection = same account+group within N minutes, search/filter); notification center (persistent, read/unread, categories, preferences, CLI inbox); Poll Watcher (observe + notify; manual vote action; see open question). *Exit:* DST/zone tests, restart-no-duplicate tests, notification persistence tests.

**Phase 4 — Analytics.** Computed only from `scheduled_messages` + `message_events` + `app_events`; registered vs queued vs confirmed-sent kept separate; per account/day/week/month; success and failure rates defined in the doc; CSV/JSON export. *Exit:* tests on fixed fixtures with hand-computed expected numbers.

**Phase 5 — Desktop GUI.** PySide6 + qasync on the same services (no logic in widgets). Views: Dashboard, Accounts, Scheduler, Calendar (drag-and-drop reschedule through the same `edit` rules), Analytics, Notifications, Poll Watcher, Plugins, Settings. GUI login via the approach chosen for M6. *Exit:* headless startup test (`QT_QPA_PLATFORM=offscreen`), view smoke tests, verification that no network call runs on the UI thread.

**Phase 6 — Plugins.** Manifest (`plugin.json`: id, version, app compatibility range, entry point, permissions), discovery, enable/disable, lifecycle. Plugins run in a **separate process** talking JSON over stdin/stdout; they receive events and may call a small allow-listed API gated by declared + user-granted permissions. No session, database or adapter object ever crosses the boundary. Example plugin + docs. *Exit:* lifecycle, permission-denial, crash-isolation and timeout tests.

**Phase 7 — Release.** Full suite on 3.10–3.13; `bash -n`/`shellcheck` on Termux scripts; `.bat` reviewed (cannot execute here); Termux update script; diagnostics command; docs, changelog, test report; build ZIP, extract into a clean directory, install into a fresh venv, run tests, scan for secrets.

## 4. Things that will be documented as limitations, not faked

- Real Shad server behaviour (paging, response fields, poll layout, vote index base) — unverifiable without an authorized test account; `tools/diagnose_shad.py` remains the way to confirm.
- Windows and Termux scripts can be syntax-checked here but not executed.
- WebSocket push updates exist in darkob, but whether Shad's endpoint delivers them reliably is unknown; Poll Watcher will use the existing polling path (`get_last_messages`) as the primary mechanism and treat push as optional.
- Plugin process isolation limits what a plugin can reach through the app; it is not an OS-level sandbox against a malicious plugin reading files the user can read.
