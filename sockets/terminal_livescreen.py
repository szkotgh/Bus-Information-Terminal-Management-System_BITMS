import base64
import binascii
from threading import RLock

from flask import g, request
from flask_socketio import emit, join_room, leave_room

from middleware.auth import login_required, socket_token_or_login_required, socket_token_required
from modules.extensions import socketio
from sockets.latency import SCREEN, forget_probe


NS = SCREEN
# Socket.IO runs in one threaded worker. Serialize room transitions with the
# cached frame so a second viewer never misses an otherwise static image.
lock = RLock()
viewers = {}     # authenticated browser sid -> selected terminal or None
displays = {}    # authenticated display sid -> terminal
latest = {}      # terminal -> last WebP, only while being viewed


@socketio.on('connect', namespace=NS)
@socket_token_or_login_required
def handle_socket_connect(auth=None):
    with lock:
        if not g.get('terminal'):
            viewers[request.sid] = None
            return
        tid = g.terminal['id']
        displays[request.sid] = tid
        join_room(f'display:{tid}')
        if tid in viewers.values():
            emit('preview', True)
            emit('stream_online', True, to=f'terminal:{tid}')


def _leave(sid):
    tid = viewers[sid]
    if tid is None:
        return
    viewers[sid] = None
    leave_room(f'terminal:{tid}', sid=sid)
    if tid not in viewers.values():
        latest.pop(tid, None)
        emit('preview', False, to=f'display:{tid}')


@socketio.on('disconnect', namespace=NS)
def handle_socket_disconnect(reason=None):
    forget_probe()
    with lock:
        sid = request.sid
        if sid in viewers:
            _leave(sid)
            del viewers[sid]
        tid = displays.pop(sid, None)
        if tid is not None and tid not in displays.values():
            latest.pop(tid, None)
            emit('stream_online', False, to=f'terminal:{tid}')


@socketio.on('terminal_ping', namespace=NS)
def handle_terminal_ping():
    return request.sid in displays


@socketio.on('join_terminal', namespace=NS)
@login_required
def handle_join_terminal(terminal_id):
    try:
        tid = int(terminal_id)
    except (ValueError, TypeError):
        emit('error', {'message': 'invalid terminal id'})
        return

    with lock:
        sid = request.sid
        if sid not in viewers or viewers[sid] == tid:
            return
        _leave(sid)
        first = tid not in viewers.values()
        viewers[sid] = tid
        join_room(f'terminal:{tid}')
        emit('stream_online', tid in displays.values())
        if first:
            emit('preview', True, to=f'display:{tid}')
        elif tid in latest:
            emit('livescreen', latest[tid])


@socketio.on('leave_terminal', namespace=NS)
@login_required
def handle_leave_terminal(terminal_id=None):
    with lock:
        sid = request.sid
        if sid in viewers and (terminal_id is None or str(viewers[sid]) == str(terminal_id)):
            _leave(sid)


@socketio.on('frame', namespace=NS)
@socket_token_required
def handle_frame(data):
    with lock:
        tid = displays.get(request.sid)
        if tid != g.terminal['id'] or tid not in viewers.values():
            return
        screen = data.get('screen') if isinstance(data, dict) else None
        if not screen or not isinstance(screen, str):
            return
        try:
            image = base64.b64encode(binascii.unhexlify(screen)).decode('ascii')
        except (binascii.Error, ValueError):
            return
        latest[tid] = image
        emit('livescreen', image, to=f'terminal:{tid}')
