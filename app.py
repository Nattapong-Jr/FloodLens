"""Local-only, dependency-free dashboard. Run: python app.py"""
import argparse
import hmac
import json
import os
import secrets
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from floodlens.incidents import Incidents, MAX_REQUEST
from floodlens.help_requests import HelpRequests
from floodlens.data import load_csv
from floodlens.live import LiveService
from floodlens.monitor import Monitor
from floodlens.ratelimit import RateLimiter
from floodlens.summary import summarize
from floodlens.store import Store, SubmissionConflict

ROOT = Path(__file__).resolve().parent

# Static files served from web/. One table so every page gets the same headers.
PAGES = {
    '/': 'index.html', '/index.html': 'index.html', '/dashboard.js': 'dashboard.js',
    '/csv': 'csv.html', '/csv.js': 'csv.js',
    '/report': 'report.html', '/reports.js': 'reports.js',
    '/help': 'help.html', '/help.js': 'help.js', '/help-tools.css': 'help-tools.css',
    '/track': 'track.html', '/coordinator': 'coordinator.html',
    '/help-tools.js': 'help-tools.js', '/campus.js': 'campus.js',
    '/help-coverage.js': 'help-coverage.js', '/submission.js': 'submission.js',
    '/ui.css': 'ui.css', '/theme.js': 'theme.js', '/favicon.svg': 'favicon.svg',
    '/summary': 'summary.html', '/summary.js': 'summary.js',
}
MIME = {'.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8',
        '.js': 'text/javascript; charset=utf-8', '.svg': 'image/svg+xml'}

# Leaflet comes from unpkg, map tiles from OpenStreetMap, the storm map is an
# iframe from the Thai Meteorological Department. Everything else is local.
CSP = '; '.join((
    "default-src 'self'",
    "script-src 'self' https://unpkg.com",
    "style-src 'self' 'unsafe-inline' https://unpkg.com",
    "img-src 'self' data: blob: https://tile.openstreetmap.org https://unpkg.com",
    "connect-src 'self'",
    "frame-src https://www.tmd.go.th",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
))
SECURITY_HEADERS = {
    'X-Content-Type-Options': 'nosniff',
    'Content-Security-Policy': CSP,
    'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'strict-origin-when-cross-origin',
    'Permissions-Policy': 'geolocation=(self), camera=(), microphone=()',
}


# Public submissions allowed per window (count, seconds) for the whole server.
SUBMISSION_LIMITS = {'/api/reports': (30, 600), '/api/help': (30, 600)}


def allowed_hosts(port):
    """Host values a browser sends for this local server (blocks DNS rebinding)."""
    names = ('127.0.0.1', 'localhost', '[::1]')
    hosts = {f'{name}:{port}' for name in names}
    if port == 80:
        hosts.update(names)
    return hosts


def api_response(path, monitor, store, rows, issues):
    route = urlsplit(path)
    query = parse_qs(route.query)
    if route.path == '/api/live':
        return monitor.view(query.get('scope', ['local'])[0])
    if route.path == '/api/history':
        feed = query.get('feed', ['water'])[0]
        station = query.get('station_id', [''])[0]
        if not station or len(station) > 100:
            raise ValueError('station_id is required (max 100 characters)')
        hours = int(query.get('hours', ['48'])[0])
        return {'feed': feed, 'station_id': station, 'hours': hours,
                'rows': store.history(feed, station, hours)}
    if route.path == '/api/health':
        view = monitor.view()
        return {'system': view['system'], 'feeds': {k: {'status': v['status'],
                'fetched_at': v.get('fetched_at'), 'cache_stale': v['cache_stale']}
                for k, v in view['feeds'].items()},
                'database': {'bytes': store.size_bytes()}}
    if route.path == '/api/data':
        return {'rows': rows, 'issues': issues}
    return None


def coordinator_key_from_file(path):
    """Read the coordinator key, creating a random one (owner-only file) if missing."""
    path = Path(path)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='ascii') as handle:
            handle.write(secrets.token_hex(32) + '\n')
    key = path.read_text(encoding='ascii').strip()
    if len(key) < 32:
        raise SystemExit(f'Coordinator key in {path} must be at least 32 characters')
    return key


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', type=Path, default=ROOT / 'data/demo.csv')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--check-live', action='store_true',
                        help='Fetch real feeds, print JSON, exit 1 unless all feeds have data')
    parser.add_argument('--db', type=Path, default=ROOT / 'data/floodlens.sqlite3')
    parser.add_argument('--collect-once', action='store_true',
                        help='Fetch and archive one regional snapshot, then exit')
    parser.add_argument('--prune-days', type=int, metavar='DAYS',
                        help='Delete station observations older than DAYS days, compact the database, then exit')
    parser.add_argument('--scrub-photos', action='store_true',
                        help='Remove location and camera metadata from photos already saved, then exit')
    parser.add_argument('--coordinator-key-file', type=Path, metavar='PATH',
                        help='Read the coordinator key from PATH (created with a random key if missing) '
                             'when FLOODLENS_COORDINATOR_KEY is not set')
    args = parser.parse_args()
    live = LiveService()
    if args.check_live:
        result = live.get()
        print(json.dumps(result, ensure_ascii=True, allow_nan=False, indent=2))
        return 0 if all(feed['status'] == 'ok' for feed in result['feeds'].values()) else 1
    store = Store(args.db)
    monitor = Monitor(live, store)
    incidents = Incidents(store)
    help_requests = HelpRequests(store)
    if args.prune_days is not None:
        before = store.size_bytes()
        try:
            removed = store.prune_observations(args.prune_days)
        except ValueError as exc:
            parser.error(f'--prune-days: {exc}')
        try:
            store.compact()
            note = ''
        except sqlite3.OperationalError as exc:
            note = f' (not compacted: {exc}; stop the server and run again to shrink the file)'
        print(f'Removed {removed} observations older than {args.prune_days} days; '
              f'database {before:,} -> {store.size_bytes():,} bytes{note}')
        return 0
    if args.scrub_photos:
        cleaned, unchanged, unreadable = incidents.scrub_photos()
        print(f'Photos cleaned: {cleaned}, already clean: {unchanged}, unreadable (left as is): {unreadable}')
        return 0
    coordinator_key = os.environ.get('FLOODLENS_COORDINATOR_KEY', '')
    if not coordinator_key and args.coordinator_key_file:
        coordinator_key = coordinator_key_from_file(args.coordinator_key_file)
        print(f'Coordinator key: {args.coordinator_key_file.resolve()}', flush=True)
    coordinator_key = coordinator_key.encode()
    coverage = {name: os.environ.get('FLOODLENS_HELP_' + name.upper(), '').strip()
                for name in ('team', 'hours', 'contact')}
    if args.collect_once:
        monitor.collect()
        result = monitor.view('regional')
        print(json.dumps(result, ensure_ascii=True, allow_nan=False, indent=2))
        return 0 if not result['system']['last_error'] and all(f['status'] == 'ok' for f in result['feeds'].values()) else 1
    rows, issues = load_csv(args.data)
    limiters = {route: RateLimiter(*limit) for route, limit in SUBMISSION_LIMITS.items()}

    class Handler(BaseHTTPRequestHandler):
        def host_allowed(self):
            host = (self.headers.get('Host') or '').lower()
            server = getattr(self, 'server', None)  # absent when a test builds the handler directly
            port = server.server_address[1] if server else args.port
            if host in allowed_hosts(port):
                return True
            self.reply({'error': 'Host not allowed'}, 400)
            return False

        def body(self, data):
            if self.command != 'HEAD':
                self.wfile.write(data)

        def end_headers(self):
            for name, value in SECURITY_HEADERS.items():
                self.send_header(name, value)
            super().end_headers()

        def bearer(self):
            value = self.headers.get('Authorization', '')
            return value[7:] if value.startswith('Bearer ') else ''

        def coordinator_allowed(self):
            if len(coordinator_key) >= 32 and hmac.compare_digest(self.bearer().encode(), coordinator_key):
                return True
            self.reply({'error': 'ต้องใช้รหัสทีมรับเรื่อง'}, 401)
            return False

        def reply(self, payload, status=200, extra_headers=None):
            body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            self.send_response(status)
            for name, value in (extra_headers or {}).items():
                self.send_header(name, value)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.body(body)

        def do_POST(self):
            if not self.host_allowed():
                return
            if self.path not in ('/api/reports', '/api/help', '/api/help/queue', '/api/reports/confirm',
                                 '/api/reports/hide'):
                self.reply({'error': 'Not found'}, 404)
                return
            # Browsers must submit from this server, never from an unrelated site.
            origin = self.headers.get('Origin')
            if origin and origin != 'http://' + self.headers.get('Host', ''):
                self.reply({'error': 'Origin not allowed'}, 403)
                return
            if self.path in limiters:
                allowed, wait = limiters[self.path].allow(self.client_address[0])
                if not allowed:
                    self.close_connection = True
                    self.reply({'error': f'มีการส่งข้อมูลถี่เกินไป กรุณาลองใหม่ในอีก {wait} วินาที'},
                               429, {'Retry-After': str(wait)})
                    return
            updating_queue = self.path == '/api/help/queue'
            coordinator_only = updating_queue or self.path in ('/api/reports/confirm', '/api/reports/hide')
            if coordinator_only and not self.coordinator_allowed():
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if length <= 0:
                    self.reply({'error': 'ไม่พบข้อมูลที่ส่งมา'}, 400)
                    return
                if length > MAX_REQUEST:
                    self.close_connection = True
                    self.reply({'error': 'ข้อมูลมีขนาดใหญ่เกินไป (รูปไม่เกิน 3 MB)'}, 413)
                    return
                if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                    self.reply({'error': 'Content-Type must be application/json'}, 415)
                    return
                payload = json.loads(self.rfile.read(length))
                if self.path == '/api/reports/confirm':
                    if not isinstance(payload, dict) or not isinstance(payload.get('id'), str):
                        raise ValueError('กรุณาระบุเลขอ้างอิงรายงาน')
                    confirmed = incidents.confirm(payload['id'])
                    self.reply({'confirmed': confirmed}, 200 if confirmed else 404)
                    return
                if self.path == '/api/reports/hide':
                    if not isinstance(payload, dict):
                        raise ValueError('ข้อมูลต้องเป็น JSON object')
                    found = incidents.set_hidden(payload.get('id'), payload.get('hidden'))
                    self.reply({'hidden': payload['hidden']} if found else {'error': 'ไม่พบรายงาน'},
                               200 if found else 404)
                    return
                if updating_queue:
                    if help_requests.update(payload):
                        self.reply({'updated': True})
                    else:
                        self.reply({'error': 'รายการเปลี่ยนแล้ว กรุณาโหลดคิวอีกครั้ง'}, 409)
                    return
                source = help_requests if self.path == '/api/help' else incidents
                result = store.submit(self.path, self.headers.get('Idempotency-Key'), payload, source.create)
            except SubmissionConflict as exc:
                self.reply({'error': str(exc)}, 409)
                return
            except (ValueError, UnicodeError) as exc:
                self.reply({'error': str(exc)}, 400)
                return
            except Exception:
                self.reply({'error': 'บันทึกไม่สำเร็จ กรุณาลองอีกครั้ง'}, 500)
                return
            self.reply(result, 201)

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            if not self.host_allowed():
                return
            route = urlsplit(self.path).path
            if route == '/api/help/coverage':
                self.reply({'coverage': coverage if all(coverage.values()) else None})
                return
            if route == '/api/help/status':
                result = help_requests.track(self.bearer())
                self.reply(result or {'error': 'ไม่พบคำขอ'}, 200 if result else 404)
                return
            if route == '/api/help/queue':
                if self.coordinator_allowed():
                    self.reply(help_requests.queue())
                return
            if route == '/api/reports':
                self.reply(incidents.latest())
                return
            if route == '/api/summary':
                if self.coordinator_allowed():
                    value = parse_qs(urlsplit(self.path).query).get('days', ['all'])[0]
                    try:
                        days = None if value == 'all' else int(value)
                        self.reply(summarize(store, days))
                    except ValueError:
                        self.reply({'error': 'ช่วงเวลาต้องเป็น all หรือ 1-365 วัน'}, 400)
                return
            if route == '/api/reports/review':
                if self.coordinator_allowed():
                    self.reply(incidents.review())
                return
            if route in ('/api/reports.csv', '/api/reports.geojson'):
                if route.endswith('.csv'):
                    body, mime = incidents.export_csv().encode(), 'text/csv; charset=utf-8'
                else:
                    body = json.dumps(incidents.export_geojson(), ensure_ascii=False, allow_nan=False).encode()
                    mime = 'application/geo+json; charset=utf-8'
                self.send_response(200)
                self.send_header('Content-Type', mime)
                self.send_header('Content-Disposition',
                                 'attachment; filename="floodlens-reports' + route[len('/api/reports'):] + '"')
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.body(body)
                return
            if route == '/api/reports/campus':
                self.reply(incidents.campus())
                return
            if route.startswith('/api/reports/') and route.endswith('/photo'):
                item = incidents.photo(route[len('/api/reports/'):-len('/photo')])
                if not item:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header('Content-Type', item[0])
                self.send_header('Content-Length', str(len(item[1])))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.body(item[1])
                return
            if route == '/report' and parse_qs(urlsplit(self.path).query).get('kind') == ['help']:
                self.send_response(303)
                self.send_header('Location', '/help')
                self.end_headers()
                return
            if route == '/favicon.ico':
                self.send_response(204)
                self.end_headers()
                return
            if route in PAGES:
                filename = PAGES[route]
                body = (ROOT / 'web' / filename).read_bytes()
                self.send_response(200)
                self.send_header('Content-Type', MIME[Path(filename).suffix])
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.body(body)
                return
            try:
                payload, status = api_response(self.path, monitor, store, rows, issues), 200
            except ValueError as exc:
                payload, status = {'error': str(exc)}, 400
            except Exception:
                payload, status = {'error': 'Internal error; inspect collector health and database access'}, 500
            if payload is None:
                self.send_error(404)
                return
            self.reply(payload, status)

    print(f'FloodLens: http://127.0.0.1:{args.port} (Ctrl+C to stop)', flush=True)
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    monitor.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        monitor.stop()


if __name__ == '__main__':
    raise SystemExit(main())
