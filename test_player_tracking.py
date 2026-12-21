import json
import tempfile
import time
import unittest
from pathlib import Path

import mod_bridge
import player_book
import player_tracking
from telemetry_store import TelemetryStore

BRIDGE = 'a' * 32
STEAM = '76561198000000007'


class Tracking(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.folder = self.root / 'profiles' / 'CDSTelemetry'
        self.folder.mkdir(parents=True)
        self.p = dict(id='one', root=str(self.root), profiles='profiles', map_size=15360, mods=[])
        self.p['telemetry'] = dict(enabled=True, collect_names=True, collect_ids=True)
        self.store = TelemetryStore(self.root)

    def walk(self, start, steps, name='Krusse', steam=STEAM):
        with self.store.lock, self.store.db() as db:
            for n in range(steps):
                player = dict(name=name, id=steam, x=1000 + 30 * n, z=2000, health=100, ping=40)
                player_tracking.record(db, 'one', start + 15 * n, [player])

    def test_trail_follows_a_player_by_name_steam_id_or_guid(self):
        now = time.time()
        self.walk(now - 300, 5)
        for who in ('kruss', STEAM, player_book.guid(STEAM)):
            trail = player_tracking.trail(self.store, 'one', who, now - 3600)
            self.assertEqual(len(trail['points']), 5)
            self.assertEqual(trail['metres_moved'], 120)
            self.assertEqual(trail['last_seen']['x'], 1120)
        with self.assertRaisesRegex(ValueError, 'No player'):
            player_tracking.trail(self.store, 'one', 'nobody', now - 3600)

    def test_positions_are_kept_at_most_every_15_seconds_and_anonymous_players_are_not(self):
        now = time.time()
        with self.store.lock, self.store.db() as db:
            for n in range(10):
                player_tracking.record(db, 'one', now + n, [dict(name='A', id='', x=1, z=1, health=1, ping=1)])
            player_tracking.record(db, 'one', now + 20, [dict(name='Player 3', id='', x=1, z=1, health=1, ping=1)])
            self.assertEqual(db.execute('SELECT COUNT(*) FROM trail').fetchone()[0], 1)

    def test_actions_from_the_mod_name_who_did_what(self):
        def event(kind, text, **who):
            base = dict(Uptime=90, Source='game', Type=kind, X=500, Z=600, Text=text, Amount=1, **who)
            return {'CDS' + k: v for k, v in base.items()}

        events = [
            event('item_picked', 'AKM', Actor='Krusse', ActorId=STEAM),
            event('tent_placed', 'MediumTent', Actor='Krusse', ActorId=STEAM),
            event('item_dropped', 'Apple', Actor='Other', ActorId='not-an-id'),
            event('shot', ''),
        ]
        batch = dict(Schema=1, BridgeId=BRIDGE, Session='s', Batch=1, Uptime=100, Dropped=0, Events=events)
        (self.folder / 'events1.json').write_text(json.dumps({'CDS' + k: v for k, v in batch.items()}))
        new = mod_bridge.ingest(self.store, self.p, self.folder, BRIDGE, {})
        self.assertTrue(all(len(e) == 7 for e in new))  # exports keep their format
        done = player_tracking.activity(self.store, 'one', STEAM, time.time() - 3600)
        self.assertEqual(sorted(a['what'] for a in done['actions']), ['picked up', 'placed tent'])
        self.assertEqual(done['totals'], {'picked up': 1, 'placed tent': 1})
        other = player_tracking.activity(self.store, 'one', 'other', time.time() - 3600)
        self.assertEqual([a['item'] for a in other['actions']], ['Apple'])

    def test_live_players_get_guid_and_place(self):
        players = player_tracking.now_online(
            dict(players=[dict(name='K', id=STEAM, x=4500, z=9100, health=88.4, ping=30)])
        )
        self.assertEqual(players[0]['guid'], player_book.guid(STEAM))
        self.assertIn('4.5 km east', players[0]['where'])

    def test_online_list_adds_place_and_health_when_the_mod_knows_the_player(self):
        rows = player_book.parse_players(
            '0   1.2.3.4:2302  40   ' + 'a' * 32 + '(OK)  K\n1   5.6.7.8:2302  60   ' + 'b' * 32 + '(?)  Other'
        )
        online = player_tracking.online(rows, dict(players=[dict(name='K', x=4500, z=9100, health=88.4, ping=30)]))
        self.assertEqual([(r['slot'], r['name'], r['health']) for r in online], [(0, 'K', 88), (1, 'Other', None)])
        self.assertIn('4.5 km east', online[0]['where'])
        self.assertEqual(player_tracking.online(rows, None)[0]['where'], '')

    def test_old_positions_and_actions_are_pruned(self):
        self.walk(1000, 3)
        with self.store.lock, self.store.db() as db:
            player_tracking.prune(db, 'one', 5000)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM trail').fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
