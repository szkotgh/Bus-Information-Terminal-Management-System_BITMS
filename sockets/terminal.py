import json

from flask import request, g
from flask_socketio import emit, join_room, leave_room, rooms

from modules.extensions import socketio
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
    display_sids.discard(request.sid)


@socketio.on('join_terminal', namespace='/terminal')
@login_required
def handle_join_terminal(terminal_id):
    try:
        room = f"terminal:{int(terminal_id)}"
    except (ValueError, TypeError):
        emit('error', {'message': 'invalid terminal id'})
        return
    for previous in rooms():
        if previous.startswith('terminal:'):
            leave_room(previous)
    join_room(room)
    emit('info', {'message': f'joined {room}'})


@socketio.on('leave_terminal', namespace='/terminal')
@login_required
def handle_leave_terminal(terminal_id=None):
    for room in rooms():
        if room.startswith('terminal:') and (terminal_id is None or room == f'terminal:{terminal_id}'):
            leave_room(room)
    emit('info', {'message': 'left terminal rooms'})


@socketio.on('status', namespace='/terminal')
@socket_token_required
def handle_socket_status(status):
    if request.sid in display_sids or not isinstance(status, str):
        return
    try:
        report = json.loads(status)
    except ValueError:
        return
    # Ignore the service-only heartbeat sent by older BITP versions.
    if not isinstance(report, dict) or not {'hardware_info', 'network_info', 'service_info', 'audio_info'} <= report.keys():
        return
    terminal_id = g.terminal['id']
    daemon_room = f'daemon:{terminal_id}'
    if daemon_room not in rooms():
        leave_room(f'device:{terminal_id}')
        join_room(daemon_room)
    emit('device_status', status, to=f'terminal:{terminal_id}')


@socketio.on('command', namespace='/terminal')
@login_required
def handle_socket_command(data):
    command = data.get('command')
    terminal_id = data.get('terminal_id')
    if not command or not isinstance(terminal_id, int):
        emit('error', {'message': 'invalid command data'})
        return
    emit('command', command, to=f'daemon:{terminal_id}')
