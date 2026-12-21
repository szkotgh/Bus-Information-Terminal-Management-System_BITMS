import base64
import binascii
import json
import os
import secrets
from threading import RLock
from typing import NamedTuple

from flask import g, request
from flask_socketio import emit, join_room, leave_room

from db.domain import session, terminal
from middleware.auth import login_required, socket_token_or_login_required, socket_token_required
from modules.constants import STATUS_ACTIVE
from modules.extensions import socketio
from sockets.latency import SCREEN, forget_probe


NS = SCREEN


class AudioSession(NamedTuple):
    display: str
    key: str
    number: int
    login_id: int
    terminal_id: int
    announcements: bool


# Socket.IO runs in one threaded worker. Serialize room transitions with the
# cached frame so a second viewer never misses an otherwise static image.
lock = RLock()
viewers = {}     # authenticated browser sid -> selected terminal or None
displays = {}    # authenticated display sid -> terminal
latest = {}      # terminal -> last WebP, only while being viewed
audio_displays = set()
announcement_displays = set()
audio_sessions = {}  # viewer sid -> AudioSession
audio_watcher = None


def _expire_audio():
    # Media bypasses BITMS after negotiation. End the direct connection if
    # an administrator revokes access while the screen is still open.
    with lock:
        active = list(audio_sessions.items())
    for viewer, audio in active:
        login = session.get_session_by_id(audio.login_id)
        device = terminal.get_terminal_by_id(audio.terminal_id)
        if all(result.success and result.data['status'] == STATUS_ACTIVE for result in (login, device)):
            continue
        with lock:
            if audio == audio_sessions.get(viewer):
                socketio.server.disconnect(viewer, namespace=NS)


def _watch_audio():
    global audio_watcher
    while True:
        socketio.sleep(10)
        with lock:
            if not audio_sessions:
                audio_watcher = None
                return
        _expire_audio()


def _ice_servers():
    try:
        servers = json.loads(os.getenv('AUDIO_ICE_SERVERS') or '[]')
    except ValueError:
        return []
    return servers if isinstance(servers, list) else []


def _audio_display(tid):
    return next((sid for sid in audio_displays if displays.get(sid) == tid), None)


def _audio_ready(display, to):
    ice = _ice_servers()
    emit('audio_ready', (ice, True) if display in announcement_displays else ice, to=to)


def _listening(display):
    return any(a.announcements and a.display == display for a in audio_sessions.values())


def _stop_audio(viewer):
    audio = audio_sessions.pop(viewer, None)
    if audio and audio.announcements:
        if not _listening(audio.display):
            emit('announcement_listen', False, to=audio.display)
    elif audio:
        emit('audio_stop', audio.key, to=audio.display)


@socketio.on('connect', namespace=NS)
@socket_token_or_login_required
def handle_socket_connect(auth=None):
    with lock:
        if not g.get('terminal'):
            viewers[request.sid] = None
            return
        tid = g.terminal['id']
        displays[request.sid] = tid
        if isinstance(auth, dict) and auth.get('role') == 'display' and auth.get('audio') is True:
            audio_displays.add(request.sid)
            if auth.get('announcements') is True:
                announcement_displays.add(request.sid)
        join_room(f'display:{tid}')
        if tid in viewers.values():
            emit('preview', True)
            emit('stream_online', True, to=f'terminal:{tid}')
            if request.sid in audio_displays:
                _audio_ready(request.sid, f'terminal:{tid}')


def _leave(sid):
    tid = viewers[sid]
    if tid is None:
        return
    _stop_audio(sid)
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
        audio_displays.discard(sid)
        announcement_displays.discard(sid)
        for viewer, audio in list(audio_sessions.items()):
            if audio.display == sid:
                del audio_sessions[viewer]
                emit('audio_answer', {'number': audio.number, 'error': 'offline'}, to=viewer)
                if replacement := _audio_display(tid):
                    _audio_ready(replacement, viewer)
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
        if display := _audio_display(tid):
            _audio_ready(display, sid)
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


def _audio_sdp(sdp, direction):
    if not isinstance(sdp, str) or not 0 < len(sdp) <= 16384:
        return False
    lines = sdp.splitlines()
    media = [line for line in lines if line.startswith('m=')]
    directions = [line for line in lines if line in ('a=sendonly', 'a=sendrecv', 'a=recvonly', 'a=inactive')]
    return len(media) == 1 and media[0].startswith('m=audio ') and directions == ['a=' + direction]


@socketio.on('audio_offer', namespace=NS)
@login_required
def handle_audio_offer(data):
    global audio_watcher
    # Route only between a joined browser and its selected terminal. No audio
    # or SDP is broadcast or stored in the frame cache.
    if not isinstance(data, dict) or type(data.get('number')) is not int:
        return False
    announcements = data.get('announcements') is True
    if not announcements and not _audio_sdp(data.get('sdp'), 'recvonly'):
        return False
    with lock:
        viewer = request.sid
        tid = viewers.get(viewer)
        display = _audio_display(tid) if tid is not None else None
        if not display or (announcements and display not in announcement_displays):
            return False
        previous = audio_sessions.get(viewer)
        if previous and previous.number >= data['number']:
            return False
        _stop_audio(viewer)
        key = secrets.token_hex(16)
        first = announcements and not _listening(display)
        audio_sessions[viewer] = AudioSession(display, key, data['number'], g.session.data['id'], tid, announcements)
        if audio_watcher is None:
            audio_watcher = socketio.start_background_task(_watch_audio)
        if first:
            emit('announcement_listen', True, to=display)
        elif not announcements:
            emit('audio_offer', {'key': key, 'sdp': data['sdp'], 'ice': _ice_servers()}, to=display)
        return True


@socketio.on('announcement_frame', namespace=NS)
@socket_token_required
def handle_announcement_frame(data=None):
    # One bounded 100 ms block for all listeners. Never cache announcements.
    if data is not None:
        if not isinstance(data, dict) or type(data.get('rate')) is not int or not 8000 <= data['rate'] <= 48000:
            return
        pcm = data.get('pcm')
        if not isinstance(pcm, str) or not 0 < len(pcm) <= 12800:
            return
        try:
            size = len(base64.b64decode(pcm, validate=True))
        except ValueError:
            return
        if size % 2 or size > data['rate'] // 5:
            return
        data = {'rate': data['rate'], 'pcm': pcm}
    with lock:
        for viewer, audio in audio_sessions.items():
            if audio.announcements and audio.display == request.sid and audio.terminal_id == g.terminal['id']:
                emit('announcement_frame', (audio.number, data), to=viewer)


@socketio.on('audio_stop', namespace=NS)
@login_required
def handle_audio_stop(number):
    with lock:
        audio = audio_sessions.get(request.sid)
        if audio and audio.number == number:
            _stop_audio(request.sid)


@socketio.on('audio_answer', namespace=NS)
@socket_token_required
def handle_audio_answer(data):
    if not isinstance(data, dict):
        return
    with lock:
        for viewer, audio in list(audio_sessions.items()):
            if audio.display != request.sid or audio.key != data.get('key') or viewers.get(viewer) != g.terminal['id']:
                continue
            if _audio_sdp(data.get('sdp'), 'sendonly'):
                emit('audio_answer', {'number': audio.number, 'sdp': data['sdp']}, to=viewer)
            else:
                _stop_audio(viewer)
                emit('audio_answer', {'number': audio.number, 'error': 'unavailable'}, to=viewer)
            return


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
