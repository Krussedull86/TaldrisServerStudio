"""Load on every logical CPU, and how much of it each server causes.

Windows moves threads between CPUs all the time and does not report which one a process used. So this shows
the load per CPU for the whole computer, the CPUs a server is allowed to use and how busy its busiest thread is.
"""

import time

import psutil


class CoreMeter:
    def __init__(self, interval=5):
        self.interval = interval
        self.due = 0
        self.host = {}
        self.servers = {}
        self.seen = {}

    def sample(self, processes, now=None):
        """processes maps a server ID to its process ID and start time. Called often, measures every few seconds."""
        now = time.monotonic() if now is None else now
        if now < self.due:
            return
        self.due = now + self.interval
        loads = psutil.cpu_percent(percpu=True)
        if self.seen:  # the first reading has nothing to compare with
            self.host = dict(total=round(sum(loads) / max(1, len(loads)), 1), cores=[round(x) for x in loads])
        seen, servers = {'at': now}, {}
        for key, identity in processes.items():
            try:
                process = psutil.Process(identity[0])
                threads = {t.id: t.user_time + t.system_time for t in process.threads()}
                try:
                    allowed = process.cpu_affinity()
                except (AttributeError, psutil.Error):
                    allowed = list(range(len(loads)))
            except (psutil.Error, OSError):
                continue
            seen[key] = (identity, threads)
            entry = dict(allowed=allowed, busiest_thread=None)
            before = self.seen.get(key)
            elapsed = now - self.seen.get('at', now)
            if before and before[0] == identity and elapsed > 0:
                busiest = max((used - before[1].get(t, 0) for t, used in threads.items()), default=0)
                entry['busiest_thread'] = round(min(100, max(0, busiest / elapsed * 100)))
            servers[key] = entry
        self.seen, self.servers = seen, servers

    def server(self, key, cpu_percent):
        """What to add to one running server. cpu_percent counts 100 for one CPU, share for all of them."""
        entry = self.servers.get(key)
        if not entry:
            return {}
        share = None if cpu_percent is None else round(cpu_percent / (psutil.cpu_count() or 1), 1)
        return dict(cpu_share=share, cpu_busiest_thread=entry['busiest_thread'], cpu_allowed=entry['allowed'])
