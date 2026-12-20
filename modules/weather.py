"""KMA short-range forecast, observations and AirKorea hourly measurements."""
from datetime import datetime, timedelta, timezone
from math import radians, tan, sin, cos, log, pi, floor
import os

from modules.providers import ProviderError, public_data, rows

KST = timezone(timedelta(hours=9))
KMA = '1360000/VilageFcstInfoService_2.0/'
AIR = 'B552584/ArpltnInforInqireSvc/getMsrstnAcctoRltmMesureDnsty'


def grid(lon, lat):
    # KMA DFS 5 km Lambert conformal conic grid
    if not (123 <= lon <= 132.5 and 32 <= lat <= 40):
        raise ProviderError('경도(x), 위도(y)를 확인하세요.', 400)
    a, b = radians(30), radians(60)
    def t(angle):
        return tan(pi / 4 + angle / 2)
    n = log(cos(a) / cos(b)) / log(t(b) / t(a))
    scale = 6371.00877 / 5 * t(a) ** n * cos(a) / n
    rho = scale / t(radians(lat)) ** n
    theta = radians(lon - 126) * n
    return floor(rho * sin(theta) + 43.5), floor(scale / t(radians(38)) ** n - rho * cos(theta) + 136.5)


def _items(operation, base, nx, ny, size):
    body = public_data(KMA + operation, 600, dataType='JSON', pageNo=1, numOfRows=size,
                       base_date=base.strftime('%Y%m%d'), base_time=base.strftime('%H00'), nx=nx, ny=ny)
    items = body.get('items')
    if not isinstance(items, dict) or not items.get('item'):
        raise ProviderError('기상청 자료가 아직 없습니다.')
    return rows(items['item'])


def number(value):
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def weather(lon, lat, now=None):
    nx, ny = grid(lon, lat)
    now = now or datetime.now(KST)
    # Hourly observations are published after the hour. Village forecasts start at 02, 05, ..., 23.
    observed = now - timedelta(minutes=45)
    issued = now - timedelta(minutes=11)
    issued -= timedelta(hours=(issued.hour - 2) % 3)
    observations = {}
    forecasts = []
    try:
        observations = {i['category']: i.get('obsrValue') for i in _items('getUltraSrtNcst', observed, nx, ny, 20)
                        if 'category' in i}
    except ProviderError as error:
        if error.status == 503:
            raise
    try:
        forecasts = _items('getVilageFcst', issued, nx, ny, 700)
    except ProviderError:
        if not observations:
            raise

    tomorrow = (now + timedelta(days=1)).strftime('%Y%m%d')
    target = now.strftime('%Y%m%d%H00')
    current = {}
    daily = {}
    for item in forecasts:
        date = item.get('fcstDate', '')
        hour = item.get('fcstTime', '')
        category = item.get('category')
        value = item.get('fcstValue')
        if date + hour >= target:
            current.setdefault(category, value)
        if date == tomorrow and category in ('TMN', 'TMX'):
            daily[category] = number(value)

    temp = number(observations.get('T1H', current.get('TMP')))
    if temp is None:
        raise ProviderError('기온 정보가 없습니다.')
    pty = str(observations.get('PTY', current.get('PTY', '0')))
    sky = {'1': '맑음', '3': '구름많음', '4': '흐림'}.get(str(current.get('SKY')), '')
    description = {'1': '비', '2': '비/눈', '3': '눈', '4': '소나기', '5': '빗방울',
                   '6': '빗방울/눈', '7': '눈날림'}.get(pty, sky)
    return {
        'coord': {'lon': lon, 'lat': lat}, 'grid': {'nx': nx, 'ny': ny},
        'main': {'temp': temp, 'humidity': number(observations.get('REH', current.get('REH')))},
        'wind': {'speed': number(observations.get('WSD', current.get('WSD')))},
        'weather': [{'description': description}],
        'tomorrow': {'min': daily.get('TMN'), 'max': daily.get('TMX')},
        'source': '기상청', 'observed': 'T1H' in observations,
    }


def air(station=None):
    station = station or os.getenv('AIRKOREA_STATION') or '김량장동'
    body = public_data(AIR, 1800, stationName=station, dataTerm='DAILY', ver='1.3',
                       pageNo=1, numOfRows=1, returnType='json')
    items = rows(body.get('items'))
    if not items:
        raise ProviderError('대기질 측정값이 없습니다.', 404)
    record = items[0]
    return {'stationName': station, 'dataTime': record.get('dataTime'),
            'pm10': number(record.get('pm10Value')), 'pm2_5': number(record.get('pm25Value')),
            'pm10Grade': record.get('pm10Grade1h'), 'pm25Grade': record.get('pm25Grade1h'),
            'source': '한국환경공단 에어코리아'}
