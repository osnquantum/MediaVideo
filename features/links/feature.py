"""Import media from a web link: Google Drive, Dropbox or a direct file address. Also keeps a list of saved links."""
import ipaddress
import re
import socket
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlencode, urlparse, urlunparse

from mediavideo.store import new_id
from mediavideo.util import AUDIO_EXT, IMAGE_EXT, VIDEO_EXT, data_dir

LIMIT = 4_000_000_000
BY_TYPE = {"video/mp4": ".mp4", "video/quicktime": ".mov", "video/webm": ".webm", "video/x-matroska": ".mkv", "audio/mpeg": ".mp3", "audio/mp4": ".m4a",
           "audio/x-m4a": ".m4a", "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/ogg": ".ogg", "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}


def direct(url):
    """Turn a share link into the address of the file itself."""
    u = urlparse(url.strip())
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("Paste a full link that starts with https://")
    host = u.hostname.lower()
    if host in ("drive.google.com", "docs.google.com"):
        if "/folders/" in u.path:
            raise ValueError("This is a Google Drive folder. Open the folder and copy the link of one file.")
        m = re.search(r"/d/([\w-]{10,})", u.path)
        fid = m[1] if m else (parse_qs(u.query).get("id") or [None])[0]
        if not fid:
            raise ValueError("This Google Drive link does not point to a file.")
        return "https://drive.usercontent.google.com/download?" + urlencode({"id": fid, "export": "download", "confirm": "t"})
    if host.endswith("dropbox.com"):
        q = {k: v[0] for k, v in parse_qs(u.query).items() if k != "dl"}
        return urlunparse(u._replace(query=urlencode(dict(q, dl="1"))))
    return url.strip()


def check_public(url):
    """Only real internet addresses, never devices on the home or office network."""
    u = urlparse(url)
    if u.scheme not in ("http", "https"):
        raise ValueError("This link cannot be used.")
    try:
        found = socket.getaddrinfo(u.hostname, u.port or 443, proto=socket.IPPROTO_TCP)
    except OSError:
        raise RuntimeError("This website could not be reached. Check the link and your internet.")
    for f in found:
        if not ipaddress.ip_address(f[4][0].split("%")[0]).is_global:
            raise ValueError("This link points to a private network address, so it was not opened.")


class Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_public(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def file_name(resp, url):
    cd = resp.headers.get("Content-Disposition", "")
    m = re.search(r"filename\*=UTF-8''([^;]+)", cd, re.I) or re.search(r'filename="?([^";]+)', cd, re.I)
    name = unquote(m[1]) if m else unquote(Path(urlparse(url).path).name)
    name = Path(name.replace("\\", "/")).name[:120] or "from_link"
    if Path(name).suffix.lower() not in VIDEO_EXT | AUDIO_EXT | IMAGE_EXT:
        ext = BY_TYPE.get(resp.headers.get_content_type())
        if not ext:
            if resp.headers.get_content_type() == "text/html":
                raise RuntimeError("This link opens a web page, not a file. For Google Drive, set the file to "
                                   "\"Anyone with the link\". For other sites, download the file first and drop it here.")
            raise RuntimeError("This link is not a video, picture or sound file.")
        name += ext
    return name


def register(api):
    def fetch(url, job):
        job.step("Opening the link", 0.02)
        real = direct(url)
        check_public(real)
        opener = urllib.request.build_opener(Redirects)
        req = urllib.request.Request(real, headers={"User-Agent": "MediaVideo/1.0"})
        try:
            resp = opener.open(req, timeout=40)
        except urllib.error.HTTPError as e:
            why = {401: "it needs a sign-in", 403: "it is not shared with everyone", 404: "the file was not found"}.get(e.code, f"error {e.code}")
            raise RuntimeError(f"The link did not open: {why}.")
        except urllib.error.URLError as e:
            raise RuntimeError(f"The link did not open: {e.reason}")
        with resp:
            name = file_name(resp, resp.geturl())
            total = int(resp.headers.get("Content-Length") or 0)
            if total > LIMIT:
                raise RuntimeError("This file is larger than 4 GB.")
            dest = data_dir() / "media" / f"{new_id('u')}{Path(name).suffix.lower()}"
            got = 0
            try:
                with open(dest, "wb") as fh:
                    while True:
                        chunk = resp.read(1 << 18)
                        if not chunk:
                            break
                        got += len(chunk)
                        if got > LIMIT:
                            raise RuntimeError("This file is larger than 4 GB.")
                        fh.write(chunk)
                        job.step(f"Downloading {got / 1e6:.0f} MB", min(0.95, got / total) if total else 0.5)
                if total and got < total:
                    raise RuntimeError("The download stopped before it was complete. Try again.")
                item = api.app.add_media(dest, name, link=url)
            except BaseException:
                dest.unlink(missing_ok=True)
                raise
        return {"media": item["id"], "name": name}

    def start(b):
        url = str(b.get("url", "")).strip()
        direct(url)
        return {"job": api.job("Import from link", lambda job: fetch(url, job)).id}

    def save_links(b):
        rows = []
        for r in (b.get("links") or [])[:60]:
            u = str(r.get("url", "")).strip()
            if urlparse(u).scheme in ("http", "https"):
                rows.append({"name": str(r.get("name") or urlparse(u).hostname)[:80], "url": u[:1000]})
        api.set(links=rows)
        return {"links": rows}

    api.route("import", start)
    api.route("links", lambda b: {"links": api.settings().get("links") or []})
    api.route("save_links", save_links)
