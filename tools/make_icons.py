#!/usr/bin/env python3
"""
Builds snippysnappy's icons from the hand-drawn sketch in tools/icon-source.png (scissors + "snippy snappy :)" text, white
background): the strokes are thickened, the blades filled white and everything put on a rounded blue (#00b4ff) tile so it
stays readable at 16-48 px and on dark as well as light panels.

  snippysnappy-icon.png            256 px, with the text      (launcher / desktop file / hicolor 256)
  snippysnappy/icons/icon-N.png    N = 16 22 24 32 48 64      scissors only, drawn with the same line weight as the
                                                              text version (just a little bolder below 32 px)
                                   N = 128 256                with the text

Run from the repo root:  python3 tools/make_icons.py        (needs Pillow + numpy)
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
BLUE, INK, WHITE = (0, 180, 255, 255), (15, 15, 15, 255), (255, 255, 255, 255)
SMALL_SIZES, FULL_SIZES = (16, 22, 24, 32, 48, 64), (128, 256)

src = Image.open(ROOT / "tools" / "icon-source.png")
L, A = src.split()
ink = (np.array(ImageChops.invert(L), float) / 255) * (np.array(A, float) / 255) > 0.2
_sc, _tx = ink.copy(), ink.copy()
_sc[:60, :] = False          # the sketch has the text in its top 60 rows, the scissors below
_tx[60:, :] = False


def _crop(mask):
    ys, xs = np.where(mask)
    return Image.fromarray((mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1] * 255).astype("uint8"))


SCISSORS, TEXT = _crop(_sc), _crop(_tx)


def _interior(m):
    pad = Image.new("L", (m.width + 2, m.height + 2), 0)
    pad.paste(m, (1, 1))
    ImageDraw.floodfill(pad, (0, 0), 128)
    return Image.fromarray(((np.array(pad) == 0)[1:-1, 1:-1] * 255).astype("uint8"))


def scissors_art(size, stroke):
    k = size / max(SCISSORS.size)
    big = SCISSORS.resize((int(SCISSORS.width * k * 4) + 1, int(SCISSORS.height * k * 4) + 1), Image.LANCZOS).point(lambda v: 255 if v > 60 else 0)
    pad = int(stroke * 4) + 4
    pb = Image.new("L", (big.width + 2 * pad, big.height + 2 * pad), 0)
    pb.paste(big, (pad, pad))
    th = pb.filter(ImageFilter.MaxFilter(int(stroke * 4) | 1))
    inter = _interior(th).filter(ImageFilter.MinFilter(3))
    halo = th.filter(ImageFilter.MaxFilter(int(stroke * 4 * 0.9) | 1))
    out = Image.new("RGBA", th.size, (0, 0, 0, 0))
    out.paste(Image.new("RGBA", th.size, WHITE), (0, 0), ImageChops.lighter(halo, inter))
    out.paste(Image.new("RGBA", th.size, INK), (0, 0), th)
    return out.resize((out.width // 4, out.height // 4), Image.LANCZOS)


def text_art(width, stroke):
    k = width / TEXT.width
    big = TEXT.resize((int(TEXT.width * k * 4), int(TEXT.height * k * 4)), Image.LANCZOS).point(lambda v: 255 if v > 50 else 0)
    th = big.filter(ImageFilter.MaxFilter(int(stroke * 4) | 1))
    out = Image.new("RGBA", th.size, (0, 0, 0, 0))
    out.paste(Image.new("RGBA", th.size, INK), (0, 0), th)
    return out.resize((out.width // 4, out.height // 4), Image.LANCZOS)


def make(size, with_text):
    t = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(t).rounded_rectangle([0, 0, size - 1, size - 1], radius=int(size * 0.18), fill=BLUE)
    if with_text:
        ta = text_art(int(size * 0.88), max(1.0, size * 0.0075))           # bigger text, close above the scissors
        ty = int(size * 0.075)
        t.alpha_composite(ta, ((size - ta.width) // 2, ty))
        top = ty + ta.height + int(size * 0.02)
        art = scissors_art(int(size * 0.9), max(2, size * 0.017))
        art.thumbnail((int(size * 0.9), size - top - int(size * 0.04)), Image.LANCZOS)
        t.alpha_composite(art, ((size - art.width) // 2, top + (size - top - int(size * 0.04) - art.height) // 2))
    else:
        # same line weight relative to the scissors as in the text version (the old, thicker one looked blown out); below
        # 32 px a minimum weight keeps the lines visible
        k = 0.9 / 0.64
        stroke = max(1.6 if size < 32 else 2.0, size * 0.017 * 0.9 / k)
        art = scissors_art(int(size * 0.92), stroke)
        art.thumbnail((int(size * 0.9), int(size * 0.9)), Image.LANCZOS)
        t.alpha_composite(art, ((size - art.width) // 2, (size - art.height) // 2))
    return t


if __name__ == "__main__":
    out = ROOT / "snippysnappy" / "icons"
    out.mkdir(exist_ok=True)
    for n in SMALL_SIZES:
        make(n, False).save(out / f"icon-{n}.png", optimize=True)
    for n in FULL_SIZES:
        make(n, True).save(out / f"icon-{n}.png", optimize=True)
    make(256, True).save(ROOT / "snippysnappy-icon.png", optimize=True)
    print("wrote", sorted(p.name for p in out.glob("*.png")), "and snippysnappy-icon.png")
