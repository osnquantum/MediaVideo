"""Makes a complete first edit from raw videos. The scene choice and light fix come from the old Mayas Auto Promo app."""
import math
import re
import subprocess
from datetime import datetime
from pathlib import Path

from mediavideo.store import new_id
from mediavideo.util import ASSETS, NOWIN, data_dir, ffmpeg, read_json, safe_name, write_json

ROLES = ["Hook", "Problem", "Curiosity", "Education", "Proof", "Benefit", "Closing"]
SCENE_LEN = [2.6, 3.6, 2.6, 3.6, 3.6, 3.2, 2.6]
SUBSETS = {7: [0, 1, 2, 3, 4, 5, 6], 6: [0, 1, 3, 4, 5, 6], 5: [0, 1, 3, 5, 6], 4: [0, 1, 5, 6], 3: [0, 1, 6], 2: [0, 6], 1: [0]}
MIXED = ["fade", "smoothleft", "flash", "curve", "slideleft", "zoom"]
TARGET_Y = 122.0


def analyze(path):
    """Brightness and movement, twice a second."""
    r = subprocess.run([ffmpeg(), "-v", "error", "-nostdin", "-i", str(path), "-an", "-vf",
                        "fps=2,scale=160:-2,signalstats,metadata=print:file=-", "-f", "null", "-"],
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace", creationflags=NOWIN)
    ts = re.findall(r"pts_time:([\d.]+)", r.stdout)
    ys = re.findall(r"signalstats\.YAVG=([\d.]+)", r.stdout)
    ds = re.findall(r"signalstats\.YDIF=([\d.]+)", r.stdout)
    return [(float(a), float(b), float(c)) for a, b, c in zip(ts, ys, ds)]


def pick_windows(series, dur, k, lens):
    """k good moments in time order, each from its own part of the video: well lit and steady."""
    margin = min(0.4, dur * 0.05)
    end = max(margin + min(1.0, dur * 0.8), dur - 0.45)
    zone = (end - margin) / k
    res = []
    for i in range(k):
        z0, z1 = margin + i * zone, margin + (i + 1) * zone
        length = min(lens[i], zone)
        best, t = None, z0
        while t + length <= z1 + 1e-6:
            pts = [p for p in series if t <= p[0] < t + length]
            y = sum(p[1] for p in pts) / len(pts) if pts else TARGET_Y
            d = sum(p[2] for p in pts) / len(pts) if pts else 0.0
            score = abs(y - TARGET_Y) / TARGET_Y + 0.5 * max(0.0, d - 6.0) / 6.0 + (1.0 if y < 40 else 0.0)
            if best is None or score < best[0]:
                best = (score, t, y)
            t += 0.5
        _, t, y = best or (0, z0, TARGET_Y)
        res.append((t, length, y))
    return res


def choose_scenes(sources, scale):
    total = sum(max(0.0, s["dur"] - 0.6) for s in sources)
    n = max(1, min(7, max(len(sources), int(total // 2.2))))
    idx = SUBSETS[n]
    lens = [SCENE_LEN[i] * scale for i in idx]
    owner = [j % len(sources) for j in range(n)]
    wins = {}
    for si, s in enumerate(sources):
        js = [j for j in range(n) if owner[j] == si]
        if js:
            wins[si] = iter(pick_windows(s["series"], s["dur"], len(js), [lens[j] for j in js]))
    out = []
    for j in range(n):
        t, length, y = next(wins[owner[j]])
        out.append({"src": sources[owner[j]], "in": t, "len": length, "y": y, "role": idx[j]})
    return out


def register(api):
    own = data_dir() / "scripts.json"

    def scripts():
        d = read_json(own, None) or read_json(ASSETS / "scripts.json", {"sets": []})
        return [s for s in d.get("sets", []) if isinstance(s, dict) and s.get("name") and isinstance(s.get("scenes"), list)]

    def save_scripts(b):
        sets = []
        for s in b.get("sets", [])[:200]:
            sets.append({"name": safe_name(s.get("name"), "script"), "rotate": bool(s.get("rotate")), "review": bool(s.get("review")),
                         "keywords": [str(k)[:40] for k in s.get("keywords", [])][:20], "scenes": [str(x)[:300] for x in s.get("scenes", [])][:7],
                         "voice": [str(x)[:800] for x in s.get("voice", [])][:7], "post_text": str(s.get("post_text", ""))[:3000]})
        if not sets:
            raise ValueError("Keep at least one script.")
        write_json(own, {"sets": sets})
        return {"sets": sets}

    def pick_script(name, names):
        sets = scripts()
        for s in sets:
            if name and s["name"] == name:
                return s
        low = " ".join(names).lower()
        for s in sets:
            if any(k and k.lower() in low for k in s.get("keywords", [])):
                return s
        turn = [s for s in sets if s.get("rotate", True)] or sets
        n = int(api.settings().get("turn") or 0)
        api.set(turn=n + 1)
        return turn[n % len(turn)]

    def build(ids, job, script=None, fmt="9:16", name=None):
        """Raw videos in, project out."""
        s = api.settings()
        items = [api.app.lib.get(i) for i in ids]
        items = [i for i in items if i and i["kind"] == "video"]
        if not items:
            raise RuntimeError("Choose at least one video.")
        for n, it in enumerate(items):
            if not it.get("proxy"):
                job.step(f"Making a small copy of {it['name']}", 0.05 + 0.4 * n / len(items))
                api.app.lib.prepare(it["id"])
                items[n] = it = api.app.lib.get(it["id"])
            job.step(f"Looking at {it['name']}", 0.45 + 0.1 * n / len(items))
            it["series"] = analyze(data_dir() / "cache" / it["proxy"])
        job.step("Choosing the best moments", 0.56)
        scenes = choose_scenes(items, float(s["scene_speed"]) / 100)
        sc = pick_script(script, [i["name"] for i in items])
        speak = api.use("voice.speak") if s["voice"] else None
        frame = api.use("brand.frame") if s["frames"] else None
        td = float(s["transition_secs"])
        clips, t, notes = [], 0.0, []
        if frame:
            f = frame("open", fmt)
            clips.append({"id": new_id("c"), "track": "video", "media": f["id"], "start": 0, "dur": 1.8, "in": 0, "noLogo": True, "motion": "gentle"})
            t = 1.8
        words = [w.strip() for w in str(s["highlight_words"]).split(",") if w.strip()]
        style = {"size": s["caption_size"], "color": s["text_color"], "hl": s["hl_color"], "words": words, "box": s["box_color"], "boxAlpha": s["box"]}
        spoken = 0
        for n, x in enumerate(scenes):
            job.step(f"Scene {n + 1} of {len(scenes)}", 0.6 + 0.35 * n / len(scenes))
            text = sc["scenes"][x["role"]] if x["role"] < len(sc["scenes"]) else ""
            line = (sc.get("voice") or [])[x["role"]:x["role"] + 1]
            line = line[0] if line and line[0] else text
            tr = s["transition"] if s["transition"] != "mixed" else MIXED[n % len(MIXED)]
            first = not clips
            length, vo = max(x["len"], min(2.0, x["src"]["dur"] - 0.6)), None
            if speak and line.strip():
                try:
                    vo = speak(line)
                    if vo["note"] and vo["note"] not in notes:
                        notes.append(vo["note"])
                    # the scene becomes longer if the voice needs more time
                    length = max(length, vo["dur"] + (0.15 if first else td * 0.6) + 0.3)
                except Exception as e:
                    notes.append(f"No voice: {e}")
                    speak = None
            src = x["src"]
            start = min(x["in"], max(0.0, src["dur"] - length - td))
            g = 1.0
            if s["light"] == "auto":
                g = min(1.45, max(0.85, math.log(max(x["y"], 20) / 255) / math.log(TARGET_Y / 255)))
            grade = {} if s["light"] == "off" else {"gamma": round(g * 100), "bright": s["brightness"], "contrast": s["contrast"], "sat": s["saturation"]}
            clip = dict({"id": new_id("c"), "track": "video", "media": src["id"], "start": round(t, 3), "dur": round(length, 3), "in": round(start, 3),
                         "fit": "cover" if src["h"] / max(1, src["w"]) >= 1.2 or fmt == "16:9" else "blur", "vol": s["own_sound"],
                         "trans": {"type": "none" if first else tr, "dur": td}}, **grade)
            clips.append(clip)
            at = t + (0.1 if first else td * 0.6)
            if text.strip():
                clips.append({"id": new_id("c"), "track": "text", "text": text, "start": round(at, 3), "dur": round(max(0.6, t + length - at - 0.05), 3),
                              "style": style, "ypos": s["caption_pos"], "anim": "up"})
            if vo:
                clips.append({"id": new_id("c"), "track": "voice", "media": vo["id"], "start": round(at, 3), "dur": round(vo["dur"], 3), "in": 0, "vol": 100})
                spoken += 1
            t += length
        if frame:
            f = frame("close", fmt)
            clips.append({"id": new_id("c"), "track": "video", "media": f["id"], "start": round(t, 3), "dur": 3.4, "in": 0, "noLogo": True, "motion": "gentle",
                          "trans": {"type": "curve", "dur": 0.4}})
            t += 3.4
        if s["music"] != "none" and api.app.lib.get(s["music"]):
            clips.append({"id": new_id("c"), "track": "music", "media": s["music"], "start": 0, "dur": round(t, 3), "in": 0, "vol": s["music_vol"],
                          "loop": True, "fadeIn": 0.3, "fadeOut": 1.4})
        post = api.use("brand.post_text")
        p = api.app.projects.new(name or f"{Path(items[0]['name']).stem} {datetime.now():%d %b %H:%M}", fmt, clips=clips,
                                 post_text=post(sc.get("post_text", "")) if post else sc.get("post_text", ""), script=sc["name"])
        if len(items) == 1 and items[0]["dur"] < 7:
            notes.append(f"Only one short clip ({items[0]['dur']:.0f} seconds), so the video has little to show. Choose 3 to 5 clips together for a better promo.")
        if sc.get("review"):
            notes.append(f"The script \"{sc['name']}\" is a first draft. Read the Nepali before posting.")
        return {"project": p["id"], "scenes": len(scenes), "voices": spoken, "notes": notes}

    api.service("autopromo.build", build)
    api.route("scripts", lambda b: {"sets": scripts(), "roles": ROLES})
    api.route("save_scripts", save_scripts)
    api.route("make", lambda b: {"job": api.job("Auto promo", lambda job: build(list(b["media"])[:20], job, b.get("script"), b.get("format", "9:16"))).id})
