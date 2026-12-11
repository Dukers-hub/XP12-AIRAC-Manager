#!/usr/bin/env python3
"""Create app_icon.ico for the Windows build. Built-in modules only (struct, zlib).

The icon is a cyan radar / compass on the app's dark navy background (#070f16).
Small sizes use BMP entries, 256 px uses a PNG entry. Both are valid inside .ico.

Usage:
    python make_icon.py            -> app_icon.ico next to this script
    python make_icon.py out.ico    -> custom output path

No third-party packages are needed. The app itself does not use this file.
"""
import math
import struct
import sys
import zlib
from pathlib import Path

NAVY = (7, 15, 22)          # #070f16, same as the app background
NAVY_GLOW = (13, 36, 49)
CYAN = (34, 211, 238)       # #22d3ee, same as the app accent
WHITE = (224, 252, 255)
SIZES = (16, 24, 32, 48, 64, 128, 256)


def blend(base, over, alpha):
    a = max(0.0, min(1.0, alpha))
    return tuple(int(round(b + (o - b) * a)) for b, o in zip(base, over))


def shade(px, py):
    """Colour of one sample point. px, py are in [-1, 1], py points up."""
    r = math.hypot(px, py)
    col = blend(NAVY, NAVY_GLOW, max(0.0, 1.0 - r) * 0.9)
    angle = math.degrees(math.atan2(py, px))

    # radar sweep: bright leading edge at east, fading trail towards north
    if r < 0.705 and -2.0 <= angle <= 55.0:
        trail = ((55.0 - angle) / 57.0) ** 1.3
        col = blend(col, CYAN, 0.06 + 0.42 * trail * (1.0 - r * 0.85))

    # compass ring, with a soft outer glow
    if 0.700 <= r <= 0.755:
        col = CYAN
    elif 0.755 < r <= 0.790:
        col = blend(col, CYAN, 0.30)
    # inner bezel
    if 0.500 <= r <= 0.515:
        col = blend(col, CYAN, 0.22)
    # crosshair
    if r < 0.70 and (abs(px) < 0.007 or abs(py) < 0.007):
        col = blend(col, CYAN, 0.32)

    # eight ticks, longer on the axes
    for step in range(8):
        theta = math.radians(step * 45)
        along = px * math.cos(theta) + py * math.sin(theta)
        across = abs(-px * math.sin(theta) + py * math.cos(theta))
        outer = 0.700 if step % 2 == 0 else 0.655
        if outer - 0.105 <= along <= outer and across < 0.016:
            col = blend(col, CYAN, 0.85)

    # north needle and south tail
    if 0.0 <= py <= 0.56 and abs(px) < 0.055 * (1.0 - py / 0.56) + 0.006:
        col = CYAN
    if -0.34 <= py < 0.0 and abs(px) < 0.030:
        col = blend(col, CYAN, 0.45)
    # hub
    if r < 0.052:
        col = WHITE
    elif r < 0.075:
        col = blend(col, CYAN, 0.60)
    return col


def render(size):
    """Render one square as top-down RGBA bytes, with supersampling."""
    ss = 3 if size <= 64 else 2
    total = ss * ss
    step = 2.0 / (size * ss)
    out = bytearray(size * size * 4)
    for y in range(size):
        for x in range(size):
            red = green = blue = 0
            for sy in range(ss):
                # flip, so +py points up (north) like the drawing code expects
                py = 1.0 - (y * ss + sy + 0.5) * step
                for sx in range(ss):
                    px = -1.0 + (x * ss + sx + 0.5) * step
                    r, g, b = shade(px, py)
                    red += r
                    green += g
                    blue += b
            i = (y * size + x) * 4
            out[i] = red // total
            out[i + 1] = green // total
            out[i + 2] = blue // total
            out[i + 3] = 255
    return bytes(out)


def png_entry(size, rgba):
    """PNG image (RGBA) for the 256 px entry."""
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        rows += rgba[y * size * 4:(y + 1) * size * 4]

    def chunk(tag, data):
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b""))


def dib_entry(size, rgba):
    """32-bit BMP entry (BITMAPINFOHEADER + BGRA rows + empty AND mask)."""
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, size * size * 4, 0, 0, 0, 0)
    rows = []
    for y in range(size - 1, -1, -1):
        row = rgba[y * size * 4:(y + 1) * size * 4]
        bgra = bytearray(size * 4)
        for x in range(size):
            r, g, b, a = row[x * 4:x * 4 + 4]
            bgra[x * 4:x * 4 + 4] = bytes((b, g, r, a))
        rows.append(bytes(bgra))
    mask_row = ((size + 31) // 32) * 4
    return header + b"".join(rows) + b"\x00" * (mask_row * size)


def build_ico(path):
    entries = []
    for size in SIZES:
        rgba = render(size)
        entries.append((size, png_entry(size, rgba) if size >= 256 else dib_entry(size, rgba)))
    header = struct.pack("<HHH", 0, 1, len(entries))
    offset = 6 + 16 * len(entries)
    directory = b""
    blobs = b""
    for size, data in entries:
        dim = 0 if size >= 256 else size
        directory += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset + len(blobs))
        blobs += data
    Path(path).write_bytes(header + directory + blobs)
    return path, len(header + directory + blobs)


def main():
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("app_icon.ico")
    path, size = build_ico(target)
    print(f"Wrote {path} ({size / 1024:.1f} KB, sizes: {', '.join(str(s) for s in SIZES)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
