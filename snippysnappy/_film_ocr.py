# snippysnappy v1.0.5
"""
Film window Extract Text, same as the picture window:
  OCR_UI = "boxes"    the words of the paused frame are found at once and boxed; click / drag / double-click (line) /
                      Ctrl+A to select, Copy (all when nothing is selected), Edit / Save opens the text view
  OCR_UI = "classic"  mark the area - Mode Brush (paint), Box or Ellipse (drag) - then Run OCR and review
Both use ocr.recognize (OCR_ENGINE). Attached to FilmApp by install() at the end of film_viewer.py.
"""
import threading
import tkinter as tk

from .logging_setup import log
from . import constants as _C


def _ui():
    return str(getattr(_C, "OCR_UI", "classic")).lower()


# ------------------------------------------------------------------ classic: area modes

def _o_build_row(self):
    if _ui() == "boxes":
        return _ob_start(self)
    for w in self.save_row.winfo_children():
        w.destroy()
    if getattr(self, "_o_width_var", None) is None:
        self._o_width_var = tk.IntVar(master=self.root, value=int(getattr(_C, "OCR_BRUSH_WIDTH", 18)))
    if not getattr(self, "_o_shape", None):
        d = str(getattr(_C, "DEFAULT_OCR_MODE", "brush"))
        self._o_shape = d if d in ("brush", "box", "ellipse") else "brush"
    r = self.save_row
    btn = getattr(tk, "Button")
    pady = getattr(_C, "BUTTON_PADY", 2)
    btn(r, text="Run OCR", pady=pady, command=self._o_run).pack(side="left", padx=4, pady=4)
    tk.Label(r, text="Mode", fg="white", bg="#222222").pack(side="left", padx=(6, 2))
    var = tk.StringVar(master=self.root, value=self._o_shape)
    om = tk.OptionMenu(r, var, "brush", "box", "ellipse", command=lambda v: _o_pick_shape(self, v))
    om.config(bg="#333333", fg="white", activebackground="#444444", highlightthickness=0, relief="flat", width=7)
    om.pack(side="left")
    if self._o_shape == "brush":
        tk.Label(r, text="Width", fg="white", bg="#222222").pack(side="left", padx=(8, 4))
        tk.Scale(r, from_=2, to=100, orient="horizontal", variable=self._o_width_var, showvalue=0, length=80,
                 bg="#222222", fg="white", troughcolor="#444444", highlightthickness=0).pack(side="left")
        tk.Label(r, textvariable=self._o_width_var, fg="white", bg="#222222", width=3, anchor="w").pack(side="left", padx=(4, 10))
    hint = {"brush": "Optionally paint over the text to extract", "box": "Optionally drag boxes around the text",
            "ellipse": "Optionally drag ellipses around the text"}[self._o_shape]
    tk.Label(r, text=hint, fg="#888888", bg="#222222").pack(side="left", padx=6)
    r.pack(side="top", fill="x")
    self._v3_top_ocr(True)


def _o_pick_shape(self, v):
    self._o_shape = v
    log.info(f"Film Extract Text: area mode {v}")
    _o_build_row(self)


def _o_draw_shape(self, st):
    for i in st["ids"]:
        self.canvas.delete(i)
    k = self._o_k()
    (ax, ay), (bx, by) = st["points"][0], st["points"][-1]
    make = self.canvas.create_rectangle if st["shape"] == "box" else self.canvas.create_oval
    st["ids"] = [make(min(ax, bx) / k, min(ay, by) / k, max(ax, bx) / k, max(ay, by) / k, outline="yellow", width=2,
                      fill="yellow", stipple="gray25", tags=("ocr_stroke",))]


def _o_press(self, event):
    if not self._o_active or _ui() == "boxes":
        return
    shape = getattr(self, "_o_shape", "brush")
    self._o_cur = {"points": [self._o_pt(event)], "width": int(self._o_width_var.get()), "ids": [], "shape": shape}


def _o_drag(self, event):
    cur = self._o_cur
    if not cur:
        return
    if cur.get("shape", "brush") != "brush":
        cur["points"] = [cur["points"][0], self._o_pt(event)]
        _o_draw_shape(self, cur)
        return
    p = self._o_pt(event)
    lx, ly = cur["points"][-1]
    if (p[0] - lx) ** 2 + (p[1] - ly) ** 2 < (getattr(_C, "MIN_POINT_DIST", 3) * self._o_k()) ** 2:
        return
    self._o_seg(cur["points"][-1], p, cur)
    cur["points"].append(p)


def _o_release(self, event):
    cur = self._o_cur
    if not cur:
        return
    p = self._o_pt(event)
    self._o_cur = None
    if cur.get("shape", "brush") != "brush":
        cur["points"] = [cur["points"][0], p]
        (ax, ay), (bx, by) = cur["points"]
        k = self._o_k()
        if abs(bx - ax) / k >= 4 and abs(by - ay) / k >= 4:
            _o_draw_shape(self, cur)
            self._o_strokes.append(cur)
            self._o_redo = []
        else:
            for sid in cur["ids"]:
                self.canvas.delete(sid)
        return
    if p != cur["points"][-1]:
        self._o_seg(cur["points"][-1], p, cur)
        cur["points"].append(p)
    if len(cur["points"]) > 1:
        self._o_strokes.append(cur)
        self._o_redo = []
    else:
        for sid in cur["ids"]:
            self.canvas.delete(sid)


def _o_redo_stroke(self):
    if not self._o_redo:
        return
    st = self._o_redo.pop()
    if st.get("shape", "brush") != "brush":
        _o_draw_shape(self, st)
    else:
        for a, b in zip(st["points"], st["points"][1:]):
            self._o_seg(a, b, st)
    self._o_strokes.append(st)


def _mask_for(self, size):
    if not self._o_strokes:
        return None
    from PIL import Image, ImageDraw
    mask = Image.new("L", size, 0)
    d = ImageDraw.Draw(mask)
    pad = getattr(_C, "OCR_MASK_MIN_PADDING", 20)
    for st in self._o_strokes:
        xs = [p[0] for p in st["points"]]
        ys = [p[1] for p in st["points"]]
        shape = st.get("shape", "brush")
        if shape == "box":
            d.rectangle([min(xs), min(ys), max(xs), max(ys)], fill=255)
        elif shape == "ellipse":
            d.ellipse([min(xs), min(ys), max(xs), max(ys)], fill=255)
        else:
            r = max(st["width"] / 2, pad)
            d.rectangle([min(xs) - r, min(ys) - r, max(xs) + r, max(ys) + r], fill=255)
    return mask


def _o_run(self):
    if self._o_running or not self._o_active:
        return
    img = self._o_img.convert("RGB")
    mask = _mask_for(self, img.size)
    self._o_running = True
    try:
        from .notify_toast import notify
        notify("Extracting text…", blocking=False)
    except Exception:
        pass
    job = {"done": False, "text": "", "err": False}

    def work():
        try:
            from .ocr import extract_text
            job["text"] = extract_text(img, mask)
        except Exception:
            log.exception("Film viewer: OCR failed")
            job["err"] = True
        job["done"] = True

    def poll():
        if not job["done"]:
            self.root.after(60, poll)
            return
        self._o_result(job["text"], job["err"])

    threading.Thread(target=work, daemon=True, name="film-ocr").start()
    self.root.after(60, poll)


# ------------------------------------------------------------------ boxes

def _ob_start(self):
    for w in self.save_row.winfo_children():
        w.destroy()
    self._ob_words, self._ob_sel, self._ob_anchor, self._ob_state = [], set(), None, "reading"
    _ob_row(self)
    self.save_row.pack(side="top", fill="x")
    self._v3_top_ocr(True)
    for seq, fn in (("<ButtonPress-1>", _ob_press), ("<B1-Motion>", _ob_drag), ("<ButtonRelease-1>", lambda s, e: None),
                    ("<Double-Button-1>", _ob_double)):
        self.canvas.bind(seq, lambda e, f=fn: f(self, e))
    if not getattr(self, "_ob_keys_bound", False):
        self.root.bind("<Control-a>", lambda e: _ob_select_all(self) if _ob_on(self) else None, add="+")
        self.root.bind("<Control-c>", lambda e: _ob_copy(self) if _ob_on(self) else None, add="+")
        self._ob_keys_bound = True
    img = self._o_img.convert("RGB")
    job = self._ob_job = {"done": False, "res": None, "err": None}

    def work():
        try:
            from .ocr import recognize
            job["res"] = recognize(img)
        except Exception as e:
            log.exception("Film Extract Text (boxes) failed")
            job["err"] = e
        job["done"] = True

    def poll():
        if job is not getattr(self, "_ob_job", None) or not self._o_active:
            return
        if not job["done"]:
            self.root.after(60, poll)
            return
        self._ob_state = "failed" if job["err"] else "ready"
        self._ob_words = list(job["res"].words) if job["res"] else []
        log.info(f"Film Extract Text: {len(self._ob_words)} words")
        _ob_draw(self)
        _ob_row(self)

    threading.Thread(target=work, daemon=True, name="film-ocr-boxes").start()
    self.root.after(60, poll)


def _ob_on(self):
    return bool(getattr(self, "_o_active", False)) and _ui() == "boxes" and getattr(self, "_o_overlay", None) is None


def _ob_row(self):
    r = self.save_row
    for w in r.winfo_children():
        w.destroy()
    pady = getattr(_C, "BUTTON_PADY", 2)
    st = self._ob_state
    if st == "reading":
        tk.Label(r, text="Finding text…", fg="#aaaaaa", bg="#222222").pack(side="left", padx=6, pady=8)
    elif st == "failed":
        tk.Label(r, text="Text extraction failed (see the log)", fg="#ff4444", bg="#222222").pack(side="left", padx=6, pady=8)
    else:
        n = len(self._ob_sel)
        tk.Button(r, text="Copy" if n else "Copy all", pady=pady, command=lambda: _ob_copy(self)).pack(side="left", padx=4, pady=4)
        tk.Button(r, text="Select all", pady=pady, command=lambda: _ob_select_all(self)).pack(side="left", padx=4, pady=4)
        tk.Button(r, text="Edit / Save…", pady=pady, command=lambda: self._o_result(_ob_text(self), False)).pack(side="left", padx=4, pady=4)
        hint = (f"{n} of {len(self._ob_words)} words selected" if n else
                f"{len(self._ob_words)} words - click, drag or double-click (line) to select" if self._ob_words else "No text found")
        tk.Label(r, text=hint, fg="#aaaaaa", bg="#222222").pack(side="left", padx=6)
    tk.Button(r, text="Cancel", pady=pady, command=self._o_exit_paint).pack(side="right", padx=4, pady=4)


def _ob_box(self, w):
    k = self._o_k()
    return w.x0 / k - 2, w.y0 / k - 2, w.x1 / k + 2, w.y1 / k + 2


def _ob_draw(self):
    self.canvas.delete("ocr_box")
    col = getattr(_C, "OCR_BOX_COLOR", "#00b4ff")
    for i, w in enumerate(self._ob_words):
        x0, y0, x1, y1 = _ob_box(self, w)
        kw = dict(fill=col, stipple="gray50") if i in self._ob_sel else {}
        self.canvas.create_rectangle(x0, y0, x1, y1, outline=col, width=1, tags=("ocr_box", "ocr_stroke"), **kw)


def _ob_at(self, event, nearest=False):
    cx, cy = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
    best, bd = None, None
    for i, w in enumerate(self._ob_words):
        x0, y0, x1, y1 = _ob_box(self, w)
        dx, dy = max(x0 - cx, 0, cx - x1), max(y0 - cy, 0, cy - y1)
        if dx == 0 and dy == 0:
            return i
        d = dx * dx + 4 * dy * dy
        if bd is None or d < bd:
            best, bd = i, d
    return best if nearest else None


def _ob_press(self, event):
    if self._ob_state != "ready":
        return
    i = _ob_at(self, event)
    self._ob_anchor = i
    self._ob_sel = {i} if i is not None else set()
    _ob_draw(self)
    _ob_row(self)


def _ob_drag(self, event):
    if self._ob_state != "ready":
        return
    if self._ob_anchor is None:
        self._ob_anchor = _ob_at(self, event)
        if self._ob_anchor is None:
            return
    j = _ob_at(self, event, nearest=True)
    if j is None:
        return
    a, b = sorted((self._ob_anchor, j))
    sel = set(range(a, b + 1))
    if sel != self._ob_sel:
        self._ob_sel = sel
        _ob_draw(self)
        _ob_row(self)


def _ob_double(self, event):
    i = _ob_at(self, event)
    if i is None:
        return
    line = self._ob_words[i].line_id
    self._ob_sel = {j for j, w in enumerate(self._ob_words) if w.line_id == line}
    _ob_draw(self)
    _ob_row(self)


def _ob_select_all(self):
    self._ob_sel = set(range(len(self._ob_words)))
    _ob_draw(self)
    _ob_row(self)
    return "break"


def _ob_text(self):
    idx = sorted(self._ob_sel) or list(range(len(self._ob_words)))
    return "".join(("" if n == 0 else self._ob_words[i].sep) + self._ob_words[i].text for n, i in enumerate(idx))


def _ob_copy(self):
    text = _ob_text(self)
    try:
        from .notify_toast import notify
    except Exception:
        notify = None
    if not text:
        if notify:
            notify("No text found", blocking=False)
        return "break"
    from .clipboard import copy_text_to_clipboard
    copy_text_to_clipboard(text)
    n = len(self._ob_sel) or len(self._ob_words)
    log.info(f"Film Extract Text: copied {n} word(s)")
    if notify:
        notify("Text copied to clipboard", f"{n} word{'s' if n != 1 else ''}", blocking=False)
    return "break"


def _wrap_exit(orig):
    def _o_exit_paint(self):
        self.canvas.delete("ocr_box")
        try:
            self.canvas.unbind("<Double-Button-1>")
        except tk.TclError:
            pass
        self._ob_job = None
        return orig(self)
    return _o_exit_paint


def install(cls):
    cls._o_build_row = _o_build_row
    cls._o_press = _o_press
    cls._o_drag = _o_drag
    cls._o_release = _o_release
    cls._o_redo_stroke = _o_redo_stroke
    cls._o_run = _o_run
    cls._o_exit_paint = _wrap_exit(cls._o_exit_paint)
