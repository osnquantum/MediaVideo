"""Turns a project into a finished video with FFmpeg.

Every clip is a layer: main video first, then overlays, then text, then the logo. A transition belongs to the
clip that comes IN; the clip before it keeps playing underneath until the transition is over.
"""
from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

from .text import caption_png
from .util import ASSETS, data_dir, ffmpeg_major, num, probe, run, run_progress

TRACK_ORDER = ["video", "overlay", "text"]
TRANSITIONS = {
    "none": "None", "fade": "Fade", "flash": "White flash", "zoom": "Zoom in", "slideleft": "Slide left",
    "slideright": "Slide right", "slideup": "Slide up", "slidedown": "Slide down", "wipeleft": "Wipe left",
    "wiperight": "Wipe right", "smoothleft": "Soft wipe left", "smoothright": "Soft wipe right", "curve": "Curve wipe",
}
LOOKS = {
    "none": ("Natural", ""),
    "bright": ("Bright clinic", "eq=gamma=1.08:saturation=1.04:contrast=1.03,colorbalance=bm=0.04:rm=-0.02"),
    "cool": ("Cool clean", "colorbalance=rm=-0.06:bm=0.07"),
    "warm": ("Warm glow", "colorbalance=rm=0.06:bm=-0.06"),
    "soft": ("Soft", "eq=contrast=0.92:brightness=0.02:saturation=0.95"),
    "vivid": ("Vivid", "eq=contrast=1.10:saturation=1.30"),
    "bw": ("Black and white", "hue=s=0,eq=contrast=1.08"),
}
MOTIONS = {"none": "None", "gentle": "Gentle zoom", "zoomin": "Slow zoom in", "zoomout": "Slow zoom out", "punch": "Punch zoom"}
TEXT_ANIMS = {"fade": "Fade", "up": "Slide up", "pop": "Pop", "none": "None"}
LOGO_POS = ["top_center", "top_left", "top_right", "bottom_center"]
CURVE = 0.21          # how far the curve wipe bends, as a part of the width
# background noise out, voice clear: hum and rumble below 80 Hz, hiss above 12 kHz, steady noise (fan, AC, traffic), even level
CLEAN = "highpass=f=80,lowpass=f=12000,afftdn=nr=12:nf=-30:tn=1,dynaudnorm=f=200:g=11:p=0.9:m=8"


def logo_file(on_white=False):
    own = data_dir() / "logo.png"
    return own if own.exists() else ASSETS / ("logo_on_white.png" if on_white else "logo.png")


def logo_png(width, style="transparent"):
    """The logo: transparent with a soft shadow, or on a white plate, or fully white."""
    from PIL import Image, ImageDraw, ImageFilter
    src = logo_file()
    width = max(40, int(width))
    key = hashlib.sha1(f"{src}|{src.stat().st_mtime_ns}|{width}|{style}|2".encode()).hexdigest()[:20]
    out = data_dir() / "cache" / f"logo_{key}.png"
    if out.exists():
        with Image.open(out) as im:
            return out, im.width, im.height
    im = Image.open(src).convert("RGBA")
    im = im.crop(im.getchannel("A").getbbox() or (0, 0, im.width, im.height))
    pad = max(8, int(width * 0.05))
    inner = width - 2 * pad
    im = im.resize((inner, max(1, round(im.height * inner / im.width))), Image.LANCZOS)
    if style == "white":
        white = Image.new("RGBA", im.size, (255, 255, 255, 255))
        white.putalpha(im.getchannel("A"))
        im = white
    plate = Image.new("RGBA", (width, im.height + 2 * pad), (0, 0, 0, 0))
    if style == "white_plate":
        ImageDraw.Draw(plate).rounded_rectangle([0, 0, plate.width - 1, plate.height - 1], radius=int(pad * 1.3),
                                                fill=(255, 255, 255, 225))
    else:
        sh = Image.new("RGBA", plate.size, (0, 0, 0, 0))
        a = Image.new("L", plate.size, 0)
        a.paste(im.getchannel("A").point(lambda v: int(v * 0.6)), (pad + 2, pad + 2))
        sh.putalpha(a.filter(ImageFilter.GaussianBlur(max(2, width // 110))))
        plate.alpha_composite(sh)
    plate.alpha_composite(im, (pad, pad))
    plate = plate.crop((0, 0, plate.width & ~1, plate.height & ~1))
    tmp = out.with_name(f"{out.stem}.{os.getpid()}.part.png")
    plate.save(tmp)
    os.replace(tmp, out)
    return out, plate.width, plate.height


def logo_box(p):
    """Where the logo goes: x, y, width as parts of the picture. The preview uses the same numbers."""
    lg = p.get("logo") or {}
    size = num(lg.get("size"), 40, 8, 90) / 100
    pos = lg.get("pos", "top_center")
    tall = p["h"] / p["w"]
    top = 0.10 if tall > 1.5 else 0.04
    x = {"top_left": 0.04, "top_right": 0.96 - size}.get(pos, (1 - size) / 2)
    return {"x": x, "y": top, "w": size, "bottom": pos == "bottom_center"}


def mask_png(kind, w, h):
    """Grey picture that is moved sideways to uncover the next clip (wipes)."""
    from PIL import Image, ImageDraw, ImageFilter
    out = data_dir() / "cache" / f"mask_{kind}_{w}x{h}_2.png"
    m = wipe_margin(kind, w)
    if not out.exists():
        big = Image.new("L", (2 * w + 2 * m, h), 0)
        d = ImageDraw.Draw(big)
        c0 = w + m
        if kind == "curve":
            pts = []
            p0, p1, p2, p3 = 1.0, -0.7, 1.3, -0.8
            for i in range(101):
                t = i / 100
                x = (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t * t * p2 + t ** 3 * p3
                y = 3 * (1 - t) ** 2 * t * 0.36 + 3 * (1 - t) * t * t * 0.62 + t ** 3
                pts.append((c0 + x * CURVE * w, y * h))
            d.polygon(pts + [(big.width, h), (big.width, 0)], fill=255)
            big = big.filter(ImageFilter.GaussianBlur(1))
        elif kind.startswith("smooth"):
            for i in range(2 * m):
                d.line([(c0 - m + i, 0), (c0 - m + i, h)], fill=int(255 * i / (2 * m)))
            d.rectangle([c0 + m, 0, big.width, h], fill=255)
        else:
            d.rectangle([c0, 0, big.width, h], fill=255)
        if kind.endswith("right"):
            big = big.transpose(Image.FLIP_LEFT_RIGHT)
        tmp = out.with_name(f"{out.stem}.{os.getpid()}.part.png")
        big.save(tmp)
        os.replace(tmp, out)
    return out, m


def wipe_margin(kind, w):
    m = int(w * (0.25 if kind.startswith("smooth") else CURVE + 0.02 if kind == "curve" else 0.004))
    return max(2, m + m % 2)


def by_track(p):
    muted = {k for k, v in (p.get("tracks") or {}).items() if v.get("hidden")}
    rows = {}
    for c in sorted(p["clips"], key=lambda c: c["start"]):
        if c["track"] not in muted and c["dur"] > 0.03:
            rows.setdefault(c["track"], []).append(c)
    return rows


def tails(rows):
    """How much longer each clip plays underneath the transition of the next clip."""
    out = {}
    for track, clips in rows.items():
        for a, b in zip(clips, clips[1:]):
            t = b.get("trans") or {}
            if track in ("video", "overlay") and t.get("type", "none") not in ("none", "flash") \
                    and abs(a["start"] + a["dur"] - b["start"]) < 0.05:
                out[a["id"]] = trans_len(b)
    return out


def trans_len(c):
    t = c.get("trans") or {}
    if t.get("type", "none") == "none":
        return 0.0
    return min(num(t.get("dur"), 0.35, 0.1, 2.0), max(0.1, c["dur"] - 0.05))


def ease(expr):
    return f"(1-pow(1-({expr}),3))"


def atempo(speed):
    parts = []
    while speed > 2.0:
        parts.append("atempo=2.0")
        speed /= 2
    while speed < 0.5:
        parts.append("atempo=0.5")
        speed /= 0.5
    parts.append(f"atempo={speed:.4f}")
    return ",".join(parts)


def project_end(p):
    return max([c["start"] + c["dur"] for c in p["clips"] if c["track"] != "music"]
               or [c["start"] + c["dur"] for c in p["clips"]] or [0.0])


def render(p, lib, out_path, job=None, quality="normal", lo=0.0, hi=1.0):
    """Make the finished video. quality: draft (half size, quick), normal, best."""
    k = 0.5 if quality == "draft" else 1.0
    W, H = int(p["w"] * k) // 2 * 2, int(p["h"] * k) // 2 * 2
    fps = int(num(p.get("fps"), 30, 15, 60))
    rows = by_track(p)
    total = project_end(p)
    if total < 0.2:
        raise RuntimeError("The timeline is empty. Add a video, picture or text first.")
    media = {}
    for c in p["clips"]:
        if c.get("media") and c["media"] not in media:
            it = lib.get(c["media"])
            if not it or not Path(it["path"]).exists():
                raise RuntimeError(f"A file used in this project is missing: {it['name'] if it else c.get('name', 'unknown')}")
            media[c["media"]] = it
    tail = tails(rows)
    inputs, fc, n = [], [], 0
    work = data_dir() / "tmp" / f"render_{os.getpid()}_{id(inputs)}"
    work.mkdir(parents=True, exist_ok=True)

    def add_input(*args):
        nonlocal n
        inputs.extend(str(a) for a in args)
        n += 1
        return n - 1

    fc.append(f"color=c=black:s={W}x{H}:r={fps}:d={total:.3f},format=yuv420p[base]")
    cur, layer = "base", 0
    sound_in = {}

    for track in ("video", "overlay"):
        for c in rows.get(track, []):
            m = media.get(c.get("media"))
            if not m or m["kind"] == "audio":
                continue
            a = c["start"]
            D = min(c["dur"] + tail.get(c["id"], 0.0), total - a)
            if D <= 0.03:
                continue
            speed = num(c.get("speed"), 1, 0.25, 4)
            t = c.get("trans") or {}
            tt, td = t.get("type", "none"), trans_len(c)
            if m["kind"] == "image":
                i = add_input("-loop", "1", "-framerate", fps, "-t", f"{D + 0.1:.3f}", "-i", m["path"])
                chain = "setpts=PTS-STARTPTS"
            else:
                ss = max(0.0, num(c.get("in"), 0, 0, 1e6))
                i = add_input("-ss", f"{ss:.3f}", "-t", f"{D * speed + 0.2:.3f}", "-i", m["path"])
                sound_in[c["id"]] = i
                chain = f"setpts=(PTS-STARTPTS)/{speed:.4f}"
            chain += f",fps={fps}"
            sc = num(c.get("scale"), 100, 10, 400) / 100
            ox, oy = num(c.get("x"), 0, -200, 200) / 100, num(c.get("y"), 0, -200, 200) / 100
            fit = c.get("fit") or ("cover" if track == "video" else "box")
            alpha = tt in ("fade", "zoom", "wipeleft", "wiperight", "smoothleft", "smoothright", "curve")
            px, py = "0", "0"
            fill = f"tpad=stop_mode=clone:stop_duration={D:.3f},trim=duration={D:.3f}"
            grade = color_chain(c)
            if fit == "blur":
                bw, bh = W // 8 * 2, H // 8 * 2
                fc.append(f"[{i}:v]{chain},{fill},split=2[ba{layer}][bb{layer}]")
                fc.append(f"[ba{layer}]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},boxblur=8:2,"
                          f"scale={W}:{H},eq=brightness=-0.12[bc{layer}]")
                fc.append(f"[bb{layer}]scale={even(W * sc)}:{even(H * sc)}:force_original_aspect_ratio=decrease,"
                          f"scale=trunc(iw/2)*2:trunc(ih/2)*2[bd{layer}]")
                fc.append(f"[bc{layer}][bd{layer}]overlay=(W-w)/2+{ox * W:.1f}:(H-h)/2+{oy * H:.1f},setsar=1{grade}[g{layer}]")
            elif fit == "box":
                # picture-in-picture, stickers, logos: keeps its own shape and see-through parts
                bw = even(W * sc)
                keep = ",format=rgba" if m["kind"] == "image" else ""
                fc.append(f"[{i}:v]{chain},{fill}{keep},scale={bw}:-2,setsar=1{grade}[g{layer}]")
                px, py = f"(W-w)/2+{ox * W:.1f}", f"(H-h)/2+{oy * H:.1f}"
                alpha = alpha or m["kind"] == "image"
            else:
                mode = "increase" if fit == "cover" else "decrease"
                zoom = c.get("motion", "none")
                base = f"[{i}:v]{chain},{fill},scale={even(W * sc)}:{even(H * sc)}:force_original_aspect_ratio={mode}"
                if fit == "contain":
                    base += (f",scale=trunc(iw/2)*2:trunc(ih/2)*2,pad=w='max(iw,{W})':h='max(ih,{H})':x=(ow-iw)/2:y=(oh-ih)/2")
                elif sc < 1:
                    base += f",pad=w='max(iw,{W})':h='max(ih,{H})':x=(ow-iw)/2:y=(oh-ih)/2"
                base += f",crop={W}:{H}:x='clip((iw-ow)/2-{ox * W:.1f},0,iw-ow)':y='clip((ih-oh)/2-{oy * H:.1f},0,ih-oh)'"
                z = motion_expr(zoom, c["dur"])
                if tt == "zoom":
                    z = f"({z or 1})*(1+0.35*pow(1-min(t/{td:.3f},1),3))"
                if z:
                    base += (f",format=yuv444p,scale=w='ceil({W}*max(1,{z}))':h='ceil({H}*max(1,{z}))':eval=frame:flags=bilinear,crop={W}:{H}")
                fc.append(base + f",setsar=1{grade}[g{layer}]")
            g = f"[g{layer}]"
            post = []
            if fit == "box" and c.get("track") == "overlay" and tt == "none" and m["kind"] == "image":
                pass
            if tt == "fade" or tt == "zoom":
                post.append(f"format=yuva420p,fade=t=in:st=0:d={td:.3f}:alpha=1" if fit != "box" or m["kind"] != "image"
                            else f"format=rgba,fade=t=in:st=0:d={td:.3f}:alpha=1")
            elif tt == "flash":
                post.append(f"fade=t=in:st=0:d={td:.3f}:color=white")
            elif tt.startswith("slide"):
                e = f"(1-{ease(f'clip((t-{a:.3f})/{td:.3f},0,1)')})"
                if tt == "slideleft":
                    px = f"{px}+W*{e}"
                elif tt == "slideright":
                    px = f"{px}-W*{e}"
                elif tt == "slideup":
                    py = f"{py}+H*{e}"
                else:
                    py = f"{py}-H*{e}"
            elif tt in ("wipeleft", "wiperight", "smoothleft", "smoothright", "curve") and fit != "box":
                mp, mg = mask_png(tt, W, H)
                mi = add_input("-loop", "1", "-framerate", fps, "-t", f"{D:.3f}", "-i", mp)
                q = f"min(t/{td:.3f},1)"
                q = f"if(lt({q},0.5),4*pow({q},3),1-pow(-2*({q})+2,3)/2)"
                mx = f"{W + 2 * mg}*({q})" if not tt.endswith("right") else f"{W + 2 * mg}*(1-({q}))"
                fc.append(f"[{mi}:v]crop={W}:{H}:x='{mx}':y=0,format=gray,setpts=PTS-STARTPTS[mk{layer}]")
                fc.append(f"{g}format=yuva420p[ga{layer}];[ga{layer}][mk{layer}]alphamerge[gm{layer}]")
                g = f"[gm{layer}]"
            op = num(c.get("opacity"), 100, 0, 100) / 100
            if op < 0.995:
                post.append(f"format=rgba,colorchannelmixer=aa={op:.3f}")
                alpha = True
            fo = num(c.get("fadeOut"), 0, 0, 5)
            if fo > 0.02:
                fo = min(fo, c["dur"])
                post.append(f"fade=t=out:st={max(0, c['dur'] - fo):.3f}:d={fo:.3f}" + (":alpha=1" if alpha else ""))
            post.append(f"setpts=PTS-STARTPTS+{a:.3f}/TB")
            fc.append(f"{g}{','.join(post)}[l{layer}]")
            fc.append(f"[{cur}][l{layer}]overlay=x='{px}':y='{py}':eof_action=pass:format=auto[o{layer}]")
            cur = f"o{layer}"
            layer += 1

    lg = p.get("logo") or {}
    if lg.get("on"):
        box = logo_box(p)
        lp, lw, lh = logo_png(int(W * box["w"]), lg.get("style", "transparent"))
        hide = [c for tr in ("video", "overlay") for c in rows.get(tr, []) if c.get("noLogo")]
        en = "".join(f"*not(between(t,{c['start'] + trans_len(c) / 2:.3f},{c['start'] + c['dur']:.3f}))" for c in hide)
        li = add_input("-loop", "1", "-framerate", fps, "-t", f"{total:.3f}", "-i", lp)
        ly = f"{H - lh - H * 0.08:.0f}" if box["bottom"] else f"{H * box['y']:.0f}"
        fc.append(f"[{cur}][{li}:v]overlay=x={W * box['x']:.0f}:y={ly}:format=auto:eof_action=pass"
                  + (f":enable='1{en}'" if en else "") + "[lg]")
        cur = "lg"

    for c in rows.get("text", []):
        a, D = c["start"], min(c["dur"], total - c["start"])
        if D <= 0.03 or not (c.get("text") or "").strip():
            continue
        tp, tw, th = caption_png(c["text"], c.get("style"), W, data_dir() / "cache")
        i = add_input("-loop", "1", "-framerate", fps, "-t", f"{D:.3f}", "-i", tp)
        cx, cy = W * (0.5 + num(c.get("x"), 0, -100, 100) / 100), H * num(c.get("ypos"), 66, 0, 100) / 100
        x, y, chain = f"{cx:.1f}-w/2", f"{cy:.1f}-h/2", "format=rgba"
        anim = c.get("anim", "fade")
        ad = min(0.28, D / 3)
        if anim != "none":
            chain += f",fade=t=in:st=0:d={ad:.3f}:alpha=1,fade=t=out:st={max(0, D - 0.18):.3f}:d=0.18:alpha=1"
        if anim == "up":
            y += f"+{H * 0.035:.1f}*(1-{ease(f'clip((t-{a:.3f})/{ad:.3f},0,1)')})"
        elif anim == "pop":
            z = f"(0.6+0.4*{ease(f'min(t/{ad:.3f},1)')}+0.10*sin(PI*min(t/{ad:.3f},1)))"
            chain += f",scale=w='{tw}*{z}':h='{th}*{z}':eval=frame"
        fc.append(f"[{i}:v]{chain},setpts=PTS-STARTPTS+{a:.3f}/TB[t{layer}]")
        fc.append(f"[{cur}][t{layer}]overlay=x='{x}':y='{y}':eof_action=pass:format=auto[o{layer}]")
        cur = f"o{layer}"
        layer += 1
    fc.append(f"[{cur}]format=yuv420p[vout]")

    # ---- sound ----
    groups = {"speech": [], "music": [], "fx": []}
    quiet = {k for k, v in (p.get("tracks") or {}).items() if v.get("muted")}
    for track, clips in rows.items():
        if track == "text" or track in quiet:
            continue
        for c in clips:
            m = media.get(c.get("media"))
            vol = num(c.get("vol"), 100, 0, 300) / 100
            if not m or not m["audio"] or vol <= 0:
                continue
            a, speed = c["start"], num(c.get("speed"), 1, 0.25, 4)
            D = min(c["dur"] + tail.get(c["id"], 0.0), total - a)
            if D <= 0.03:
                continue
            i = sound_in.get(c["id"])
            if i is None:
                loop = ["-stream_loop", "-1"] if c.get("loop") else []
                i = add_input(*loop, "-ss", f"{num(c.get('in'), 0, 0, 1e6):.3f}", "-t", f"{D * speed + 0.1:.3f}", "-i", m["path"])
            fi = max(num(c.get("fadeIn"), 0, 0, 10), trans_len(c) if track == "video" else 0, 0.01)
            clean = CLEAN + "," if c.get("clean") and track in ("video", "overlay", "voice") else ""
            fo = max(num(c.get("fadeOut"), 0, 0, 10), tail.get(c["id"], 0.0), 0.02)
            ms = int(round(a * 1000))
            k = sum(len(g) for g in groups.values())
            fc.append(f"[{i}:a:0]asetpts=PTS-STARTPTS,aresample=48000,{clean}aformat=sample_fmts=fltp:channel_layouts=stereo,{atempo(speed)},"
                      f"atrim=0:{D:.3f},afade=t=in:st=0:d={fi:.3f},afade=t=out:st={max(0, D - fo):.3f}:d={fo:.3f},"
                      f"volume={vol:.3f},adelay={ms}|{ms}[s{k}]")
            groups["music" if track == "music" else "fx" if track == "sfx" else "speech"].append(f"[s{k}]")

    def mixdown(names, label):
        fc.append(f"{''.join(names)}amix=inputs={len(names)}:duration=longest:normalize=0,apad=whole_dur={total:.3f},atrim=0:{total:.3f}[{label}]")

    snd = p.get("sound") or {}
    if groups["speech"]:
        mixdown(groups["speech"], "speech")
    if groups["music"]:
        mixdown(groups["music"], "music")
    if groups["speech"] and groups["music"]:
        if snd.get("duck", True):          # music goes quieter by itself while someone speaks
            fc.append("[speech]asplit=2[sp1][sp2]")
            fc.append("[music][sp2]sidechaincompress=threshold=0.03:ratio=8:attack=15:release=400[md]")
        else:
            fc.append("[speech]anull[sp1];[music]anull[md]")
        fc.append("[sp1][md]amix=inputs=2:duration=first:normalize=0[mix]")
    elif groups["speech"] or groups["music"]:
        fc.append(("[speech]" if groups["speech"] else "[music]") + "anull[mix]")
    else:
        fc.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{total:.3f}[mix]")
    if groups["fx"]:
        # sound effects come on top and are not made quieter by the voice
        mixdown(groups["fx"], "fx")
        fc.append("[mix][fx]amix=inputs=2:duration=first:normalize=0[mixfx]")
        mix = "mixfx"
    else:
        mix = "mix"
    any_sound = bool(groups["speech"] or groups["music"] or groups["fx"])
    # same loudness as other Reels and TikTok videos
    fc.append(f"[{mix}]" + ("loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000" if snd.get("level", True) and any_sound else "anull") + "[aout]")

    graph = ";\n".join(fc)
    script = work / "graph.txt"
    script.write_text(graph, encoding="utf-8")
    opt = ["-/filter_complex", script] if ffmpeg_major() >= 7 else ["-filter_complex_script", script]
    crf, preset = {"draft": ("26", "ultrafast"), "best": ("17", "slow")}.get(quality, ("20", "veryfast"))
    out_path = Path(out_path)
    part = out_path.with_name(out_path.stem + ".partial.mp4")
    try:
        run_progress(inputs + opt + ["-map", "[vout]", "-map", "[aout]", "-c:v", "libx264", "-preset", preset, "-crf", crf,
                                     "-pix_fmt", "yuv420p", "-r", fps, "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                                     "-movflags", "+faststart", "-t", f"{total:.3f}", part], total, job, lo, hi)
        os.replace(part, out_path)
    finally:
        part.unlink(missing_ok=True)
        shutil.rmtree(work, ignore_errors=True)
    return {"dur": probe(out_path)["dur"], "path": str(out_path)}


def even(v):
    return max(2, int(round(v)) // 2 * 2)


def color_chain(c):
    """Lighting: the clip's own sliders and look."""
    parts = []
    g = num(c.get("gamma"), 100, 30, 250) / 100
    b, k, s = num(c.get("bright"), 0, -50, 50) / 100, num(c.get("contrast"), 100, 30, 200) / 100, num(c.get("sat"), 100, 0, 250) / 100
    if abs(g - 1) > 0.005 or abs(b) > 0.002 or abs(k - 1) > 0.005 or abs(s - 1) > 0.005:
        parts.append(f"eq=gamma={g:.3f}:brightness={b:.3f}:contrast={k:.3f}:saturation={s:.3f}")
    look = LOOKS.get(c.get("look", "none"), LOOKS["none"])[1]
    if look:
        parts.append(look)
    blur = num(c.get("blur"), 0, 0, 40)
    if blur > 0:
        parts.append(f"boxblur={blur:.0f}:2")
    if c.get("enhance"):
        parts.append("hqdn3d=1.5:1.5:6:6,unsharp=5:5:0.45:3:3:0")    # less grain from phone cameras, a little crisper
    if c.get("sharpen"):
        parts.append("unsharp=5:5:0.5")
    return "".join("," + x for x in parts)


def motion_expr(kind, dur):
    q = f"min(t/{max(dur, 0.1):.3f},1)"
    return {"gentle": f"(1+0.04*{q})", "zoomin": f"(1+0.14*{q})", "zoomout": f"(1.14-0.14*{q})", "punch": "(1+0.12*exp(-7*t))"}.get(kind)


def cover_time(p):
    """The moment for the cover picture: the first words over a real picture, never the logo frame."""
    frames = [c for c in p["clips"] if c["track"] == "video" and c.get("noLogo")]

    def on_frame(t):
        return any(c["start"] <= t < c["start"] + c["dur"] for c in frames)
    for c in sorted((c for c in p["clips"] if c["track"] == "text"), key=lambda c: c["start"]):
        t = c["start"] + min(0.7, c["dur"] / 2)
        if not on_frame(t):
            return t
    for c in sorted((c for c in p["clips"] if c["track"] == "video"), key=lambda c: c["start"]):
        if c not in frames:
            return c["start"] + trans_len(c) + min(0.6, c["dur"] / 3)
    return 1.2


def cover(video, out, at=1.2):
    dur = probe(video)["dur"]
    run(["-ss", f"{min(at, dur / 2):.2f}", "-i", video, "-frames:v", "1", "-q:v", "2", out])
    return out
