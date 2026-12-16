import ast
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

from launcher_diag import Activity, append_log, diagnostic_report, format_transfer, stall_limit  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class ActivityTests(unittest.TestCase):
    def test_ticks_then_warns_when_a_step_goes_quiet(self):
        clock = Clock()
        activity = Activity(now=clock)
        activity.touch('install', 'Checking Happy Wheels files… 3 of 355')
        clock.t += 3
        snap = activity.snapshot()
        self.assertEqual(snap['state'], 'working')
        self.assertIn('Checking Happy Wheels files… 3 of 355', snap['line'])
        self.assertIn('3s', snap['line'])

        clock.t += 6
        self.assertEqual(activity.snapshot()['state'], 'slow')

        clock.t += 20
        stalled = activity.snapshot()
        self.assertEqual(stalled['state'], 'stalled')
        self.assertIn('Frozen', stalled['line'])
        self.assertIn('Copy the log', stalled['line'])
        self.assertIn('Checking Happy Wheels files… 3 of 355', stalled['line'])

    def test_new_progress_clears_a_freeze(self):
        clock = Clock()
        activity = Activity(now=clock)
        activity.touch('install', 'Checking Happy Wheels files… 3 of 355')
        clock.t += 40
        self.assertEqual(activity.snapshot()['state'], 'stalled')
        activity.touch('install', 'Checking Happy Wheels files… 4 of 355')
        clock.t += 1
        self.assertEqual(activity.snapshot()['state'], 'working')

    def test_large_files_get_a_longer_quiet_window(self):
        self.assertGreater(stall_limit('Checking Happy Wheels.exe. This file is large…'), stall_limit('Checking Happy Wheels files… 1 of 10'))
        clock = Clock()
        activity = Activity(now=clock)
        activity.touch('install', 'Checking Happy Wheels files… 2 of 10 (resources/app.asar)')
        clock.t += 30
        self.assertEqual(activity.snapshot()['state'], 'slow')
        clock.t += 70
        self.assertEqual(activity.snapshot()['state'], 'stalled')

    def test_transfer_line_shows_bytes(self):
        self.assertEqual(format_transfer('Downloading v0.2.8', 512 * 1024, 2 * 1024 * 1024), 'Downloading v0.2.8… 0.5 MB of 2.0 MB')
        self.assertEqual(format_transfer('Downloading v0.2.8', 1024 * 1024, 0), 'Downloading v0.2.8… 1.0 MB')

    def test_report_includes_the_last_step_and_the_log(self):
        with tempfile.TemporaryDirectory() as temp:
            path = pathlib.Path(temp) / 'launcher.log'
            append_log(path, 'install: Checking Happy Wheels files… 3 of 355')
            append_log(path, 'Looks frozen.')
            text = diagnostic_report('0.2.8', 'install', r'C:\Games\Happy Wheels', path, {
                'state': 'stalled',
                'message': 'Checking Happy Wheels files… 3 of 355',
            })
        self.assertIn('JHWML 0.2.8', text)
        self.assertIn('Screen: install', text)
        self.assertIn('Checking Happy Wheels files… 3 of 355', text)
        self.assertIn('Looks frozen.', text)
        self.assertIn('Send this to Jimbob on Discord.', text)

    def test_log_stays_bounded(self):
        with tempfile.TemporaryDirectory() as temp:
            path = pathlib.Path(temp) / 'launcher.log'
            for index in range(500):
                append_log(path, 'x' * 1000 + f' {index}')
            self.assertLess(path.stat().st_size, 200_000)
            self.assertIn('499', path.read_text(encoding='utf-8'))


class LauncherAppStructureTests(unittest.TestCase):
    def test_library_check_starts_from_refresh(self):
        source = (ROOT / 'installer' / 'app.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        methods = {}
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name == 'Launcher':
                for item in node.body:
                    if isinstance(item, ast.FunctionDef):
                        methods[item.name] = ast.dump(item)
        self.assertIn('Thread', methods['refresh_library'])
        self.assertNotIn('Thread', methods['_library_note'])


if __name__ == '__main__':
    unittest.main()
