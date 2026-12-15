# snippysnappy v1.0.5
"""
OCR (tesseract) invocation, image preprocessing to improve OCR accuracy, and a small hex-color utility.

Two engines, chosen with OCR_ENGINE in the config:

  "classic"  the original pipeline: upscale, one global (Otsu) threshold, one tesseract run. Fast and fine for plain
             dark-on-light or light-on-dark text, but a single threshold cannot serve a picture that mixes both
             (buttons on a page, text on a gradient or photo, coloured highlights).

  "smart"    (default) reads the picture several ways at once - plain grey, "darker than its surroundings", "lighter
             than its surroundings", and the same two tests on the red/green/blue channels when grey alone leaves
             something unread (coloured text on a background of similar brightness) - each as its own tesseract
             process, in parallel. Then it keeps, word by word, the reading tesseract is most confident about, and
             lays the words out in lines and blocks again. Words come with their boxes (Result.words), for UIs that
             show where the text is.

Public:  recognize(img, mask=None) -> Result(text, words, engine)   words: Word(text, conf, x0, y0, x1, y1, line_id, sep)
                                                                     in reading order; "".join(w.sep + w.text) == text
         extract_text(img, mask=None) -> str                 (both engines; what the Extract Text tools call)
         ocr_image(path), preprocess_for_ocr(img)            (the classic pieces, kept for plugins and old callers)
"""
import os
import re
import subprocess
import tempfile
import threading
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor

from .logging_setup import log, run_logged

try:
    from . import constants as _consts
except Exception:          # keeps the module importable on its own (tests, plugins)
    _consts = None


def _cfg(name, default):
    return getattr(_consts, name, default) if _consts is not None else default


def ocr_image(path):
    result = run_logged(["tesseract", str(path), "stdout"] + _lang_args(), capture_output=True, text=True)
    text = result.stdout.strip()
    log.debug(f"OCR produced {len(text)} chars")
    return text


OCR_UPSCALE_FACTOR = 2       # How much to enlarge crops before OCR.
OCR_UPSCALE_SKIP_HEIGHT = 1000   # Skip upscaling only for already-large crops.


def preprocess_for_ocr(img):
    """
    Upscale (unless already large) + grayscale + autocontrast + Otsu
    binarize + auto-invert so color and background variation (multi-colored
    terminal text, translucent dark panels) can't confuse tesseract, and
    small real-world terminal font sizes get enough resolution to recognize
    reliably.

    Upscaling is based on total crop height only to skip the rare
    pathologically-large case (a whole-screen OCR).
    """
    from PIL import Image, ImageOps
    if img.height < OCR_UPSCALE_SKIP_HEIGHT:
        img = img.resize((img.width * OCR_UPSCALE_FACTOR, img.height * OCR_UPSCALE_FACTOR), Image.LANCZOS)
    gray = ImageOps.autocontrast(img.convert("L"))
    hist = gray.histogram()
    total = sum(hist)
    if total == 0:
        return img
    sum_total = sum(i * hist[i] for i in range(256))
    sum_bg = 0
    weight_bg = 0
    max_variance = -1
    threshold = 127
    for i in range(256):
        weight_bg += hist[i]
        if weight_bg == 0:
            continue
        weight_fg = total - weight_bg
        if weight_fg == 0:
            break
        sum_bg += i * hist[i]
        mean_bg = sum_bg / weight_bg
        mean_fg = (sum_total - sum_bg) / weight_fg
        variance_between = weight_bg * weight_fg * (mean_bg - mean_fg) ** 2
        if variance_between > max_variance:
            max_variance = variance_between
            threshold = i
    binary = gray.point(lambda p: 255 if p > threshold else 0)
    if binary.histogram()[0] > binary.histogram()[255]:
        binary = ImageOps.invert(binary)
    return binary.convert("RGB")


def hex_to_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


# ---------------------------------------------------------------------------------------------------- shared helpers

Word = namedtuple("Word", "text conf x0 y0 x1 y1 line_id sep")   # sep: what goes before it in the text ("", " ", "    ", "\n", "\n\n")
Result = namedtuple("Result", "text words engine")


def _lang_args():
    lang = str(_cfg("OCR_LANGUAGES", "") or "").strip()
    return ["-l", lang] if lang else []


def extract_text(img, mask=None):
    """Text in `img` (PIL image). `mask` (L image, same size, 255 = read here) limits it to the painted / drawn part."""
    return recognize(img, mask).text


def recognize(img, mask=None):
    engine = str(_cfg("OCR_ENGINE", "smart")).lower()
    img = img.convert("RGB")
    if engine == "classic":
        if mask is not None:
            from PIL import Image
            img = Image.composite(img, Image.new("RGB", img.size, "white"), mask)
        fd, tmp = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        try:
            preprocess_for_ocr(img).save(tmp)
            return Result(ocr_image(tmp), [], "classic")
        finally:
            os.unlink(tmp)
    try:
        return _smart(img, mask)
    except FileNotFoundError:
        raise
    except Exception:
        log.exception("OCR: smart engine failed - falling back to classic")
        _c = _consts
        old = _cfg("OCR_ENGINE", "smart")
        try:
            if _c is not None:
                _c.OCR_ENGINE = "classic"
            return recognize(img, mask)
        finally:
            if _c is not None:
                _c.OCR_ENGINE = old


# ---------------------------------------------------------------------------------------------------- smart engine

_PAD = 24                         # px of empty border around the (scaled) picture - tesseract misses text touching the edge


def _scale_for(img):
    """Screen text is ~8-12 px high; tesseract reads best around 25-35 px. Upscale 3x, less for big pictures (time)."""
    budget = float(_cfg("OCR_MAX_PIXELS", 6_000_000))
    area = max(1, img.width * img.height)
    k = min(3.0, (budget / area) ** 0.5)
    return max(1.0, k)


def _local(gray, radius, delta, dark):
    """Black where a pixel is `delta` darker (dark=True) / lighter than the average around it, white elsewhere."""
    from PIL import ImageChops, ImageFilter
    mean = gray.filter(ImageFilter.BoxBlur(radius))
    d = ImageChops.subtract(mean, gray) if dark else ImageChops.subtract(gray, mean)
    return d.point(lambda v, t=delta: 0 if v > t else 255)


def _pad(img, fill):
    from PIL import Image
    out = Image.new(img.mode, (img.width + 2 * _PAD, img.height + 2 * _PAD), fill)
    out.paste(img, (_PAD, _PAD))
    return out


def _tesseract_tsv(img, psm):
    fd, tmp = tempfile.mkstemp(suffix=".png", prefix="snippysnappy-ocr-")
    os.close(fd)
    try:
        img.save(tmp, compress_level=1)
        env = dict(os.environ, OMP_THREAD_LIMIT="1")       # we run several at once; each one threaded only slows them down
        # our light/dark readings already cover inverted text: tesseract's own invert retry only costs time (~25 %)
        r = subprocess.run(["tesseract", tmp, "stdout", "--psm", str(psm)] + _lang_args()
                           + ["-c", "tessedit_do_invert=0", "-c", "invert_threshold=0", "tsv"],
                           capture_output=True, text=True, env=env, timeout=float(_cfg("OCR_TIMEOUT_S", 60)))
        if r.returncode != 0:
            log.warning(f"OCR: tesseract rc={r.returncode}: {r.stderr.strip()[:300]}")
        elif not r.stdout.strip():
            log.debug(f"OCR: tesseract gave no output: {r.stderr.strip()[:300]}")
        return r.stdout
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


_ALNUM = re.compile(r"[0-9A-Za-zÀ-￿]")


def _parse(tsv, cand, k):
    """TSV -> [dict(word...)] in source-picture pixels."""
    out = []
    for row in tsv.splitlines()[1:]:
        f = row.split("\t")
        if len(f) < 12 or f[0] != "5":
            continue
        text = f[11].strip()
        try:
            conf = float(f[10])
        except ValueError:
            continue
        if not text or conf < 0:
            continue
        x, y, w, h = (int(v) for v in f[6:10])
        out.append({"text": text, "conf": conf, "cand": cand,
                    "x0": (x - _PAD) / k, "y0": (y - _PAD) / k, "x1": (x + w - _PAD) / k, "y1": (y + h - _PAD) / k,
                    "key": (cand, int(f[2]), int(f[3]), int(f[4]))})
    return out


def _conf(w):
    """tesseract's confidence, raised for long tokens: a correctly read 60-letter path often gets 40-60."""
    n = len(_ALNUM.findall(w["text"]))
    c = w["conf"]
    if n >= 12 and c >= 25:
        return min(100.0, max(c, 55.0) + 35.0)
    if n >= 7 and c >= 30:
        return min(100.0, c + 20.0)
    return c


def _wscore(w):
    """How much a word reading is worth: confident, real characters; junk ('|', '—', '..') counts for nothing."""
    t = w["text"]
    alnum = len(_ALNUM.findall(t))
    if alnum == 0:
        return 0.0
    junk = len(t) - alnum
    c = _conf(w) / 100.0
    return alnum * c * c - 0.5 * junk


def _overlap(a, b):
    ix = min(a["x1"], b["x1"]) - max(a["x0"], b["x0"])
    iy = min(a["y1"], b["y1"]) - max(a["y0"], b["y0"])
    if ix <= 0 or iy <= 0:
        return False
    sa = (a["x1"] - a["x0"]) * (a["y1"] - a["y0"])
    sb = (b["x1"] - b["x0"]) * (b["y1"] - b["y0"])
    return ix * iy > 0.15 * min(sa, sb)


def _lines_ok(words):
    """Drop whole lines that are mostly noise (a line of confetti from a busy background)."""
    by = {}
    for w in words:
        by.setdefault(w["key"], []).append(w)
    keep = []
    min_conf = float(_cfg("OCR_MIN_CONFIDENCE", 55))
    for ws in by.values():
        s = sum(_wscore(w) for w in ws)
        mean = sum(_conf(w) for w in ws) / len(ws)      # per word: tesseract is shy about long tokens (paths, URLs)
        if mean < min_conf or s <= 0:
            continue
        if len(ws) == 1 and len(_ALNUM.findall(ws[0]["text"])) <= 3 and ws[0]["conf"] < 85:
            continue                       # a lone 1-3 letter "word" is mostly a button edge or icon read as letters
        for w in ws:
            n_al = len(_ALNUM.findall(w["text"]))
            if _wscore(w) <= 0 or _conf(w) < min_conf - 5:
                continue
            if n_al <= 2 and w["conf"] < (93 if n_al == 1 else 80):   # 1-2 letter bits: mostly edges, icons, specks
                continue
            keep.append(w)
    return keep


def _vbox(ws):
    return {"x0": min(w["x0"] for w in ws), "y0": min(w["y0"] for w in ws),
            "x1": max(w["x1"] for w in ws), "y1": max(w["y1"] for w in ws)}


def _same_line(a, b):
    """Two line boxes cover the same text line (most of the smaller one's height, and they overlap sideways)."""
    iy = min(a["y1"], b["y1"]) - max(a["y0"], b["y0"])
    ix = min(a["x1"], b["x1"]) - max(a["x0"], b["x0"])
    return iy > 0.5 * min(a["y1"] - a["y0"], b["y1"] - b["y0"]) and ix > 0


def _merge(all_words):
    """Best reading per spot. Whole LINES first: per text line the reading with the most confident characters wins as a
    unit (mixing words of different readings breaks long tokens - paths, URLs - into misaligned pieces); then words of
    other readings fill only what the chosen lines leave empty (a highlighted word the winning line could not read)."""
    lines = {}
    for w in all_words:
        lines.setdefault(w["key"], []).append(w)
    def lscore(ws):           # a line broken into many 1-3 letter bits ("st edman sl ic k") is a worse reading
        return sum(_wscore(w) for w in ws) - 1.5 * sum(1 for w in ws if len(_ALNUM.findall(w["text"])) <= 3)

    ranked = sorted(lines.values(), key=lscore, reverse=True)
    chosen_lines, chosen = [], []
    for ws in ranked:
        box = _vbox(ws)
        clash = [c for c in chosen_lines if _same_line(box, c[0])]
        if not clash:
            chosen_lines.append((box, ws))
            chosen += ws
            continue
        # the line overlaps a better one: its words fill only empty places, or replace one word of the same extent
        # that they read better (a highlighted word the better line misread)
        for w in ws:
            hits = [c for c in chosen if _overlap(w, c) or _xclose(w, c)]
            if not hits:
                chosen.append(w)
            elif len(hits) == 1 and _same_extent(w, hits[0]) and _wscore(w) > 1.25 * _wscore(hits[0]) + 0.5:
                chosen[chosen.index(hits[0])] = w
    return chosen


def _same_extent(a, b):
    ix = min(a["x1"], b["x1"]) - max(a["x0"], b["x0"])
    return ix > 0.75 * (a["x1"] - a["x0"]) and ix > 0.75 * (b["x1"] - b["x0"])


def _xclose(a, b):
    """b is on the same line as a and within half a letter of it sideways (a piece of the same token)."""
    iy = min(a["y1"], b["y1"]) - max(a["y0"], b["y0"])
    if iy <= 0.5 * min(a["y1"] - a["y0"], b["y1"] - b["y0"]):
        return False
    h = max(a["y1"] - a["y0"], b["y1"] - b["y0"])
    return a["x0"] < b["x1"] + 0.3 * h and b["x0"] < a["x1"] + 0.3 * h


def _rows(words):
    rows = []
    for w in sorted(words, key=lambda w: (w["y0"] + w["y1"]) / 2):
        cy, h = (w["y0"] + w["y1"]) / 2, w["y1"] - w["y0"]
        for r in reversed(rows[-3:]):
            if abs(r["cy"] - cy) < 0.5 * max(h, r["h"]):
                r["w"].append(w)
                r["cy"] = (r["cy"] * (len(r["w"]) - 1) + cy) / len(r["w"])
                r["h"] = max(r["h"], h)
                r["top"], r["bot"] = min(r["top"], w["y0"]), max(r["bot"], w["y1"])
                break
        else:
            rows.append({"cy": cy, "h": h, "w": [w], "top": w["y0"], "bot": w["y1"]})
    rows.sort(key=lambda r: r["cy"])
    return rows


def _gaps(spans):
    """[(a, b)] intervals -> [(gap_start, gap_end)] between their merged union, in order."""
    spans = sorted(spans)
    out, end = [], None
    for a, b in spans:
        if end is not None and a > end:
            out.append((end, a))
        end = b if end is None else max(end, b)
    return out


def _is_table(left, right):
    """Rows on both sides of a gap that line up one to one (a form: labels | values, a table): keep them as rows."""
    rl, rr = _rows(left), _rows(right)
    if not rl or not rr:
        return False
    matched = sum(1 for a in rl if any(abs(a["cy"] - b["cy"]) < 0.4 * max(a["h"], b["h"]) for b in rr))
    return matched >= 0.7 * min(len(rl), len(rr))


def _texty(words):
    """At least two rows of two or more words: a column of text, not a stray label or a title next to something."""
    return sum(1 for r in _rows(words) if len(r["w"]) >= 2) >= 2


def _blocks(words, lh, depth=0):
    """Recursive XY cut. First at a gap between rows clearly taller than the usual line spacing there (paragraphs, panels
    above each other), else at an empty vertical band with at least two rows on each side whose rows do not line up
    (columns, side-by-side panels; left first). What is left is one block of rows."""
    if len(words) < 2 or depth > 40:
        return [words]
    rows = _rows(words)
    if len(rows) > 1:
        between = sorted(max(0.0, b["top"] - a["bot"]) for a, b in zip(rows, rows[1:]))
        usual = between[len(between) // 2]
        cut = max(0.9 * lh, 1.8 * usual + 1)
        best = max(range(len(rows) - 1), key=lambda i: rows[i + 1]["top"] - rows[i]["bot"])
        if rows[best + 1]["top"] - rows[best]["bot"] > cut:
            top = [w for r in rows[:best + 1] for w in r["w"]]
            bot = [w for r in rows[best + 1:] for w in r["w"]]
            return _blocks(top, lh, depth + 1) + _blocks(bot, lh, depth + 1)
    xg = [g for g in _gaps([(w["x0"], w["x1"]) for w in words]) if g[1] - g[0] > 1.8 * lh]
    for g in sorted(xg, key=lambda g: g[1] - g[0], reverse=True):
        mid = (g[0] + g[1]) / 2
        left = [w for w in words if w["x1"] <= mid]
        right = [w for w in words if w["x0"] >= mid]
        if _texty(left) and _texty(right) and not _is_table(left, right):
            return _blocks(left, lh, depth + 1) + _blocks(right, lh, depth + 1)
    return [words]


def _layout(words):
    """Words -> [(word, separator before it)] in reading order. Blocks (columns, panels, paragraphs) by XY cut, separated
    by an empty line; inside a block, rows; inside a row a wide gap (a table / form column) becomes 4 spaces."""
    if not words:
        return []
    hs = sorted(w["y1"] - w["y0"] for w in words)
    lh = max(4.0, hs[len(hs) // 2])
    out, row_id = [], 0
    for bi, blk in enumerate(_blocks(words, lh)):
        for ri, r in enumerate(_rows(blk)):
            ws_ = sorted(r["w"], key=lambda w: w["x0"])
            for i, w in enumerate(ws_):
                if i:
                    sep = "    " if w["x0"] - ws_[i - 1]["x1"] > 2.5 * r["h"] else " "
                elif not out:
                    sep = ""
                else:
                    sep = "\n\n" if ri == 0 else "\n"
                out.append((w, sep, row_id))
            row_id += 1
    return out


def _variants(img, k, channels):
    """(name, picture) pairs to read. Pictures are grey, scaled by k, padded."""
    from PIL import Image, ImageOps
    big = img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.LANCZOS) if k != 1 else img
    radius = max(6, round(7 * k))          # a little more than a letter's stroke gap at that scale
    delta = int(_cfg("OCR_LOCAL_DELTA", 16))
    out = []
    if not channels:
        g = big.convert("L")
        ac = ImageOps.autocontrast(g)
        hist = ac.histogram()
        dark_bg = sum(hist[:128]) > sum(hist[128:])
        if dark_bg:                       # tesseract reads dark text on light; a dark picture (terminal) is turned around
            ac = ImageOps.invert(ac)
        out.append(("grey", _pad(ac, 255)))
        if _cfg("OCR_OTSU_PASS", True):   # the classic engine's picture: one threshold, often best on flat terminals
            out.append(("otsu", _pad(_otsu(g), 255)))
        if _cfg("OCR_INVERTED_PASS", False):
            out.append(("grey-inv", _pad(ImageOps.invert(ac), 255)))   # light text in dark boxes
        out.append(("dark", _pad(_local(g, radius, delta, True), 255)))
        out.append(("light", _pad(_local(g, radius, delta, False), 255)))
    else:
        for name, band in zip("RGB", big.split()):
            out.append((name + "-dark", _pad(_local(band, radius, delta, True), 255)))
            out.append((name + "-light", _pad(_local(band, radius, delta, False), 255)))
    return out


_pool = None
_pool_lock = threading.Lock()


def _executor():
    global _pool
    with _pool_lock:
        if _pool is None:
            n = int(_cfg("OCR_PARALLEL", 0)) or max(1, min(8, os.cpu_count() or 2))
            _pool = ThreadPoolExecutor(max_workers=n, thread_name_prefix="ocr")
        return _pool


def _read_all(variants, psm, k, raw_out=None):
    futs = [(name, _executor().submit(_tesseract_tsv, pic, psm)) for name, pic in variants]
    res = {}
    for name, f in futs:
        try:
            raw = _parse(f.result(), name, k)
        except subprocess.TimeoutExpired:
            log.warning(f"OCR: reading '{name}' timed out - skipped")
            raw = []
        if raw_out is not None:
            raw_out += raw
        res[name] = _lines_ok(raw)
    return res


def _retry_boxes(raw, chosen, img):
    """Spots where tesseract saw a word but could not read it (a word in a coloured highlight box, a button label): their
    boxes, minus the ones a good reading already covers."""
    weak = [w for w in raw if w["conf"] < 50 and (w["x1"] - w["x0"]) > 0.6 * (w["y1"] - w["y0"]) > 3]
    out = []
    for w in sorted(weak, key=lambda w: (w["x1"] - w["x0"]) * (w["y1"] - w["y0"]), reverse=True):
        if any(_overlap(w, c) and c["conf"] >= 70 for c in chosen):
            continue
        if any(_overlap(w, o) for o in out):
            continue
        out.append(w)
    return out[:int(_cfg("OCR_RETRY_MAX", 40))]


class _Sheet:
    """Many small pictures stacked into one, read by ONE tesseract run (a run costs ~0.1 s just to start), words mapped back."""
    GAP = 28

    def __init__(self):
        self.tiles = []         # (picture, src_x, src_y, scale, tag)

    def add(self, pic, sx, sy, k, tag):
        self.tiles.append((pic, sx, sy, k, tag))

    def read(self, psm, name):
        from PIL import Image
        if not self.tiles:
            return []
        w = max(t[0].width for t in self.tiles) + 2 * self.GAP
        h = sum(t[0].height + self.GAP for t in self.tiles) + self.GAP
        sheet = Image.new("L", (w, h), 255)
        spans, y = [], self.GAP
        for pic, sx, sy, k, tag in self.tiles:
            sheet.paste(pic, (self.GAP, y))
            spans.append((y, y + pic.height, sx, sy, k, tag))
            y += pic.height + self.GAP
        out = []
        for wd in _parse(_tesseract_tsv(sheet, psm), name, 1.0):
            cy = (wd["y0"] + wd["y1"]) / 2 + _PAD
            for top, bot, sx, sy, k, tag in spans:
                if top - self.GAP / 2 <= cy <= bot + self.GAP / 2:
                    ox, oy = self.GAP - _PAD, top - _PAD
                    out.append(dict(wd, x0=(wd["x0"] - ox) / k + sx, x1=(wd["x1"] - ox) / k + sx,
                                    y0=(wd["y0"] - oy) / k + sy, y1=(wd["y1"] - oy) / k + sy,
                                    key=(name, tag) + tuple(wd["key"][1:]), tile=tag))
                    break
        return out


def _crop_scaled(img, x0, y0, x1, y1, text_h, target=40.0):
    from PIL import Image
    x0, y0 = max(0, int(round(x0))), max(0, int(round(y0)))
    x1, y1 = min(img.width, int(round(x1))), min(img.height, int(round(y1)))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    crop = img.crop((x0, y0, x1, y1))
    k = max(1.0, min(6.0, target / max(4.0, text_h)))
    return crop.resize((max(1, round(crop.width * k)), max(1, round(crop.height * k))), Image.LANCZOS), x0, y0, k


def _reread(img, boxes, psm=11):
    """Re-read spots tesseract saw but could not read, two ways each (tight: the spot's own box - often exactly a highlight
    box, one background inside, so one threshold fitted to the crop is right; loose: with a margin), all in one sheet
    per way. Per spot the better way wins."""
    results = {}
    sheets = []
    for m in (-0.08, 0.35):
        sh = _Sheet()
        for i, b in enumerate(boxes):
            h = b["y1"] - b["y0"]
            c = _crop_scaled(img, b["x0"] - m * h, b["y0"] - m * h, b["x1"] + m * h, b["y1"] + m * h, h)
            if c is not None:
                pic, x0, y0, k = c
                sh.add(_otsu(pic.convert("L")), x0, y0, k, i)
        sheets.append(sh)
    reads = list(_executor().map(lambda sh: sh.read(psm, "retry"), sheets))
    for got in reads:
        per = {}
        for w in got:
            per.setdefault(w["tile"], []).append(w)
        for i, ws in per.items():
            sc = sum(_wscore(w) for w in ws)
            if sc > results.get(i, (0.0, []))[0]:
                results[i] = (sc, ws)
    return [w for _, ws in results.values() for w in ws]


def _otsu(gray):
    """Black text on white from one grey crop: Otsu threshold, inverted when the darker side is the bigger one."""
    hist = gray.histogram()
    total = sum(hist)
    sum_total = sum(i * hist[i] for i in range(256))
    sb = wb = 0
    best, t = -1.0, 127
    for i in range(256):
        wb += hist[i]
        if not wb:
            continue
        wf = total - wb
        if not wf:
            break
        sb += i * hist[i]
        mb, mf = sb / wb, (sum_total - sb) / wf
        v = wb * wf * (mb - mf) ** 2
        if v > best:
            best, t = v, i
    b = gray.point(lambda p, t=t: 255 if p > t else 0)
    h = b.histogram()
    if h[0] > h[255]:
        from PIL import ImageOps
        b = ImageOps.invert(b)
    return b


def _uncovered(img, words):
    """Strips (x0, y0, x1, y1 in picture pixels) that hold something text-like in colour (edges in the red/green/blue
    channels that the grey picture does not have - coloured text on a background of similar brightness) where no word
    was read. Only these go through the colour pass."""
    from PIL import ImageChops, ImageFilter, ImageDraw
    small = img if img.width * img.height <= 400_000 else img.resize((img.width // 2, img.height // 2))
    f = img.width / small.width
    r, g, b = small.split()
    colour_edges = ImageChops.lighter(ImageChops.lighter(r.filter(ImageFilter.FIND_EDGES), g.filter(ImageFilter.FIND_EDGES)),
                                      b.filter(ImageFilter.FIND_EDGES))
    grey_edges = small.convert("L").filter(ImageFilter.FIND_EDGES)
    m = ImageChops.subtract(colour_edges, grey_edges).point(lambda v: 255 if v > 40 else 0)
    d = ImageDraw.Draw(m)
    for w in words:
        d.rectangle([w["x0"] / f - 2, w["y0"] / f - 2, w["x1"] / f + 2, w["y1"] / f + 2], fill=0)
    strips = []
    hgt, step = max(8, int(60 / f)), max(4, int(36 / f))
    for y in range(0, max(1, small.height - hgt + step), step):
        band = m.crop((0, y, small.width, min(small.height, y + hgt)))
        if band.histogram()[255] < max(12, 0.004 * band.width * band.height):
            continue
        bb = band.getbbox()
        if bb:
            strips.append((max(0, (bb[0] - 12) * f), y * f, min(img.width, (bb[2] + 12) * f), min(img.height, (y + hgt) * f)))
    return strips[:int(_cfg("OCR_COLOUR_STRIPS_MAX", 40))]


def _colour_pass(img, strips, k, psm):
    """Read the strips in the red, green and blue channels, darker and lighter than their surroundings: 6 sheets, one
    tesseract run each."""
    from PIL import Image
    radius = max(6, round(7 * k))
    delta = int(_cfg("OCR_LOCAL_DELTA", 16))
    sheets = {f"{c}-{p}": _Sheet() for c in "RGB" for p in ("dark", "light")}
    for i, (x0, y0, x1, y1) in enumerate(strips):
        crop = img.crop((int(x0), int(y0), int(x1), int(y1)))
        crop = crop.resize((max(1, round(crop.width * k)), max(1, round(crop.height * k))), Image.LANCZOS)
        for c, band in zip("RGB", crop.split()):
            sheets[f"{c}-dark"].add(_local(band, radius, delta, True), int(x0), int(y0), k, i)
            sheets[f"{c}-light"].add(_local(band, radius, delta, False), int(x0), int(y0), k, i)
    names = list(sheets)
    reads = list(_executor().map(lambda n: sheets[n].read(psm, n), names))
    return {n: _lines_ok(r) for n, r in zip(names, reads)}, [w for r in reads for w in r]


def _smart(img, mask):
    """With a mask: read the area's bounding box plus a margin, unmasked (a word the shape only half covers is read
    whole), and keep the words whose centre lies inside the shape."""
    if mask is None:
        return _smart_read(img, None)
    bb = mask.point(lambda v: 255 if v > 127 else 0).getbbox()
    if bb is None:
        return Result("", [], "smart")
    m = 24
    x0, y0 = max(0, bb[0] - m), max(0, bb[1] - m)
    x1, y1 = min(img.width, bb[2] + m), min(img.height, bb[3] + m)
    r = _smart_read(img.crop((x0, y0, x1, y1)), mask.crop((x0, y0, x1, y1)))
    words = [w._replace(x0=w.x0 + x0, x1=w.x1 + x0, y0=w.y0 + y0, y1=w.y1 + y0) for w in r.words]
    return Result(r.text, words, r.engine)


def _smart_read(img, mask):
    import time
    t0 = time.monotonic()
    k = _scale_for(img)
    psm = int(_cfg("OCR_PSM", 3))
    raw = []
    found = _read_all(_variants(img, k, False), psm, k, raw)
    words = [w for ws in found.values() for w in ws]
    passes = "grey/dark/light"
    strips = _uncovered(img, _merge(words)) if _cfg("OCR_COLOUR_PASS", True) else []
    if strips:
        more, more_raw = _colour_pass(img, strips, k, psm)
        found.update(more)
        raw += more_raw
        words += [w for ws in more.values() for w in ws]
        passes += f" + colour channels on {len(strips)} strip(s)"
    boxes = _retry_boxes(raw, _merge(words), img)
    if boxes:
        words += [w for w in _reread(img, boxes) if w["conf"] >= 60 and _wscore(w) > 0]
        passes += f" + {len(boxes)} spot(s) re-read"
    if mask is not None:
        mw = mask.width
        px = mask.load()
        words = [w for w in words if px[min(mw - 1, max(0, int((w["x0"] + w["x1"]) / 2))),
                                        min(mask.height - 1, max(0, int((w["y0"] + w["y1"]) / 2)))] > 127]
    chosen = _merge(words)
    best = max(found, key=lambda n: sum(_wscore(w) for w in found[n]), default=None)
    laid = _layout(chosen)
    if _cfg("OCR_DEBUG_WORDS", False):
        for w in chosen:
            log.info(f"OCR word {w['text']!r} {w['conf']:.0f} from {w['cand']} box {w['x0']:.0f},{w['y0']:.0f}-{w['x1']:.0f},{w['y1']:.0f}")
    text = "".join(sep + w["text"] for w, sep, _ in laid)
    log.info(f"OCR (smart, {passes}, x{k:.1f}): {len(chosen)} words, {len(text)} chars in {time.monotonic() - t0:.2f}s"
             f" - best single reading: {best}")
    out_words = [Word(w["text"], w["conf"], round(w["x0"]), round(w["y0"]), round(w["x1"]), round(w["y1"]), row, sep)
                 for w, sep, row in laid]
    return Result(text, out_words, "smart")
