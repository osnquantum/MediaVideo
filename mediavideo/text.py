"""Nepali (Devanagari) and English caption pictures, with correct joined letters on every computer."""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from .util import ASSETS, num

TAG_RE = re.compile(r"\[[^\]]{1,40}\]")
STYLE = {"size": 92, "color": "#FFFFFF", "hl": "#4FCBFF", "words": [], "box": "#000000", "boxAlpha": 150,
         "shadow": True, "align": "center"}


def strip_tags(text):
    """Remove voice tags like [excited]: they are spoken feeling, never shown on screen."""
    return " ".join(TAG_RE.sub(" ", text or "").split())


def parse_lines(text):
    """'/' or a new line starts a new line on screen."""
    text = TAG_RE.sub(" ", text or "")
    return [ln.split() for ln in re.split(r"[/\n]", text) if ln.strip()]


def font_path():
    for c in (ASSETS / "Poppins-Bold.ttf", Path(r"C:\Windows\Fonts\NirmalaB.ttf"),
              Path("/System/Library/Fonts/Supplemental/DevanagariMT.ttc")):
        if c.exists():
            return str(c)
    raise RuntimeError("No Nepali font found (assets/Poppins-Bold.ttf is missing).")


class _PILText:
    """Nepali text with Pillow's own shaping (needs raqm + fribidi)."""
    def __init__(self, fp, size):
        from PIL import ImageFont
        self.f = ImageFont.truetype(fp, size, layout_engine=ImageFont.Layout.RAQM)

    def length(self, text):
        return self.f.getlength(text)

    def draw(self, img, x, y, text, fill):
        from PIL import ImageDraw
        ImageDraw.Draw(img).text((x, y), text, font=self.f, fill=fill)


class _HBText:
    """Nepali text shaped with HarfBuzz (pip install uharfbuzz). Works on every Windows PC."""
    SS = 4

    def __init__(self, fp, size):
        import uharfbuzz as hb
        self.hb = hb
        self.face = hb.Face(hb.Blob.from_file_path(fp))
        self.font = hb.Font(self.face)
        self.size = size
        self.k = size / self.face.upem
        ext = self.font.get_font_extents("ltr")
        self.asc = ext.ascender * self.k
        self.desc = abs(ext.descender) * self.k

    def _shape(self, text):
        buf = self.hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        self.hb.shape(self.font, buf, {})
        return buf.glyph_infos, buf.glyph_positions

    def length(self, text):
        _, pos = self._shape(text)
        return sum(p.x_advance for p in pos) * self.k

    def draw(self, img, x, y, text, fill):
        from PIL import Image, ImageDraw, ImageChops
        SS, k = self.SS, self.k
        infos, pos = self._shape(text)
        pad = self.size * 0.35
        w = int(sum(p.x_advance for p in pos) * k + 2 * pad) + 2
        h = int(self.asc + self.desc + self.size * 0.5) + 2
        base = self.asc + self.size * 0.1
        word = Image.new("L", (w * SS, h * SS), 0)
        cx = 0.0
        for inf, p in zip(infos, pos):
            ox = (pad + cx + p.x_offset * k) * SS
            oy = (base - p.y_offset * k) * SS
            pen = _Pen(ox, oy, k * SS)
            self.font.draw_glyph_with_pen(inf.codepoint, pen)
            gm = pen.mask((w * SS, h * SS))
            if gm is not None:
                word = ImageChops.lighter(word, gm)
            cx += p.x_advance * k
        word = word.resize((w, h), Image.LANCZOS)
        col = Image.new("RGBA", (w, h), tuple(fill[:3]) + (255,))
        col.putalpha(word)
        img.alpha_composite(col, (int(round(x - pad)), int(round(y - self.size * 0.1))))


class _Pen:
    """collects glyph outlines from HarfBuzz and fills them (outer shapes filled, holes cut out)."""
    def __init__(self, ox, oy, sc):
        self.ox, self.oy, self.sc = ox, oy, sc
        self.contours, self.cur, self.pt = [], [], None

    def _p(self, pt):
        return (self.ox + pt[0] * self.sc, self.oy - pt[1] * self.sc)

    def moveTo(self, pt):
        self._end()
        self.cur = [self._p(pt)]
        self.pt = pt

    def lineTo(self, pt):
        self.cur.append(self._p(pt))
        self.pt = pt

    def qCurveTo(self, *pts):
        if len(pts) == 2:
            c, e = pts
            a = self.pt
            for i in range(1, 9):
                t = i / 8.0
                x = (1 - t) ** 2 * a[0] + 2 * (1 - t) * t * c[0] + t * t * e[0]
                y = (1 - t) ** 2 * a[1] + 2 * (1 - t) * t * c[1] + t * t * e[1]
                self.cur.append(self._p((x, y)))
            self.pt = e
        else:  # several off-curve points (TrueType style)
            pts = list(pts)
            for i in range(len(pts) - 2):
                c = pts[i]
                n = pts[i + 1]
                mid = ((c[0] + n[0]) / 2.0, (c[1] + n[1]) / 2.0)
                self.qCurveTo(c, mid)
            self.qCurveTo(pts[-2], pts[-1])

    def curveTo(self, c1, c2, e):
        a = self.pt
        for i in range(1, 11):
            t = i / 10.0
            u = 1 - t
            x = u ** 3 * a[0] + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t ** 3 * e[0]
            y = u ** 3 * a[1] + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t ** 3 * e[1]
            self.cur.append(self._p((x, y)))
        self.pt = e

    def closePath(self):
        self._end()

    def endPath(self):
        self._end()

    def _end(self):
        if len(self.cur) > 2:
            self.contours.append(self.cur)
        self.cur = []

    @staticmethod
    def _area(c):
        return sum(c[i][0] * c[(i + 1) % len(c)][1] - c[(i + 1) % len(c)][0] * c[i][1] for i in range(len(c))) / 2.0

    def mask(self, size):
        from PIL import Image, ImageDraw
        self._end()
        if not self.contours:
            return None
        areas = [self._area(c) for c in self.contours]
        outer = max(areas, key=abs)
        m = Image.new("L", size, 0)
        d = ImageDraw.Draw(m)
        order = sorted(range(len(areas)), key=lambda i: (areas[i] * outer < 0))  # outer shapes first, then holes
        for i in order:
            d.polygon(self.contours[i], fill=(255 if areas[i] * outer > 0 else 0))
        return m


def text_engine(fp, size):
    """Pillow shaping if it is complete, otherwise HarfBuzz."""
    from PIL import features
    if not os.environ.get("MEDIAVIDEO_FORCE_HB") and features.check("raqm"):
        return _PILText(fp, size)
    try:
        return _HBText(fp, size)
    except ImportError:
        raise RuntimeError("Nepali text shaping is missing. Close MediaVideo and start it again.")


def hex_rgb(value, default=(255, 255, 255)):
    try:
        v = str(value).strip().lstrip("#")
        if len(v) == 3:
            v = "".join(c * 2 for c in v)
        return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:
        return default


def caption_png(text, style, width, cache_dir):
    """Draw one caption. Returns (file, w, h). The preview and the finished video use the same picture."""
    from PIL import Image, ImageDraw, ImageFilter
    st = dict(STYLE, **{k: v for k, v in (style or {}).items() if v is not None})
    key = hashlib.sha1(json.dumps(["v3", text, {k: st[k] for k in STYLE}, width], sort_keys=True,
                                  ensure_ascii=False).encode("utf-8")).hexdigest()[:24]
    out = Path(cache_dir) / f"text_{key}.png"
    if out.exists():
        with Image.open(out) as im:
            return out, im.width, im.height
    lines = parse_lines(text) or [["..."]]
    scale = width / 1080.0
    size = max(12, int(num(st["size"], 92, 16, 400) * scale))
    limit = width * 0.88
    fp = font_path()
    while True:
        f = text_engine(fp, size)
        sp = f.length(" ")
        widths = [sum(f.length(w) for w in ln) + sp * (len(ln) - 1) for ln in lines]
        if max(widths) <= limit or size < 14:
            break
        size -= 2
    lh = int(size * 1.5)
    box = int(num(st["boxAlpha"], 0, 0, 255))
    px, py = int(size * 0.55), int(size * 0.32)
    W, H = int(max(widths)) + 2 * px, lh * len(lines) + 2 * py
    W, H = W + W % 2, H + H % 2
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    main, hi = hex_rgb(st["color"]), hex_rgb(st["hl"], (79, 203, 255))
    words = set(st["words"] or [])
    for r, ln in enumerate(lines):
        x = px if st["align"] == "left" else (W - widths[r]) / 2
        y = py + r * lh
        for w in ln:
            star = len(w) > 2 and w.startswith("*") and w.endswith("*")      # *word* = highlight colour
            shown = w.strip("*") if star else w
            f.draw(layer, x, y, shown, (hi if star or w.strip(",.!?।") in words or w in words else main) + (255,))
            x += f.length(w) + sp
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if box:
        ImageDraw.Draw(img).rounded_rectangle([0, 0, W - 1, H - 1], radius=int(size * 0.5),
                                              fill=hex_rgb(st["box"], (0, 0, 0)) + (box,))
    if st["shadow"]:
        sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sh.putalpha(layer.getchannel("A").point(lambda v: int(v * 0.7)))
        sh = sh.filter(ImageFilter.GaussianBlur(max(1, size * 0.07)))
        img.alpha_composite(sh)
        img.alpha_composite(sh)
    img.alpha_composite(layer)
    tmp = out.with_name(f"{out.stem}.{os.getpid()}.part.png")
    img.save(tmp)
    os.replace(tmp, out)
    return out, W, H
