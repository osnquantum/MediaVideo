"""Videos in parts. Every part is a normal video that plays by itself and is small enough to open from Google Drive (Claude can open up to 10 MB)."""
from __future__ import annotations

import csv
import hashlib
import os
import shutil
import tempfile
from pathlib import Path

from .util import data_dir, probe, run, run_progress

LIMIT = 9_000_000


def fingerprint(path) -> str:
    """The same for the same file on every computer, whatever its name or folder is. Reads only a little, so a big file in Drive is not downloaded for it."""
    path, bit = Path(path), 262144
    size = path.stat().st_size
    with open(path, "rb") as fh:
        head = fh.read(bit)
        fh.seek(max(0, size - bit))
        return hashlib.sha1(str(size).encode() + head + fh.read(bit)).hexdigest()[:20]


def _digest(path):
    d = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            d.update(chunk)
    return d.digest()


def put(src, dest) -> bool:
    """Copy a file, but only if it is new or different, so Drive uploads only what changed. A half copy never gets the real name."""
    src, dest = Path(src), Path(dest)
    try:
        if dest.stat().st_size == src.stat().st_size and _digest(dest) == _digest(src):
            return False
    except OSError:
        pass
    dest.parent.mkdir(parents=True, exist_ok=True)
    half = dest.with_name(f"_{dest.name}.partial")
    try:
        shutil.copyfile(src, half)
        os.replace(half, dest)
    finally:
        half.unlink(missing_ok=True)
    return True


def split_video(src, folder, name="part", limit=LIMIT, job=None) -> list:
    """Put a video in a folder as <name>_000.mp4, <name>_001.mp4 ... Returns [{file, start, dur, size}]. Parts that did not change are left alone."""
    src, folder = Path(src), Path(folder)
    size, dur = src.stat().st_size, max(0.1, probe(src)["dur"])
    with tempfile.TemporaryDirectory(dir=data_dir() / "tmp", prefix="parts_") as tmp:
        tmp = Path(tmp)

        def cut(source, seconds):
            for old in tmp.glob("p_*.mp4"):
                old.unlink()
            run(["-i", source, "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy", "-f", "segment", "-segment_time", f"{seconds:.3f}", "-reset_timestamps", "1",
                 "-segment_list", tmp / "list.csv", "-segment_list_type", "csv", tmp / "p_%03d.mp4"])
            with open(tmp / "list.csv", newline="", encoding="utf-8") as fh:
                rows = [{"path": tmp / r[0], "start": float(r[1]), "dur": float(r[2]) - float(r[1])} for r in csv.reader(fh) if r]
            return rows, max(r["path"].stat().st_size for r in rows) <= limit

        if size <= limit:
            rows = [{"path": src, "start": 0.0, "dur": dur}]
        else:
            seconds, ok = dur * limit * 0.8 / size, False
            for _ in range(4):                                  # cutting only, so the picture stays exactly the same
                rows, ok = cut(src, seconds)
                if ok:
                    break
                seconds /= 1.7
            if not ok:                                          # very heavy video with few places to cut: a lighter copy
                rate = int(min(8_000, limit * 8 * 0.7 / 6 / 1000))
                run_progress(["-i", src, "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264", "-preset", "veryfast", "-b:v", f"{rate}k", "-maxrate", f"{rate}k", "-bufsize", f"{rate}k",
                              "-force_key_frames", "expr:gte(t,n_forced*2)", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", tmp / "light.mp4"], dur, job)
                rows, ok = cut(tmp / "light.mp4", 5)
                if not ok:
                    raise RuntimeError("This video could not be cut into small parts.")
        out = []
        for i, r in enumerate(rows):
            f = f"{name}_{i:03d}.mp4"
            put(r["path"], folder / f)
            out.append({"file": f, "start": round(r["start"], 3), "dur": round(r["dur"], 3), "size": (folder / f).stat().st_size})
        for old in folder.glob(f"{name}_[0-9][0-9][0-9].mp4"):   # an earlier version had more parts
            if old.name not in {r["file"] for r in out}:
                old.unlink()
    return out


def join_video(folder, rows, out):
    """The other way round: one video from its parts. Fails if a part has not completely arrived yet."""
    folder, out = Path(folder), Path(out)
    with tempfile.TemporaryDirectory(dir=data_dir() / "tmp", prefix="join_") as tmp:
        tmp, lines = Path(tmp), ["ffconcat version 1.0"]
        for i, r in enumerate(rows):
            src = folder / Path(str(r["file"])).name
            if not src.is_file() or src.stat().st_size != r["size"]:
                raise RuntimeError("Not all parts are here yet.")
            shutil.copyfile(src, tmp / f"{i}.mp4")
            lines += [f"file {i}.mp4", f"duration {float(r['dur']):.6f}"]
        if len(rows) == 1:
            os.replace(tmp / "0.mp4", out)
            return
        (tmp / "list.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        run(["-f", "concat", "-safe", "0", "-i", tmp / "list.txt", "-map", "0", "-c", "copy", "-movflags", "+faststart", tmp / "all.mp4"])
        os.replace(tmp / "all.mp4", out)
