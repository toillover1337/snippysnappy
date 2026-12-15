# snippysnappy

Screenshot capture, annotation, OCR and screen recording for Linux desktops. It's written in Python/Tk and depends on very little: Python, Pillow and standard system tools.

- **Capture:** select a region (overlay across all monitors), a window, or the monitor under the mouse. You can also add a delay, open an existing image, or start from a blank canvas.
- **Edit:** pen, highlighter, spray, shapes, text (with vim keys), snip/move, crop and resize, layers, undo/redo.
- **OCR:** "Extract Text" runs tesseract and copies the result to the clipboard.
- **Pins:** keep a capture floating on screen.
- **Recording:** a region, window or monitor, with optional per-source audio tracks, and a film editor with trim, splice, drawing, Filmsnap, OCR and export.
- **X11 and Wayland:**
  - X11: Pillow/XCB, with maim as fallback.
  - wlroots compositors (Sway, Hyprland, river, Wayfire, labwc): grim, slurp and wf-recorder.
  - GNOME/KDE: the desktop portal, plus PipeWire for recording.

## Install

```sh
curl -fsSLO https://raw.githubusercontent.com/toillover1337/snippysnappy/main/install.sh
chmod +x install.sh
./install.sh
```

Run it as your normal user, not with sudo. The installer:

1. checks for dependencies and lists anything missing. It asks before installing them with your package manager (emerge, apt, dnf, pacman, zypper, guix or nix); this is the only step that uses `sudo`. On Gentoo it also writes the needed USE flags to `/etc/portage/package.use/snippysnappy`.
2. downloads the latest tagged release, checks it, and installs it to `~/.local/bin/snippysnappy.d/`. It also adds the wrapper `~/.local/bin/snippysnappy`, a menu entry and an icon.
3. on XFCE, offers to set up the keyboard shortcuts below.

### Nix and Guix

The installer uses `nix profile install` (or `nix-env`) and `guix install`. These install into your user profile, so no sudo is needed. It installs Python as one environment that includes Tk and Pillow, and the `snippysnappy` wrapper runs that specific Python. On NixOS and Guix System it also prints a snippet for adding the dependencies to your system or home configuration. If you'd rather manage them that way, run it with `--no-deps --python /path/to/python3`.

GNOME/KDE recording on Nix needs GStreamer's plugin path set up, which is easiest done in your NixOS configuration.

## Update, roll back, remove

```sh
~/.local/bin/snippysnappy.d/install.sh --check       # installed vs latest (exit code 10 = update available)
~/.local/bin/snippysnappy.d/install.sh --update      # update to the latest release
~/.local/bin/snippysnappy.d/install.sh --version v1.0.0   # install a specific release
~/.local/bin/snippysnappy.d/install.sh --rollback    # go back to the previous version
~/.local/bin/snippysnappy.d/install.sh --uninstall
```

Or from the program itself, without remembering where the installer is: `snippysnappy -u` (same as `--update`; options after it go to the installer, e.g. `snippysnappy -u --check`). If `install.sh` has been deleted it is downloaded from GitHub first.

Each update keeps the previous version in `~/.local/bin/snippysnappy.d/backups/` (the newest 3 are kept). Your settings in `~/.config/snippysnappy/config.py` are never touched by updates. Other options: `--yes`, `--no-deps`, `--deps-only`, `--session x11|wayland|both`, `--shortcuts`, `--python PATH`, `--dry-run`, `--local DIR`.

## Usage

```
snippysnappy                 select a region (Print)
snippysnappy --window        a window (Ctrl+Print)
snippysnappy --fullscreen    the monitor under the mouse (Super+Print)
snippysnappy --delay [N]     select, then capture after N seconds (Shift+Print)
snippysnappy --record        start/stop a recording (Alt+Print; add Ctrl=-w, Super=-f, Shift=-d)
snippysnappy --open [FILE]   open an image (Super+Ctrl+Print)
snippysnappy --nil           blank canvas (Super+Ctrl+Shift+Print)
snippysnappy --version
```

`snippysnappy --help` lists everything. To change a setting, edit `~/.config/snippysnappy/config.py`; it is created with every option commented out the first time you run the program.

## Tray icon and bar integration

While any snippysnappy window, pin or recording is open there is a tray icon (it appears about a second after the first window and goes away with the last one). Left click hides every snippysnappy window (they are kept, not closed); click again to bring them back. Right click: **Show/Hide**, **Windows** (pick one; ● marks the last used), **Tabs** (jump to a tab of any window), **Pins**, **Screenshot**, **Record** and **Edit** submenus for starting something new (e.g. *Region, delayed*, *Window, ask audio*), and **Exit**, which closes every window, pin and recording and quits the program. Menus have no tooltip slot in the tray protocol, so Exit's explanation is in the icon's hover tooltip. Turn it off with `TRAY_ENABLED = False` in `~/.config/snippysnappy/config.py`.

The icon is a standard StatusNotifierItem, so it needs a bar or panel with a tray: XFCE (xfce4-panel 4.16+, its Notification Area; needs dbusmenu support), KDE Plasma, GNOME (AppIndicator extension), waybar's `tray` module, quickshell, ags, hyprpanel and similar.

Anything that can run a command can use the same menu through a control socket (works even with `TRAY_ENABLED = False`):

| command | what it does |
|---|---|
| `snippysnappy --tray-menu [CMD]` | pick an entry with fuzzel / wofi / rofi / bemenu / tofi / dmenu (or `CMD`, or `TRAY_LAUNCHER`) |
| `snippysnappy --tray-status` | `{"text","tooltip","class"}` JSON for a waybar custom module (class: idle, active, recording, inactive) |
| `snippysnappy --tray-json` | the menu as JSON, with an `id` on every entry (quickshell, eww, scripts) |
| `snippysnappy --tray-do ID` | run one entry, e.g. `new:rec-full`, `new:shot-window`, `edit-open` |

waybar example:

```json
"custom/snippysnappy": {
    "exec": "snippysnappy --tray-status",
    "return-type": "json",
    "interval": 3,
    "format": "snip {text}",
    "on-click": "snippysnappy --tray-menu",
    "on-click-right": "snippysnappy --tray-do new:rec"
}
```

## Text extraction (OCR)

Extract Text uses tesseract. The default engine (`OCR_ENGINE = "smart"`) reads the picture several ways at once (plain grey, darker / lighter than the surroundings, colour channels where coloured text sits on a background of similar brightness, unreadable spots such as highlighted words re-read on their own) and keeps the most confident reading of each word, so text on gradients, photos, coloured buttons and mixed light/dark panels comes out too. `OCR_ENGINE = "classic"` is the old single reading. Other languages: `OCR_LANGUAGES = "eng+deu"` (install the tesseract language data first).

Two ways to use it, in picture and film windows alike (`OCR_UI` in the config):
- `"boxes"` (default): like the Windows Snipping Tool. The words are found as soon as you open the tool and boxed on the picture; click a word, drag across words, double-click a line or press Ctrl+A, then Ctrl+C or Copy. Copy with nothing selected copies everything. Edit / Save opens the selection as editable text with Save Text.
- `"classic"`: mark the area first - Mode Brush (paint over the text), Box or Ellipse (drag around it) - then Run OCR and review the text. A word the area only partly covers is read whole.

## Sound effects (example plugin)

`examples/plugins/sounds.py` turns every audio file in `~/.config/snippysnappy/sounds/` into an effect of the film window's Audio tool (Type menu: "Sound: ..."). Add a layer where the sound should play, pick the sound, and it is mixed on top of the recording from the layer's start (cut at the layer's end). It also works on recordings that have no audio. The plugin ships no sounds - bring your own. To install: copy the file to `~/.config/snippysnappy/plugins/`, put your sound files in `~/.config/snippysnappy/sounds/`, restart snippysnappy. An optional `sounds/sounds.txt` (`file | label | start gain in dB`, one per line) names the sounds and sets how loud each starts. Needs ffmpeg 4.4 or newer. Plugin authors: `c.mix_sound()` in the plugin API does the mixing (see the docstring of `snippysnappy/effects.py`).

## Dependencies

| | |
|---|---|
| required | Python 3.9+ with Tk, Pillow |
| recommended | ffmpeg (with libx264 and PulseAudio input) for recording and the film viewer, tesseract for OCR, notify-send, pactl/pacat for audio |
| X11 | xclip, xdotool, xrandr, xprop, maim |
| Wayland (wlroots) | grim, slurp, wl-clipboard, wlr-randr, wf-recorder (plus XWayland, which Tk needs) |
| Wayland (GNOME/KDE) | xdg-desktop-portal with your desktop's backend, wl-clipboard, GStreamer with the PipeWire plugin (for recording) |

### Wayland notes

- On tiling compositors, snippysnappy windows float automatically (Sway/Hyprland). Turn this off with `WAYLAND_FLOAT_WINDOWS = False`.
- On Sway, the Pins list's "View" button can only bring a window forward if you set `focus_on_window_activation focus`.
- On GNOME/KDE, the desktop asks for permission the first time you take a screenshot or start a recording.
- Dropdowns open when you release the mouse button and stay open until you pick an item. Some compositors would otherwise close them on release.
- Most wlroots compositors ignore window transparency for XWayland windows. There, a pin's opacity slider blends the pin with a snapshot of what's behind it, retaken whenever the pin settles at a new position or size. Set `PIN_WAYLAND_OPACITY = "native"` if your compositor supports real transparency (GNOME and KDE use native by default).

## License

GPL-3.0, see `LICENSE`.
