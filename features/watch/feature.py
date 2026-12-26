"""Watch folder: 1_Raw_Upload in, 2_Ready_to_Post out. Uses the same list of finished videos as the old app, so nothing is made twice."""
import json
import re
import shutil
import sys
import threading
import time
import unicodedata
from datetime import datetime
from pathlib import Path

from mediavideo.parts import split_video
from mediavideo.util import VIDEO_EXT, data_dir, open_path, read_json, run, safe_name, write_json


SKIP = {"claude_compressed", "parts", "frames", "2_ready_to_post", "3_for_claude_review"}
PART = re.compile(r"part_\d{3}\.\w+$", re.I)


def drive_roots():
    roots = []
    if sys.platform.startswith("win"):
        for c in "GHIJKLMNOPQRSTUVWXYZDEFC":
            roots += [Path(f"{c}:\\") / n for n in ("My Drive", "Shared drives")]
    home = Path.home()
    roots += [home / "My Drive", home / "Google Drive", home / "Google Drive" / "My Drive"]
    cloud = home / "Library" / "CloudStorage"                       # Google Drive on a Mac
    try:
        for d in cloud.glob("GoogleDrive-*"):
            roots += [d / "My Drive", d / "Shared drives"]
    except OSError:
        pass
    ok = []
    for r in roots:
        try:
            if r.is_dir():
                ok.append(r)
        except OSError:
            pass
    return ok


def account(path):
    """The Google account a folder belongs to: the e-mail on a Mac, the drive letter on Windows."""
    for part in Path(path).parts:
        if part.startswith("GoogleDrive-"):
            return part[len("GoogleDrive-"):]
    return f"Drive {Path(path).drive}" if Path(path).drive else "Google Drive"


def find_folders():
    """Every "Mayas Auto" folder in every Google Drive account on this computer. Folders already in use come first."""
    found = []
    for root in drive_roots():
        for pattern in ("Mayas Aesthetic Center", "*/Mayas Aesthetic Center", "Mayas Auto", "*/Mayas Auto"):
            try:
                hits = [h if h.name == "Mayas Auto" else h / "Mayas Auto" for h in sorted(root.glob(pattern)) if h.is_dir()]
            except OSError:
                continue
            found += [h for h in hits if h not in found]
    return sorted(found, key=lambda p: not (p / "1_Raw_Upload").is_dir())


def find_folder():
    return next(iter(find_folders()), None)


def register(api):
    lock, info = threading.Lock(), {"note": "", "checked": 0, "waiting": []}

    def base():
        s = str(api.settings()["folder"] or "").strip().strip('"')
        return Path(s).expanduser() if s else find_folder()

    def folders(create=True):
        b = base()
        if not b:
            raise RuntimeError("Choose the main folder in the Watch folder settings first.")
        f = {"base": b, "raw": b / "1_Raw_Upload", "ready": b / "2_Ready_to_Post", "review": b / "3_For_Claude_Review", "manifest": b / "_processed.json"}
        if create:
            if not b.exists() and not b.parent.is_dir():        # never make up a folder while Google Drive is closed
                raise RuntimeError("The main folder is not on this computer right now. Is Google Drive open and signed in?")
            for k in ("raw", "ready", "review"):
                f[k].mkdir(parents=True, exist_ok=True)
        return f

    def same(key):
        """Windows and Mac write folder names differently, so only the file itself counts: name, size and time."""
        name, *rest = key.split("|")
        return "|".join([unicodedata.normalize("NFC", name.replace("\\", "/").rsplit("/", 1)[-1]), *rest])

    def made_files(f):
        return f["base"] / "4_MediaVideo_Projects" / "made"

    def is_raw(p, raw):
        """Small copies that were made for Claude are not raw videos."""
        inside = [x.lower() for x in p.relative_to(raw).parts[:-1]]
        return p.suffix.lower() in VIDEO_EXT and not p.name.startswith(("_", ".")) and not any(x in SKIP or x.startswith((".", "_")) for x in inside) \
            and not (PART.match(p.name) and inside)

    def new_files(f):
        man, out = {same(k) for k in read_json(f["manifest"], {})}, []
        for other in made_files(f).glob("*.json"):              # every computer keeps its own list
            man |= {same(k) for k in read_json(other, {})}
        taken, mark = (api.use("share.claimed") or set)(), api.use("share.mark")
        for p in sorted(f["raw"].rglob("*")):
            if not is_raw(p, f["raw"]) or not p.is_file():
                continue
            s = p.stat()
            key = f"{p.relative_to(f['raw'])}|{s.st_size}|{int(s.st_mtime)}"
            if same(key) not in man and s.st_size > 0 and not (taken and mark(same(key)) in taken):
                out.append((key, p))
        return out

    def steady(p):
        a = p.stat().st_size
        time.sleep(3)
        return a == p.stat().st_size            # still growing = still uploading

    def status(f, text):
        info["note"] = text
        try:
            more = (api.use("share.others") or list)()
            name = f"STATUS - MediaVideo ({safe_name(api.app.settings.device()['name'])}).txt" if more else "STATUS - MediaVideo.txt"
            (f["base"] / name).write_text(f"MediaVideo\n{text}\nLast updated: {datetime.now():%Y-%m-%d %H:%M}\n", encoding="utf-8")
        except OSError:
            pass

    def review_copy(f, item, src):
        d = f["review"] / safe_name(src.stem)
        (d / "parts").mkdir(parents=True, exist_ok=True)
        proxy = data_dir() / "cache" / item["proxy"]
        rows = split_video(proxy, d / "parts")
        gap = max(3.0, item["dur"] / 120)
        run(["-i", proxy, "-an", "-vf", f"fps=1/{gap:.3f},scale=320:-2,tile=4x4", "-q:v", "4", d / "contact_sheet_%02d.jpg"])
        (d / "info.json").write_text(json.dumps({"source_file": src.name, "duration_seconds": round(item["dur"], 1),
                                                 "resolution": f"{item['w']}x{item['h']}", "parts": rows}, indent=2, ensure_ascii=False), encoding="utf-8")

    def make(job, group, f):
        build = api.use("autopromo.build")
        if not build:
            raise RuntimeError("Switch on the Auto promo feature first.")
        ids = []
        for _, p in group:
            status(f, f"WORKING on: {p.name}")
            item = api.app.lib.add(p)
            if not item.get("proxy"):
                job.step(f"Making a small copy of {p.name}", 0.05)
                api.app.lib.prepare(item["id"])
                item = api.app.lib.get(item["id"])
            if api.settings()["review"]:
                try:
                    review_copy(f, item, p)
                except Exception as e:
                    print("review copy:", e)
            ids.append(item["id"])
        label = safe_name(group[0][1].stem) if len(group) == 1 else f"batch_{datetime.now():%Y%m%d_%H%M}"
        res = build(ids, job, name=f"{label}_promo")
        done = threading.Event()
        exp = api.app.export(api.app.projects.get(res["project"]), "normal", f["ready"], f"{label}_promo")
        while exp.state in ("waiting", "working"):
            if job.cancelled or api.stopped.is_set():
                exp.cancel()
            job.note, job.progress = exp.note or "Waiting for another video to finish", 0.5 + exp.progress / 2
            done.wait(0.5)
        if exp.state != "done":
            job.step("Stopping")
            raise RuntimeError(exp.error or "Stopped.")
        return exp.result["file"], res["notes"]

    def scan(job):
        if not lock.acquire(blocking=False):
            return {"made": [], "note": "Already checking."}
        try:
            f = folders()
            todo = new_files(f)
            info.update(checked=time.time(), waiting=[p.name for _, p in todo])
            todo = [(k, p) for k, p in todo if steady(p)]
            groups = [todo] if api.settings()["mode"] == "combine" and todo else [[x] for x in todo]
            made, notes, failed = [], [], []
            for g in groups:
                if api.stopped.is_set():
                    break
                keys = [same(k) for k, _ in g]
                claim, release = api.use("share.claim"), api.use("share.release")
                if claim and not claim(keys, api.stopped):
                    notes.append(f"{g[0][1].name} is being made on another computer.")
                    continue
                row = {"time": datetime.now().isoformat(timespec="seconds")}
                try:
                    out, n = make(job, g, f)
                    made.append(out)
                    notes += n
                    row.update(status="done", output=out)
                except Exception as e:
                    if job.cancelled or api.stopped.is_set():
                        if release:
                            release(keys)
                        break
                    failed.append(f"{g[0][1].name}: {e}")
                    row.update(status="failed", error=str(e)[-300:])
                man = read_json(f["manifest"], {})
                for k, _ in g:
                    man[k] = row
                write_json(f["manifest"], man)
                own = made_files(f) / f"{api.app.settings.device()['key']}.json"
                own.parent.mkdir(parents=True, exist_ok=True)
                write_json(own, dict(read_json(own, {}), **{k: row for k in keys}))
                if release:
                    release(keys)
            info["waiting"] = []
            if groups:
                status(f, f"FINISHED: {', '.join(made)}" if made and not failed else f"PROBLEM: {'; '.join(failed)}" if failed else "STOPPED")
            if failed and not made:
                raise RuntimeError("; ".join(failed))
            return {"made": made, "notes": notes + failed}
        finally:
            lock.release()

    def loop():
        while not api.stopped.wait(float(api.settings()["seconds"])):
            try:
                f = folders()
                info["checked"] = time.time()
                if new_files(f) and not lock.locked():
                    job = api.job("Watch folder", scan)
                    while job.state in ("waiting", "working") and not api.stopped.is_set():
                        time.sleep(1)
            except Exception as e:
                info["note"] = str(e)

    def view(b):
        out = {"auto": api.settings()["auto"], "note": info["note"], "checked": info["checked"], "folder": None, "raw": [], "ready": [],
               "other_app": other_app(),
               "accounts": sorted({account(r) for r in drive_roots()}),
               "choices": [{"path": str(p), "account": account(p), "used": (p / "1_Raw_Upload").is_dir()} for p in find_folders()]}
        try:
            f = folders(create=False)
        except RuntimeError as e:
            out["note"] = str(e)
            return out
        out["folder"], out["exists"], out["account"] = str(f["base"]), f["base"].exists(), account(f["base"])
        if f["raw"].exists():
            fresh = {p for _, p in new_files(f)}
            rows = [p for p in f["raw"].rglob("*") if is_raw(p, f["raw"])]
            rows.sort(key=lambda p: -p.stat().st_mtime)
            out["raw"] = [{"name": str(p.relative_to(f["raw"])), "new": p in fresh, "size": p.stat().st_size} for p in rows[:100]]
        if f["ready"].exists():
            rows = sorted((p for p in f["ready"].glob("*.mp4") if not p.name.endswith(".partial.mp4")), key=lambda p: -p.stat().st_mtime)
            out["ready"] = [p.name for p in rows[:20]]
        return out

    def add(b):
        """Use a raw video in the editor straight from the folder, without copying it."""
        f = folders()
        p = (f["raw"] / str(b["name"])).resolve()
        if f["raw"].resolve() not in p.parents or not p.is_file():
            raise KeyError("file")
        return api.app.add_media(p)

    def show(b):
        f = folders()
        open_path(f["ready" if b.get("what") == "ready" else "raw"])
        return {}

    def to_drive(p, out, job):
        """A video made by hand in the editor is also saved in 2_Ready_to_Post."""
        if not api.settings()["save_ready"] or not base():
            return
        f = folders()
        if out.parent == f["ready"]:
            return
        job.step("Saving in Google Drive")
        stem, k = out.stem, 2
        while (f["ready"] / f"{stem}.mp4").exists():
            stem, k = f"{out.stem}_{k}", k + 1
        for tail in ("_cover.jpg", "_post_text.txt", ".mp4"):
            src = out.with_name(out.stem + tail)
            if src.exists():
                shutil.copyfile(src, f["ready"] / (stem + tail))
        api.app.notices[f"drive:{stem}"] = f"{stem}.mp4 is also in 2_Ready_to_Post."

    def other_app():
        """The old app writes its status every few minutes while it runs."""
        try:
            return time.time() - (folders(create=False)["base"] / "STATUS - Mayas Auto.txt").stat().st_mtime < 900
        except (OSError, RuntimeError):
            return False

    api.service("watch.folders", folders)
    api.service("export.done", to_drive)
    api.route("view", view)
    api.route("add", add)
    api.route("open", show)
    api.route("scan", lambda b: {"job": api.job("Watch folder", scan).id})
    if api.settings()["auto"]:
        threading.Thread(target=loop, daemon=True).start()
