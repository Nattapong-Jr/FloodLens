"""Remove metadata (EXIF, GPS, XMP, comments, text chunks) from uploaded photos.

Only the pixels and what is needed to show them correctly are kept: JPEG
quantisation/Huffman tables, the JFIF header, ICC colour profiles, the Adobe
colour-transform marker and the EXIF Orientation value (so phone photos are
not shown sideways). Anything that cannot be parsed is rejected, because we
cannot promise its metadata was removed.
"""
import struct

JPEG_SOI, JPEG_EOI, JPEG_SOS = 0xD8, 0xD9, 0xDA
PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
# Ancillary PNG chunks that carry text, camera or time metadata.
PNG_METADATA = {b'eXIf', b'tEXt', b'zTXt', b'iTXt', b'tIME'}


class ImageError(ValueError):
    pass


def _orientation(exif):
    """Read IFD0 Orientation (1-8) from an APP1 'Exif\\0\\0' payload, else None."""
    tiff = exif[6:]
    if len(tiff) < 8 or tiff[:2] not in (b'II', b'MM'):
        return None
    order = '<' if tiff[:2] == b'II' else '>'
    try:
        offset = struct.unpack(order + 'I', tiff[4:8])[0]
        count = struct.unpack(order + 'H', tiff[offset:offset + 2])[0]
        for i in range(min(count, 512)):
            entry = tiff[offset + 2 + 12 * i: offset + 14 + 12 * i]
            tag, kind, number = struct.unpack(order + 'HHI', entry[:8])
            if tag == 0x0112 and kind == 3 and number == 1:
                value = struct.unpack(order + 'H', entry[8:10])[0]
                return value if 1 <= value <= 8 else None
    except struct.error:
        return None
    return None


def _orientation_segment(value):
    """A minimal APP1 EXIF block holding only the Orientation tag."""
    tiff = b'II*\x00' + struct.pack('<I', 8) + struct.pack('<H', 1)
    tiff += struct.pack('<HHIHH', 0x0112, 3, 1, value, 0) + struct.pack('<I', 0)
    payload = b'Exif\x00\x00' + tiff
    return b'\xff\xe1' + struct.pack('>H', len(payload) + 2) + payload


def clean_jpeg(data):
    if not data.startswith(b'\xff\xd8'):
        raise ImageError('not a JPEG')
    out, pos, orientation = [b'\xff\xd8'], 2, None
    while True:
        # Skip fill bytes between segments.
        while pos < len(data) and data[pos] == 0xFF and pos + 1 < len(data) and data[pos + 1] == 0xFF:
            pos += 1
        if pos + 4 > len(data) or data[pos] != 0xFF:
            raise ImageError('broken JPEG segment')
        marker = data[pos + 1]
        if marker == JPEG_EOI or 0xD0 <= marker <= 0xD7 or marker == 0x01:
            raise ImageError('JPEG has no image data')
        length = struct.unpack('>H', data[pos + 2:pos + 4])[0]
        if length < 2 or pos + 2 + length > len(data):
            raise ImageError('broken JPEG segment length')
        segment = data[pos:pos + 2 + length]
        payload = segment[4:]
        if marker == JPEG_SOS:
            break
        if marker == 0xE1:
            if payload.startswith(b'Exif\x00\x00') and orientation is None:
                orientation = _orientation(payload)
        elif marker == 0xE2:
            if payload.startswith(b'ICC_PROFILE\x00'):
                out.append(segment)
        elif marker in (0xE0, 0xEE) or not (0xE0 <= marker <= 0xEF or marker == 0xFE):
            out.append(segment)  # JFIF, Adobe, and all non-APP, non-comment segments
        pos += 2 + length
    if orientation and orientation != 1:
        out.insert(1 if len(out) == 1 or not out[1].startswith(b'\xff\xe0') else 2,
                   _orientation_segment(orientation))
    # Copy scans through the first real EOI; data after it (appended preview or
    # depth images, which carry their own EXIF) is dropped.
    scan = pos
    while True:
        index = data.find(b'\xff', scan)
        if index < 0 or index + 1 >= len(data):
            raise ImageError('JPEG has no end marker')
        follow = data[index + 1]
        if follow == JPEG_EOI:
            out.append(data[pos:index + 2])
            return b''.join(out)
        if follow in (0x00, 0xFF) or 0xD0 <= follow <= 0xD7:
            scan = index + 1
            continue
        # A marker between progressive scans (DHT, SOS, DQT, DRI...) has a length.
        if index + 4 > len(data):
            raise ImageError('broken JPEG segment')
        length = struct.unpack('>H', data[index + 2:index + 4])[0]
        if 0xE0 <= follow <= 0xEF or follow == 0xFE:
            out.append(data[pos:index])  # drop metadata found between scans
            pos = index + 2 + length
        scan = index + 2 + length


def clean_png(data):
    if not data.startswith(PNG_SIGNATURE):
        raise ImageError('not a PNG')
    out, pos = [PNG_SIGNATURE], len(PNG_SIGNATURE)
    while pos + 12 <= len(data):
        length = struct.unpack('>I', data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        end = pos + 12 + length
        if end > len(data):
            raise ImageError('broken PNG chunk')
        if kind not in PNG_METADATA:
            out.append(data[pos:end])
        pos = end
        if kind == b'IEND':
            return b''.join(out)
    raise ImageError('PNG has no end chunk')


def clean_photo(data):
    """Return (mime, cleaned bytes) or raise ImageError."""
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg', clean_jpeg(data)
    if data.startswith(PNG_SIGNATURE):
        return 'image/png', clean_png(data)
    raise ImageError('unsupported image type')
