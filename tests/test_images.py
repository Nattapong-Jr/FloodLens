import base64
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from floodlens.images import ImageError, clean_jpeg, clean_photo, clean_png
from floodlens.incidents import Incidents
from floodlens.store import Store
from tests.test_incidents import TINY_JPEG

JPEG = base64.b64decode(TINY_JPEG)
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4XmM4AQAAygDJD/t2sAAAAABJRU5ErkJggg==')


def segment(marker, payload):
    return b'\xff' + bytes([marker]) + struct.pack('>H', len(payload) + 2) + payload


def exif(orientation=6, make=b'SecretCam\x00'):
    """Little-endian EXIF with Make, Orientation and a GPS IFD holding a latitude ref."""
    entries = 3
    ifd0 = 8
    make_at = ifd0 + 2 + 12 * entries + 4
    gps_at = make_at + len(make)
    tiff = b'II*\x00' + struct.pack('<I', ifd0) + struct.pack('<H', entries)
    tiff += struct.pack('<HHII', 0x010F, 2, len(make), make_at)
    tiff += struct.pack('<HHIHH', 0x0112, 3, 1, orientation, 0)
    tiff += struct.pack('<HHII', 0x8825, 4, 1, gps_at)
    tiff += struct.pack('<I', 0) + make
    tiff += struct.pack('<H', 1) + struct.pack('<HHI4s', 1, 2, 2, b'N\x00\x00\x00') + struct.pack('<I', 0)
    return b'Exif\x00\x00' + tiff


def with_metadata(jpeg, orientation=6):
    app0 = jpeg[2:2 + 2 + struct.unpack('>H', jpeg[4:6])[0]]
    rest = jpeg[2 + len(app0):]
    return (b'\xff\xd8' + app0 + segment(0xE1, exif(orientation))
            + segment(0xE1, b'http://ns.adobe.com/xap/1.0/\x00<x>GPS 13.72</x>')
            + segment(0xED, b'Photoshop 3.0\x00IPTC city')
            + segment(0xFE, b'my home address')
            + segment(0xE2, b'MPF\x00secondary image index')
            + segment(0xE2, b'ICC_PROFILE\x00\x01\x01profile')
            + rest + b'\xff\xd8' + segment(0xE1, exif()) + b'\xff\xd9')


def png_chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))


class CleanTests(unittest.TestCase):
    def test_jpeg_metadata_is_removed_but_orientation_and_colour_profile_stay(self):
        cleaned = clean_jpeg(with_metadata(JPEG))
        for secret in (b'SecretCam', b'GPS 13.72', b'IPTC city', b'my home address', b'MPF\x00'):
            self.assertNotIn(secret, cleaned)
        self.assertIn(b'ICC_PROFILE\x00', cleaned)
        self.assertEqual(cleaned.count(b'Exif\x00\x00'), 1)
        self.assertIn(struct.pack('<HHIHH', 0x0112, 3, 1, 6, 0), cleaned)
        self.assertTrue(cleaned.endswith(b'\xff\xd9'))
        # Everything from the image data on is copied unchanged, without the appended image.
        self.assertTrue(cleaned.endswith(JPEG[JPEG.index(b'\xff\xda'):]))

    def test_upright_photo_gets_no_exif_at_all(self):
        self.assertNotIn(b'Exif', clean_jpeg(with_metadata(JPEG, orientation=1)))

    def test_clean_jpeg_without_metadata_is_unchanged(self):
        self.assertEqual(clean_jpeg(JPEG), JPEG)

    def test_png_text_and_exif_chunks_are_removed(self):
        iend = PNG.index(b'IEND') - 4
        dirty = (PNG[:iend] + png_chunk(b'tEXt', b'Comment\x00home') + png_chunk(b'eXIf', exif()[6:])
                 + png_chunk(b'iTXt', b'XML\x00\x00\x00\x00\x00GPS') + png_chunk(b'tIME', b'\x07\xea\x0c\x02\x00\x00\x00')
                 + PNG[iend:] + b'trailing')
        self.assertEqual(clean_png(dirty), PNG)

    def test_unreadable_images_are_rejected(self):
        for data in (b'\xff\xd8\xfffixture\xff\xd9', b'\xff\xd8\xff\xd9', JPEG[:-2], JPEG[:40],
                     PNG[:-12], PNG[:20], b'GIF89a', b'<svg/>'):
            with self.subTest(data=data[:12]):
                with self.assertRaises(ImageError):
                    clean_photo(data)

    def test_detects_type(self):
        self.assertEqual(clean_photo(JPEG)[0], 'image/jpeg')
        self.assertEqual(clean_photo(PNG)[0], 'image/png')


class StoredPhotoTests(unittest.TestCase):
    def test_new_reports_are_saved_without_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            incidents = Incidents(Store(Path(temp) / 'x.sqlite3'))
            receipt = incidents.create(dict(kind='situation', severity='low', location='KMITL',
                                            description='Road', photo=base64.b64encode(with_metadata(JPEG)).decode()))
            mime, photo = incidents.photo(receipt['id'])
            self.assertEqual(mime, 'image/jpeg')
            self.assertNotIn(b'SecretCam', photo)

    def test_scrub_cleans_photos_saved_before_cleaning_existed(self):
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp) / 'x.sqlite3')
            incidents = Incidents(store)
            with store.connect() as db:
                for ident, photo in (('a', with_metadata(JPEG)), ('b', JPEG), ('c', b'\xff\xd8\xffold\xff\xd9')):
                    db.execute("INSERT INTO incidents VALUES (?,'2026-01-01T00:00:00+00:00','situation','low','x','y',NULL,NULL,'image/jpeg',?)",
                               (ident, photo))
            self.assertEqual(incidents.scrub_photos(), (1, 1, 1))
            self.assertNotIn(b'SecretCam', incidents.photo('a')[1])
            self.assertEqual(incidents.photo('c')[1], b'\xff\xd8\xffold\xff\xd9')
            self.assertEqual(incidents.scrub_photos(), (0, 2, 1))


if __name__ == '__main__':
    unittest.main()
