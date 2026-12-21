CREATE TABLE IF NOT EXISTS account (
    id INTEGER PRIMARY KEY,
    username TEXT UNIQUE COLLATE NOCASE NOT NULL,
    password_hash TEXT NOT NULL,
    is_owner INTEGER NOT NULL DEFAULT 0 CHECK (is_owner IN (0, 1)),
    created_at TIMESTAMP DEFAULT (datetime('now', '+9 hours'))
);
CREATE UNIQUE INDEX IF NOT EXISTS single_owner ON account(is_owner) WHERE is_owner = 1;

CREATE TABLE IF NOT EXISTS login_session (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT UNIQUE NOT NULL,
    account_id INTEGER REFERENCES account(id),
    ip TEXT NOT NULL,
    user_agent TEXT NOT NULL,
    checksum TEXT NOT NULL,
    status TEXT DEFAULT 'active',
    created_at TIMESTAMP DEFAULT (datetime('now', '+9 hours'))
);

CREATE TABLE IF NOT EXISTS terminal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    auth_token TEXT UNIQUE NOT NULL,
    status TEXT DEFAULT 'active',
    manager TEXT DEFAULT '지정안됨',
    created_at TIMESTAMP DEFAULT (datetime('now', '+9 hours'))
);

CREATE TABLE IF NOT EXISTS screen_playlist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);

CREATE TABLE IF NOT EXISTS terminal_playlist (
    terminal_id INTEGER PRIMARY KEY REFERENCES terminal(id) ON DELETE CASCADE,
    playlist_id INTEGER NOT NULL REFERENCES screen_playlist(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS terminal_deployment (
    terminal_id INTEGER PRIMARY KEY REFERENCES terminal(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL DEFAULT 0,
    voice_context TEXT
);

CREATE TABLE IF NOT EXISTS playlist_item (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    playlist_id INTEGER NOT NULL REFERENCES screen_playlist(id) ON DELETE CASCADE,
    command TEXT NOT NULL CHECK(command IN ('bus_station_arrival','bus_station_weather','everline','text')),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
    order_id INTEGER NOT NULL,
    desc TEXT NOT NULL DEFAULT '',
    value1 TEXT NOT NULL DEFAULT '',
    value2 TEXT NOT NULL DEFAULT '',
    value3 TEXT NOT NULL DEFAULT '',
    value4 TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS playlist_order ON playlist_item(playlist_id, order_id, id);

CREATE TABLE IF NOT EXISTS terminal_metric (
    terminal_id INTEGER NOT NULL REFERENCES terminal(id) ON DELETE CASCADE,
    ts INTEGER NOT NULL,
    cpu REAL,
    temperature REAL,
    memory REAL,
    disk REAL,
    volume REAL,
    PRIMARY KEY (terminal_id, ts)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS terminal_metric_expiry ON terminal_metric(ts);

-- Aligned checkpoints for week and month queries.
CREATE TABLE IF NOT EXISTS terminal_metric_archive (
    terminal_id INTEGER NOT NULL REFERENCES terminal(id) ON DELETE CASCADE,
    bucket INTEGER NOT NULL,
    ts INTEGER NOT NULL,
    cpu REAL,
    temperature REAL,
    memory REAL,
    disk REAL,
    volume REAL,
    PRIMARY KEY (terminal_id, bucket)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS terminal_archive_expiry ON terminal_metric_archive(ts);

CREATE TABLE IF NOT EXISTS terminal_last_seen (
    terminal_id INTEGER PRIMARY KEY REFERENCES terminal(id) ON DELETE CASCADE,
    ts INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS station (
    station_id INTEGER PRIMARY KEY,
    station_name TEXT NOT NULL,
    mobile_no TEXT NOT NULL,
    region_name TEXT NOT NULL,
    x REAL NOT NULL,
    y REAL NOT NULL,
    created_at TIMESTAMP DEFAULT (datetime('now', '+9 hours'))
);

CREATE TABLE IF NOT EXISTS audio_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uploader_sid INTEGER NOT NULL,
    file_name TEXT NOT NULL,
    file_description TEXT,
    file_org_name TEXT NOT NULL,
    file_path TEXT UNIQUE NOT NULL,
    file_size INTEGER NOT NULL,
    created_at TIMESTAMP DEFAULT (datetime('now', '+9 hours')),
    FOREIGN KEY (uploader_sid) REFERENCES login_session(id)
);

CREATE TABLE IF NOT EXISTS tts_cache (
    id INTEGER PRIMARY KEY,
    request_json TEXT UNIQUE NOT NULL,
    audio BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS tts_usage (
    day TEXT PRIMARY KEY,
    characters INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS system_config (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    config_key TEXT UNIQUE NOT NULL,
    config_value TEXT NOT NULL,
    description TEXT,
    updated_at TIMESTAMP DEFAULT (datetime('now', '+9 hours')),
    created_at TIMESTAMP DEFAULT (datetime('now', '+9 hours'))
);
