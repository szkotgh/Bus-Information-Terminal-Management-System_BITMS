"""Google Cloud Text-to-Speech for authenticated BITP arrival announcements."""
import base64
from contextlib import closing
import io
import json
import os
import re
import wave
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


def _parts(data, station_name, label):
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
    numbers = [route_name(r) + '번' for r in routes]
    when = '잠시 후' if not minutes else '약 ' + route_name(str(minutes)) + ' 분 후'
    destination = ''
    if station_name:
        destination = escape(station_name)
        if label:
            destination += f'<break time="240ms"/>{escape(label)}<break time="180ms"/>'
        if not (label or station_name).endswith('정류소'):
            destination += ' 정류소'
        destination += '에 '
    return numbers, f'버스가 {when} {destination}도착합니다.'


def _full_ssml(numbers, tail):
    routes = '<break time="320ms"/>'.join(numbers)
    return f'<speak>{routes}<break time="240ms"/>{tail}</speak>'


def announcement(data, station_name='', label=''):
    return _full_ssml(*_parts(data, station_name, label))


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


def _payload(content):
    return {
        'input': content,
        'voice': {'languageCode': 'ko-KR', 'name': os.getenv('GOOGLE_TTS_VOICE') or 'ko-KR-Neural2-A'},
        'audioConfig': {'audioEncoding': 'LINEAR16', 'speakingRate': 0.94, 'pitch': 0.0},
    }


def _cache_key(payload):
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _cached(conn, cache_key):
    row = conn.execute('SELECT audio FROM tts_cache WHERE request_json=?', (cache_key,)).fetchone()
    return row['audio'] if row else None


def _clip(conn, content):
    payload = _payload(content)
    cache_key = _cache_key(payload)
    cached = _cached(conn, cache_key)
    if cached:
        return _read_pcm(cached)
    key = os.getenv('GOOGLE_TTS_API_KEY', '').strip()
    if not key:
        raise ProviderError('BITMS에 Google TTS 키가 필요합니다.', 503)
    try:
        limit = int(os.getenv('GOOGLE_TTS_DAILY_CHARS', '25000'))
    except ValueError:
        raise ProviderError('Google TTS 일일 글자 수 설정 오류', 503) from None
    # Reserve only this missing clip. Reuse successful clips if a later call fails.
    length = len(content.get('text') or content['ssml'])
    with conn:
        conn.execute("INSERT OR IGNORE INTO tts_usage VALUES(date('now', '+9 hours'), 0)")
        used = conn.execute("""
            UPDATE tts_usage SET characters = characters + ?
            WHERE day=date('now', '+9 hours') AND characters + ? <= ?
        """, (length, length, limit))
        if not used.rowcount:
            raise ProviderError('일일 안내방송 합성 한도에 도달했습니다.', 429)
    wav = _synthesize(payload, key)
    clip = _read_pcm(wav)
    with conn:
        conn.execute('INSERT OR REPLACE INTO tts_cache(request_json,audio) VALUES (?,?)', (cache_key, wav))
        conn.execute('DELETE FROM tts_cache WHERE id IN (SELECT id FROM tts_cache ORDER BY id DESC LIMIT -1 OFFSET 256)')
    return clip


def _read_pcm(wav):
    try:
        with wave.open(io.BytesIO(wav)) as source:
            if source.getnchannels() != 1 or source.getsampwidth() != 2:
                raise wave.Error('expected mono LINEAR16')
            samples = source.readframes(source.getnframes())
            if not samples or len(samples) != 2 * source.getnframes():
                raise wave.Error('incomplete audio')
            return source.getframerate(), samples
    except (wave.Error, EOFError) as error:
        raise ProviderError('Google TTS 음성 형식 오류') from error


def _combine(clips):
    output = io.BytesIO()
    rate, first = clips[0]
    with wave.open(output, 'wb') as target:
        target.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
        target.writeframesraw(first)
        for index, (frequency, samples) in enumerate(clips[1:], 1):
            if frequency != rate:
                raise ProviderError('안내 음성 샘플링 주파수가 다릅니다.')
            pause = 240 if index == len(clips) - 1 else 320
            target.writeframesraw(bytes(2 * (rate * pause // 1000)))
            target.writeframesraw(samples)
    return output.getvalue()


def arrival_audio(data, station_name='', label=''):
    numbers, tail = _parts(data, station_name, label)
    with _synthesis, closing(db.get_db_connection()) as conn:
        # The previous version stored complete announcements. Serve matching
        # ones as-is but never synthesize a new route combination.
        previous = _cached(conn, _cache_key(_payload({'ssml': _full_ssml(numbers, tail)})))
        if previous:
            return previous
        clips = [_clip(conn, {'text': number}) for number in numbers]
        clips.append(_clip(conn, {'ssml': f'<speak>{tail}</speak>'}))
    return _combine(clips)
