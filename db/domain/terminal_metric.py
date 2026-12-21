"""Numeric daemon samples, timestamped by BITMS in Unix seconds."""
from contextlib import closing
from math import gcd
import time

import db


# Use the same number of time buckets at every zoom level.
HOUR = 3600
DAY = 24 * HOUR
KST = 9 * HOUR
POINT_COUNT = 300
INTERVALS = {window: window // POINT_COUNT for window in (300, HOUR, 3 * HOUR, DAY, 7 * DAY, 30 * DAY)}
# Both long windows can be assembled from aligned 288-second checkpoints.
ARCHIVE_STEP = gcd(INTERVALS[7 * DAY], INTERVALS[30 * DAY])


def _number(value, low=0, high=100):
    if type(value) in (int, float) and low <= value <= high:
        return value
    return None


def _usage(hardware, name):
    total = _number(hardware.get('total_' + name), 1, 2**63 - 1)
    used = _number(hardware.get('used_' + name), 0, total or 0)
    if total and used is not None:
        return round(used / total * 100, 2)
    return None


def sample(report):
    hardware = report['hardware_info'] if isinstance(report['hardware_info'], dict) else {}
    audio = report['audio_info'] if isinstance(report['audio_info'], dict) else {}
    volume = audio.get('volume')
    if isinstance(volume, str) and len(volume) <= 3 and volume.isdecimal():
        volume = int(volume)
    cores = hardware.get('cpu_usages')
    values = [v for v in cores if _number(v) is not None] if isinstance(cores, list) else []
    return {
        'ts': int(time.time()),
        'cpu': round(sum(values) / len(values), 2) if values else None,
        'temperature': _number(hardware.get('cpu_temp'), -100, 200),
        'memory': _usage(hardware, 'memory'),
        'disk': _usage(hardware, 'disk'),
        'volume': _number(volume),
    }


def save(terminal_id, point):
    # Multiple reports in one second replace that second's sample only.
    params = dict(point, id=terminal_id, bucket=(point['ts'] + KST) // ARCHIVE_STEP)
    with closing(db.get_db_connection()) as conn, conn:
        conn.execute('DELETE FROM terminal_metric WHERE ts < ?', (point['ts'] - DAY,))
        conn.execute('DELETE FROM terminal_metric_archive WHERE ts < ?', (point['ts'] - 30 * DAY,))
        conn.execute("""
            INSERT OR REPLACE INTO terminal_metric (terminal_id, ts, cpu, temperature, memory, disk, volume)
            VALUES (:id, :ts, :cpu, :temperature, :memory, :disk, :volume)
        """, params)
        conn.execute("""
            INSERT INTO terminal_metric_archive (terminal_id, bucket, ts, cpu, temperature, memory, disk, volume)
            VALUES (:id, :bucket, :ts, :cpu, :temperature, :memory, :disk, :volume)
            ON CONFLICT(terminal_id, bucket) DO UPDATE SET
                ts=:ts, cpu=:cpu, temperature=:temperature, memory=:memory, disk=:disk, volume=:volume
            WHERE ts <= :ts
        """, params)
        conn.execute("""
            INSERT INTO terminal_last_seen (terminal_id, ts) VALUES (:id, :ts)
            ON CONFLICT(terminal_id) DO UPDATE SET ts=MAX(ts, :ts)
        """, params)


def last_seen(terminal_id):
    with closing(db.get_db_connection()) as conn:
        row = conn.execute('SELECT ts FROM terminal_last_seen WHERE terminal_id=?', (terminal_id,)).fetchone()
        return row['ts'] if row else None


def history(terminal_id, window):
    now = int(time.time())
    step = INTERVALS[window]
    archive = window > DAY
    table = 'terminal_metric_archive' if archive else 'terminal_metric'
    # Count the ongoing interval once, including when now is exactly on a boundary.
    start = now - (now + KST) % step - (POINT_COUNT - 1) * step
    with closing(db.get_db_connection()) as conn:
        # SQLite returns the other columns from the row containing the single MAX.
        # Each terminal has at most one sample at a given timestamp.
        rows = conn.execute(f"""
            SELECT MAX(ts) AS ts, cpu, temperature, memory, disk, volume FROM {table}
            WHERE terminal_id = :id AND ts BETWEEN :start AND :now
            GROUP BY (ts + :offset) / :step ORDER BY MAX(ts)
        """, {'id': terminal_id, 'start': start, 'now': now, 'step': step, 'offset': KST})
        return {'now': now, 'step': step, 'offset': KST, 'points': [dict(row) for row in rows]}
