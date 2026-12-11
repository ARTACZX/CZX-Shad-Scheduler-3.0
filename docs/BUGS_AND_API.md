# Audit results (source inspection of v1 + darkob 1.20.0)

## Confirmed bugs in v1 and their fixes

| # | Bug (confirmed in source) | Fix in 2.1.0 |
|---|---|---|
| 1 | `getScheduledHistory` is paged (`start_id`); v1 read only the first page, so older scheduled messages could be absent from "View". Whether the server pages at a small size is **not verified**. | `list_scheduled` follows `has_continue`/`next_start_id`; an incomplete listing never changes any record. |
| 2 | v1 parsed the schedule time from `schedule_time`/`time`/`send_time`. darkob's request field is `scheduled_time`; `time` on ordinary messages is the creation time. Times were wrong or "unknown", and the post-registration check compared against them. | `scheduled_time` first; `time` last resort. |
| 3 | `find_key(resp, "message_id")` searched recursively, so a registration response could yield another message's id (e.g. inside `chat_update`). | Only `scheduled_message_update` / `message_update` / `message` / top-level `message_id`; an id never attaches to two records (unique index). |
| 4 | Registration had a 45 s timeout, but darkob retries up to 5x30 s. A cancelled call left no record, so the user retried and could create duplicates. | Outcome uncertain = `unknown`, stored in SQLite, never auto-resent, resolved by Refresh & reconcile. |
| 5 | Local history was capped at 200, was never shown, and "clear history" wiped duplicate protection. | SQLite, unlimited, with per-message event history; nothing deleted because the server did not list it. |
| 6 | README claimed text is sent unmodified, but darkob converts markdown and `.strip()`s. Matching by raw text could never match. | Matching uses the text darkob really sends (`wire_text`). |
| 7 | Sessions: v1 `chdir`'d into `data/` expecting sessions there, but darkob puts bare names in `~/.darkob/sessions` unless a file exists in the cwd. | Explicit path `data/sessions/<account-id>.max`; v1 session is copied (not moved) on first start. |
| 8 | `except ImportError` printed "darkob is not installed" for any import failure, hiding inner errors. | `main.py` prints the original traceback and the interpreter path. |
| 9 | `ShadError` raised by a menu action propagated out of the loop and crashed the app. | Menu errors are classified, logged and shown. |
| 10 | darkob's `start()` calls blocking `input()`; darkob's `logout()` defaults to `input()` + `sys.exit()`. | Login runs in its own thread/loop (other accounts keep running); `logout(confirm=False)`. |
| 11 | darkob's `get_chats`/`get_me` return empty/`TypeError` when the network fails (request returns `None`). v1 said "no groups". | Treated as failure/inconclusive; groups are never deleted. |
| 12 | Repo shipped a real group GUID in `data/config.json`, no `.gitignore` although README promised one. | Removed; `.gitignore` added. |

**Disappearing messages — honest conclusion.** Nothing in v1's registration path deletes or edits other messages (confirmed). Bugs 1-3 are sufficient to make registered messages *look* missing. Whether the Shad server itself drops or caps scheduled messages cannot be determined offline. Run `python tools/diagnose_shad.py` once against a test group; it answers this and writes a secret-free report.

## darkob 1.20.0 methods verified (signature + source + offline request test)

`Shad(session=, platform="shad_web", api_version=6, continue_on_error=, show_welcome=)`, `start`, `close`, `logout(confirm=)` (server request `logout`), `get_me(refresh=)`, `get_chats(all_pages=)`, `send_message(chat, text, schedule_time=)` (sends `scheduled_time`), `get_scheduled_messages(chat, start_id=)`, `delete_message(chat, message_id, type="Scheduled")`, `send_now_scheduled_message`, `get_last_messages(chat, limit)`, `get_poll_status(poll_id)`, `vote_poll(poll_id, selection_index)`.

**Local disconnect vs logout:** `close()` only closes the HTTP session; the session file stays. `logout()` is the server request; the app deletes the local session only after the server answers OK, and says so when it could not confirm. No separate "revoke other session" call is used.

## Unverified (needs a live account)

Field names in server responses: scheduled-message items, paging fields of `getScheduledHistory`, poll message layout, `poll_status.state` / `selection_index` (assumed `-1` = not voted), and whether vote indexes are 0-based. Auto Poll fails closed: unknown shapes → `review`, never a vote; after a vote it re-reads the status and switches itself off on mismatch.

## Not completed because of API limits

- Server-side proof that scheduling many messages is unlimited (diagnostic script provided).
- Auto Poll against real Shad polls (no integration test possible here).
- Revoking *other* sessions of an account is not used.
- Termux and Windows installers were written but not executed on those platforms.
