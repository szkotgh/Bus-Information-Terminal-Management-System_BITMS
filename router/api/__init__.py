from flask import Blueprint, Response, g, request
from db.domain import screen_show
from modules import BusAPI, speech
from modules.providers import ProviderError
import modules.utils as utils
from middleware.auth import terminal_auth_token_required
from modules.extensions import csrf
from . import terminal, bus, everline, weather

bp = Blueprint('api', __name__, url_prefix='/api')
bp.register_blueprint(terminal.bp)
bp.register_blueprint(bus.bp)
bp.register_blueprint(everline.bp)
bp.register_blueprint(weather.bp)

csrf.exempt(bp)

@bp.post('/tts/arrival')
@terminal_auth_token_required
def arrival_speech():
    data = request.get_json(silent=True)
    station_name = label = ''
    if isinstance(data, dict) and 'screenId' in data:
        screen_id = data.pop('screenId')
        if type(screen_id) is not int or not 0 < screen_id < 2**63:
            raise ProviderError('안내 화면 ID를 확인하세요.', 400)
        result = screen_show.get_screen_show_by_id(screen_id)
        screen = result.data if result.success else None
        if (not screen or screen['terminal_id'] != g.terminal.data['id'] or not screen['is_active']
                or screen.get('preset_info', {}).get('command') != 'bus_station_arrival'):
            raise ProviderError('단말기의 활성 버스 화면을 확인하세요.', 404)
        station = BusAPI.station_info(screen['value1'].strip())
        station_name = (station.get('stationName') or '').strip()
        if not station_name:
            raise ProviderError('정류소 이름을 확인하세요.')
        label = (screen['value2'] or '').strip()
    wav = speech.arrival_audio(data, station_name, label)
    return Response(wav, mimetype='audio/wav', headers={'Cache-Control': 'private, no-store'})


@bp.route('', methods=['GET'])
@terminal_auth_token_required
def index():
    return utils.ResultDTO(code=200, message=f"Terminal Authenticated", data=dict(g.terminal.data)).to_response()
