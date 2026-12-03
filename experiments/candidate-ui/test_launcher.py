"""Exercise cleanup failures without starting a desktop process."""
import argparse
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
import preview


class LauncherTest(unittest.TestCase):
    def test_failed_display_start_is_cleaned(self):
        for readable in (False, True):
            with self.subTest(readable=readable), tempfile.TemporaryDirectory() as temp:
                process = Mock()
                args = argparse.Namespace(capture=str(Path(temp) / 'captures'), variant='both')
                with patch.object(preview, 'ROOT', Path(temp)), \
                        patch.object(preview.shutil, 'which', return_value='/fake/Xvfb'), \
                        patch.object(preview.subprocess, 'Popen', return_value=process), \
                        patch.object(preview.select, 'select', side_effect=lambda r, w, e, timeout: (r if readable else [], [], [])), \
                        patch.object(preview.os, 'read', return_value=b''):
                    with self.assertRaisesRegex(RuntimeError, 'Xvfb'):
                        preview.launch(args)
                process.terminate.assert_called_once()
                process.wait.assert_called_once_with(timeout=5)
                self.assertEqual(list((Path(temp) / 'build').iterdir()), [])

    def test_stop_kills_after_timeout(self):
        process = Mock()
        process.wait.side_effect = [subprocess.TimeoutExpired('Xvfb', 5), 0]
        preview.stop_process(process)
        process.kill.assert_called_once()
        self.assertEqual(process.wait.call_count, 2)


if __name__ == '__main__':
    unittest.main()
