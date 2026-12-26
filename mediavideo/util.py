"""Paths, FFmpeg and small helpers. Works the same on Windows, macOS and Linux."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".m4v", ".webm", ".mts", ".3gp"}
AUDIO_EXT = {".mp3", ".m4a", ".wav", ".aac", ".ogg", ".flac", ".opus"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}


def use_certificates():
    """Python from python.org on a Mac has no list of trusted websites until someone installs it. Use the one that comes with MediaVideo."""
    if sys.platform == "darwin" and not os.environ.get("SSL_CERT_FILE"):
        try:
            import certifi
            os.environ["SSL_CERT_FILE"] = certifi.where()
        except ImportError:
            pass


use_certificates()


def data_dir() -> Path:
    """Your projects, media and settings. Kept outside the program folder so updates never touch them."""
    p = Path(os.environ.get("MEDIAVIDEO_DATA") or (Path.home() / "MediaVideo"))
    for sub in ("", "media", "cache", "projects", "exports", "tmp"):
        (p / sub).mkdir(parents=True, exist_ok=True)
    return p


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception:
        return default


def write_json(path, value, private=False):
    """Write safely: a crash or power cut never leaves a half-written file."""
    path = Path(path)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
    if private and os.name == "posix":
        os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def safe_name(stem, fallback="video"):
    s = re.sub(r"[^\w\-]+", "_", str(stem), flags=re.UNICODE).strip("_")
    return (s or fallback)[:60]


def num(value, default, lo, hi):
    try:
        v = float(value)
        if v != v:
            raise ValueError
    except (TypeError, ValueError):
        v = float(default)
    return max(lo, min(hi, v))


_ff = {}


def ffmpeg() -> str:
    if "path" not in _ff:
        p = shutil.which("ffmpeg")
        if not p:
            try:
                import imageio_ffmpeg
                p = imageio_ffmpeg.get_ffmpeg_exe()
            except Exception:
                raise RuntimeError("FFmpeg is missing. Close MediaVideo and start it again to install it.")
        _ff["path"] = p
    return _ff["path"]


def ffmpeg_major() -> int:
    if "major" not in _ff:
        out = subprocess.run([ffmpeg(), "-version"], stdout=subprocess.PIPE, text=True, errors="replace",
                             creationflags=NOWIN).stdout
        m = re.search(r"version n?(\d+)\.", out)
        _ff["major"] = int(m[1]) if m else 99
    return _ff["major"]


def run(args, timeout=600):
    r = subprocess.run([ffmpeg(), "-y", "-v", "error", "-nostdin"] + [str(a) for a in args], stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, text=True, errors="replace", creationflags=NOWIN, timeout=timeout)
    if r.returncode:
        raise RuntimeError((r.stderr or "FFmpeg failed")[-900:])
    return r


class Cancelled(Exception):
    pass


STALL = 90          # seconds without any progress before FFmpeg counts as stuck


class Stuck(Exception):
    pass


def command(args):
    return [ffmpeg(), "-y", "-v", "error", "-nostdin", "-progress", "pipe:1", "-nostats"] + [str(a) for a in args]


def run_progress(args, total, job=None, lo=0.0, hi=1.0):
    """Run FFmpeg and report progress to a job. A cancelled job stops FFmpeg at once.

    Now and then FFmpeg stops moving halfway, seen on Windows with version 9. It never recovers from that, but the same work succeeds the next time."""
    for attempt in range(3):
        try:
            return _run_progress(command(args), total, job, lo, hi)
        except Stuck:
            print(f"FFmpeg did not move for {STALL} seconds. Starting this step again.", flush=True)
            if job:
                job.progress = lo
    raise RuntimeError("Making this video got stuck three times. Restart the computer and try again.")


def _run_progress(cmd, total, job, lo, hi):
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                         creationflags=NOWIN)
    if job:
        job.proc = p
    tail, seen, over, stuck = [], [time.time(), -1], threading.Event(), []

    def watch():
        while not over.wait(min(2, STALL / 4)):
            # at the end FFmpeg rewrites the file, which takes long for a big video on a slow disk
            if time.time() - seen[0] > (STALL if not total or seen[1] < total * 0.97 else STALL * 10):
                stuck.append(True)
                p.kill()
                return
    threading.Thread(target=watch, daemon=True).start()
    for line in p.stdout:
        line = line.strip()
        m = re.match(r"out_time_(?:us|ms)=(\d+)", line)
        if m and int(m[1]) / 1e6 > seen[1]:
            seen[:] = [time.time(), int(m[1]) / 1e6]
        if m and total and job:
            job.progress = lo + (hi - lo) * min(1.0, int(m[1]) / 1e6 / total)
        elif line and not re.match(r"^[A-Za-z_0-9]+=", line):
            tail.append(line)
    p.stdout.close()
    p.wait()
    over.set()
    if job:
        job.proc = None
        if job.cancelled:
            raise Cancelled()
    if stuck and p.returncode:
        raise Stuck()
    if p.returncode:
        raise RuntimeError(" ".join(tail[-4:]) or "FFmpeg failed")


def probe(path) -> dict:
    """Length, size and streams of a media file."""
    path = Path(path)
    if path.suffix.lower() in IMAGE_EXT:
        from PIL import Image, ImageOps
        with Image.open(path) as im:
            w, h = ImageOps.exif_transpose(im).size
        return {"kind": "image", "dur": 0.0, "w": w, "h": h, "audio": False}
    t = subprocess.run([ffmpeg(), "-hide_banner", "-i", str(path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True, errors="replace", creationflags=NOWIN).stderr
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", t)
    dur = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0.0
    audio = bool(re.search(r"Stream #.*Audio:", t))
    v = next((ln for ln in t.splitlines() if re.search(r"Stream #.*Video:", ln) and "attached pic" not in ln), None)
    if not v:
        if not audio:
            raise RuntimeError("This file is not a video, picture or sound that MediaVideo can read.")
        return {"kind": "audio", "dur": dur, "w": 0, "h": 0, "audio": True}
    m = re.search(r"[ ,](\d{2,5})x(\d{2,5})[ ,\[]", v + " ")
    w, h = (int(m[1]), int(m[2])) if m else (1920, 1080)
    m = re.search(r"rotation of (-?[\d.]+) degrees", t) or re.search(r"rotate\s*:\s*(-?[\d.]+)", t)
    if m and abs(abs(float(m[1])) % 180 - 90) < 1:
        w, h = h, w
    return {"kind": "video", "dur": dur, "w": w, "h": h, "audio": audio}


def open_path(path):
    """Show a file or folder in Explorer / Finder."""
    path = str(path)
    if sys.platform.startswith("win"):
        os.startfile(path)  # noqa: S606 - opens a folder for the person at this computer
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
