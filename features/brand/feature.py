"""Opening and closing frames in the brand colours, and the logo."""
import base64
import hashlib
import io
import json
import os

from mediavideo.render import logo_file
from mediavideo.store import FORMATS
from mediavideo.text import font_path, hex_rgb, text_engine
from mediavideo.util import data_dir


def bez(p0, p1, p2, p3, n=60):
    for i in range(n + 1):
        t = i / n
        yield tuple((1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t * t * c + t ** 3 * d for a, b, c, d in zip(p0, p1, p2, p3))


def draw_line(img, y, text, size, main, hi, limit):
    fp = font_path()
    words = text.split()
    while words:
        f = text_engine(fp, int(size))
        sp = f.length(" ")
        wid = [f.length(w.strip("*") if w.startswith("*") else w) for w in words]
        total = sum(wid) + sp * (len(words) - 1)
        if total <= limit or size < 16:
            break
        size *= 0.94
    x = (img.width - total) / 2 if words else 0
    for w, ww in zip(words, wid if words else []):
        star = len(w) > 2 and w.startswith("*") and w.endswith("*")
        f.draw(img, x, y, w.strip("*") if star else w, (hi if star else main) + (255,))
        x += ww + sp


def card(kind, s, w, h, out):
    from PIL import Image, ImageDraw
    k = 2
    img = Image.new("RGB", (w * k, h * k), (255, 255, 255))
    d = ImageDraw.Draw(img)
    blue, dark = hex_rgb(s["color"], (0, 174, 239)), hex_rgb(s["dark"], (6, 20, 29))
    y0, u = h - h * 0.172, w / 1080
    for off, a, b, c, e, col in ((0, 150, -60, 250, -40, dark), (0, 190, -20, 300, 4, blue)):
        pts = [(x * k, y * k) for x, y in bez((0, y0 + a * u), (300 * u, y0 + b * u), (640 * u, y0 + c * u), (w, y0 + e * u))]
        d.polygon(pts + [(w * k, h * k), (0, h * k)], fill=col)
    img = img.resize((w, h), Image.LANCZOS).convert("RGBA")
    logo = Image.open(logo_file(True)).convert("RGBA")
    logo = logo.crop(logo.getchannel("A").getbbox() or (0, 0, logo.width, logo.height))
    lw = int(min(w * 0.80, h * 0.62))
    lh = int(logo.height * lw / logo.width)
    logo = logo.resize((lw, lh), Image.LANCZOS)
    if kind == "open":
        img.alpha_composite(logo, ((w - lw) // 2, int(h * 0.44 - lh / 2)))
    else:
        b = min(w, h * 0.62) / 1080                 # text size follows the smaller side
        rows = [(s["headline"], 104, 150), (s["phone"], 76, 112), (s["address"], 42, 66), (s["website"], 42, 66)]
        rows = [r for r in rows if str(r[0]).strip()]
        block = lh + 40 * b + sum(r[2] for r in rows) * b
        y = max(h * 0.05, (y0 - block) * 0.52)
        img.alpha_composite(logo, ((w - lw) // 2, int(y)))
        y += lh + 40 * b
        for text, size, step in rows:
            draw_line(img, y, str(text), size * b, dark, tuple(int(v * 0.86) for v in blue), w * 0.86)
            y += step * b
    img.convert("RGB").save(out)


def register(api):
    def make(kind, fmt):
        if kind not in ("open", "close"):
            raise ValueError("Unknown frame.")
        w, h = FORMATS.get(fmt, FORMATS["9:16"])
        s = api.settings()
        lf = logo_file(True)
        key = hashlib.sha1(json.dumps([3, kind, w, h, s, str(lf), lf.stat().st_mtime_ns], sort_keys=True, default=str).encode()).hexdigest()[:16]
        folder = data_dir() / "media"
        out = folder / f"frame_{kind}_{key}.png"
        if not out.exists():
            tmp = out.with_name(f"{out.stem}.{os.getpid()}.part.png")
            card(kind, s, w, h, tmp)
            os.replace(tmp, out)
        return api.app.add_media(out, "Opening frame" if kind == "open" else "Closing frame", prepare=False, ready=True, card=kind)

    def set_logo(b):
        from PIL import Image
        dest = data_dir() / "logo.png"
        if b.get("reset"):
            dest.unlink(missing_ok=True)
            return {}
        raw = base64.b64decode(str(b.get("data", "")).split(",")[-1])
        im = Image.open(io.BytesIO(raw))
        if im.width * im.height > 60_000_000:
            raise ValueError("This picture is too large.")
        im = im.convert("RGBA")
        im.thumbnail((2400, 2400))
        im.save(dest)
        return {"see_through": im.getchannel("A").getextrema()[0] < 250}

    def post_text(extra=""):
        s = api.settings()
        return "\n".join(x for x in (extra, "", s["name"], s["phone"], "", s["hashtags"]) if x is not None).strip()

    api.service("brand.frame", make)
    api.service("brand.info", lambda: dict(api.settings()))
    api.service("brand.post_text", post_text)
    api.route("frame", lambda b: make(b.get("kind"), b.get("format", "9:16")))
    api.route("logo", set_logo)
    api.route("post_text", lambda b: {"text": post_text(str(b.get("text", ""))[:2000])})
