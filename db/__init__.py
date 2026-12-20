import os
import sqlite3
from pathlib import Path

BASE = Path(__file__).resolve().parent
BUS_LABEL = '정류소 부가명 또는 방면 (화면·음성 안내, 선택)'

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
        # Seed only once. Later edits and deletions by administrators must survive restarts.
        if not conn.execute("SELECT 1 FROM system_config WHERE config_key='preset_seed_v1'").fetchone():
            conn.executemany("""
                INSERT OR IGNORE INTO terminal_screen_preset
                    (name, command, value1_desc, value2_desc, value3_desc, value4_desc)
                VALUES (?, ?, ?, ?, ?, '표시시간(초)')
            """, [
                ("버스정류소 도착정보표시", "bus_station_arrival", "정류소ID (stationId)", BUS_LABEL, "표시반복횟수"),
                ("버스정류소 날씨정보표시", "bus_station_weather", "정류소ID (stationId)", "미사용", "미사용"),
                ("에버라인 정보표시", "everline", "표시역1 (예: Y120)", "표시역2 (예: Y121)", "표시역3 (예: Y122)"),
                ("텍스트 정보표시", "text", r"표시할 텍스트 (\n으로 줄바꿈)", "미사용", "표시반복횟수"),
            ])
            conn.execute("INSERT INTO system_config (config_key,config_value) VALUES ('preset_seed_v1','1')")
        if not conn.execute("SELECT 1 FROM system_config WHERE config_key='bus_value2_v1'").fetchone():
            conn.execute("""
                UPDATE terminal_screen_preset SET value2_desc=?
                WHERE command='bus_station_arrival' AND COALESCE(TRIM(value2_desc), '') IN ('', '미사용')
            """, (BUS_LABEL,))
            conn.execute("INSERT INTO system_config (config_key,config_value) VALUES ('bus_value2_v1','1')")
        conn.commit()
    finally:
        conn.close()


init_db()
