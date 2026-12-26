"""The final check: finds what usually goes wrong in a Reel or TikTok before it is posted."""
import re
import subprocess

from mediavideo.render import logo_box, logo_png, project_end, trans_len
from mediavideo.text import caption_png, strip_tags
from mediavideo.util import NOWIN, data_dir, ffmpeg, num

FIX, LOOK = "fix", "look"


def text_box(p, c):
    _, w, h = caption_png(c["text"], c.get("style"), p["w"], data_dir() / "cache")
    x = p["w"] * (0.5 + num(c.get("x"), 0, -100, 100) / 100)
    y = p["h"] * num(c.get("ypos"), 66, 0, 100) / 100
    return x - w / 2, y - h / 2, x + w / 2, y + h / 2


def meets(a, b, by=0.0):
    return min(a[2], b[2]) - max(a[0], b[0]) > by and min(a[3], b[3]) - max(a[1], b[1]) > by


def plan_checks(p, lib):
    out = []

    def add(level, text, c=None, at=None):
        out.append({"level": level, "text": text, "clip": c and c["id"], "time": round(at if at is not None else c["start"] if c else 0, 2)})
    clips = [c for c in p["clips"] if not (p.get("tracks") or {}).get(c["track"], {}).get("hidden")]
    if not clips:
        add(FIX, "The timeline is empty.")
        return out
    end, media = project_end(p), {c["media"]: lib.get(c["media"]) for c in clips if c.get("media")}
    main = sorted((c for c in clips if c["track"] == "video"), key=lambda c: c["start"])
    texts = sorted((c for c in clips if c["track"] == "text" and strip_tags(c.get("text"))), key=lambda c: c["start"])
    voices = sorted((c for c in clips if c["track"] == "voice"), key=lambda c: c["start"])
    for c in clips:
        if c["track"] != "text" and not media.get(c.get("media")):
            add(FIX, "A clip uses a file that is missing.", c)
    # picture
    t = 0.0
    for c in main:
        if c["start"] - t > 0.08:
            add(FIX, f"Black gap of {c['start'] - t:.1f} seconds in the main video.", c, t)
        t = max(t, c["start"] + c["dur"])
        m = media.get(c.get("media"))
        if m and m["kind"] == "video":
            zoom = max(p["w"] / m["w"], p["h"] / m["h"]) if c.get("fit", "cover") == "cover" else min(p["w"] / m["w"], p["h"] / m["h"])
            if zoom * num(c.get("scale"), 100, 10, 400) / 100 > 1.7:
                add(LOOK, f"This clip is small ({m['w']} x {m['h']}) and may look soft. Use the original file if you have it.", c)
        if c["dur"] < 0.4:
            add(LOOK, "This clip is very short and may look like a mistake.", c)
    if main and end - t > 0.15:
        add(FIX, f"The picture stops {end - t:.1f} seconds before the video ends.", None, t)
    # captions
    tall = p["h"] / p["w"] > 1.5
    boxes = [(c, text_box(p, c)) for c in texts]
    lb = None
    if (p.get("logo") or {}).get("on"):
        b = logo_box(p)
        _, lw, lh = logo_png(int(p["w"] * b["w"]), p["logo"].get("style", "transparent"))
        ly = p["h"] - lh - p["h"] * 0.08 if b["bottom"] else p["h"] * b["y"]
        lb = (p["w"] * b["x"], ly, p["w"] * b["x"] + lw, ly + lh)
    for i, (c, b) in enumerate(boxes):
        words = len(strip_tags(c["text"].replace("/", " ")).split())
        need = 0.5 + 0.28 * words
        if c["dur"] < need - 0.1:
            add(FIX, f"This text is on screen for {c['dur']:.1f} seconds. {words} words need about {need:.1f}.", c)
        if tall and b[3] > p["h"] * 0.81:
            add(FIX, "This text is too low. TikTok and Instagram buttons and captions will cover it.", c)
        elif tall and b[1] < p["h"] * 0.06:
            add(FIX, "This text is too high. The app's top bar will cover it.", c)
        if b[0] < p["w"] * 0.02 or b[2] > p["w"] * 0.98:
            add(FIX, "This text goes over the side of the picture.", c)
        for d, e in boxes[i + 1:]:
            if min(c["start"] + c["dur"], d["start"] + d["dur"]) - max(c["start"], d["start"]) > 0.12 and meets(b, e, 6):
                add(FIX, "Two texts are on top of each other.", d)
        if lb and meets(b, lb, 10) and not any(m.get("noLogo") and m["start"] <= c["start"] + 0.1 and m["start"] + m["dur"] >= c["start"] + c["dur"] - 0.1 for m in main):
            add(FIX, "This text covers the logo.", c)
    # start and end
    if not any(c["start"] < 2.6 for c in texts + voices):
        add(LOOK, "Nothing is said or written in the first 2 to 3 seconds. A strong first line keeps people watching.")
    cards = {(media.get(c.get("media")) or {}).get("card"): c for c in main}
    if "close" not in cards:
        add(LOOK, "There is no closing frame with your phone and message.", None, end)
    elif cards["close"]["dur"] < 2:
        add(LOOK, "The closing frame is short. People need about 3 seconds to read it.", cards["close"])
    if end > 90:
        add(LOOK, f"The video is {end:.0f} seconds long. Shorter videos are usually watched to the end more often.")
    # sound
    for a, b in zip(voices, voices[1:]):
        if a["start"] + a["dur"] - b["start"] > 0.08:
            add(FIX, "Two voice lines speak at the same time.", b)
    for c in voices:
        m = media.get(c.get("media"))
        if m and m.get("voice_text") and not c.get("loop") and (m["dur"] - num(c.get("in"), 0, 0, 1e6)) / num(c.get("speed"), 1, 0.25, 4) - c["dur"] > 0.25:
            add(FIX, "The end of this voice line is cut off.", c)
    if not (p.get("post_text") or "").strip():
        add(LOOK, "The post text is empty.")
    return out


def finished_checks(p, lib, video):
    """Looks at and listens to the test video itself."""
    out = []
    r = subprocess.run([ffmpeg(), "-hide_banner", "-nostdin", "-i", str(video), "-vf", "blackdetect=d=0.25:pix_th=0.06", "-af", "ebur128=peak=true",
                        "-f", "null", "-"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace", creationflags=NOWIN).stderr
    for m in re.finditer(r"black_start:([\d.]+) black_end:([\d.]+)", r):
        out.append({"level": FIX, "text": f"The picture is black for {float(m[2]) - float(m[1]):.1f} seconds.", "clip": None, "time": float(m[1])})
    tail = r[r.rfind("Summary:"):]
    loud, peak = re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", tail), re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", tail)
    level = float(loud[1]) if loud and "inf" not in loud[1] else -70.0
    if level < -45:
        out.append({"level": LOOK, "text": "The video has no sound.", "clip": None, "time": 0})
    elif level < -17:
        out.append({"level": FIX, "text": f"The sound is quiet ({level:.0f} LUFS). Reels and TikToks are around -14.", "clip": None, "time": 0})
    elif level > -10:
        out.append({"level": FIX, "text": f"The sound is too loud ({level:.0f} LUFS). Reels and TikToks are around -14.", "clip": None, "time": 0})
    for c in p["clips"]:
        m = lib.get(c.get("media")) if c.get("media") else None
        if c["track"] != "video" or not m or m["kind"] != "video" or c["dur"] < 0.5:
            continue
        s = subprocess.run([ffmpeg(), "-v", "error", "-nostdin", "-ss", f"{c['start'] + min(trans_len(c) + 0.05, c['dur'] / 2):.2f}", "-t", f"{max(0.2, c['dur'] - trans_len(c)):.2f}",
                            "-i", str(video), "-an", "-vf", "fps=3,signalstats,metadata=print:file=-", "-f", "null", "-"], stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, text=True, errors="replace", creationflags=NOWIN).stdout
        ys = [float(x) for x in re.findall(r"signalstats\.YAVG=([\d.]+)", s)]
        y = sum(ys) / len(ys) if ys else 120
        if y < 55:
            out.append({"level": LOOK, "text": "This clip is dark. Raise \"Light in dark areas\" a little.", "clip": c["id"], "time": c["start"]})
        elif y > 205:
            out.append({"level": LOOK, "text": "This clip is very bright.", "clip": c["id"], "time": c["start"]})
    return out, {"loudness": round(level, 1), "peak": float(peak[1]) if peak and "inf" not in peak[1] else None}
