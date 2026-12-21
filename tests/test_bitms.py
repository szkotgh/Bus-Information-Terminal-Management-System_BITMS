"""Run with python -m unittest discover -s tests. Uses a disposable database."""
import base64
import io
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
import wave
from unittest.mock import patch

import bcrypt

_temp = tempfile.TemporaryDirectory()
os.environ["BITMS_DB"] = str(Path(_temp.name) / "test.db")

from app import app, socketio
from sockets.terminal_livescreen import NS, latest
import db
from db.domain import account, screen_show, terminal, terminal_metric
from modules import providers, BusAPI, weather, speech


def audio_sample(value):
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as wav:
        wav.setparams((1, 2, 24000, 0, 'NONE', 'not compressed'))
        wav.writeframes(bytes([value, 0]) * 240)
    return buffer.getvalue()


def create_test_screens(conn, pid):
    rows = [
        ('bus_station_arrival', '228000319', '무수막 방면', '3'),
        ('bus_station_weather', '228000319', '', ''),
        ('everline', 'Y120', 'Y121', 'Y122'),
        ('text', '안내', '', '2'),
    ]
    for order, (command, *values) in enumerate(rows, 1):
        screen_show.save_item(conn, pid, None, (command, True, order, command, *values, '5'))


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

    def socket_client(self, namespace, token=None, role=None, audio=False, announcements=False):
        if not socketio.server:
            socketio.init_app(app, async_mode='threading')
        headers = {'Cf-Connecting-Ip': '127.0.0.1', 'User-Agent': self.client.environ_base['HTTP_USER_AGENT']}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        client = socketio.test_client(app, namespace=namespace, headers=headers,
                                      auth={'role': role, 'audio': audio, 'announcements': announcements} if role else None,
                                      flask_test_client=None if token else self.client)
        self.assertTrue(client.is_connected(namespace))
        self.addCleanup(lambda: client.is_connected(namespace) and client.disconnect(namespace=namespace))
        return client

    def test_preview_demand_and_static_frame(self):
        self.register()
        terminal.create_terminal('BIT1', 'one')
        terminal.create_terminal('BIT2', 'two')
        a = self.socket_client(NS, 'one', 'display')
        b = self.socket_client(NS, 'two', 'display')
        first = self.socket_client(NS)
        second = self.socket_client(NS)

        def messages(client):
            return [(e['name'], e['args'][0]) for e in client.get_received(NS)]

        a.emit('frame', {'screen': '0001'}, namespace=NS)
        self.assertFalse(latest)
        self.assertEqual(messages(a), [])
        first.emit('join_terminal', '1', namespace=NS)
        self.assertEqual(messages(a), [('preview', True)])
        self.assertEqual(messages(b), [])
        a.emit('frame', {'screen': '0001'}, namespace=NS)
        expected = [('stream_online', True), ('livescreen', 'AAE=')]
        self.assertEqual(messages(first), expected)
        self.assertEqual(messages(second), [])
        second.emit('join_terminal', '1', namespace=NS)
        self.assertEqual(messages(second), expected)
        first.emit('join_terminal', 2, namespace=NS)
        self.assertEqual(messages(a), [])
        self.assertEqual(messages(b), [('preview', True)])
        second.disconnect(namespace=NS)
        self.assertEqual(messages(a), [('preview', False)])
        self.assertFalse(latest)
        messages(first)
        b.disconnect(namespace=NS)
        self.assertEqual(messages(first), [('stream_online', False)])
        b = self.socket_client(NS, 'two', 'display')
        self.assertEqual(messages(b), [('preview', True)])
        self.assertEqual(messages(first), [('stream_online', True)])
        first.emit('leave_terminal', 2, namespace=NS)
        self.assertEqual(messages(b), [('preview', False)])

    @patch.dict(os.environ, AUDIO_ICE_SERVERS='[]')
    def test_audio_signaling_is_private_and_stops_with_the_viewer(self):
        self.register()
        terminal.create_terminal('BIT1', 'one')
        terminal.create_terminal('BIT2', 'two')
        a = self.socket_client(NS, 'one', 'display', audio=True)
        b = self.socket_client(NS, 'two', 'display', audio=True)
        first, second = self.socket_client(NS), self.socket_client(NS)

        def messages(client):
            return [(e['name'], e['args'][0]) for e in client.get_received(NS)]

        offer = {'number': 1, 'sdp': 'm=audio 9 UDP/TLS/RTP/SAVPF 111\r\na=recvonly\r\n'}
        first.emit('audio_offer', offer, namespace=NS)
        self.assertFalse(messages(a))
        for viewer in (first, second):
            viewer.emit('join_terminal', 1, namespace=NS)
            self.assertEqual(messages(viewer), [('stream_online', True), ('audio_ready', [])])
        self.assertEqual(messages(a), [('preview', True)])
        for sdp in ('', 'm=video 9\na=recvonly', offer['sdp'] + 'm=video 9', 'x' * 20000):
            first.emit('audio_offer', dict(offer, sdp=sdp), namespace=NS)
        self.assertFalse(messages(a))
        first.emit('audio_offer', offer, namespace=NS)
        second.emit('audio_offer', offer, namespace=NS)
        offers = messages(a)
        self.assertEqual([event for event, _ in offers], ['audio_offer', 'audio_offer'])
        self.assertFalse(messages(b))
        key, other = [data['key'] for _, data in offers]
        self.assertNotEqual(key, other)
        answer = dict(key=key, sdp=offer['sdp'].replace('recvonly', 'sendonly'))
        b.emit('audio_answer', answer, namespace=NS)
        self.assertFalse(messages(first))
        a.emit('audio_answer', answer, namespace=NS)
        self.assertEqual(messages(first), [('audio_answer', {'number': 1, 'sdp': answer['sdp']})])
        self.assertFalse(messages(second))
        first.emit('audio_stop', 0, namespace=NS)
        self.assertFalse(messages(a))
        first.emit('audio_stop', 1, namespace=NS)
        self.assertEqual(messages(a), [('audio_stop', key)])
        a.emit('audio_answer', answer, namespace=NS)
        self.assertFalse(messages(first))
        first.emit('audio_offer', dict(offer, number=2), namespace=NS)
        resumed = messages(a)[0][1]['key']
        first.emit('join_terminal', 2, namespace=NS)
        self.assertEqual(messages(a), [('audio_stop', resumed)])
        second.disconnect(namespace=NS)
        self.assertEqual(messages(a), [('audio_stop', other), ('preview', False)])
        messages(first)
        first.emit('audio_offer', dict(offer, number=3), namespace=NS)
        b.disconnect(namespace=NS)
        self.assertEqual(messages(first), [('audio_answer', {'number': 3, 'error': 'offline'}),
                                           ('stream_online', False)])

    def test_live_announcements_are_shared_and_limited_to_active_listeners(self):
        self.register()
        terminal.create_terminal('BIT1', 'one')
        terminal.create_terminal('BIT2', 'two')
        display = self.socket_client(NS, 'one', 'display', audio=True, announcements=True)
        unrelated = self.socket_client(NS, 'two', 'display', audio=True, announcements=True)
        a, b = self.socket_client(NS), self.socket_client(NS)
        for number, viewer in enumerate((a, b)):
            viewer.emit('join_terminal', 1, namespace=NS)
            self.assertTrue(viewer.get_received(NS)[-1]['args'][1])
            viewer.emit('audio_offer', {'number': number, 'announcements': True}, namespace=NS)
        self.assertEqual([event['name'] for event in display.get_received(NS)], ['preview', 'announcement_listen'])
        frame = {'rate': 24000, 'pcm': 'AQI='}
        unrelated.emit('announcement_frame', frame, namespace=NS)
        display.emit('announcement_frame', dict(frame, pcm='!'), namespace=NS)
        display.emit('announcement_frame', dict(frame, rate=0), namespace=NS)
        display.emit('announcement_frame', dict(frame, pcm='AAAA'*4200), namespace=NS)
        self.assertFalse(a.get_received(NS))
        self.assertFalse(b.get_received(NS))
        display.emit('announcement_frame', frame, namespace=NS)
        self.assertEqual(a.get_received(NS)[0]['args'], [0, frame])
        self.assertEqual(b.get_received(NS)[0]['args'], [1, frame])
        a.emit('audio_stop', 0, namespace=NS)
        self.assertFalse(display.get_received(NS))
        display.emit('announcement_frame', namespace=NS)
        self.assertEqual(b.get_received(NS)[0]['args'], [1, None])
        self.assertFalse(a.get_received(NS))
        b.disconnect(namespace=NS)
        self.assertEqual(display.get_received(NS)[0]['args'], [False])

    def test_revoked_viewer_cannot_continue_direct_audio(self):
        from db.domain import session
        from sockets.terminal_livescreen import _expire_audio

        self.register()
        terminal.create_terminal('BIT1', 'one')
        display = self.socket_client(NS, 'one', 'display', audio=True)
        viewer = self.socket_client(NS)
        viewer.emit('join_terminal', 1, namespace=NS)
        viewer.emit('audio_offer', {'number': 1, 'sdp': 'm=audio 9 UDP/TLS/RTP/SAVPF 111\r\na=recvonly\r\n'},
                    namespace=NS)
        display.get_received(NS)
        _expire_audio()
        self.assertTrue(viewer.is_connected(NS))
        session.deactivate_all_sessions()
        _expire_audio()
        self.assertFalse(viewer.is_connected(NS))
        self.assertEqual([e['name'] for e in display.get_received(NS)], ['audio_stop', 'preview'])

    def test_status_and_command_belong_to_daemon(self):
        self.register()
        terminal.create_terminal('BIT1', 'one')
        ns = '/terminal'
        display = self.socket_client(ns, 'one', 'display')
        daemon = self.socket_client(ns, 'one')
        admin = self.socket_client(ns)
        admin.emit('join_terminal', '1', namespace=ns)
        admin.get_received(ns)
        status = json.dumps(dict(hardware_info={}, service_info=[], network_info={}, audio_info={}))
        display.emit('status', status, namespace=ns)
        daemon.emit('status', '{"service_info":[]}', namespace=ns)
        self.assertFalse(admin.get_received(ns))
        daemon.emit('status', status, namespace=ns)
        self.assertEqual([(e['name'], e['args']) for e in admin.get_received(ns)], [('device_status', [status])])
        admin.emit('command', {'command': 'test', 'terminal_id': 1}, namespace=ns)
        socketio.emit('reload_screens', {'revision': 1}, to='device:1', namespace=ns)
        self.assertEqual([e['name'] for e in daemon.get_received(ns)], ['command'])
        self.assertEqual([e['name'] for e in display.get_received(ns)], ['reload_screens'])

    def test_history_collected_without_viewers_and_scoped_to_selected_terminal(self):
        self.register()
        terminal.create_terminal('first', 'one')
        terminal.create_terminal('second', 'two')
        ns = '/terminal'
        daemon = self.socket_client(ns, 'one')
        display = self.socket_client(ns, 'one', 'display')
        report = json.dumps(dict(hardware_info=dict(cpu_usages=[15, 45], cpu_temp=47.5,
                                total_memory=4, used_memory=1, total_disk=10, used_disk=8),
                                network_info={'ip': '192.0.2.1'}, service_info=[],
                                audio_info={'volume': 0, 'current': 'private.wav'}))
        display.emit('status', report, namespace=ns)
        daemon.emit('status', '{"service_info":[]}', namespace=ns)
        daemon.emit('status', 'not json', namespace=ns)
        self.assertEqual(terminal_metric.history(1, 300)['points'], [])
        daemon.emit('status', report, namespace=ns)
        db.init_db()
        admin = self.socket_client(ns)

        def history(tid, window=300):
            return admin.emit('status_history', tid, window, namespace=ns, callback=True)

        self.assertFalse(history(1))
        self.assertFalse(daemon.emit('status_history', 1, 300, namespace=ns, callback=True))
        joined = admin.emit('join_terminal', 1, True, namespace=ns, callback=True)
        self.assertFalse(history(2))
        self.assertFalse(history(1, 9999999))
        point, = history(1)['points']
        self.assertEqual(joined, {'last_seen': point['ts']})
        self.assertEqual(point, dict(ts=point['ts'], cpu=30, temperature=47.5, memory=25,
                                     disk=80, volume=0))
        admin.get_received(ns)
        daemon.emit('status', report, namespace=ns)
        event, = admin.get_received(ns)
        self.assertEqual(event['name'], 'device_status')
        self.assertEqual(event['args'][0], report)
        self.assertEqual(event['args'][1]['cpu'], 30)
        admin.emit('join_terminal', 2, True, namespace=ns)
        self.assertFalse(history(1))
        self.assertEqual(history(2)['points'], [])
        admin.emit('leave_terminal', 2, namespace=ns)
        self.assertFalse(history(2))
        terminal.delete_terminal(1)
        self.assertEqual(terminal_metric.history(1, 300)['points'], [])

    @patch('db.domain.terminal_metric.time')
    def test_metric_retention_buckets_and_missing_readings(self, clock):
        terminal.create_terminal('first', 'one')
        clock.time.return_value = 100000
        point = terminal_metric.sample(dict(hardware_info=dict(cpu_usages=['bad', True, -1, 101],
                                      cpu_temp='hot', total_memory=0, used_memory=0,
                                      total_disk=1, used_disk=2), audio_info={'volume': 120}))
        self.assertTrue(all(value is None for key, value in point.items() if key != 'ts'))
        self.assertEqual(terminal_metric.sample(dict(hardware_info=None, audio_info={'volume': '65'}))['volume'], 65)
        self.assertEqual(terminal_metric.sample(dict(hardware_info={'cpu_temp': 50}, audio_info=None))['temperature'], 50)
        for ts in (13599, 13600, 99600, 99991, 99999, 100000):
            terminal_metric.save(1, dict(point, ts=ts))
        terminal_metric.save(1, dict(point, cpu=43))
        short = terminal_metric.history(1, 300)['points']
        self.assertEqual([p['ts'] for p in short], [99991, 99999, 100000])
        self.assertEqual(short[-1]['cpu'], 43)
        hour = terminal_metric.history(1, 3600)
        self.assertEqual(hour['step'], 12)
        self.assertEqual([p['ts'] for p in hour['points']], [99600, 99991, 100000])
        self.assertEqual(terminal_metric.history(1, 86400)['points'][0]['ts'], 99600)
        conn = db.get_db_connection()
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute('SELECT MIN(ts) FROM terminal_metric').fetchone()[0], 13600)

    @patch('db.domain.terminal_metric.time')
    def test_long_windows_are_bounded_and_keep_last_seen(self, clock):
        terminal.create_terminal('active', 'one')
        terminal.create_terminal('offline', 'two')
        hour, day = 3600, 86400
        now = 100 * day - 9 * hour + 2 * hour  # 02:00 in Korea
        clock.time.return_value = now
        point = terminal_metric.sample(dict(hardware_info={}, audio_info={}))
        self.assertIsNone(terminal_metric.last_seen(2))
        old = now - 32 * day
        terminal_metric.save(2, dict(point, ts=old))
        conn = db.get_db_connection()
        self.addCleanup(conn.close)
        # Prime a month of checkpoints, then ingest live readings out of order.
        with conn:
            conn.executemany('INSERT INTO terminal_metric_archive(terminal_id,bucket,ts,cpu) VALUES(1,?,?,1)',
                             [((ts + 9 * hour) // 288, ts) for ts in range(now - 31 * day, now, 288)])
        for age in (3601, 50, 10, 0, 1):
            terminal_metric.save(1, dict(point, ts=now - age, cpu=40 if not age else 30))
        for duration, step in [(7 * day, 2016), (30 * day, 8640)]:
            result = terminal_metric.history(1, duration)
            self.assertEqual(result['step'], step)
            self.assertEqual(len(result['points']), 300)
            self.assertEqual(result['points'][-1]['ts'], now)
            self.assertEqual(result['points'][-1]['cpu'], 40)
            self.assertLess(result['points'][-2]['ts'], now - (now + 9 * hour) % step)
        self.assertEqual(terminal_metric.last_seen(1), now)
        self.assertEqual(terminal_metric.last_seen(2), old)
        self.assertEqual(conn.execute('SELECT COUNT(*) FROM terminal_metric_archive WHERE terminal_id=2').fetchone()[0], 0)
        terminal.delete_terminal(2)
        self.assertIsNone(terminal_metric.last_seen(2))

    @patch('db.domain.terminal_metric.time')
    def test_all_chart_windows_have_300_distinct_buckets(self, clock):
        terminal.create_terminal('first', 'one')
        now = 210 * 86400 - 9 * 3600  # exact boundary for every window
        conn = db.get_db_connection()
        self.addCleanup(conn.close)
        with conn:
            conn.executemany('INSERT INTO terminal_metric(terminal_id,ts,cpu) VALUES(1,?,20)',
                             ((ts,) for ts in range(now - 86400, now + 290)))
            conn.executemany('INSERT INTO terminal_metric_archive(terminal_id,bucket,ts,cpu) VALUES(1,?,?,20)',
                             (((ts + 32400) // 288, ts) for ts in range(now - 30 * 86400, now + 289, 288)))
        for window, step in [(300, 1), (3600, 12), (10800, 36), (86400, 288),
                             (604800, 2016), (2592000, 8640)]:
            for offset in (0, 1, 287, 288):
                with self.subTest(window=window, offset=offset):
                    clock.time.return_value = now + offset
                    result = terminal_metric.history(1, window)
                    self.assertEqual(result['step'], step)
                    buckets = [(p['ts'] + result['offset']) // step for p in result['points']]
                    last = (now + offset + result['offset']) // step
                    self.assertEqual(buckets, list(range(last - 299, last + 1)))

    def test_ping_targets_the_correct_device_and_browser(self):
        self.register()
        terminal.create_terminal('first', 'one')
        terminal.create_terminal('second', 'two')
        for ns in (NS, '/terminal'):
            device = self.socket_client(ns, 'one')
            other = self.socket_client(ns, 'two')
            admin = self.socket_client(ns)
            viewer = self.socket_client(ns)
            if ns == NS:
                self.assertTrue(device.emit('terminal_ping', namespace=ns, callback=True))
                self.assertFalse(admin.emit('terminal_ping', namespace=ns, callback=True))
                args = (1,)
            else:
                device.emit('status', json.dumps(dict(hardware_info={}, network_info={},
                                                       audio_info={}, service_info=[])), namespace=ns)
                args = (1, True)
            for client in (admin, viewer):
                client.emit('join_terminal', *args, namespace=ns)
                client.get_received(ns)
            device.get_received(ns)
            with patch('sockets.latency.monotonic', side_effect=[1, 1, 1.015, 1.025]):
                admin.emit('measure_links', namespace=ns)
                admin.emit('measure_links', namespace=ns)
                for target in (admin, device):
                    self.assertEqual([e['name'] for e in target.get_received(ns)], ['latency_probe'])
                    manager = socketio.server.manager
                    sid = manager.sid_from_eio_sid(target.eio_sid, ns)
                    manager.trigger_callback(sid, 1, [8.2] if target == device and ns == NS else [])
            t2s = {'link': 't2s', 'ms': 8.2 if ns == NS else 25}
            self.assertEqual([e['args'][0] for e in admin.get_received(ns)], [{'link': 's2c', 'ms': 15}, t2s])
            self.assertEqual([e['args'][0] for e in viewer.get_received(ns)], [t2s])
            self.assertFalse(other.get_received(ns))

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
        for path in ['accounts', 'session', 'terminal', 'terminal_showmanage', 'swagger',
                     'audio', 'terminal_livescreen', 'terminal_status', 'password']:
            self.assertEqual(second.get('/client/manage/' + path).status_code, 200, path)
        self.assertEqual(second.get('/client/manage/screen_preset').status_code, 404)
        self.assertEqual(second.get('/client/manage/screen_preset/list').status_code, 404)
        self.register('third', '/client/manage/accounts', second)
        self.assertEqual(len(account.list_accounts()), 3)
        self.submit('/client/manage/password', dict(current_password='Test-Only!2026', new_password='Updated-2026!',
                                                   confirm_password='Updated-2026!'), second)
        self.assertIsNone(account.authenticate('second', 'Test-Only!2026'))
        self.assertIsNotNone(account.authenticate('second', 'Updated-2026!'))
        self.assertEqual(second.get('/client/manage/accounts').status_code, 302)
        self.assertEqual(self.client.get('/client/manage/accounts').status_code, 200)

    def test_swagger_requires_login_and_documents_terminal_api(self):
        path = '/client/manage/swagger'
        for suffix in ('', '/openapi.json', '/assets/swagger-ui-bundle.js'):
            self.assertEqual(self.client.get(path + suffix).location, '/client/login')
        self.register()
        home = self.client.get('/client').text
        self.assertIn('owner(127.0.0.1)', home)
        self.assertIn('API 문서 (Swagger)', home)
        for legacy, label in [('weather', '날씨 관리'), ('everline', '에버라인 관리')]:
            self.assertNotIn(label, home)
            self.assertTrue(self.client.get('/client/manage/' + legacy).location.startswith(path + '#/'))
        page = self.client.get(path).text
        self.assertIn('SwaggerUIBundle(', page)
        self.assertIn('validatorUrl: null', page)
        for asset in ('swagger-ui-bundle.js', 'swagger-ui.css'):
            with self.client.get(path + '/assets/' + asset) as response:
                self.assertEqual(response.status_code, 200)
        spec = self.client.get(path + '/openapi.json').json
        self.assertEqual(spec['components']['securitySchemes']['TerminalToken']['scheme'], 'bearer')
        self.assertEqual(spec['security'], [{'TerminalToken': []}])
        routes = {(rule.rule, method.lower()) for rule in app.url_map.iter_rules()
                  if rule.endpoint.startswith('router.api.') for method in rule.methods - {'OPTIONS', 'HEAD'}}
        self.assertEqual(routes, {(url, method) for url, methods in spec['paths'].items() for method in methods})
        for url, method in routes:
            operation = spec['paths'][url][method]
            public = url in ('/api/weather', '/api/bus')
            self.assertEqual(operation.get('security') == [], public)
            self.assertEqual(self.client.open(url, method=method.upper()).status_code, 200 if public else 401)
        self.assertIn('audio/wav', spec['paths']['/api/tts/arrival']['post']['responses']['200']['content'])

    def test_inline_password_errors(self):
        self.register()
        path = '/client/manage/accounts'
        for value, confirmation, field, message in [
            ('short', 'short', 'password', '8자리 이상'),
            ('with space', 'with space', 'password', '공백'),
            ('invalid한글입력', 'invalid한글입력', 'password', '영숫자'),
            ('Test-Only!2026', 'different', 'confirm_password', '일치하지 않습니다'),
        ]:
            response = self.submit(path, dict(username='candidate', password=value, confirm_password=confirmation))
            self.assertRegex(response.text, f'id="{field}"[^>]*is-invalid')
            self.assertIn(message, response.text)
            self.assertNotIn('alert-danger', response.text)
        self.assertEqual(len(account.list_accounts()), 1)

    @patch('modules.BusAPI.search_bus_station')
    def test_embedded_station_search(self, search):
        self.register()
        station = '/client/manage/station'
        self.assertNotIn('버스 정류소 검색', self.client.get('/client').text)
        self.assertEqual(self.client.get(station).location, '/client/manage/terminal_showmanage')
        search.return_value = [{'stationId': '228000319', 'stationName': '고진역입구'}]
        response = self.client.get(station + '/search', query_string={'keyword': ' 고진역입구 '})
        search.assert_called_once_with('고진역입구')
        self.assertEqual(response.json['data'][0]['stationId'], '228000319')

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
        one = self.client.get(path + '/list').json['data'][0]
        terminal.create_terminal('BIT2', 'second')
        api = '/api/terminal/screen_preset'
        self.assertEqual(self.client.get(api).status_code, 401)
        def screens(token=one['auth_token']):
            return self.client.get(api, headers={'Authorization': 'Bearer ' + token}).json['data']

        self.assertEqual(screens(), [])
        path += '_showmanage'
        self.assertEqual(self.client.post(path, data={'action': 'create'}).status_code, 400)
        page = self.client.get(path).text
        csrf = re.search(r'name="csrf-token" content="([^"]+)"', page)[1]
        def change(action, pid=1, valid=True, **kwargs):
            resp = self.client.post(path, data=dict(action=action, playlist_id=pid, **kwargs),
                                    headers={'X-CSRFToken':csrf, 'X-Requested-With':'XMLHttpRequest'})
            self.assertEqual(resp.status_code, 200 if valid else 400, resp.text)
            return resp.json

        self.assertIn('preset=1', change('create', name='공용')['location'])
        change('create', name='공용', valid=False)
        empty = self.client.get(path + '?preset=1').text
        self.assertIn('등록된 화면이 없습니다.', empty)
        self.assertIn('>화면 추가</button>', empty)
        self.assertNotIn('샘플 화면', empty)
        self.assertNotIn('value="sample"', empty)
        change('sample', valid=False)
        self.assertEqual(screen_show.management_view(1)['items'], [])
        row = dict(command='text', desc='메시지', value1='안내', value3=2, value4=5, order_id=4, is_active=1)
        change('save', **dict(row, command='custom'), valid=False)
        change('save', **dict(row, command='everline'), valid=False)
        change('save', **row)
        change('save', **dict(row, order_id=1, is_active=0))
        change('save', **dict(row, order_id=1))
        change('assign', terminal_id=[1,2])
        change('delete', valid=False)
        change('assign', terminal_id=[99], valid=False)
        self.assertEqual([r['id'] for r in screens()], [3,1])
        self.assertEqual(screens()[0]['preset_info']['command'], 'text')
        self.assertEqual([r['id'] for r in screens('second')], [3,1])
        self.assertIn('공용', self.client.get('/client/manage/terminal').text)
        change('up', item_id=1)
        change('save', item_id=1, **dict(row, order_id=2, value1='공유'))
        for token in [one['auth_token'], 'second']:
            self.assertEqual([r['value1'] for r in screens(token)], ['공유', '안내'])
        self.assertIn('preset=2', change('copy')['location'])
        clone = screen_show.management_view(2)
        self.assertEqual(clone['current']['devices'], 0)
        self.assertEqual(len(clone['items']), 3)
        self.assertEqual([i['is_active'] for i in clone['items']], [0,1,1])
        change('rename', 2, name='독립')
        change('remove', 2, item_id=1, valid=False)
        change('save', 2, item_id=1, valid=False, **row)
        change('assign', 2, terminal_id=2)
        second_id = screens('second')[0]['id']
        change('save', 2, item_id=second_id, **dict(row, order_id=2, value1='복사본'))
        self.assertEqual(screens('second')[0]['value1'], '복사본')
        self.assertEqual(screens()[0]['value1'], '공유')
        page = self.client.get(path + '?preset=2').text
        self.assertIn('value="2" selected>독립</option>', page)
        controls = ['id="presetSelect"', '>화면 관리</h4>', '>화면 추가</button>',
                    'id="screenShowList"', '>복사본</td>', 'id="deploy-title"', 'id="deploy"']
        positions = [page.index(control) for control in controls]
        self.assertEqual(positions, sorted(positions))
        self.assertRegex(page, r'name="terminal_id" value="2" checked')
        self.assertNotRegex(page, r'name="terminal_id" value="1" checked')
        change('remove', 2, item_id=second_id)
        self.assertEqual(len(screens('second')), 1)
        change('assign', 2)
        self.assertEqual(screens('second'), [])
        change('delete', 2)
        self.assertEqual(len(screen_show.management_view(1)['playlists']), 1)
        self.assertEqual(len(screens()), 2)

    @patch('router.client.manage.terminal_showmanage.socketio')
    def test_copy_individual_screen(self, socketio):
        self.register()
        terminal.create_terminal('BIT', 'local')
        conn = db.get_db_connection()
        self.addCleanup(conn.close)
        with conn:
            pid = screen_show.create(conn, '원본')
            other = screen_show.create(conn, '별도')
            create_test_screens(conn, pid)
            screen_show.assign(conn, pid, {1})
            conn.execute("UPDATE playlist_item SET order_id=1 WHERE id=2")
            conn.execute("UPDATE playlist_item SET order_id=10 WHERE id=4")
        path = '/client/manage/terminal_showmanage'
        page = self.client.get(path).text
        self.assertNotIn('bi-copy', page)
        self.assertIn('>화면 복사</button>', page)
        csrf = re.search(r'name="csrf-token" content="([^"]+)"', page)[1]

        def copy(item_id, playlist_id=pid, **values):
            return self.client.post(path, data=dict(action='copy_item', playlist_id=playlist_id,
                                                    item_id=item_id, **values),
                                    headers={'X-CSRFToken': csrf, 'X-Requested-With': 'XMLHttpRequest'})

        self.assertEqual(copy(1, other).status_code, 400)
        self.assertEqual(copy(999).status_code, 400)
        self.assertEqual(copy(1).status_code, 200)
        items = screen_show.management_view(pid)['items']
        self.assertEqual([(i['id'], i['order_id']) for i in items], [(1,1), (5,2), (2,3), (3,4), (4,10)])
        self.assertEqual(items[1], dict(items[0], id=5, order_id=2))
        text = 'c0;빨강 c4;청록\n흰색'
        response = copy(4, command='text', desc='수정본', order_id=10, value1=text, value3=3, value4=8)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('prompt', response.json)
        original, changed = screen_show.management_view(pid)['items'][-2:]
        self.assertEqual(original, items[-1])
        self.assertEqual((changed['value1'], changed['value3'], changed['value4'], changed['is_active']),
                         (text, '3', '8', 0))
        self.assertEqual(copy(changed['id']).status_code, 200)
        self.assertEqual(screen_show.management_view(pid)['items'][-1], dict(changed, id=7, order_id=12))
        self.assertEqual(screen_show.management_view(other)['items'], [])
        self.assertEqual(screen_show.deployment(1, start=False), {'revision': 0})
        socketio.emit.assert_not_called()

    def test_text_color_codes(self):
        self.register()
        terminal.create_terminal('BIT', 'test')
        path = '/client/manage/terminal_showmanage'
        self.submit(path, dict(action='create', name='색상'))
        page = self.client.get(path).text
        self.assertEqual(re.findall(r'data-code="(c[0-9];)"', page), [f'c{i};' for i in range(10)])
        text = 'c0;빨강c4;청록\n흰색c9;흰색'
        self.submit(path, dict(action='save', playlist_id=1, command='text', value1=text, order_id=1, is_active=1))
        self.submit(path, dict(action='assign', playlist_id=1, terminal_id=1))
        state = self.client.get('/api/terminal/screen_preset?mode=start',
                                headers={'Authorization':'Bearer test'}).json['data']
        self.assertEqual(state['screens'][0]['value1'], text)

    @patch('router.client.manage.terminal_showmanage.socketio')
    def test_save_and_publish(self, socketio):
        self.register()
        for i in (1, 2, 3):
            terminal.create_terminal(str(i), f'token{i}')
        conn = db.get_db_connection()
        self.addCleanup(conn.close)
        with conn:
            pid = screen_show.create(conn, '공유')
            create_test_screens(conn, pid)
            screen_show.assign(conn, pid, {1, 2})
        path = '/client/manage/terminal_showmanage'
        page = self.client.get(path).text
        for label in ('버스 정류소 도착 정보', '버스 정류소 날씨 정보', '에버라인 운행 정보',
                      '텍스트 출력', '화면 프리셋 수정 완료', '수정만 진행', '즉시 배포', '버스 정류소 검색'):
            self.assertIn(label, page)
        self.assertNotIn('활성화된 화면을 순서대로', page)
        self.assertNotIn('type-help', page)
        csrf = re.search(r'name="csrf-token" content="([^"]+)"', page)[1]
        def change(action, **payload):
            return self.client.post(path, data=dict(action=action, playlist_id=pid, **payload),
                                    headers={'X-CSRFToken': csrf, 'X-Requested-With': 'XMLHttpRequest'})
        def state(tid, mode):
            return self.client.get('/api/terminal/screen_preset', query_string={'mode': mode},
                                   headers={'Authorization': f'Bearer token{tid}'}).json['data']
        for tid in (1, 2):
            self.assertEqual(state(tid, 'start')['screens'][0]['value2'], '무수막 방면')
        saved = change('save', command='bus_station_arrival', is_active=1, order_id=1, item_id=1,
                       value1='228000322', value2='새 방면', value3=3, value4=5)
        self.assertTrue(saved.json['prompt'])
        self.assertEqual(state(1, 'check'), {'revision': 0})
        self.assertEqual(screen_show.voice_context(1, 1), ['228000319', '무수막 방면'])
        self.assertEqual(state(2, 'start')['screens'][0]['value2'], '새 방면')
        socketio.emit.assert_not_called()
        self.assertEqual(self.client.post(path, data=dict(action='publish', playlist_id=pid)).status_code, 400)
        self.assertEqual(change('publish').status_code, 200)
        self.assertEqual(socketio.emit.call_count, 2)
        for tid in (1, 2):
            socketio.emit.assert_any_call('reload_screens', {'revision': 1}, to=f'device:{tid}', namespace='/terminal')
            self.assertEqual(state(tid, 'check'), {'revision': 1})
            self.assertEqual(state(tid, 'start')['screens'][0]['value1'], '228000322')
            self.assertEqual(screen_show.voice_context(tid, 1), ['228000322', '새 방면'])
        self.assertEqual(state(3, 'check'), {'revision': 0})
        self.assertEqual(change('assign', terminal_id=[2,3]).status_code, 200)
        self.assertIsNone(screen_show.voice_context(1, 1))
        self.assertEqual(state(1, 'start'), {'revision': 2, 'screens': []})
        self.assertEqual(state(3, 'check'), {'revision': 1})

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

    @patch.dict(os.environ, DATA_GO_KR_SERVICEKEY='test')
    @patch('modules.providers.monotonic', side_effect=[0, 30, 59.9, 60])
    @patch('modules.providers.fetch')
    def test_bus_arrival_cache_uses_one_minute_buckets(self, fetch, clock):
        providers._load.cache_clear()
        self.addCleanup(providers._load.cache_clear)
        fetch.return_value = {'response': {'msgHeader': {'resultCode': 4}}}
        for expected in (1, 1, 1, 2):
            BusAPI.get_bus_arrival_station('123')
            self.assertEqual(fetch.call_count, expected)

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

    def test_legacy_terminal_screens(self):
        terminal.create_terminal('A','a')
        terminal.create_terminal('B','b')
        conn = db.get_db_connection()
        self.addCleanup(conn.close)
        with conn:
            conn.executescript("""
                DELETE FROM system_config WHERE config_key='shared_playlists_v1';
                CREATE TABLE terminal_screen_preset(id INTEGER PRIMARY KEY, command TEXT);
                CREATE TABLE terminal_screen_show(id INTEGER PRIMARY KEY, terminal_id, screen_preset_id,
                    is_active, order_id, desc, value1, value2, value3, value4);
                INSERT INTO terminal_screen_preset VALUES (8,'bus_station_arrival'), (4,'text');
                INSERT INTO terminal_screen_show VALUES
                    (17,1,8,1,3,'버스','228000319','무수막 방면','3','5'),
                    (18,1,4,0,1,'문구','정지',NULL,'2','7'),
                    (24,2,4,1,1,'문구','다른 단말기','','2','7');
            """)
        db.init_db()
        db.init_db()
        state = screen_show.management_view(1)
        self.assertEqual(len(state['playlists']), 2)
        self.assertEqual([r['id'] for r in state['items']], [18,17])
        row, = screen_show.active_screens(1)
        self.assertEqual((row['id'], row['order_id'], row['value2']), (17,3,'무수막 방면'))
        self.assertEqual(row['preset_info']['value2_desc'], '정류소 부가설명')
        self.assertEqual([r['id'] for r in screen_show.active_screens(2)], [24])
        self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])

    @patch.dict(os.environ, GOOGLE_TTS_API_KEY='dummy', GOOGLE_TTS_DAILY_CHARS='25000')
    @patch('modules.BusAPI.station_info', return_value={'stationName': '고진역입구'})
    @patch('modules.speech._synthesize', return_value=audio_sample(1))
    def test_arrival_preset_speech(self, synthesize, station_info):
        terminal.create_terminal('local', 'auth')
        terminal.create_terminal('other', 'other')
        conn = db.get_db_connection()
        self.addCleanup(conn.close)
        with conn:
            pid = screen_show.create(conn, '도착 안내')
            create_test_screens(conn, pid)
            screen_show.assign(conn, pid, {1})
        headers = {'Authorization': 'Bearer auth'}
        url = '/api/tts/arrival'
        data = {'routes': ['66', '66-4'], 'screenId': 1}
        for screen in (2, 3, 999):
            self.assertEqual(self.client.post(url, json=dict(data, screenId=screen), headers=headers).status_code, 404)
        other = {'Authorization': 'Bearer other'}
        self.assertEqual(self.client.post(url, json=data, headers=other).status_code, 404)
        station_info.assert_not_called()
        with conn:
            screen_show.assign(conn, pid, {1, 2})
        result = self.client.post(url, json=data, headers=headers)
        self.assertEqual(result.status_code, 200)
        station_info.assert_called_once_with('228000319')
        ssml = synthesize.call_args.args[0]['input']['ssml']
        self.assertEqual([c.args[0]['input'] for c in synthesize.call_args_list[:2]],
                         [{'text': '육십육번'}, {'text': '육십육 다시 사번'}])
        self.assertEqual(re.sub('<[^>]+>', '', ssml), '버스가 잠시 후 고진역입구무수막 방면 정류소에 도착합니다.')
        self.assertEqual(ssml.count('<break '), 2)
        self.assertEqual(self.client.post(url, json=data, headers=other).status_code, 200)
        self.assertEqual(synthesize.call_count, 3)
        with conn:
            screen_show.assign(conn, pid, {1})
        self.assertEqual(self.client.post(url, json=data, headers=other).status_code, 404)
        with conn:
            conn.execute("UPDATE playlist_item SET value2=' A&B <역> ' WHERE id=1")
        self.assertEqual(self.client.post(url, json=data, headers=headers).status_code, 200)
        self.assertIn('A&amp;B &lt;역&gt;', synthesize.call_args.args[0]['input']['ssml'])
        with conn:
            conn.execute("UPDATE playlist_item SET value2='' WHERE id=1")
        self.assertEqual(self.client.post(url, json=data, headers=headers).status_code, 200)
        self.assertIn('고진역입구 정류소에 도착합니다.', synthesize.call_args.args[0]['input']['ssml'])
        self.assertEqual(synthesize.call_count, 5)
        with conn:
            conn.execute("UPDATE playlist_item SET is_active=0 WHERE id=1")
        self.assertEqual(self.client.post(url, json=data, headers=headers).status_code, 404)

    @patch.dict(os.environ, GOOGLE_TTS_API_KEY='dummy', GOOGLE_TTS_DAILY_CHARS='25000',
                GOOGLE_TTS_VOICE='ko-KR-Neural2-A')
    @patch('modules.speech.requests.post')
    def test_speech_api(self, post):
        terminal.create_terminal('local', 'auth')
        headers = {'Authorization': 'Bearer auth'}
        url = '/api/tts/arrival'
        data = {'routes': ['7', '5002A'], 'minutes': None}
        self.assertEqual(self.client.post(url, json=data).status_code, 401)
        self.assertEqual(self.client.post(url, json={}, headers=headers).status_code, 400)
        with patch.dict(os.environ, GOOGLE_TTS_API_KEY=''):
            self.assertEqual(self.client.post(url, json=data, headers=headers).status_code, 503)
        post.assert_not_called()
        wav = audio_sample(1)
        post.return_value.status_code = 200
        post.return_value.json.return_value = {'audioContent': base64.b64encode(wav).decode()}
        result = self.client.post(url, json=data, headers=headers)
        self.assertEqual(result.mimetype, 'audio/wav')
        rate, samples = speech._read_pcm(result.data)
        self.assertEqual(rate, 24000)
        self.assertEqual(len(samples), 2 * 24000 * (30 + 320 + 240) // 1000)
        self.assertEqual(post.call_args.args[0], 'https://texttospeech.googleapis.com/v1/text:synthesize')
        self.assertEqual(post.call_args.kwargs['headers']['X-Goog-Api-Key'], 'dummy')
        payload = post.call_args.kwargs['json']
        self.assertEqual(payload['voice']['name'], 'ko-KR-Neural2-A')
        self.assertEqual(post.call_args_list[0].kwargs['json']['input'], {'text': '칠번'})
        self.assertIn('버스가 잠시 후 도착합니다.', payload['input']['ssml'])
        with patch.dict(os.environ, GOOGLE_TTS_DAILY_CHARS='0'):
            self.assertEqual(self.client.post(url, json=data, headers=headers).data, result.data)
            self.assertEqual(self.client.post(url, json={'routes': ['8']}, headers=headers).status_code, 429)
        self.assertEqual(post.call_count, 3)
        post.return_value.status_code = 403
        result = self.client.post(url, json={'routes': ['8']}, headers=headers)
        self.assertEqual(result.status_code, 502)
        self.assertNotIn('dummy', result.text)

    @patch.dict(os.environ, GOOGLE_TTS_API_KEY='dummy', GOOGLE_TTS_DAILY_CHARS='25000')
    @patch('modules.speech._synthesize', side_effect=[audio_sample(i) for i in range(1, 5)])
    def test_speech_reorders_cached_numbers_and_only_bills_new_clips(self, synthesize):
        conn = db.get_db_connection()
        self.addCleanup(conn.close)
        def used():
            return conn.execute('SELECT sum(characters) FROM tts_usage').fetchone()[0]

        speech.arrival_audio({'routes': ['66', '66-4']}, '고진역입구', '무수막 방면')
        before = used()
        self.assertEqual(before, sum(len(next(iter(c.args[0]['input'].values()))) for c in synthesize.call_args_list))
        with patch.dict(os.environ, GOOGLE_TTS_DAILY_CHARS='0', GOOGLE_TTS_API_KEY=''):
            wav = speech.arrival_audio({'routes': ['66-4', '66']}, '고진역입구', '무수막 방면')
        self.assertEqual(used(), before)
        self.assertEqual(synthesize.call_count, 3)
        rate, samples = speech._read_pcm(wav)
        self.assertEqual(samples, b'\x02\0' * 240 + bytes(2 * rate * 320 // 1000) +
                         b'\x01\0' * 240 + bytes(2 * rate * 240 // 1000) + b'\x03\0' * 240)
        speech.arrival_audio({'routes': ['66', '7', '66-4']}, '고진역입구', '무수막 방면')
        self.assertEqual(synthesize.call_count, 4)
        self.assertEqual(synthesize.call_args.args[0]['input'], {'text': '칠번'})
        self.assertEqual(used() - before, len('칠번'))

    def test_bus_stop_suffix_preserves_actual_station_name(self):
        data = {'routes': ['7']}
        self.assertIn('고진역 정류소에 도착합니다.', speech.announcement(data, '고진역'))
        self.assertIn('시청 정류소에 도착합니다.', speech.announcement(data, '시청 정류소'))
        self.assertNotIn('정류소 정류소', speech.announcement(data, '시청 정류소'))

    @patch.dict(os.environ, GOOGLE_TTS_DAILY_CHARS='0')
    def test_existing_whole_announcement_is_preserved(self):
        conn = db.get_db_connection()
        self.addCleanup(conn.close)
        data = {'routes': ['66']}
        key = speech._cache_key(speech._payload({'ssml': speech.announcement(data)}))
        with conn:
            conn.execute('INSERT INTO tts_cache(request_json,audio) VALUES (?,?)', (key, audio_sample(9)))
        self.assertEqual(speech.arrival_audio(data), audio_sample(9))

    def test_kma(self):
        self.assertEqual(weather.grid(126.978, 37.5665), (60, 127))
        self.assertEqual(weather.grid(127.2129833, 37.2460333), (64, 120))
        with self.assertRaises(providers.ProviderError):
            weather.grid(float('nan'), 37)
        self.assertIsNone(weather.number('-'))
