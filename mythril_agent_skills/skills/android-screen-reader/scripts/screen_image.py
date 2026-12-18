#!/usr/bin/env python3
"""Shrink a device screenshot before an agent reads it.

A full-resolution phone PNG is 0.5–1 MB. Every later request resends it,
so a long session of screenshots hits request-size limits long before the
token limit. Downscaling to a 1280 px long side and re-encoding as JPEG
cuts the bytes by roughly 10x and the image tokens by about half, while
keeping normal UI text legible. Crop to a region when small text matters.

Uses ImageMagick (``magick`` or ``convert``) when installed, else macOS's
built-in ``sips``. With neither, the original PNG is kept and a warning is
printed — never a hard failure.

The output reports how image pixels map back to device coordinates:
``device = offset + image * scale``.

Usage:
    screen_image.py shrink <png> [--out <jpg>] [--max-side 1280]
                    [--crop x,y,w,h] [--quality 70]
"""

from __future__ import annotations

import argparse
import platform
import shutil
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MAX_SIDE = 1280
DEFAULT_QUALITY = 70
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


@dataclass
class ShrinkResult:
    """Where the shrunk image is and how it maps to device coordinates."""

    path: Path
    width: int
    height: int
    scale: float
    offset: tuple[int, int]
    size_bytes: int
    warning: str = ""

    def describe(self) -> str:
        """One-line summary for the agent."""
        text = (
            f"image: {self.path} ({self.width}x{self.height}, "
            f"{self.size_bytes // 1024} KB); device = "
            f"({self.offset[0]},{self.offset[1]}) + image x {self.scale:g}"
        )
        if self.warning:
            text += f"\nWARNING: {self.warning}"
        return text


def png_size(data: bytes) -> tuple[int, int]:
    """Read width and height from a PNG header."""
    if len(data) < 24 or not data.startswith(PNG_SIGNATURE):
        raise ValueError("not a PNG file")
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def parse_crop(text: str) -> tuple[int, int, int, int]:
    """Parse ``x,y,w,h`` into integers; width and height must be positive."""
    parts = [p.strip() for p in text.split(",")]
    if len(parts) != 4:
        raise ValueError("crop must be x,y,w,h")
    x, y, w, h = (int(float(p)) for p in parts)
    if w <= 0 or h <= 0 or x < 0 or y < 0:
        raise ValueError("crop needs x,y >= 0 and w,h > 0")
    return x, y, w, h


def clamp_crop(
    crop: tuple[int, int, int, int], width: int, height: int
) -> tuple[int, int, int, int]:
    """Clip a crop box to the image."""
    x, y, w, h = crop
    if x >= width or y >= height:
        raise ValueError(f"crop starts outside the {width}x{height} image")
    return x, y, min(w, width - x), min(h, height - y)


def target_size(width: int, height: int, max_side: int) -> tuple[int, int]:
    """Size after fitting the long side into ``max_side`` (never upscales)."""
    long_side = max(width, height)
    if max_side <= 0 or long_side <= max_side:
        return width, height
    ratio = max_side / long_side
    return max(1, round(width * ratio)), max(1, round(height * ratio))


def find_tool() -> str | None:
    """Pick an image tool: magick, then convert (IM6), then sips on macOS."""
    if shutil.which("magick"):
        return "magick"
    if shutil.which("convert") and platform.system() != "Windows":
        return "convert"
    if platform.system() == "Darwin" and shutil.which("sips"):
        return "sips"
    return None


def shrink_command(
    tool: str,
    src: Path,
    dest: Path,
    size: tuple[int, int],
    crop: tuple[int, int, int, int] | None,
    quality: int,
) -> list[str]:
    """Build the resize (and crop) command for the chosen tool."""
    width, height = size
    if tool in {"magick", "convert"}:
        cmd = [tool, str(src)]
        if crop:
            x, y, w, h = crop
            cmd += ["-crop", f"{w}x{h}+{x}+{y}", "+repage"]
        cmd += ["-resize", f"{width}x{height}!", "-quality", str(quality),
                str(dest)]
        return cmd
    if tool == "sips":
        if crop:
            raise ValueError("cropping needs ImageMagick (brew install imagemagick)")
        return ["sips", "-z", str(height), str(width), "-s", "format", "jpeg",
                "-s", "formatOptions", str(quality), str(src), "--out", str(dest)]
    raise ValueError(f"unknown image tool: {tool}")


def shrink(
    src: Path,
    dest: Path | None = None,
    max_side: int = DEFAULT_MAX_SIDE,
    crop: tuple[int, int, int, int] | None = None,
    quality: int = DEFAULT_QUALITY,
    tool: str | None = None,
) -> ShrinkResult:
    """Downscale (and optionally crop) a PNG screenshot to a JPEG."""
    data = src.read_bytes()
    width, height = png_size(data)
    offset = (0, 0)
    box_w, box_h = width, height
    if crop:
        crop = clamp_crop(crop, width, height)
        offset = (crop[0], crop[1])
        box_w, box_h = crop[2], crop[3]
    out_w, out_h = target_size(box_w, box_h, max_side)
    scale = box_w / out_w
    tool = tool or find_tool()
    if tool is None:
        warning = ("no image tool found (install ImageMagick); "
                   "using the full-size PNG")
        if crop:
            warning += " and ignoring the crop"
        return ShrinkResult(src, width, height, 1.0, (0, 0), len(data), warning)
    dest = dest or src.with_suffix(".jpg")
    cmd = shrink_command(tool, src, dest, (out_w, out_h), crop, quality)
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not dest.exists():
        detail = (proc.stderr or proc.stdout).strip()
        return ShrinkResult(src, width, height, 1.0, (0, 0), len(data),
                            f"{tool} failed ({detail}); using the full-size PNG")
    return ShrinkResult(dest, out_w, out_h, scale, offset, dest.stat().st_size)


def image_to_device(
    x: float, y: float, scale: float, offset: tuple[int, int],
    coord_ratio: float = 1.0,
) -> tuple[int, int]:
    """Map a point on the shrunk image to device tap coordinates.

    ``coord_ratio`` converts screenshot pixels to tap units — 1 on Android
    (taps are pixels), 1/screen-scale on iOS (taps are points).
    """
    px = offset[0] + x * scale
    py = offset[1] + y * scale
    return round(px * coord_ratio), round(py * coord_ratio)


def main() -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("shrink", help="Downscale a PNG screenshot to JPEG")
    p.add_argument("src", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--max-side", type=int, default=DEFAULT_MAX_SIDE)
    p.add_argument("--crop", help="x,y,w,h in screenshot pixels")
    p.add_argument("--quality", type=int, default=DEFAULT_QUALITY)
    args = parser.parse_args()
    try:
        crop = parse_crop(args.crop) if args.crop else None
        result = shrink(args.src, args.out, args.max_side, crop, args.quality)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(result.describe())
    return 0


if __name__ == "__main__":
    sys.exit(main())
