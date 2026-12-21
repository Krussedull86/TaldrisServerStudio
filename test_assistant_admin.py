"""In-game admin commands an AI assistant may ask for: checks and how each one is carried out."""

import types
import unittest
from unittest.mock import patch

import assistant_admin as admin

ROWS = (
    '0   1.2.3.4:2302  40   ' + 'a' * 32 + '(OK)  Krussedull\n'
    '1   5.6.7.8:2302  60   ' + 'b' * 32 + '(OK)  Krusse Junior\n'
    '(2 players in total)'
)


class Engine:
    def __init__(self, running=True):
        self.manager = types.SimpleNamespace(running=lambda p: running)
        self.sent, self.bans = [], []
        sample = dict(players=[dict(name='Krussedull', x=100.4, z=200.6, health=100, ping=40)])
        self.analytics = types.SimpleNamespace(status=lambda p: dict(sample=sample))
        self.players = types.SimpleNamespace(add_ban=lambda *a: self.bans.append(a) or 7)

    def rcon(self, p, text):
        self.sent.append(text)
        return ROWS if text == 'players' else ''

    def sync_bans(self, servers):
        return 'Bans written, 1 kicked'


class CheckTests(unittest.TestCase):
    def test_only_known_commands_with_checked_arguments(self):
        for body in (
            dict(command='exec', text='#shutdown'),
            dict(command='time', hour=24),
            dict(command='time', hour='12'),
            dict(command='weather'),
            dict(command='weather', rain=2),
            dict(command='spawn', item='Medium Tent', player='K'),
            dict(command='spawn', item='MediumTent'),
            dict(command='horde', player='K', count=500),
            dict(command='teleport', player='K', x=-1, z=5),
            dict(command='say', message='line\nbreak'),
            dict(command='ban', player='K', minutes=-5),
            dict(command='kick', player=''),
        ):
            with self.subTest(body=body), self.assertRaises(ValueError):
                admin.check(body)
        self.assertEqual(admin.check(dict(command='weather', fog=0.5, extra=1)), dict(command='weather', fog=0.5))
        self.assertEqual(admin.check(dict(command='kick', player='  Krusse  '))['reason'], 'Administrator action')
        self.assertEqual(admin.check(dict(command='horde', player='K'))['count'], 10)


class RunTests(unittest.TestCase):
    def run_command(self, engine, **body):
        with patch('mod_bridge.send', side_effect=lambda p, s, name, arg: f'{name}:{arg}') as send:
            return admin.run(engine, dict(id='one'), admin.check(body), 'Assistant Jarvina'), send

    def test_game_commands_pass_their_argument_and_unknown_ones_are_refused(self):
        engine = Engine()
        self.assertEqual(
            self.run_command(engine, command='game', name='camp', argument='fort  8 Krussedull')[0],
            'camp:fort 8 Krussedull',
        )
        self.assertEqual(self.run_command(engine, command='game', name='ai_clear')[0], 'ai_clear:')
        for bad in (dict(name='ping'), dict(name='camp', argument='a\nb'), dict(name='camp', argument='x' * 201)):
            with self.assertRaises(ValueError):
                admin.check(dict(command='game', **bad))

    def test_mod_commands_get_their_arguments_in_order(self):
        engine = Engine()
        self.assertEqual(self.run_command(engine, command='time', hour=12)[0], 'time:12')
        self.assertEqual(self.run_command(engine, command='weather', overcast=1, rain=0.5)[0], 'overcast:1.0\nrain:0.5')
        self.assertEqual(
            self.run_command(engine, command='spawn', item='MediumTent', player='Krusse Junior')[0],
            'spawn:MediumTent Krusse Junior',
        )
        self.assertEqual(self.run_command(engine, command='horde', player='K', count=3)[0], 'horde:3 K')
        self.assertEqual(self.run_command(engine, command='teleport', player='K', x=10, z=20)[0], 'teleport:10 20 K')
        # To another player: the position comes from the latest telemetry snapshot.
        self.assertEqual(
            self.run_command(engine, command='teleport', player='Junior', to_player='krussedull')[0],
            'teleport:100 201 Junior',
        )

    def test_kick_and_ban_find_one_player_by_name(self):
        engine = Engine()
        self.assertEqual(self.run_command(engine, command='kick', player='junior')[0], 'Krusse Junior was kicked.')
        self.assertEqual(engine.sent[-1], 'kick 1 Administrator action')
        # The exact name wins over a name that only contains it.
        result = self.run_command(engine, command='ban', player='Krussedull', reason='Cheating', minutes=60)[0]
        self.assertIn('ban #7', result)
        self.assertEqual(engine.bans[-1], ('a' * 32, 'Cheating', 60, ['one'], 'Assistant Jarvina', 'Krussedull'))
        with self.assertRaisesRegex(ValueError, 'More than one'):
            self.run_command(engine, command='kick', player='krusse')
        with self.assertRaisesRegex(ValueError, 'No player'):
            self.run_command(engine, command='kick', player='Nobody')

    def test_nothing_runs_on_a_stopped_server(self):
        engine = Engine(running=False)
        with self.assertRaisesRegex(ValueError, 'not running'):
            self.run_command(engine, command='say', message='Hello')
        self.assertEqual(engine.sent, [])


if __name__ == '__main__':
    unittest.main()
