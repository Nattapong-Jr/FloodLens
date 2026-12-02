"""HTTP layer contracts for app.py: routing, auth, origin checks and body limits.

The real server runs on a random local port. The live feeds are replaced with a
fetcher that fails at once, so no test touches the network.
"""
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

KEY = 'k' * 40
JSON = {'Content-Type': 'application/json'}


def offline_fetch(url):
    raise OSError('network disabled in tests')


class ServerTests(unittest.TestCase):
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

    @classmethod
    def tearDownClass(cls):
        cls.servers[0].shutdown()
        cls.thread.join(30)
        for item in cls.patches:
            item.stop()
        cls.tmp.cleanup()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    def post(self, path, payload, headers=None):
        return self.request('POST', path, json.dumps(payload), {**JSON, **(headers or {})})

    def test_pages_are_served_with_and_without_query_string(self):
        for path in ('/', '/?x=1', '/csv', '/csv?x=1', '/dashboard.js', '/dashboard.js?v=2',
                     '/help', '/report', '/coordinator', '/track', '/ui.css', '/theme.js'):
            with self.subTest(path=path):
                self.assertEqual(self.request('GET', path)[0], 200)

    def test_every_page_has_the_navigation_bar_with_the_main_links(self):
        for path in ('/', '/csv', '/help', '/report', '/track', '/coordinator'):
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


if __name__ == '__main__':
    unittest.main()
