"""HTTP layer contracts for app.py: routing, auth, origin checks and body limits.

The real server runs on a random local port. The live feeds are replaced with a
fetcher that fails at once, so no test touches the network.
"""
import base64
import http.client
import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import app
from floodlens.incidents import MAX_REQUEST
from floodlens.live import LiveService
from tests.test_images import JPEG, with_metadata

KEY = 'k' * 40
JSON = {'Content-Type': 'application/json'}


def offline_fetch(url):
    raise OSError('network disabled in tests')


class LiveServer(unittest.TestCase):
    """Runs app.main() on a random port with an offline fetcher, once per test class."""
    limits = None  # override SUBMISSION_LIMITS for a class

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.servers, cls.ready = [], threading.Event()
        real_server = app.ThreadingHTTPServer

        def capture(*args, **kwargs):
            server = real_server(*args, **kwargs)
            cls.servers.append(server)
            cls.ready.set()
            return server

        argv = ['app.py', '--port', '0', '--db', str(Path(cls.tmp.name) / 't.sqlite3')]
        cls.patches = [
            patch('sys.argv', argv),
            patch.dict(os.environ, {'FLOODLENS_COORDINATOR_KEY': KEY}),
            patch('app.LiveService', lambda: LiveService(fetch=offline_fetch)),
            patch('app.ThreadingHTTPServer', capture),
        ]
        if cls.limits is not None:
            cls.patches.append(patch('app.SUBMISSION_LIMITS', cls.limits))
        for item in cls.patches:
            item.start()
        cls.thread = threading.Thread(target=cls.run_main, daemon=True)
        cls.thread.start()
        if not cls.ready.wait(10):
            raise RuntimeError('server did not start')
        cls.port = cls.servers[0].server_address[1]

    @classmethod
    def run_main(cls):
        with redirect_stdout(io.StringIO()):
            app.main()

    def raw(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            conn.close()

    def request(self, method, path, body=None, headers=None):
        status, _, data = self.raw(method, path, body, headers)
        return status, data

    def post(self, path, payload, headers=None):
        return self.request('POST', path, json.dumps(payload), {**JSON, **(headers or {})})

    @classmethod
    def tearDownClass(cls):
        cls.servers[0].shutdown()
        cls.thread.join(30)
        for item in cls.patches:
            item.stop()
        cls.tmp.cleanup()


class ServerTests(LiveServer):
    def test_pages_are_served_with_and_without_query_string(self):
        for path in ('/', '/?x=1', '/csv', '/csv?x=1', '/dashboard.js', '/dashboard.js?v=2',
                     '/help', '/report', '/coordinator', '/track', '/ui.css', '/theme.js'):
            with self.subTest(path=path):
                self.assertEqual(self.request('GET', path)[0], 200)

    def test_every_page_has_the_navigation_bar_with_the_main_links(self):
        for path in ('/', '/csv', '/help', '/report', '/track', '/coordinator', '/summary'):
            with self.subTest(path=path):
                body = self.request('GET', path)[1].decode()
                self.assertIn('class="site-bar"', body)
                for link in ('href="/help"', 'href="/report"', 'href="/csv"'):
                    self.assertIn(link, body)
        home = self.request('GET', '/')[1].decode()
        self.assertEqual(home.count('id="analyzeCsv"'), 1)
        self.assertNotIn('dashboard-action', home)

    def test_unknown_paths_are_404(self):
        for path in ('/nope', '/../app.py', '/api/unknown'):
            with self.subTest(path=path):
                self.assertEqual(self.request('GET', path)[0], 404)

    def test_empty_body_is_400_and_oversized_body_is_413(self):
        self.assertEqual(self.request('POST', '/api/help', headers={**JSON, 'Content-Length': '0'})[0], 400)
        status, _ = self.request('POST', '/api/help',
                                 headers={**JSON, 'Content-Length': str(MAX_REQUEST + 1)})
        self.assertEqual(status, 413)

    def test_content_type_and_origin_are_enforced(self):
        body = json.dumps({})
        status, _ = self.request('POST', '/api/help', body, {'Content-Type': 'text/plain'})
        self.assertEqual(status, 415)
        status, _ = self.post('/api/help', {}, {'Origin': 'http://evil.example'})
        self.assertEqual(status, 403)

    def test_same_origin_help_request_is_saved_and_listed_for_coordinator(self):
        payload = {'need': 'supplies', 'people': 3, 'landmark': 'test landmark'}
        status, raw = self.post('/api/help', payload, {'Origin': f'http://127.0.0.1:{self.port}'})
        self.assertEqual(status, 201)
        ident = json.loads(raw)['id']
        status, raw = self.request('GET', '/api/help/queue', headers={'Authorization': 'Bearer ' + KEY})
        self.assertEqual(status, 200)
        self.assertIn(ident, [r['id'] for r in json.loads(raw)['requests']])

    def test_coordinator_endpoints_require_the_key(self):
        for headers in ({}, {'Authorization': 'Bearer wrong'}, {'Authorization': KEY}):
            with self.subTest(headers=headers):
                self.assertEqual(self.request('GET', '/api/help/queue', headers=headers)[0], 401)
                self.assertEqual(self.post('/api/help/queue', {}, headers)[0], 401)
                self.assertEqual(self.post('/api/reports/confirm', {}, headers)[0], 401)

    def test_invalid_submissions_are_rejected(self):
        self.assertEqual(self.post('/api/help', {'need': 'supplies', 'people': True, 'landmark': 'x'})[0], 400)
        self.assertEqual(self.post('/api/help', {}, {'Idempotency-Key': 'not-a-uuid'})[0], 400)

    def test_history_validates_parameters(self):
        for query in ('', '?feed=water', '?feed=water&station_id=1&hours=abc',
                      '?feed=water&station_id=1&hours=0', '?feed=bad&station_id=1'):
            with self.subTest(query=query):
                self.assertEqual(self.request('GET', '/api/history' + query)[0], 400)

    def test_page_and_favicon_routes(self):
        for path in ('/csv.js', '/favicon.svg'):
            with self.subTest(path=path):
                self.assertEqual(self.request('GET', path)[0], 200)
        self.assertEqual(self.raw('GET', '/favicon.svg')[1]['Content-Type'], 'image/svg+xml')
        self.assertEqual(self.request('GET', '/favicon.ico')[0], 204)

    def test_unknown_host_is_rejected_and_local_names_are_accepted(self):
        for host in ('evil.example', f'evil.example:{self.port}', '127.0.0.1:1', ''):
            with self.subTest(host=host):
                self.assertEqual(self.request('GET', '/api/reports', headers={'Host': host})[0], 400)
                self.assertEqual(self.post('/api/help', {}, {'Host': host})[0], 400)
        for host in (f'localhost:{self.port}', f'LOCALHOST:{self.port}', f'[::1]:{self.port}'):
            with self.subTest(host=host):
                self.assertEqual(self.request('GET', '/api/reports', headers={'Host': host})[0], 200)

    def test_security_headers_on_pages_and_api(self):
        for path in ('/', '/report', '/api/reports'):
            with self.subTest(path=path):
                headers = self.raw('GET', path)[1]
                self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')
                self.assertEqual(headers['X-Frame-Options'], 'DENY')
                self.assertIn("frame-ancestors 'none'", headers['Content-Security-Policy'])
                self.assertIn("script-src 'self' https://unpkg.com", headers['Content-Security-Policy'])
                self.assertNotIn('unsafe-inline', headers['Content-Security-Policy'].split('style-src')[0])

    def test_no_page_has_inline_scripts(self):
        """The CSP does not allow inline scripts, so pages must not use them."""
        for path in ('/', '/csv', '/help', '/report', '/track', '/coordinator', '/summary'):
            with self.subTest(path=path):
                html = self.request('GET', path)[1].decode()
                self.assertNotRegex(html, r'<script(?![^>]*\bsrc=)[^>]*>')
                self.assertNotRegex(html, r'\son[a-z]+="')

    def test_head_returns_headers_without_body(self):
        status, headers, body = self.raw('HEAD', '/report')
        self.assertEqual(status, 200)
        self.assertGreater(int(headers['Content-Length']), 1000)
        self.assertEqual(body, b'')
        self.assertEqual(self.raw('HEAD', '/api/reports')[2], b'')

    def test_health_reports_database_size(self):
        health = json.loads(self.request('GET', '/api/health')[1])
        self.assertGreater(health['database']['bytes'], 0)

    def submit_report(self, **extra):
        payload = dict(kind='situation', severity='low', location='KMITL gate', description='=1+1 water',
                       photo=base64.b64encode(with_metadata(JPEG)).decode(), **extra)
        status, body = self.post('/api/reports', payload)
        self.assertEqual(status, 201, body)
        return json.loads(body)['id']

    def test_uploaded_photo_is_served_without_metadata(self):
        ident = self.submit_report()
        photo = self.request('GET', f'/api/reports/{ident}/photo')[1]
        self.assertTrue(photo.startswith(b'\xff\xd8'))
        self.assertNotIn(b'SecretCam', photo)

    def test_coordinator_can_hide_and_show_a_report(self):
        auth = {'Authorization': 'Bearer ' + KEY}
        ident = self.submit_report(latitude=13.7299, longitude=100.7782)
        self.assertEqual(self.post('/api/reports/hide', {'id': ident, 'hidden': True})[0], 401)
        self.assertEqual(self.request('GET', '/api/reports/review')[0], 401)
        self.assertEqual(self.post('/api/reports/hide', {'id': ident, 'hidden': 'yes'}, auth)[0], 400)
        self.assertEqual(self.post('/api/reports/hide', {'id': 'missing', 'hidden': True}, auth)[0], 404)
        self.assertEqual(self.post('/api/reports/hide', {'id': ident, 'hidden': True}, auth)[0], 200)

        public = lambda path: json.loads(self.request('GET', path)[1])['reports']
        self.assertNotIn(ident, [r['id'] for r in public('/api/reports')])
        self.assertNotIn(ident, [r['id'] for r in public('/api/reports/campus')])
        self.assertEqual(self.request('GET', f'/api/reports/{ident}/photo')[0], 404)
        self.assertNotIn(ident, self.request('GET', '/api/reports.csv')[1].decode())
        review = json.loads(self.request('GET', '/api/reports/review', headers=auth)[1])['reports']
        self.assertIsNotNone(next(r for r in review if r['id'] == ident)['hidden_at'])

        self.assertEqual(self.post('/api/reports/hide', {'id': ident, 'hidden': False}, auth)[0], 200)
        self.assertIn(ident, [r['id'] for r in public('/api/reports')])

    def test_exports_contain_public_reports_only(self):
        located = self.submit_report(latitude=13.7299, longitude=100.7782, reporter='Somchai')
        unlocated = self.submit_report()
        status, headers, body = self.raw('GET', '/api/reports.csv')
        self.assertEqual(status, 200)
        self.assertIn('attachment; filename="floodlens-reports.csv"', headers['Content-Disposition'])
        text = body.decode('utf-8')
        self.assertTrue(text.startswith('\ufeffid,created_at,severity'))
        self.assertIn(located, text)
        self.assertIn(unlocated, text)
        self.assertNotIn('Somchai', text)
        self.assertIn("'=1+1 water", text)  # spreadsheet formulas are neutralised
        status, headers, body = self.raw('GET', '/api/reports.geojson')
        self.assertTrue(headers['Content-Type'].startswith('application/geo+json'))
        collection = json.loads(body)
        self.assertEqual(collection['type'], 'FeatureCollection')
        feature = next(f for f in collection['features'] if f['properties']['id'] == located)
        self.assertEqual(feature['geometry'], {'type': 'Point', 'coordinates': [100.7782, 13.7299]})
        self.assertNotIn('reporter', feature['properties'])
        self.assertNotIn(unlocated, [f['properties']['id'] for f in collection['features']])


    def test_summary_requires_the_key_and_validates_the_period(self):
        auth = {'Authorization': 'Bearer ' + KEY}
        self.assertEqual(self.request('GET', '/api/summary')[0], 401)
        self.assertEqual(self.request('GET', '/api/summary', headers={'Authorization': 'Bearer wrong'})[0], 401)
        for days in ('0', '366', 'abc', '7.5'):
            with self.subTest(days=days):
                self.assertEqual(self.request('GET', '/api/summary?days=' + days, headers=auth)[0], 400)
        self.post('/api/help', {'need': 'medical', 'people': 2, 'landmark': 'summary test', 'contact': '089'})
        for days in ('1', '7', '365', 'all'):
            with self.subTest(days=days):
                status, body = self.request('GET', '/api/summary?days=' + days, headers=auth)
                self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertIn('summary test', [r['landmark'] for r in result['help']['requests']])
        self.assertGreaterEqual(result['help']['by_need']['medical'], 1)
        self.assertEqual(self.raw('GET', '/api/summary', headers=auth)[1]['Cache-Control'], 'no-store')

    def test_summary_page_is_served_and_linked_from_the_coordinator_page(self):
        status, body = self.request('GET', '/summary')
        self.assertEqual(status, 200)
        self.assertIn('/summary.js', body.decode())
        self.assertEqual(self.request('GET', '/summary.js')[0], 200)
        self.assertIn('href="/summary"', self.request('GET', '/coordinator')[1].decode())

class RateLimitTests(LiveServer):
    limits = {'/api/reports': (2, 600), '/api/help': (2, 600)}

    def test_submissions_over_the_limit_get_429_with_retry_after(self):
        payload = {'need': 'supplies', 'people': 1, 'landmark': 'x'}
        self.assertEqual(self.post('/api/help', payload)[0], 201)
        self.assertEqual(self.post('/api/help', {})[0], 400)  # rejected attempts still count
        status, headers, body = self.raw('POST', '/api/help', json.dumps(payload), JSON)
        self.assertEqual(status, 429)
        self.assertGreater(int(headers['Retry-After']), 0)
        self.assertIn('ถี่เกินไป', json.loads(body)['error'])
        # Each route has its own budget, and reading is never limited.
        self.assertEqual(self.post('/api/reports', {})[0], 400)
        self.assertEqual(self.request('GET', '/api/reports')[0], 200)


if __name__ == '__main__':
    unittest.main()
