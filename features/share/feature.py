"""Work on several computers through Google Drive.

4_MediaVideo_Projects/
  computers/<computer>.json               which computers take part, and when they were last seen
  projects/<project>.<computer>.json      the project as that computer last saved it
  media/                                  files that were not in Drive yet (voice, music, videos added from the computer)
  work/<fingerprint>/                     preview copy in small parts, picture strip and sound wave, so they are made only once
  claims/                                 "I am making this one", so that two computers do not make the same promo

A computer only ever writes files with its own name on them, so Drive never has to choose between two versions. Every project
carries a counter for each computer. That shows whether a version is newer, older, or was changed in two places at once.
"""
import hashlib
import json
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path

from mediavideo.parts import fingerprint, join_video, put, split_video
from mediavideo.store import ID_RE, new_id
from mediavideo.util import data_dir, read_json, write_json

LOCAL_ONLY = ("path", "proxy", "strip", "strip_n", "wave", "ready", "missing", "mtime", "added", "builtin")
BIG = 30_000_000


class Later(Exception):
    pass


def newer(a, b):
    """True if version a contains everything from version b."""
    return all(a.get(k, 0) >= n for k, n in b.items())


def merged(a, b):
    return {k: max(a.get(k, 0), b.get(k, 0)) for k in {**a, **b}}


def same_video(a, b):
    drop = ("rev", "updated", "by")
    return json.dumps({k: v for k, v in a.items() if k not in drop}, sort_keys=True) == json.dumps({k: v for k, v in b.items() if k not in drop}, sort_keys=True)


def register(api):
    app, lock = api.app, threading.Lock()
    me = app.settings.device()
    info = {"note": "", "checked": 0, "error": ""}
    state_file = data_dir() / "projects" / "_sync.json"
    seen_files, tried = {}, {}

    def root():
        """The shared folder, or None while Google Drive is not open. Never made up: a missing Drive must not become an empty local folder."""
        get = api.use("watch.folders")
        if not api.settings()["on"] or not get:
            return None
        try:
            base = get(create=False)["base"]
        except (RuntimeError, OSError):
            return None
        if not base.is_dir():
            return None
        r = base / "4_MediaVideo_Projects"
        for name in ("computers", "projects", "media", "work", "claims"):
            (r / name).mkdir(parents=True, exist_ok=True)
        return r

    # ---------- files ----------
    def inside(base, rel):
        p = (base / str(rel)).resolve()
        return p if base.resolve() in p.parents else None

    def fp_of(it):
        if it.get("fp"):
            return it["fp"]
        fp = fingerprint(it["path"])
        app.lib.update(it["id"], fp=fp)
        return fp

    def work_dir(r, fp):
        return r / "work" / fp if re.fullmatch(r"[0-9a-f]{20}", str(fp)) else None

    def share_work(r, it):
        """Preview copy, picture strip and sound wave. The list is written last, so a half finished set is never used."""
        d = work_dir(r, fp_of(it))
        if (d / "info.json").exists() or not it.get("ready"):
            return
        cache, out = data_dir() / "cache", {"name": it["name"], "dur": it["dur"], "strip_n": it.get("strip_n"), "parts": [], "files": {}}
        if it.get("proxy"):
            info["note"] = f"Saving the working copy of {it['name']}"
            out["parts"] = split_video(cache / it["proxy"], d)
        for k, name in (("strip", "strip.jpg"), ("wave", "wave.png")):
            if it.get(k) and (cache / it[k]).exists():
                put(cache / it[k], d / name)
                out["files"][k] = {"file": name, "size": (d / name).stat().st_size}
        d.mkdir(parents=True, exist_ok=True)
        write_json(d / "info.json", out)

    def fetch(it):
        """Called before a preview copy is made: if another computer already made it, use that one."""
        r = root()
        if not r or it.get("builtin"):
            return None
        try:
            d = work_dir(r, fp_of(it))
            w = read_json(d / "info.json", None)
            if not w or (it["kind"] == "video" and not w["parts"]):
                return None
            cache, got = data_dir() / "cache", {"ready": True}
            for k, f in w["files"].items():
                src = d / Path(f["file"]).name
                if k not in ("strip", "wave") or not src.is_file() or src.stat().st_size != f["size"]:
                    return None
                got[k] = f"{it['id']}_{k}{src.suffix}"
                shutil.copyfile(src, cache / got[k])
            if w["parts"]:
                got.update(proxy=f"{it['id']}_proxy.mp4", strip_n=w["strip_n"])
                join_video(d, w["parts"], cache / got["proxy"])
            return got
        except (OSError, RuntimeError, KeyError, TypeError):
            return None

    def give(r, it, quick):
        """Make sure a file can be reached from the other computers, and say where it is."""
        base, path = r.parent, Path(it["path"])
        out = {k: v for k, v in it.items() if k not in LOCAL_ONLY}
        try:
            out["rel"] = path.resolve().relative_to(base.resolve()).as_posix()
            out["fp"] = fp_of(it) if path.exists() else it.get("fp")
            return out
        except ValueError:
            pass
        if not path.exists():
            return dict(out, rel=None)
        size = path.stat().st_size
        if size > api.settings()["max_mb"] * 1e6:
            info["error"] = f"{it['name']} is too big to copy to Google Drive. Put it in 1_Raw_Upload, or raise the limit in the settings."
            return dict(out, rel=None)
        out["fp"] = fp_of(it)
        dest = r / "media" / f"{out['fp']}{path.suffix.lower()}"
        if not dest.exists() or dest.stat().st_size != size:
            if quick and size > BIG:
                raise Later()
            info["note"] = f"Copying {it['name']} to Google Drive"
            put(path, dest)
        out["rel"] = dest.relative_to(base).as_posix()
        return out

    def take(r, rows):
        for m in rows:
            mid = str(m.get("id") or "")
            if not ID_RE.match(mid) or mid.startswith("builtin_") or m.get("kind") not in ("video", "audio", "image"):
                continue
            path = inside(r.parent, m["rel"]) if m.get("rel") else None
            old = app.lib.get(mid)
            if old and (Path(old["path"]).exists() or not path):
                continue
            clean = {k: v for k, v in m.items() if k not in LOCAL_ONLY + ("rel",)}
            app.lib.put(dict(old or {}, **clean, path=str(path or r / "media" / "not_shared"), added=(old or {}).get("added") or time.time()))

    def prepare_new(r):
        """Files that came from another computer, as soon as Google Drive has them."""
        for it in app.lib.list():
            if it.get("ready") or it.get("builtin") or it["kind"] == "image" or not it.get("fp"):
                continue
            here = (work_dir(r, it["fp"]) or r / "x") / "info.json"
            stamp = (here.exists(), not it["missing"])
            if any(stamp) and tried.get(it["id"]) != stamp:
                tried[it["id"]] = stamp
                app.jobs.add("import", f"Getting {it['name']} from Google Drive", lambda job, mid=it["id"]: app.lib.prepare(mid, job))

    # ---------- projects ----------
    def read_all(r):
        found = {}
        for f in (r / "projects").glob("p_*.json"):
            try:
                s = f.stat()
                key = (s.st_mtime_ns, s.st_size)
                if seen_files.get(f.name, (None,))[0] != key:
                    seen_files[f.name] = (key, read_json(f, None))
                d = seen_files[f.name][1]
                if isinstance(d, dict) and ID_RE.match(str(d.get("id"))) and isinstance(d.get("seen"), dict) and (d.get("gone") or isinstance(d["project"].get("clips"), list)):
                    found.setdefault(d["id"], []).append(d)
                else:
                    seen_files.pop(f.name, None)             # half written or still arriving: look again next time
            except (OSError, KeyError, AttributeError):
                continue
        return found

    def publish(r, pid, p, vv, saved, quick):
        d = {"id": pid, "computer": me["key"], "name": me["name"], "seen": vv, "saved": saved}
        if p is None:
            d["gone"] = True
        else:
            media = []
            for mid in dict.fromkeys(c.get("media") for c in p["clips"] if c.get("media")):
                it = app.lib.get(mid)
                if it and not it.get("builtin"):
                    media.append(give(r, it, quick))
                    if not quick:
                        try:
                            share_work(r, app.lib.get(mid))
                        except (OSError, RuntimeError) as e:
                            info["error"] = str(e)[-200:]
            d.update(project={k: v for k, v in p.items() if k not in ("rev", "by")}, media=media)
        write_json(r / "projects" / f"{pid}.{me['key']}.json", d)

    def pull(r, d):
        if d.get("gone"):
            app.projects.remove(d["id"])
            return None
        take(r, d.get("media") or [])
        p = dict(d["project"], id=d["id"])
        p.pop("rev", None)
        return app.projects.save(p, outside=str(d.get("name") or "Another computer"), updated=d["saved"])

    def one(r, pid, remote, st, quick, at_once):
        try:
            p = app.projects.get(pid)
        except KeyError:
            p = None
        s = st.get(pid) or {"seen": {}, "rev": None, "gone": False, "saved": 0}
        vv, saved, gone, news = dict(s["seen"]), s["saved"], s["gone"], False
        deleted = p is None and not gone and s["rev"] is not None and app.projects.was_removed(pid)
        changed = p is not None and p.get("rev") != s["rev"]
        if p is None and not deleted and not gone and s["rev"] is not None:
            vv, s = {}, dict(s, rev=None)                    # the file was lost here, so take it from Drive again
        if changed and not at_once and time.time() - p.get("updated", 0) < 3:
            return False                                     # someone is working on it right now
        if changed or deleted:
            vv[me["key"]] = vv.get(me["key"], 0) + 1
            saved, gone = (p["updated"] if p else time.time()), p is None
        send = changed or deleted
        for d in sorted(remote, key=lambda d: (d.get("saved", 0), d.get("computer", ""))):
            if d.get("computer") == me["key"] or newer(vv, d["seen"]):
                continue
            there_gone = bool(d.get("gone"))
            if newer(d["seen"], vv):
                p, vv, saved, gone, news = pull(r, d), dict(d["seen"]), d["saved"], there_gone, True
                continue
            # changed in two places at once
            if gone or there_gone or same_video(p, d["project"]):
                if gone and not there_gone:                  # deleting never wins from working on it
                    p, saved, gone, news = pull(r, d), d["saved"], False, True
                vv, send = merged(vv, d["seen"]), True
            elif (saved, me["key"]) < (d["saved"], d["computer"]):
                mine = json.loads(json.dumps(p))             # the newest keeps the name, the other one becomes a copy: nothing is lost
                mine.update(id=new_id("p"), name=f"{p['name']} ({me['name']})"[:120])
                app.projects.save(mine)
                p, vv, saved, news, send = pull(r, d), merged(vv, d["seen"]), d["saved"], True, True
                app.notices[f"share:{mine['id']}"] = f"\"{p['name']}\" was changed on two computers. The version from this computer is saved as \"{mine['name']}\"."
        if p is None and not gone:
            return news
        if send or not any(newer(d["seen"], vv) for d in remote):
            publish(r, pid, p, vv, saved, quick)
        st[pid] = {"seen": vv, "rev": p.get("rev") if p else 0, "gone": gone, "saved": saved}
        return news

    def sync(quick=False, at_once=False):
        if not lock.acquire(timeout=8 if quick else 120):
            return False
        try:
            r = root()
            if not r:
                info["error"] = "Google Drive is not open on this computer, or there is no \"Mayas Auto\" folder. See Watch folder."
                return False
            info["error"] = ""
            hello(r)
            remote, st, news = read_all(r), read_json(state_file, {}), False
            todo, done = sorted({x["id"] for x in app.projects.list()} | set(remote) | set(st)), set()
            while todo:
                pid = todo.pop(0)
                done.add(pid)
                try:
                    news |= bool(one(r, pid, remote.get(pid, []), st, quick, quick or at_once))
                    write_json(state_file, st)
                except Later:
                    pass
                except OSError as e:
                    info["error"] = f"Google Drive: {e}"
                if not todo:                                 # a copy that was just made goes along in the same round
                    todo = [x["id"] for x in app.projects.list() if x["id"] not in done]
            if not quick:
                prepare_new(r)
                here = str(r.parent.resolve())
                for it in app.lib.list():                    # raw videos from the shared folder, also when no project uses them yet
                    if it.get("ready") and it.get("proxy") and not it.get("missing") and str(Path(it["path"]).resolve()).startswith(here) and tried.get("w" + it["id"]) is None:
                        tried["w" + it["id"]] = 1
                        share_work(r, it)
            if news:
                app.news += 1
            info.update(note="", checked=time.time())
            return True
        finally:
            lock.release()

    # ---------- the computers, and who makes what ----------
    def hello(r):
        f = r / "computers" / f"{me['key']}.json"
        if time.time() - (read_json(f, {}).get("time") or 0) > 240:
            write_json(f, {"key": me["key"], "name": me["name"], "time": time.time()})

    def others(r):
        rows = [read_json(f, None) for f in (r / "computers").glob("*.json")]
        return [d for d in rows if d and d.get("key") != me["key"] and d.get("time")]

    def busy_elsewhere():
        """Other computers that are switched on now."""
        r = root()
        return [d["name"] for d in others(r) if time.time() - d["time"] < 900] if r else []

    def mark(key):
        return hashlib.sha1(key.encode("utf-8")).hexdigest()[:20]

    def claims(r):
        out = []
        for f in (r / "claims").glob("*.json"):
            d = read_json(f, None)
            if d and time.time() - d.get("time", 0) < 3 * 3600:
                out.append(d)
        return out

    def claimed():
        r = root()
        return {d["what"] for d in claims(r) if d["computer"] != me["key"]} if r else set()

    def claim(keys, stop):
        """Say that this computer makes these. If another one said so first, leave it to that one."""
        r = root()
        if not r or not busy_elsewhere():
            return True
        now, marks = time.time(), [mark(k) for k in keys]
        for m in marks:
            write_json(r / "claims" / f"{m}.{me['key']}.json", {"what": m, "computer": me["key"], "name": me["name"], "time": now})
        stop.wait(api.settings().get("claim_wait", 25))      # time for Google Drive to bring the claims of the others
        if any(d["what"] in marks and d["computer"] != me["key"] and (d["time"], d["computer"]) < (now, me["key"]) for d in claims(r)):
            release(keys)
            return False
        return True

    def release(keys):
        r = root()
        for k in keys if r else []:
            (r / "claims" / f"{mark(k)}.{me['key']}.json").unlink(missing_ok=True)

    # ---------- panel ----------
    def view(b):
        r = root()
        rows = sorted(others(r), key=lambda d: -d["time"]) if r else []
        return {"on": api.settings()["on"], "me": me["name"], "folder": str(r) if r else None, "note": info["note"], "error": info["error"], "checked": info["checked"],
                "computers": [{"name": d["name"], "time": d["time"], "now": time.time() - d["time"] < 900} for d in rows]}

    def now(b):
        def work(job):
            job.step("Looking in Google Drive")
            if not sync(at_once=True):
                raise RuntimeError(info["error"] or "Google Drive could not be reached.")
            return {"computers": len(view({})["computers"])}
        return {"job": api.job("Google Drive", work).id}

    def loop():
        while not api.stopped.is_set():
            try:
                sync()
            except Exception as e:
                info["error"] = str(e)[-300:]
                print("Your computers:", e)
            api.stopped.wait(api.settings()["seconds"])

    def last():
        app.lib.fetch = None
        try:
            sync(quick=True)                                 # the last changes, before MediaVideo closes
        except Exception as e:
            print("Your computers:", e)

    for name, fn in (("view", view), ("now", now)):
        api.route(name, fn)
    for name, fn in (("share.claim", claim), ("share.release", release), ("share.claimed", lambda: claimed()), ("share.mark", mark), ("share.others", busy_elsewhere)):
        api.service(name, fn)
    if api.settings()["on"]:
        app.lib.fetch = fetch
        api.on_stop(last)
        if api.settings().get("loop", True):
            threading.Thread(target=loop, daemon=True).start()
