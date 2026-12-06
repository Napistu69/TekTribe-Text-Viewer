"""Export assets/icon.png (256 px), more PNG sizes and assets/icon.ico from the hand-written assets/icon.svg.

Run once after editing the SVG; the outputs are committed. Developer tool only: needs `pip install cairosvg pillow`
(neither is needed to run or build the app itself).
"""
import io
import os
import struct

import cairosvg
from PIL import Image

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(HERE, "assets")
SIZES = (16, 24, 32, 48, 64, 128, 256, 512)


def render(size: int) -> Image.Image:
    png = cairosvg.svg2png(url=os.path.join(ASSETS, "icon.svg"), output_width=size, output_height=size)
    return Image.open(io.BytesIO(png)).convert("RGBA")


def write_ico(path: str, images: list) -> None:
    """Pack PNG frames (each rendered from the vector at its own size, so small ones stay crisp) into one .ico."""
    blobs = []
    for im in images:
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        blobs.append((im.width, im.height, buf.getvalue()))
    head = struct.pack("<HHH", 0, 1, len(blobs))
    offset = 6 + 16 * len(blobs)
    entries, data = b"", b""
    for w, h, blob in blobs:
        entries += struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, 1, 32, len(blob), offset + len(data))
        data += blob
    with open(path, "wb") as fh:
        fh.write(head + entries + data)


def main() -> None:
    os.makedirs(os.path.join(ASSETS, "png"), exist_ok=True)
    frames = {s: render(s) for s in SIZES}
    for s, im in frames.items():
        im.save(os.path.join(ASSETS, "png", f"icon-{s}.png"))
    frames[256].save(os.path.join(ASSETS, "icon.png"))
    write_ico(os.path.join(ASSETS, "icon.ico"), [frames[s] for s in SIZES if s <= 256])
    print("icons written")


if __name__ == "__main__":
    main()
