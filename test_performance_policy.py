"""Performance controls must be resettable on a live process."""

import os
import unittest
from unittest.mock import Mock, patch

import performance_policy
from performance_policy import ProcessPolicies


class ResetTests(unittest.TestCase):
    def run_apply(self, **kwargs):
        proc = Mock()
        proc.create_time.return_value = 1.0
        hardware = dict(logical=4, physical=2, allowed=[0, 1, 2, 3], total_ram_mb=8192, windows=True)
        with (
            patch.object(performance_policy, 'hardware', return_value=hardware),
            patch.object(performance_policy.psutil, 'Process', return_value=proc),
            patch.object(performance_policy.psutil, 'NORMAL_PRIORITY_CLASS', 32, create=True),
            patch.object(ProcessPolicies, 'discover', return_value=None),
        ):
            return proc, ProcessPolicies().apply({}, os.getpid(), **kwargs)

    def test_reset_to_defaults_restores_priority_and_affinity(self):
        proc, result = self.run_apply()
        proc.nice.assert_called_with(32)
        proc.cpu_affinity.assert_any_call([0, 1, 2, 3])
        self.assertTrue(result['applied'])

    def test_new_process_without_controls_is_left_alone(self):
        proc, result = self.run_apply(new_process=True)
        proc.nice.assert_not_called()
        self.assertFalse(result['applied'])
