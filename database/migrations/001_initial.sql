CREATE TABLE accounts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    session_file TEXT NOT NULL UNIQUE,          -- session identifier (file name only)
    user_guid TEXT UNIQUE,
    auth_state TEXT NOT NULL DEFAULT 'new',     -- new | logged_in | expired | logged_out
    created_at INTEGER NOT NULL
);
CREATE TABLE groups (
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    guid TEXT NOT NULL,
    title TEXT NOT NULL,
    can_send INTEGER NOT NULL DEFAULT 0,
    selected INTEGER NOT NULL DEFAULT 0,        -- selected for scheduling
    poll_selected INTEGER NOT NULL DEFAULT 0,   -- selected for Auto Poll
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (account_id, guid)
);
CREATE TABLE scheduled_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    group_guid TEXT NOT NULL,
    message_id TEXT,
    text TEXT NOT NULL,
    scheduled_at INTEGER,
    created_at INTEGER NOT NULL,
    status TEXT NOT NULL,
    origin TEXT NOT NULL DEFAULT 'app',         -- app | server | legacy
    fingerprint TEXT,
    dup_seq INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at INTEGER NOT NULL DEFAULT 0,
    last_sync_at INTEGER,
    error TEXT
);
CREATE UNIQUE INDEX ux_msg_server_id ON scheduled_messages(account_id, group_guid, message_id)
    WHERE message_id IS NOT NULL;
CREATE UNIQUE INDEX ux_msg_dup ON scheduled_messages(account_id, group_guid, fingerprint, dup_seq)
    WHERE origin = 'app' AND status NOT IN ('cancelled', 'failed', 'missed');
CREATE TABLE message_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_ref INTEGER NOT NULL REFERENCES scheduled_messages(id) ON DELETE CASCADE,
    at INTEGER NOT NULL,
    status TEXT NOT NULL,
    note TEXT
);
CREATE TABLE poll_configs (
    account_id TEXT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
    enabled INTEGER NOT NULL DEFAULT 0,
    auto_vote INTEGER NOT NULL DEFAULT 0,
    keyword TEXT NOT NULL DEFAULT 'حاضر',
    start_time TEXT NOT NULL DEFAULT '19:00',
    end_time TEXT NOT NULL DEFAULT '20:30',
    timezone TEXT NOT NULL DEFAULT 'Asia/Tehran'
);
CREATE TABLE poll_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    group_guid TEXT NOT NULL,
    poll_id TEXT NOT NULL,
    question TEXT,
    options TEXT,
    selected_index INTEGER,
    status TEXT NOT NULL,
    detail TEXT,
    updated_at INTEGER NOT NULL,
    UNIQUE (account_id, poll_id)
);
CREATE TABLE app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE error_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at INTEGER NOT NULL,
    account_id TEXT,
    operation TEXT NOT NULL,
    kind TEXT NOT NULL,
    detail TEXT
);
