"""Files for monitoring tools: Prometheus metrics for Grafana, and events as NDJSON for Loki, ELK and the like.

Both are written by ServerLab from data it already checked, in the server's profile folder unless the owner
chooses another. Nothing is sent anywhere; a collector on this machine reads the files.
"""

import json
import os
import time
from pathlib import Path

from core import local_path

EVENTS = 'serverlab-events.ndjson'
KEEP = 3
LIMIT = 50 * 1024 * 1024


def folder(profile, s):
    if s['export_folder']:
        return Path(s['export_folder'])
    return local_path(profile['root'], profile['profiles']) / 'ServerLab'


def validate(s):
    for key in ('export_metrics', 'export_events'):
        if type(s[key]) is not bool:
            raise ValueError(key + ' must be on/off.')
    value = s['export_folder']
    if not isinstance(value, str) or len(value) > 260 or (value and not Path(value).is_absolute()):
        raise ValueError('The export folder must be empty or a full path.')


def label(value):
    return str(value).replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n')


def prometheus(profile, sample, metrics, totals, connected):
    """Prometheus text format, one file per server, so several servers share one collector folder."""
    server = f'server="{label(profile["name"])}",server_id="{label(profile["id"])}"'
    lines = []

    def gauge(name, help_, value, extra=''):
        if value is None:
            return
        lines.append(f'# HELP serverlab_{name} {help_}')
        lines.append(f'# TYPE serverlab_{name} gauge')
        lines.append(f'serverlab_{name}{{{server}{extra}}} {float(value):g}')

    gauge('up', '1 when ServerLab receives fresh data from the server mod.', 1 if connected else 0)
    gauge('cpu_percent', 'Server process CPU, 100 is one core.', metrics.get('cpu_percent'))
    gauge('memory_megabytes', 'Server process memory.', metrics.get('ram_mb'))
    if connected and sample:
        gauge('players', 'Players online.', sample['player_count'])
        gauge('server_fps', 'Server updates per second, averaged over the sample period.', sample['fps'])
        gauge('server_fps_min', 'Lowest whole second in the sample period.', sample.get('fps_min'))
        gauge('server_fps_max', 'Highest whole second in the sample period.', sample.get('fps_max'))
        gauge('frame_ms_mean', 'Mean server frame time.', sample['frame_ms'])
        gauge('frame_ms_peak', 'Longest server frame in the period.', sample['peak_ms'])
        gauge('slow_frames', 'Frames longer than 50 ms in the period.', sample['slow_frames'])
        gauge('infected', 'Infected alive.', sample['sampled_infected'])
        gauge('vehicles', 'Cars and boats in the world.', sample['sampled_vehicles'])
        gauge('uptime_seconds', 'Seconds since the mission started.', sample['uptime'])
        for m in sample.get('metrics', []):
            extra = f',source="{label(m["source"])}",name="{label(m["name"])}"'
            gauge('mod_metric', 'A value published by a server mod through ServerLabApi.Metric.', m['value'], extra)
    for t in totals:
        gauge('events_24h', 'Events in the last 24 hours.', t['count'], f',type="{label(t["type"])}"')
    # Prometheus wants each HELP and TYPE once per metric name.
    seen, out = set(), []
    for line in lines:
        if line.startswith('#'):
            if line in seen:
                continue
            seen.add(line)
        out.append(line)
    return '\n'.join(out) + '\n'


def write_metrics(profile, s, text):
    target = folder(profile, s)
    target.mkdir(parents=True, exist_ok=True)
    path = target / f'serverlab_{profile["id"]}.prom'
    temp = path.with_suffix('.prom.tmp')  # collectors skip files that do not end in .prom
    temp.write_text(text, 'utf-8', newline='\n')
    os.replace(temp, path)


def event_lines(profile, world, events):
    for ts, source, kind, x, z, text, amount in events:
        yield json.dumps(
            dict(
                ts=round(ts, 3),
                time=time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(ts)) + 'Z',
                server=profile['name'],
                server_id=profile['id'],
                world=world,
                event_type=kind,
                source=source,
                x=round(x, 1),
                z=round(z, 1),
                text=text,
                amount=amount,
            ),
            ensure_ascii=False,
        )


def write_events(profile, s, world, events):
    if not events:
        return
    target = folder(profile, s)
    target.mkdir(parents=True, exist_ok=True)
    path = target / EVENTS
    try:
        if path.stat().st_size > LIMIT:
            for n in range(KEEP - 1, 0, -1):
                older = path.with_name(f'{EVENTS}.{n}')
                if older.exists():
                    os.replace(older, path.with_name(f'{EVENTS}.{n + 1}'))
            os.replace(path, path.with_name(EVENTS + '.1'))
            path.with_name(f'{EVENTS}.{KEEP + 1}').unlink(missing_ok=True)
    except FileNotFoundError:
        pass
    with open(path, 'a', encoding='utf-8', newline='\n') as handle:
        handle.write(''.join(line + '\n' for line in event_lines(profile, world, events)))
