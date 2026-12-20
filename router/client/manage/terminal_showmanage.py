from contextlib import closing
import re
import sqlite3

from flask import Blueprint, flash, redirect, render_template, request, url_for

import db
from db.domain import screen_show
from middleware.auth import login_required
from modules.extensions import socketio
from modules.screen_types import TEXT_COLORS, TYPES

bp = Blueprint('terminal_showmanage', __name__, url_prefix='/terminal_showmanage')


def positive(value):
    if not value or not re.fullmatch(r'[1-9][0-9]{0,17}', value):
        raise ValueError("번호, 순서, 시간은 양의 정수로 입력하세요.")
    return int(value)


def item_values(form):
    command = form.get('command')
    if command not in TYPES:
        raise ValueError("화면 종류를 선택하세요.")
    first, second, third, duration = (form.get(f'value{n}', '').strip() for n in range(1, 5))
    if command in ('bus_station_arrival', 'bus_station_weather') and not re.fullmatch(r'[0-9]+', first):
        raise ValueError("버스 정류소 ID를 입력하세요.")
    if command == 'text' and not first:
        raise ValueError("표시할 문구를 입력하세요.")
    if command == 'everline':
        first, second, third = first.upper(), second.upper(), third.upper()
        if not all(re.fullmatch(r'Y1(?:1[0-9]|2[0-4])', v) for v in (first, second, third)):
            raise ValueError("역 코드 3개를 Y110~Y124 범위로 입력하세요.")
    if command in ('bus_station_arrival', 'text'):
        third = str(positive(third or '1'))
    if not TYPES[command][2]:
        second = ''
    if not TYPES[command][3]:
        third = ''
    desc = form.get('desc', '').strip() or TYPES[command][0]
    return (command, form.get('is_active') == '1', positive(form.get('order_id')), desc,
            first, second, third, str(positive(duration or '5')))


def change(conn, form, notifications):
    action = form.get('action')
    if action in ('create', 'rename'):
        name = form.get('name', '').strip()
        if not name:
            raise ValueError("프리셋 이름을 입력하세요.")
        if action == 'create':
            return screen_show.create(conn, name), "화면 프리셋을 만들었습니다."
    pid = positive(form.get('playlist_id'))
    preset = conn.execute("SELECT * FROM screen_playlist WHERE id=?", (pid,)).fetchone()
    if not preset:
        raise ValueError("프리셋을 다시 선택하세요.")
    if action == 'copy':
        return screen_show.duplicate(conn, preset), "프리셋을 복사했습니다. 사용할 단말기를 지정하세요."
    if action == 'copy_item':
        item_id = positive(form.get('item_id'))
        values = item_values(form) if 'command' in form else None
        new_id = screen_show.copy_item(conn, pid, item_id, values)
        return pid, f"원본 바로 다음에 화면을 복사했습니다. (새 ID {new_id})"
    if action == 'rename':
        conn.execute("UPDATE screen_playlist SET name=? WHERE id=?", (name, pid))
        return pid, "프리셋 이름을 변경했습니다."
    if action == 'delete':
        if conn.execute("SELECT 1 FROM terminal_playlist WHERE playlist_id=?", (pid,)).fetchone():
            raise ValueError("사용 중인 프리셋입니다. 단말기 지정을 먼저 해제하세요.")
        conn.execute("DELETE FROM screen_playlist WHERE id=?", (pid,))
        return None, "프리셋을 삭제했습니다."
    if action == 'assign':
        ids = {positive(tid) for tid in form.getlist('terminal_id')}
        affected = screen_show.assign(conn, pid, ids)
        notifications.update(screen_show.publish(conn, affected))
        return pid, f"단말기 {len(ids)}대에 지정했습니다." if ids else "단말기 지정을 해제했습니다."
    if action == 'publish':
        ids = screen_show.assigned_ids(conn, pid)
        if not ids:
            raise ValueError("이 프리셋에 지정된 단말기가 없습니다.")
        notifications.update(screen_show.publish(conn, ids))
        return pid, f"단말기 {len(ids)}대에 화면 갱신을 요청했습니다."
    if action == 'sample':
        screen_show.add_sample(conn, pid)
        return pid, "고진역입구 샘플 화면 4개를 추가했습니다."
    if action == 'save':
        item_id = positive(form['item_id']) if form.get('item_id') else None
        screen_show.save_item(conn, pid, item_id, item_values(form))
        return pid, "화면을 저장했습니다."
    if action == 'remove':
        if not conn.execute("DELETE FROM playlist_item WHERE id=? AND playlist_id=?",
                            (positive(form.get('item_id')), pid)).rowcount:
            raise ValueError("프리셋에 해당 화면이 없습니다.")
        return pid, "화면을 삭제했습니다."
    if action in ('up', 'down'):
        screen_show.move_item(conn, pid, positive(form.get('item_id')), -1 if action == 'up' else 1)
        return pid, "재생 순서를 변경했습니다."
    raise ValueError("작업을 확인하세요.")


@bp.get('')
@login_required
def index():
    return render_template('manage/terminal/manage_screen_show.html', title='화면 관리 · BITMS', types=TYPES,
                           text_colors=TEXT_COLORS, **screen_show.management_view(request.args.get('preset', type=int)))


@bp.post('')
@login_required
def update():
    notifications = {}
    try:
        with closing(db.get_db_connection()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            pid, message = change(conn, request.form, notifications)
    except (ValueError, sqlite3.IntegrityError) as error:
        message = str(error) if isinstance(error, ValueError) else "같은 이름의 프리셋이 있습니다."
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return {'message': message}, 400
        flash(message, 'error')
        return redirect(url_for('.index', preset=request.form.get('playlist_id', type=int)), 303)
    # Emit only after the new revision and assignments have committed.
    if socketio.server is not None:
        for tid, revision in notifications.items():
            socketio.emit('reload_screens', {'revision': revision}, to=f'device:{tid}', namespace='/terminal')
    destination = url_for('.index', preset=pid)
    if (request.headers.get('X-Requested-With') == 'XMLHttpRequest'
            and request.form.get('action') == 'save' and request.form.get('item_id')):
        return {'location': destination, 'prompt': True}
    flash(message, 'success')
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return {'location': destination}
    return redirect(destination, 303)
