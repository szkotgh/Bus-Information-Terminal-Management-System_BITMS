from flask import Blueprint, request
from middleware.auth import terminal_auth_token_required
from modules import BusAPI
from modules.providers import ProviderError
from modules.utils import ResultDTO

bp = Blueprint('bus', __name__, url_prefix='/bus')


def required(field):
    value = request.args.get(field, '').strip()
    if not value or (field != 'keyword' and not value.isdecimal()):
        raise ProviderError(f'{field} 값을 확인하세요.', 400)
    return value


@bp.get('')
def index():
    return ResultDTO(200, 'Bus API Endpoint').to_response()


@bp.get('/getBusStation')
@terminal_auth_token_required
def get_bus_station():
    if 'stationId' in request.args:
        data = [BusAPI.station_info(required('stationId'))]
    else:
        data = BusAPI.search_bus_station(required('keyword'))
    return ResultDTO(200, 'OK', data).to_response()


@bp.get('/getBusStationRoute')
@terminal_auth_token_required
def get_bus_station_route():
    return ResultDTO(200, 'OK', BusAPI.get_station_bus_route_list(required('stationId'))).to_response()


@bp.get('/getBusRouteStation')
@terminal_auth_token_required
def get_bus_route_station():
    route = required('routeId')
    seq = request.args.get('stationSeq', type=int)
    if 'stationSeq' in request.args and (seq is None or seq < 1):
        return ResultDTO(400, '정류장 순번을 확인하세요.').to_response()
    stations = BusAPI.get_bus_route_station_list(route)
    if seq is None:
        return ResultDTO(200, 'OK', stations).to_response()
    for station in stations:
        if str(station.get('stationSeq')) == str(seq):
            return ResultDTO(200, 'OK', station).to_response()
    return ResultDTO(400, '정류장 순번을 확인하세요.').to_response()


@bp.get('/busArrivalList')
@terminal_auth_token_required
def bus_arrival_list():
    return ResultDTO(200, 'OK', BusAPI.get_bus_arrival_station(required('stationId'))).to_response()
