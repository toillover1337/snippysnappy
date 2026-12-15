# snippysnappy v1.0.5
"""Optional titlebar/taskbar app icon loading (inert until a PNG is dropped in - see comment below)."""
from pathlib import Path
import tkinter as tk

from ._paths import INSTALL_DIR
from .logging_setup import log

# ---- app icon ----
#
# Used for the window titlebar icon and (via Tk's iconphoto, which sets _NET_WM_ICON) the taskbar / alt-tab switcher.
# The pictures are drawn by tools/make_icons.py from the hand-drawn sketch in tools/icon-source.png: scissors on a blue
# tile, with the "snippy snappy :)" text at 64 px and up and scissors only (bolder) at 16-48 px, because the text is not
# readable that small. The installer also puts every size into the XDG hicolor theme for the launcher / panels, and the
# tray icon (tray_sni.py) sends the small ones to the panel directly.
APP_ICON_FILENAME = "snippysnappy-icon.png"
ICON_SIZES = (16, 22, 24, 32, 48, 64, 128, 256)      # pre-drawn in snippysnappy/icons/ (tools/make_icons.py): small = scissors only


def _load_app_icon():
    """
    The app icon as a Tk PhotoImage (the 256 px one; pass it to apply_app_icon()). The other pre-drawn sizes from
    snippysnappy/icons/ ride along in `.extra`, so the window manager can pick a size that is drawn for that size
    instead of shrinking the big one. Returns None - quietly - if no icon file exists or it fails to load.
    """
    icons = Path(__file__).resolve().parent / "icons"
    main = icons / "icon-256.png"
    if not main.exists():
        main = INSTALL_DIR / APP_ICON_FILENAME
        if not getattr(_load_app_icon, "_warned", False):
            _load_app_icon._warned = True
            log.warning(f"App icon: the pre-drawn icons folder {icons} is missing - falling back to {main}. "
                        f"Re-run the installer from a tree that has snippysnappy/icons/ (git status should not show it as untracked or missing).")
    if not main.exists():
        return None
    try:
        img = tk.PhotoImage(file=str(main))
    except Exception:
        log.warning(f"Could not load app icon from {main} - Tk's PhotoImage needs GIF/PNG/PPM (a plain PNG is safest)")
        return None
    img.extra = []
    for n in ICON_SIZES:
        f = icons / f"icon-{n}.png"
        if n != 256 and f.exists():
            try:
                img.extra.append(tk.PhotoImage(file=str(f)))
            except Exception:
                log.warning(f"Could not load {f} (non-fatal)")
    if not getattr(_load_app_icon, "_logged", False):
        _load_app_icon._logged = True
        log.info(f"App icon: {main} + {len(img.extra)} more size(s) from {icons}")
    return img


def apply_app_icon(window, icon):
    """window.iconphoto(True, ...) with every size we have."""
    if icon is None:
        return
    window.iconphoto(True, icon, *getattr(icon, "extra", []))
