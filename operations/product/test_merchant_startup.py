"""Test the merchant desktop startup contract without accessing a real profile."""
from pathlib import Path
import runpy
import tempfile
import unittest


startup = runpy.run_path(str(Path(__file__).resolve().parents[2] /
                            'runtime/merchant-browser/desktop'))['startup_argument']
HOME = 'https://example.com/'


class StartupTest(unittest.TestCase):
    def test_restore_only_shared_chrome(self):
        for name in ['Default', 'Profile 2']:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as root:
                sessions = Path(root, name, 'Sessions')
                sessions.mkdir(parents=True)
                (sessions / 'Session_123').write_bytes(b'SNSS' + bytes(16))
                self.assertEqual(startup(Path(root), HOME, 'a', False), '--restore-last-session')
                for account, selkies in [(None, False), ('b', False), ('a', True)]:
                    self.assertEqual(startup(Path(root), HOME, account, selkies), HOME)

    def test_fallback_without_session(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(startup(Path(root), None, 'a', False), 'about:blank')
            sessions = Path(root, 'Default', 'Sessions')
            sessions.mkdir(parents=True)
            (sessions / 'Tabs_123').write_bytes(bytes(32))
            (sessions / 'Session_123').write_bytes(bytes(8))
            (sessions / 'Session_456').symlink_to('Tabs_123')
            self.assertEqual(startup(Path(root), HOME, 'a', False), HOME)


if __name__ == '__main__':
    unittest.main()
