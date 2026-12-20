"""The phone gateway over real loopback HTTPS. No firewall rule, agent or DayZ process is touched."""

import hashlib
import http.client
import json
import ssl
import tempfile
import time
import types
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import mobile_access
from mobile_access import Gateway


class Loopback(mobile_access.ThreadingHTTPServer):
    """Binds to a free loopback port in place of the public address."""

    def __init__(self, address, handler):
        super().__init__(('127.0.0.1', 0), handler)


class Engine:
    def __init__(self, home):
        self.home = Path(home)
        self.servers = [dict(id='one', name='Chernarus'), dict(id='two', name='Livonia')]
        self.manager = types.SimpleNamespace(state=dict(servers=self.servers))
        self.runtime = {}
        self.cpu = {}
        self.jobs = {}
        self.sent = []
        self.analytics = types.SimpleNamespace(query=lambda p, hours: dict(history=[dict(cpu=1)], players=['Secret']))

    def log(self, text):
        pass

    def redact(self, text):
        return str(text)

    def profile(self, key):
        return next(p for p in self.servers if p['id'] == key)

    def snapshot(self):
        return dict(version='test', build=1, state=dict(servers=self.servers), runtime=self.runtime, cpu=self.cpu)

    def enqueue(self, action, server, params, actor):
        self.sent.append((action, server, params, actor))
        job = dict(id=uuid.uuid4().hex, status='queued', result='')
        self.jobs[job['id']] = job
        return job


class GatewayTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        for item in (
            patch.object(mobile_access, 'ThreadingHTTPServer', Loopback),
            patch('mobile_firewall.ensure_rule'),
            patch('mobile_firewall.remove_rule'),
        ):
            item.start()
            self.addCleanup(item.stop)
        self.engine = Engine(folder.name)
        self.gateway = Gateway(self.engine)
        self.addCleanup(self.gateway.stop)
        self.gateway.configure(dict(enabled=True, public_url='https://phone.example:8788'))
        self.port = self.gateway.server.server_address[1]

    def post(self, path, body, token=None, headers=None):
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        client = http.client.HTTPSConnection('127.0.0.1', self.port, context=context, timeout=10)
        try:
            client.connect()
            self.served = hashlib.sha256(client.sock.getpeercert(True)).hexdigest()
            auth = {'Authorization': 'Bearer ' + token} if token else {}
            client.request('POST', path, json.dumps(body), {**auth, **(headers or {})})
            answer = client.getresponse()
            return answer.status, json.loads(answer.read())
        finally:
            client.close()

    def invite(self, scopes=('read', 'control', 'message'), servers=('one',)):
        return self.gateway.new_pairing(dict(servers=list(servers), scopes=list(scopes)))

    def pair(self, **access):
        code, answer = self.post('/v1/pair', dict(code=self.invite(**access)['code'], name='Phone'))
        self.assertEqual(code, 200, answer)
        return answer['result']['token']

    def command(self, action, **extra):
        return {
            **dict(method='action', server='one', action=action, request=uuid.uuid4().hex, expires=time.time() + 60),
            **extra,
        }

    def status(self, token):
        code, answer = self.post('/v1/request', dict(method='status'), token)
        self.assertEqual(code, 200, answer)
        return answer['result']

    def test_invitation_names_the_served_certificate_and_works_once(self):
        invitation = self.invite()
        self.assertEqual(self.post('/v1/pair', dict(code=invitation['code'], name='Phone'))[0], 200)
        self.assertEqual(self.served, invitation['fingerprint'])
        self.assertEqual(self.post('/v1/pair', dict(code=invitation['code'], name='Phone'))[0], 403)

    def test_expired_invitation_is_refused(self):
        invitation = self.invite()
        for item in self.gateway.pairings.values():
            item['expires'] = time.time() - 1
        self.assertEqual(self.post('/v1/pair', dict(code=invitation['code'], name='Phone'))[0], 403)

    def test_token_is_required_and_never_stored_in_clear_text(self):
        token = self.pair()
        self.assertEqual(self.post('/v1/request', dict(method='status'))[0], 403)
        self.assertEqual(self.post('/v1/request', dict(method='status'), 'x' * 64)[0], 403)
        self.assertNotIn(token, self.gateway.path.read_text())

    def test_revoked_and_expired_devices_lose_access(self):
        token = self.pair()
        self.gateway.data['devices'][0]['expires'] = time.time() - 1
        self.assertEqual(self.post('/v1/request', dict(method='status'), token)[0], 403)
        token = self.pair()
        self.gateway.revoke(self.gateway.data['devices'][1]['id'])
        self.assertEqual(self.post('/v1/request', dict(method='status'), token)[0], 403)

    def test_phone_only_reaches_its_own_servers(self):
        token = self.pair()
        self.assertEqual([s['id'] for s in self.status(token)['servers']], ['one'])
        self.assertEqual(self.post('/v1/request', self.command('start', server='two'), token)[0], 403)
        self.assertEqual(self.post('/v1/request', dict(method='analytics', server='two'), token)[0], 403)
        self.assertEqual(self.engine.sent, [])

    def test_each_permission_is_separate(self):
        reader = self.pair(scopes=['read'])
        self.assertEqual(self.post('/v1/request', self.command('start'), reader)[0], 403)
        writer = self.pair(scopes=['read', 'message'])
        self.assertEqual(self.post('/v1/request', self.command('stop'), writer)[0], 403)
        self.assertEqual(self.post('/v1/request', self.command('say', message='Hello'), writer)[0], 200)
        self.assertEqual([item[0] for item in self.engine.sent], ['say'])

    def test_only_listed_actions_and_valid_values_are_accepted(self):
        token = self.pair()
        self.assertEqual(self.post('/v1/request', self.command('delete_profile'), token)[0], 403)
        for body in (
            self.command('stop', minutes=0),
            self.command('stop', minutes=61),
            self.command('stop', minutes='5'),
            self.command('say', message='two\nlines'),
            self.command('say', message='x' * 241),
            self.command('start', request='short'),
            self.command('start', expires=time.time() - 1),
            self.command('start', expires=time.time() + 600),
        ):
            self.assertEqual(self.post('/v1/request', body, token)[0], 400, body)
        self.assertEqual(self.engine.sent, [])

    def test_repeated_request_is_only_run_once(self):
        token = self.pair()
        body = self.command('restart', minutes=5)
        self.assertFalse(self.post('/v1/request', body, token)[1]['result']['duplicate'])
        self.assertTrue(self.post('/v1/request', body, token)[1]['result']['duplicate'])
        self.assertEqual(len(self.engine.sent), 1)

    def test_browsers_and_unknown_paths_are_refused(self):
        token = self.pair()
        body = dict(method='status')
        self.assertEqual(self.post('/v1/request', body, token, {'Origin': 'https://example.com'})[0], 403)
        self.assertEqual(self.post('/v1/owner', body, token)[0], 403)

    def test_pairing_guesses_are_rate_limited(self):
        answers = [self.post('/v1/pair', dict(code='wrong', name='Phone'))[1]['error'] for _ in range(9)]
        self.assertIn('expired or invalid', answers[0])
        self.assertIn('Too many requests', answers[-1])

    def test_players_come_from_steam_query_without_the_telemetry_mod(self):
        token = self.pair()
        self.engine.runtime = dict(
            one=dict(running=True, health=dict(responding=True, players=0, max_players=60), telemetry=dict(sample=None))
        )
        server = self.status(token)['servers'][0]
        self.assertEqual((server['players'], server['max_players']), (0, 60))
        self.engine.runtime['one'].update(
            health=dict(responding=False, players=9), telemetry=dict(sample=dict(player_count=4, engine_fps=50))
        )
        server = self.status(token)['servers'][0]
        self.assertEqual((server['players'], server['max_players'], server['fps']), (4, None, 50))

    def test_countdown_is_told_apart_from_the_schedule(self):
        token = self.pair()
        self.engine.runtime = dict(one=dict(running=True, launch=dict(restart_due=2000)))
        server = self.status(token)['servers'][0]
        self.assertEqual((server['restart_at'], server['countdown'], server['next_action']), (2000, False, 'restart'))
        for restart, action in ((False, 'stop'), (True, 'restart')):
            self.engine.servers[0]['shutdown_request'] = dict(deadline=1500, restart=restart)
            server = self.status(token)['servers'][0]
            self.assertEqual((server['restart_at'], server['countdown'], server['next_action']), (1500, True, action))

    def test_cpu_cores_reach_the_phone(self):
        token = self.pair()
        self.assertIsNone(self.status(token)['host_cpu'])
        self.engine.cpu = dict(total=25.1, cores=[90, 10, 0, 0])
        self.engine.runtime = dict(one=dict(running=True, cpu_share=26, cpu_busiest_thread=96, cpu_allowed=[0, 1]))
        answer = self.status(token)
        self.assertEqual(answer['host_cpu'], self.engine.cpu)
        server = answer['servers'][0]
        self.assertEqual((server['cpu_share'], server['cpu_busiest_thread'], server['cpu_allowed']), (26, 96, [0, 1]))

    def test_replacing_a_countdown_names_the_one_on_screen(self):
        token = self.pair()
        self.assertEqual(self.post('/v1/request', self.command('stop', minutes=1, replaces=1500.25), token)[0], 200)
        self.assertEqual(self.engine.sent[0][2]['_replaces'], 1500.25)
        self.assertEqual(self.post('/v1/request', self.command('stop', minutes=1, replaces='x'), token)[0], 400)

    def test_history_has_no_player_names(self):
        answer = self.post('/v1/request', dict(method='analytics', server='one'), self.pair())[1]
        self.assertEqual(set(answer['result']), {'history', 'hours'})


if __name__ == '__main__':
    unittest.main()
