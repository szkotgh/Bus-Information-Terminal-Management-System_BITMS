"""OpenAPI description of the BITMS HTTP interface used by BITP."""

STRING = {'type': 'string'}
INTEGER = {'type': 'integer'}
NUMBER = {'type': 'number'}
MEASUREMENT = {'type': 'number', 'nullable': True}


def obj(**properties):
    return {'type': 'object', 'properties': properties}


def array(items):
    return {'type': 'array', 'items': items}


def query(name, description, example=None, *, required=False, **schema):
    parameter = {'in': 'query', 'name': name, 'description': description, 'required': required,
                 'schema': {'type': 'string', **schema}}
    if example is not None:
        parameter['example'] = example
    return parameter


def response(description, data):
    envelope = obj(code=INTEGER, message=STRING, data=data)
    return {'description': description, 'content': {'application/json': {'schema': envelope}}}


ERRORS = {
    '400': '요청 값 오류', '401': '단말기 토큰 누락, 인증 실패 또는 비활성 단말기',
    '404': '대상 정보 없음', '429': '일일 음성 합성 한도 초과',
    '502': '정보 제공 서버 응답 오류', '503': '서비스 설정 누락', '504': '조회 시간 초과',
}


def operation(tag, summary, data, *params, description='', errors=(400, 401, 502, 503, 504)):
    result = {
        'tags': [tag], 'summary': summary, 'parameters': list(params),
        'responses': {'200': response('성공', data), **{
            str(code): {'$ref': f'#/components/responses/Error{code}'} for code in errors}},
    }
    if description:
        result['description'] = description
    if 401 not in errors:
        result['security'] = []
    return result


def get(*args, **kwargs):
    return {'get': operation(*args, **kwargs)}


WEATHER, RAIL, BUS, DEVICE, VOICE = '날씨와 대기질', '에버라인', '버스', '단말기', '안내방송'
STATION_ID = query('stationId', '정류소 ID', pattern='^[0-9]+$')
REQUIRED_ID = dict(STATION_ID, example='228000319', required=True)
STATION = obj(stationId=INTEGER, stationName=STRING, mobileNo=STRING, regionName=STRING,
              x=NUMBER, y=NUMBER, stationSeq=INTEGER)
# GBIS sends numeric names as integers, mixed names and missing values as strings.
BUS_VALUE = {'oneOf': [INTEGER, STRING]}
ROUTE = obj(routeId=INTEGER, routeName=BUS_VALUE, routeTypeCd=INTEGER, routeDestName=STRING)
ARRIVAL = obj(**ROUTE['properties'], stationId=INTEGER, **{
    field + number: STRING if field == 'stationNm' else BUS_VALUE for number in ('1', '2')
    for field in ('predictTime', 'predictTimeSec', 'locationNo', 'stationNm', 'remainSeatCnt')})
FORECAST = obj(stationName=STRING, coord=obj(lon=NUMBER, lat=NUMBER), grid=obj(nx=INTEGER, ny=INTEGER),
               main=obj(temp=NUMBER, humidity=MEASUREMENT), wind=obj(speed=MEASUREMENT),
               weather=array(obj(description=STRING)), tomorrow=obj(min=MEASUREMENT, max=MEASUREMENT),
               source=STRING, observed={'type': 'boolean'})
AIR = obj(stationName=STRING, dataTime=STRING, pm10=MEASUREMENT, pm2_5=MEASUREMENT,
          pm10Grade=STRING, pm25Grade=STRING, source=STRING)
TRAIN = obj(train_no=INTEGER, st_code=STRING, next_station_code=STRING, dest_code=STRING,
            updown_code=dict(INTEGER, description='1 상행, 2 하행'),
            status_code=dict(INTEGER, description='1 회송, 2 정차, 3 출발'),
            time=dict(INTEGER, description='마지막 이벤트 후 경과 초'),
            time_arrival_remain=dict(INTEGER, description='다음 역까지의 기준 소요 시간(초)'))
TIMES = obj(first_train=STRING, last_train=STRING)
TERMINAL = obj(id=INTEGER, name=STRING, status=STRING, manager=STRING, created_at=STRING)
SCREENS = array(obj(id=INTEGER, order_id=INTEGER, playlist_id=INTEGER, is_active=INTEGER, desc=STRING,
                    command=STRING, value1=STRING, value2=STRING, value3=STRING, value4=STRING,
                    preset_info=obj(name=STRING, command=STRING)))

speech = operation(VOICE, '버스 도착 안내 음성 합성', None, errors=(400, 401, 404, 429, 502, 503, 504),
                   description='실행하면 Google TTS 합성 한도가 소모될 수 있습니다. screenId는 활성 버스 화면의 ID입니다.')
speech['requestBody'] = {'required': True, 'content': {'application/json': {'schema': {
    'type': 'object', 'required': ['routes'], 'additionalProperties': False,
    'properties': {
        'routes': dict(array(dict(STRING, minLength=1, maxLength=20)), minItems=1, maxItems=4,
                       example=['66', '66-4']),
        'minutes': dict(INTEGER, nullable=True, minimum=0, maximum=999, description='생략 또는 0이면 잠시 후'),
        'screenId': dict(INTEGER, minimum=1, description='정류소 이름과 방면을 함께 안내할 때 지정'),
    }, 'example': {'routes': ['66', '66-4']},
}}}}
speech['responses']['200'] = {'description': 'WAV 음성', 'content': {
    'audio/wav': {'schema': {'type': 'string', 'format': 'binary'}}}}

DOCUMENT = {
    'openapi': '3.0.3',
    'info': {'title': 'BITMS API', 'version': '1.0.0',
             'description': 'Authorize에 활성 단말기 토큰을 입력하세요. Bearer 접두사는 자동으로 붙습니다.'},
    'tags': [{'name': name} for name in (WEATHER, RAIL, BUS, DEVICE, VOICE)],
    'security': [{'TerminalToken': []}],
    'components': {
        'securitySchemes': {'TerminalToken': {'type': 'http', 'scheme': 'bearer'}},
        'responses': {'Error' + code: response(message, obj()) for code, message in ERRORS.items()},
    },
    'paths': {
        '/api/weather/weather': get(WEATHER, '정류소 날씨와 내일 최저·최고 기온', FORECAST,
            dict(STATION_ID, example='228000319'), query('x', '경도 (예시 127.21)', type='number'),
            query('y', '위도 (예시 37.24)', type='number'),
            description='정류소 ID를 입력하거나 ID를 비우고 경도와 위도를 함께 입력합니다.',
            errors=(400, 401, 404, 502, 503, 504)),
        '/api/weather/airpollution': get(WEATHER, '미세먼지와 초미세먼지 농도(㎍/㎥)', AIR,
            query('stationName', '측정소 이름. 생략하면 서버 기본 측정소를 사용합니다.', '김량장동'),
            errors=(401, 404, 502, 503, 504)),
        '/api/weather': get(WEATHER, '날씨 API 상태 확인', obj(), errors=()),
        '/api/everline/train': get(RAIL, '열차 위치와 배차 간격', obj(
            train_schedule=dict(INTEGER, nullable=True, description='배차 간격(분)'), train_list=array(TRAIN)),
            errors=(401, 502, 503, 504)),
        '/api/everline/station': get(RAIL, '역 이름, 주소, 첫차와 막차', obj(
            name=obj(ko=STRING, en=STRING, cn=STRING, jp=STRING), address=STRING, timetable=obj(up=TIMES, down=TIMES)),
            query('code', '기흥(Y110)부터 전대·에버랜드(Y124)까지', 'Y121', required=True,
                  enum=[f'Y{i}' for i in range(110, 125)])),
        '/api/bus/getBusStation': get(BUS, '정류소 검색과 상세 조회', array(STATION),
            query('keyword', '정류소명 또는 정류소 번호', '고진역입구'), STATION_ID,
            description='keyword 또는 stationId가 필요합니다. stationId가 있으면 해당 정류소만 조회합니다.',
            errors=(400, 401, 404, 502, 503, 504)),
        '/api/bus/getBusStationRoute': get(BUS, '정류소 경유 노선', array(ROUTE), REQUIRED_ID),
        '/api/bus/getBusRouteStation': get(BUS, '노선별 정류소', {'oneOf': [array(STATION), STATION]},
            query('routeId', '노선 ID', '228000445', required=True, pattern='^[0-9]+$'),
            query('stationSeq', '지정하면 해당 순번의 정류소 한 곳만 반환합니다.', type='integer', minimum=1)),
        '/api/bus/busArrivalList': get(BUS, '정류소별 버스 도착 예정 정보', array(ARRIVAL), REQUIRED_ID,
            description='같은 정류소의 조회 결과는 60초 단위로 캐시합니다.'),
        '/api/bus': get(BUS, '버스 API 상태 확인', obj(), errors=()),
        '/api': get(DEVICE, '단말기 인증 확인', TERMINAL, errors=(401,)),
        '/api/terminal': get(DEVICE, '단말기 정보', TERMINAL, errors=(401,)),
        '/api/terminal/screen_preset': get(DEVICE, '화면 재생 순서와 배포 번호', {
            'oneOf': [SCREENS, dict(obj(revision=INTEGER, screens=SCREENS), required=['revision'])]},
            query('mode', '조회 방식', 'check', enum=['check', 'start']), errors=(401,),
            description='생략하면 활성 화면 목록, check는 배포 번호만 반환합니다. '
                        'start는 목록과 배포 번호를 반환하고 해당 단말기의 음성 안내 기준을 갱신합니다.'),
        '/api/tts/arrival': {'post': speech},
    },
}
