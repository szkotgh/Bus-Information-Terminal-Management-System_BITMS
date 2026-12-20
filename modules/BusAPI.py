from modules.providers import ProviderError, public_data, rows


def _query(service, operation, field, ttl=3600, **params):
    body = public_data(f"6410000/bus{service}service/v2/{operation}v2", ttl, format="json", **params)
    return [{k: v.strip() if isinstance(v, str) else v for k, v in item.items()}
            for item in rows(body.get(field))]


def search_bus_station(keyword):
    return _query("station", "getBusStationList", "busStationList", keyword=keyword)


def station_info(station_id):
    items = _query("station", "busStationInfo", "busStationInfo", stationId=station_id)
    if not items:
        raise ProviderError("해당 정류소 정보가 없습니다.", 404)
    return items[0]


def get_station_bus_route_list(station_id):
    return _query("station", "getBusStationViaRouteList", "busRouteList", stationId=station_id)


def get_bus_route_station_list(route_id):
    return _query("route", "getBusRouteStationList", "busRouteStationList", routeId=route_id)


def get_bus_arrival_station(station_id):
    return _query("arrival", "getBusArrivalList", "busArrivalList", 60, stationId=station_id)
