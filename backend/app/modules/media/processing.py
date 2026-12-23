"""Validate an uploaded picture and re-encode it.

The original bytes are never stored or served: re-encoding drops EXIF (including GPS),
trailing payloads and polyglot tricks. Output is JPEG, which WhatsApp accepts.
"""

import hashlib
import io
from dataclasses import dataclass
from pathlib import PurePosixPath

from PIL import Image, ImageOps

from app.core.errors import Invalid

DISPLAY_EDGE = 2048
THUMBNAIL_EDGE = 400
_EXTENSIONS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}
_UNREADABLE = (
    OSError,
    SyntaxError,
    ValueError,
    Image.DecompressionBombError,
    Image.DecompressionBombWarning,
)


@dataclass(frozen=True)
class ProcessedImage:
    display: bytes
    thumbnail: bytes
    width: int
    height: int
    sha256: str


def detect_format(data: bytes) -> str | None:
    """Identify by file signature, not by name or declared content type."""
    if data.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    return None


def _jpeg(image: Image.Image, edge: int, quality: int) -> tuple[bytes, tuple[int, int]]:
    copy = image.copy()
    copy.thumbnail((edge, edge))
    out = io.BytesIO()
    copy.save(out, "JPEG", quality=quality, optimize=True)
    return out.getvalue(), copy.size


def _decode(data: bytes, filename: str, max_pixels: int) -> Image.Image:
    """Validate and decode to an upright RGB image on a white background."""
    declared = _EXTENSIONS.get(PurePosixPath(filename).suffix.lower())
    if declared is None:
        raise Invalid("Only .jpg, .jpeg, .png and .webp files are accepted")
    if detect_format(data) != declared:
        raise Invalid("The file content does not match its extension")
    try:
        with Image.open(io.BytesIO(data), formats=[declared]) as source:
            # Checked from the header, before pixels are decoded into memory.
            if source.width * source.height > max_pixels:
                raise Invalid("The image has too many pixels")
            source.load()
            rgba = ImageOps.exif_transpose(source).convert("RGBA")
    except _UNREADABLE as exc:
        raise Invalid("The image is damaged or cannot be read") from exc
    flat = Image.new("RGB", rgba.size, (255, 255, 255))
    flat.paste(rgba, mask=rgba.getchannel("A"))
    return flat


def reencode(data: bytes, filename: str, max_pixels: int, edge: int) -> bytes:
    return _jpeg(_decode(data, filename, max_pixels), edge, 90)[0]


def process_image(data: bytes, filename: str, max_pixels: int) -> ProcessedImage:
    flat = _decode(data, filename, max_pixels)
    display, (width, height) = _jpeg(flat, DISPLAY_EDGE, 85)
    thumbnail, _ = _jpeg(flat, THUMBNAIL_EDGE, 80)
    return ProcessedImage(display, thumbnail, width, height, hashlib.sha256(display).hexdigest())
