import json
import time
import unittest
import unittest.mock

import data_export
import mod_bridge
from telemetry_store import settings
from test_mod_bridge import BRIDGE, BridgeTests


class ExportTests(BridgeTests):
    def snapshot(self, **fields):
        base = dict(
            Schema=1,
            BridgeId=BRIDGE,
            Session='s1',
            Sequence=1,
            Uptime=50,
            MeanFrameMs=0.04,
            PeakFrameMs=2,
            UpdateFps=24000,
            UpdateFpsMin=1200,
            UpdateFpsMax=29000,
            EngineFps=14.29,
            EngineMinFps=14.29,
            EngineMaxFps=14.29,
            PlayerCount=0,
            WorldName='chernarusplus',
            Infected=40,
            Vehicles=3,
            Metrics=[dict(Source='Air"drop', Name='active', Value=2)],
        )
        return {'CDS' + k: v for k, v in {**base, **fields}.items()}

    def test_settings_are_off_by_default_and_checked(self):
        s = settings(self.p)
        self.assertEqual((s['export_metrics'], s['export_events'], s['export_folder']), (False, False, ''))
        for bad in (dict(export_metrics='yes'), dict(export_folder='relative/path')):
            with self.assertRaises(ValueError):
                settings(dict(telemetry=bad))

    def test_prometheus_file_has_fps_spread_and_escaped_labels(self):
        sample = self.store.validate(self.snapshot(), BRIDGE, self.p)
        self.p['name'] = 'Test "One"'
        text = data_export.prometheus(
            self.p, sample, dict(cpu_percent=55, ram_mb=4100), [dict(type='shot', count=30)], True
        )
        self.assertIn('serverlab_server_fps_min{server="Test \\"One\\"",server_id="one"} 1200', text)
        self.assertIn('serverlab_server_fps_max{', text)
        self.assertIn('source="Air\\"drop",name="active"} 2', text)
        self.assertIn('serverlab_events_24h{server="Test \\"One\\"",server_id="one",type="shot"} 30', text)
        self.assertEqual(text.count('# TYPE serverlab_mod_metric gauge'), 1)
        stopped = data_export.prometheus(self.p, None, dict(cpu_percent=None), [], False)
        self.assertIn('serverlab_up{server="Test \\"One\\"",server_id="one"} 0', stopped)
        self.assertNotIn('serverlab_players', stopped)

    def test_older_mod_without_spread_leaves_it_out(self):
        raw = self.snapshot()
        del raw['CDSUpdateFpsMin'], raw['CDSUpdateFpsMax']
        sample = self.store.validate(raw, BRIDGE, self.p)
        self.p['name'] = 'One'
        self.assertNotIn('server_fps_min', data_export.prometheus(self.p, sample, {}, [], True))

    def test_metrics_file_is_written_whole_in_the_profile_folder(self):
        self.p.update(name='One', telemetry=dict(enabled=True, export_metrics=True))
        (self.folder / 'snapshot0.json').write_text(json.dumps(self.snapshot()))
        self.store.sample(self.p, dict(started_wall=time.time() - 60), dict(cpu_percent=12, ram_mb=3000))
        path = self.root / 'profiles' / 'ServerLab' / 'serverlab_one.prom'
        text = path.read_text('utf-8')
        self.assertIn('serverlab_up{server="One",server_id="one"} 1', text, self.store.status(self.p)['message'])
        self.assertIn('serverlab_server_fps{server="One",server_id="one"} 24000', text)
        self.assertEqual(list(path.parent.glob('*.tmp')), [])

    def test_new_events_go_to_ndjson_once_and_rotate(self):
        self.p.update(name='One', telemetry=dict(enabled=True, export_events=True))
        self.write(1, [self.event(), self.event(Type='shot', Amount=30)])
        self.store.ingest(self.p, dict(started_wall=0))
        self.store.ingest(self.p, dict(started_wall=0))
        path = self.root / 'profiles' / 'ServerLab' / data_export.EVENTS
        lines = [json.loads(line) for line in path.read_text('utf-8').splitlines()]
        self.assertEqual([x['event_type'] for x in lines], ['player_death', 'shot'])
        self.assertEqual((lines[0]['server'], lines[0]['x'], lines[1]['amount']), ('One', 1010, 30))
        self.assertTrue(lines[0]['time'].endswith('Z'))
        with unittest.mock.patch.object(data_export, 'LIMIT', 10):
            data_export.write_events(self.p, settings(self.p), '', [(time.time(), 'game', 'shot', 1, 1, '', 1)])
        self.assertTrue(path.with_name(data_export.EVENTS + '.1').exists())
        self.assertEqual(len(path.read_text('utf-8').splitlines()), 1)

    def test_nothing_is_written_when_off(self):
        self.p['name'] = 'One'
        self.write(1, [self.event()])
        self.store.ingest(self.p, dict(started_wall=0))
        self.assertFalse((self.root / 'profiles' / 'ServerLab').exists())
        self.assertEqual(mod_bridge.summary(self.store, 'one', 0)['totals'][0]['count'], 1)


del BridgeTests

if __name__ == '__main__':
    unittest.main()
