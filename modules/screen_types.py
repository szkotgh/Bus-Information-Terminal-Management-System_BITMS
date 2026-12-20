"""System-defined display commands. Administrators configure only their values."""
TEXT_COLORS = (
    ('빨강', '#ff0000'), ('초록', '#00ff00'), ('파랑', '#0000ff'), ('노랑', '#ffff00'), ('청록', '#00ffff'),
    ('자홍', '#ff00ff'), ('주황', '#ff8000'), ('보라', '#a060ff'), ('분홍', '#ff6699'), ('흰색', '#ffffff'),
)

TYPES = {
    'bus_station_arrival': ('버스 정류소 도착 정보', '정류소 ID', '정류소 부가설명', '반복 횟수'),
    'bus_station_weather': ('버스 정류소 날씨 정보', '정류소 ID', '', ''),
    'everline': ('에버라인 운행 정보', '이전 역 코드', '표시 역 코드', '다음 역 코드'),
    'text': ('텍스트 출력', '표시할 문구', '', '반복 횟수'),
}


def preset_info(command):
    name, *fields = TYPES[command]
    return dict(command=command, name=name, value1_desc=fields[0],
                value2_desc=fields[1] or '미사용', value3_desc=fields[2] or '미사용',
                value4_desc='표시시간(초)')
