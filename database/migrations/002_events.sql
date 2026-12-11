-- v3 Phase 1: typed application event log + indexes for existing hot paths.
-- Additive only: no existing table or row is modified.
CREATE TABLE app_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at INTEGER NOT NULL,                          -- Unix seconds, UTC
    type TEXT NOT NULL,                           -- e.g. message.status_changed
    account_id TEXT REFERENCES accounts(id) ON DELETE CASCADE,
    entity TEXT,                                  -- e.g. message, account, service
    entity_id TEXT,
    payload TEXT NOT NULL DEFAULT '{}'            -- sanitized JSON, never secrets
);
CREATE INDEX ix_app_events_type_at ON app_events(type, at);
CREATE INDEX ix_app_events_account_at ON app_events(account_id, at);
CREATE INDEX ix_message_events_ref ON message_events(message_ref);
CREATE INDEX ix_messages_account_status ON scheduled_messages(account_id, status);
CREATE INDEX ix_messages_scheduled_at ON scheduled_messages(scheduled_at);
CREATE INDEX ix_error_logs_at ON error_logs(at);
