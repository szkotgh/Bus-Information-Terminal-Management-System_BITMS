"""On-demand, per-connection Socket.IO round trips for both terminal views."""
from threading import Lock
from time import monotonic

from flask import request
from flask_socketio import rooms

from middleware.auth import login_required
from modules.extensions import socketio


SCREEN = '/terminal/livescreen'
lock = Lock()
pending = set()


def forget_probe():
    with lock:
        pending.discard(request.sid)


def _probe(namespace, sid, destination, link):
    # Keep at most one outstanding ACK per peer, including older daemons
    # that do not understand probes. A disconnect clears Socket.IO's ACKs.
    with lock:
        if sid in pending:
            return
        pending.add(sid)
    start = monotonic()

    def received(*reply):
        elapsed = (monotonic() - start) * 1000
        with lock:
            if sid not in pending:
                return
            pending.remove(sid)
        if elapsed > 5000:
            return
        # New displays time their own outbound request. Python Socket.IO
        # daemons and older displays return an empty transport ACK instead.
        ms = reply[0] if link == 't2s' and reply else elapsed
        if type(ms) in (float, int) and 0 <= ms <= 5000:
            socketio.emit('link_ping', {'link': link, 'ms': round(ms, 1)},
                          to=destination, namespace=namespace)

    socketio.server.emit('latency_probe', namespace=namespace, to=sid, callback=received)


@socketio.on('measure_links', namespace=SCREEN)
@socketio.on('measure_links', namespace='/terminal')
@login_required
def measure_links():
    namespace = request.namespace
    viewer, device = ('terminal', 'display') if namespace == SCREEN else ('monitor', 'daemon')
    room = next((r for r in rooms() if r.startswith(viewer + ':')), None)
    if not room:
        return
    _probe(namespace, request.sid, request.sid, 's2c')
    target = device + ':' + room.split(':')[1]
    for sid, _ in socketio.server.manager.get_participants(namespace, target):
        _probe(namespace, sid, room, 't2s')
        break
