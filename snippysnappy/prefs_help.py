# snippysnappy v1.0.5
"""
Settings and Help windows.

Settings: every simple setting of constants.py (on/off, numbers, text, choices), grouped, searchable, with the
comment from constants.py as its description.
    Apply  - this snippysnappy process uses the new values now (nothing is written; some settings only show in new
             windows / the next start - marked "new windows")
    Save   - Apply, then write the changed values into ~/.config/snippysnappy/config.py (an existing line for the name -
             also a commented template line - is replaced in place, comments kept; a backup config.py.bak is made)
    Close  - close; values not applied are dropped (Esc does the same)
Help: a window with pages (Overview, Screenshot, Record, Open & edit, Window & toolbar, Edit tools, Text tool,
Extract text, Film editor, Tray & bars, Keys, Settings), the Keys page generated from the real leader key tree.
"""
import io
import re
import sys
import tokenize
import tkinter as tk
from pathlib import Path

from .logging_setup import log

BG, FG, DIM, ACCENT, FIELD = "#222222", "#eeeeee", "#999999", "#00b4ff", "#333333"

_SKIP = re.compile(r"VERSION|^INSTALL|_PATH$|_DIR$|^ICON_SIZES$")
_GROUPS = [
    ("Text extraction", ("OCR",)),
    ("Capture & window", ("CAPTURE", "WINDOW", "WAYLAND", "VIEWPORT", "TOOLBAR", "MIN", "MAX", "MONITOR", "DELAY",
                          "EXIT", "BACKUP", "SELECT", "HANDLE", "AUTO", "IMAGE", "NEW", "NIL", "SCREENSHOT")),
    ("Edit tools", ("TEXT", "SHAPE", "SPRAY", "EDIT", "SNIP", "ALIGN", "MAGNIFIER", "MEASURE", "PEN", "HIGHLIGHT",
                    "PALETTE", "BRUSH", "ERASER", "PIN")),
    ("Recording & audio", ("RECORD", "AUDIO", "SILENCE", "FPS")),
    ("Film editor", ("FILM", "VIDEO", "PREVIEW")),
    ("Saving & files", ("SLOPPY", "SLOP", "SNIPPYSNAPS", "SNIPPYTEXT", "SNIPPYFILMS", "SNIPTEXT", "TEMP", "SAVE",
                        "COPY", "ALSO")),
    ("Messages & tooltips", ("NOTIFY", "TOOLTIP", "TOOLTIPS", "WARN", "CONFIRM", "TOAST")),
    ("Tray & keys", ("TRAY", "LEADER")),
    ("Logging", ("LOG",)),
]
# read once at import by the module that uses them: changing these needs a new window or a restart
_NEEDS_RESTART = re.compile(r"^(LOG_|TRAY_|LEADER_|WAYLAND_|TEMP)")


def _group_of(name):
    head = name.split("_", 1)[0]
    if name.startswith("DEFAULT_"):
        head = name.split("_", 2)[1] if name.count("_") >= 2 else "DEFAULT"
    for title, prefixes in _GROUPS:
        if head in prefixes:
            return title
    return "General"


def _line_comment(line):
    try:
        for tok in tokenize.generate_tokens(io.StringIO(line).readline):
            if tok.type == tokenize.COMMENT:
                return tok.string.lstrip("#").strip(), tok.start[1]
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass
    return "", None


def settings_catalog():
    """[(name, value, description, options-or-None, group)] for every simple top-level setting of constants.py."""
    from . import constants as C
    try:
        lines = Path(C.__file__).read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    out, seen = [], set()
    i = 0
    while i < len(lines):
        m = re.match(r"^([A-Z][A-Z0-9_]*)\s*=", lines[i])
        if not m:
            i += 1
            continue
        name = m.group(1)
        desc, _ = _line_comment(lines[i])
        j = i + 1
        while j < len(lines) and re.match(r"^\s+#", lines[j]):          # indented comment lines continue it
            desc += " " + lines[j].strip().lstrip("#").strip()
            j += 1
        i = j
        if name in seen or _SKIP.search(name) or not hasattr(C, name):
            continue
        val = getattr(C, name)
        if type(val) not in (bool, int, float, str):
            continue
        seen.add(name)
        opts = None
        if isinstance(val, str):
            q = re.findall(r'"([^"\n]{1,40})"', desc)
            if val in q and len(set(q)) >= 2:
                opts = list(dict.fromkeys(q))
        out.append((name, val, desc.strip(), opts, _group_of(name)))
    return out


def apply_setting(name, value):
    """Set a setting for this process: constants and every snippysnappy module that copied it (from .constants import *)."""
    from . import constants as C
    old = getattr(C, name, None)
    setattr(C, name, value)
    n = 0
    for mname, mod in list(sys.modules.items()):
        if mod is None or mod is C or not mname.startswith("snippysnappy"):
            continue
        try:
            if name in vars(mod) and vars(mod)[name] == old:
                setattr(mod, name, value)
                n += 1
        except Exception:
            pass
    log.info(f"Settings: {name} = {value!r} (this process; {n} module copies updated)")


def save_settings(values):
    """Write {name: value} into config.py: replace the line for the name (a commented template line counts), keep its
    comment; append the rest. A backup config.py.bak is written first."""
    from .user_config import CONFIG_PATH, _ensure_config_file_exists
    _ensure_config_file_exists()
    try:
        text = CONFIG_PATH.read_text(encoding="utf-8")
    except OSError:
        text = ""
    try:
        CONFIG_PATH.with_suffix(".py.bak").write_text(text, encoding="utf-8")
    except OSError:
        pass
    lines = text.splitlines()
    added = []
    for name, value in values.items():
        new = f"{name} = {value!r}"
        done = False
        for pat in (rf"^{re.escape(name)}\s*=", rf"^#\s*{re.escape(name)}\s*="):
            for k, line in enumerate(lines):
                if re.match(pat, line):
                    body = line.lstrip("#").lstrip() if line.startswith("#") else line
                    comment, _ = _line_comment(body)
                    lines[k] = new + (f"   # {comment}" if comment else "")
                    done = True
                    break
            if done:
                break
        if not done:
            added.append(new)
    if added:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append("# ---- set in the Settings window ----")
        lines += added
    CONFIG_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log.info(f"Settings: saved {len(values)} value(s) to {CONFIG_PATH}")
    return CONFIG_PATH


def _single(owner, key):
    """One window of a kind per process: raise it if it is already open."""
    reg = _single.__dict__.setdefault("reg", {})
    w = reg.get(key)
    try:
        if w is not None and w.winfo_exists():
            w.deiconify()
            w.attributes("-topmost", True)
            w.lift()
            w.focus_force()
            return None
    except tk.TclError:
        pass
    win = tk.Toplevel(owner, bg=BG)
    reg[key] = win
    try:
        win.attributes("-topmost", True)     # picture windows are always on top: this one must be above them
    except tk.TclError:
        pass
    try:
        from .icon import _load_app_icon, apply_app_icon
        win._icon = _load_app_icon()
        apply_app_icon(win, win._icon)
    except Exception:
        pass
    return win


# ============================================================================ Settings window

class SettingsWindow:
    def __init__(self, owner):
        win = _single(owner, "settings")
        if win is None:
            return
        self.win = win
        win.title("snippysnappy - Settings")
        win.geometry("900x600")
        win.minsize(640, 360)
        self.catalog = settings_catalog()
        self.vars = {}          # name -> (tk var, type, original value)
        self.applied = {}       # name -> value applied in this window (for Save)
        self.labels, self.traced = {}, set()
        top = tk.Frame(win, bg=BG)
        top.pack(side="top", fill="x", padx=8, pady=(8, 4))
        tk.Label(top, text="Search", fg=FG, bg=BG).pack(side="left")
        self.q = tk.StringVar()
        e = tk.Entry(top, textvariable=self.q, bg=FIELD, fg=FG, insertbackground=FG, relief="flat", width=30)
        e.pack(side="left", padx=6)
        self.q.trace_add("write", lambda *a: self._fill())
        self.status = tk.Label(top, text="", fg=DIM, bg=BG, anchor="e")
        self.status.pack(side="right")
        mid = tk.Frame(win, bg=BG)
        mid.pack(side="top", fill="both", expand=True, padx=8)
        self.groups = tk.Listbox(mid, bg=FIELD, fg=FG, selectbackground=ACCENT, selectforeground="black",
                                 relief="flat", highlightthickness=0, width=22, exportselection=False)
        self.groups.pack(side="left", fill="y", pady=4)
        names = ["All"] + sorted({g for *_, g in self.catalog}, key=lambda g: [t for t, _ in _GROUPS].index(g)
                                                                     if g in [t for t, _ in _GROUPS] else 99)
        for g in names:
            self.groups.insert("end", g)
        self.groups.selection_set(0)
        self.groups.bind("<<ListboxSelect>>", lambda e: self._fill())
        wrap = tk.Frame(mid, bg=BG)
        wrap.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=4)
        self.cv = tk.Canvas(wrap, bg=BG, highlightthickness=0)
        sb = tk.Scrollbar(wrap, orient="vertical", command=self.cv.yview)
        self.cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.cv.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self.cv, bg=BG)
        self._body_id = self.cv.create_window(0, 0, anchor="nw", window=self.body)
        self.body.bind("<Configure>", lambda e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self.cv.bind("<Configure>", lambda e: self.cv.itemconfigure(self._body_id, width=e.width))
        for w in (self.cv, self.body):
            w.bind("<Button-4>", lambda e: self.cv.yview_scroll(-3, "units"))
            w.bind("<Button-5>", lambda e: self.cv.yview_scroll(3, "units"))
        bot = tk.Frame(win, bg=BG)
        bot.pack(side="bottom", fill="x", padx=8, pady=8)
        tk.Label(bot, text="Apply: this session only.  Save: also into config.py.  Close: drop what is not applied.",
                 fg=DIM, bg=BG).pack(side="left")
        tk.Button(bot, text="Close", command=self.close).pack(side="right", padx=3)
        tk.Button(bot, text="Save", command=self.save).pack(side="right", padx=3)
        tk.Button(bot, text="Apply", command=self.apply).pack(side="right", padx=3)
        win.bind("<Escape>", lambda e: self.close())
        win.protocol("WM_DELETE_WINDOW", self.close)
        self._fill()
        e.focus_set()

    # ---- rows
    def _fill(self):
        for c in self.body.winfo_children():
            c.destroy()
        sel = self.groups.curselection()
        group = self.groups.get(sel[0]) if sel else "All"
        q = self.q.get().strip().lower()
        shown = 0
        last_group = None
        for name, val, desc, opts, g in self.catalog:
            if group != "All" and g != group:
                continue
            if q and q not in name.lower() and q not in desc.lower():
                continue
            if group == "All" and g != last_group:
                tk.Label(self.body, text=g, fg=ACCENT, bg=BG, font=("TkDefaultFont", 11, "bold"), anchor="w").pack(
                    fill="x", pady=(10, 2))
                last_group = g
            self._row(name, val, desc, opts)
            shown += 1
        self.status.config(text=f"{shown} setting(s)")
        self.cv.yview_moveto(0)

    def _cur(self, name, default):
        if name in self.vars:
            var, typ, orig = self.vars[name]
            try:
                return self._read(var, typ)
            except ValueError:
                return default
        from . import constants as C
        return getattr(C, name, default)

    def _row(self, name, val, desc, opts):
        from . import constants as C
        cur = self._cur(name, getattr(C, name, val))
        row = tk.Frame(self.body, bg=BG)
        row.pack(fill="x", pady=2)
        line = tk.Frame(row, bg=BG)
        line.pack(fill="x")
        typ = type(val)
        lab = tk.Label(line, text=name, fg=FG, bg=BG, anchor="w", width=34, font=("TkFixedFont", 9))
        lab.pack(side="left")
        if name in self.vars:
            var = self.vars[name][0]
        elif typ is bool:
            var = tk.BooleanVar(value=bool(cur))
        else:
            var = tk.StringVar(value=str(cur))
        if name not in self.vars:
            self.vars[name] = (var, typ, getattr(C, name, val))
        if typ is bool:
            tk.Checkbutton(line, variable=var, bg=BG, activebackground=BG, selectcolor=FIELD, fg=FG).pack(side="left")
        elif opts:
            mb = tk.OptionMenu(line, var, *opts)
            mb.config(bg=FIELD, fg=FG, activebackground="#444444", highlightthickness=0, relief="flat", width=14)
            mb.pack(side="left")
        else:
            tk.Entry(line, textvariable=var, bg=FIELD, fg=FG, insertbackground=FG, relief="flat",
                     width=12 if typ in (int, float) else 34).pack(side="left")
        if _NEEDS_RESTART.match(name):
            tk.Label(line, text="new windows", fg=DIM, bg=BG).pack(side="left", padx=6)

        self.labels[name] = lab

        def mark(*_a, n=name):
            l = self.labels.get(n)
            try:
                if l is None or not l.winfo_exists():
                    return
                try:
                    changed = self._read(self.vars[n][0], self.vars[n][1]) != getattr(C, n)
                except ValueError:
                    l.config(fg="#ff4444")
                    return
                l.config(fg=ACCENT if changed else FG)
            except tk.TclError:
                pass
        if name not in self.traced:          # one watcher per setting, it finds the row's current label
            var.trace_add("write", mark)
            self.traced.add(name)
        mark()
        if desc:
            tk.Label(row, text=desc, fg=DIM, bg=BG, anchor="w", justify="left", wraplength=560).pack(fill="x", padx=(16, 0))
        for w in (row, line, lab):
            w.bind("<Button-4>", lambda e: self.cv.yview_scroll(-3, "units"))
            w.bind("<Button-5>", lambda e: self.cv.yview_scroll(3, "units"))

    @staticmethod
    def _read(var, typ):
        v = var.get()
        if typ is bool:
            return bool(v)
        if typ is int:
            return int(float(str(v).strip()))
        if typ is float:
            return float(str(v).strip())
        return str(v)

    # ---- buttons
    def _changes(self):
        from . import constants as C
        out, bad = {}, []
        for name, (var, typ, _orig) in self.vars.items():
            try:
                v = self._read(var, typ)
            except ValueError:
                bad.append(name)
                continue
            if v != getattr(C, name):
                out[name] = v
        return out, bad

    def apply(self):
        ch, bad = self._changes()
        for n, v in ch.items():
            apply_setting(n, v)
            self.applied[n] = v
        self.status.config(text=(f"applied {len(ch)}" if ch else "nothing changed")
                           + (f" - not a number: {', '.join(bad)}" if bad else ""))
        self._fill()
        return bad

    def save(self):
        bad = self.apply()
        if bad:
            return
        if not self.applied:
            self.status.config(text="nothing to save")
            return
        try:
            path = save_settings(self.applied)
            self.status.config(text=f"saved {len(self.applied)} to {path}")
            self.applied = {}
        except Exception as e:
            log.exception("Settings: save failed")
            self.status.config(text=f"save failed: {e}")

    def close(self):
        try:
            self.win.destroy()
        except tk.TclError:
            pass


def open_settings(owner):
    try:
        SettingsWindow(owner)
    except Exception:
        log.exception("Settings window failed")


# ============================================================================ Help window

def _keys_page():
    from .leader import build_tree, leader_sequence
    from . import constants as C
    lk = getattr(C, "LEADER_KEY", "backslash")
    out = [f"Leader key: {lk}  (LEADER_KEY in Settings). Press it, then the keys below. Esc cancels, Backspace goes up.\n"]

    def walk(node, prefix, depth):
        for k, ch in (node.get("keys") or {}).items():
            out.append("    " * depth + f"{prefix + k:<8} {ch.get('label', '')}")
            if "keys" in ch:
                walk(ch, prefix + k, depth + 1)
    for kind, title in (("image", "Picture windows"), ("film", "Film windows")):
        out.append(title)
        walk(build_tree(kind, getattr(C, "LEADER_BINDINGS", {})), "", 1)
        out.append("")
    out.append("Window keys: Ctrl+C copy, Ctrl+S sloppy save, Ctrl+Shift+S save, Ctrl+E edit, Ctrl+T extract text, "
               "Ctrl+U undo, Esc: one step back (cancel / undo / leave).")
    return "\n".join(out)


HELP_PAGES = [
    ("Overview", """snippysnappy takes screenshots and screen recordings, lets you mark them up, pull text out of them, pin them on the desktop and edit recordings.

Run it from a launcher or a key binding:
    snippysnappy            drag a region of the screen
    snippysnappy -w         click a window
    snippysnappy -f         the whole monitor
    snippysnappy -r         record instead (same -w / -f), run it again to stop
    snippysnappy -o FILE    open a picture (-ro FILE: a recording); 'prompt' instead of FILE opens a picker
    snippysnappy -n         blank canvas
    snippysnappy -d [SEC]   delay before the capture
    snippysnappy -u         update to the latest release

Every capture opens in a window with a toolbar: Copy, Save, Edit, Tools, Redo / monitor, Cancel. The pages on the left go through each part. snippysnappy --help lists every option."""),
    ("Screenshot", """Region (no option): the screen freezes, drag a rectangle; the handles adjust it afterwards, inside the window too.
Window (-w): click a window, Esc cancels.
Full screen (-f): the monitor under the pointer; with several monitors a dropdown in the toolbar switches.
Delay (-d SECONDS, or -d prompt to ask): you pick the region / window first, then the countdown runs with the screen live; the picture is taken at the end. Esc cancels.

After the capture:
    Copy     copies the picture (Also save / Also exit next to it do what they say)
    Save     Save (name it), Sloppy Save (straight into the sloppysnaps folder), Save As
    Redo     capture again
Folders: see the "Saving & files" settings."""),
    ("Record", """snippysnappy -r records the region / window (-w) / monitor (-f) you pick. A small box shows the time and a Stop button; running snippysnappy -r again stops the newest recording (--demo starts a second one instead).
Audio: off by default (RECORD_AUDIO). -ra (or -r -a) asks which sources to record this time. The meter next to the microphone icon shows the level; click it to switch between all / mic / desktop.
When it stops, the recording opens in the film window (see Film editor)."""),
    ("Open & edit", """-o FILE opens a picture, -ro FILE a recording, 'prompt' opens a fuzzy picker. Right-click a file > Open With > snippysnappy works after installing with --open-with.
Edit (Ctrl+E) opens the edit tools: Snip, Draw, Text, Shape, Resize. Each tool has a Select mode (move / resize / rotate what is there) and its drawing modes. Undo / Redo, Done keeps the edits, Cancel drops them. Esc steps back one thing at a time."""),
    ("Window & toolbar", """Top row: the main actions. The row under it shows Help and Settings, or the choices of the button you pressed (Save, Tools).
The side panel lists windows, tabs and layers; tabs hold several pictures in one window.
Handles on the selection resize it; Re-scale changes the zoom. Closing a window with X keeps it in the background (EXIT_BEHAVIOR); Cancel discards it."""),
    ("Edit tools", """Snip: cut out a box / ellipse / free-form piece and move it around; Ctrl+C / Ctrl+X / Ctrl+V work on it.
Draw: pen, spray, highlighter, eraser; Select groups strokes into one movable piece.
Shape: line, box, ellipse with fill.
Resize: change the picture size.
Colours: the swatches; Width and other sliders take arrow keys after a click (Shift = 5 steps)."""),
    ("Text tool", """Modes: Select moves and resizes text boxes. Write: drag to draw a new box; a click on a box focuses it, a double-click opens it for typing.
A focused box (not open): Font, Size, Fill, Align and colour change the whole box.
While typing: Enter places the box, Shift+Enter is a new line. Drag the handles to resize, the green handle rotates, right-drag moves the box. Click to put the cursor, drag to select, double-click selects a word.
Font, size and colour with text selected apply to the selection; with nothing selected, to the whole box. Align applies to the paragraph the cursor is in (or every paragraph the selection touches). The toolbar shows the format where the cursor is, and new text takes the format of the text around it.
Vim keys: Esc goes to Normal mode (again: cancels the box). Normal: h j k l / arrows (wrapped lines count as lines for Up/Down), w b e, 0 ^ $, gg G, counts (3w), x X dd D cc C s S yy Y p P r J ~ u Ctrl+R, i a I A o O, v V. Visual: motions, d x c y p ~ o, Esc back to Normal.
Insert: normal typing keys; Ctrl+Z / Ctrl+Y undo / redo."""),
    ("Extract text", """Tools > Extract Text (Ctrl+T) - in picture and film windows alike.
Boxes style (OCR_UI = "boxes"): the words are found at once and boxed; click a word, drag over words, double-click a line, Ctrl+A for all; Ctrl+C or Copy. Copy with nothing selected copies everything. Edit / Save opens the text to edit or save.
Classic style (OCR_UI = "classic"): mark the area with Brush, Box or Ellipse (or nothing for all), Run OCR, then review.
OCR_ENGINE = "smart" reads the picture several ways and keeps the best reading of each line - good on colours, gradients, terminals; "classic" is the old single reading. OCR_LANGUAGES adds languages (install the tesseract language data)."""),
    ("Film editor", """Recordings open here. Edit tools add Trim / Splice / Effects, Audio and text / shape layers over time. Preview plays the result; the Refresh button turns red when the preview is out of date and re-renders only the changed parts.
Sound effects: put sound files in ~/.config/snippysnappy/sounds and the sounds plugin (examples/plugins/sounds.py) in ~/.config/snippysnappy/plugins; each file becomes a "Sound:" effect in the Audio tool."""),
    ("Tray & bars", """A tray icon appears while snippysnappy runs (TRAY_ENABLED). Left click hides / shows the windows; right click: Windows, Tabs, Pins, start a new screenshot / recording, Exit (closes everything).
Bars without a tray: snippysnappy --tray-status (waybar JSON), --tray-menu (fuzzel / rofi / dmenu menu), --tray-json, --tray-do ID."""),
    ("Keys", None),
    ("Settings", """Settings (leader p, or the Settings button) lists the options of config.py with their descriptions.
Apply uses the new values in this session; Save also writes them into ~/.config/snippysnappy/config.py (a backup config.py.bak is kept); Close drops what was not applied. Some settings (marked "new windows") only show in new windows or after a restart.
config.py is plain Python - you can also edit it by hand."""),
]


class HelpWindow:
    def __init__(self, owner, page=None):
        win = _single(owner, "help")
        if win is None:
            if page:
                inst = getattr(HelpWindow, "_last", None)
                if inst is not None:
                    inst.show(page)
            return
        HelpWindow._last = self
        self.win = win
        win.title("snippysnappy - Help")
        win.geometry("860x560")
        win.minsize(560, 320)
        self.pages = HELP_PAGES
        left = tk.Listbox(win, bg=FIELD, fg=FG, selectbackground=ACCENT, selectforeground="black", relief="flat",
                          highlightthickness=0, width=20, exportselection=False)
        left.pack(side="left", fill="y", padx=(8, 0), pady=8)
        for t, _ in self.pages:
            left.insert("end", t)
        self.left = left
        right = tk.Frame(win, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=8, pady=8)
        self.title = tk.Label(right, text="", fg=ACCENT, bg=BG, font=("TkDefaultFont", 13, "bold"), anchor="w")
        self.title.pack(fill="x")
        self.text = tk.Text(right, bg=BG, fg=FG, relief="flat", wrap="word", highlightthickness=0, padx=4, pady=6,
                            font=("TkDefaultFont", 10))
        sb = tk.Scrollbar(right, command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        nav = tk.Frame(win, bg=BG)
        left.bind("<<ListboxSelect>>", lambda e: self.show(left.get(left.curselection()[0])) if left.curselection() else None)
        win.bind("<Escape>", lambda e: win.destroy())
        win.bind("<Prior>", lambda e: self.step(-1))
        win.bind("<Next>", lambda e: self.step(1))
        win.bind("<Left>", lambda e: self.step(-1))
        win.bind("<Right>", lambda e: self.step(1))
        self.show(page or "Overview")
        win.focus_force()

    def step(self, d):
        i = self.left.curselection()
        i = (i[0] if i else 0) + d
        if 0 <= i < len(self.pages):
            self.show(self.pages[i][0])

    def show(self, page):
        names = [t for t, _ in self.pages]
        i = names.index(page) if page in names else 0
        title, body = self.pages[i]
        if body is None:
            try:
                body = _keys_page()
            except Exception:
                log.exception("Help: keys page failed")
                body = "(could not list the keys - see the log)"
        self.left.selection_clear(0, "end")
        self.left.selection_set(i)
        self.title.config(text=title)
        self.text.config(state="normal", font=("TkFixedFont", 10) if title in ("Keys", "Overview") else ("TkDefaultFont", 10))
        self.text.delete("1.0", "end")
        self.text.insert("1.0", body)
        self.text.config(state="disabled")


def open_help(owner, page=None):
    try:
        HelpWindow(owner, page)
    except Exception:
        log.exception("Help window failed")
