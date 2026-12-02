"""Local community incident reports, stored separately from sensor observations."""
import base64
import binascii
import csv
import io
import sqlite3
import uuid
from datetime import datetime, timezone

from floodlens.images import ImageError, clean_photo
from floodlens.live import RADIUS_KM, distance

MAX_IMAGE = 3 * 1024 * 1024
MAX_REQUEST = 4 * 1024 * 1024 + 8192
# Reports the public may see: situation reports a coordinator has not hidden.
VISIBLE = "kind='situation' AND hidden_at IS NULL"
EXPORT_FIELDS = ('id', 'created_at', 'severity', 'location', 'description',
                 'latitude', 'longitude', 'confirmed_at')


def field(data, key, maximum, required=True):
    value = data.get(key, '')
    if not isinstance(value, str) or len(value) > maximum or (required and not value.strip()):
        raise ValueError(f'{key}: กรุณากรอกข้อมูลไม่เกิน {maximum} ตัวอักษร')
    return value.strip()


def coordinates(data):
    lat, lon = data.get('latitude'), data.get('longitude')
    if (lat is None) != (lon is None):
        raise ValueError('กรุณาระบุพิกัดให้ครบ')
    if lat is not None:
        for value, limit in ((lat, 90), (lon, 180)):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not -limit <= value <= limit:
                raise ValueError('พิกัดไม่ถูกต้อง')
    return lat, lon


class Incidents:
    def __init__(self, store):
        self.store = store
        with store.connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS incidents (
                id TEXT PRIMARY KEY, created_at TEXT NOT NULL, kind TEXT NOT NULL,
                severity TEXT NOT NULL, location TEXT NOT NULL, description TEXT NOT NULL,
                latitude REAL, longitude REAL, mime TEXT NOT NULL, photo BLOB NOT NULL)''')
            db.execute('''CREATE TABLE IF NOT EXISTS incident_details (
                id TEXT PRIMARY KEY, reporter TEXT NOT NULL DEFAULT '', confirmed_at TEXT)''')
            columns = {row[1] for row in db.execute('PRAGMA table_info(incident_details)')}
            if 'hidden_at' not in columns:
                db.execute('ALTER TABLE incident_details ADD COLUMN hidden_at TEXT')

    def create(self, data, db=None):
        if db is None:
            with self.store.connect() as connection:
                return self.create(data, connection)
        if not isinstance(data, dict):
            raise ValueError('ข้อมูลต้องเป็น JSON object')
        kind, severity = field(data, 'kind', 20), field(data, 'severity', 20)
        if kind != 'situation' or severity not in ('low', 'medium', 'high'):
            raise ValueError('ประเภทหรือระดับความเร่งด่วนไม่ถูกต้อง')
        location, description = field(data, 'location', 200), field(data, 'description', 2000)
        reporter = field(data, 'reporter', 80, required=False)
        lat, lon = coordinates(data)
        encoded = data.get('photo')
        if not isinstance(encoded, str) or len(encoded) > MAX_REQUEST:
            raise ValueError('กรุณาแนบรูป JPEG หรือ PNG ขนาดไม่เกิน 3 MB')
        try:
            photo = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            raise ValueError('ข้อมูลรูปภาพไม่ถูกต้อง') from None
        if not photo or len(photo) > MAX_IMAGE:
            raise ValueError('รูปภาพต้องมีขนาดไม่เกิน 3 MB')
        try:
            # Location, camera and other metadata never reach the database.
            mime, photo = clean_photo(photo)
        except ImageError:
            raise ValueError('รองรับเฉพาะรูป JPEG หรือ PNG ที่เปิดได้') from None
        ident = uuid.uuid4().hex
        stamp = datetime.now(timezone.utc).isoformat()
        db.execute('INSERT INTO incidents VALUES (?,?,?,?,?,?,?,?,?,?)',
                   (ident, stamp, kind, severity, location, description, lat, lon, mime, photo))
        db.execute('INSERT INTO incident_details (id, reporter) VALUES (?,?)', (ident, reporter))
        return {'id': ident, 'created_at': stamp, 'status': 'recorded'}

    def latest(self):
        with self.store.connect() as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(f'''SELECT id, created_at, kind, severity, location,
                description, latitude, longitude FROM incidents LEFT JOIN incident_details USING (id)
                WHERE {VISIBLE} ORDER BY created_at DESC LIMIT 50''').fetchall()
        return {'reports': [dict(row, photo_url='/api/reports/' + row['id'] + '/photo',
                                 status='unverified') for row in rows]}

    def photo(self, ident):
        with self.store.connect() as db:
            return db.execute(f'''SELECT mime, photo FROM incidents LEFT JOIN incident_details
                USING (id) WHERE id=? AND {VISIBLE}''', (ident,)).fetchone()

    def campus(self):
        with self.store.connect() as db:
            db.row_factory = sqlite3.Row
            db.create_function('campus_distance', 2, distance)
            rows = db.execute(f'''SELECT incidents.id, created_at, severity, location,
                description, latitude, longitude, COALESCE(reporter, '') AS reporter, confirmed_at
                FROM incidents LEFT JOIN incident_details USING (id) WHERE {VISIBLE}
                AND (latitude IS NULL OR campus_distance(latitude, longitude) <= ?)
                ORDER BY created_at DESC LIMIT 50''', (RADIUS_KM,)).fetchall()
        return {'reports': [dict(row) for row in rows]}

    def confirm(self, ident):
        with self.store.connect() as db:
            cursor = db.execute('''INSERT INTO incident_details (id, confirmed_at)
                SELECT id, ? FROM incidents WHERE id=? AND kind='situation'
                ON CONFLICT(id) DO UPDATE SET confirmed_at=excluded.confirmed_at''',
                (datetime.now(timezone.utc).isoformat(), ident))
            return cursor.rowcount == 1

    def scrub_photos(self):
        """Remove metadata from photos saved before uploads were cleaned.

        Returns (cleaned, unchanged, unreadable). Unreadable photos are left as they are.
        """
        cleaned = unchanged = unreadable = 0
        with self.store.connect() as db:
            for ident, photo in db.execute('SELECT id, photo FROM incidents').fetchall():
                try:
                    mime, result = clean_photo(photo)
                except ImageError:
                    unreadable += 1
                    continue
                if result == photo:
                    unchanged += 1
                    continue
                db.execute('UPDATE incidents SET mime=?, photo=? WHERE id=?', (mime, result, ident))
                cleaned += 1
        return cleaned, unchanged, unreadable

    def review(self):
        """Every recent report, hidden ones included, for the coordinator team."""
        with self.store.connect() as db:
            db.row_factory = sqlite3.Row
            rows = db.execute('''SELECT incidents.id, created_at, severity, location, description,
                latitude, longitude, COALESCE(reporter, '') AS reporter, confirmed_at, hidden_at
                FROM incidents LEFT JOIN incident_details USING (id) WHERE kind='situation'
                ORDER BY created_at DESC LIMIT 100''').fetchall()
        return {'reports': [dict(row) for row in rows]}

    def set_hidden(self, ident, hidden):
        """Hide a report from public lists and exports, or show it again."""
        if not isinstance(ident, str) or not isinstance(hidden, bool):
            raise ValueError('กรุณาระบุเลขอ้างอิงรายงานและสถานะการซ่อน')
        with self.store.connect() as db:
            cursor = db.execute('''INSERT INTO incident_details (id, hidden_at)
                SELECT id, ? FROM incidents WHERE id=? AND kind='situation'
                ON CONFLICT(id) DO UPDATE SET hidden_at=excluded.hidden_at''',
                (datetime.now(timezone.utc).isoformat() if hidden else None, ident))
            return cursor.rowcount == 1

    def export_rows(self):
        with self.store.connect() as db:
            return db.execute(f'''SELECT {', '.join('incidents.id' if f == 'id' else f for f in EXPORT_FIELDS)}
                FROM incidents LEFT JOIN incident_details USING (id) WHERE {VISIBLE}
                ORDER BY created_at DESC''').fetchall()

    def export_csv(self):
        """UTF-8 CSV with a BOM so Excel shows Thai text; formula-like cells are neutralised."""
        def cell(value):
            if isinstance(value, str) and value[:1] in ('=', '+', '-', '@', '\t', '\r'):
                return "'" + value
            return '' if value is None else value
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator='\r\n')
        writer.writerow(EXPORT_FIELDS + ('photo_url',))
        for row in self.export_rows():
            writer.writerow([cell(v) for v in row] + ['/api/reports/' + row[0] + '/photo'])
        return '\ufeff' + buffer.getvalue()

    def export_geojson(self):
        """Reports with coordinates as a GeoJSON FeatureCollection (lon, lat order)."""
        features = []
        for row in self.export_rows():
            item = dict(zip(EXPORT_FIELDS, row))
            if item['latitude'] is None:
                continue
            lat, lon = item.pop('latitude'), item.pop('longitude')
            item['photo_url'] = '/api/reports/' + item['id'] + '/photo'
            features.append({'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [lon, lat]},
                             'properties': item})
        return {'type': 'FeatureCollection', 'features': features}
