import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import app
from floodlens.incidents import Incidents
from floodlens.store import Store
from tests.test_images import JPEG, with_metadata


def run(*args, env=None):
    out = io.StringIO()
    with patch('sys.argv', ['app.py', *args]), patch.dict(os.environ, env or {}, clear=False), \
            redirect_stdout(out):
        code = app.main()
    return code, out.getvalue()


def observation(feed, station, epoch):
    return (feed, station, epoch, json.dumps({'station_id': station}))


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / 'x.sqlite3'
        self.store = Store(self.db)

    def tearDown(self):
        self.temp.cleanup()

    def test_prune_keeps_recent_observations_and_human_records(self):
        now = 2_000_000_000
        with self.store.connect() as db:
            db.executemany('INSERT INTO observations VALUES (?,?,?,?)', [
                observation('water', '1', now - 40 * 86400), observation('water', '1', now - 5 * 86400),
                observation('rain', '2', now - 31 * 86400), observation('rain', '2', now - 3600)])
        incidents = Incidents(self.store)
        incidents.create({'kind': 'situation', 'severity': 'low', 'location': 'x', 'description': 'y',
                          'photo': __import__('base64').b64encode(JPEG).decode()})
        self.assertEqual(self.store.prune_observations(30, now=now), 2)
        self.assertEqual(self.store.stats()['observation_count'], 2)
        self.assertEqual(len(incidents.latest()['reports']), 1)
        for days in (0, -1, True, 1.5):
            with self.subTest(days=days), self.assertRaises(ValueError):
                self.store.prune_observations(days)

    def test_prune_command_reports_and_exits(self):
        code, out = run('--db', str(self.db), '--prune-days', '30')
        self.assertEqual(code, 0)
        self.assertIn('Removed 0 observations older than 30 days', out)

    def test_scrub_command_cleans_existing_photos(self):
        with self.store.connect() as db:
            Incidents(self.store)
            db.execute("INSERT INTO incidents VALUES ('a','2026-01-01T00:00:00+00:00','situation','low',"
                       "'x','y',NULL,NULL,'image/jpeg',?)", (with_metadata(JPEG),))
        code, out = run('--db', str(self.db), '--scrub-photos')
        self.assertEqual(code, 0)
        self.assertIn('Photos cleaned: 1', out)
        self.assertNotIn(b'SecretCam', Incidents(self.store).photo('a')[1])

    def test_coordinator_key_file_is_created_once_and_reused(self):
        path = Path(self.temp.name) / 'private' / 'key.txt'
        first = app.coordinator_key_from_file(path)
        self.assertRegex(first, r'^[0-9a-f]{64}$')
        self.assertEqual(app.coordinator_key_from_file(path), first)
        if os.name == 'posix':
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        path.write_text('short\n', encoding='ascii')
        with self.assertRaises(SystemExit):
            app.coordinator_key_from_file(path)


if __name__ == '__main__':
    unittest.main()
