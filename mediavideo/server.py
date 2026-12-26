"""The local web server. It only listens on this computer (127.0.0.1)."""
from __future__ import annotations

import json
import mimetypes
import os
import re
import secrets
import shutil
import socketserver
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import __version__, oldapp, render, updater
from .features import Features
from .jobs import Jobs
from .store import FORMATS, Changed, Library, Projects, Settings, new_id
from .text import STYLE, caption_png
from .util import ROOT, Cancelled, data_dir, num, open_path, safe_name, write_json

TYPES = {".js": "text/javascript", ".css": "text/css", ".html": "text/html; charset=utf-8", ".mp4": "video/mp4", ".mov": "video/quicktime",
         ".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav", ".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml",
         ".ttf": "font/ttf", ".webp": "image/webp"}


class App:
    def __init__(self):
        self.token = secrets.token_urlsafe(24)
        self.settings, self.jobs = Settings(), Jobs()
        self.lib, self.projects = Library(), Projects()
        self.features = Features(self)
        self.exit_code = 0
        self.httpd = None
        self.news = 0                   # goes up when projects or files came in from outside, so the page looks again
        self.notices = {}               # short messages that the open page shows once
        oldapp.bring_over(self)
        self.features.load_all()
        for it in self.lib.list():          # anything that was not finished last time, and sound waves for the built-in music
            if not it.get("ready") and it["kind"] != "image" and not it["missing"]:
                self.jobs.add("import", f"Preparing {it['name']}", lambda job, mid=it["id"]: self.lib.prepare(mid, job))

    # ---- pieces used by the routes and by features ----
    def add_media(self, path, name=None, copy_file=False, prepare=True, **extra):
        item = self.lib.add(path, name, copy_file, **extra)
        if prepare and not item.get("ready"):
            self.jobs.add("import", f"Preparing {item['name']}", lambda job: self.lib.prepare(item["id"], job))
        return item

    def export(self, project, quality="normal", folder=None, name=None, then=None):
        folder = Path(folder or data_dir() / "exports")
        p = json.loads(json.dumps(project))

        def work(job):
            job.step("Making the video")
            stem, k = safe_name(name or p["name"]), 2
            out = folder / f"{stem}.mp4"
            while out.exists():
                out = folder / f"{stem}_{k}.mp4"
                k += 1
            r = render.render(p, self.lib, out, job, quality, 0, 0.97)
            job.step("Saving cover picture and post text")
            render.cover(out, out.with_name(out.stem + "_cover.jpg"), render.cover_time(p))
            if (p.get("post_text") or "").strip():
                out.with_name(out.stem + "_post_text.txt").write_text(p["post_text"], encoding="utf-8")
            if then:
                then(out)
            for f in list(self.features.active.values()):         # features may do something with a finished video
                if "export.done" in f.services:
                    try:
                        f.services["export.done"](p, out, job)
                    except Cancelled:
                        raise
                    except Exception as e:
                        self.notices[f"{f.id}:{out.name}"] = f"{f.meta.get('name', f.id)}: {e}"
            return {"file": out.name, "folder": str(folder), "dur": r["dur"], "here": folder == data_dir() / "exports"}
        return self.jobs.add("export", p["name"], work, "heavy")

    def exports(self):
        rows = []
        for f in (data_dir() / "exports").glob("*.mp4"):
            if not f.name.endswith(".partial.mp4"):
                s = f.stat()
                rows.append({"file": f.name, "size": s.st_size, "time": s.st_mtime, "cover": f.with_name(f.stem + "_cover.jpg").exists()})
        return sorted(rows, key=lambda r: -r["time"])[:60]

    def state(self):
        return {"version": __version__, "media": self.lib.list(), "projects": self.projects.list(), "features": self.features.views(),
                "revision": self.features.revision, "exports": self.exports(), "formats": FORMATS, "style": STYLE,
                "transitions": render.TRANSITIONS, "looks": {k: v[0] for k, v in render.LOOKS.items()}, "motions": render.MOTIONS,
                "anims": render.TEXT_ANIMS, "logo_pos": render.LOGO_POS, "data": str(data_dir())}

    # ---- actions called by the page ----
    def act(self, name, b):
        fn = getattr(self, "do_" + name.replace(".", "_"), None)
        if not fn:
            raise KeyError(name)
        return fn(b)

    def do_project_new(self, b):
        return self.projects.new(str(b.get("name") or "New video")[:80], b.get("format", "9:16"))

    def do_project_get(self, b):
        return self.projects.get(b["id"])

    def do_project_save(self, b):
        p = b["project"]
        if not isinstance(p.get("clips"), list) or len(p["clips"]) > 600:
            raise ValueError("This project could not be saved.")
        try:
            return {"rev": self.projects.save(p, checked=True)["rev"]}
        except Changed:
            return {"changed": True}

    def do_project_copy(self, b):
        p = self.projects.get(b["id"])
        p.update(id=new_id("p"), name=p["name"] + " (copy)")
        return self.projects.save(p)

    def do_project_remove(self, b):
        self.projects.remove(b["id"])
        return {}

    def do_media_rename(self, b):
        self.lib.update(b["id"], name=str(b["name"])[:120])
        return {}

    def do_media_remove(self, b):
        used = [p["name"] for p in map(lambda r: self.projects.get(r["id"]), self.projects.list())
                if any(c.get("media") == b["id"] for c in p["clips"])]
        if used and not b.get("force"):
            return {"used": used}
        self.lib.remove(b["id"])
        return {}

    def do_text(self, b):
        w = int(num(b.get("width"), 1080, 200, 4000))
        out, tw, th = caption_png(str(b.get("text", ""))[:600], b.get("style"), w, data_dir() / "cache")
        return {"url": f"/cache/{out.name}", "w": tw, "h": th}

    def do_logo(self, b):
        box = render.logo_box(b)
        lp, w, h = render.logo_png(int(b["w"] * box["w"]), (b.get("logo") or {}).get("style", "transparent"))
        return {"url": f"/cache/{lp.name}", "w": w, "h": h, "box": box}

    def do_export(self, b):
        job = self.export(self.projects.get(b["id"]), b.get("quality", "normal"))
        return {"job": job.id}

    def do_export_remove(self, b):
        f = self._export_file(b["file"])
        for x in (f, f.with_name(f.stem + "_cover.jpg"), f.with_name(f.stem + "_post_text.txt")):
            x.unlink(missing_ok=True)
        return {}

    def do_open(self, b):
        what = {"exports": data_dir() / "exports", "data": data_dir(), "features": data_dir() / "features"}
        open_path(what[b["what"]])
        return {}

    def do_job_cancel(self, b):
        job = self.jobs.items.get(b["id"])
        if job:
            job.cancel()
        return {}

    def do_feature_toggle(self, b):
        self.features.toggle(b["id"], b["on"])
        return {}

    def do_feature_settings(self, b):
        self.features.save_settings(b["id"], b["values"])
        return {}

    def do_feature_reload(self, b):
        self.features.load_all()
        return {"errors": self.features.errors}

    def do_update_check(self, b):
        return updater.status()

    def do_update_apply(self, b):
        def work(job):
            others = [j for j in self.jobs.items.values() if j is not job and j.state in ("waiting", "working")]
            if others:
                raise RuntimeError("A video is still being made. Update when it is finished.")
            r = updater.apply(self, job)
            if r["restart"]:
                threading.Timer(1.2, self.stop, [updater.RESTART]).start()
            return r
        return {"job": self.jobs.add("update", "Updating MediaVideo", work).id}

    def do_quit(self, b):
        threading.Timer(0.4, self.stop, [0]).start()
        return {}

    def stop(self, code=0):
        self.exit_code = code
        for fid in list(self.features.active):
            self.features._stop(fid)
        for j in list(self.jobs.items.values()):
            if j.state in ("waiting", "working"):
                j.cancel()
        self.httpd.shutdown()

    def _export_file(self, name):
        f = data_dir() / "exports" / Path(str(name)).name
        if not f.exists():
            raise KeyError("file")
        return f


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    app: App = None

    def log_message(self, *a):
        pass

    def _host_ok(self):
        # a web page elsewhere must not be able to reach this server under another name
        return re.sub(r":\d+$", "", self.headers.get("Host", "")) in ("127.0.0.1", "localhost")

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True          # the page was closed or reloaded

    def _send(self, code, body, ctype="application/json", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _file(self, path, cache=False, download=None):
        path = Path(path)
        if not path.is_file():
            return self._send(404, {"error": "This file is not there any more."})
        size = path.stat().st_size
        a, b, code = 0, size - 1, 200
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range", ""))
        if m and (m[1] or m[2]) and size:
            if m[1]:
                a, b = int(m[1]), min(int(m[2]) if m[2] else size - 1, size - 1)
            else:
                a = max(0, size - int(m[2]))
            if a > b:
                return self._send(416, b"", "text/plain", {"Content-Range": f"bytes */{size}"})
            code = 206
        self.send_response(code)
        self.send_header("Content-Type", TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(b - a + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "private, max-age=86400" if cache else "no-cache")
        if code == 206:
            self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        if download:
            from urllib.parse import quote
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(download)}")
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(path, "rb") as fh:
            fh.seek(a)
            left = b - a + 1
            while left > 0:
                chunk = fh.read(min(262144, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "Open MediaVideo at http://127.0.0.1"})
        try:
            self._get(urlparse(self.path))
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        except KeyError:
            self._send(404, {"error": "Not found"})
        except Exception as e:
            traceback.print_exc()
            self._send(500, {"error": str(e)[-400:]})

    def _get(self, u):
        app, parts = self.app, [unquote(x) for x in u.path.strip("/").split("/")]
        if u.path == "/":
            html = (ROOT / "web" / "index.html").read_text(encoding="utf-8").replace("{{TOKEN}}", app.token).replace("{{V}}", self._webv())
            return self._send(200, html.encode("utf-8"), TYPES[".html"], {
                "Content-Security-Policy": "default-src 'self'; script-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
                                           "frame-ancestors 'none'; base-uri 'none'; form-action 'self'", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer"})
        if parts[0] == "web" and len(parts) == 2:
            return self._file(ROOT / "web" / Path(parts[1]).name)
        if parts[0] == "features" and len(parts) == 3 and parts[2].endswith((".js", ".css", ".svg", ".png")):
            f = app.features.active.get(parts[1])
            return self._file(f.folder / Path(parts[2]).name) if f else self._send(404, {"error": "off"})
        if parts[0] == "cache" and len(parts) == 2 and re.match(r"^[\w.\-]+$", parts[1]):
            return self._file(data_dir() / "cache" / parts[1], cache=True)
        if parts[0] == "media" and len(parts) == 3:
            it = app.lib.get(parts[1])
            if not it:
                raise KeyError("media")
            if parts[2] == "file" or (parts[2] == "proxy" and not it.get("proxy")):
                return self._file(it["path"], cache=False)
            if parts[2] in ("proxy", "strip", "wave") and it.get(parts[2]):
                return self._file(data_dir() / "cache" / it[parts[2]], cache=True)
            raise KeyError("media")
        if parts[0] == "exports" and len(parts) == 2:
            f = app._export_file(parts[1])
            return self._file(f, download=f.name if "download" in parse_qs(u.query, keep_blank_values=True) else None)
        if u.path == "/api/state":
            return self._send(200, app.state())
        if u.path == "/api/jobs":
            return self._send(200, {"jobs": app.jobs.views(), "revision": app.features.revision, "boot": app.token[:6],
                                    "touched": app.projects.touched, "news": app.news, "notices": app.notices})
        self._send(404, {"error": "Not found"})

    def _webv(self):
        return str(int(max(f.stat().st_mtime for f in (ROOT / "web").iterdir())))

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        ok = self._host_ok() and secrets.compare_digest(self.headers.get("X-MediaVideo", ""), self.app.token)
        if not ok:
            self.close_connection = True
            return self._send(403, {"error": "This page is out of date. Reload it."})
        u = urlparse(self.path)
        try:
            if u.path == "/api/upload":
                return self._send(200, self._upload(parse_qs(u.query), size))
            if size > 30_000_000:
                self.close_connection = True
                return self._send(413, {"error": "Too much data."})
            body = json.loads(self.rfile.read(size) or b"{}")
            if u.path.startswith("/api/x/"):
                _, _, _, fid, route = u.path.split("/", 4)
                res = self.app.features.call(fid, route, body)
            else:
                res = self.app.act(u.path[5:], body)
            self._send(200, res if res is not None else {})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        except KeyError as e:
            self._send(404, {"error": f"Not found: {e.args[0] if e.args else ''}"})
        except Cancelled:
            self._send(409, {"error": "Stopped."})
        except (RuntimeError, ValueError) as e:
            self._send(400, {"error": str(e)[-500:]})
        except Exception as e:
            traceback.print_exc()
            self._send(500, {"error": f"{type(e).__name__}: {str(e)[-400:]}"})

    def _upload(self, q, size):
        name = Path(q.get("name", ["file"])[0].replace("\\", "/")).name[:160]
        free = shutil.disk_usage(data_dir()).free
        if size <= 0 or size > free - 500_000_000:
            self.close_connection = True
            raise RuntimeError("There is not enough free space on this computer for this file." if size > 0 else "This file is empty.")
        dest = data_dir() / "media" / f"{new_id('u')}{Path(name).suffix.lower()}"
        try:
            with open(dest, "wb") as fh:
                left = size
                while left > 0:
                    chunk = self.rfile.read(min(1 << 20, left))
                    if not chunk:
                        raise RuntimeError("The upload was interrupted.")
                    fh.write(chunk)
                    left -= len(chunk)
            return self.app.add_media(dest, name)
        except Exception:
            dest.unlink(missing_ok=True)
            self.close_connection = True
            raise


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = not sys.platform.startswith("win")

    def server_bind(self):
        # the normal way also looks up this computer's network name, which can take half a minute on a Mac
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def serve(port=8765, on_ready=None):
    app = App()
    Handler.app = app
    httpd = None
    for p in ([port] if port == 0 else range(port, port + 20)):
        try:
            httpd = Server(("127.0.0.1", p), Handler)
            break
        except OSError:
            continue
    if not httpd:
        raise RuntimeError("No free port was found.")
    app.httpd = httpd
    url = f"http://127.0.0.1:{httpd.server_address[1]}"
    # leftovers of a run that was closed while rendering
    for old in (data_dir() / "tmp").iterdir():
        if time.time() - old.stat().st_mtime > 86400:
            shutil.rmtree(old, ignore_errors=True) if old.is_dir() else old.unlink(missing_ok=True)
    # how the Claude connector on this computer finds this server; only this user can read it
    here = data_dir() / "connection.json"
    write_json(here, {"url": url, "token": app.token, "pid": os.getpid()}, private=True)
    if on_ready:
        on_ready(url, app)
    try:
        httpd.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        pass
    httpd.server_close()
    try:
        if json.loads(here.read_text(encoding="utf-8")).get("token") == app.token:
            here.unlink()
    except (OSError, ValueError):
        pass
    return app.exit_code
