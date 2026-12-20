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

CREATE TABLE IF NOT EXISTS terminal_screen_preset (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    command TEXT NOT NULL UNIQUE,
    desc TEXT DEFAULT '',
    value1_desc TEXT DEFAULT '미사용',
    value2_desc TEXT DEFAULT '미사용',
    value3_desc TEXT DEFAULT '미사용',
    value4_desc TEXT DEFAULT '미사용',
    created_at TIMESTAMP DEFAULT (datetime('now', '+9 hours'))
);

CREATE TABLE IF NOT EXISTS terminal_screen_show (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    terminal_id INTEGER NOT NULL,
    screen_preset_id INTEGER NOT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    order_id INTEGER NOT NULL,
    desc TEXT DEFAULT '',
    value1 TEXT DEFAULT NULL,
    value2 TEXT DEFAULT NULL,
    value3 TEXT DEFAULT NULL,
    value4 TEXT DEFAULT NULL,
    created_at TIMESTAMP DEFAULT (datetime('now', '+9 hours')),
    FOREIGN KEY (terminal_id) REFERENCES terminal(id) ON DELETE CASCADE,
    FOREIGN KEY (screen_preset_id) REFERENCES terminal_screen_preset(id) ON DELETE CASCADE
);

-- CREATE TABLE IF NOT EXISTS terminal_status (
--     terminal_id INTEGER NOT NULL,
--     ...
--     created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

--     PRIMARY KEY (terminal_id),
--     FOREIGN KEY (terminal_id) REFERENCES terminal(id) ON DELETE CASCADE
-- );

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
