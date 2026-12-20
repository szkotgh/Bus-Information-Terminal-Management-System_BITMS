from flask_socketio import SocketIO
from flask_wtf.csrf import CSRFProtect

socketio: SocketIO = SocketIO()
csrf: CSRFProtect = CSRFProtect()


