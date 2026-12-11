# CZX Shad Scheduler v2.1.0 — ARTACZX

Multi-account manager for **scheduled messages** on Shad, with bulk scheduling and an experimental **CZX Auto Poll**. Library: `darkob==1.20.0`. Unofficial; respect Shad's rules. No mass-messaging or vote manipulation.

## Status: what is tested and what is not

| Feature | Status |
|---|---|
| Accounts, logout/disconnect isolation, scheduling, bulk, reconcile, restart persistence, matcher, poll logic | **Tested** (60 tests) against a mocked server, and the real darkob client against a fake transport |
| Behaviour of the **real Shad server** (paging, response field names, scheduled-message limits, polls) | **Not verified** — run `python tools/diagnose_shad.py` |
| CZX Auto Poll on real polls | **Experimental**: starts in dry-run; fails closed |
| Windows / Termux installers | Written, **not executed** on those systems |

## Install
**Windows 10/11:** run `scripts\install_windows.bat`, then `scripts\run_windows.bat`. Update: `scripts\update_windows.bat`.
**Termux:** `sh scripts/install_termux.sh`, then `sh scripts/run_termux.sh`.
**Other:** `python -m venv .venv`, activate, `python -m pip install -r requirements.txt`, `python main.py`. Python 3.10+.

## Use
1. Account Manager → Add (log in with phone + code; darkob prompts, nothing is stored by this app except darkob's session file).
2. Group Manager → refresh, select groups.
3. Scheduled Messages → New message, or Bulk Scheduler (several messages, accounts, groups, times; preview; register all).
4. Start All Services: registers queued messages, reconnects, syncs every 5 min.
Shad's server sends scheduled messages; the app need not stay open once they show `registered`.

Statuses: `draft` `queued` `registering` `registered` `unknown` (reply lost — never resent automatically; use *Refresh & reconcile*) `missing_on_server` (kept, not deleted) `due_unconfirmed` `sent` `failed` `missed` `cancelled`.

**Logout** asks the server to end the session and deletes the local file only if the server confirms; **Disconnect** only closes the connection and keeps the session. **Remove** deletes local data only, after typing the account name.

## Auto Poll
Per account: keyword (default «حاضر»), groups, window (default 19:00–20:30), timezone. Persian/Arabic normalization; negations ("حاضر نیستم", "غیر حاضر", "شاید…") are never chosen; ambiguity → `review`. "Automatic voting" is OFF by default (detect only). One vote per poll, recorded before sending, never retried.

## Data & security
`data/` holds `scheduler.db`, `sessions/*.max`, logs (JSON lines, secrets redacted) and verified database backups (`scheduler.db.v<N>.<UTC time>.bak`, made automatically before every upgrade). Everything there is git-ignored. darkob's session encryption key is built into the library, so treat session files like passwords. Logs redact phones/keys.

## Troubleshooting
- Import errors: the app prints the real traceback and the interpreter path; use that interpreter's `-m pip install -r requirements.txt`.
- "Another instance": close the other window.
- Wrong times: Settings → Timezone (default Asia/Tehran).
- Tests: `python -m unittest -v`.

## Layout
`main.py` · `cli/` menus · `core/` darkob adapter, accounts, messages, services · `modules/` auto poll, matcher, groups · `database/` schema + migrations · `utils/` · `tools/diagnose_shad.py` · `tests/` · `scripts/` · `docs/BUGS_AND_API.md`.

MIT License.
