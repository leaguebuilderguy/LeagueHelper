#!/usr/bin/env python3
"""Generate branded Inno Setup wizard bitmaps from the shared LeagueHelper icon.

Setup stretches a bitmap that does not match its image area, which makes text
look pixelated. So every Windows scaling size gets its own bitmap, drawn at that
size, and Setup picks the matching one.
"""
from __future__ import annotations

import argparse
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

from generate_icon import make_icon

BACKGROUND = (23, 23, 23)
TITLE = (237, 237, 237)
CAPTION = (168, 168, 168)

# Image areas at 100, 125, 150, 175, 200, 225 and 250% scaling, from the Inno
# Setup 6.6+ help pages for WizardImageFile and WizardSmallImageFile.
WIZARD_SIZES = ((202, 386), (269, 515), (336, 643), (403, 772), (430, 824), (498, 953), (551, 1055))
SMALL_SIZES = (58, 77, 97, 116, 124, 143, 159)

# Inter, reduced to ASCII. Build-time only: the app does not ship these files.
FONTS = Path(__file__).resolve().parent.parent / "packaging" / "fonts"
TITLE_FONT = FONTS / "InterDisplay-SemiBold-ascii.otf"
CAPTION_FONT = FONTS / "Inter-Regular-ascii.otf"


def make_wizard_image(width: int = 202, height: int = 386) -> Image.Image:
    """The left-side artwork at one size: the mark, the name, nothing else."""
    image = Image.new("RGB", (width, height), BACKGROUND)
    scale = width / 202
    emblem = make_icon(round(136 * scale))
    image.paste(emblem, ((width - emblem.width) // 2, round(92 * scale)), emblem)
    draw = ImageDraw.Draw(image)
    for label, baseline, path, size, color in (
        ("LeagueHelper", 252, TITLE_FONT, 24, TITLE),
        ("Live game coach", 277, CAPTION_FONT, 14, CAPTION),
    ):
        font = ImageFont.truetype(str(path), size=round(size * scale))
        draw.text((width / 2, round(baseline * scale)), label, font=font, fill=color, anchor="ms")
    return image


def make_wizard_small_image(size: int = 58) -> Image.Image:
    """The square header image at one size, on the wizard's white header."""
    image = Image.new("RGB", (size, size), (255, 255, 255))
    margin = round(size * 3 / 58)
    emblem = make_icon(size - 2 * margin)
    image.paste(emblem, (margin, margin), emblem)
    return image


def save_artwork(folder: Path) -> None:
    """Write Wizard-Large-*.bmp and Wizard-Small-*.bmp; LeagueHelper.iss matches both names."""
    folder.mkdir(parents=True, exist_ok=True)
    for width, height in WIZARD_SIZES:
        make_wizard_image(width, height).save(folder / f"Wizard-Large-{width}.bmp", format="BMP")
    for size in SMALL_SIZES:
        make_wizard_small_image(size).save(folder / f"Wizard-Small-{size}.bmp", format="BMP")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    save_artwork(Path(args.output_dir))
    print(f"Generated installer artwork in {args.output_dir}")


if __name__ == "__main__":
    main()
