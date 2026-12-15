# snippysnappy v1.0.5
"""
Text tool, typing state: mouse and keyboard inside an open text box, and formatting of focused / open boxes.

While a box is open the visible text is a rendered preview (the real tk.Text sits off screen and only holds the text,
its tags and the cursor). So everything that depends on WHERE text is drawn - clicking to place the cursor, dragging a
selection, Up/Down over wrapped lines - goes through the preview's own character layout (SelectorApp._tp_layout_v5),
never through the hidden widget's idea of wrapping (which differs, and made Up/Down land on random columns).

Keys (vim style; Insert mode types normally, with the usual Ctrl/Shift/arrow/Home/End keys):
  Esc            Insert -> Normal; Visual -> Normal; pending count/operator -> cleared; Normal -> cancel the box
  i a I A o O    enter Insert (before / after / line start / line end / new line below / above)
  h j k l, arrows, w b e W B E, 0 ^ $, Home End, gg G      motions (with counts: 3w, 5j ...)
  x X  dd D  cc C s S  yy Y  p P  r<c>  J  ~  u  Ctrl+R    edit (d/c/y also take a motion: dw, c$, y2j ...)
  v V            Visual / Visual-line; in Visual: motions, d x c s y p ~ o, Esc
Mouse: click places the cursor, drag selects, double-click selects a word; right-drag moves the box.
"""
import re
import tkinter as tk

from .logging_setup import log

_WORD = re.compile(r"\w", re.UNICODE)


def _cls(ch, big):
    if ch.isspace():
        return 0
    if big:
        return 1
    return 1 if _WORD.match(ch) else 2


# ------------------------------------------------------------------ helpers on offsets / indices

def _off(tw, idx):
    return len(tw.get("1.0", idx))


def _idx(k):
    return f"1.0 + {max(0, int(k))} chars"


def _text(tw):
    return tw.get("1.0", "end-1c")


def _layout(self):
    """(lay, scale, (cx1, cy1, cx2, cy2), (w, h), content) of the open box's preview, or None."""
    tw = self._pending_text_widget
    if tw is None or not self._pending_text_box:
        return None
    x1, y1, x2, y2 = self._pending_text_box
    w = max(1, int(round(x2 - x1)))
    h = max(1, int(round(y2 - y1)))
    content = _text(tw)
    try:
        stroke = self._build_text_stroke(content, (x1, y1, x2, y2))
        lay = self._tp_layout_v5(stroke, content, w, h)
    except Exception:
        log.debug("text: preview layout unavailable", exc_info=True)
        return None
    box = self._tx_box_canvas()
    scale = (box[2] - box[0]) / float(w)
    return lay, scale, box, (w, h), content


def _rows(lay):
    """Visual rows of the preview: sorted list of (top, [caret offsets on it])."""
    rows = {}
    for k, (x, t, b) in enumerate(lay["bars"]):
        rows.setdefault(round(t, 1), []).append(k)
    return sorted(rows.items())


def _row_of(rows, k):
    for i, (_t, ks) in enumerate(rows):
        if k in ks:
            return i
    return 0


def _local_point(self, event, L):
    """Canvas event -> point in the box's own (unrotated, unscaled) pixels."""
    import math
    lay, scale, (cx1, cy1, cx2, cy2), (w, h), _ = L
    px, py = self._event_canvas_xy(event)
    rot = math.radians(getattr(self, "_tx_rot", 0.0) or 0.0)
    mx, my = (cx1 + cx2) / 2.0, (cy1 + cy2) / 2.0
    dx, dy = px - mx, py - my
    lx = dx * math.cos(-rot) - dy * math.sin(-rot)
    ly = dx * math.sin(-rot) + dy * math.cos(-rot)
    return (lx + (cx2 - cx1) / 2.0) / scale, (ly + (cy2 - cy1) / 2.0) / scale


def _offset_at(lay, x, y):
    """Caret offset nearest to the local point (x, y): the row containing y (else the nearest), the nearest caret on it."""
    rows = _rows(lay)
    bars = lay["bars"]
    best_row, best_d = None, None
    for top, ks in rows:
        b = bars[ks[0]][2]
        d = 0 if top <= y <= b else min(abs(y - top), abs(y - b))
        if best_d is None or d < best_d:
            best_row, best_d = ks, d
    if not best_row:
        return 0
    return min(best_row, key=lambda k: abs(bars[k][0] - x))


def _inside_box(self, event):
    L = _layout(self)
    if L is None:
        return None
    lx, ly = _local_point(self, event, L)
    w, h = L[3]
    if -4 <= lx <= w + 4 and -4 <= ly <= h + 4:
        return L, lx, ly
    return None


# ------------------------------------------------------------------ mouse in the open box

def _tx_mouse_press(self, event):
    hit = _inside_box(self, event)
    if hit is None:
        return False
    L, lx, ly = hit
    tw = self._pending_text_widget
    k = _offset_at(L[0], lx, ly)
    tw.tag_remove("sel", "1.0", "end")
    tw.mark_set("insert", _idx(k))
    self._vim_goal_x = None
    if self.text_vim_mode in ("visual", "visual_line"):
        self._vim_enter_normal()
    if self.text_vim_mode != "insert":
        _clamp_normal(self)
        self._vim_update_block_cursor()
    self._tx_msel = {"anchor": k, "moved": False}
    try:
        tw.focus_set()
    except tk.TclError:
        pass
    _changed(self)
    return True


def _tx_mouse_drag(self, event):
    st = self._tx_msel
    L = _layout(self)
    tw = self._pending_text_widget
    if L is None or tw is None:
        return
    lx, ly = _local_point(self, event, L)
    k = _offset_at(L[0], lx, ly)
    a = st["anchor"]
    if k == a and not st["moved"]:
        return
    st["moved"] = True
    if self.text_vim_mode == "normal":          # a drag in Normal mode is a Visual selection, like vim with mouse=a
        tw.mark_set("insert", _idx(a))
        self._vim_enter_visual(linewise=False)
    tw.mark_set("insert", _idx(k))
    if self.text_vim_mode in ("visual", "visual_line"):
        self._vim_update_visual_selection()
    else:
        tw.tag_remove("sel", "1.0", "end")
        lo, hi = sorted((a, k))
        if hi > lo:
            tw.tag_add("sel", _idx(lo), _idx(hi))
    _changed(self)


def _tx_double_in_box(self, event):
    hit = _inside_box(self, event)
    if hit is None:
        return
    L, lx, ly = hit
    tw = self._pending_text_widget
    content = L[4]
    k = _offset_at(L[0], lx, ly)
    if k >= len(content) and k > 0:
        k -= 1
    if not content:
        return
    c = _cls(content[k], False)
    a = k
    while a > 0 and _cls(content[a - 1], False) == c and content[a - 1] != "\n":
        a -= 1
    b = k
    while b < len(content) and _cls(content[b], False) == c and content[b] != "\n":
        b += 1
    if self.text_vim_mode == "insert":
        tw.tag_remove("sel", "1.0", "end")
        tw.tag_add("sel", _idx(a), _idx(b))
        tw.mark_set("insert", _idx(b))
    else:
        tw.mark_set("insert", _idx(a))
        self._vim_enter_visual(linewise=False)
        tw.mark_set("insert", _idx(max(a, b - 1)))
        self._vim_update_visual_selection()
    self._tx_msel = None
    _changed(self)


# ------------------------------------------------------------------ right-drag moves the open box

def _tx_rmove_press(self, event):
    if self.draw_tool != "text" or self._pending_text_widget is None or not self._pending_text_box:
        return None
    x, y = self._event_to_capture_local(event)
    self._tx_rmove = {"start": (x, y), "box0": self._pending_text_box}
    return "break"


def _tx_rmove_drag(self, event):
    st = getattr(self, "_tx_rmove", None)
    if not st or self._pending_text_widget is None:
        return None
    x, y = self._event_to_capture_local(event)
    dx, dy = x - st["start"][0], y - st["start"][1]
    x1, y1, x2, y2 = st["box0"]
    self._pending_text_box = (x1 + dx, y1 + dy, x2 + dx, y2 + dy)
    self._tp_sig = None
    self._tx_apply_box()
    return "break"


def _tx_rmove_release(self, event):
    if getattr(self, "_tx_rmove", None) is None:
        return None
    self._tx_rmove = None
    try:
        self._pending_text_widget.focus_set()
    except Exception:
        pass
    return "break"


# ------------------------------------------------------------------ write mode: click focuses, drag draws

def _tx_write_press(self, x, y, sx, sy):
    """True when the press started a resize / rotate of the focused box (handled); False -> start a new box."""
    fi = self._snip_focused_index
    if fi is not None and 0 <= fi < len(self.edit_strokes):
        st = self.edit_strokes[fi]
        if st.get("mode") == "text" and not st.get("removed"):
            handle = self._hit_snip_handle(st, sx, sy)
            if handle and handle != "move":
                self._start_snip_drag(fi, handle, x, y)
                return True
    hit = None
    for i in range(len(self.edit_strokes) - 1, -1, -1):
        st = self.edit_strokes[i]
        if (st.get("mode") == "text" and not st.get("removed") and self._stroke_visible_for_editing(st)
                and self._point_hits_element(st, x, y)):
            hit = i
            break
    if hit != self._snip_focused_index:
        self._snip_focused_index = hit
        if hit is not None:
            self._tx_sync_from_stroke(self.edit_strokes[hit])
        self._draw_snip_ui()
    return False


# ------------------------------------------------------------------ formatting

_ATTR_RUN = {"color": "color", "font_family": "font", "font_size": "size"}


def _tx_fold_runs(self, stroke):
    """A format that covers ALL the text becomes the box's own setting (so it is what the box opens with next time,
    and what new text typed into it gets), not a per-span override."""
    runs = stroke.get("runs")
    if not runs:
        return stroke
    for attr, rk in _ATTR_RUN.items():
        vals = {r.get(rk) for r in runs if r.get("text", "").strip()}
        if len(vals) == 1 and None not in vals:
            stroke[attr] = vals.pop()
            for r in runs:
                r[rk] = None
    if not any(r.get("color") or r.get("font") or r.get("size") for r in runs):
        stroke.pop("runs", None)
    return stroke


def _focused_text_stroke(self):
    if self.draw_tool != "text" or self._pending_text_widget is not None:
        return None
    fi = self._snip_focused_index
    if fi is None or not (0 <= fi < len(self.edit_strokes)):
        return None
    st = self.edit_strokes[fi]
    return st if st.get("mode") == "text" and not st.get("removed") else None


def _tx_apply_to_focused(self, attr, value):
    """A focused (not open) text box: the setting applies to the whole box."""
    st = _focused_text_stroke(self)
    if st is None:
        return False
    st[attr] = value
    if attr == "text_align":
        st.pop("para_align", None)
    rk = _ATTR_RUN.get(attr)
    if rk and st.get("runs"):
        for r in st["runs"]:
            r[rk] = None
        _tx_fold_runs(self, st)
    self._edit_redo_stack = []
    log.info(f"Text box {self._snip_focused_index}: {attr} -> {value!r} (whole box)")
    self._recompute_baked_image()
    self._draw_snip_ui()
    return True


def _tx_sync_from_stroke(self, stroke):
    """The toolbar shows (and new boxes get) the settings of the box just focused."""
    changed = False
    for attr, key in (("draw_color", "color"), ("text_font_family", "font_family"), ("text_font_size", "font_size"),
                      ("text_bg_fill", "bg_fill"), ("text_align", "text_align")):
        if key in stroke and getattr(self, attr, None) != stroke[key]:
            setattr(self, attr, stroke[key])
            changed = True
    if changed:
        try:
            self.root.after_idle(self.show_edit_toolbar)
        except Exception:
            pass


def _tx_clear_tags(self, prefix):
    tw = self._pending_text_widget
    if tw is None:
        return
    for t in tw.tag_names():
        if t.startswith(prefix):
            tw.tag_remove(t, "1.0", "end")
    self._tp_sig = None


def _tx_whole_box_font(self, kind, value):
    """Font / size changed with nothing selected while typing: the whole box (every span keeps its other attribute)."""
    tw = self._pending_text_widget
    if tw is None:
        return
    if tw.compare("1.0", "<", "end-1c"):
        self._apply_font_or_size_to_span(kind, value, "1.0", "end-1c")
    self._tp_sig = None
    _tx_after_format(self)


def _tx_after_format(self):
    self._tp_sig = None
    self._tx_shown_fmt = None
    try:
        self._pending_text_widget.focus_set()
    except Exception:
        pass


def _fmt_at(self, tw, idx):
    """(family, size, colour) of the character at idx from its tags, None where the box default applies."""
    fam = size = col = None
    for t in tw.tag_names(idx):
        if t.startswith("fnt_"):
            fam, size = self._parse_fnt_tag(t)
        elif t.startswith("col_"):
            col = "#" + t[4:]
    return fam, size, col


def _context_index(tw):
    """The character whose format the cursor 'is in': the one before it, unless that is a line break (then the one
    after it, else the last character before the break) - so a new paragraph continues the previous one's format."""
    if tw.compare("insert", ">", "1.0") and tw.get("insert-1c") != "\n":
        return "insert-1c"
    if tw.compare("insert", "<", "end-1c") and tw.get("insert") != "\n":
        return "insert"
    if tw.compare("insert", ">", "1.0+1c"):
        return "insert-2c"
    return None


def _tx_cursor_tags(self):
    tw = self._pending_text_widget
    if tw is None:
        return ()
    i = _context_index(tw)
    if i is None:
        return ()
    return tuple(t for t in tw.tag_names(i) if t.startswith(("fnt_", "col_", "palign_")))


def _tx_shown(self):
    """(family, size, colour) the toolbar shows: the format at the cursor while typing, else the current settings."""
    tw = self._pending_text_widget
    base = (self.text_font_family, self.text_font_size, self.draw_color, self.text_align)
    if tw is None:
        return base
    try:
        al = _para_align_at(tw, int(tw.index("insert").split(".")[0])) or self.text_align
        i = _context_index(tw)
        if i is None:
            return base[:3] + (al,)
        fam, size, col = _fmt_at(self, tw, i)
        return (fam or base[0], size or base[1], col or base[2], al)
    except Exception:
        return base


def _changed(self):
    """After a key / mouse action: redraw the preview soon and update the toolbar if the format at the cursor changed."""
    self._tp_sig = None
    try:
        fmt = _tx_shown(self)
    except Exception:
        return
    if fmt != getattr(self, "_tx_shown_fmt", None):
        first = getattr(self, "_tx_shown_fmt", None) is None
        self._tx_shown_fmt = fmt
        if not first:
            tw = self._pending_text_widget

            def rebuild():
                if self._pending_text_widget is tw:
                    self.show_edit_toolbar()
                    try:
                        tw.focus_set()
                    except Exception:
                        pass
            self.root.after_idle(rebuild)


# ------------------------------------------------------------------ vim

def _clamp_normal(self):
    """Normal mode sits ON a character: not past the end of a non-empty line."""
    tw = self._pending_text_widget
    if tw.get("insert") in ("\n", "") and tw.compare("insert", ">", "insert linestart"):
        tw.mark_set("insert", "insert-1c")


def _vmove(self, k, delta, content):
    """Offset `delta` visual rows (wrapped rows count) up/down from offset k, keeping the column (goal x)."""
    L = _layout(self)
    if L is None:
        tw = self._pending_text_widget
        try:
            return _off(tw, tw.tk.call("tk::TextUpDownLine", str(tw), delta))
        except tk.TclError:
            return k
    lay = L[0]
    rows = _rows(lay)
    bars = lay["bars"]
    r = _row_of(rows, min(k, len(bars) - 1))
    if self._vim_goal_x is None:
        self._vim_goal_x = bars[min(k, len(bars) - 1)][0]
    t = max(0, min(len(rows) - 1, r + delta))
    if t == r:
        return k
    return min(rows[t][1], key=lambda q: abs(bars[q][0] - self._vim_goal_x))


def _word_fwd(content, k, big, n=1):
    L = len(content)
    for _ in range(n):
        if k >= L:
            break
        c = _cls(content[k], big)
        while k < L and c and _cls(content[k], big) == c:
            k += 1
        while k < L and _cls(content[k], big) == 0:
            k += 1
    return min(k, L)


def _word_back(content, k, big, n=1):
    for _ in range(n):
        k -= 1
        while k > 0 and _cls(content[k], big) == 0:
            k -= 1
        c = _cls(content[k], big) if k >= 0 else 0
        while k > 0 and _cls(content[k - 1], big) == c and c:
            k -= 1
    return max(0, k)


def _word_end(content, k, big, n=1):
    L = len(content)
    for _ in range(n):
        k += 1
        while k < L and _cls(content[k], big) == 0:
            k += 1
        if k >= L:
            return max(0, L - 1)
        c = _cls(content[k], big)
        while k + 1 < L and _cls(content[k + 1], big) == c:
            k += 1
    return k


_MOTIONS = set("hjkl0^$wbeWBEG") | {"Left", "Right", "Up", "Down", "Home", "End", "space", "BackSpace"}


def _motion(self, key, n, content, k, has_count):
    """Target offset (and linewise flag, inclusive flag) of a motion from offset k, or None when key is not a motion."""
    tw = self._pending_text_widget
    ls = _off(tw, _idx(k) + " linestart")
    le = _off(tw, _idx(k) + " lineend")
    vertical = key in ("j", "k", "Up", "Down", "G", "gg")
    if not vertical:
        self._vim_goal_x = None
    if key in ("h", "Left", "BackSpace"):
        return max(ls, k - n), False, False
    if key in ("l", "Right", "space"):
        return min(le, k + n), False, False
    if key in ("j", "Down"):
        return _vmove(self, k, n, content), True, False
    if key in ("k", "Up"):
        return _vmove(self, k, -n, content), True, False
    if key in ("0", "Home"):
        return ls, False, False
    if key == "^":
        q = ls
        while q < le and content[q] in " \t":
            q += 1
        return q, False, False
    if key in ("$", "End"):
        if n > 1:
            for _ in range(n - 1):
                nxt = _off(tw, _idx(le) + "+1c")
                le = _off(tw, _idx(nxt) + " lineend")
        return le, False, False
    if key == "w":
        return _word_fwd(content, k, False, n), False, False
    if key == "W":
        return _word_fwd(content, k, True, n), False, False
    if key == "b":
        return _word_back(content, k, False, n), False, False
    if key == "B":
        return _word_back(content, k, True, n), False, False
    if key == "e":
        return _word_end(content, k, False, n), False, True
    if key == "E":
        return _word_end(content, k, True, n), False, True
    if key == "G":
        if has_count:
            return _off(tw, f"{n}.0"), True, False
        return len(content), True, False
    if key == "gg":
        return (_off(tw, f"{n}.0") if has_count else 0), True, False
    return None


def _line_span(tw, a, b):
    """Offsets [start, end) of the whole logical lines from offset a to b, including the line break after them."""
    lo, hi = sorted((a, b))
    s = _off(tw, _idx(lo) + " linestart")
    e = _off(tw, _idx(hi) + " lineend")
    total = len(_text(tw))
    if e < total:
        e += 1
    elif s > 0:
        s -= 1                     # last line: take the break before it instead
    return s, e


def _register(self, text, linewise=False):
    self.snippy_register = {"kind": "text_plain", "text": text, "linewise": linewise}


def _edit_sep(tw):
    try:
        tw.edit_separator()
    except tk.TclError:
        pass


def _operate(self, op, a, b, linewise):
    """d / c / y over offsets [a, b) (linewise: whole lines)."""
    tw = self._pending_text_widget
    lines_text = None
    if linewise:
        lo, hi = sorted((a, b))
        lines_text = tw.get(_idx(lo) + " linestart", _idx(hi) + " lineend") + "\n"   # what p / P puts back
        a, b = _line_span(tw, a, b)
    a, b = sorted((a, b))
    seg = tw.get(_idx(a), _idx(b))
    if lines_text is not None:
        seg_reg = lines_text
    else:
        seg_reg = seg
    if op == "y":
        _register(self, seg_reg, linewise)
        tw.mark_set("insert", _idx(a))
        log.info(f"Vim y: {len(seg)} character(s) -> snippy register")
        return
    _edit_sep(tw)
    if op in ("d", "c"):
        _register(self, seg_reg, linewise)
    if op == "c" and linewise:
        # cc / cj: keep one empty line to type on
        keep_nl = seg.endswith("\n")
        tw.delete(_idx(a), _idx(b))
        if keep_nl:
            tw.insert(_idx(a), "\n")
        tw.mark_set("insert", _idx(a))
    else:
        tw.delete(_idx(a), _idx(b))
        tw.mark_set("insert", _idx(a))
    _edit_sep(tw)
    if op == "c":
        self._vim_enter_insert()
    else:
        if linewise:
            tw.mark_set("insert", "insert linestart")
        _clamp_normal(self)


def _insert_typed(self, tw, ch):
    """Insert-mode typing: the new character takes the format of the text it is typed into."""
    try:
        if tw.tag_ranges("sel"):
            tw.delete("sel.first", "sel.last")
    except tk.TclError:
        pass
    tags = _tx_cursor_tags(self) + ("align",)
    tw.insert("insert", ch, tags)
    tw.see("insert")


def vim_on_key(self, event):
    tw = self._pending_text_widget
    if tw is None:
        return None
    mode = getattr(self, "text_vim_mode", "insert")
    ks = event.keysym
    ch = event.char or ""
    ctrl = bool(event.state & 0x4)
    shift = bool(event.state & 0x1)
    try:
        r = _vim_key(self, tw, mode, ks, ch, ctrl, shift)
    except Exception:
        log.exception(f"text box: key {ks!r} failed (non-fatal)")
        r = "break"
    _changed(self)
    return r


def _vim_key(self, tw, mode, ks, ch, ctrl, shift):
    # ---------------- Insert mode
    if mode == "insert":
        if ks in ("Up", "Down"):
            k = _off(tw, "insert")
            content = _text(tw)
            t = _vmove(self, k, -1 if ks == "Up" else 1, content)
            if shift:
                try:
                    a, b = _off(tw, "sel.first"), _off(tw, "sel.last")
                    anchor = a if k == b else b
                except tk.TclError:
                    anchor = k
                tw.tag_remove("sel", "1.0", "end")
                lo, hi = sorted((anchor, t))
                if hi > lo:
                    tw.tag_add("sel", _idx(lo), _idx(hi))
            else:
                tw.tag_remove("sel", "1.0", "end")
            tw.mark_set("insert", _idx(t))
            return "break"
        self._vim_goal_x = None
        if ctrl:
            if ks in ("z", "Z"):
                try:
                    (tw.edit_redo if shift else tw.edit_undo)()
                except tk.TclError:
                    pass
                return "break"
            if ks == "y":
                try:
                    tw.edit_redo()
                except tk.TclError:
                    pass
                return "break"
            return None                      # Ctrl+A/E/C/V/X/arrows ... : the text widget's own bindings
        if ch and ch.isprintable() and len(ch) == 1:
            _insert_typed(self, tw, ch)
            return "break"
        return None

    # ---------------- Normal / Visual
    if ctrl:
        if ks == "r":
            try:
                tw.edit_redo()
            except tk.TclError:
                pass
            _clamp_normal(self)
            self._vim_update_block_cursor()
            return "break"
        if ks in ("a", "e"):
            tw.mark_set("insert", "insert linestart" if ks == "a" else "insert lineend")
            _after_move(self, tw)
            return "break"
        return None
    key = ks if ks in ("Left", "Right", "Up", "Down", "Home", "End", "BackSpace", "space") else ch
    if not key:
        return None if ks in ("Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R") else "break"
    pend = self._vim_pending
    # r<char>: replace
    if pend == "r":
        self._vim_pending = ""
        if mode == "normal" and len(key) == 1 and tw.get("insert") not in ("\n", ""):
            n = max(1, int(self._vim_count or 1))
            self._vim_count = ""
            _edit_sep(tw)
            end = min(_off(tw, "insert lineend"), _off(tw, "insert") + n)
            k = _off(tw, "insert")
            tags = tw.tag_names("insert")
            tw.delete("insert", _idx(end))
            tw.insert(_idx(k), key * (end - k), tags)
            tw.mark_set("insert", _idx(end - 1))
            _edit_sep(tw)
        self._vim_update_block_cursor()
        return "break"
    # counts
    if key.isdigit() and not (key == "0" and not self._vim_count) and pend != "g":
        self._vim_count += key
        return "break"
    has_count = bool(self._vim_count)
    n = max(1, int(self._vim_count or 1))
    content = _text(tw)
    k = _off(tw, "insert")
    # g prefix
    if pend in ("g", "dg", "cg", "yg"):
        self._vim_pending = pend[:-1]
        if key == "g":
            key = "gg"
        else:
            self._vim_pending = ""
            self._vim_count = ""
            return "break"
    elif key == "g":
        self._vim_pending = pend + "g"
        return "break"
    op = self._vim_pending if self._vim_pending in ("d", "c", "y") else ""

    # ---- motions (also as operator targets)
    m = _motion(self, key, n, content, k, has_count) if (key in _MOTIONS or key == "gg") else None
    if m is not None:
        t, linewise, inclusive = m
        self._vim_count = ""
        if op:
            self._vim_pending = ""
            if key in ("w", "W") and op == "c":         # cw behaves like ce (vim)
                t2 = _word_end(content, k - 1, key == "W", n) + 1
                t, inclusive = min(t2, len(content)), False
            b = t + 1 if inclusive and t >= k else t
            a = k if t >= k else t
            if t < k:
                b = k
            _operate(self, op, a, b, linewise)
            _after_move(self, tw, keep_goal=False)
            return "break"
        if mode == "normal" and key in ("$", "End"):
            tw.mark_set("insert", _idx(t))
            _clamp_normal(self)
        else:
            tw.mark_set("insert", _idx(min(t, len(content))))
        _after_move(self, tw, keep_goal=key in ("j", "k", "Up", "Down"))
        return "break"

    # ---- operators
    if key in ("d", "c", "y") and mode == "normal":
        if op == key:                                   # dd cc yy
            self._vim_pending = ""
            cnt = n
            self._vim_count = ""
            line = int(tw.index("insert").split(".")[0])
            last = int(tw.index("end-1c").split(".")[0])
            end_line = min(last, line + cnt - 1)
            _operate(self, key, _off(tw, f"{line}.0"), _off(tw, f"{end_line}.0"), True)
            _after_move(self, tw)
            return "break"
        self._vim_pending = key
        return "break"
    self._vim_pending = ""
    cnt = n
    self._vim_count = ""

    if mode in ("visual", "visual_line"):
        return _visual_key(self, tw, mode, key, cnt)

    # ---- Normal mode commands
    if key == "i":
        self._vim_enter_insert()
    elif key == "a":
        if tw.get("insert") not in ("\n", ""):
            tw.mark_set("insert", "insert+1c")
        self._vim_enter_insert()
    elif key == "I":
        tw.mark_set("insert", "insert linestart")
        self._vim_enter_insert()
    elif key == "A":
        tw.mark_set("insert", "insert lineend")
        self._vim_enter_insert()
    elif key in ("o", "O"):
        _edit_sep(tw)
        if key == "o":
            tw.mark_set("insert", "insert lineend")
            tw.insert("insert", "\n")
        else:
            tw.mark_set("insert", "insert linestart")
            tw.insert("insert", "\n")
            tw.mark_set("insert", "insert-1c")
        self._vim_enter_insert()
    elif key in ("x", "X"):
        _edit_sep(tw)
        if key == "x":
            end = min(_off(tw, "insert lineend"), k + cnt)
            if end > k:
                tw.delete(_idx(k), _idx(end))
        else:
            start = max(_off(tw, "insert linestart"), k - cnt)
            if start < k:
                tw.delete(_idx(start), _idx(k))
        _edit_sep(tw)
        _clamp_normal(self)
    elif key in ("D", "C"):
        _operate(self, "d" if key == "D" else "c", k, _off(tw, "insert lineend"), False)
    elif key in ("s", "S"):
        if key == "s":
            _operate(self, "c", k, min(_off(tw, "insert lineend"), k + cnt), False)
        else:
            line = int(tw.index("insert").split(".")[0])
            _operate(self, "c", _off(tw, f"{line}.0"), _off(tw, f"{line}.0"), True)
    elif key == "Y":
        line = int(tw.index("insert").split(".")[0])
        _operate(self, "y", _off(tw, f"{line}.0"), _off(tw, f"{line + cnt - 1}.0"), True)
        tw.mark_set("insert", _idx(k))
    elif key in ("p", "P"):
        _paste(self, tw, key == "p", cnt)
    elif key == "u":
        for _ in range(cnt):
            try:
                tw.edit_undo()
            except tk.TclError:
                break
        _clamp_normal(self)
    elif key == "J":
        _edit_sep(tw)
        for _ in range(max(1, cnt)):
            le = tw.index("insert lineend")
            if tw.compare(le, ">=", "end-1c"):
                break
            nxt = tw.index(f"{le}+1c")
            q = nxt
            while tw.get(q) in (" ", "\t"):
                q = tw.index(f"{q}+1c")
            tw.delete(le, q)
            tw.insert(le, " ")
            tw.mark_set("insert", le)
        _edit_sep(tw)
    elif key == "~":
        _edit_sep(tw)
        end = min(_off(tw, "insert lineend"), k + cnt)
        seg = tw.get(_idx(k), _idx(end))
        for i, c in enumerate(seg):
            q = _idx(k + i)
            tags = tw.tag_names(q)
            tw.delete(q, f"{q}+1c")
            tw.insert(q, c.swapcase(), tags)
        tw.mark_set("insert", _idx(min(end, max(k, _off(tw, "insert lineend") - 1))))
        _edit_sep(tw)
    elif key == "r":
        self._vim_pending = "r"
        self._vim_count = str(cnt) if cnt > 1 else ""
    elif key == "v":
        self._vim_enter_visual(linewise=False)
        return "break"
    elif key == "V":
        self._vim_enter_visual(linewise=True)
        return "break"
    else:
        return "break"
    if self.text_vim_mode == "normal":
        _clamp_normal(self)
        self._vim_update_block_cursor()
    return "break"


def _after_move(self, tw, keep_goal=True):
    if not keep_goal:
        self._vim_goal_x = None
    tw.see("insert")
    if self.text_vim_mode in ("visual", "visual_line"):
        self._vim_update_visual_selection()
    elif self.text_vim_mode == "normal":
        _clamp_normal(self)
        self._vim_update_block_cursor()


def _sel_offsets(self, tw, mode):
    a = _off(tw, self._vim_visual_anchor)
    c = _off(tw, "insert")
    lo, hi = sorted((a, c))
    if mode == "visual_line":
        return _line_span(tw, lo, hi) + (True,)
    return lo, min(hi + 1, len(_text(tw))), False


def _visual_key(self, tw, mode, key, cnt):
    if key == "v":
        if mode == "visual":
            self._vim_enter_normal()
        else:
            self.text_vim_mode = "visual"
            self._vim_update_visual_selection()
        return "break"
    if key == "V":
        if mode == "visual_line":
            self._vim_enter_normal()
        else:
            self.text_vim_mode = "visual_line"
            self._vim_update_visual_selection()
        return "break"
    if key == "o":
        cur = tw.index("insert")
        tw.mark_set("insert", self._vim_visual_anchor)
        self._vim_visual_anchor = cur
        self._vim_update_visual_selection()
        return "break"
    a, b, linewise = _sel_offsets(self, tw, mode)
    if key in ("d", "x", "X", "D"):
        seg = tw.get(_idx(a), _idx(b))
        _edit_sep(tw)
        if key != "x":
            _register(self, seg, linewise)
        tw.delete(_idx(a), _idx(b))
        _edit_sep(tw)
        tw.mark_set("insert", _idx(a))
        self._vim_enter_normal()
        _clamp_normal(self)
        self._vim_update_block_cursor()
        log.info(f"Vim visual {key}: {len(seg)} character(s)")
        return "break"
    if key in ("c", "s", "S", "C"):
        seg = tw.get(_idx(a), _idx(b))
        _register(self, seg, linewise)
        _edit_sep(tw)
        tw.delete(_idx(a), _idx(b))
        if linewise:
            tw.insert(_idx(a), "\n")
        tw.mark_set("insert", _idx(a))
        self._vim_enter_insert()
        return "break"
    if key in ("y", "Y"):
        seg = tw.get(_idx(a), _idx(b))
        _register(self, seg, linewise)
        tw.mark_set("insert", _idx(a))
        self._vim_enter_normal()
        _clamp_normal(self)
        self._vim_update_block_cursor()
        log.info(f"Vim visual y: {len(seg)} character(s) -> snippy register")
        return "break"
    if key in ("~", "u", "U"):
        _edit_sep(tw)
        for i in range(a, b):
            q = _idx(i)
            c = tw.get(q)
            nc = c.swapcase() if key == "~" else (c.lower() if key == "u" else c.upper())
            if nc != c:
                tags = tw.tag_names(q)
                tw.delete(q, f"{q}+1c")
                tw.insert(q, nc, tags)
        _edit_sep(tw)
        tw.mark_set("insert", _idx(a))
        self._vim_enter_normal()
        self._vim_update_block_cursor()
        return "break"
    if key in ("p", "P"):
        reg = getattr(self, "snippy_register", None) or {}
        if reg.get("kind") == "text_plain":
            _edit_sep(tw)
            tw.delete(_idx(a), _idx(b))
            tw.insert(_idx(a), reg["text"])
            _edit_sep(tw)
        self._vim_enter_normal()
        self._vim_update_block_cursor()
        return "break"
    if key in ("i", "a", "I", "A"):
        tw.mark_set("insert", _idx(a if key in ("i", "I") else b))
        self._vim_enter_insert()
        return "break"
    return "break"


def _paste(self, tw, after, cnt):
    reg = getattr(self, "snippy_register", None) or {}
    if reg.get("kind") != "text_plain":
        self._paste_error("Nothing text-like in the snippy register to paste here.")
        return
    text = reg["text"] * max(1, cnt)
    _edit_sep(tw)
    if reg.get("linewise"):
        body = text if text.endswith("\n") else text + "\n"
        if after:
            le = tw.index("insert lineend")
            if tw.compare(le, ">=", "end-1c"):
                tw.insert(le, "\n" + body.rstrip("\n"))
                tw.mark_set("insert", f"{le}+1c")
            else:
                tw.insert(f"{le}+1c", body)
                tw.mark_set("insert", f"{le}+1c")
        else:
            ls = tw.index("insert linestart")
            tw.insert(ls, body)
            tw.mark_set("insert", ls)
    else:
        pos = "insert+1c" if after and tw.get("insert") not in ("\n", "") else "insert"
        p0 = tw.index(pos)
        tw.insert(p0, text)
        tw.mark_set("insert", f"{p0}+{len(text) - 1}c" if text else p0)
    _edit_sep(tw)
    log.info(f"Vim paste: {len(text)} character(s)")


def _vim_clamp_normal(self):
    if self._pending_text_widget is not None:
        _clamp_normal(self)


# ------------------------------------------------------------------ alignment per paragraph

_ALIGNS = ("left", "center", "right")


def _ensure_align_tags(tw):
    for a in _ALIGNS:
        tw.tag_configure("palign_" + a, justify=a)


def _para_align_at(tw, line):
    """Alignment tag of paragraph (logical line) `line` - any character of it carries it - or None (box default)."""
    for t in tw.tag_names(f"{line}.0"):
        if t.startswith("palign_"):
            return t[7:]
    rng = tw.tag_nextrange
    for a in _ALIGNS:
        r = rng("palign_" + a, f"{line}.0", f"{line}.end")
        if r:
            return a
    return None


def _tx_set_para_align(self, choice):
    tw = self._pending_text_widget
    _ensure_align_tags(tw)
    try:
        a, b = tw.index("sel.first"), tw.index("sel.last")
    except tk.TclError:
        a = b = tw.index("insert")
    l1, l2 = int(a.split(".")[0]), int(b.split(".")[0])
    for line in range(l1, l2 + 1):
        for x in _ALIGNS:
            tw.tag_remove("palign_" + x, f"{line}.0", f"{line}.end+1c")
        tw.tag_add("palign_" + choice, f"{line}.0", f"{line}.end+1c")
    log.info(f"Text: paragraphs {l1}-{l2} aligned {choice}")
    self._tp_sig = None
    self._tx_shown_fmt = None


def _tx_store_para_align(self, stroke):
    """Read the paragraphs' alignment out of the open box into stroke["para_align"]; all the same -> the box's own."""
    tw = self._pending_text_widget
    stroke.pop("para_align", None)
    if tw is None:
        return stroke
    try:
        n = int(tw.index("end-1c").split(".")[0])
        al = [_para_align_at(tw, i) for i in range(1, n + 1)]
    except tk.TclError:
        return stroke
    texty = [a or stroke.get("text_align", "left") for i, a in enumerate(al) if tw.get(f"{i + 1}.0", f"{i + 1}.end").strip()]
    if not any(al):
        return stroke
    if texty and len(set(texty)) == 1:
        stroke["text_align"] = texty[0]
        return stroke
    stroke["para_align"] = al
    return stroke


def _tx_load_para_align(self, stroke):
    tw = self._pending_text_widget
    pa = stroke.get("para_align")
    if tw is None or not pa:
        return
    _ensure_align_tags(tw)
    for i, a in enumerate(pa):
        if a in _ALIGNS:
            tw.tag_add("palign_" + a, f"{i + 1}.0", f"{i + 1}.end+1c")


def install(cls):
    for name, fn in {
        "_vim_on_key": vim_on_key, "_vim_clamp_normal": _vim_clamp_normal,
        "_tx_mouse_press": _tx_mouse_press, "_tx_mouse_drag": _tx_mouse_drag, "_tx_double_in_box": _tx_double_in_box,
        "_tx_rmove_press": _tx_rmove_press, "_tx_rmove_drag": _tx_rmove_drag, "_tx_rmove_release": _tx_rmove_release,
        "_tx_write_press": _tx_write_press, "_tx_fold_runs": _tx_fold_runs, "_tx_apply_to_focused": _tx_apply_to_focused,
        "_tx_sync_from_stroke": _tx_sync_from_stroke, "_tx_clear_tags": _tx_clear_tags,
        "_tx_whole_box_font": _tx_whole_box_font, "_tx_set_para_align": _tx_set_para_align,
        "_tx_store_para_align": _tx_store_para_align, "_tx_load_para_align": _tx_load_para_align, "_tx_after_format": _tx_after_format, "_tx_shown": _tx_shown,
    }.items():
        setattr(cls, name, fn)
