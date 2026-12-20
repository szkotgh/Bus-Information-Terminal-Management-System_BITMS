from flask import Blueprint
from . import terminal, station, terminal_livescreen, session, terminal_status, terminal_showmanage, swagger, password, audio_files

bp = Blueprint('manage', __name__, url_prefix='/manage')
bp.register_blueprint(audio_files.bp)
bp.register_blueprint(session.bp)
bp.register_blueprint(terminal.bp)
bp.register_blueprint(terminal_livescreen.bp)
bp.register_blueprint(terminal_showmanage.bp)
bp.register_blueprint(terminal_status.bp)
bp.register_blueprint(station.bp)
bp.register_blueprint(swagger.bp)
bp.register_blueprint(password.bp)
