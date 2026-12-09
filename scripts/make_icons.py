"""Draw life's icons (app icon, maskable icon, Apple touch icon, favicons, push badge).

Pure Python (zlib only), so it needs nothing installed. Run from the repo root:

    python scripts/make_icons.py

The mark is a white four-point sparkle (and a small one) on the frost blue, with the peach and
mint glow of the app's colour field. Shapes are drawn with exact inside tests and supersampled
at their edges, so every size is drawn on its own instead of scaled down.
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "src" / "life" / "web" / "static" / "icons"

TOP = (0x8a, 0xa4, 0xff)       # gradient, top left
BOTTOM = (0x2c, 0x4a, 0xc0)    # gradient, bottom right
PEACH = (0xff, 0xc9, 0xb0)
MINT = (0x9f, 0xe3, 0xcf)
CORNER = 0.225                 # corner radius of the rounded icon, a share of its side

# Sparkles: (centre x, centre y, radius), in shares of the side.
MARK = [(0.50, 0.535, 0.300), (0.735, 0.275, 0.092)]
BADGE_MARK = [(0.46, 0.56, 0.400), (0.80, 0.20, 0.135)]


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def mix(c1, c2, t: float):
    return tuple(lerp(x, y, t) for x, y in zip(c1, c2))


def in_sparkle(x: float, y: float, marks) -> bool:
    for cx, cy, r in marks:
        dx, dy = abs(x - cx), abs(y - cy)
        if dx <= r and dy <= r and math.sqrt(dx) + math.sqrt(dy) <= math.sqrt(r):
            return True
    return False


def in_rounded(x: float, y: float, radius: float) -> bool:
    if not (0 <= x <= 1 and 0 <= y <= 1):
        return False
    if radius <= 0:
        return True
    cx = min(max(x, radius), 1 - radius)
    cy = min(max(y, radius), 1 - radius)
    return (x - cx) ** 2 + (y - cy) ** 2 <= radius * radius


def coverage(px: int, py: int, size: int, test) -> float:
    """Share of the pixel inside `test`, supersampled only where the pixel crosses an edge."""
    corners = [test((px + ox) / size, (py + oy) / size) for ox in (0.02, 0.98) for oy in (0.02, 0.98)]
    centre = test((px + 0.5) / size, (py + 0.5) / size)
    if all(c == centre for c in corners):
        return 1.0 if centre else 0.0
    n = 5
    hits = sum(test((px + (i + 0.5) / n) / size, (py + (j + 0.5) / n) / size) for i in range(n) for j in range(n))
    return hits / (n * n)


def background(u: float, v: float):
    t = min(max(u * 0.38 + v * 0.62, 0.0), 1.0)
    c = mix(TOP, BOTTOM, t)
    for (bx, by, br, col, strength) in ((0.12, 0.02, 0.62, PEACH, 0.62), (0.95, 1.02, 0.58, MINT, 0.42)):
        d = math.hypot(u - bx, v - by) / br
        if d < 1:
            c = mix(c, col, strength * (1 - d) ** 2)
    sheen = max(0.0, 0.5 - v) / 0.5  # a soft glass light on the top half
    return mix(c, (255, 255, 255), 0.16 * sheen * sheen)


def glyph_colour(u: float, v: float):
    return mix((255, 255, 255), (0xe6, 0xec, 0xff), min(max((v - 0.3) / 0.5, 0.0), 1.0))


def draw(size: int, corner: float, marks, scale: float = 1.0):
    """RGBA rows of the icon. `scale` shrinks the mark about the centre (for maskable icons)."""
    scaled = [(0.5 + (cx - 0.5) * scale, 0.5 + (cy - 0.5) * scale, r * scale) for cx, cy, r in marks]
    shadow = [(cx, cy + 0.018, r) for cx, cy, r in scaled]
    rows = []
    for py in range(size):
        row = bytearray()
        for px in range(size):
            u, v = (px + 0.5) / size, (py + 0.5) / size
            a_shape = coverage(px, py, size, lambda x, y: in_rounded(x, y, corner))
            if a_shape == 0:
                row += b"\0\0\0\0"
                continue
            c = background(u, v)
            a_shadow = coverage(px, py, size, lambda x, y: in_sparkle(x, y, shadow))
            if a_shadow:
                c = mix(c, (0x1a, 0x2c, 0x80), 0.28 * a_shadow)
            a_mark = coverage(px, py, size, lambda x, y: in_sparkle(x, y, scaled))
            if a_mark:
                c = mix(c, glyph_colour(u, v), a_mark)
            row += bytes((round(c[0]), round(c[1]), round(c[2]), round(255 * a_shape)))
        rows.append(bytes(row))
    return rows


def draw_badge(size: int, marks):
    """White mark on transparent: Android draws the small notification icon from its alpha."""
    rows = []
    for py in range(size):
        row = bytearray()
        for px in range(size):
            a = coverage(px, py, size, lambda x, y: in_sparkle(x, y, marks))
            row += bytes((255, 255, 255, round(255 * a)))
        rows.append(bytes(row))
    return rows


def png(rows) -> bytes:
    height, width = len(rows), len(rows[0]) // 4

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    raw = b"".join(b"\0" + r for r in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def ico(images: list[tuple[int, bytes]]) -> bytes:
    """An .ico holding PNG images (fine for every browser since Windows Vista)."""
    head = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for size, data in images:
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
        blobs += data
    return head + entries + blobs


def sparkle_path(cx: float, cy: float, r: float) -> str:
    return (f"M{cx:.2f} {cy - r:.2f}Q{cx:.2f} {cy:.2f} {cx + r:.2f} {cy:.2f}Q{cx:.2f} {cy:.2f} {cx:.2f} {cy + r:.2f}"
            f"Q{cx:.2f} {cy:.2f} {cx - r:.2f} {cy:.2f}Q{cx:.2f} {cy:.2f} {cx:.2f} {cy - r:.2f}Z")


def svg() -> str:
    s = 64
    hexc = "#{:02x}{:02x}{:02x}".format
    paths = "".join(f'<path d="{sparkle_path(cx * s, cy * s, r * s)}" fill="#fff"/>' for cx, cy, r in MARK)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {s} {s}">'
            '<defs>'
            f'<linearGradient id="g" x1="0.3" y1="0" x2="0.7" y2="1"><stop offset="0" stop-color="{hexc(*TOP)}"/>'
            f'<stop offset="1" stop-color="{hexc(*BOTTOM)}"/></linearGradient>'
            f'<radialGradient id="p" cx="0.12" cy="0.02" r="0.62"><stop offset="0" stop-color="{hexc(*PEACH)}" stop-opacity=".62"/>'
            f'<stop offset="1" stop-color="{hexc(*PEACH)}" stop-opacity="0"/></radialGradient>'
            f'<radialGradient id="m" cx="0.95" cy="1.02" r="0.58"><stop offset="0" stop-color="{hexc(*MINT)}" stop-opacity=".42"/>'
            f'<stop offset="1" stop-color="{hexc(*MINT)}" stop-opacity="0"/></radialGradient>'
            '</defs>'
            f'<rect width="{s}" height="{s}" rx="{CORNER * s:.1f}" fill="url(#g)"/>'
            f'<rect width="{s}" height="{s}" rx="{CORNER * s:.1f}" fill="url(#p)"/>'
            f'<rect width="{s}" height="{s}" rx="{CORNER * s:.1f}" fill="url(#m)"/>'
            f'{paths}</svg>\n')


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    files = {
        "icon-192.png": png(draw(192, CORNER, MARK)),
        "icon-512.png": png(draw(512, CORNER, MARK)),
        "maskable-192.png": png(draw(192, 0, MARK, scale=0.82)),
        "maskable-512.png": png(draw(512, 0, MARK, scale=0.82)),
        "apple-touch-icon.png": png(draw(180, 0, MARK, scale=0.9)),
        "favicon-32.png": png(draw(32, CORNER, MARK)),
        "badge-96.png": png(draw_badge(96, BADGE_MARK)),
    }
    files["favicon.ico"] = ico([(n, png(draw(n, CORNER, MARK))) for n in (16, 32, 48)])
    for name, data in files.items():
        (OUT / name).write_bytes(data)
        print(f"{name}: {len(data):,} bytes")
    (OUT / "favicon.svg").write_text(svg(), encoding="utf-8")
    print("favicon.svg")


if __name__ == "__main__":
    main()
