"""System-defined display commands. Administrators configure only their values."""
TYPES = {
    'bus_station_arrival': ('버스 도착정보', '정류소 ID', '정류소 부가설명', '반복 횟수'),
    'bus_station_weather': ('날씨·대기질', '정류소 ID', '', ''),
    'everline': ('에버라인', '이전 역 코드', '표시 역 코드', '다음 역 코드'),
    'text': ('텍스트', '표시할 문구', '', '반복 횟수'),
}


def preset_info(command):
    name, *fields = TYPES[command]
    return dict(command=command, name=name, value1_desc=fields[0],
                value2_desc=fields[1] or '미사용', value3_desc=fields[2] or '미사용',
                value4_desc='표시시간(초)')
