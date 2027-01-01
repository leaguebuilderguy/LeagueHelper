#!/usr/bin/env python3
"""Draw the LeagueHelper mark using Pillow only.

The mark is an off-white L, read as the corner bracket of a HUD, framing one
diamond: the single play worth seeing. It sits on a charcoal tile so it stays
visible on light and dark taskbars. This file is the only place it is defined
in Python; ui/index.html carries the same shapes as inline SVG.
"""
from __future__ import annotations

import argparse
from pathlib import Path
from PIL import Image, ImageDraw

TILE = (23, 23, 23, 255)
MARK = (237, 237, 237, 255)
ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)

# Coordinates on a 16x16 grid, so edges land on whole pixels at 16, 32, 48 and 64.
CORNER_RADIUS = 3.5
BRACKET = (3, 3, 5, 11, 13, 13)  # left, top, arm right edge, shelf top, right, bottom
DIAMOND = ((10.5, 3), (13, 5.5), (10.5, 8), (8, 5.5))


def make_icon(size: int = 512) -> Image.Image:
    """Return the mark at one size, drawn oversized and reduced for smooth edges."""
    factor = 8
    unit = size * factor / 16
    image = Image.new("RGBA", (size * factor, size * factor), TILE[:3] + (0,))
    draw = ImageDraw.Draw(image)
    edge = size * factor - 1
    draw.rounded_rectangle((0, 0, edge, edge), radius=CORNER_RADIUS * unit, fill=TILE)
    # Pillow includes the last pixel of a shape, so pull right and bottom edges in by one.
    left, top, arm, shelf, right, bottom = (round(value * unit) for value in BRACKET)
    draw.rectangle((left, top, arm - 1, bottom - 1), fill=MARK)
    draw.rectangle((left, shelf, right - 1, bottom - 1), fill=MARK)
    draw.polygon([(x * unit, y * unit) for x, y in DIAMOND], fill=MARK)
    return image.resize((size, size), Image.Resampling.BOX)


def save_icon(path) -> None:
    """Write a Windows .ico whose sizes are each drawn, not scaled from one bitmap."""
    images = [make_icon(size) for size in ICON_SIZES]
    images[-1].save(path, format="ICO", sizes=[image.size for image in images],
                    append_images=images[:-1])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="LeagueHelper.ico")
    args = parser.parse_args()
    save_icon(args.output)
    print("Generated %s" % Path(args.output).resolve())


if __name__ == "__main__":
    main()
