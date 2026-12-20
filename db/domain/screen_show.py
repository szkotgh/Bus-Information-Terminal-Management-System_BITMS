"""Shared playlists and the terminal-specific projection used by BITP."""
from contextlib import closing
import json
import sqlite3

import db
from modules.screen_types import preset_info


def management_view(selected):
    with closing(db.get_db_connection()) as conn:
        playlists = conn.execute("""
            SELECT p.*, COUNT(i.id) AS total,
                (SELECT COUNT(*) FROM terminal_playlist a WHERE a.playlist_id=p.id) AS devices
            FROM screen_playlist p LEFT JOIN playlist_item i ON i.playlist_id=p.id
            GROUP BY p.id ORDER BY p.id
        """).fetchall()
        current = next((p for p in playlists if p['id'] == selected), playlists[0] if playlists else None)
        items = conn.execute("""
            SELECT * FROM playlist_item WHERE playlist_id=? ORDER BY order_id, id
        """, (current['id'],)).fetchall() if current else []
        terminals = conn.execute("""
            SELECT t.id,t.name,p.id AS playlist_id,p.name AS playlist_name
            FROM terminal t LEFT JOIN terminal_playlist a ON a.terminal_id=t.id
            LEFT JOIN screen_playlist p ON p.id=a.playlist_id ORDER BY t.name,t.id
        """).fetchall()
    return dict(playlists=playlists, current=current, items=[dict(i) for i in items], terminals=terminals)


def _active_screens(conn, terminal_id):
    rows = conn.execute("""
        SELECT i.*, a.terminal_id FROM terminal_playlist a
        JOIN playlist_item i ON i.playlist_id=a.playlist_id
        WHERE a.terminal_id=? AND i.is_active=1
        ORDER BY i.order_id, i.id
    """, (terminal_id,))
    return [dict(row, preset_info=preset_info(row['command'])) for row in rows]


def active_screens(terminal_id):
    with closing(db.get_db_connection()) as conn:
        return _active_screens(conn, terminal_id)


def _revision(conn, terminal_id):
    row = conn.execute("SELECT revision FROM terminal_deployment WHERE terminal_id=?", (terminal_id,)).fetchone()
    return row['revision'] if row else 0


def deployment(terminal_id, *, start):
    # An ordinary status check must never apply a saved edit to a running device.
    with closing(db.get_db_connection()) as conn, conn:
        if not start:
            return {'revision': _revision(conn, terminal_id)}
        conn.execute('BEGIN IMMEDIATE')
        screens = _active_screens(conn, terminal_id)
        context = {s['id']: [s['value1'], s['value2']] for s in screens if s['command'] == 'bus_station_arrival'}
        conn.execute("""
            INSERT INTO terminal_deployment(terminal_id,voice_context) VALUES (?,?)
            ON CONFLICT(terminal_id) DO UPDATE SET voice_context=excluded.voice_context
        """, (terminal_id, json.dumps(context, ensure_ascii=False)))
        return {'revision': _revision(conn, terminal_id), 'screens': screens}


def voice_context(terminal_id, screen_id):
    # A saved station or direction stays pending for speech as well as the display.
    with closing(db.get_db_connection()) as conn:
        row = conn.execute("SELECT voice_context FROM terminal_deployment WHERE terminal_id=?", (terminal_id,)).fetchone()
        if row and row['voice_context'] is not None:
            return json.loads(row['voice_context']).get(str(screen_id))
        # Older terminals do not register a startup snapshot.
        for screen in _active_screens(conn, terminal_id):
            if screen['id'] == screen_id and screen['command'] == 'bus_station_arrival':
                return screen['value1'], screen['value2']


def assigned_ids(conn, playlist_id):
    return {row[0] for row in conn.execute(
        "SELECT terminal_id FROM terminal_playlist WHERE playlist_id=?", (playlist_id,))}


def publish(conn, terminal_ids):
    conn.executemany("""
        INSERT INTO terminal_deployment(terminal_id,revision) VALUES (?,1)
        ON CONFLICT(terminal_id) DO UPDATE SET revision=revision+1
    """, [(tid,) for tid in terminal_ids])
    return {tid: _revision(conn, tid) for tid in terminal_ids}


def create(conn, name):
    try:
        return conn.execute("INSERT INTO screen_playlist(name) VALUES (?)", (name,)).lastrowid
    except sqlite3.IntegrityError:
        raise ValueError("같은 이름의 프리셋이 있습니다.") from None


def duplicate(conn, source):
    base = source['name'] + ' 복사본'
    name = base
    number = 2
    while conn.execute("SELECT 1 FROM screen_playlist WHERE name=?", (name,)).fetchone():
        name = f'{base} {number}'
        number += 1
    new_id = create(conn, name)
    conn.execute("""
        INSERT INTO playlist_item(playlist_id,command,is_active,order_id,desc,value1,value2,value3,value4)
        SELECT ?,command,is_active,order_id,desc,value1,value2,value3,value4
        FROM playlist_item WHERE playlist_id=? ORDER BY order_id,id
    """, (new_id, source['id']))
    return new_id


def assign(conn, playlist_id, terminal_ids):
    current = assigned_ids(conn, playlist_id)
    conn.executemany("DELETE FROM terminal_playlist WHERE terminal_id=? AND playlist_id=?",
                     [(tid, playlist_id) for tid in current - terminal_ids])
    try:
        conn.executemany("""
            INSERT INTO terminal_playlist(terminal_id,playlist_id) VALUES (?,?)
            ON CONFLICT(terminal_id) DO UPDATE SET playlist_id=excluded.playlist_id
        """, [(tid, playlist_id) for tid in terminal_ids - current])
    except sqlite3.IntegrityError:
        raise ValueError("삭제된 단말기가 있습니다. 새로고침 후 다시 시도하세요.") from None
    conn.executemany("UPDATE terminal_deployment SET voice_context=NULL WHERE terminal_id=?",
                     [(tid,) for tid in current ^ terminal_ids])
    return current | terminal_ids


def save_item(conn, playlist_id, item_id, values):
    if item_id is None:
        return conn.execute("""
            INSERT INTO playlist_item(command,is_active,order_id,desc,value1,value2,value3,value4,playlist_id)
            VALUES (?,?,?,?,?,?,?,?,?)
        """, (*values, playlist_id)).lastrowid
    elif not conn.execute("""
            UPDATE playlist_item SET command=?,is_active=?,order_id=?,desc=?,value1=?,value2=?,value3=?,value4=?
            WHERE playlist_id=? AND id=?
    """, (*values, playlist_id, item_id)).rowcount:
        raise ValueError("프리셋에 해당 화면이 없습니다.")


def copy_item(conn, playlist_id, item_id, values=None):
    source = conn.execute("SELECT * FROM playlist_item WHERE playlist_id=? AND id=?",
                          (playlist_id, item_id)).fetchone()
    if not source:
        raise ValueError("프리셋에 해당 화면이 없습니다.")

    # Shift only the rows that need space, preserving gaps and the order of tied rows.
    order = source['order_id'] + 1
    following = conn.execute("""
        SELECT id, order_id FROM playlist_item
        WHERE playlist_id=? AND (order_id, id) > (?, ?) ORDER BY order_id, id
    """, (playlist_id, source['order_id'], item_id)).fetchall()
    for position, row in enumerate(following, order + 1):
        if row['order_id'] >= position:
            break
        conn.execute("UPDATE playlist_item SET order_id=? WHERE id=?", (position, row['id']))

    if values is None:
        values = tuple(source[key] for key in ('command', 'is_active', 'order_id', 'desc',
                                               'value1', 'value2', 'value3', 'value4'))
    command, active, _, *content = values
    return save_item(conn, playlist_id, None, (command, active, order, *content))


def move_item(conn, playlist_id, item_id, direction):
    ids = [row[0] for row in conn.execute(
        "SELECT id FROM playlist_item WHERE playlist_id=? ORDER BY order_id,id", (playlist_id,))]
    if item_id not in ids:
        raise ValueError("프리셋에 해당 화면이 없습니다.")
    pos = ids.index(item_id)
    target = pos + direction
    if 0 <= target < len(ids):
        ids[pos], ids[target] = ids[target], ids[pos]
        conn.executemany("UPDATE playlist_item SET order_id=? WHERE id=?", enumerate(ids, 1))


def add_sample(conn, playlist_id):
    if conn.execute("SELECT 1 FROM playlist_item WHERE playlist_id=?", (playlist_id,)).fetchone():
        raise ValueError("화면이 없는 프리셋에만 샘플을 추가할 수 있습니다.")
    screens = [
        ("bus_station_arrival", "고진역입구 버스정보", "228000319", "무수막 방면", "3", "5"),
        ("bus_station_weather", "고진역입구 날씨정보", "228000319", "", "", "7"),
        ("everline", "중앙시장-고진-보평", "Y120", "Y121", "Y122", "10"),
        ("text", "테스트텍스트 출력", r"fm;co;테스트\n테스트", "", "2", "10"),
    ]
    for order, (command, *params) in enumerate(screens, 1):
        save_item(conn, playlist_id, None, (command, True, order, *params))
