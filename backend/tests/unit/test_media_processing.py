import io

import pytest
from PIL import Image

from app.core.errors import Invalid
from app.modules.media.processing import detect_format, process_image
from tests.integration.listing_helpers import picture

MAX = 1_000_000


@pytest.mark.parametrize(("fmt", "name"), [("JPEG", "a.JPG"), ("PNG", "a.png"), ("WEBP", "a.webp")])
def test_accepted_formats_become_jpeg(fmt: str, name: str) -> None:
    result = process_image(picture(fmt), name, MAX)
    assert detect_format(result.display) == detect_format(result.thumbnail) == "JPEG"
    assert (result.width, result.height) == (64, 48)


@pytest.mark.parametrize(
    ("data", "name"),
    [
        (picture(), "a.gif"),
        (picture(), "noextension"),
        (picture(), "a.png"),  # extension disagrees with content
        (b"<svg onload=alert(1)>", "a.jpg"),
        (b"\xff\xd8\xff" + b"garbage" * 20, "a.jpg"),  # right signature, not an image
        (picture("PNG")[:40], "a.png"),
        (b"", "a.jpg"),
    ],
)
def test_bad_files_are_refused(data: bytes, name: str) -> None:
    with pytest.raises(Invalid):
        process_image(data, name, MAX)


def test_too_many_pixels() -> None:
    with pytest.raises(Invalid, match="pixels"):
        process_image(picture(size=(200, 200)), "a.jpg", 10_000)


def test_metadata_and_trailing_payload_are_dropped_and_rotation_applied() -> None:
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 degrees
    exif[0x010E] = "home address here"
    data = picture(exif=exif.tobytes()) + b"<?php evil() ?>"
    result = process_image(data, "a.jpg", MAX)
    assert (result.width, result.height) == (48, 64)
    assert b"home address" not in result.display and b"evil" not in result.display
    with Image.open(io.BytesIO(result.display)) as image:
        assert not image.getexif()


def test_large_images_are_scaled_down() -> None:
    result = process_image(picture(size=(3000, 1500)), "a.jpg", 10_000_000)
    assert (result.width, result.height) == (2048, 1024)
    with Image.open(io.BytesIO(result.thumbnail)) as thumbnail:
        assert thumbnail.size == (400, 200)
