import base64
from concurrent.futures import ThreadPoolExecutor
import tempfile
import unittest
from pathlib import Path
import uuid

from floodlens.incidents import Incidents, MAX_IMAGE
from floodlens.help_requests import HelpRequests
from floodlens.store import Store, SubmissionConflict


TINY_JPEG = (
    '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAA0JCgsKCA0LCgsODg0PEyAVExISEyccHhcgLikxMC4pLSwzOko+MzZGNywtQFdBRkxOUlNSMj5aYVpQYEpRUk//2wBDAQ4ODhMREyYVFSZPNS01T09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT0//wAARCAACAAIDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDm6KKK9c8M/9k=')


class IncidentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / 'test.sqlite3')
        self.incidents = Incidents(self.store)
        # A real 2x2 baseline JPEG with no metadata, so cleaning leaves it unchanged.
        self.photo = base64.b64decode(TINY_JPEG)
        self.payload = dict(kind='situation', severity='high', location='KMITL',
                            description='Flooded road', latitude=13.73, longitude=100.78,
                            photo=base64.b64encode(self.photo).decode())

    def test_persist_and_retrieve_photo(self):
        result = self.incidents.create(self.payload)
        reopened = Incidents(self.store)
        report = reopened.latest()['reports'][0]
        self.assertEqual(result['id'], report['id'])
        self.assertEqual(report['status'], 'unverified')
        self.assertEqual(report['latitude'], 13.73)
        self.assertNotIn('photo', report)
        self.assertEqual(reopened.photo(result['id']), ('image/jpeg', self.photo))
        self.assertIsNone(reopened.photo('../unknown'))

    def test_reject_invalid_payload_without_saving(self):
        for change in ({'kind': 'invalid'}, {'severity': 'urgent'}, {'location': ' '},
                       {'description': 'x' * 2001}, {'latitude': 91}, {'longitude': None},
                       {'latitude': float('nan')}, {'latitude': True},
                       {'photo': '<svg/>'}, {'photo': base64.b64encode(b'<svg/>').decode()},
                       {'photo': base64.b64encode(b'x' * (MAX_IMAGE + 1)).decode()}):
            with self.subTest(change=list(change)):
                with self.assertRaises(ValueError):
                    self.incidents.create(dict(self.payload, **change))
        self.assertEqual(self.incidents.latest(), {'reports': []})

    def test_location_description_without_coordinates(self):
        result = self.incidents.create(dict(self.payload, latitude=None, longitude=None))
        self.assertEqual(result['status'], 'recorded')
        self.assertIsNone(self.incidents.latest()['reports'][0]['latitude'])

    def test_help_is_private_including_legacy_reports(self):
        old = self.incidents.create(self.payload)
        with self.store.connect() as db:
            db.execute("UPDATE incidents SET kind='help' WHERE id=?", (old['id'],))
        help_requests = HelpRequests(self.store)
        receipt = help_requests.create(dict(need='evacuation', people=2, landmark='Dorm gate',
                                            contact='private', details='Two students'))
        self.assertEqual(receipt['status'], 'received')
        self.assertNotIn('contact', receipt)
        self.assertEqual(self.incidents.latest(), {'reports': []})
        self.assertIsNone(self.incidents.photo(old['id']))
        self.assertIsNone(self.incidents.photo(receipt['id']))

    def test_concurrent_retries_return_one_private_request(self):
        requests = HelpRequests(self.store)
        key = str(uuid.uuid4())
        data = dict(need='evacuation', people=2, landmark='Dorm gate')
        with ThreadPoolExecutor(2) as pool:
            first, second = pool.map(
                lambda _: self.store.submit('/api/help', key, data, requests.create), range(2))
        self.assertEqual(first, second)
        self.assertEqual(len(requests.queue()['requests']), 1)
        with self.assertRaises(SubmissionConflict):
            self.store.submit('/api/help', key, dict(data, people=3), requests.create)

class IncidentHandlerTests(unittest.TestCase):
    def test_http_contract_without_socket(self):
        import io
        import json
        from email.message import Message
        from unittest.mock import patch
        import app
        with tempfile.TemporaryDirectory() as temp:
            key = 'coordinator-test-' + 'x' * 32
            with patch.dict('os.environ', {'FLOODLENS_COORDINATOR_KEY': key}), \
                    patch('sys.argv', ['app.py', '--db', str(Path(temp) / 'http.sqlite3')]), \
                    patch('app.ThreadingHTTPServer') as server, patch('app.Monitor.start'), \
                    patch('app.Monitor.stop'), patch('builtins.print'):
                app.main()
            handler_type = server.call_args.args[1]
            def request(path, payload=None, origin=None, token=None, key=None):
                handler = object.__new__(handler_type)
                handler.path = path
                handler.command = 'GET' if payload is None else 'POST'
                handler.client_address = ('127.0.0.1', 50000)
                handler.headers = Message()
                raw = json.dumps(payload).encode() if payload is not None else b''
                handler.headers['Content-Length'] = str(len(raw))
                handler.headers['Content-Type'] = 'application/json'
                handler.headers['Host'] = '127.0.0.1:8000'
                if origin:
                    handler.headers['Origin'] = origin
                if token:
                    handler.headers['Authorization'] = 'Bearer ' + token
                if key:
                    handler.headers['Idempotency-Key'] = key
                handler.rfile, handler.wfile = io.BytesIO(raw), io.BytesIO()
                statuses, headers = [], {}
                handler.send_response = statuses.append
                handler.send_header = lambda k, v: headers.update({k: v})
                handler.end_headers = lambda: None
                handler.send_error = statuses.append
                if payload is None:
                    handler.do_GET()
                else:
                    handler.do_POST()
                return statuses[0], headers, handler.wfile.getvalue()
            photo = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4XmM4AQAAygDJD/t2sAAAAABJRU5ErkJggg==')
            payload = dict(kind='situation', severity='low', location='KMITL',
                           description='Road', photo=base64.b64encode(photo).decode())
            self.assertEqual(request('/report')[0], 200)
            self.assertEqual(request('/reports.js')[0], 200)
            status, _, body = request('/api/reports', payload, 'http://127.0.0.1:8000')
            self.assertEqual(status, 201)
            ident = json.loads(body)['id']
            rows = json.loads(request('/api/reports')[2])['reports']
            self.assertEqual(rows[0]['id'], ident)
            status, headers, image = request(rows[0]['photo_url'])
            self.assertEqual(status, 200)
            self.assertEqual(headers['Content-Type'], 'image/png')
            self.assertEqual(image, photo)
            self.assertEqual(request('/api/reports', {})[0], 400)
            self.assertEqual(request('/api/reports', payload, 'http://other.example')[0], 403)
            self.assertEqual(request('/api/reports/missing/photo')[0], 404)
            campus = '/api/reports/campus'
            distant = dict(payload, location='Away from campus', latitude=18.79, longitude=98.98)
            self.assertEqual(request('/api/reports', distant)[0], 201)
            public_row, = json.loads(request(campus)[2])['reports']
            self.assertEqual(public_row['id'], ident)
            self.assertIsNone(public_row['confirmed_at'])
            confirmation = '/api/reports/confirm'
            self.assertEqual(request(confirmation, {'id': ident})[0], 401)
            self.assertEqual(request(confirmation, {'id': ident}, token=key)[0], 200)
            self.assertIsNotNone(json.loads(request(campus)[2])['reports'][0]['confirmed_at'])
            self.assertEqual(request('/help')[0], 200)
            self.assertEqual(request('/track')[0], 200)
            self.assertEqual(request('/coordinator')[0], 200)
            help_payload = dict(need='evacuation', people=2, landmark='Dorm gate',
                                contact='private-contact', details='Two students')
            attempt = str(uuid.uuid4())
            status, _, body = request('/api/help', help_payload, key=attempt)
            self.assertEqual(status, 201)
            self.assertEqual(request('/api/help', help_payload, key=attempt)[2], body)
            tracking = json.loads(body)['id']
            queue, track = '/api/help/queue', '/api/help/status'
            self.assertEqual(request(track)[0], 404)
            self.assertEqual(request(queue, token=tracking)[0], 401)
            self.assertEqual(request(queue, dict(id=tracking, action='accept'))[0], 401)
            self.assertEqual(json.loads(request(track, token=tracking)[2])['status'], 'received')
            self.assertEqual(json.loads(request(queue, token=key)[2])['requests'][0]['contact'],
                             'private-contact')
            action = dict(id=tracking, action='accept', assignee='Volunteer')
            self.assertEqual(request(queue, action, token=key)[0], 200)
            self.assertEqual(request(queue, action, token=key)[0], 409)
            after = json.loads(request(track, token=tracking)[2])
            self.assertEqual(set(after), {'status', 'created_at', 'accepted_at', 'closed_at'})
            self.assertEqual(after['status'], 'accepted')
            self.assertIsNotNone(after['accepted_at'])
            self.assertEqual(request(queue, dict(action, action='assign', assignee='Team B'), token=key)[0], 200)
            self.assertEqual(request(queue, dict(id=tracking, action='close', outcome='Resolved'), token=key)[0], 200)
            self.assertEqual(json.loads(request(track, token=tracking)[2])['status'], 'closed')
            self.assertEqual(request(queue, dict(action, action='assign'), token=key)[0], 409)
            self.assertNotIn(b'private-contact', request('/api/reports')[2])
