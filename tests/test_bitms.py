"""Run with python -m unittest discover -s tests. Uses a disposable database."""
import base64
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import bcrypt

_temp = tempfile.TemporaryDirectory()
os.environ["BITMS_DB"] = str(Path(_temp.name) / "test.db")

from app import app
import db
from db.domain import account
from modules import providers, BusAPI, weather, speech


class BitmsTests(unittest.TestCase):
    def setUp(self):
        os.environ['BITMS_DB'] = str(Path(_temp.name) / (self._testMethodName + '.db'))
        db.init_db()
        self.client = app.test_client()

    def submit(self, path, payload, client=None, json=False):
        client = client or self.client
        html = client.get(path).text
        token = re.search(r'name="csrf-token" content="([^"]+)"', html)[1]
        return client.post(path, headers={'X-CSRFToken': token}, **{'json' if json else 'data': payload})

    def register(self, username='owner', path='/client/setup', client=None, **extra):
        return self.submit(path, dict(username=username, password='Test-Only!2026',
                                      confirm_password='Test-Only!2026', **extra), client)

    def test_accounts(self):
        self.assertEqual(self.client.get('/', follow_redirects=True).request.path, '/client/setup')
        self.assertEqual(self.register().status_code, 302)
        self.assertEqual(self.client.get('/client/setup').status_code, 302)
        self.assertEqual(self.client.post('/client/manage/accounts', data={}).status_code, 400)
        self.register('second', '/client/manage/accounts')
        self.register('SECOND', '/client/manage/accounts')
        self.assertEqual([a['is_owner'] for a in account.list_accounts()], [1, 0])
        second = app.test_client()
        self.assertEqual(self.submit('/client/login', dict(username='second', password='wrong'), second).status_code, 401)
        self.assertEqual(self.submit('/client/login', dict(username='second', password='Test-Only!2026'), second).status_code, 302)
        for path in ['accounts', 'session', 'terminal', 'screen_preset', 'terminal_showmanage', 'weather',
                     'everline', 'station', 'audio', 'terminal_livescreen', 'terminal_status', 'password']:
            self.assertEqual(second.get('/client/manage/' + path).status_code, 200, path)
        self.register('third', '/client/manage/accounts', second)
        self.assertEqual(len(account.list_accounts()), 3)
        self.submit('/client/manage/password', dict(current_password='Test-Only!2026', new_password='Updated-2026!',
                                                   confirm_password='Updated-2026!'), second)
        self.assertIsNone(account.authenticate('second', 'Test-Only!2026'))
        self.assertIsNotNone(account.authenticate('second', 'Updated-2026!'))
        self.assertEqual(second.get('/client/manage/accounts').status_code, 302)
        self.assertEqual(self.client.get('/client/manage/accounts').status_code, 200)

    def test_migration(self):
        conn = db.get_db_connection()
        conn.execute('ALTER TABLE login_session DROP COLUMN account_id')
        conn.execute("INSERT INTO system_config(config_key,config_value) VALUES('admin_password',?)",
                     (bcrypt.hashpw(b'legacy', bcrypt.gensalt()).decode(),))
        conn.execute("INSERT INTO terminal(name,auth_token) VALUES('test','before')")
        conn.commit()
        conn.close()
        db.init_db()
        self.register(previous_password='wrong')
        self.assertTrue(account.needs_setup())
        self.register(previous_password='legacy')
        self.assertFalse(account.needs_setup())
        self.assertEqual(self.client.get('/api/terminal', headers={'Authorization': 'Bearer before'}).status_code, 200)

    def test_presets(self):
        self.register()
        path = '/client/manage/terminal'
        self.assertEqual(self.submit(path, {'name': 'BIT'}, json=True).status_code, 201)
        terminal = self.client.get(path + '/list').json['data'][0]
        headers = {'Authorization': 'Bearer ' + terminal['auth_token']}
        api = '/api/terminal/screen_preset'
        self.assertEqual(self.client.get(api).status_code, 401)
        self.assertEqual(self.client.get(api, headers=headers).json['data'], [])
        path += '_showmanage'
        for order, active in [(4, True), (2, False), (2, 'false'), (1, True), (1, True)]:
            row = dict(terminal_id=terminal['id'], screen_preset_id=4, is_active=active,
                       order_id=order, desc='msg', value1='안내', value3=2, value4=5)
            self.assertEqual(self.submit(path, row, json=True).status_code, 201)
        result = self.client.get(api, headers=headers).json['data']
        self.assertEqual([r['id'] for r in result], [4, 5, 1])
        self.assertEqual(result[0]['preset_info']['command'], 'text')
        db.init_db()
        self.assertEqual(len(self.client.get('/client/manage/screen_preset/list').json['data']), 4)

    @patch.dict(os.environ, DATA_GO_KR_SERVICEKEY='test%2Bkey')
    @patch('modules.providers.fetch')
    def test_bus(self, fetch):
        providers._load.cache_clear()
        fetch.return_value = {'response': {'msgHeader': {'resultCode': 0},
                                           'msgBody': {'busStationList': {'mobileNo': ' 01234'}}}}
        self.assertEqual(BusAPI.search_bus_station('test'), [{'mobileNo': '01234'}])
        self.assertEqual(fetch.call_args.args[1]['serviceKey'], 'test+key')
        fetch.return_value = {'response': {'msgHeader': {'resultCode': 4}}}
        self.assertEqual(BusAPI.get_bus_arrival_station('123'), [])
        with self.assertRaises(providers.ProviderError):
            BusAPI.station_info('invalid')

    def test_speech_input(self):
        self.assertEqual(speech.route_name('5-3'), '오 다시 삼')
        self.assertEqual(speech.route_name('5002A'), '오천이 에이')
        self.assertIn('약 팔 분 후', speech.announcement({'routes': ['7'], 'minutes': 8}))
        for data in [None, {}, {'routes': []}, {'routes': ['<speak>']},
                     {'routes': ['1'] * 5}, {'routes': ['7'], 'minutes': True},
                     {'routes': ['7'], 'minutes': -1}, {'routes': ['7'], 'ssml': 'anything'}]:
            with self.assertRaises(providers.ProviderError) as raised:
                speech.announcement(data)
            self.assertEqual(raised.exception.status, 400)

    def test_bus_label_upgrade(self):
        with db.get_db_connection() as conn:
            conn.execute("DELETE FROM system_config WHERE config_key='bus_value2_v1'")
            conn.execute("UPDATE terminal_screen_preset SET value2_desc='미사용' WHERE command='bus_station_arrival'")
        conn.close()
        db.init_db()
        conn = db.get_db_connection()
        self.addCleanup(conn.close)
        labels = dict(conn.execute("SELECT command,value2_desc FROM terminal_screen_preset"))
        self.assertEqual(labels['bus_station_arrival'], db.BUS_LABEL)
        self.assertEqual(labels['bus_station_weather'], '미사용')
        with conn:
            conn.execute("UPDATE terminal_screen_preset SET value2_desc='방향' WHERE command='bus_station_arrival'")
        db.init_db()
        self.assertEqual(conn.execute("SELECT value2_desc FROM terminal_screen_preset WHERE command='bus_station_arrival'").fetchone()[0], '방향')

    @patch.dict(os.environ, GOOGLE_TTS_API_KEY='dummy', GOOGLE_TTS_DAILY_CHARS='25000')
    @patch('modules.BusAPI.station_info', return_value={'stationName': '고진역입구'})
    @patch('modules.speech._synthesize', return_value=b'audio')
    def test_arrival_preset_speech(self, synthesize, station_info):
        from db.domain import terminal, screen_show
        terminal.create_terminal('local', 'auth')
        terminal.create_terminal('other', 'other')
        screen_show.add_sample(1)
        headers = {'Authorization': 'Bearer auth'}
        url = '/api/tts/arrival'
        data = {'routes': ['66', '66-4'], 'screenId': 1}
        for screen in (2, 3, 999):
            self.assertEqual(self.client.post(url, json=dict(data, screenId=screen), headers=headers).status_code, 404)
        other = {'Authorization': 'Bearer other'}
        self.assertEqual(self.client.post(url, json=data, headers=other).status_code, 404)
        station_info.assert_not_called()
        conn = db.get_db_connection()
        self.addCleanup(conn.close)
        with conn:
            conn.execute("UPDATE terminal_screen_show SET value2='무수막 방면' WHERE id=1")
        result = self.client.post(url, json=data, headers=headers)
        self.assertEqual(result.status_code, 200)
        station_info.assert_called_once_with('228000319')
        ssml = synthesize.call_args.args[0]['input']['ssml']
        self.assertEqual(re.sub('<[^>]+>', '', ssml),
                         '육십육번육십육 다시 사번버스가 잠시 후 고진역입구무수막 방면역에 도착합니다.')
        self.assertEqual(ssml.count('<break '), 4)
        with conn:
            conn.execute("UPDATE terminal_screen_show SET value2=' A&B <역> ' WHERE id=1")
        self.assertEqual(self.client.post(url, json=data, headers=headers).status_code, 200)
        self.assertIn('A&amp;B &lt;역&gt;', synthesize.call_args.args[0]['input']['ssml'])
        with conn:
            conn.execute("UPDATE terminal_screen_show SET value2='' WHERE id=1")
        self.assertEqual(self.client.post(url, json=data, headers=headers).status_code, 200)
        self.assertIn('고진역입구역에 도착합니다.', synthesize.call_args.args[0]['input']['ssml'])
        with conn:
            conn.execute("UPDATE terminal_screen_show SET is_active=0 WHERE id=1")
        self.assertEqual(self.client.post(url, json=data, headers=headers).status_code, 404)

    @patch.dict(os.environ, GOOGLE_TTS_API_KEY='dummy', GOOGLE_TTS_DAILY_CHARS='25000',
                GOOGLE_TTS_VOICE='ko-KR-Neural2-A')
    @patch('modules.speech.requests.post')
    def test_speech_api(self, post):
        from db.domain import terminal
        terminal.create_terminal('local', 'auth')
        headers = {'Authorization': 'Bearer auth'}
        url = '/api/tts/arrival'
        data = {'routes': ['7', '5002A'], 'minutes': None}
        self.assertEqual(self.client.post(url, json=data).status_code, 401)
        self.assertEqual(self.client.post(url, json={}, headers=headers).status_code, 400)
        with patch.dict(os.environ, GOOGLE_TTS_API_KEY=''):
            self.assertEqual(self.client.post(url, json=data, headers=headers).status_code, 503)
        post.assert_not_called()
        wav = b'RIFF' + bytes(4) + b'WAVE' + bytes(36)
        post.return_value.status_code = 200
        post.return_value.json.return_value = {'audioContent': base64.b64encode(wav).decode()}
        result = self.client.post(url, json=data, headers=headers)
        self.assertEqual(result.mimetype, 'audio/wav')
        self.assertEqual(result.data, wav)
        self.assertEqual(post.call_args.args[0], 'https://texttospeech.googleapis.com/v1/text:synthesize')
        self.assertEqual(post.call_args.kwargs['headers']['X-Goog-Api-Key'], 'dummy')
        payload = post.call_args.kwargs['json']
        self.assertEqual(payload['voice']['name'], 'ko-KR-Neural2-A')
        self.assertIn('칠번', payload['input']['ssml'])
        with patch.dict(os.environ, GOOGLE_TTS_DAILY_CHARS='0'):
            self.assertEqual(self.client.post(url, json=data, headers=headers).data, wav)
            self.assertEqual(self.client.post(url, json={'routes': ['8']}, headers=headers).status_code, 429)
        post.assert_called_once()
        post.return_value.status_code = 403
        result = self.client.post(url, json={'routes': ['8']}, headers=headers)
        self.assertEqual(result.status_code, 502)
        self.assertNotIn('dummy', result.text)

    def test_kma(self):
        self.assertEqual(weather.grid(126.978, 37.5665), (60, 127))
        self.assertEqual(weather.grid(127.2129833, 37.2460333), (64, 120))
        with self.assertRaises(providers.ProviderError):
            weather.grid(float('nan'), 37)
        self.assertIsNone(weather.number('-'))
