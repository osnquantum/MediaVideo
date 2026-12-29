"""Final check, and the part that Claude Desktop talks to. All video work happens on this computer."""
import base64
import hashlib
import importlib.util
import io
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

from mediavideo import render
from mediavideo.parts import split_video
from mediavideo.store import new_id
from mediavideo.text import STYLE, strip_tags
from mediavideo.util import ROOT, data_dir, num, read_json, run, run_progress, safe_name, write_json

NAME = "mediavideo"
VISUAL = {"scale": (10, 400), "x": (-100, 100), "y": (-100, 100), "opacity": (0, 100), "gamma": (50, 200), "bright": (-40, 40), "contrast": (50, 160), "sat": (0, 200),
          "blur": (0, 30), "speed": (0.25, 4), "vol": (0, 300), "fadeIn": (0, 5), "fadeOut": (0, 5)}
SOUND = {k: VISUAL[k] for k in ("speed", "vol", "fadeIn", "fadeOut")}
TEXT = {"x": (-50, 50), "ypos": (3, 97)}
CHOICE = {"look": render.LOOKS, "motion": render.MOTIONS, "anim": render.TEXT_ANIMS, "fit": ("cover", "blur", "contain", "box")}


def config_files():
    """Where Claude Desktop keeps its list of local connectors."""
    home = Path.home()
    if sys.platform == "darwin":
        return [home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"]
    if sys.platform.startswith("win"):
        out = [Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming") / "Claude" / "claude_desktop_config.json"]
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        out.append(local / "Claude-Data" / "claude_desktop_config.json")
        store = local / "Packages"                                      # Claude from the Microsoft Store
        try:
            out += [d / "LocalCache" / "Roaming" / "Claude" / "claude_desktop_config.json" for d in store.glob("*Claude*") if (d / "LocalCache" / "Roaming" / "Claude").is_dir()]
        except OSError:
            pass
        return out
    return [home / ".config" / "Claude" / "claude_desktop_config.json"]


def register(api):
    spec = importlib.util.spec_from_file_location("mediavideo_feature_claude_check", api.folder / "check.py")
    chk = importlib.util.module_from_spec(spec)
    exec(compile((api.folder / "check.py").read_text(encoding="utf-8"), "check.py", "exec"), chk.__dict__)
    app = api.app

    # ---------- connecting Claude Desktop ----------
    def entry():
        return {"command": sys.executable, "args": [str(ROOT / "claude_connector.py")], "env": {"MEDIAVIDEO_DATA": str(data_dir())}}

    def state(b=None):
        files = [f for f in config_files() if f.parent.is_dir()]
        now = [(read_json(f, {}).get("mcpServers") or {}).get(NAME) for f in files]
        return {"installed": bool(files), "connected": bool(files) and all(now), "current": bool(files) and all(n == entry() for n in now),
                "seen": api.settings().get("seen") or 0}

    def change_config(fn):
        files = [f for f in config_files() if f.parent.is_dir()]
        if not files:
            raise RuntimeError("Claude Desktop was not found on this computer. Install it from claude.ai/download, open it once, then try again.")
        plans = []
        for f in files:
            cfg = {}
            if f.exists() and f.read_text(encoding="utf-8-sig").strip():
                try:
                    cfg = json.loads(f.read_text(encoding="utf-8-sig"))
                    if not isinstance(cfg, dict):
                        raise ValueError
                except ValueError:
                    raise RuntimeError(f"Claude's settings file has a typing mistake, so it was not changed: {f}")
            plans.append((f, cfg))
        for f, cfg in plans:
            if f.exists():
                shutil.copyfile(f, f.with_name("claude_desktop_config.before_mediavideo.json"))
            servers = cfg.setdefault("mcpServers", {})
            fn(servers)
            write_json(f, cfg)
        return state()

    api.route("state", state)
    api.route("connect", lambda b: change_config(lambda s: s.__setitem__(NAME, entry())))
    api.route("disconnect", lambda b: change_config(lambda s: s.pop(NAME, None)))
    api.route("hello", lambda b: (api.set(seen=time.time()), {"version": 1})[1])

    # ---------- looking ----------
    def test_video(p, job, lo=0.0, hi=1.0):
        """A small quick version of the video. Made once for each state of the project."""
        files = {c["media"]: (app.lib.get(c["media"]) or {}).get("path") for c in p["clips"] if c.get("media")}
        lf = render.logo_file()
        key = hashlib.sha1(json.dumps([{k: v for k, v in p.items() if k not in ("name", "updated", "rev", "post_text")}, files, str(lf), lf.stat().st_mtime_ns],
                                      sort_keys=True).encode()).hexdigest()[:18]
        out = data_dir() / "cache" / f"look_{key}.mp4"
        if not out.exists():
            old = sorted((data_dir() / "cache").glob("look_*.mp4"), key=lambda f: f.stat().st_mtime)
            for f in old[:-6]:
                f.unlink(missing_ok=True)
            job.step("Making a quick test version", lo)
            render.render(p, app.lib, out, job, "draft", lo, hi)
        return out

    def check(b):
        p = app.projects.get(b["id"])

        def work(job):
            found, facts = chk.plan_checks(p, app.lib), {}
            if p["clips"] and not any("missing" in f["text"] or "empty" in f["text"] and f["level"] == "fix" for f in found):
                video = test_video(p, job, 0, 0.85)
                job.step("Looking and listening", 0.9)
                more, facts = chk.finished_checks(p, app.lib, video)
                found += [m for m in more if not ("black" in m["text"] and any("gap" in f["text"].lower() and abs(f["time"] - m["time"]) < 0.3 for f in found))]
            found.sort(key=lambda f: (f["level"] != "fix", f["time"]))
            return {"found": found, "facts": facts, "seconds": round(render.project_end(p), 1), "rev": p.get("rev", 0)}
        return {"job": api.job("Final check", work, "heavy").id}

    def look(b):
        """Still pictures from the video with their time, as contact sheets of up to six."""
        p = app.projects.get(b["id"])
        end = render.project_end(p)
        times = [num(t, 0, 0, max(0, end - 0.05)) for t in (b.get("times") or [])][:12]
        if not times:
            n = int(num(b.get("count"), 9, 1, 12))
            times = [end * (i + 0.5) / n for i in range(n)]

        def work(job):
            from PIL import Image, ImageDraw, ImageFont
            video = test_video(p, job, 0, 0.9)
            sheets, tall = [], p["h"] > p["w"]
            fw = (360 if len(times) > 2 else 540) if tall else 520
            fh, cols = round(fw * p["h"] / p["w"]), min(3 if tall else 2, len(times))
            font = ImageFont.truetype(str(ROOT / "assets" / "Poppins-Bold.ttf"), 22)
            for a in range(0, len(times), 6):
                part = times[a:a + 6]
                rows = -(-len(part) // cols)
                sheet = Image.new("RGB", (cols * (fw + 8), rows * (fh + 38)), (20, 26, 30))
                d = ImageDraw.Draw(sheet)
                for i, t in enumerate(part):
                    tmp = data_dir() / "tmp" / f"look_{os.getpid()}_{job.id}_{i}.png"
                    run(["-ss", f"{t:.3f}", "-i", video, "-frames:v", "1", "-vf", f"scale={fw}:{fh}", tmp])
                    x, y = (i % cols) * (fw + 8) + 4, (i // cols) * (fh + 38)
                    if tmp.exists():
                        with Image.open(tmp) as im:
                            sheet.paste(im.convert("RGB"), (x, y + 34))
                        tmp.unlink()
                    d.text((x + 2, y + 2), f"{t:.1f} s", font=font, fill=(255, 255, 255))
                buf = io.BytesIO()
                sheet.save(buf, "JPEG", quality=82)
                name = f"sheet_{job.id}_{a}.jpg"
                (data_dir() / "tmp" / name).write_bytes(buf.getvalue())
                sheets.append(name)
            return {"sheets": sheets, "times": [round(t, 2) for t in times]}
        return {"job": api.job("Pictures for Claude", work, "heavy").id}

    def sheet(b):
        name = Path(str(b["name"])).name
        f = data_dir() / "tmp" / name
        if not name.startswith("sheet_") or not f.exists():
            raise KeyError("picture")
        data = base64.b64encode(f.read_bytes()).decode()
        f.unlink()
        return {"data": data}

    def describe(b):
        p = app.projects.get(b["id"])
        rows = []
        for c in sorted(p["clips"], key=lambda c: (c["start"], c["track"])):
            m = app.lib.get(c["media"]) if c.get("media") else None
            row = {k: v for k, v in c.items() if k != "media" and v is not None}
            if m:
                row["file"] = {"name": m["name"], "kind": m["kind"], "size": f"{m['w']}x{m['h']}" if m["w"] else None, "seconds": round(m["dur"], 2) or None,
                               "frame": m.get("card"), "says": m.get("voice_text")}
                row["file"] = {k: v for k, v in row["file"].items() if v is not None}
            elif c["track"] != "text":
                row["file"] = "missing"
            rows.append(row)
        return {"id": p["id"], "name": p["name"], "format": p["format"], "width": p["w"], "height": p["h"], "seconds": round(render.project_end(p), 2), "clips": rows,
                "logo": p.get("logo"), "sound": p.get("sound"), "post_text": p.get("post_text", "")}

    # ---------- changing ----------
    def versions(pid):
        d = data_dir() / "versions" / pid
        d.mkdir(parents=True, exist_ok=True)
        return d

    def keep(p):
        d = versions(p["id"])
        write_json(d / f"{time.time_ns()}.json", p)
        for f in sorted(d.glob("*.json"))[:-30]:
            f.unlink(missing_ok=True)

    def number(name, v, lo, hi):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise ValueError(f"{name} must be a number from {lo} to {hi}.")
        return v

    def set_fields(p, c, values):
        m = app.lib.get(c["media"]) if c.get("media") else None
        track = c["track"]
        allowed = TEXT if track == "text" else VISUAL if track in ("video", "overlay") else SOUND
        for k, v in values.items():
            if k in ("start", "dur", "in"):
                c[k] = round(number(k, v, 0.1 if k == "dur" else 0, 3600), 3)
            elif k in allowed:
                c[k] = number(k, v, *allowed[k])
            elif k == "text" and track == "text":
                if not isinstance(v, str) or not strip_tags(v) or len(v) > 300:
                    raise ValueError("text must be 1 to 300 letters.")
                c[k] = v
            elif k == "style" and track == "text" and isinstance(v, dict):
                st = dict(STYLE, **(c.get("style") or {}))
                for a, x in v.items():
                    if a in ("size", "boxAlpha"):
                        st[a] = number(a, x, 16 if a == "size" else 0, 320 if a == "size" else 255)
                    elif a in ("color", "hl", "box") and isinstance(x, str) and len(x) == 7 and x[0] == "#" and all(z in "0123456789abcdefABCDEF" for z in x[1:]):
                        st[a] = x
                    elif a == "shadow" and isinstance(x, bool):
                        st[a] = x
                    else:
                        raise ValueError(f"style.{a} is not possible. Use size, boxAlpha, shadow, or color, hl, box as #RRGGBB.")
                c["style"] = st
            elif k == "anim" and track == "text" or k in ("look", "motion", "fit") and track in ("video", "overlay"):
                if v not in CHOICE[k]:
                    raise ValueError(f"{k} must be one of: {', '.join(CHOICE[k])}.")
                c[k] = v
            elif k == "trans" and track in ("video", "overlay") and isinstance(v, dict):
                if v.get("type") not in render.TRANSITIONS:
                    raise ValueError(f"trans.type must be one of: {', '.join(render.TRANSITIONS)}.")
                c[k] = None if v["type"] == "none" else {"type": v["type"], "dur": number("trans.dur", v.get("dur", 0.35), 0.1, 1.5)}
            elif k in ("sharpen", "noLogo", "enhance") and track in ("video", "overlay") and isinstance(v, bool):
                c[k] = v
            elif k == "clean" and track in ("video", "overlay", "voice") and isinstance(v, bool):
                c[k] = v
            else:
                raise ValueError(f"\"{k}\" cannot be changed on a {track} clip.")
        if m and m["kind"] != "image" and not c.get("loop"):
            c["in"] = min(c.get("in") or 0, max(0, m["dur"] - 0.1))
            c["dur"] = round(min(c["dur"], (m["dur"] - c["in"]) / (c.get("speed") or 1)), 3)

    def pack(p, before):
        """Main clips stay next to each other; text, overlays and voice follow the clip they belong to."""
        t = 0.0
        for c in sorted((c for c in p["clips"] if c["track"] == "video"), key=lambda c: c["start"]):
            c["start"] = round(t, 3)
            t += c["dur"]
        now = {c["id"]: c for c in p["clips"] if c["track"] == "video"}
        old_end = max([v[0] + v[1] for k, v in before.items() if v[2] == "video"] or [0])
        for c in p["clips"]:
            was = before.get(c["id"])
            if c["track"] == "music" and was and abs(was[0] + was[1] - old_end) < 0.3:
                c["dur"] = round(max(0.5, t - c["start"]), 3)
            if c["track"] not in ("text", "overlay", "voice", "sfx") or not was or was[0] != c["start"]:
                continue
            for k, (s, d, track) in before.items():
                if track == "video" and s - 0.02 <= was[0] < s + d - 0.02:
                    if k in now:
                        c["start"] = round(max(0, c["start"] + now[k]["start"] - s), 3)
                    break

    def edit(b, by_person=False):
        if not by_person and not api.settings()["edit"]:
            raise RuntimeError("Changing projects is switched off in MediaVideo (Final check > Settings).")
        with app.projects.lock:
            p = app.projects.get(b["id"])
            old = json.loads(json.dumps(p))
            before = {c["id"]: (c["start"], c["dur"], c["track"]) for c in p["clips"]}
            changes = b.get("changes")
            if not isinstance(changes, list) or not 1 <= len(changes) <= 100:
                raise ValueError("Send 1 to 100 changes.")
            made = []
            for n, ch in enumerate(changes, 1):
                try:
                    kind = ch.get("do")
                    c = next((x for x in p["clips"] if x["id"] == ch.get("clip")), None)
                    if kind in ("set", "remove") and not c:
                        raise ValueError(f"there is no clip \"{ch.get('clip')}\".")
                    if kind == "set":
                        set_fields(p, c, ch.get("values") or {})
                    elif kind == "remove":
                        p["clips"].remove(c)
                    elif kind == "add_text":
                        c = {"id": new_id("c"), "track": "text", "text": "", "start": 0, "dur": 2.5, "ypos": 66, "anim": "up", "style": dict(STYLE, boxAlpha=0)}
                        set_fields(p, c, dict({"start": 0}, **(ch.get("values") or {})))
                        if not c["text"]:
                            raise ValueError("text is missing.")
                        p["clips"].append(c)
                        made.append(c["id"])
                    elif kind == "add_frame":
                        frame = api.use("brand.frame")
                        if not frame or ch.get("frame") not in ("open", "close"):
                            raise ValueError("frame must be open or close, and the Brand feature must be on.")
                        f = frame(ch["frame"], p["format"])
                        if any((app.lib.get(x.get("media")) or {}).get("card") == ch["frame"] for x in p["clips"] if x.get("media")):
                            raise ValueError(f"there already is an {ch['frame']} frame.")
                        end = max([x["start"] + x["dur"] for x in p["clips"] if x["track"] == "video"] or [0])
                        c = {"id": new_id("c"), "track": "video", "media": f["id"], "start": -1 if ch["frame"] == "open" else end, "dur": 1.8 if ch["frame"] == "open" else 3.4,
                             "in": 0, "noLogo": True, "motion": "gentle"}
                        if ch["frame"] == "close" and end:
                            c["trans"] = {"type": "curve", "dur": 0.4}
                        p["clips"].append(c)
                        made.append(c["id"])
                    elif kind == "project":
                        for k, v in (ch.get("values") or {}).items():
                            if k == "post_text" and isinstance(v, str) and len(v) <= 3000:
                                p[k] = v
                            elif k == "logo" and isinstance(v, dict) and set(v) <= {"on", "pos", "size", "style"} and v.get("pos", "top_center") in render.LOGO_POS \
                                    and v.get("style", "white") in ("transparent", "white", "white_plate") and isinstance(v.get("on", True), bool):
                                number("logo.size", v.get("size", 40), 12, 80)
                                p["logo"] = dict(p.get("logo") or {}, **v)
                            elif k == "sound" and isinstance(v, dict) and set(v) <= {"duck", "level"} and all(isinstance(x, bool) for x in v.values()):
                                p["sound"] = dict(p.get("sound") or {}, **v)
                            else:
                                raise ValueError(f"\"{k}\" cannot be set like this.")
                    else:
                        raise ValueError("do must be set, remove, add_text, add_frame or project.")
                except (ValueError, TypeError, AttributeError) as e:
                    raise ValueError(f"Nothing was changed. Change {n}: {e}")
            if b.get("close_gaps", True):
                pack(p, before)
            keep(old)
            app.projects.save(p, outside=True)
        return dict(describe({"id": p["id"]}), new_clips=made)

    def undo(b):
        if not api.settings()["edit"]:
            raise RuntimeError("Changing projects is switched off in MediaVideo (Final check > Settings).")
        app.projects.get(b["id"])
        files = sorted(versions(b["id"]).glob("*.json"))
        if not files:
            raise RuntimeError("There is no earlier version of this project.")
        p = read_json(files[-1], None)
        app.projects.save(p, outside=True)
        files[-1].unlink()
        return describe({"id": b["id"]})

    def make(b):
        if not api.settings()["make"]:
            raise RuntimeError("Making videos is switched off for Claude in MediaVideo (Final check > Settings).")
        p = app.projects.get(b["id"])
        return {"job": app.export(p, "best" if b.get("quality") == "best" else "normal").id}

    # ---------- checking through Google Drive: MediaVideo puts a small copy there, Claude puts its corrections beside it ----------
    def review_folder(p):
        get = api.use("watch.folders")
        if not get:
            raise RuntimeError("Switch on the Watch folder feature first.")
        return get()["review"] / f"{safe_name(p['name'])}_{p['id'][-4:]}"

    def pack_for_drive(p, video, job):
        d = review_folder(p)
        d.mkdir(parents=True, exist_ok=True)
        dur = max(1.0, render.project_end(p))
        tmp = data_dir() / "tmp" / f"drive_{job.id}.mp4"
        try:
            job.step("Check copy for Google Drive")
            source = video
            if Path(video).stat().st_size > 60_000_000:                       # a long video: a lighter copy is enough for the check
                source = tmp
                run_progress(["-i", video, "-vf", "scale='if(gt(iw,ih),-2,720)':'if(gt(iw,ih),720,-2)'", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-g", "60",
                              "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", tmp], dur, None)
            rows = split_video(source, d, "video")                           # parts under 10 MB, which Claude can open; only changed parts are uploaded again
            run(["-i", video, "-an", "-vf", f"fps={12 / dur:.5f},scale=360:-2,tile=4x3", "-frames:v", "1", "-q:v", "4", d / "pictures.jpg"])
            job.step("Checking the video")
            found = chk.plan_checks(p, app.lib)
            more, facts = chk.finished_checks(p, app.lib, video)
            for old in d.glob("claude_changes*.json"):                      # corrections for an earlier version
                old.replace(d / f"old_{int(time.time())}_{old.name}")
            info = dict(describe({"id": p["id"]}), rev=p.get("rev", 0), check=found + more, facts=facts, parts=rows, made=time.strftime("%Y-%m-%d %H:%M"),
                        how_to_answer={"file": "claude_changes.json in this folder", "content": {"project": p["id"], "note": "what and why, in plain words",
                                                                                                 "changes": [{"do": "set", "clip": "<id>", "values": {}}]}})
            (d / "project.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
        finally:
            tmp.unlink(missing_ok=True)
        return d

    def after_export(p, out, job):
        if api.settings()["drive"] and api.use("watch.folders"):
            try:
                review_folder(p)
            except RuntimeError:
                return                                                       # no Drive folder on this computer
            pack_for_drive(p, out, job)

    def send(b):
        p = app.projects.get(b["id"])

        def work(job):
            d = pack_for_drive(p, test_video(p, job, 0, 0.8), job)
            return {"folder": d.name}
        return {"job": api.job("Send to Google Drive", work, "heavy").id}

    def waiting(p):
        """Corrections from Claude that are waiting in Drive for this project."""
        try:
            f = review_folder(p) / "claude_changes.json"
            d = read_json(f, None) if f.exists() else None
        except (OSError, RuntimeError):
            return None, None
        if not isinstance(d, dict) or d.get("project") != p["id"] or not isinstance(d.get("changes"), list) or not d["changes"]:
            return None, None
        return f, d

    def inbox(b):
        p = app.projects.get(b["id"])
        _, d = waiting(p)
        return {"waiting": d and {"count": len(d["changes"]), "note": str(d.get("note") or "")[:2000], "older": d.get("rev") not in (None, p.get("rev", 0))}}

    def use_changes(b):
        """The person pressed the button, so this also works when Claude itself may not change projects."""
        p = app.projects.get(b["id"])
        f, d = waiting(p)
        if not d:
            raise RuntimeError("There are no corrections waiting.")
        r = edit({"id": p["id"], "changes": d["changes"], "close_gaps": d.get("close_gaps", True)}, by_person=True)
        f.replace(f.with_name(f"used_{int(time.time())}_claude_changes.json"))
        return {"count": len(d["changes"]), "seconds": r["seconds"]}

    def listen():
        told = set()
        while not api.stopped.wait(20):
            try:
                for row in app.projects.list()[:12]:
                    p = app.projects.get(row["id"])
                    f, d = waiting(p)
                    if d and (p["id"], f.stat().st_mtime) not in told:
                        told.add((p["id"], f.stat().st_mtime))
                        app.notices[f"claude:{p['id']}:{f.stat().st_mtime}"] = f"Claude has {len(d['changes'])} corrections for \"{p['name']}\". Open Final check to see them."
            except Exception as e:
                print("Final check:", e)

    api.service("export.done", after_export)
    threading.Thread(target=listen, daemon=True).start()
    for name, fn in (("send", send), ("inbox", inbox), ("use", use_changes)):
        api.route(name, fn)
    for name, fn in (("check", check), ("look", look), ("sheet", sheet), ("describe", describe), ("edit", lambda b: edit(b)), ("undo", undo), ("make", make)):
        api.route(name, fn)
    api.route("projects", lambda b: {"projects": app.projects.list()[:40]})
