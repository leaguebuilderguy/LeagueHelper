#!/usr/bin/env python3
"""Generate branded Inno Setup wizard bitmaps from the shared LeagueHelper icon."""
from __future__ import annotations

import argparse
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

from generate_icon import make_icon

BACKGROUND = (23, 23, 23)
TITLE = (237, 237, 237)
CAPTION = (140, 140, 140)


def load_font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    candidates = (
        [r"C:\Windows\Fonts\seguisb.ttf", r"C:\Windows\Fonts\arialbd.ttf"]
        if bold else
        [r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf"]
    )
    for path in candidates:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            pass
    return ImageFont.load_default()


def make_wizard_image() -> Image.Image:
    """Inno Setup's 164x314 left-side artwork: the mark, the name, nothing else."""
    width, height = 164, 314
    image = Image.new("RGB", (width, height), BACKGROUND)
    emblem = make_icon(112)
    image.paste(emblem, ((width - emblem.width) // 2, 74), emblem)
    draw = ImageDraw.Draw(image)
    for label, y, font, color in (
        ("LeagueHelper", 186, load_font(17, bold=True), TITLE),
        ("Live game coach", 212, load_font(12), CAPTION),
    ):
        bounds = draw.textbbox((0, 0), label, font=font)
        draw.text(((width - (bounds[2] - bounds[0])) // 2, y), label, font=font, fill=color)
    return image


def make_wizard_small_image() -> Image.Image:
    """Inno Setup's 55x55 header image on the wizard's white header."""
    image = Image.new("RGB", (55, 55), (255, 255, 255))
    emblem = make_icon(48)
    image.paste(emblem, (3, 3), emblem)
    return image


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--wizard-image", required=True)
    parser.add_argument("--wizard-small-image", required=True)
    args = parser.parse_args()

    wizard_path = Path(args.wizard_image)
    small_path = Path(args.wizard_small_image)
    wizard_path.parent.mkdir(parents=True, exist_ok=True)
    small_path.parent.mkdir(parents=True, exist_ok=True)
    make_wizard_image().save(wizard_path, format="BMP")
    make_wizard_small_image().save(small_path, format="BMP")
    print(f"Generated installer artwork: {wizard_path} and {small_path}")


if __name__ == "__main__":
    main()
