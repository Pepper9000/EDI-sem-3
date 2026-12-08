"""Strict binary validation and canonicalization for user profile pictures."""

from __future__ import annotations

import base64
import binascii
import re
import struct
import zlib

MAX_PROFILE_PICTURE_BYTES = 2 * 1024 * 1024  # 2 MiB decoded binary ceiling
MAX_IMAGE_DIMENSION = 4096

_DATA_URI_RE = re.compile(
    r"^\s*data:(image/(?:png|jpeg|jpg|webp));base64,([A-Za-z0-9+/=\s]+)\s*$",
    re.IGNORECASE,
)

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_JPEG_SOF_MARKERS = frozenset({
    0xC0, 0xC1, 0xC2, 0xC3,
    0xC5, 0xC6, 0xC7,
    0xC9, 0xCA, 0xCB,
    0xCD, 0xCE, 0xCF,
})


def _validate_png(data: bytes) -> tuple[int, int]:
    """Validate PNG header, IHDR CRC, and image dimensions."""
    if len(data) < 33 or not data.startswith(_PNG_SIGNATURE):
        raise ValueError("Invalid PNG image signature.")
    ihdr_len = struct.unpack(">I", data[8:12])[0]
    ihdr_type = data[12:16]
    if ihdr_len != 13 or ihdr_type != b"IHDR":
        raise ValueError("Invalid PNG header structure.")
    expected_crc = struct.unpack(">I", data[29:33])[0]
    actual_crc = zlib.crc32(data[12:29]) & 0xFFFFFFFF
    if actual_crc != expected_crc:
        raise ValueError("Corrupt PNG image header checksum.")
    width, height, bit_depth, color_type, compression, flt, interlace = struct.unpack(
        ">IIBBBBB", data[16:29]
    )
    if width < 1 or height < 1 or width > MAX_IMAGE_DIMENSION or height > MAX_IMAGE_DIMENSION:
        raise ValueError("PNG image dimensions are out of supported range.")
    if color_type not in (0, 2, 3, 4, 6) or bit_depth not in (1, 2, 4, 8, 16):
        raise ValueError("Unsupported PNG color format.")
    if compression != 0 or flt != 0 or interlace not in (0, 1):
        raise ValueError("Unsupported PNG encoding parameters.")
    if b"IDAT" not in data[33:] and b"IEND" not in data[33:]:
        raise ValueError("Incomplete PNG image stream.")
    return width, height


def _validate_jpeg(data: bytes) -> tuple[int, int]:
    """Validate JPEG SOI/EOI markers and parse Start-Of-Frame dimensions."""
    if len(data) < 12 or data[:3] != b"\xff\xd8\xff":
        raise ValueError("Invalid JPEG image signature.")
    if b"\xff\xd9" not in data[-64:]:
        raise ValueError("Incomplete JPEG image stream.")

    pos = 2
    size = len(data)
    while pos + 1 < size:
        if data[pos] != 0xFF:
            raise ValueError("Corrupt JPEG marker alignment.")
        while pos < size and data[pos] == 0xFF:
            pos += 1
        if pos >= size:
            break
        marker = data[pos]
        pos += 1
        if marker == 0x00 or (0xD0 <= marker <= 0xD7) or marker == 0xD8 or marker == 0x01:
            continue
        if marker == 0xD9:
            break
        if pos + 2 > size:
            break
        seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
        if seg_len < 2 or pos + seg_len > size:
            raise ValueError("Corrupt JPEG segment length.")
        if marker in _JPEG_SOF_MARKERS:
            if seg_len < 8:
                raise ValueError("Corrupt JPEG frame header.")
            _precision, height, width, components = struct.unpack(">BHHB", data[pos + 2 : pos + 8])
            if width < 1 or height < 1 or width > MAX_IMAGE_DIMENSION or height > MAX_IMAGE_DIMENSION:
                raise ValueError("JPEG image dimensions are out of supported range.")
            if components not in (1, 3, 4):
                raise ValueError("Unsupported JPEG component count.")
            return width, height
        pos += seg_len

    raise ValueError("JPEG image is missing a valid frame header.")


def _validate_webp(data: bytes) -> tuple[int, int]:
    """Validate RIFF/WEBP container and VP8/VP8L/VP8X dimensions."""
    if len(data) < 28 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("Invalid WebP image signature.")
    chunk_tag = data[12:16]
    if chunk_tag == b"VP8 ":
        if len(data) < 30 or data[23:26] != b"\x9d\x01\x2a":
            raise ValueError("Invalid VP8 WebP bitstream.")
        raw_w, raw_h = struct.unpack("<HH", data[26:30])
        width = raw_w & 0x3FFF
        height = raw_h & 0x3FFF
    elif chunk_tag == b"VP8L":
        if len(data) < 25 or data[20] != 0x2F:
            raise ValueError("Invalid lossless WebP bitstream.")
        bits = struct.unpack("<I", data[21:25])[0]
        width = (bits & 0x3FFF) + 1
        height = ((bits >> 14) & 0x3FFF) + 1
    elif chunk_tag == b"VP8X":
        if len(data) < 30:
            raise ValueError("Invalid extended WebP header.")
        width = int.from_bytes(data[24:27], "little") + 1
        height = int.from_bytes(data[27:30], "little") + 1
    else:
        raise ValueError("Unsupported WebP chunk encoding.")

    if width < 1 or height < 1 or width > MAX_IMAGE_DIMENSION or height > MAX_IMAGE_DIMENSION:
        raise ValueError("WebP image dimensions are out of supported range.")
    return width, height


def validate_and_normalize_profile_picture(image_data: str) -> str:
    """Validate MIME type, size limit (<= 2 MiB), and binary image structure.

    Returns a canonical base64 data URI string safe for persistence.
    """
    match = _DATA_URI_RE.match(image_data or "")
    if not match:
        raise ValueError("Profile picture must be a valid JPEG, PNG, or WebP image.")

    declared_mime = match.group(1).lower()
    normalized_mime = "image/jpeg" if declared_mime == "image/jpg" else declared_mime
    compact_b64 = re.sub(r"\s+", "", match.group(2))

    try:
        raw_bytes = base64.b64decode(compact_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Profile picture contains malformed base64 data.") from exc

    if len(raw_bytes) < 12:
        raise ValueError("Profile picture file is empty or too small.")
    if len(raw_bytes) > MAX_PROFILE_PICTURE_BYTES:
        raise ValueError("Profile picture must be 2 MB or smaller.")

    if normalized_mime == "image/png":
        _validate_png(raw_bytes)
    elif normalized_mime == "image/jpeg":
        _validate_jpeg(raw_bytes)
    elif normalized_mime == "image/webp":
        _validate_webp(raw_bytes)
    else:
        raise ValueError("Unsupported image format. Allowed formats: JPEG, PNG, WebP.")

    canonical_b64 = base64.b64encode(raw_bytes).decode("ascii")
    return f"data:{normalized_mime};base64,{canonical_b64}"
