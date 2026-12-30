"""Detect when the scoreboard (Esc menu, PLAYERS tab) is on screen, from a tiny screen grab.

The selected PLAYERS tab is drawn solid, so the game behind it never shows through. Two checks
must both pass:
- Colour: mean pixel difference from the reference image below 15 (0-255 scale). Real scoreboards
  scored 0-1.6 on four very different scenes. On its own this isn't enough: a plain block of the
  tab's colour, with no text at all, scored 14.3.
- Pattern: normalised correlation with the reference above 0.9. This compares where the light and
  dark pixels are (the word "PLAYERS"), so flat areas score 0. Real scoreboards scored 1.00; the
  unselected tab 0.51, pills with other text 0.10-0.22.
Position matters: shifted by even 1 pixel, the real tab fails (correlation 0.73), so callers that
only know roughly where the tab is (other resolutions) use find_tab() to search a few pixels around.
Screen reading only, like any screen recorder.
"""

import math
import operator
import os
from typing import Optional, Tuple

import mss
from PIL import Image, ImageChops, ImageStat

import paths

# Where the PLAYERS tab sits on a 1920x1080 screen (left, top, right, bottom)
PLAYERS_TAB_BOX = (1705, 108, 1890, 128)
MATCH_THRESHOLD = 15
MIN_CORRELATION = 0.9
REFERENCE_PATH = paths.resource("assets", "players_tab.png")
# The same tab from a real 2560x1440 screen, shrunk to the reference size. The game draws its text sharper at higher
# resolutions, so a shrunk 1440p tab only scored 0.81-0.88 against the 1080p reference. Scaled screens try both.
# ponytail: verified at 1440p only; a screen size that still misses needs its own capture added the same way.
HIRES_REFERENCE_PATH = paths.resource("assets", "players_tab_hires.png")

_references = {}  # path -> (greyscale image, pixel_sums of it), loaded once


def _load(path: str) -> tuple:
    if path not in _references:
        image = Image.open(path).convert("L")
        _references[path] = (image, pixel_sums(image.tobytes()))
    return _references[path]


def reference_tab(path: str = REFERENCE_PATH) -> Image.Image:
    return _load(path)[0]


def pixel_sums(pixels: bytes) -> tuple:
    """(pixels, sum, n * variance) of a greyscale image's bytes: a reference's are computed once."""
    total = sum(pixels)
    return pixels, total, sum(map(operator.mul, pixels, pixels)) - total * total / len(pixels)


def correlation(pixels: bytes, reference: tuple) -> float:
    """Normalised cross-correlation of greyscale bytes with a reference's pixel_sums(): 1.0 = same
    pattern, ~0 = unrelated or flat. Exact integer sums; sum(map(operator.mul, ...)) keeps the
    per-pixel work inside Python's C built-ins."""
    ref, sum_ref, var_ref = reference
    n = len(pixels)
    total = sum(pixels)
    variance = sum(map(operator.mul, pixels, pixels)) - total * total / n
    covariance = sum(map(operator.mul, pixels, ref)) - total * sum_ref / n
    return covariance / math.sqrt(variance * var_ref) if variance > 0 and var_ref > 0 else 0.0


def tab_difference(tab: Image.Image, path: str = REFERENCE_PATH) -> float:
    """Mean pixel difference between a grab of the tab area and the reference (0 = identical)."""
    return ImageStat.Stat(ImageChops.difference(tab.convert("L"), reference_tab(path))).mean[0]


def tab_correlation(tab: Image.Image, path: str = REFERENCE_PATH) -> float:
    """Normalised cross-correlation with the reference: 1.0 = same pattern, ~0 = unrelated or flat.

    The reference's sums are computed once: 0.14 ms per check instead of 0.7 ms."""
    reference, sums = _load(path)
    grey = tab.convert("L")
    return correlation((grey.resize(reference.size) if grey.size != reference.size else grey).tobytes(), sums)


def is_scoreboard_open(tab: Image.Image, path: str = REFERENCE_PATH) -> bool:
    return tab_difference(tab, path) < MATCH_THRESHOLD and tab_correlation(tab, path) > MIN_CORRELATION


def find_tab(area: Image.Image, scale: float, radius: int = 3) -> Optional[Tuple[int, int]]:
    """Look for the tab near the middle of area, which should be the expected tab position plus
    radius pixels of margin on every side, at the given screen scale (1.0 = 1920x1080).
    Returns the (x, y) offset from the expected position where it matched, or None."""
    width = round((PLAYERS_TAB_BOX[2] - PLAYERS_TAB_BOX[0]) * scale)
    height = round((PLAYERS_TAB_BOX[3] - PLAYERS_TAB_BOX[1]) * scale)
    size = reference_tab().size
    references = (REFERENCE_PATH,) if scale == 1 else (REFERENCE_PATH, HIRES_REFERENCE_PATH)
    best = None
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            tab = area.crop((radius + dx, radius + dy, radius + dx + width, radius + dy + height))
            if scale != 1:
                tab = tab.resize(size, Image.LANCZOS)  # compare at the reference size
            for path in references:
                if tab_difference(tab, path) >= MATCH_THRESHOLD:
                    continue  # the cheap check first
                score = tab_correlation(tab, path)
                if score > MIN_CORRELATION and (best is None or score > best[0]):
                    best = (score, (dx, dy))
    return best[1] if best else None


def grab_tab(sct: mss.base.MSSBase) -> Image.Image:
    """Grab just the tab area of the screen (a few milliseconds). mss objects aren't shareable
    between threads, so the caller creates one per thread."""
    left, top, right, bottom = PLAYERS_TAB_BOX
    shot = sct.grab({"left": left, "top": top, "width": right - left, "height": bottom - top})
    return Image.frombytes("RGB", shot.size, shot.rgb)
