"""The AI assistant connector, run as its own process against the real gateway on loopback."""

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import serverlab_mcp
from test_mobile_access import GatewayTests as Phone

SCRIPT = Path(serverlab_mcp.__file__)


class ConnectorTests(unittest.TestCase):
    post, invite = Phone.post, Phone.invite

    def setUp(self):
        Phone.setUp(self)
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.profiles = self.root / 'profiles'
        self.profiles.mkdir()
        self.connection = self.root / 'private' / 'connection.json'
        for server in self.engine.servers:
            server.update(root=str(self.root), profiles='profiles', mods=[])

    def invitation(self, scopes=('read', 'monitor'), servers=('one',)):
        data = self.invite(scopes=scopes, servers=servers)
        data['url'] = f'https://127.0.0.1:{self.port}'
        return data

    def pair(self, **access):
        serverlab_mcp.pair(self.connection, json.dumps(self.invitation(**access)), 'Assistant')
        return json.loads(self.connection.read_text())['token']

    def talk(self, *messages):
        """Starts the connector as an assistant does and returns its answers."""
        done = subprocess.run(
            [sys.executable, str(SCRIPT), '--connection', str(self.connection)],
            input=b''.join(m if isinstance(m, bytes) else json.dumps(m).encode() + b'\n' for m in messages),
            capture_output=True,
            timeout=60,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return [json.loads(line) for line in done.stdout.splitlines()]

    def use(self, name, **arguments):
        call = dict(jsonrpc='2.0', id=1, method='tools/call', params=dict(name=name, arguments=arguments))
        result = self.talk(call)[0]['result']
        text = result['content'][0]['text']
        return text if result['isError'] else json.loads(text)

    def write(self, name, text, age=0):
        path = self.profiles / name
        path.write_text(text, encoding='utf-8')
        os.utime(path, (time.time() - age,) * 2)

    def test_handshake_lists_only_read_only_tools(self):
        hello = dict(protocolVersion='2025-06-18', capabilities={}, clientInfo=dict(name='t', version='1'))
        answers = self.talk(
            dict(jsonrpc='2.0', id=0, method='server/discover'),
            dict(jsonrpc='2.0', id=1, method='initialize', params=hello),
            dict(jsonrpc='2.0', method='notifications/initialized'),
            b'not json\n',
            dict(jsonrpc='2.0', id=2, method='tools/list'),
            dict(jsonrpc='2.0', id=3, method='tools/call', params=dict(name='restart', arguments={})),
        )
        self.assertEqual([a['id'] for a in answers], [0, 1, None, 2, 3])
        self.assertEqual(answers[0]['error']['code'], -32601)
        self.assertEqual(answers[1]['result']['protocolVersion'], '2025-06-18')
        self.assertTrue(all(t['annotations']['readOnlyHint'] for t in answers[3]['result']['tools']))
        self.assertEqual(answers[4]['error']['code'], -32602)

    def test_sees_only_the_chosen_servers_and_never_commands(self):
        token = self.pair()
        self.assertEqual([s['name'] for s in self.use('list_servers')['servers']], ['Chernarus'])
        self.assertIn('Choose one server', self.use('server_report', server='Livonia'))
        self.assertEqual(self.use('server_report', server='chernarus')['server'], 'Chernarus')
        command = dict(method='action', server='one', action='stop', request='a' * 32, expires=time.time() + 60)
        self.assertEqual(self.post('/v1/request', command, token)[0], 403)
        self.assertEqual(self.post('/v1/request', dict(method='report', server='two'), token)[0], 403)
        self.assertEqual(self.engine.sent, [])

    def test_assistant_may_never_message_players(self):
        for scopes in (('read', 'monitor', 'message'), ('read', 'monitor', 'control', 'message')):
            with self.assertRaises(ValueError):
                self.invite(scopes=scopes)

    def test_read_only_assistant_gets_no_control_tools(self):
        self.pair()
        names = {t['name'] for t in self.talk(dict(jsonrpc='2.0', id=1, method='tools/list'))[0]['result']['tools']}
        self.assertNotIn('stop_server', names)
        self.assertIn('Unknown tool', str(self.talk(self.call('stop_server', server='one', owner_approved=True))))

    def call(self, name, **arguments):
        return dict(jsonrpc='2.0', id=1, method='tools/call', params=dict(name=name, arguments=arguments))

    def test_control_tools_need_the_owners_yes_and_use_a_countdown(self):
        self.pair(scopes=('read', 'monitor', 'control'))
        answers = self.talk(
            dict(jsonrpc='2.0', id=0, method='initialize', params=dict(protocolVersion='2025-06-18')),
            dict(jsonrpc='2.0', id=1, method='tools/list'),
        )
        self.assertIn('wait for a clear yes', answers[0]['result']['instructions'])
        tools = {t['name']: t for t in answers[1]['result']['tools']}
        self.assertTrue(tools['stop_server']['annotations']['destructiveHint'])
        self.assertTrue(tools['list_servers']['annotations']['readOnlyHint'])
        self.assertIn('Not done', self.use('stop_server', server='Chernarus', owner_approved=False))
        self.assertEqual(self.engine.sent, [])
        self.assertIn('not running', self.use('stop_server', server='Chernarus', owner_approved=True))
        self.assertIn('no countdown', self.use('cancel_restart', server='Chernarus', owner_approved=True))
        done = self.use('start_server', server='Chernarus', owner_approved=True)
        self.assertEqual((done['action'], self.engine.sent[-1][:2]), ('start', ('start', 'one')))
        self.engine.runtime = dict(one=dict(running=True))
        self.assertIn('already running', self.use('start_server', server='Chernarus', owner_approved=True))
        self.use('restart_server', server='Chernarus', minutes=5, owner_approved=True)
        self.assertEqual((self.engine.sent[-1][0], self.engine.sent[-1][2]['minutes']), ('restart', 5))
        self.assertIn('1 to 60', self.use('stop_server', server='Chernarus', minutes=0, owner_approved=True))
        self.assertIn('Choose one server', self.use('stop_server', server='Livonia', owner_approved=True))

    def test_running_countdown_is_only_replaced_when_asked(self):
        self.pair(scopes=('read', 'monitor', 'control'))
        self.engine.runtime = dict(one=dict(running=True))
        self.engine.servers[0]['shutdown_request'] = dict(deadline=1500.5, restart=True)
        self.assertIn('replace_countdown', self.use('stop_server', server='Chernarus', owner_approved=True))
        self.assertEqual(self.engine.sent, [])
        self.use('stop_server', server='Chernarus', replace_countdown=True, owner_approved=True)
        self.assertEqual(self.engine.sent[-1][2]['_replaces'], 1500.5)
        self.use('cancel_restart', server='Chernarus', owner_approved=True)
        self.assertEqual(self.engine.sent[-1][0], 'cancel_restart')

    def test_phones_cannot_read_logs_and_phone_invitations_are_refused(self):
        token = Phone.pair(self)
        self.assertEqual(self.post('/v1/request', dict(method='log', server='one', kind='rpt'), token)[0], 403)
        with self.assertRaises(ValueError):
            self.pair(scopes=('read', 'control'))
        self.assertFalse(self.connection.exists())

    def test_nothing_is_sent_to_another_certificate(self):
        invitation = self.invitation()
        wrong = {**invitation, 'fingerprint': '0' * 64}
        with self.assertRaisesRegex(ValueError, 'certificate'):
            serverlab_mcp.pair(self.connection, json.dumps(wrong), 'Assistant')
        serverlab_mcp.pair(self.connection, json.dumps(invitation), 'Assistant')  # the code was not used up

    def test_player_tools_need_the_players_permission(self):
        self.pair()
        names = {x['name'] for x in serverlab_mcp.Connector(self.connection).tools()}
        self.assertNotIn('follow_player', names)
        self.connection.unlink()
        self.pair(scopes=('read', 'monitor', 'players'))
        names = {x['name'] for x in serverlab_mcp.Connector(self.connection).tools()}
        self.assertTrue({'players_now', 'follow_player', 'player_activity', 'player_record'} <= names)
        self.assertNotIn('start_server', names)
        with self.assertRaises(ValueError):
            self.pair(scopes=('read', 'players'))  # positions are only for an assistant

    def test_admin_tools_need_their_permission_and_the_owners_yes(self):
        with self.assertRaises(ValueError):
            self.pair(scopes=('read', 'monitor', 'admin'))  # admin needs to see players
        self.pair(scopes=('read', 'monitor', 'players'))
        names = {x['name'] for x in serverlab_mcp.Connector(self.connection).tools()}
        self.assertNotIn('spawn_item', names)
        self.connection.unlink()
        self.pair(scopes=('read', 'monitor', 'players', 'admin'))
        names = {x['name'] for x in serverlab_mcp.Connector(self.connection).tools()}
        self.assertTrue({'set_time', 'set_weather', 'spawn_item', 'teleport_player', 'ban_player'} <= names)
        self.assertIn('Not done', self.use('set_time', server='Chernarus', hour=12, owner_approved=False))
        self.assertIn('not running', self.use('set_time', server='Chernarus', hour=12, owner_approved=True))
        self.engine.runtime = dict(one=dict(running=True))
        self.assertIn('0 to 23', self.use('set_time', server='Chernarus', hour=30, owner_approved=True))
        self.assertEqual(self.engine.sent, [])
        enqueue = self.engine.enqueue

        def answered(*args):
            job = enqueue(*args)
            job.update(status='completed', result='Time set to 12:00.')
            return job

        self.engine.enqueue = answered
        done = self.use('set_time', server='Chernarus', hour=12, owner_approved=True)
        self.assertEqual((done['status'], done['result']), ('completed', 'Time set to 12:00.'))
        action, server, params, _ = self.engine.sent[-1]
        self.assertEqual((action, server, params['command'], params['hour']), ('assistant_admin', 'one', 'time', 12))
        self.assertTrue(params['_by'].startswith('Assistant'))

    def test_invitation_pasted_with_its_explanation(self):
        text = serverlab_mcp.invitation_text(self.invitation())
        self.assertIn('do not turn off certificate checks', text)
        pasted = serverlab_mcp.read_invitation(iter(text.splitlines(keepends=True) + ['never read\n']))
        self.assertNotIn('never read', pasted)
        serverlab_mcp.pair(self.connection, 'Here it is:\n' + pasted + '\nThanks', 'Assistant')
        self.assertTrue(self.connection.exists())
        with self.assertRaisesRegex(ValueError, 'not a complete invitation'):
            serverlab_mcp.pair(self.connection, 'SERVERLAB INVITATION {"url": "x"}', 'Assistant')

    def test_revoked_access_gives_a_clear_error(self):
        self.pair()
        self.gateway.revoke(self.gateway.data['devices'][0]['id'])
        self.assertIn('Pair again', self.use('list_servers'))

    def test_logs_are_masked_and_searchable(self):
        self.pair()
        guid, steam = 'ab' * 16, '76561198000000000'
        self.write('old.RPT', 'old', age=600)
        self.write('new.RPT', f'Ørjan joined 10.1.2.3:2304 {steam} {guid}\n(id={"Q" * 43}=) hit\nboom\n')
        answer = self.use('read_log', server='one', log='rpt')
        for secret in ('10.1.2.3', steam, guid, 'Q' * 43):
            self.assertNotIn(secret, answer['text'])
        self.assertIn('Ørjan', answer['text'])
        self.assertNotIn('old', answer['text'])
        self.assertEqual(self.use('read_log', server='one', log='rpt', search='BOOM')['text'], 'boom')
        self.assertEqual(self.use('read_log', server='one', log='rpt', search='10.1.2.3')['matching_lines'], 0)
        self.assertIn('lines', self.use('read_log', server='one', log='rpt', lines=5000))
        self.assertIn('Choose a log', self.use('read_log', server='one', log='../serverDZ.cfg'))

    def test_errors_are_grouped_and_new_ones_stand_out(self):
        old = "10:00:01.100 ANIMATION (E): Can't load a.xml\n"
        self.write('error_2026-01-01_10-00-00.log', old, age=900)
        new = (
            "11:00:01.100 ANIMATION (E): Can't load a.xml\n"
            '11:00:02.100  SCRIPT    (E): NULL pointer to instance\nClass: \'Foo\'\n@mod/scripts/foo.c:12\n'
            '11:00:03.100 ENGINE       : all fine\n'
            '11:00:09.100  SCRIPT    (E): NULL pointer to instance\nClass: \'Foo\'\n@mod/scripts/foo.c:12\n'
            '11:00:10.100 NETWORK   (W): slow answer from 10.1.2.3:2302\n'
        )
        self.write('error_2026-01-01_11-00-00.log', new)
        self.write('DayZServer_x64_2026-01-01_11-00-00.RPT', new)
        self.write(
            'crash_2026-01-01_10-30-00.log', '-----\nold one\n-----\nUnhandled exception\nReason: Access violation\n'
        )
        self.pair()
        answer = self.use('find_errors', server='one')
        self.assertEqual((answer['errors'], answer['warnings']), (2, 1))
        first = answer['problems'][0]
        self.assertEqual(
            (first['count'], first['new'], first['first'], first['last']), (2, True, '11:00:02', '11:00:09')
        )
        self.assertIn('foo.c:12', first['text'])
        self.assertFalse(answer['problems'][1]['new'])
        self.assertNotIn('10.1.2.3', json.dumps(answer))
        self.assertEqual(answer['latest_crash_log']['text'], 'Unhandled exception\nReason: Access violation')

    def test_error_and_script_logs_are_told_apart(self):
        self.write('script_2026-01-01_11-00-00.log', 'script text', age=5)
        self.write('error_2026-01-01_11-00-00.log', 'error text')
        self.pair()
        for kind in ('script', 'error'):
            self.assertEqual(self.use('read_log', server='one', log=kind)['text'], kind + ' text')

    def test_activity_has_totals_but_no_places(self):
        sample = dict(
            api=1, metrics=[dict(source='econ', name='money', value=5)], vehicles=[dict(type='Car', x=1, z=2)]
        )
        events = dict(totals=[dict(source='game', type='shot', name='Shots fired', count=3, last=1.7e9)], dropped=0)
        self.engine.analytics.query = lambda p, hours: dict(
            hours=hours, status=dict(connected=True, sample=sample), events=events, heat=[dict(x=1)], layer=[]
        )
        self.pair()
        answer = self.use('server_activity', server='one')
        self.assertEqual((answer['totals'][0]['count'], answer['vehicles'], answer['metrics'][0]['value']), (3, 1, 5))
        self.assertNotIn('"x"', json.dumps(answer))

    def test_phones_cannot_ask_for_errors(self):
        token = self.post('/v1/pair', dict(code=self.invite()['code'], name='Phone'))[1]['result']['token']
        self.assertNotEqual(self.post('/v1/request', dict(method='errors', server='one'), token)[0], 200)

    def test_large_log_reads_only_the_end(self):
        self.pair()
        self.write('big.RPT', 'x' * 79 + '\n' + ('y' * 79 + '\n') * 10000 + 'last\n')
        answer = self.use('read_log', server='one', log='rpt', lines=2)
        self.assertTrue(answer['searched_only_the_end'])
        self.assertTrue(answer['text'].endswith('\nlast'))

    def test_report_shows_crashes_and_waiting_updates(self):
        self.pair()
        self.engine.servers[0]['mods'] = [
            dict(title='A', installed_updated=1, remote_updated=2),
            dict(title='B', installed_updated=2, remote_updated=2),
            dict(title='C', remote_updated=2),
        ]
        self.write('DayZServer.mdmp', 'x')
        self.write('crash_1.log', 'x')
        self.write('script_1.log', 'x')
        answer = self.use('server_report', server='one')
        self.assertEqual([m['update_waiting'] for m in answer['mods']], [True, False, False])
        self.assertEqual({c['name'] for c in answer['crashes']}, {'DayZServer.mdmp', 'crash_1.log'})
        self.assertEqual([f['name'] for f in answer['logs']], ['script_1.log'])

    def test_server_without_a_folder_still_gives_a_report(self):
        self.pair()
        self.engine.servers[0]['root'] = ''
        self.assertIn('no folder', self.use('server_report', server='one')['note'])

    def test_unexpected_failure_keeps_the_session(self):
        class Broken:
            def call(self, name, given):
                raise RuntimeError('secret detail')

        ask = json.dumps(dict(jsonrpc='2.0', id=1, method='tools/call', params=dict(name='list_servers')))
        target = io.BytesIO()
        serverlab_mcp.serve(Broken(), [ask, json.dumps(dict(jsonrpc='2.0', id=2, method='ping'))], target)
        answers = [json.loads(line) for line in target.getvalue().splitlines()]
        self.assertEqual([answers[0]['error']['code'], answers[1]['result']], [-32603, {}])
        self.assertNotIn('secret detail', target.getvalue().decode())

    def test_history_keeps_gaps_and_stays_short(self):
        points = serverlab_mcp.thin([dict(ts=i, engine=None, fps=9, cpu=i) for i in range(720)])
        self.assertEqual(len(points), 30)
        self.assertIsNone(points[0]['fps'])
        self.assertEqual(points[0]['cpu'], 11.5)


if __name__ == '__main__':
    unittest.main()
