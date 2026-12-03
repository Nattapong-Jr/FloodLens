"""Coordinator summary of help requests and flood reports for a period.

Help requests contain contact details and precise coordinates, so this is only
served to the coordinator team.
"""
import sqlite3
from datetime import datetime, timedelta, timezone
from statistics import median

from floodlens.help_requests import NEEDS
from floodlens.live import BANGKOK

SEVERITIES = ('low', 'medium', 'high')
MAX_DAYS = 365
DAILY_DAYS = 14


def _parse(value):
    return datetime.fromisoformat(value) if value else None


def _minutes(start, end):
    return round((end - start).total_seconds() / 60, 1)


def _median(values):
    return round(median(values), 1) if values else None


def summarize(store, days=None, now=None):
    """Summary for the last `days` days (None = everything)."""
    if days is not None and (isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_DAYS):
        raise ValueError(f'days must be between 1 and {MAX_DAYS}')
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=days)).isoformat() if days else ''
    with store.connect() as db:
        db.row_factory = sqlite3.Row
        help_rows = [dict(row) for row in db.execute('''SELECT help_requests.*, accepted_at,
            COALESCE(assignee, '') AS assignee, COALESCE(outcome, '') AS outcome, closed_at
            FROM help_requests LEFT JOIN help_work USING (id)
            WHERE help_requests.created_at >= ? ORDER BY help_requests.created_at DESC''', (since,))]
        report_rows = [dict(row) for row in db.execute('''SELECT incidents.id, created_at, severity,
            location, description, latitude, longitude, COALESCE(reporter, '') AS reporter,
            confirmed_at, hidden_at FROM incidents LEFT JOIN incident_details USING (id)
            WHERE kind='situation' AND created_at >= ? ORDER BY created_at DESC''', (since,))]

    for row in help_rows:
        row['status'] = 'closed' if row['closed_at'] else 'accepted' if row['accepted_at'] else 'received'
    by_status = {status: sum(r['status'] == status for r in help_rows)
                 for status in ('received', 'accepted', 'closed')}
    to_accept = [_minutes(_parse(r['created_at']), _parse(r['accepted_at']))
                 for r in help_rows if r['accepted_at']]
    to_close = [_minutes(_parse(r['created_at']), _parse(r['closed_at']))
                for r in help_rows if r['closed_at']]
    waiting = [_minutes(_parse(r['created_at']), now) for r in help_rows if r['status'] == 'received']

    visible = [r for r in report_rows if not r['hidden_at']]

    # Daily counts in Bangkok time for the most recent days of the period.
    today = now.astimezone(BANGKOK).date()
    span = min(days or DAILY_DAYS, DAILY_DAYS)
    dates = [today - timedelta(days=offset) for offset in range(span - 1, -1, -1)]
    def local_day(row):
        return _parse(row['created_at']).astimezone(BANGKOK).date()
    daily = [{'date': day.isoformat(),
              'help': sum(local_day(r) == day for r in help_rows),
              'floods': sum(local_day(r) == day for r in report_rows)} for day in dates]

    return {
        'generated_at': now.isoformat(),
        'period_days': days,
        'help': {
            'total': len(help_rows),
            'by_status': by_status,
            'by_need': {need: sum(r['need'] == need for r in help_rows) for need in NEEDS},
            'people_total': sum(r['people'] for r in help_rows),
            'people_open': sum(r['people'] for r in help_rows if r['status'] != 'closed'),
            'median_minutes_to_accept': _median(to_accept),
            'median_minutes_to_close': _median(to_close),
            'longest_waiting_minutes': max(waiting) if waiting else None,
            'requests': help_rows,
        },
        'floods': {
            'total': len(report_rows),
            'public': len(visible),
            'hidden': len(report_rows) - len(visible),
            'confirmed': sum(bool(r['confirmed_at']) for r in visible),
            'with_location': sum(r['latitude'] is not None for r in visible),
            'by_severity': {level: sum(r['severity'] == level for r in visible) for level in SEVERITIES},
            'reports': report_rows,
        },
        'daily': daily,
    }
