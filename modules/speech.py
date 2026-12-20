"""Google Cloud Text-to-Speech for authenticated BITP arrival announcements."""
import base64
from contextlib import closing
import json
import os
import re
from threading import Lock
from xml.sax.saxutils import escape

import requests

import db
from modules.providers import ProviderError

_ENDPOINT = 'https://texttospeech.googleapis.com/v1/text:synthesize'
_synthesis = Lock()


def route_name(name):
    def number(match):
        digits = match.group()
        korean = '영일이삼사오육칠팔구'
        if digits.startswith('0') or len(digits) > 4:
            return ''.join(korean[int(d)] for d in digits)
        parts = []
        for power, digit in enumerate(reversed(digits)):
            if digit != '0':
                value = '' if digit == '1' and power else korean[int(digit)]
                parts.append(value + ('', '십', '백', '천')[power])
        return ''.join(reversed(parts))

    name = re.sub(r'(?<=\d)-(?=\d)', ' 다시 ', name.upper())
    return re.sub(r'[0-9]+', number, name).translate(
        str.maketrans({'A': ' 에이', 'B': ' 비', 'C': ' 씨', 'M': '엠 '})).strip()


def announcement(data, station_name='', label=''):
    # Terminals supply only bus numbers and an optional ETA. Never accept arbitrary SSML.
    if not isinstance(data, dict) or set(data) - {'routes', 'minutes'}:
        raise ProviderError('버스 도착 안내 요청 형식 오류', 400)
    routes, minutes = data.get('routes'), data.get('minutes')
    if not isinstance(routes, list) or not 1 <= len(routes) <= 4 or any(
        not isinstance(r, str) or not re.fullmatch(r'[0-9a-zA-Z가-힣][0-9a-zA-Z가-힣 .()_-]{0,19}', r)
        for r in routes
    ):
        raise ProviderError('노선 번호를 확인하세요.', 400)
    if minutes is not None and (type(minutes) is not int or not 0 <= minutes <= 999):
        raise ProviderError('도착 시간을 확인하세요.', 400)
    numbers = '<break time="320ms"/>'.join(route_name(r) + '번' for r in routes)
    when = '잠시 후' if not minutes else '약 ' + route_name(str(minutes)) + ' 분 후'
    destination = ''
    if station_name:
        destination = escape(station_name)
        if label:
            destination += f'<break time="240ms"/>{escape(label)}<break time="180ms"/>역'
        elif not station_name.endswith('역'):
            destination += '역'
        destination += '에 '
    return f'<speak>{numbers}<break time="240ms"/>버스가 {when} {destination}도착합니다.</speak>'


def _synthesize(payload, key):
    try:
        response = requests.post(
            _ENDPOINT, headers={'X-Goog-Api-Key': key}, json=payload,
            timeout=(3, 9), allow_redirects=False,
        )
        if response.status_code != 200:
            raise ProviderError(f'Google TTS 요청 실패 (HTTP {response.status_code})')
        wav = base64.b64decode(response.json()['audioContent'], validate=True)
        if len(wav) <= 44 or wav[:4] != b'RIFF' or wav[8:12] != b'WAVE':
            raise ValueError
        return wav
    except (requests.RequestException, ValueError, KeyError, TypeError):
        raise ProviderError('Google TTS 음성 응답을 확인하세요.') from None


def arrival_audio(data, station_name='', label=''):
    ssml = announcement(data, station_name, label)
    payload = {
        'input': {'ssml': ssml},
        'voice': {'languageCode': 'ko-KR', 'name': os.getenv('GOOGLE_TTS_VOICE') or 'ko-KR-Neural2-A'},
        'audioConfig': {'audioEncoding': 'LINEAR16', 'speakingRate': 0.94, 'pitch': 0.0},
    }
    cache_key = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    with _synthesis, closing(db.get_db_connection()) as conn:
        cached = conn.execute('SELECT audio FROM tts_cache WHERE request_json=?', (cache_key,)).fetchone()
        if cached:
            return cached['audio']
        key = os.getenv('GOOGLE_TTS_API_KEY', '').strip()
        if not key:
            raise ProviderError('BITMS에 Google TTS 키가 필요합니다.', 503)
        try:
            limit = int(os.getenv('GOOGLE_TTS_DAILY_CHARS', '25000'))
        except ValueError:
            raise ProviderError('Google TTS 일일 글자 수 설정 오류', 503) from None
        # Reserve the full SSML length before calling Google, including on retryable failures.
        with conn:
            conn.execute("INSERT OR IGNORE INTO tts_usage VALUES(date('now', '+9 hours'), 0)")
            used = conn.execute("""
                UPDATE tts_usage SET characters = characters + ?
                WHERE day=date('now', '+9 hours') AND characters + ? <= ?
            """, (len(ssml), len(ssml), limit))
            if not used.rowcount:
                raise ProviderError('일일 안내방송 합성 한도에 도달했습니다.', 429)
        wav = _synthesize(payload, key)
        with conn:
            conn.execute('INSERT OR REPLACE INTO tts_cache(request_json,audio) VALUES (?,?)', (cache_key, wav))
            conn.execute('DELETE FROM tts_cache WHERE id IN (SELECT id FROM tts_cache ORDER BY id DESC LIMIT -1 OFFSET 256)')
        return wav
