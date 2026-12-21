"""Single-owner headless server engine shared by desktop, service and Discord."""

import copy
import json
import os
import queue
import re
import shutil
import threading
import time
import uuid
import zipfile
from collections import deque
from pathlib import Path
import psutil
from core import Manager, validate, local_path, validate_mod
from config_documents import Document, digest, catalog
from steam_services import steam_arguments, result_summary, details, provision
from steam_status import plain_terminal
from process_registry import save_processes
from rcon_client import server_command

EDITABLE = {
    'player_log',
    'dzsa_auto_check',
    'dzsa_public_ip',
    'performance',
    'telemetry',
    'name',
    'root',
    'steamcmd',
    'steam_user',
    'login_mode',
    'workshop',
    'config',
    'profiles',
    'port',
    'mods',
    'markers',
    'map_size',
    'map_image',
    'extra_args',
    'auto_firewall',
    'query_enabled',
    'auto_update',
    'update_minutes',
    'mission',
    'max_players',
    'start_after_install',
    'update_game',
    'scheduled_restart',
    'restart_mode',
    'restart_times',
    'restart_interval',
    'maintenance_backup',
    'backup_keep',
    'crash_recovery',
    'rcon_config',
    'local_scan_root',
    'autostart',
    'programs',
    'log_rotation_enabled',
    'log_keep_days',
    'log_keep_archives',
    'log_max_mb',
    'mod_restart_enabled',
    'mod_grace_minutes',
}


def offline_job(fn):
    def wrapped(self, p, *args, **kwargs):
        if not hasattr(self, 'offline_owner'):
            self.offline_owner = threading.local()
        owned = getattr(self.offline_owner, 'keys', set())
        outer = p['id'] not in owned
        with self.manager.lock:
            if outer:
                self.editable(p)
                self.manager.busy.add(p['id'])
                owned.add(p['id'])
                self.offline_owner.keys = owned
        try:
            return fn(self, p, *args, **kwargs)
        finally:
            if outer:
                with self.manager.lock:
                    self.manager.busy.discard(p['id'])
                    owned.discard(p['id'])

    return wrapped


class HostEngine:
    def __init__(self, home, service=False):
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.service = service
        self.events = deque(maxlen=1000)
        self.event_id = 0
        self.event_lock = threading.RLock()
        self.secrets = []
        self.manager = Manager(self.home, self.log)
        from telemetry_store import TelemetryStore

        self.analytics = TelemetryStore(self.home)
        self.analytics_procs = {}
        self.analytics_due = {}
        self.resource_warnings = {}
        self.warning_last = {}
        self.jobs = {}
        self.queue = queue.Queue()
        self.stop_event = threading.Event()
        self.worker = None
        self.schedule_thread = None
        self.console = ''
        self.pty = None
        self.secrets = []
        self.steam_profile = None
        self.check_due = {}
        self.retries = {}
        self.crashes = {}
        self.health = {}
        self.health_due = {}
        self.metric_procs = {}
        from cpu_cores import CoreMeter

        self.core_meter = CoreMeter()
        self.rcon_locks = {}
        self.pending_upgrade_exe = None
        self.fast_threads = []
        self.program_due = {}
        self.program_runtime = {}
        self.pending_keys = set()
        self.pending_lock = threading.Lock()
        self.discord = None
        from dzsa_check import LauncherChecks

        self.dzsa = LauncherChecks(self)
        from player_book import PlayerBook

        self.players = PlayerBook(self.home)
        self.player_due = {}
        self.player_busy = set()
        self.bans_due = 0
        from companion_programs import CompanionPrograms

        self.companions = CompanionPrograms()
        for p in self.manager.state['servers']:
            if p['root'] and (Path(p['root']) / '.taldris-restore.json').exists():
                try:
                    if self.manager.running(p):
                        raise ValueError('The server is running. Stop it before repairing the interrupted restore.')
                    from restore_transaction import recover

                    recover(p['root'])
                    p.update(
                        maintenance_state='failed',
                        maintenance_error='The interrupted restore has been repaired. Check files before starting again.',
                        desired_running=False,
                    )
                    self.log(p['name'] + ': restore journal processed.')
                except Exception as error:
                    p.update(maintenance_state='failed', maintenance_error=str(error), desired_running=False)
                    self.log(p['name'] + ': restore requires review: ' + str(error))
            if self.manager.running(p):
                p['desired_running'] = True
            if p.get('maintenance_state') in ('backup', 'steam', 'deploy'):
                p.update(
                    maintenance_state='failed', maintenance_error='Previous maintenance was interrupted. Try again.'
                )
        self.manager.save()

    def redact(self, text):
        text = str(text)
        for value in self.secrets:
            if value:
                text = text.replace(value, '[skjult]')
        text = re.sub(r'(?i)(RConPassword|passwordAdmin|password|token)(\s*[=:]\s*)([^\s;,]+)', r'\1\2[skjult]', text)
        return text

    def log(self, message):
        message = self.redact(message)
        with self.event_lock:
            self.event_id += 1
            event = dict(id=self.event_id, time=time.time(), text=message)
            self.events.append(event)
            with (self.home / 'host.log').open('a', encoding='utf-8') as file:
                file.write(time.strftime('%Y-%m-%d %H:%M:%S') + ' ' + message + '\n')
            if (self.home / 'host.log').stat().st_size > 5 * 1024**2:
                old = self.home / 'host.previous.log'
                old.unlink(missing_ok=True)
                (self.home / 'host.log').replace(old)

    def profile(self, key):
        matches = [p for p in self.manager.state['servers'] if p['id'] == key or p['name'] == key]
        if len(matches) != 1:
            raise ValueError('Choose a unique server ID from Overview.')
        return matches[0]

    def editable(self, p):
        if not p.get('root', '').strip():
            raise ValueError('Choose a server folder first.')
        if self.manager.running(p) or (
            p['id'] in self.manager.busy and p['id'] not in getattr(getattr(self, 'offline_owner', None), 'keys', set())
        ):
            raise ValueError('Stop the server and wait for jobs to finish.')
        for other in self.manager.state['servers']:
            if (
                other['id'] != p['id']
                and (self.manager.running(other) or other['id'] in self.manager.busy)
                and Path(other['root']).resolve() == Path(p['root']).resolve()
            ):
                raise ValueError('Another active profile uses the same folder.')

    def snapshot(self, since=0):
        with self.manager.lock:
            runtime = {}
            for p in self.manager.state['servers']:
                record = self.manager.launches.get(p['id'])
                running = self.manager.running(p)
                entry = dict(
                    running=running,
                    busy=p['id'] in self.manager.busy,
                    health=self.health.get(p['id'], {}),
                    programs=self.program_runtime.get(p['id'], []),
                )
                if record:
                    entry['launch'] = {k: v for k, v in record.items() if k not in ('proc', 'baseline')}
                    if entry['health'].get('checked', 0) < record['started_wall']:
                        entry['health'] = {'responding': False}
                    entry.update(pid=record['pid'], uptime=max(0, int(time.time() - record['started_wall'])))
                    if running:
                        try:
                            proc = self.metric_procs.get((record['pid'], record['started_wall']))
                            if proc is None:
                                proc = psutil.Process(record['pid'])
                                self.metric_procs[(record['pid'], record['started_wall'])] = proc
                            entry['ram_mb'] = round(proc.memory_info().rss / 1024**2)
                            entry['cpu_percent'] = round(proc.cpu_percent(None), 1)
                            entry.update(self.core_meter.server(p['id'], entry['cpu_percent']))
                            entry['disk_free_gb'] = round(shutil.disk_usage(p['root']).free / 1024**3, 1)
                        except (psutil.Error, OSError):
                            pass
                telemetry = self.analytics.status(p)
                if not running:
                    telemetry.update(connected=False, sample=None, message='Server stopped')
                entry['dzsa'] = self.dzsa.status(p['id'])
                entry['telemetry'] = telemetry
                entry['performance'] = record.get('performance', {}) if record else {}
                entry['resource_warning'] = self.resource_warnings.get(p['id'], '')
                runtime[p['id']] = entry
            state = copy.deepcopy(self.manager.state)
            with self.event_lock:
                events = [copy.deepcopy(e) for e in self.events if e['id'] > since]
            from release_info import VERSION, BUILD

            return dict(
                version=VERSION,
                build=BUILD,
                state=state,
                runtime=runtime,
                cpu=self.core_meter.host,
                events=events,
                event_id=self.event_id,
                jobs=[j for j in self.jobs.values() if j['status'] in ('queued', 'running')]
                + [j for j in self.jobs.values() if j['status'] not in ('queued', 'running')][-50:],
                console=self.redact(plain_terminal(self.console[-100000:])),
                steam_profile=self.steam_profile,
                service=self.service,
            )

    def patch_state(self, changes):
        from server_schedule import next_restart

        boolean = {
            'player_log',
            'dzsa_auto_check',
            'auto_firewall',
            'query_enabled',
            'auto_update',
            'start_after_install',
            'update_game',
            'scheduled_restart',
            'maintenance_backup',
            'crash_recovery',
            'autostart',
            'log_rotation_enabled',
            'mod_restart_enabled',
        }
        prepared = []
        with self.manager.lock:
            for change in changes:
                p = self.profile(change['id'])
                candidate = copy.deepcopy(p)
                for key, pair in change['fields'].items():
                    if key not in EDITABLE:
                        raise ValueError('This setting cannot be changed from the panel: ' + key)
                    if p.get(key) != pair.get('before'):
                        raise ValueError('Settings were changed by another client. Reload them.')
                    if key in boolean and not isinstance(pair['after'], bool):
                        raise ValueError(key + ' must be on/off.')
                    candidate[key] = pair['after']
                if any(
                    k
                    in {
                        'name',
                        'root',
                        'steamcmd',
                        'steam_user',
                        'login_mode',
                        'workshop',
                        'config',
                        'profiles',
                        'port',
                        'mods',
                        'mission',
                        'extra_args',
                        'auto_firewall',
                        'query_enabled',
                    }
                    for k in change['fields']
                ) and (self.manager.running(p) or p['id'] in self.manager.busy):
                    raise ValueError('Stop the server before changing server settings.')
                export = {'export_metrics', 'export_events', 'export_folder'}

                def collection(value):
                    return {k: v for k, v in (value or {}).items() if k not in export}

                # Export files are written by ServerLab itself, so they can change while the server runs.
                if (
                    'telemetry' in change['fields']
                    and self.manager.running(p)
                    and collection(p.get('telemetry')) != collection(candidate.get('telemetry'))
                ):
                    raise ValueError(
                        'Stop the server before changing telemetry collection settings, then install/update the bridge.'
                    )
                from runtime_tools import validate_runtime

                validate_runtime(candidate)
                from dzsa_check import validate_settings

                validate_settings(candidate)
                if 'programs' in change['fields'] and p['id'] in self.manager.busy:
                    raise ValueError('Wait for the server job to finish before changing the EXE list.')
                if candidate['root']:
                    validate(candidate)
                if candidate.get('restart_mode', 'clock') not in ('clock', 'interval'):
                    raise ValueError('Unknown restart schedule.')
                next_restart(candidate)
                if not 1 <= int(candidate.get('backup_keep', 10)) <= 100:
                    raise ValueError('Retain 1–100 backups.')
                prepared.append((p, candidate))
            for p, candidate in prepared:
                p.update(candidate)
                request = p.get('shutdown_request')
                if (
                    request
                    and request.get('source') == 'mod_update'
                    and request['phase'] == 'countdown'
                    and (not p.get('auto_update') or not p.get('mod_restart_enabled'))
                ):
                    p.pop('shutdown_request', None)
                    p['mod_restart_note'] = 'Automatic mod restart disabled.'
                    self.log(p['name'] + ': automatic mod restart cancelled because the setting was disabled.')
            self.manager.save()
        return True

    def remove_profile(self, key, expected):
        from batch_import import fingerprint
        from core import DEFAULT

        with self.manager.lock, self.pending_lock:
            p = self.profile(key)
            if fingerprint(p) != expected:
                raise ValueError('The profile has changed. Reload it before deleting.')
            if self.manager.running(p) or key in self.manager.busy or self.steam_profile == key:
                raise ValueError('Stop the server and wait for jobs to finish before deleting the profile.')
            if any(j.get('server') == key and j.get('status') in ('queued', 'running') for j in self.jobs.values()):
                raise ValueError('The profile has queued or running jobs. Wait for them to finish.')
            original = self.manager.state
            state = dict(original)
            state['servers'] = [q for q in original['servers'] if q['id'] != key]
            if not state['servers']:
                blank = copy.deepcopy(DEFAULT)
                blank.update(
                    id=uuid.uuid4().hex,
                    name='New server',
                    login_mode='anonymous',
                    mission='dayzOffline.chernarusplus',
                    max_players=40,
                )
                state['servers'].append(blank)
            if 'discord' in state:
                state['discord'] = copy.deepcopy(state['discord'])
                state['discord'].get('server_roles', {}).pop(key, None)
            self.manager.state = state
            try:
                self.manager.save()
            except Exception:
                self.manager.state = original
                raise
            for mapping in (
                self.manager.procs,
                self.manager.launches,
                self.check_due,
                self.retries,
                self.crashes,
                self.health,
                self.health_due,
                self.rcon_locks,
                self.program_runtime,
                self.program_due,
            ):
                mapping.pop(key, None)
            try:
                save_processes(self.manager)
            except OSError as error:
                self.log('Could not update the process registry after deleting the profile: ' + str(error))
            self.log(
                'Windows panel: server profile deleted • '
                + p['name']
                + ' • '
                + key
                + '. Server files, mods, backups and world data are preserved.'
            )
            return {'selected': state['servers'][0]['id'], 'removed': key}

    def enqueue(self, action, server='', params=None, actor='Windows-panel'):
        with self.manager.lock:
            return self._enqueue(action, server, params, actor)

    def _enqueue(self, action, server='', params=None, actor='Windows-panel'):
        if self.stop_event.is_set() or getattr(self, 'upgrade_pending', False):
            raise ValueError('The agent is shutting down or updating. Try again shortly.')
        if self.queue.qsize() > 50:
            raise ValueError('The job queue is full.')
        p = self.profile(server) if server else None
        key = (action, p['id'] if p else '')
        with self.pending_lock:
            if key in self.pending_keys:
                raise ValueError('This job is already queued or running.')
            self.pending_keys.add(key)
        job = dict(
            id=uuid.uuid4().hex,
            action=action,
            server=p['id'] if p else '',
            actor=str(actor),
            status='queued',
            created=time.time(),
        )
        self.jobs[job['id']] = job
        if action in {
            'start',
            'force_stop',
            'restart',
            'stop',
            'cancel_restart',
            'players',
            'bans',
            'lock',
            'unlock',
            'say',
            'kick',
            'ban',
            'unban',
            'program_status',
            'mod_command',
            'assistant_admin',
            'players_search',
            'players_online',
            'player_detail',
            'ban_list',
            'ban_add',
            'ban_remove',
            'ban_import',
            'ban_export',
            'ban_read_server',
            'ban_sync',
        }:
            thread = threading.Thread(target=self.perform, args=(job, params or {}, key), daemon=True)
            self.fast_threads = [t for t in self.fast_threads if t.is_alive()]
            self.fast_threads.append(thread)
            thread.start()
        else:
            self.queue.put((job, params or {}, key))
        return copy.deepcopy(job)

    def start(self):
        from release_info import VERSION, BUILD

        settings = self.manager.state.get('updates', {})
        if (
            settings.get('pending_version') == VERSION
            and settings.get('pending_build') == BUILD
            and settings.get('pending_exe')
            and Path(settings['pending_exe']).is_file()
        ):
            from host_security import atomic_private

            path = Path(settings['pending_exe']).resolve()
            if path.is_relative_to((self.home / 'program_versions').resolve()):
                atomic_private(self.home / 'active_program.json', {'exe': str(path)})
        self.log('Background agent started • ' + VERSION + ' / build ' + str(BUILD))
        self.worker = threading.Thread(target=self.work, daemon=True)
        self.worker.start()
        self.schedule_thread = threading.Thread(target=self.schedule, daemon=True)
        self.schedule_thread.start()
        for p in self.manager.state['servers']:
            if (
                p.get('desired_running')
                and p.get('autostart', True)
                and p.get('maintenance_state') != 'failed'
                and not self.manager.running(p)
            ):
                self.enqueue('start', p['id'], actor='Background agent startup')

    def work(self):
        while not self.stop_event.is_set():
            try:
                job, params, key = self.queue.get(timeout=0.5)
            except queue.Empty:
                continue
            self.perform(job, params, key)
            self.queue.task_done()

    def perform(self, job, params, key):
        job['status'] = 'running'
        self.log(job['actor'] + ': ' + job['action'] + ' • ' + job['server'])
        try:
            if params.get('_mobile_deadline') and time.time() > params['_mobile_deadline']:
                raise ValueError('Mobile command expired before execution. Refresh status before trying again.')
            result = self.execute(job['action'], job['server'], params)
            raw = json.dumps(result, ensure_ascii=False) if isinstance(result, (dict, list)) else str(result)
            if len(raw.encode()) > 64000:
                from host_security import protect_file

                folder = self.home / 'job_results'
                folder.mkdir(exist_ok=True)
                path = folder / (job['id'] + '.txt')
                path.write_text(raw, encoding='utf-8')
                protect_file(path)
                result = {'artifact': path.name, 'size': path.stat().st_size}
            job.update(status='completed', result=result, finished=time.time())
            self.log('Completed: ' + job['action'] + ' • ' + job['server'])
        except Exception as error:
            job.update(status='failed', error=self.redact(error), finished=time.time())
            self.log('ERROR ' + job['action'] + ': ' + self.redact(error))
        finally:
            with self.pending_lock:
                self.pending_keys.discard(key)
            if len(self.jobs) > 150:
                for old in list(self.jobs)[:50]:
                    if self.jobs[old]['status'] in ('completed', 'failed'):
                        self.jobs.pop(old, None)
                        (self.home / 'job_results' / (old + '.txt')).unlink(missing_ok=True)

    def sync_bans(self, servers=None):
        """Writes the ban list to every server's files; running servers reload it and lose banned players."""
        from rcon_client import config_path

        lines = []
        for p in self.manager.state['servers']:
            if servers and p['id'] not in servers:
                continue
            try:
                folder = config_path(p).parent
                if not folder.is_dir() or not Path(p['root']).is_dir():
                    lines.append(p['name'] + ': skipped, no server or BattlEye folder.')
                    continue
                running = self.manager.running(p)
                if running:
                    # BattlEye keeps bans in memory and would write over the file; save its list first.
                    self.rcon(p, 'writeBans')
                counts = self.players.write_files(p['id'], folder, p['root'])
                kicked = 0
                if running:
                    self.rcon(p, 'loadBans')
                    for slot, reason in self.players.to_kick(p['id']):
                        self.rcon(p, f'kick {slot} {reason or "Banned"}')
                        kicked += 1
                lines.append(
                    f'{p["name"]}: {counts["battleye"]} BattlEye and {counts["dayz"]} DayZ bans'
                    + (f', live, {kicked} kicked' if running else ', used at next start')
                )
            except (OSError, ValueError, TimeoutError) as error:
                lines.append(p['name'] + ': not updated. ' + str(error)[:200])
        self.log('Bans • ' + ' | '.join(lines))
        return '\n'.join(lines)

    def poll_players(self, p):
        from player_book import parse_players

        try:
            rows = parse_players(self.rcon(p, 'players'))
            joined, left = self.players.record(p['id'], rows)
            if joined or left:
                self.log(f'{p["name"]}: players {len(rows)} online, {len(joined)} joined, {len(left)} left.')
            for slot, reason in self.players.to_kick(p['id']):
                self.rcon(p, f'kick {slot} {reason or "Banned"}')
                self.log(p['name'] + ': kicked a banned player from slot ' + str(slot) + '.')
        except (OSError, ValueError, TimeoutError) as error:
            self.log(p['name'] + ': player log could not read RCon: ' + str(error)[:160])
        finally:
            self.player_busy.discard(p['id'])

    def rcon(self, p, text):
        with self.rcon_locks.setdefault(p['id'], threading.RLock()):
            return server_command(p, text)

    def execute(self, action, server, params):
        p = self.profile(server) if server else None
        if action == 'dzsa_check':
            if not self.manager.running(p):
                raise ValueError('Start the server before checking DZSA.')
            from dzsa_check import query_port

            query_port(p)
            if not p.get('query_enabled', True):
                raise ValueError('Enable Steam query monitoring before checking DZSA.')
            self.dzsa.update(p, True, self.manager.launches.get(p['id'], {}), self.health.get(p['id'], {}), manual=True)
            return 'DZSA check queued. Read the result under Automation → DZSA Launcher.'
        if action == 'rcon_setup':
            self.editable(p)
            from rcon_setup import setup

            result = setup(p, params.get('port'), params.get('password'))
            self.manager.save()
            return result
        if action == 'start':
            self.retries.pop(p['id'], None)
            self.start_server(p, params.get('reason', 'start'))
            p['desired_running'] = True
            self.manager.save()
            return 'Server process started. Check server status and RPT.'
        if action == 'force_stop':
            p['desired_running'] = False
            p.pop('shutdown_request', None)
            self.retries.pop(p['id'], None)
            self.manager.force_stop(p)
            self.manager.save()
            return 'Force-stop request sent.'
        if action in ('restart', 'stop'):
            with self.rcon_locks.setdefault(p['id'], threading.RLock()):
                active = p.get('shutdown_request')
                if params.get('_mobile_deadline') and active:
                    # A phone may replace the countdown it was showing, never one it has not seen.
                    seen = params.get('_replaces')
                    if active['phase'] == 'stopping':
                        raise ValueError('The server is already shutting down.')
                    if seen is None or abs(seen - active['deadline']) > 0.01:
                        raise ValueError('Another countdown is active. Refresh the status and try again.')
                if not self.manager.running(p):
                    raise ValueError('The server is not running.')
                minutes = int(params.get('minutes', 10))
                if not 1 <= minutes <= 1440:
                    raise ValueError('Choose 1–1440 minutes.')
                self.rcon(
                    p,
                    'say -1 Server '
                    + ('restart' if action == 'restart' else 'shutdown')
                    + ' in '
                    + str(minutes)
                    + ' minutes. Please find a safe place.',
                )
                p['shutdown_request'] = dict(
                    deadline=time.time() + minutes * 60,
                    restart=action == 'restart',
                    phase='countdown',
                    announced=[minutes],
                )
                if active and active.get('source') == 'mod_update':
                    p['mod_restart_note'] = 'The announced mod restart was replaced by another countdown.'
                self.manager.save()
                return 'Countdown changed.' if active else 'Countdown started.'
        if action == 'cancel_restart':
            with self.rcon_locks.setdefault(p['id'], threading.RLock()):
                request = p.get('shutdown_request')
                if not request or request['phase'] != 'countdown':
                    raise ValueError('No countdown is available to cancel.')
                self.rcon(p, 'say -1 Scheduled restart/shutdown cancelled.')
                if request.get('source') == 'mod_update':
                    p['mod_restart_snooze_until'] = time.time() + max(5, int(p['update_minutes'])) * 60
                    p['mod_restart_note'] = 'Mod restart cancelled; it will be reconsidered during a later mod check.'
                p.pop('shutdown_request', None)
                self.manager.save()
                return 'Countdown cancelled.'
        if action == 'players_online':
            import player_tracking
            from player_book import parse_players

            if not self.manager.running(p):
                return []
            sample = self.analytics.status(p).get('sample')
            return player_tracking.online(parse_players(self.rcon(p, 'players')), sample)
        if action == 'players_search':
            return self.players.search(params.get('text', ''))
        if action == 'player_detail':
            return self.players.detail(params.get('guid', ''))
        if action == 'ban_list':
            return self.players.bans(bool(params.get('include_removed')))
        if action == 'ban_add':
            servers = params.get('servers', '*')
            number = self.players.add_ban(
                params.get('value', ''),
                params.get('reason', ''),
                params.get('minutes', 0),
                servers,
                params.get('by', 'ServerLab'),
                params.get('name', ''),
            )
            return 'Ban #' + str(number) + ' saved.\n' + self.sync_bans(None if servers == '*' else servers)
        if action == 'ban_remove':
            self.players.remove_ban(params.get('ban'), params.get('by', 'ServerLab'))
            return 'Ban removed.\n' + self.sync_bans()
        if action == 'ban_import':
            added, skipped = self.players.import_text(params.get('text', ''), params.get('servers', '*'))
            return (
                f'{added} bans imported, {skipped} skipped (already banned, expired or not an ID).\n' + self.sync_bans()
            )
        if action == 'ban_export':
            return self.players.export(params.get('format', 'json'))
        if action == 'ban_read_server':
            # Bans made in game or by other tools, taken into ServerLab's list for this server.
            from rcon_client import config_path

            if self.manager.running(p):
                self.rcon(p, 'writeBans')
            text = ''
            for path in (config_path(p).parent / 'bans.txt', Path(p['root']) / 'ban.txt'):
                if path.is_file():
                    text += path.read_text('utf-8-sig', 'replace') + '\n'
            added, skipped = self.players.import_text(text, [p['id']], 'server files')
            return f'{added} bans read from {p["name"]}, {skipped} skipped (already in the list or expired).'
        if action == 'ban_sync':
            return self.sync_bans()
        if action in ('players', 'bans', 'lock', 'unlock', 'say', 'kick', 'ban', 'unban'):
            text = {'players': 'players', 'bans': 'bans', 'lock': '#lock', 'unlock': '#unlock'}.get(action)
            if action == 'say':
                text = 'say -1 ' + str(params.get('message', ''))
            if action in ('kick', 'ban'):
                player = int(params['player'])
                reason = str(params.get('reason', 'Administrator action'))
                if player < 0:
                    raise ValueError('Invalid player ID.')
                text = (
                    action
                    + ' '
                    + str(player)
                    + ' '
                    + ((str(max(0, int(params.get('minutes', 0)))) + ' ') if action == 'ban' else '')
                    + reason
                )
            if action == 'unban':
                text = 'removeBan ' + str(max(0, int(params['ban'])))
            # A ban by player number is also kept in ServerLab's list when the player's GUID is known.
            known = next((r for r in self.players.online.get(p['id'], []) if r['slot'] == params.get('player')), None)
            result = self.rcon(p, text)
            if action in ('ban', 'unban'):
                self.rcon(p, 'writeBans')
            if action == 'ban' and known:
                try:
                    minutes = max(0, int(params.get('minutes', 0)))
                    self.players.add_ban(known['guid'], reason, minutes, [p['id']], 'RCon', known['name'])
                except ValueError:
                    pass  # already in the list
            return result or 'RCon confirmed the command.'
        if action in ('program_start', 'program_stop', 'program_restart'):
            with self.manager.lock:
                if p['id'] in self.manager.busy:
                    raise ValueError('Wait for the server job to finish.')
                program = next(
                    (copy.deepcopy(x) for x in p.get('programs', []) if x['id'] == params.get('program_id')), None
                )
                if program is None:
                    raise ValueError('The program is not in this server profile. Save the EXE list first.')
                self.manager.busy.add(p['id'])
            try:
                self.log('EXE ' + action + ' • ' + p['name'] + ' • ' + program['path'])
                result = self.companions.control(program, action.removeprefix('program_'), self.log, self.stop_event)
                self.program_runtime[p['id']] = self.companions.statuses(p.get('programs', []))
                return result
            finally:
                with self.manager.lock:
                    self.manager.busy.discard(p['id'])
        if action == 'program_status':
            result = self.companions.statuses(p.get('programs', []))
            self.program_runtime[p['id']] = result
            return result
        if action == 'performance_apply':
            with self.manager.lock:
                if not self.manager.running(p):
                    raise ValueError('Start the server before applying live process controls.')
                record = self.manager.launches[p['id']]
                result = self.manager.performance.apply(p, record['pid'])
                record['performance'] = result
                return 'CPU scheduling and memory policy applied. Worker count and FPS limit take effect after restart.'
        if action == 'telemetry_install':
            self.editable(p)
            from telemetry_store import install

            with self.manager.lock:
                self.editable(p)
                result = install(p)
                self.manager.save()
            return result
        if action == 'assistant_admin':
            import assistant_admin

            checked = assistant_admin.check(params)
            by = str(params.get('_by', 'Assistant'))[:80]
            self.log(
                p['name']
                + ': '
                + by
                + ' (owner approved) '
                + checked['command']
                + ' '
                + assistant_admin.describe(checked)
            )
            result = assistant_admin.run(self, p, checked, by)
            self.log(p['name'] + ': ' + checked['command'] + ' • ' + self.redact(result))
            return result
        if action == 'mod_command':
            from mod_bridge import send

            if not self.manager.running(p):
                raise ValueError('Start the server before sending a command.')
            name = str(params.get('name', ''))
            result = send(p, self.analytics.status(p).get('sample'), name, params.get('argument', ''))
            self.log(p['name'] + ': server mod command ' + name + ' • ' + result)
            return result
        if action == 'analytics':
            result = self.analytics.query(p, params.get('hours', 1))
            if not self.manager.running(p):
                result['status'].update(connected=False, sample=None, message='Server stopped')
            return result
        if action == 'rotate_logs':
            return self.rotate_logs(p)
        if action == 'mods':
            return [
                {
                    'index': i,
                    **{
                        key: m.get(key)
                        for key in (
                            'folder',
                            'id',
                            'title',
                            'enabled',
                            'load_mode',
                            'source',
                            'installed_updated',
                            'remote_updated',
                        )
                    },
                }
                for i, m in enumerate(p['mods'])
            ]
        if action == 'backups':
            return [
                {'archive': f.name, 'size_mb': round(f.stat().st_size / 1024**2, 2), 'created': f.stat().st_mtime}
                for f in sorted((self.home / 'backups' / p['id']).glob('*.zip'), reverse=True)
            ]
        if action == 'files':
            return catalog(p)
        if action == 'file_history':
            doc = Document(p, params['file'], self.home)
            version = params.get('version')
            if not version:
                return sorted(f.name for f in doc.history_dir.glob('*') if f.name != 'source.json')
            doc.restore(doc.history_dir / version)
            return doc.text
        if action == 'file_restore':
            self.editable(p)
            doc = Document(p, params['file'], self.home)
            if digest(doc.original) != params['base']:
                raise ValueError('The file has changed. Fetch its current SHA before restoring.')
            doc.restore(doc.history_dir / params['version'])
            doc.save()
            return 'Configuration version restored with backup.'
        if action == 'logs':
            if not p.get('root', '').strip():
                raise ValueError('Choose a server folder first.')
            folder = local_path(p['root'], p['profiles'])
            files = [f for f in folder.glob('*') if f.suffix.casefold() in ('.rpt', '.log', '.adm') and f.is_file()]
            if not files:
                raise ValueError('No server logs found.')
            path = max(files, key=lambda f: f.stat().st_mtime)
            with path.open('rb') as file:
                file.seek(max(0, path.stat().st_size - 16000))
                return self.redact(file.read().decode('utf-8', errors='replace'))
        if action == 'schedule_set':
            allowed = {
                'scheduled_restart',
                'restart_mode',
                'restart_times',
                'restart_interval',
                'auto_update',
                'update_minutes',
                'update_game',
                'crash_recovery',
                'maintenance_backup',
                'backup_keep',
                'autostart',
                'mod_restart_enabled',
                'mod_grace_minutes',
                'log_rotation_enabled',
                'log_keep_days',
                'log_keep_archives',
                'log_max_mb',
            }
            if set(params) - allowed:
                raise ValueError('Unknown operations setting.')
            self.patch_state(
                [{'id': p['id'], 'fields': {k: {'before': p.get(k), 'after': v} for k, v in params.items()}}]
            )
            return 'Operations settings saved. Native restart schedules apply from the next server start.'
        if action == 'workshop_search':
            from steam_services import search

            return [
                {'id': i['id'], 'title': i['title']}
                for i in search(str(params.get('query', '')), int(params.get('page', 1)))
            ][:20]
        if action == 'local_mod_scan':
            from local_mods import scan_mods

            return scan_mods(params['root'])
        if action == 'local_mod_add':
            self.editable(p)
            from local_mods import inspect_mod, import_mods

            info = inspect_mod(params['path'])
            added, skipped = import_mods(p, [info], load_mode=params.get('mode', 'client'))
            self.manager.save()
            return {'added': len(added), 'skipped': skipped}
        if action == 'mod_collection':
            self.editable(p)
            from steam_services import collection

            items = collection(params['id'])
            existing = {m.get('id') for m in p['mods']}
            mode = params.get('mode', 'client')
            count = 0
            for item in items:
                if item['id'] in existing:
                    continue
                mod = dict(
                    folder='@' + item['id'],
                    id=item['id'],
                    title=item['title'],
                    enabled=True,
                    load_mode=mode,
                    server=mode == 'server',
                    remote_updated=item['updated'],
                )
                validate_mod(mod)
                p['mods'].append(mod)
                existing.add(item['id'])
                count += 1
            self.manager.save()
            return str(count) + ' mods added.'
        if action == 'bootstrap':
            return self.bootstrap(p)
        if action == 'create_config':
            self.editable(p)
            return provision(
                p,
                name=p['name'],
                players=p.get('max_players', 40),
                mission=p.get('mission', 'dayzOffline.chernarusplus'),
            )
        if action == 'backup':
            return self.backup(p)
        if action == 'restore':
            return self.restore(p, params['archive'])
        if action == 'clone':
            return self.clone(p, params)
        if action == 'rollback_mods':
            return self.rollback_mods(p)
        if action == 'maintenance':
            return self.maintenance(p, bool(params.get('restart', False)))
        if action == 'steam':
            return self.steam(p, params.get('kind', 'all'), params.get('ids'), bool(params.get('chained', False)))
        if action == 'check_mods':
            return self.check_mods(p)
        if action == 'mod_add':
            self.editable(p)
            from steam_services import workshop_id

            item = details([workshop_id(str(params['id']))])[0]
            if item['file_type'] != 0:
                raise ValueError('Choose a Workshop mod rather than a collection.')
            if any(m.get('id') == item['id'] for m in p['mods']):
                raise ValueError('The mod already exists.')
            mode = params.get('mode', 'client')
            mod = dict(
                folder='@' + item['id'],
                id=item['id'],
                title=item['title'],
                enabled=True,
                load_mode=mode,
                server=mode == 'server',
                remote_updated=item['updated'],
            )
            validate_mod(mod)
            p['mods'].append(mod)
            self.manager.save()
            return item['title']
        if action in ('mod_remove', 'mod_mode', 'mod_move'):
            self.editable(p)
            i = int(params['index'])
            mod = p['mods'][i]
            if action == 'mod_remove':
                p['mods'].pop(i)
            elif action == 'mod_mode':
                candidate = dict(mod, load_mode=params['mode'], server=params['mode'] == 'server')
                validate_mod(candidate)
                mod.update(candidate)
            else:
                p['mods'].insert(max(0, min(len(p['mods']) - 1, int(params['position']))), p['mods'].pop(i))
            self.manager.save()
            return 'Mod list saved.'
        if action == 'document_save':
            from mission_settings import check_config_edit

            check_config_edit(self.manager, p, params['file'])
            doc = Document(p, params['file'], self.home)
            if digest(doc.original) != params['base']:
                raise ValueError('The file was changed by another client.')
            doc.text = params['text']
            warnings = doc.warnings()
            doc.save()
            return {'file': doc.relative, 'warnings': warnings}
        if action == 'list_add':
            self.editable(p)
            kind = params['list']
            if kind not in ('whitelist.txt', 'priority.txt', 'ban.txt'):
                raise ValueError('Unknown access list.')
            uid = str(params['uid']).strip()
            if not re.fullmatch(r'[A-Za-z0-9+/=_-]{10,80}', uid):
                raise ValueError('Invalid ID. Use the ID format required by this DayZ list.')
            path = local_path(p['root'], kind)
            old = path.read_text('utf-8-sig') if path.exists() else ''
            if uid not in re.split(r'[;\s]+', old):
                if path.exists():
                    shutil.copy2(path, path.with_name(path.name + '.' + str(time.time_ns()) + '.bak'))
                path.write_text(old.rstrip() + '\n' + uid + '\n', encoding='utf-8')
            return 'Access list saved.'
        if action == 'program_prepare':
            from program_updates import check, download, stage_install

            settings = self.manager.state.setdefault('updates', {})
            info = check(settings.get('repository', 'Krussedull86/TaldrisServerStudio'), settings.get('channel', 'dev'))
            if not info['newer']:
                return 'No newer application version is available.'
            exe = stage_install(info, download(info, self.home / 'program_updates'), self.home)
            settings.update(pending_exe=exe, pending_version=info['version'], pending_build=info['build'])
            self.manager.save()
            if params.get('install', True):
                self.pending_upgrade_exe = exe
            return 'The application update is staged. The agent installs it when jobs finish, without stopping DayZ. Connected panels also switch versions.'
        raise ValueError('Unknown action: ' + action)

    def start_server(self, p, reason='start'):
        if reason not in ('start', 'restart'):
            raise ValueError('Unknown startup type.')
        from runtime_tools import validate_runtime

        validate_runtime(p)
        hooks = p.get('log_rotation_enabled') or any(
            x.get('enabled', True) and x.get('on_restart' if reason == 'restart' else 'on_start', True)
            for x in p.get('programs', [])
        )
        if not hooks:
            self.manager.start(p)
            p.pop('shutdown_request', None)
            return
        with self.manager.lock:
            if self.manager.running(p) or p['id'] in self.manager.busy:
                raise ValueError('The server is running or has an active job.')
            if (
                not (Path(p['root']) / 'DayZServer_x64.exe').is_file()
                or not local_path(p['root'], p['config']).is_file()
            ):
                raise ValueError('The server EXE or configuration is missing.')
            self.manager.busy.add(p['id'])
        try:
            if p.get('log_rotation_enabled'):
                self.rotate_logs(p, starting=True)
            self.companions.ensure(p.get('programs', []), reason, self.log, self.stop_event)
            if self.stop_event.is_set():
                raise ValueError('The agent is shutting down. Server startup cancelled.')
            with self.manager.lock:
                self.manager.busy.discard(p['id'])
                self.manager.start(p)
                p.pop('shutdown_request', None)
        finally:
            with self.manager.lock:
                self.manager.busy.discard(p['id'])

    def rotate_logs(self, p, starting=False):
        from log_rotation import rotate
        from shared_servers import overlaps

        with self.manager.lock:
            if not p.get('root'):
                raise ValueError('Choose a server folder first.')
            if self.manager.running(p) or (p['id'] in self.manager.busy and not starting):
                raise ValueError('Stop the server and wait for the job to finish before rotating logs.')
            source = local_path(p['root'], p['profiles'])
            if any(
                q['id'] != p['id']
                and self.manager.running(q)
                and q.get('root')
                and overlaps(source, local_path(q['root'], q['profiles']))
                for q in self.manager.state['servers']
            ):
                raise ValueError('Another active server uses the log folder.')
            if not starting:
                self.manager.busy.add(p['id'])
        try:
            return rotate(p, self.home, self.log)
        finally:
            if not starting:
                with self.manager.lock:
                    self.manager.busy.discard(p['id'])

    def maybe_mod_restart(self, p, titles):
        if not titles or not p.get('auto_update') or not p.get('mod_restart_enabled') or not self.manager.running(p):
            return
        now = time.time()
        if now < p.get('mod_restart_snooze_until', 0):
            return
        with self.rcon_locks.setdefault(p['id'], threading.RLock()):
            if p.get('shutdown_request') or not p.get('auto_update') or not p.get('mod_restart_enabled'):
                return  # Never replace/reset an existing countdown.
            record = self.manager.launches.get(p['id'], {})
            minutes = p.get('mod_grace_minutes', 15)
            if record.get('restart_due') and record['restart_due'] <= now + minutes * 60:
                return
            shared = any(
                q['id'] != p['id']
                and self.manager.running(q)
                and Path(q['root']).resolve() == Path(p['root']).resolve()
                for q in self.manager.state['servers']
            )
            if shared:
                p['mod_restart_note'] = 'Mod update is waiting: another server uses the same installation.'
                self.log(p['name'] + ': ' + p['mod_restart_note'])
                return
            try:
                self.rcon(
                    p,
                    'say -1 Workshop mod update available. Server restart in '
                    + str(minutes)
                    + ' minutes. Please find a safe place.',
                )
            except (OSError, ValueError) as error:
                p['mod_restart_note'] = 'Automatic mod restart is waiting for a working RCon connection.'
                self.log(p['name'] + ': ' + p['mod_restart_note'] + ' ' + self.redact(error))
                return
            p['shutdown_request'] = dict(
                deadline=now + minutes * 60, restart=True, phase='countdown', announced=[minutes], source='mod_update'
            )
            p['mod_restart_note'] = 'Mod restart announced.'
            self.log(p['name'] + ': mod update found. Announced restart in ' + str(minutes) + ' minutes.')

    @offline_job
    def bootstrap(self, p):
        from steam_services import install_steamcmd

        if not p.get('steamcmd', '').strip():
            raise ValueError('Choose a SteamCMD folder in Get started first.')
        exe = install_steamcmd(Path(p['steamcmd']).parent, self.log)
        p['steamcmd'] = exe
        self.manager.save()
        return exe

    @offline_job
    def backup(self, p):
        self.manager.backup(p)
        return 'Backup completed.'

    def check_mods(self, p):
        ids = [m['id'] for m in p['mods'] if m.get('id') and m.get('enabled', True) and m.get('source') != 'local']
        items = details(ids) if ids else []
        new = []
        with self.manager.lock:
            for item in items:
                for mod in p['mods']:
                    if mod.get('id') == item['id']:
                        mod['remote_updated'] = item['updated']
                        if not mod.get('installed_updated') or item['updated'] > mod['installed_updated']:
                            new.append(item['title'])
            p['mods_pending'] = bool(new)
            p['mods_pending_titles'] = list(dict.fromkeys(new))
        self.maybe_mod_restart(p, new)
        self.manager.save()
        return new

    def steam(self, p, kind='all', ids=None, chained=False, backup=True):
        self.editable(p)
        if kind not in ('login', 'server', 'mods', 'all'):
            raise ValueError('Unknown SteamCMD job.')
        if os.name != 'nt':
            raise ValueError('SteamCMD jobs require Windows.')
        if not p.get('steamcmd', '').strip():
            raise ValueError('Choose a SteamCMD folder in Get started first.')
        ids = (
            list(
                dict.fromkeys(
                    str(wid)
                    for wid in (
                        ids
                        if ids is not None
                        else [
                            m['id']
                            for m in p['mods']
                            if m.get('enabled', True) and m.get('id') and m.get('source') != 'local'
                        ]
                    )
                )
            )
            if kind in ('mods', 'all')
            else []
        )
        if any(not str(wid).isdigit() for wid in ids):
            raise ValueError('Invalid Workshop ID.')
        if kind == 'mods' and not ids:
            raise ValueError('No enabled Workshop mods.')
        if (
            backup
            and kind != 'login'
            and (Path(p['root']) / p['config']).exists()
            and p.get('maintenance_backup', True)
        ):
            self.backup(p)
        with self.manager.lock:
            self.editable(p)
            self.manager.busy.add(p['id'])
        self.steam_profile = p['id']
        self.console = 'Starting SteamCMD — waiting for Valve output.\n'
        self.steam_cancelled = threading.Event()
        installed_versions = {m['id']: m.get('remote_updated', 0) for m in p['mods'] if m.get('id')}
        try:
            from steam_runtime import spawn_steam, ConsoleReplies, SteamEvidence
            from steam_services import install_steamcmd

            exe = Path(p['steamcmd']).resolve()
            args = steam_arguments(p, kind, ids)
            if not exe.is_file():
                install_steamcmd(exe.parent, self.log)
            Path(p['root']).mkdir(parents=True, exist_ok=True)
            self.pty = proc = spawn_steam(exe, args)
            readq = queue.Queue(maxsize=128)
            replies = ConsoleReplies()
            evidence = SteamEvidence()
            reader_stop = threading.Event()

            def send(item):
                while not reader_stop.is_set():
                    try:
                        readq.put(item, timeout=0.5)
                        return
                    except queue.Full:
                        pass

            def reader():
                try:
                    while not reader_stop.is_set():
                        chunk = proc.read(8192)
                        if chunk:
                            send(('output', chunk))
                except EOFError:
                    send(('eof', ''))
                except Exception as error:
                    send(('error', str(error)))

            reader_thread = threading.Thread(target=reader, daemon=True)
            reader_thread.start()
            last = time.monotonic()
            while True:
                if self.steam_cancelled.is_set():
                    raise ValueError('SteamCMD job cancelled. No mods were deployed and no server was started.')
                if self.stop_event.is_set():
                    raise ValueError('The agent is shutting down. SteamCMD is cancelled without deploying mods.')
                try:
                    event, chunk = readq.get(timeout=0.5)
                except queue.Empty:
                    # Some PTY backends never signal EOF after their child exits.
                    # Allow queued output to drain, then inspect the exit code.
                    if time.monotonic() - last > 3 and not proc.isalive():
                        break
                    if time.monotonic() - last > 900:
                        raise TimeoutError('SteamCMD produced no output for 15 minutes. Check login and Steam Guard.')
                    continue
                if event == 'eof':
                    break
                if event == 'error':
                    raise ValueError('SteamCMD console read failed: ' + chunk)
                if chunk:
                    evidence.feed(chunk)
                    replies.feed(chunk, proc.write)
                    self.console = (self.console + chunk)[-1000000:]
                    last = time.monotonic()
            until = time.monotonic() + 3
            while self.pty.exitstatus is None and time.monotonic() < until:
                time.sleep(0.05)
            code = self.pty.exitstatus if self.pty.exitstatus is not None else 1
            if self.steam_cancelled.is_set():
                raise ValueError('SteamCMD job cancelled. No mods were deployed and no server was started.')
            ok, message = result_summary(
                evidence.text(), kind, ids, code, (Path(p['root']) / 'DayZServer_x64.exe').is_file()
            )
            if not ok:
                raise ValueError(message)
            self.log(message)
            if ids:
                bases = []
                for match in re.finditer(
                    r'Success\.\s*Downloaded item\s+(\d+)\s+to\s+"([^"]+)"', evidence.text(), re.I
                ):
                    if match.group(1) in ids:
                        bases.append(Path(match.group(2)).parent)
                bases.extend(
                    [
                        exe.parent / 'steamapps/workshop/content/221100',
                        Path(p['root']) / 'steamapps/workshop/content/221100',
                        Path(p.get('workshop', '')),
                    ]
                )
                base = next((b for b in bases if all((b / wid / 'addons').is_dir() for wid in ids)), None)
                if base is None:
                    raise ValueError('SteamCMD confirmed the download, but complete mod folders were not found.')
                p['workshop'] = str(base)
                self.manager.deploy(p)
                for mod in p['mods']:
                    if mod.get('id') in ids:
                        mod.update(installed_at=time.time(), installed_updated=installed_versions.get(mod['id'], 0))
            if chained and not local_path(p['root'], p['config']).exists():
                provision(
                    p,
                    name=p.get('name', 'DayZ'),
                    players=p.get('max_players', 40),
                    mission=p.get('mission', 'dayzOffline.chernarusplus'),
                )
            p['mods_pending'] = False
            self.manager.save()
            return message
        finally:
            if 'reader_stop' in locals():
                reader_stop.set()
            if self.pty:
                try:
                    self.pty.close(force=True)
                except Exception:
                    pass
            if 'reader_thread' in locals():
                reader_thread.join(timeout=2)
            self.pty = None
            self.steam_profile = None
            self.manager.busy.discard(p['id'])

    def cancel_steam(self):
        if self.steam_profile:
            self.steam_cancelled.set()
            if self.pty:
                self.pty.terminate(force=True)

    def steam_input(self, value):
        if not self.pty:
            raise ValueError('No SteamCMD session is waiting for input.')
        if any(c in value for c in '\r\n\x00'):
            raise ValueError('Send one line at a time.')
        self.secrets.append(value)
        self.pty.write(value + '\r\n')

    def maintenance(self, p, restart):
        with self.manager.lock:
            shared = any(
                q['id'] != p['id']
                and self.manager.running(q)
                and Path(q['root']).resolve() == Path(p['root']).resolve()
                for q in self.manager.state['servers']
            )
            if shared:
                if self.manager.running(p) or p['id'] in self.manager.busy:
                    raise ValueError('Stop this server before maintenance.')
                if restart:
                    self.start_server(p, 'restart')
                p.update(maintenance_state='idle', maintenance_deferred=True)
                self.manager.save()
                self.log(
                    p['name']
                    + ': backups and file updates are postponed because another server uses the same folder. Other servers will not be stopped.'
                )
                return (
                    'File maintenance postponed; the server has been started again.'
                    if restart
                    else 'File maintenance is postponed until the other servers are stopped.'
                )
        self.editable(p)
        p['maintenance_deferred'] = False
        p.update(maintenance_state='backup', maintenance_error='')
        self.manager.save()
        try:
            if p.get('maintenance_backup', True):
                self.backup(p)
                files = sorted((self.home / 'backups' / p['id']).glob('*.zip'), key=lambda f: f.stat().st_mtime)
                automatic = p.setdefault('automatic_backups', [])
                if files:
                    automatic.append(str(files[-1]))
                while len(automatic) > int(p.get('backup_keep', 10)):
                    old = Path(automatic.pop(0))
                    if old.parent.resolve() == (self.home / 'backups' / p['id']).resolve():
                        old.unlink(missing_ok=True)
            if p.get('auto_update'):
                kind = 'all' if p.get('update_game', True) else 'mods'
                if kind == 'all' or any(m.get('id') and m.get('enabled', True) for m in p['mods']):
                    p['maintenance_state'] = 'steam'
                    self.steam(p, kind, backup=False)
            p.update(maintenance_state='idle', mods_pending=False, mods_pending_titles=[], mod_restart_note='')
            self.manager.save()
            if restart:
                self.start_server(p, 'restart')
            return 'Maintenance completed.'
        except Exception as error:
            p.update(maintenance_state='failed', maintenance_error=self.redact(error))
            self.manager.save()
            raise

    @offline_job
    def rollback_mods(self, p):
        self.editable(p)
        self.backup(p)
        count = 0
        for mod in p['mods']:
            if mod.get('source') == 'local' or not mod.get('id'):
                continue
            dest = local_path(p['root'], mod['folder'])
            old = dest.with_name(dest.name + '.previous')
            temp = dest.with_name(dest.name + '.rollback')
            if not old.is_dir():
                continue
            if temp.exists():
                raise ValueError('A previous rollback must be reviewed: ' + str(temp))
            dest.rename(temp)
            try:
                old.rename(dest)
                temp.rename(old)
            except Exception:
                if temp.exists() and not dest.exists():
                    temp.rename(dest)
                raise
            for key in dest.rglob('*.bikey'):
                keys = Path(p['root']) / 'keys'
                keys.mkdir(exist_ok=True)
                shutil.copy2(key, keys / key.name)
            mod['installed_updated'] = 0
            count += 1
        self.manager.save()
        return str(count) + ' mods replaced with the previous installation.'

    @offline_job
    def restore(self, p, archive):
        self.editable(p)
        folder = (self.home / 'backups' / p['id']).resolve()
        source = (folder / str(archive)).resolve()
        if source.parent != folder or source.suffix != '.zip':
            raise ValueError('Choose a backup archive for this server.')
        root = Path(p['root']).resolve()
        stage = root / ('.taldris-restore-' + uuid.uuid4().hex)
        moved = []
        from restore_transaction import write_journal, recover

        if (root / '.taldris-restore.json').exists():
            raise ValueError('An interrupted restore must be repaired before continuing.')
        stage.mkdir()
        journal = {'stage': stage.name, 'entries': [], 'committed': False}
        try:
            with zipfile.ZipFile(source) as z:
                if sum(i.file_size for i in z.infolist()) > min(50 * 1024**3, shutil.disk_usage(root).free):
                    raise ValueError('Not enough space for a complete restore.')
                allowed = [
                    local_path(root, value).relative_to(root).as_posix()
                    for value in [p['config'], p['profiles'], 'mpmissions', 'battleye']
                ]
                if '.' in allowed:
                    raise ValueError('The profiles folder cannot be the entire server root during a restore.')
                for item in z.infolist():
                    name = item.filename.replace('\\', '/')
                    if (
                        name.startswith('/')
                        or '..' in Path(name).parts
                        or ':' in name
                        or (item.external_attr >> 16) & 0o170000 == 0o120000
                    ):
                        raise ValueError('Unsafe backup contents.')
                    if not any(
                        name.casefold() == a.casefold() or name.casefold().startswith(a.casefold().rstrip('/') + '/')
                        for a in allowed
                    ):
                        raise ValueError('The archive contains unexpected files: ' + name)
                    target = local_path(stage, name)
                    if item.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(z.read(item))
            self.backup(p)
            # Whole directory swaps prevent old persistence files surviving a restore.
            paths = sorted(allowed, key=lambda value: len(Path(value).parts))
            handled = []
            for relative in paths:
                if any(Path(relative).is_relative_to(Path(parent)) for parent in handled):
                    continue
                staged = local_path(stage, relative)
                if not staged.exists():
                    continue
                dest = local_path(root, relative)
                old = dest.with_name(dest.name + '.restore-' + uuid.uuid4().hex[:8])
                dest.parent.mkdir(parents=True, exist_ok=True)
                existed = dest.exists()
                entry = {
                    'file': dest.relative_to(root).as_posix(),
                    'old': old.relative_to(root).as_posix(),
                    'existed': existed,
                    'done': False,
                }
                journal['entries'].append(entry)
                write_journal(root, journal)
                if existed:
                    dest.rename(old)
                moved.append((dest, old, existed))
                staged.rename(dest)
                entry['done'] = True
                write_journal(root, journal)
                handled.append(relative)
            journal['committed'] = True
            write_journal(root, journal)
            try:
                recover(root)
            except OSError as error:
                self.log('Restore completed; old folders will be cleaned up on the next agent start: ' + str(error))
            return 'Backup restored. The server is still stopped.'
        except Exception:
            if (root / '.taldris-restore.json').exists():
                recover(root)
            raise
        finally:
            shutil.rmtree(stage, ignore_errors=True)

    @offline_job
    def clone(self, p, params):
        self.editable(p)
        target = Path(params['root']).resolve()
        source = Path(p['root']).resolve()
        if target.exists() or target.is_relative_to(source) or source.is_relative_to(target):
            raise ValueError('Choose a new, separate folder that does not exist.')
        q = self.manager.add()
        port = q['port']
        key = q['id']
        q.update(copy.deepcopy(p))
        q.update(
            id=key,
            name=params.get('name', p['name'] + ' test'),
            root=str(target),
            port=port,
            scheduled_restart=False,
            auto_update=False,
            crash_recovery=False,
            desired_running=False,
            maintenance_state='idle',
        )
        q.pop('shutdown_request', None)
        q['automatic_backups'] = []
        self.manager.busy.add(q['id'])
        try:
            shutil.copytree(
                source,
                target,
                symlinks=False,
                ignore=lambda directory, names: set(
                    shutil.ignore_patterns(
                        'storage_*',
                        'steamapps',
                        '*.RPT',
                        '*.mdmp',
                        '*.log',
                        '*.previous',
                        '*.staging',
                        '*.rollback',
                        '*.taldris.tmp',
                    )(directory, names)
                )
                | {name for name in names if (Path(directory) / name).is_symlink()},
            )
            from windows_firewall import set_query_port

            cfg = local_path(target, q['config'])
            cfg.write_text(set_query_port(cfg.read_text('utf-8-sig'), port + 3), encoding='utf-8')
            q['rcon_config'] = ''
            import secrets

            password = secrets.token_urlsafe(24)
            for file in target.rglob('*.cfg'):
                if file.name.casefold().startswith('beserver'):
                    text = file.read_text('utf-8-sig')
                    text = re.sub(r'(?im)^RConPort\s+.*$', 'RConPort ' + str(port + 4), text)
                    text = re.sub(r'(?im)^RConPassword\s+.*$', 'RConPassword ' + password, text)
                    file.write_text(text, encoding='utf-8')
                    if not q['rcon_config']:
                        q['rcon_config'] = file.relative_to(target).as_posix()
            self.manager.save()
            return {'id': q['id'], 'name': q['name'], 'root': str(target), 'port': port}
        except Exception:
            self.manager.state['servers'].remove(q)
            self.manager.save()
            raise
        finally:
            self.manager.busy.discard(q['id'])

    def schedule(self):
        while not self.stop_event.wait(2):
            try:
                self.tick()
            except Exception as error:
                self.log('Operations check: ' + str(error))

    def tick(self):
        if (
            self.pending_upgrade_exe
            and not self.manager.busy
            and not any(j['status'] in ('queued', 'running') for j in self.jobs.values())
            and hasattr(self, 'api')
        ):
            self.api.call('upgrade', {'exe': self.pending_upgrade_exe})
            self.pending_upgrade_exe = None
            return
        if getattr(self, 'upgrade_pending', False):
            return
        now = time.time()
        events = self.manager.poll_processes()
        self.manager.performance.prune()
        self.core_meter.sample(
            {
                p['id']: (self.manager.launches[p['id']]['pid'], self.manager.launches[p['id']]['started_wall'])
                for p in self.manager.state['servers']
                if self.manager.running(p) and p['id'] in self.manager.launches
            }
        )
        for event in events:
            p = self.profile(event['profile_id'])
            record = self.manager.launches[p['id']]
            request = p.get('shutdown_request')
            due = record.get('restart_due')
            planned = bool(due and abs(now - due) < 300 and event['code'] == 0 and not event['expected_stop'])
            requested = bool(request and request['phase'] == 'stopping')
            if planned or requested:
                restart = planned or request['restart']
                p.pop('shutdown_request', None)
                p['desired_running'] = restart
                self.manager.save()
                if restart:
                    self.enqueue('maintenance', p['id'], {'restart': True}, 'Restart schedule')
            elif p.get('crash_recovery') and not event['expected_stop']:
                history = self.crashes.setdefault(p['id'], deque())
                while history and now - history[0] > 900:
                    history.popleft()
                if len(history) < 3:
                    history.append(now)
                    self.retries[p['id']] = now + 30
                    self.log(p['name'] + ': crash recovery in 30 seconds.')
                else:
                    self.log(p['name'] + ': crash recovery blocked after 3 attempts in 15 minutes.')
            elif p.get('desired_running'):
                # Closed outside ServerLab (window closed, Task Manager) or crashed with recovery off: it stays off,
                # and is not started again the next time the background agent starts (update or reboot).
                p['desired_running'] = False
                self.manager.save()
                self.log(p['name'] + ': server stopped outside ServerLab. It will not be started again automatically.')
        if now >= self.bans_due:
            self.bans_due = now + 300
            self.players.prune(now)
            if self.players.expire(now):
                threading.Thread(target=self.sync_bans, daemon=True, name='ban-expiry').start()
        for p in self.manager.state['servers']:
            key = p['id']
            running = self.manager.running(p)
            request = p.get('shutdown_request')
            if running and p.get('player_log') and now >= self.player_due.get(key, 0) and key not in self.player_busy:
                self.player_due[key] = now + 60
                self.player_busy.add(key)
                threading.Thread(target=self.poll_players, args=(p,), daemon=True, name='player-log').start()
            elif not running and key in self.players.online:
                self.players.stopped(key)
            if running and now >= self.analytics_due.get(key, 0):
                self.analytics_due[key] = now + 5
                try:
                    record = self.manager.launches[key]
                    identity = (record['pid'], record['started_wall'])
                    proc = self.analytics_procs.get(identity)
                    if proc is None:
                        proc = psutil.Process(record['pid'])
                        self.analytics_procs[identity] = proc
                    if not record.get('performance'):
                        record['performance'] = self.manager.performance.inspect(record['pid'])
                    memory = proc.memory_info()
                    metrics = dict(cpu_percent=proc.cpu_percent(None), ram_mb=memory.rss / 1024**2)
                    self.analytics.sample(p, record, metrics)
                    from performance_policy import policy

                    desired = policy(p)
                    warning = ''
                    if desired['ram_warning_mb'] and metrics['ram_mb'] >= desired['ram_warning_mb']:
                        warning = 'RAM warning: ' + str(round(metrics['ram_mb'])) + ' MB working set'
                    sample = self.analytics.status(p).get('sample')
                    if sample and sample['fps'] < p.get('telemetry', {}).get('low_fps', 15):
                        warning += (' • ' if warning else '') + 'Low server update FPS: ' + str(round(sample['fps'], 1))
                    if warning and now - self.warning_last.get(key, 0) >= 300:
                        self.log(p['name'] + ': ' + warning)
                        self.warning_last[key] = now
                    self.resource_warnings[key] = warning
                except (OSError, ValueError, psutil.Error) as error:
                    self.resource_warnings[key] = 'Analytics unavailable: ' + str(error)
            elif not running:
                self.analytics.latest.pop(key, None)
                self.resource_warnings.pop(key, None)

            if p.get('programs') and now >= self.program_due.get(key, 0):
                self.program_due[key] = now + 15
                self.program_runtime[key] = self.companions.statuses(p['programs'])
            if not p.get('query_enabled', True):
                self.health[key] = {'responding': False, 'disabled': True, 'checked': now}
            elif running and now >= self.health_due.get(key, 0):
                self.health_due[key] = now + 15
                from server_health import query

                try:
                    previous = self.health.get(key, {}).get('responding')
                    self.health[key] = query(p)
                    if not previous:
                        self.log(p['name'] + ': Steam query responded. Map ' + self.health[key]['map'] + '.')
                except (OSError, ValueError):
                    self.health[key] = {'responding': False, 'checked': now}
            elif not running:
                self.health[key] = {'responding': False, 'checked': now}
            self.dzsa.update(p, running, self.manager.launches.get(key, {}), self.health.get(key, {}))
            with self.rcon_locks.setdefault(p['id'], threading.RLock()):
                request = p.get('shutdown_request')
                if request and running:
                    if request['phase'] == 'countdown':
                        remaining = max(0, int((request['deadline'] - now + 59) // 60))
                        if now >= request['deadline']:
                            self.manager.launches[key]['expected_stop'] = True
                            request.update(phase='stopping', sent=now)
                            save_processes(self.manager)
                            self.manager.save()
                            try:
                                self.rcon(p, '#shutdown')
                                self.log(p['name'] + ': graceful shutdown sent through RCon.')
                            except (OSError, ValueError) as error:
                                self.log(
                                    p['name']
                                    + ': shutdown was requested, but the RCon reply is unconfirmed. Monitoring process: '
                                    + str(error)
                                )
                        elif remaining in (30, 15, 10, 5, 2, 1) and remaining not in request['announced']:
                            self.rcon(
                                p,
                                'say -1 '
                                + (
                                    'Workshop mod update: server restart'
                                    if request.get('source') == 'mod_update'
                                    else 'Server maintenance'
                                )
                                + ' in '
                                + str(remaining)
                                + ' minutes.',
                            )
                            request['announced'].append(remaining)
                    elif request['phase'] == 'stopping' and now - request['sent'] > 180:
                        self.log(
                            p['name']
                            + ': the server did not exit after the RCon command. No automatic force-stop will be performed.'
                        )
                        request.update(phase='failed')
                        self.manager.launches[key]['expected_stop'] = False
                        self.manager.save()
            if key in self.retries and now >= self.retries[key] and not running and key not in self.manager.busy:
                self.retries.pop(key)
                self.enqueue('start', key, {'reason': 'restart'}, actor='Crash recovery')
            if p.get('auto_update') and key not in self.manager.busy and now >= self.check_due.get(key, 0):
                self.check_due[key] = now + max(5, int(p['update_minutes'])) * 60
                if running:
                    self.enqueue('check_mods', key, actor='Automatic Workshop check')
                elif p.get('maintenance_state', 'idle') == 'idle':
                    self.enqueue('maintenance', key, {'restart': False}, 'Automatic maintenance')

    def stop(self):
        self.stop_event.set()
        if self.pty:
            try:
                self.pty.terminate(force=True)
            except Exception:
                pass
        if self.worker:
            while self.worker.is_alive():
                self.worker.join(timeout=1)
        for thread in self.fast_threads:
            while thread.is_alive():
                thread.join(timeout=1)
        save_processes(self.manager)
        self.manager.save()
        if self.discord:
            self.discord.stop()
