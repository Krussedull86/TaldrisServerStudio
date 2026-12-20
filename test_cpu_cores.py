import os
import unittest
from collections import namedtuple
from unittest.mock import Mock, patch

import cpu_cores
from cpu_cores import CoreMeter

Thread = namedtuple('Thread', 'id user_time system_time')


class CoreTests(unittest.TestCase):
    def test_busiest_thread_and_share(self):
        process = Mock()
        process.cpu_affinity.return_value = [0, 1]
        process.threads.side_effect = [
            [Thread(1, 10, 0), Thread(2, 5, 0)],
            [Thread(1, 18, 1), Thread(2, 5.5, 0)],
            [Thread(1, 0, 0)],
        ]
        meter = CoreMeter(interval=5)
        with (
            patch.object(cpu_cores.psutil, 'Process', return_value=process),
            patch.object(cpu_cores.psutil, 'cpu_percent', return_value=[90.4, 10, 0, 0]),
            patch.object(cpu_cores.psutil, 'cpu_count', return_value=4),
        ):
            meter.sample({'one': (7, 1.0)}, now=100)
            self.assertEqual(meter.host, {})
            meter.sample({'one': (7, 1.0)}, now=102)  # too early, nothing is read
            meter.sample({'one': (7, 1.0)}, now=110)
            self.assertEqual(meter.host, dict(total=25.1, cores=[90, 10, 0, 0]))
            self.assertEqual(meter.server('one', 104), dict(cpu_share=26.0, cpu_busiest_thread=90, cpu_allowed=[0, 1]))
            meter.sample({'one': (7, 2.0)}, now=120)  # restarted: old thread times do not count
            self.assertIsNone(meter.server('one', None)['cpu_busiest_thread'])
        self.assertEqual(meter.server('two', 5), {})

    def test_reads_a_real_process_and_survives_one_that_is_gone(self):
        meter = CoreMeter(interval=0)
        for _ in range(2):
            meter.sample({'me': (os.getpid(), 1.0), 'gone': (2**22 + 1, 1.0)})
        self.assertEqual(len(meter.host['cores']), os.cpu_count())
        self.assertTrue(meter.server('me', 1)['cpu_allowed'])
        self.assertEqual(meter.server('gone', 1), {})


if __name__ == '__main__':
    unittest.main()
