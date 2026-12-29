"""Makes a complete first edit from raw videos. The scene choice and light fix come from the old Mayas Auto Promo app."""
import math
import re
import subprocess
from datetime import datetime
from pathlib import Path

from mediavideo import speech
from mediavideo.store import new_id
from mediavideo.util import ASSETS, NOWIN, data_dir, ffmpeg, read_json, safe_name, write_json

ROLES = ["Hook", "Problem", "Curiosity", "Education", "Proof", "Benefit", "CTA"]
KINDS = {"interview": "Interview", "training": "Training", "offers": "Offers", "services": "Services"}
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
        builtin = read_json(ASSETS / "scripts.json", {"sets": []}).get("sets", [])
        d = read_json(own, None)
        sets = d.get("sets", []) if d else builtin
        if d:
            # scripts that came with an update (for example the training and offers scripts) are added to your own list
            have = {x.get("name") for x in sets if isinstance(x, dict)} | set(d.get("removed", []))
            sets = sets + [x for x in builtin if x.get("name") not in have and x.get("type", "services") != "services"]
        return [s for s in sets if isinstance(s, dict) and s.get("name") and isinstance(s.get("scenes"), list)]

    def save_scripts(b):
        sets = []
        for s in b.get("sets", [])[:200]:
            sets.append({"name": safe_name(s.get("name"), "script"), "type": s.get("type") if s.get("type") in KINDS else "services",
                         "rotate": bool(s.get("rotate")), "review": bool(s.get("review")),
                         "keywords": [str(k)[:40] for k in s.get("keywords", [])][:20], "scenes": [str(x)[:300] for x in s.get("scenes", [])][:7],
                         "voice": [str(x)[:800] for x in s.get("voice", [])][:7], "post_text": str(s.get("post_text", ""))[:3000]})
        if not sets:
            raise ValueError("Keep at least one script.")
        names = {x["name"] for x in sets}
        removed = [x.get("name") for x in read_json(ASSETS / "scripts.json", {"sets": []}).get("sets", []) if x.get("name") not in names]
        write_json(own, {"sets": sets, "removed": removed})
        return {"sets": sets}

    def pick_script(name, names, kind="services"):
        every = scripts()
        for s in every:
            if name and s["name"] == name:
                return s
        sets = [s for s in every if s.get("type", "services") == kind] or every
        low = " ".join(names).lower()
        for s in sets:
            if any(k and k.lower() in low for k in s.get("keywords", [])):
                return s
        turn = [s for s in sets if s.get("rotate", True)] or sets
        n = int(api.settings().get("turn") or 0)
        api.set(turn=n + 1)
        return turn[n % len(turn)]

    def sfx(clips, name, at, s):
        """A short sound effect on its own track."""
        it = api.app.lib.get(f"builtin_sfx_{name}")
        if not it or not s.get("sfx", True) or float(s.get("sfx_vol", 60)) <= 0:
            return
        clips.append({"id": new_id("c"), "track": "sfx", "media": it["id"], "start": round(max(0.0, at), 3), "dur": round(it["dur"], 3), "in": 0,
                      "vol": float(s.get("sfx_vol", 60))})

    def contact(clips, start, dur, style, s):
        """Phone and address under the caption while the CTA plays."""
        info = api.use("brand.info")
        b = info() if info else {}
        bits = [x for x in (str(b.get("phone") or "").strip(), str(b.get("address") or "").strip()) if x]
        if not s.get("contact", True) or not bits or dur < 0.8:
            return
        clips.append({"id": new_id("c"), "track": "text", "text": " | ".join(bits), "start": round(start, 3), "dur": round(dur, 3),
                      "style": dict(style, size=max(40, int(float(style.get("size", 92)) * 0.55)), words=[], boxAlpha=max(150, int(style.get("boxAlpha") or 0))),
                      "ypos": 84, "anim": "fade"})

    def grade_for(y, s):
        g = 1.0
        if s["light"] == "auto":
            g = min(1.45, max(0.85, math.log(max(y, 20) / 255) / math.log(TARGET_Y / 255)))
        if s["light"] == "off":
            return {}
        return {"gamma": round(g * 100), "bright": s["brightness"], "contrast": s["contrast"], "sat": s["saturation"]}

    def interview(items, job, fmt, name, s):
        """No voice-over: the person's own words. Umm, long pauses and repeats come out, the best sentences go in
        HOOK > Problem > Curiosity > Education > Proof > Benefit > CTA order, and the captions follow the speech."""
        listen = api.use("voice.transcribe")
        frame = api.use("brand.frame") if s["frames"] else None
        notes, sents, plain = [], [], []
        for n, it in enumerate(items):
            job.step(f"Listening to {it['name']}", 0.1 + 0.4 * n / len(items))
            words = None
            if listen:
                try:
                    words = listen(it["path"])["words"]
                except Exception as e:
                    if not any("speech to text" in x.lower() or "elevenlabs" in x.lower() for x in notes):
                        notes.append(f"{e} Only the pauses were cut; captions were not made.")
            if words:
                kept = speech.clean_words(words)
                for x in speech.sentences(kept):
                    x["src"] = it
                    sents.append(x)
            else:
                quiet = speech.silences(it["path"])
                for a, b in speech.speech_parts(it["dur"], quiet):
                    plain.append((it, a, b))
        td = float(s["transition_secs"])
        words_hl = [w.strip() for w in str(s["highlight_words"]).split(",") if w.strip()]
        style = {"size": s["caption_size"], "color": s["text_color"], "hl": s["hl_color"], "words": words_hl, "box": s["box_color"], "boxAlpha": s["box"]}
        clips, t = [], 0.0
        if frame:
            f = frame("open", fmt)
            clips.append({"id": new_id("c"), "track": "video", "media": f["id"], "start": 0, "dur": 1.6, "in": 0, "noLogo": True, "motion": "gentle"})
            t = 1.6
        job.step("Putting the best sentences in order", 0.6)
        cta_at = None
        if sents:
            order = speech.arrange(sents, float(s.get("interview_len", 60)))
            last_role = None
            for k, (role, x) in enumerate(order):
                it = x["src"]
                segs = speech.segments(x["words"])
                first_seg = True
                mapping = []
                for j, (a, b) in enumerate(segs):
                    new_part = first_seg and last_role is not None and role != last_role
                    tr = (s["transition"] if s["transition"] != "mixed" else MIXED[k % len(MIXED)]) if new_part else "none"
                    c = dict({"id": new_id("c"), "track": "video", "media": it["id"], "start": round(t, 3), "dur": round(b - a, 3), "in": round(a, 3),
                              "fit": "cover" if it["h"] / max(1, it["w"]) >= 1.2 or fmt == "16:9" else "blur", "vol": 100,
                              "clean": bool(s.get("clean_sound", True)), "enhance": bool(s.get("enhance", True)),
                              # every second part a little closer, so the cuts inside a sentence look like a camera change
                              "scale": 100 if j % 2 == 0 else 108,
                              "trans": {"type": tr, "dur": td} if tr != "none" else None}, **grade_for(TARGET_Y, s))
                    if c["trans"] is None:
                        del c["trans"]
                    clips.append(c)
                    if new_part:
                        sfx(clips, "whoosh", t - 0.18, s)
                    mapping.append((a, b, t))
                    t += b - a
                    first_seg = False
                if role == 6 and cta_at is None:
                    cta_at = mapping[0][2] if mapping else t

                def when(src_t):
                    for a, b, at in mapping:
                        if src_t <= b + 0.05:
                            return at + max(0.0, min(src_t, b) - a)
                    return mapping[-1][2] + (mapping[-1][1] - mapping[-1][0]) if mapping else 0.0
                chunks = speech.caption_chunks(x["words"])
                for q, ch in enumerate(chunks):
                    a0, b0 = when(ch["start"]), when(ch["end"]) + 0.12
                    if q + 1 < len(chunks):
                        b0 = min(b0, when(chunks[q + 1]["start"]) - 0.02)      # never two captions at once
                    clips.append({"id": new_id("c"), "track": "text", "text": ch["text"], "start": round(a0, 3), "dur": round(max(0.35, b0 - a0), 3),
                                  "style": style, "ypos": s["caption_pos"], "anim": "pop" if k == 0 and q == 0 else "up"})
                    if k == 0 and q == 0:
                        sfx(clips, "pop", a0, s)
                last_role = role
        else:
            for k, (it, a, b) in enumerate(plain):
                c = dict({"id": new_id("c"), "track": "video", "media": it["id"], "start": round(t, 3), "dur": round(b - a, 3), "in": round(a, 3),
                          "fit": "cover" if it["h"] / max(1, it["w"]) >= 1.2 or fmt == "16:9" else "blur", "vol": 100,
                          "clean": bool(s.get("clean_sound", True)), "enhance": bool(s.get("enhance", True)), "scale": 100 if k % 2 == 0 else 108},
                         **grade_for(TARGET_Y, s))
                clips.append(c)
                t += b - a
                if t > float(s.get("interview_len", 60)):
                    break
        if t < 0.5 + (1.6 if frame else 0):
            raise RuntimeError("No speech was found in these videos.")
        end_main = t
        if cta_at is not None:
            contact(clips, cta_at, end_main - cta_at, style, s)
        if frame:
            f = frame("close", fmt)
            clips.append({"id": new_id("c"), "track": "video", "media": f["id"], "start": round(t, 3), "dur": 3.4, "in": 0, "noLogo": True, "motion": "gentle",
                          "trans": {"type": "curve", "dur": 0.4}})
            sfx(clips, "whoosh", t - 0.18, s)
            sfx(clips, "ding", t + 0.45, s)
            t += 3.4
        else:
            sfx(clips, "ding", max(0.0, t - 1.2), s)
        mvol = float(s.get("interview_music", 35))
        if s["music"] != "none" and mvol > 0 and api.app.lib.get(s["music"]):
            clips.append({"id": new_id("c"), "track": "music", "media": s["music"], "start": 0, "dur": round(t, 3), "in": 0, "vol": mvol,
                          "loop": True, "fadeIn": 0.3, "fadeOut": 1.4})
        post = api.use("brand.post_text")
        hook = sents and speech.arrange(sents, float(s.get("interview_len", 60)))[0][1]["text"] or ""
        p = api.app.projects.new(name or f"{Path(items[0]['name']).stem} interview {datetime.now():%d %b %H:%M}", fmt, clips=clips,
                                 post_text=post(hook) if post else hook, script="interview")
        if sents:
            notes.append(f"{len(sents)} sentences found; umm, pauses and repeats were taken out. Check the order and the captions before posting.")
        return {"project": p["id"], "scenes": len([c for c in clips if c["track"] == "video"]), "voices": 0, "notes": notes}

    def build(ids, job, script=None, fmt="9:16", name=None, kind=None):
        """Raw videos in, project out."""
        s = api.settings()
        kind = kind if kind in KINDS else s.get("kind", "services")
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
        if kind == "interview":
            return interview(items, job, fmt, name, s)
        job.step("Choosing the best moments", 0.56)
        scenes = choose_scenes(items, float(s["scene_speed"]) / 100)
        sc = pick_script(script, [i["name"] for i in items], kind)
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
            grade = grade_for(x["y"], s)
            clip = dict({"id": new_id("c"), "track": "video", "media": src["id"], "start": round(t, 3), "dur": round(length, 3), "in": round(start, 3),
                         "fit": "cover" if src["h"] / max(1, src["w"]) >= 1.2 or fmt == "16:9" else "blur", "vol": s["own_sound"],
                         "clean": bool(s.get("clean_sound", True)), "enhance": bool(s.get("enhance", True)),
                         "trans": {"type": "none" if first else tr, "dur": td}}, **grade)
            clips.append(clip)
            if not first and tr != "none":
                sfx(clips, "whoosh", t - 0.18, s)
            at = t + (0.1 if first else td * 0.6)
            if text.strip():
                clips.append({"id": new_id("c"), "track": "text", "text": text, "start": round(at, 3), "dur": round(max(0.6, t + length - at - 0.05), 3),
                              "style": style, "ypos": s["caption_pos"], "anim": "pop" if x["role"] in (0, 6) else "up"})
                if x["role"] in (0, 6):
                    sfx(clips, "pop", at, s)
            if x["role"] == 6:
                contact(clips, at + 0.2, t + length - at - 0.25, style, s)
            if vo:
                clips.append({"id": new_id("c"), "track": "voice", "media": vo["id"], "start": round(at, 3), "dur": round(vo["dur"], 3), "in": 0, "vol": 100})
                spoken += 1
            t += length
        if frame:
            f = frame("close", fmt)
            clips.append({"id": new_id("c"), "track": "video", "media": f["id"], "start": round(t, 3), "dur": 3.4, "in": 0, "noLogo": True, "motion": "gentle",
                          "trans": {"type": "curve", "dur": 0.4}})
            sfx(clips, "whoosh", t - 0.18, s)
            sfx(clips, "ding", t + 0.45, s)
            t += 3.4
        else:
            sfx(clips, "ding", max(0.0, t - 1.2), s)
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
    api.route("scripts", lambda b: {"sets": scripts(), "roles": ROLES, "kinds": [[k, v] for k, v in KINDS.items()], "kind": api.settings().get("kind", "services")})
    api.route("save_scripts", save_scripts)
    api.route("make", lambda b: {"job": api.job("Auto promo", lambda job: build(list(b["media"])[:20], job, b.get("script"), b.get("format", "9:16"), kind=b.get("kind"))).id})
