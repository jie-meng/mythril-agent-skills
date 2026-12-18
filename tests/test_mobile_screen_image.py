"""Tests for the shared screenshot shrinker (shared/mobile/screen_image.py)."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest


def png_header(width: int, height: int) -> bytes:
    """Minimal bytes with a valid PNG signature and IHDR size."""
    return (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR"
            + struct.pack(">II", width, height) + b"\x08\x06\x00\x00\x00")


class TestPngSize:
    """Tests for screen_image.png_size."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from screen_image import png_size
        self.func = png_size

    def test_reads_header(self):
        assert self.func(png_header(1156, 2510)) == (1156, 2510)

    def test_rejects_non_png(self):
        with pytest.raises(ValueError):
            self.func(b"\xff\xd8\xff" + b"0" * 30)


class TestParseCrop:
    """Tests for screen_image.parse_crop and clamp_crop."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from screen_image import clamp_crop, parse_crop
        self.parse = parse_crop
        self.clamp = clamp_crop

    def test_parse(self):
        assert self.parse("10, 20, 300, 400") == (10, 20, 300, 400)

    @pytest.mark.parametrize("text", ["1,2,3", "0,0,0,10", "-1,0,5,5", "a,b,c,d"])
    def test_invalid(self, text):
        with pytest.raises(ValueError):
            self.parse(text)

    def test_clamp_to_image(self):
        assert self.clamp((100, 100, 5000, 5000), 1080, 2400) == (100, 100, 980, 2300)

    def test_clamp_outside(self):
        with pytest.raises(ValueError):
            self.clamp((2000, 0, 10, 10), 1080, 2400)


class TestTargetSize:
    """Tests for screen_image.target_size."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from screen_image import target_size
        self.func = target_size

    def test_fits_long_side(self):
        assert self.func(1156, 2510, 1280) == (590, 1280)

    def test_landscape(self):
        assert self.func(2400, 1080, 1200) == (1200, 540)

    def test_never_upscales(self):
        assert self.func(600, 800, 1280) == (600, 800)

    def test_zero_keeps_size(self):
        assert self.func(1156, 2510, 0) == (1156, 2510)


class TestShrinkCommand:
    """Tests for screen_image.shrink_command."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from screen_image import shrink_command
        self.func = shrink_command

    def test_magick_with_crop(self):
        cmd = self.func("magick", Path("a.png"), Path("a.jpg"), (300, 400),
                        (10, 20, 600, 800), 70)
        assert cmd == ["magick", "a.png", "-crop", "600x800+10+20", "+repage",
                       "-resize", "300x400!", "-quality", "70", "a.jpg"]

    def test_sips(self):
        cmd = self.func("sips", Path("a.png"), Path("a.jpg"), (590, 1280), None, 70)
        assert cmd[:3] == ["sips", "-z", "1280"] and cmd[3] == "590"
        assert cmd[-2:] == ["--out", "a.jpg"]

    def test_sips_cannot_crop(self):
        with pytest.raises(ValueError):
            self.func("sips", Path("a.png"), Path("a.jpg"), (1, 1), (0, 0, 1, 1), 70)


class TestShrinkWithoutTool:
    """Tests for screen_image.shrink when no image tool is available."""

    def test_falls_back_to_original(self, tmp_path, monkeypatch):
        import screen_image
        monkeypatch.setattr(screen_image, "find_tool", lambda: None)
        src = tmp_path / "s.png"
        src.write_bytes(png_header(1080, 2400))
        result = screen_image.shrink(src)
        assert result.path == src and result.scale == 1.0
        assert "no image tool" in result.warning


class TestImageToDevice:
    """Tests for screen_image.image_to_device."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from screen_image import image_to_device
        self.func = image_to_device

    def test_scale(self):
        assert self.func(100, 200, 2.0, (0, 0)) == (200, 400)

    def test_crop_offset(self):
        assert self.func(10, 10, 1.0, (500, 1000)) == (510, 1010)

    def test_ios_points(self):
        assert self.func(100, 100, 2.0, (0, 0), coord_ratio=1 / 3) == (67, 67)
