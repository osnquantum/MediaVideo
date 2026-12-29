"""Settings, media library and projects (all kept in your MediaVideo data folder)."""
from __future__ import annotations

import copy
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from .util import ASSETS, AUDIO_EXT, IMAGE_EXT, VIDEO_EXT, data_dir, probe, read_json, run, run_progress, safe_name, write_json

FORMATS = {"9:16": (1080, 1920), "1:1": (1080, 1080), "16:9": (1920, 1080), "4:5": (1080, 1350)}
ID_RE = re.compile(r"^[a-z0-9_]{4,40}$")


def new_id(prefix):
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def computer_name():
    name = ""
    if sys.platform == "darwin":            # the network name of a Mac can be just a number
        try:
            name = subprocess.run(["scutil", "--get", "ComputerName"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return (name or platform.node().split(".")[0] or "Computer")[:40]


class Settings:
    def __init__(self):
        self.path = data_dir() / "settings.json"
        self.lock = threading.RLock()
        self.data = read_json(self.path, {})

    def section(self, name) -> dict:
        with self.lock:
            return copy.deepcopy(self.data.get(name, {}))

    def update(self, name, values):
        with self.lock:
            self.data.setdefault(name, {}).update(values)
            write_json(self.path, self.data, private=True)

    def device(self):
        """This computer's own name, used where several computers share one Google Drive folder."""
        d = self.section("device")
        if not d.get("key"):
            name = computer_name()
            d = {"name": name, "key": f"{safe_name(name, 'computer')[:24]}_{uuid.uuid4().hex[:6]}"}
            self.update("device", d)
        return d


class Library:
    def __init__(self):
        self.dir = data_dir()
        self.path = self.dir / "library.json"
        self.lock = threading.RLock()
        self.items = read_json(self.path, {})
        self.preparing = {}
        self.fetch = None               # a feature may bring preview copies that another computer already made
        self._builtin()

    def _builtin(self):
        """Logo and music that come with MediaVideo. An update can add more."""
        names = {"logo.png": "Logo (for video)", "logo_on_white.png": "Logo (for white background)", "music.m4a": "Music: calm", "music_new_drop.m4a": "Music: New Drop",
                 "sfx_whoosh.m4a": "Effect: whoosh", "sfx_pop.m4a": "Effect: pop", "sfx_ding.m4a": "Effect: ding (end)"}
        with self.lock:
            for f in sorted(ASSETS.iterdir()):
                if f.suffix.lower() in AUDIO_EXT | IMAGE_EXT:
                    mid = "builtin_" + safe_name(f.stem).lower()
                    old = self.items.get(mid)
                    if old and old["path"] == str(f) and old.get("mtime") == int(f.stat().st_mtime):
                        continue
                    self.items[mid] = dict(probe(f), id=mid, name=names.get(f.name, f.stem), path=str(f), builtin=True,
                                           added=0, mtime=int(f.stat().st_mtime))
            self.save()

    def save(self):
        write_json(self.path, self.items)

    def get(self, mid):
        with self.lock:
            it = self.items.get(mid)
            return dict(it) if it else None

    def list(self):
        with self.lock:
            rows = [dict(i) for i in self.items.values()]
        for r in rows:
            r["missing"] = not Path(r["path"]).exists()
        return sorted(rows, key=lambda r: -r["added"])

    def add(self, path, name=None, copy_file=False, **extra):
        path = Path(path)
        if path.suffix.lower() not in VIDEO_EXT | AUDIO_EXT | IMAGE_EXT:
            raise RuntimeError(f"{path.suffix or 'This kind of file'} is not a video, picture or sound MediaVideo can use.")
        info = probe(path)
        with self.lock:
            if not copy_file:
                for it in self.items.values():
                    if it["path"] == str(path) and it.get("size") == path.stat().st_size:
                        return dict(it)
            mid = new_id("m")
            if copy_file:
                dest = self.dir / "media" / f"{mid}{path.suffix.lower()}"
                shutil.copyfile(path, dest)
                path = dest
            item = dict(info, id=mid, name=name or path.name, path=str(path), size=path.stat().st_size,
                        added=time.time(), **extra)
            self.items[mid] = item
            self.save()
            return dict(item)

    def put(self, item):
        """A file that another computer added, with the same id as there."""
        with self.lock:
            self.items[item["id"]] = item
            self.save()

    def update(self, mid, **values):
        with self.lock:
            if mid in self.items:
                self.items[mid].update(values)
                self.save()

    def remove(self, mid):
        """Take it out of the library. Only files MediaVideo made or copied itself are deleted."""
        with self.lock:
            it = self.items.get(mid)
            if not it or it.get("builtin"):
                return
            self.items.pop(mid)
            self.save()
        for key in ("proxy", "strip", "wave"):
            if it.get(key):
                (self.dir / "cache" / it[key]).unlink(missing_ok=True)
        p = Path(it["path"])
        if p.parent == self.dir / "media":
            p.unlink(missing_ok=True)

    def prepare(self, mid, job=None):
        """Small smooth copy for the preview, picture strip and sound wave for the timeline."""
        with self.lock:
            one = self.preparing.setdefault(mid, threading.Lock())
        with one:                       # the editor and Auto promo may both ask for the same file
            return self._prepare(mid, job)

    def _prepare(self, mid, job):
        it = self.get(mid)
        if not it:
            raise RuntimeError("This file is not in the library any more.")
        if it.get("ready"):
            return {"media": mid}
        got = self.fetch(it) if self.fetch else None
        if got:
            self.update(mid, **got)
            return {"media": mid}
        if not Path(it["path"]).exists():
            raise RuntimeError(f"{it['name']} is not on this computer yet.")
        cache = self.dir / "cache"
        if it["kind"] == "video":
            proxy = f"{mid}_proxy.mp4"
            if not (cache / proxy).exists():
                part = cache / f"{mid}_proxy.part.mp4"
                vf = "scale='if(gt(iw,ih),-2,540)':'if(gt(iw,ih),540,-2)',fps=30"
                run_progress(["-i", it["path"], "-map", "0:v:0", "-map", "0:a:0?", "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "27",
                              "-g", "15", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-ac", "2", "-movflags", "+faststart", part],
                             it["dur"], job, 0, 0.9)
                os.replace(part, cache / proxy)
            n = max(1, min(60, math.ceil(it["dur"])))
            strip = f"{mid}_strip.jpg"
            run(["-i", cache / proxy, "-an", "-vf", f"fps={n / max(it['dur'], 0.1):.5f},scale=-2:96,tile={n}x1", "-frames:v", "1", "-q:v", "5", cache / strip])
            self.update(mid, proxy=proxy, strip=strip, strip_n=n)
        if it["audio"]:
            wave = f"{mid}_wave.png"
            try:
                run(["-i", it["path"], "-filter_complex", "[0:a:0]aformat=channel_layouts=mono,showwavespic=s=1600x80:colors=white:scale=sqrt[w]",
                     "-map", "[w]", "-frames:v", "1", cache / wave])
                self.update(mid, wave=wave)
            except RuntimeError:
                pass
        self.update(mid, ready=True)
        return {"media": mid}


class Changed(RuntimeError):
    pass


class Projects:
    def __init__(self):
        self.dir = data_dir() / "projects"
        self.lock = threading.RLock()
        self.touched = {}           # projects changed by something other than the open page

    def _file(self, pid):
        if not ID_RE.match(pid or ""):
            raise KeyError("project")
        return self.dir / f"{pid}.json"

    def new(self, name="New video", fmt="9:16", **extra):
        w, h = FORMATS.get(fmt, FORMATS["9:16"])
        p = {"id": new_id("p"), "name": name, "format": fmt, "w": w, "h": h, "fps": 30, "v": 1, "clips": [],
             "tracks": {}, "logo": {"on": True, "pos": "top_center", "size": 40, "style": "transparent"},
             "sound": {"duck": True, "level": True}, "post_text": ""}
        p.update(extra)
        return self.save(p)

    def save(self, p, checked=False, outside=None, updated=None):
        with self.lock:
            f = self._file(p["id"])
            now = read_json(f, None)
            # someone else (for example Claude) changed this project after the page loaded it: never overwrite that silently
            if checked and now and now.get("rev", 0) != p.get("rev", 0):
                raise Changed("This project was changed somewhere else.")
            p["rev"] = (now or p).get("rev", 0) + 1
            p["updated"] = updated or time.time()
            if outside:
                p["by"] = outside if isinstance(outside, str) else "Claude"
                self.touched[p["id"]] = p["rev"]
            write_json(f, p)
        return p

    def get(self, pid):
        p = read_json(self._file(pid), None)
        if not p:
            raise KeyError("project")
        return p

    def list(self):
        rows = []
        for f in self.dir.glob("p_*.json"):
            p = read_json(f, None)
            if p:
                end = max([c["start"] + c["dur"] for c in p["clips"]] or [0])
                rows.append({"id": p["id"], "name": p["name"], "format": p["format"], "updated": p.get("updated", 0),
                             "dur": end, "clips": len(p["clips"])})
        return sorted(rows, key=lambda r: -r["updated"])

    def remove(self, pid):
        """Moved to the folder "removed", so a mistake can be put right by hand."""
        with self.lock:
            f = self._file(pid)
            if f.exists():
                (self.dir / "removed").mkdir(exist_ok=True)
                os.replace(f, self.dir / "removed" / f.name)

    def was_removed(self, pid):
        return (self.dir / "removed" / f"{pid}.json").exists()
