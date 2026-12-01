"""
Generate assets/orb.ico and assets/orb.png from the orb drawing in voice_orb/ui/orb.py.

    python scripts\\make_icon.py

An .ico file is just a small header plus several PNG images at different
sizes, so Windows can pick the sharpest one for the taskbar, desktop, etc.
"""

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # so "import voice_orb" works when run as a script

from PySide6.QtCore import QBuffer, QByteArray, QIODevice  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from voice_orb.ui.orb import render_orb_image  # noqa: E402

SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]
OUT_DIR = ROOT / "assets"


def png_bytes(image):
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data)


def write_ico(path, images):
    """images: list of (size, png_bytes)."""
    header = struct.pack("<HHH", 0, 1, len(images))  # reserved, type 1 = icon, count
    offset = 6 + 16 * len(images)                    # image data starts after the directory
    directory, blobs = b"", b""
    for size, png in images:
        dim = 0 if size >= 256 else size  # 0 means 256 in the ICO format
        directory += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset + len(blobs))
        blobs += png
    path.write_bytes(header + directory + blobs)


if __name__ == "__main__":
    app = QGuiApplication(sys.argv)  # Qt needs this before drawing
    OUT_DIR.mkdir(exist_ok=True)
    write_ico(OUT_DIR / "orb.ico", [(s, png_bytes(render_orb_image(s))) for s in SIZES])
    render_orb_image(512).save(str(OUT_DIR / "orb.png"))
    print(f"Wrote {OUT_DIR / 'orb.ico'} ({len(SIZES)} sizes) and orb.png")
