import os
import sqlite3
from pathlib import Path

from modules.screen_types import TYPES

BASE = Path(__file__).resolve().parent

class DBResultDTO:
    def __init__(self, success: bool, message: str = "", data = None):
        self.success = success
        self.message = message
        self.data = data

def get_db_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(os.getenv('BITMS_DB') or BASE / 'database.db')
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def close_db_connection(conn: sqlite3.Connection) -> None:
    if conn:
        conn.close()


def init_db():
    conn = get_db_connection()
    try:
        conn.executescript((BASE / "schema.sql").read_text(encoding="utf-8"))
        conn.execute("BEGIN IMMEDIATE")
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(login_session)")}
        if "account_id" not in columns:
            conn.execute("ALTER TABLE login_session ADD COLUMN account_id INTEGER REFERENCES account(id)")
            conn.execute("UPDATE login_session SET status='inactive' WHERE status='active'")
        if not conn.execute("SELECT 1 FROM system_config WHERE config_key='shared_playlists_v1'").fetchone():
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='terminal_screen_show'").fetchone():
                _migrate_playlists(conn)
            conn.execute("INSERT INTO system_config(config_key,config_value) VALUES ('shared_playlists_v1','1')")
        conn.commit()
    finally:
        conn.close()


def _migrate_playlists(conn):
    # Retain the legacy tables for reference. Preserve screen IDs for running terminals.
    playlists = {}
    for row in conn.execute("""
        SELECT s.*, p.command, t.name AS terminal_name FROM terminal_screen_show s
        JOIN terminal_screen_preset p ON p.id=s.screen_preset_id
        JOIN terminal t ON t.id=s.terminal_id ORDER BY s.terminal_id, s.order_id, s.id
    """):
        if row['command'] not in TYPES:
            continue
        tid = row['terminal_id']
        if tid not in playlists:
            name = f"{row['terminal_name']} 화면 ({tid})"
            playlists[tid] = conn.execute("INSERT INTO screen_playlist(name) VALUES (?)", (name,)).lastrowid
            conn.execute("INSERT INTO terminal_playlist VALUES (?,?)", (tid, playlists[tid]))
        conn.execute("""
            INSERT INTO playlist_item(id, playlist_id, command, is_active, order_id, desc, value1, value2, value3, value4)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (row['id'], playlists[tid], row['command'], int(row['is_active'] in (1, '1', 'true')),
              row['order_id'], row['desc'] or '', *(row[f'value{i}'] or '' for i in range(1, 5))))


init_db()
