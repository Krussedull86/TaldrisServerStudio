import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

import mod_bridge
from telemetry_store import TelemetryStore

BRIDGE = 'a' * 32


class BridgeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.folder = self.root / 'profiles' / 'CDSTelemetry'
        self.folder.mkdir(parents=True)
        (self.folder / 'config.json').write_text(json.dumps(dict(BridgeId=BRIDGE)))
        self.p = dict(
            id='one', root=str(self.root), profiles='profiles', map_size=15360, telemetry=dict(enabled=True), mods=[]
        )
        self.store = TelemetryStore(self.root)

    def event(self, **fields):
        base = dict(Uptime=90, Source='game', Type='player_death', X=1010, Z=2020, Text='player', Amount=1)
        return {'CDS' + k: v for k, v in {**base, **fields}.items()}

    def write(self, n, events, session='s1', bridge=BRIDGE, **fields):
        base = dict(Schema=1, BridgeId=bridge, Session=session, Batch=n, Uptime=100, Dropped=0, Events=events)
        path = self.folder / f'events{n % 120}.json'
        path.write_text(json.dumps({'CDS' + k: v for k, v in {**base, **fields}.items()}))
        return path

    def read(self, seen=None):
        mod_bridge.ingest(self.store, self.p, self.folder, BRIDGE, {} if seen is None else seen)
        return mod_bridge.summary(self.store, 'one', time.time() - 3600)

    def test_events_are_counted_once_and_placed_on_the_map(self):
        path = self.write(1, [self.event(), self.event(X=1090), self.event(Type='shot', Amount=30)], Dropped=4)
        self.read()
        os.utime(path, (time.time() + 1,) * 2)  # read again after an agent restart
        result = self.read()
        self.assertEqual({t['type']: t['count'] for t in result['totals']}, dict(player_death=2, shot=30))
        self.assertEqual(result['dropped'], 4)
        self.assertEqual(mod_bridge.places(self.store, 'one', 'player_death', 0), [dict(x=1050, z=2050, count=2)])
        self.assertEqual(self.store.query(self.p, 1, 'shot')['layer'][0]['count'], 30)
        self.assertLess(abs(result['totals'][0]['last'] - (path.stat().st_mtime - 11)), 2)

    def test_faulty_and_foreign_events_are_skipped(self):
        self.write(1, [self.event(Type='Bad type!'), self.event(X=-5), self.event(Amount='x'), {}, 7, self.event()])
        self.write(2, [self.event()], bridge='b' * 32)
        self.write(3, [self.event()] * 201)
        (self.folder / 'events4.json').write_text('{"CDSSchema": 1, "CDSEv')
        self.assertEqual([t['count'] for t in self.read()['totals']], [1])

    def test_half_written_file_is_read_when_complete(self):
        seen = {}
        (self.folder / 'events1.json').write_text('{"CDSSch')
        self.read(seen)
        self.write(1, [self.event()])
        self.assertEqual(self.read(seen)['totals'][0]['count'], 1)

    def test_old_events_are_removed(self):
        os.utime(self.write(1, [self.event()]), (time.time() - 9 * 86400,) * 2)
        self.read()
        with self.store.db() as db:
            mod_bridge.prune(db, 'one', time.time() - 7 * 86400)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM events').fetchone()[0], 0)
        self.read()  # the file is still there, but must not come back
        self.assertEqual(mod_bridge.summary(self.store, 'one', 0)['totals'], [])

    def test_snapshot_extras_are_optional_and_bounded(self):
        self.assertEqual(mod_bridge.extras({}, 15360)['api'], 0)
        raw = dict(
            ApiVersion=1,
            Commands=['ping', 'bad name!', 5],
            Metrics=[dict(CDSSource='econ', CDSName='money', CDSValue=5), dict(CDSName='no source')],
            VehicleList=[dict(CDSType='OffroadHatchback', CDSX=1, CDSZ=2, CDSHealth=90), dict(CDSType='X', CDSX=-1)],
        )
        result = mod_bridge.extras(raw, 15360)
        self.assertEqual((result['commands'], len(result['metrics']), len(result['vehicles'])), (['ping'], 1, 1))
        with self.assertRaises(ValueError):
            mod_bridge.extras(dict(Commands=['a'] * 51), 15360)

    def test_fixed_engine_fps_is_replaced_by_the_measured_rate(self):
        raw = dict(Schema=1, BridgeId=BRIDGE, Session='s', Sequence=1, Uptime=5, MeanFrameMs=1, PeakFrameMs=2)
        fixed = dict(EngineFps=14.29, EngineMinFps=14.29, EngineMaxFps=14.29, UpdateFps=1000)
        real = dict(EngineFps=40, EngineMinFps=20, EngineMaxFps=60, UpdateFps=41)
        self.assertEqual(TelemetryStore.validate({**raw, **fixed}, BRIDGE, self.p)['engine_fps'], 1000)
        self.assertEqual(TelemetryStore.validate({**raw, **real}, BRIDGE, self.p)['engine_fps'], 40)

    def answer(self, **fields):
        target = self.folder / 'command.json'
        end = time.monotonic() + 5
        while not target.exists() and time.monotonic() < end:
            time.sleep(0.02)
        self.asked = json.loads(target.read_text())
        target.unlink()
        data = dict(CDSBridgeId=BRIDGE, CDSId=self.asked['CDSId'], CDSDone=True, CDSText='ok')
        (self.folder / 'result.json').write_text(json.dumps({**data, **fields}))

    def test_command_is_answered(self):
        sample = dict(commands_allowed=True, commands=['ping'])
        server = threading.Thread(target=self.answer)
        server.start()
        self.assertEqual(mod_bridge.send(self.p, sample, 'ping', 'x'), 'ok')
        server.join()
        self.assertEqual((self.asked['CDSCommandName'], self.asked['CDSArgument']), ('ping', 'x'))

    def test_commands_are_refused_or_withdrawn(self):
        on = dict(commands_allowed=True, commands=['ping'])
        for sample, name, argument in (
            (None, 'ping', ''),
            (dict(on, commands_allowed=False), 'ping', ''),
            (on, 'shutdown', ''),
            (on, 'ping', 'two\nlines'),
        ):
            with self.assertRaises(ValueError):
                mod_bridge.send(self.p, sample, name, argument, wait=0.1)
        self.assertFalse((self.folder / 'command.json').exists())
        with self.assertRaisesRegex(ValueError, 'withdrawn'):
            mod_bridge.send(self.p, on, 'ping', '', wait=0.3)
        self.assertFalse((self.folder / 'command.json').exists())


if __name__ == '__main__':
    unittest.main()
