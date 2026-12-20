from flask import Blueprint, request
from middleware.auth import terminal_auth_token_required
from modules import weather as kma
from modules.BusAPI import station_info
from modules.utils import ResultDTO

bp = Blueprint('weather', __name__, url_prefix='/weather')


@bp.get('')
def index():
    return ResultDTO(200, 'Weather API Endpoint').to_response()


@bp.get('/weather')
@terminal_auth_token_required
def weather():
    station_id = request.args.get('stationId')
    if station_id:
        if not station_id.isdecimal():
            return ResultDTO(400, '정류소 ID를 확인하세요.').to_response()
        station = station_info(station_id)
        try:
            lon, lat = float(station['x']), float(station['y'])
        except (KeyError, ValueError, TypeError):
            return ResultDTO(502, '정류소 좌표가 없습니다.').to_response()
    else:
        lon, lat = request.args.get('x', type=float), request.args.get('y', type=float)
        if lon is None or lat is None:
            return ResultDTO(400, 'stationId 또는 경도(x), 위도(y)가 필요합니다.').to_response()
    result = kma.weather(lon, lat)
    if station_id:
        result['stationName'] = station.get('stationName')
    return ResultDTO(200, 'OK', result).to_response()


@bp.get('/airpollution')
@terminal_auth_token_required
def airpollution():
    return ResultDTO(200, 'OK', kma.air(request.args.get('stationName', '').strip())).to_response()
