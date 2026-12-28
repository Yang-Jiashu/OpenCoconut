"""Font preparation is optional and must stay outside the workspace."""
import os
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import font_warmup


class FontWarmupTests(unittest.TestCase):
    def test_isolated_sample_and_cleanup(self):
        def run(args, *, cwd, timeout, check, **kwargs):
            self.assertIn('--untrusted', args)
            self.assertTrue(check)
            self.assertLessEqual(timeout, 60)
            folder = Path(cwd)
            self.assertNotEqual(folder, Path.cwd())
            self.assertEqual(list(folder.iterdir()), [folder / 'fonts.tex'])
            sample = (folder / args[-1]).read_bytes()
            for face in (b'cmr10', b'cmr12', b'cmr17'):
                self.assertIn(face, sample)

        with patch.object(font_warmup.subprocess, 'run', side_effect=run) as execute:
            self.assertTrue(font_warmup.warm())
            self.assertFalse(Path(execute.call_args.kwargs['cwd']).exists())

    def test_failure_does_not_prevent_normal_startup(self):
        for error in (OSError(), subprocess.TimeoutExpired('engine', 60),
                      subprocess.CalledProcessError(1, 'engine')):
            with patch.object(font_warmup.subprocess, 'run', side_effect=error):
                self.assertFalse(font_warmup.warm())

    def test_disable_and_setup_modes(self):
        with patch.object(font_warmup, 'warm') as warm, \
                patch.object(font_warmup.threading, 'Thread') as thread:
            with patch.dict(os.environ, OPENCOCONUT_PREWARM='0'):
                font_warmup.start()
                font_warmup.start(setup=True)
                thread.assert_not_called()
                warm.assert_not_called()
            with patch.dict(os.environ, OPENCOCONUT_PREWARM='1'):
                font_warmup.start()
                thread.return_value.start.assert_called_once()
                self.assertTrue(thread.call_args.kwargs['daemon'])
                warm.assert_not_called()
                font_warmup.start(setup=True)
                warm.assert_called_once()
