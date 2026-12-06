"""Draw the app icons (icon-192.png, icon-512.png) to match icon.svg, with the standard library only.

Run from the repository: `python3 scripts/icons.py`.
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

EMBER = (0xC4, 0x50, 0x1D)
WHITE = (255, 255, 255)
STATIC = Path(__file__).resolve().parent.parent / "src" / "todosmith" / "static"


def seg_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def coverage(d: float) -> float:
    """How much of a pixel a shape covers, given the pixel centre's signed distance to its edge (inside < 0)."""
    return max(0.0, min(1.0, 0.5 - d))


def draw(size: int) -> bytes:
    s = size / 64  # the SVG's units
    rows = []
    for y in range(size):
        row = bytearray([0])  # filter: none
        for x in range(size):
            px, py = (x + 0.5) / s, (y + 0.5) / s
            # full-bleed square for the maskable icon; launchers round it themselves
            r, g, b = EMBER
            ring = abs(math.hypot(px - 32, py - 32) - 20) - 1.75
            a = coverage(ring * s) * 0.35
            r, g, b = (round(c + (w - c) * a) for c, w in zip((r, g, b), WHITE, strict=True))
            check = min(seg_dist(px, py, 22.5, 32.5, 29, 39), seg_dist(px, py, 29, 39, 42, 25)) - 2.75
            a = coverage(check * s)
            r, g, b = (round(c + (w - c) * a) for c, w in zip((r, g, b), WHITE, strict=True))
            row += bytes((r, g, b))
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")


if __name__ == "__main__":
    for size in (192, 512):
        (STATIC / f"icon-{size}.png").write_bytes(draw(size))
        print(f"wrote icon-{size}.png")
