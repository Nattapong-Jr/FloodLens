import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from floodlens.help_requests import HelpRequests
from floodlens.incidents import Incidents
from floodlens.store import Store
from floodlens.summary import summarize

NOW = datetime(2026, 12, 3, 5, 0, tzinfo=timezone.utc)  # 12:00 in Bangkok


def iso(hours_ago):
    return (NOW - timedelta(hours=hours_ago)).isoformat()


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'x.sqlite3')
        HelpRequests(self.store)
        Incidents(self.store)
        with self.store.connect() as db:
            help_rows = [  # id, hours ago, need, people
                ('h1', 2, 'medical', 3), ('h2', 30, 'supplies', 5), ('h3', 50, 'evacuation', 10),
                ('h4', 24 * 20, 'supplies', 2)]
            for ident, ago, need, people in help_rows:
                db.execute('INSERT INTO help_requests VALUES (?,?,?,?,?,?,?,?,?)',
                           (ident, iso(ago), need, people, 'landmark ' + ident, '', '081', None, None))
            # h2 accepted after 30 minutes, h3 accepted after 1 hour and closed after 5 hours.
            db.execute('INSERT INTO help_work VALUES (?,?,?,?,?)', ('h2', iso(29.5), 'Team A', '', None))
            db.execute('INSERT INTO help_work VALUES (?,?,?,?,?)', ('h3', iso(49), 'Team B', 'done', iso(45)))
            for ident, ago, severity, lat in (('r1', 1, 'high', 13.73), ('r2', 26, 'low', None),
                                              ('r3', 3, 'medium', 13.72), ('r4', 24 * 40, 'high', None)):
                db.execute("INSERT INTO incidents VALUES (?,?,'situation',?,'loc','desc',?,?,'image/jpeg',x'00')",
                           (ident, iso(ago), severity, lat, 100.77 if lat else None))
            db.execute('INSERT INTO incident_details (id, reporter, confirmed_at, hidden_at) VALUES (?,?,?,?)',
                       ('r1', 'Somchai', iso(0.5), None))
            db.execute('INSERT INTO incident_details (id, reporter, confirmed_at, hidden_at) VALUES (?,?,?,?)',
                       ('r3', '', None, iso(2)))

    def tearDown(self):
        self.temp.cleanup()

    def test_seven_day_summary(self):
        result = summarize(self.store, 7, now=NOW)
        help = result['help']
        self.assertEqual(help['total'], 3)
        self.assertEqual(help['by_status'], {'received': 1, 'accepted': 1, 'closed': 1})
        self.assertEqual(help['by_need'], {'evacuation': 1, 'supplies': 1, 'medical': 1, 'other': 0})
        self.assertEqual((help['people_total'], help['people_open']), (18, 8))
        self.assertEqual(help['median_minutes_to_accept'], 45.0)
        self.assertEqual(help['median_minutes_to_close'], 300.0)
        self.assertEqual(help['longest_waiting_minutes'], 120.0)
        self.assertEqual([r['id'] for r in help['requests']], ['h1', 'h2', 'h3'])
        self.assertEqual(help['requests'][0]['contact'], '081')

        floods = result['floods']
        self.assertEqual((floods['total'], floods['public'], floods['hidden']), (3, 2, 1))
        self.assertEqual((floods['confirmed'], floods['with_location']), (1, 1))
        self.assertEqual(floods['by_severity'], {'low': 1, 'medium': 0, 'high': 1})
        self.assertEqual(next(r for r in floods['reports'] if r['id'] == 'r1')['reporter'], 'Somchai')

    def test_daily_counts_use_bangkok_days(self):
        daily = summarize(self.store, 7, now=NOW)['daily']
        self.assertEqual(len(daily), 7)
        self.assertEqual(daily[-1], {'date': '2026-12-03', 'help': 1, 'floods': 2})
        self.assertEqual(daily[-2], {'date': '2026-12-02', 'help': 1, 'floods': 1})
        self.assertEqual(daily[-3], {'date': '2026-12-01', 'help': 1, 'floods': 0})
        self.assertEqual(len(summarize(self.store, 1, now=NOW)['daily']), 1)
        self.assertEqual(len(summarize(self.store, None, now=NOW)['daily']), 14)

    def test_all_time_includes_old_records(self):
        result = summarize(self.store, None, now=NOW)
        self.assertEqual((result['help']['total'], result['floods']['total']), (4, 4))
        self.assertIsNone(result['period_days'])

    def test_empty_period(self):
        empty = Store(Path(self.temp.name) / 'empty.sqlite3')
        HelpRequests(empty)
        Incidents(empty)
        result = summarize(empty, 1, now=NOW)
        self.assertEqual(result['help']['total'], 0)
        self.assertIsNone(result['help']['median_minutes_to_accept'])
        self.assertIsNone(result['help']['longest_waiting_minutes'])

    def test_rejects_bad_periods(self):
        for days in (0, -1, 366, True, 1.5, '7'):
            with self.subTest(days=days), self.assertRaises(ValueError):
                summarize(self.store, days, now=NOW)


if __name__ == '__main__':
    unittest.main()
