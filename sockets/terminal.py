import json
import sqlite3

from flask import current_app, request, g
from flask_socketio import emit, join_room, leave_room, rooms

from db.domain import terminal, terminal_metric
from modules.extensions import socketio
from sockets.latency import forget_probe
from middleware.auth import login_required, socket_token_required, socket_token_or_login_required


# The standalone daemon uses the original token-only handshake. A display
# subscribes to deployment signals but never supplies device status.
display_sids = set()


@socketio.on('connect', namespace='/terminal')
@socket_token_or_login_required
def handle_socket_connect(auth=None):
    terminal = g.get('terminal')
    if terminal:
        join_room(f"device:{terminal['id']}")
        if isinstance(auth, dict) and auth.get('role') == 'display':
            display_sids.add(request.sid)


@socketio.on('disconnect', namespace='/terminal')
def handle_socket_disconnect(reason=None):
    forget_probe()
    display_sids.discard(request.sid)


@socketio.on('join_terminal', namespace='/terminal')
@login_required
def handle_join_terminal(terminal_id, with_metrics=False):
    try:
        tid = int(terminal_id)
    except (ValueError, TypeError, OverflowError):
        emit('error', {'message': 'invalid terminal id'})
        return False
    device = terminal.get_terminal_by_id(tid)
    if not device.success or device.data['status'] != 'active':
        emit('error', {'message': 'unavailable terminal'})
        return False
    room = f"monitor:{tid}" if with_metrics else f"terminal:{tid}"
    for previous in rooms():
        if previous.startswith(('terminal:', 'monitor:')):
            leave_room(previous)
    join_room(room)
    emit('info', {'message': f'joined {room}'})
    if with_metrics:
        return {'last_seen': terminal_metric.last_seen(tid)}
    return True


@socketio.on('leave_terminal', namespace='/terminal')
@login_required
def handle_leave_terminal(terminal_id=None):
    for room in rooms():
        if room.startswith(('terminal:', 'monitor:')) and (terminal_id is None or room.split(':')[1] == str(terminal_id)):
            leave_room(room)
    emit('info', {'message': 'left terminal rooms'})


@socketio.on('status_history', namespace='/terminal')
@login_required
def handle_status_history(terminal_id, window):
    if type(terminal_id) is not int or f'monitor:{terminal_id}' not in rooms():
        return False
    if type(window) is not int or window not in terminal_metric.INTERVALS:
        return False
    device = terminal.get_terminal_by_id(terminal_id)
    if not device.success or device.data['status'] != 'active':
        return False
    return terminal_metric.history(terminal_id, window)


@socketio.on('status', namespace='/terminal')
@socket_token_required
def handle_socket_status(status):
    if request.sid in display_sids or not isinstance(status, str):
        return
    try:
        report = json.loads(status)
    except (ValueError, RecursionError):
        return
    # Ignore the service-only heartbeat sent by older BITP versions.
    if not isinstance(report, dict) or not {'hardware_info', 'network_info', 'service_info', 'audio_info'} <= report.keys():
        return
    terminal_id = g.terminal['id']
    daemon_room = f'daemon:{terminal_id}'
    if daemon_room not in rooms():
        leave_room(f'device:{terminal_id}')
        join_room(daemon_room)
    point = terminal_metric.sample(report)
    try:
        terminal_metric.save(terminal_id, point)
    except sqlite3.Error:
        current_app.logger.exception('Failed to store terminal %s metrics', terminal_id)
    # Preserve the original one-argument event for existing clients.
    emit('device_status', status, to=f'terminal:{terminal_id}')
    emit('device_status', (status, point), to=f'monitor:{terminal_id}')


@socketio.on('command', namespace='/terminal')
@login_required
def handle_socket_command(data):
    command = data.get('command')
    terminal_id = data.get('terminal_id')
    if not command or not isinstance(terminal_id, int):
        emit('error', {'message': 'invalid command data'})
        return
    emit('command', command, to=f'daemon:{terminal_id}')
