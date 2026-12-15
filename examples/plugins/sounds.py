# snippysnappy v1.0.5
"""
Sound effects from a folder: every audio file in the sounds folder becomes an effect in the Audio tool's Type menu
("Sound: <name>"). Add a layer where you want the sound, pick it, and it plays from the layer's start - cut at the layer's
end, with a short fade-out - on top of the film's own audio. The layer's Volume slider scales the sound.

Setup:
    1. copy this file to  ~/.config/snippysnappy/plugins/sounds.py
    2. put your sound files (wav, mp3, ogg, opus, flac, m4a, ...) in  ~/.config/snippysnappy/sounds/
       (or set SOUNDS_DIR below). Restart snippysnappy after adding files.
    3. optional: a text file  sounds/sounds.txt  names them and sets how loud each one starts out:
           # file | label | start gain in dB
           mlg_air_horn.opus | MLG air horn | -5
       Files that are not listed get a label made from the file name and 0 dB.

Settings of each sound layer: Gain (dB), Fade-out (ms) and "Lower the film's sound (dB)" - how far the recording's own
audio is turned down while the sound plays, so speech stays understandable under a loud sound.

Works on recordings without audio too (the film gets a silent track for the sounds). Needs ffmpeg 4.4 or newer.
This plugin contains no sounds - bring your own files, and only use ones you may use.
"""
import os
import re
import subprocess
from pathlib import Path

from snippysnappy import effects as _fx
from snippysnappy.effects import Param, register_effect

SOUNDS_DIR = None        # None -> ~/.config/snippysnappy/sounds (next to the plugins folder)
EXTENSIONS = {".wav", ".mp3", ".ogg", ".oga", ".opus", ".flac", ".m4a", ".aac", ".wma", ".webm"}


def _dir():
    if SOUNDS_DIR:
        return Path(os.path.expanduser(str(SOUNDS_DIR)))
    return _fx.plugin_dir().parent / "sounds"


def _table(folder):
    """{file name: (label, start gain)} from sounds.txt (missing file or bad lines are fine)."""
    out = {}
    try:
        for line in (folder / "sounds.txt").read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            bits = [b.strip() for b in line.split("|")]
            if len(bits) >= 2 and bits[0]:
                try:
                    gain = int(round(float(bits[2]))) if len(bits) > 2 and bits[2] else 0
                except ValueError:
                    gain = 0
                out[bits[0]] = (bits[1] or Path(bits[0]).stem, max(-30, min(12, gain)))
    except OSError:
        pass
    return out


def _length(path):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
                           capture_output=True, text=True, timeout=15)
        return max(0.2, float(r.stdout.strip()))
    except Exception:
        return 3.0


def _register(path, label, gain):
    def build(c):
        return c.mix_sound(path, gain_db=c.p["gain"], fade_out=c.p["fade"] / 1000.0, duck_db=c.p["duck"])

    ident = "snd_" + re.sub(r"[^a-z0-9]+", "_", path.stem.lower()).strip("_")[:34]
    n, base = 2, ident
    while _fx.get(ident) is not None:
        ident = f"{base}_{n}"
        n += 1
    register_effect(id=ident, kind="audio", label="Sound: " + label, build=build, default_len=_length(path), adds_sound=True,
                    params=[Param("gain", "Gain (dB)", "int", default=gain, lo=-30, hi=12),
                            Param("fade", "Fade-out (ms)", "int", default=30, lo=0, hi=1000, step=10),
                            Param("duck", "Lower the film's sound (dB)", "int", default=0, lo=0, hi=30)])


def _load():
    folder = _dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS and not p.name.startswith("."))
    except OSError:
        return
    names = _table(folder)
    for p in files:
        label, gain = names.get(p.name, (re.sub(r"[_\-]+", " ", p.stem).strip().capitalize(), 0))
        try:
            _register(p, label, gain)
        except Exception:
            pass          # one bad file never stops the others


_load()
