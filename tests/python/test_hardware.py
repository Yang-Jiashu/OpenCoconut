"""Resource selection is independent of the test host and its current load."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import hardware as hw

GIB = 1024 ** 3


class ProfileTests(unittest.TestCase):
    def setUp(self):
        hw._snapshot.cache_clear()
        self.addCleanup(hw._snapshot.cache_clear)

    def test_native_snapshot_is_cached_and_callers_cannot_mutate_it(self):
        first = hw.profile()
        self.assertEqual(json.loads(json.dumps(first)), first)
        self.assertGreaterEqual(first['cores'], 1)
        self.assertGreaterEqual(first['memoryMiB'], 0)
        first['cores'] = 0
        with patch.object(os, 'cpu_count', side_effect=AssertionError):
            self.assertGreaterEqual(hw.profile()['cores'], 1)

    def test_apple_silicon_under_translation_detects_performance_cores(self):
        values = {'sysctl.proc_translated': 1, 'hw.perflevel0.physicalcpu': 4,
                  'hw.memsize': 16 * GIB}
        with patch.object(hw.sys, 'platform', 'darwin'), \
                patch.object(hw.platform, 'machine', return_value='x86_64'), \
                patch.object(os, 'cpu_count', return_value=10), \
                patch.object(hw, '_sysctl', side_effect=lambda name: values.get(name, 0)):
            self.assertEqual(hw.profile(), dict(platform='darwin', arch='arm64', cores=10,
                                               memoryMiB=16384, performanceCores=4,
                                               parallel=True, standby=True, proof=True,
                                               prefixBytes=512 * 1024))

    def test_intel_mac_reserves_concurrency_for_larger_hosts(self):
        with patch.object(hw.sys, 'platform', 'darwin'), \
                patch.object(hw.platform, 'machine', return_value='x86_64'), \
                patch.object(os, 'cpu_count', return_value=4), \
                patch.object(hw, '_sysctl', side_effect=lambda key: 8 * GIB if key == 'hw.memsize' else 0):
            p = hw.profile()
        self.assertEqual(p['arch'], 'x86_64')
        self.assertEqual(p['performanceCores'], 0)
        self.assertTrue(p['standby'])
        self.assertFalse(p['parallel'])
        self.assertEqual(p['prefixBytes'], 256 * 1024)

    def test_windows_uses_native_arch_and_no_posix_standby(self):
        with patch.object(hw.sys, 'platform', 'win32'), \
                patch.object(hw.platform, 'machine', return_value='AMD64'), \
                patch.dict(os.environ, PROCESSOR_ARCHITEW6432='ARM64'), \
                patch.object(os, 'cpu_count', return_value=16), \
                patch.object(hw, '_windows_memory', return_value=32 * GIB):
            p = hw.profile()
        self.assertEqual(p['arch'], 'arm64')
        self.assertEqual(p['memoryMiB'], 32768)
        self.assertTrue(p['proof'])
        self.assertFalse(p['standby'] or p['parallel'] or p['prefixBytes'])

    def test_resource_limits_and_missing_counters_degrade_safely(self):
        p = hw._policy('linux', 'arm64', 32, 0, 3 * GIB)
        self.assertFalse(p['parallel'] or p['standby'] or p['proof'] or p['prefixBytes'])
        p = hw._policy('linux', 'arm64', 4, 0, 0)
        self.assertTrue(p['standby'])
        self.assertFalse(p['parallel'])
        self.assertEqual(p['prefixBytes'], 64 * 1024)
        with patch.object(hw.sys, 'platform', 'other'), \
                patch.object(hw.platform, 'machine', side_effect=OSError), \
                patch.object(os, 'cpu_count', return_value=None), \
                patch.object(os, 'sysconf', create=True, side_effect=ValueError):
            p = hw.profile()
        self.assertEqual((p['cores'], p['memoryMiB'], p['arch']), (1, 0, 'unknown'))
        self.assertFalse(p['proof'] or p['standby'] or p['parallel'])


class LinuxLimitsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.proc = self.root / 'proc'

    def file(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(value))

    def limits(self, affinity=16):
        with patch.object(os, 'sched_getaffinity', create=True, return_value=set(range(affinity))):
            return hw._linux_limits(24, 32 * GIB, self.root, self.proc)

    def test_v2_honors_parent_and_affinity(self):
        self.file('proc', '0::/tenant/job')
        self.file('tenant/cpu.max', '350000 100000')
        self.file('tenant/job/cpu.max', 'max 100000')
        self.file('memory.max', 8 * GIB)
        self.file('tenant/memory.max', 'max')
        self.file('tenant/job/memory.max', 2 * GIB)
        self.assertEqual(self.limits(), (3, 2 * GIB))
        self.assertEqual(self.limits(2), (2, 2 * GIB))
        self.file('tenant/job/cpu.max', '25000 100000')
        self.assertEqual(self.limits(), (1, 2 * GIB))

    def test_v1_handles_combined_controller_and_unlimited_memory(self):
        self.file('proc', '1:cpu,cpuacct:/user\n2:memory:/user')
        self.file('cpu,cpuacct/user/cpu.cfs_quota_us', 200000)
        self.file('cpu,cpuacct/user/cpu.cfs_period_us', 100000)
        self.file('memory/memory.limit_in_bytes', 9223372036854771712)
        self.assertEqual(self.limits(), (2, 32 * GIB))
        self.file('memory/user/memory.limit_in_bytes', 6 * GIB)
        self.assertEqual(self.limits(), (2, 6 * GIB))

    def test_missing_and_invalid_values(self):
        self.assertEqual(self.limits(), (16, 32 * GIB))
        self.file('proc', '0::/../../outside')
        self.file('cpu.max', '1000 0')
        self.file('memory.max', 'x' * 256)
        self.assertEqual(self.limits(), (16, 32 * GIB))
        self.assertEqual(list(hw._groups(self.root, '/../../outside')), [self.root])


class AccelerationStatusTests(unittest.TestCase):
    def test_feature_flags_and_lookup_counts_are_separate(self):
        from backend import server, stage_plan

        stage_plan._plan.cache_clear()
        self.addCleanup(stage_plan._plan.cache_clear)
        name = os.path.abspath('private-project-name')
        for _ in range(3):
            stage_plan._plan(name, frozenset(), frozenset(), frozenset(), frozenset())
        with patch.dict(os.environ, OPENCOCONUT_GRAPH='0', OPENCOCONUT_PREAMBLE='0',
                        OPENCOCONUT_ACCELERATE='0'):
            result = server.action(dict(op='acceleration'))
        self.assertNotIn('private-project-name', json.dumps(result))
        self.assertEqual(result['profile'], hw.profile())
        self.assertFalse(result['prewarm'] or result['vImage'])
        self.assertEqual(result['graph'], dict(enabled=False, hits=2, misses=1, size=1, capacity=4))
        with patch.dict(os.environ, OPENCOCONUT_GRAPH='1'):
            self.assertTrue(server.action(dict(op='acceleration'))['graph']['enabled'])


class ReserveCapacityTests(unittest.TestCase):
    def test_pressure_is_sampled_again_on_each_refill(self):
        profile = hw._policy('darwin', 'arm64', 10, 4, 16 * GIB)
        with patch.object(hw, '_sysctl', side_effect=[1, 2, 4, 1]):
            self.assertEqual([hw.reserve_capacity(profile) for _ in range(4)], [4, 2, 0, 4])

    def test_available_memory_and_processor_limits(self):
        for arch in ('arm64', 'x86_64'):
            with patch.object(hw, '_read', return_value='MemAvailable: 1024000 kB'):
                self.assertEqual(hw.reserve_capacity(hw._policy('linux', arch, 8, 8, 16 * GIB)), 2)
                self.assertEqual(hw.reserve_capacity(hw._policy('linux', arch, 6, 6, 8 * GIB)), 1)
            with patch.object(hw, '_read', return_value='MemAvailable: 100000 kB'):
                self.assertEqual(hw.reserve_capacity(hw._policy('linux', arch, 8, 8, 16 * GIB)), 0)
            self.assertEqual(hw.reserve_capacity(hw._policy('win32', arch, 10, 8, 32 * GIB)), 0)
