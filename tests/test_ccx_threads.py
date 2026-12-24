import os
import subprocess
from unittest import TestCase
from unittest.mock import patch

from modules.m8_cae_prep import ccx_runner


class TestSolverThreads(TestCase):
    def setUp(self):
        ccx_runner.physical_core_count.cache_clear()
        self.addCleanup(ccx_runner.physical_core_count.cache_clear)

    def test_defaults_to_physical_cores_and_keeps_explicit_settings(self):
        with patch.object(ccx_runner, "physical_core_count", return_value=4), \
                patch.dict(os.environ, {"OMP_NUM_THREADS": "2"}, clear=False):
            for name in ccx_runner.THREAD_VARIABLES:
                if name != "OMP_NUM_THREADS":
                    os.environ.pop(name, None)
            env = ccx_runner.solver_environment()
        self.assertEqual(env["OMP_NUM_THREADS"], "2")
        self.assertEqual(env["MKL_NUM_THREADS"], "4")
        self.assertEqual(env["CCX_NPROC_EQUATION_SOLVER"], "4")

    def test_falls_back_to_logical_cpus_when_detection_fails(self):
        with patch.object(ccx_runner.subprocess, "run", side_effect=subprocess.TimeoutExpired("powershell", 20)), \
                patch.object(ccx_runner.Path, "read_text", side_effect=OSError), \
                patch.object(ccx_runner.os, "cpu_count", return_value=6):
            self.assertEqual(ccx_runner.physical_core_count(), 6)

    def test_never_exceeds_logical_cpus(self):
        result = subprocess.CompletedProcess([], 0, stdout="16\n")
        with patch.object(ccx_runner.sys, "platform", "win32"), \
                patch.object(ccx_runner.subprocess, "run", return_value=result), \
                patch.object(ccx_runner.os, "cpu_count", return_value=12):
            self.assertEqual(ccx_runner.physical_core_count(), 12)
