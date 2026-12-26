"""Feature service: every feature is a small folder that can be added, updated, switched on or off while MediaVideo runs.

features/<id>/feature.json   name, version, description, settings
features/<id>/feature.py     register(api): adds routes and services
features/<id>/ui.js          optional panel in the editor
Your own features go in the "features" folder inside your MediaVideo data folder. Updates never touch them.
"""
from __future__ import annotations

import importlib.util
import re
import sys
import threading
import traceback
from pathlib import Path

from .util import ROOT, data_dir, read_json

ID = re.compile(r"^[a-z][a-z0-9_]{1,30}$")


class FeatureApi:
    """What a feature gets to work with."""

    def __init__(self, app, fid, folder, meta):
        self.app, self.id, self.folder, self.meta = app, fid, folder, meta
        self.routes, self.services, self.stops = {}, {}, []
        self.stopped = threading.Event()

    def route(self, name, fn):
        """fn(body: dict) -> dict. The panel calls it with app.call('<feature>/<name>', body)."""
        self.routes[name] = fn

    def service(self, name, fn):
        """Something other features may use: api.use('voice.speak')(...)"""
        self.services[name] = fn

    def use(self, name):
        for f in self.app.features.active.values():
            if name in f.services:
                return f.services[name]
        return None

    def settings(self) -> dict:
        base = {s["key"]: s.get("default") for s in self.meta.get("settings", [])}
        base.update(self.app.settings.section("feature." + self.id))
        return base

    def set(self, **values):
        self.app.settings.update("feature." + self.id, values)

    def job(self, title, fn, lane="light"):
        return self.app.jobs.add(self.id, title, fn, lane)

    def on_stop(self, fn):
        self.stops.append(fn)


class Features:
    def __init__(self, app):
        self.app = app
        self.active, self.errors, self.found = {}, {}, {}
        self.lock = threading.RLock()
        self.revision = 0

    def folders(self):
        own = data_dir() / "features"
        own.mkdir(exist_ok=True)
        return [(ROOT / "features", True), (own, False)]

    def scan(self):
        found = {}
        for base, builtin in self.folders():
            for d in sorted(base.iterdir()) if base.exists() else []:
                meta = read_json(d / "feature.json", None)
                if d.is_dir() and meta and ID.match(d.name):
                    found[d.name] = (d, meta, builtin)
        return found

    def load_all(self):
        """Load or reload everything. Used at start, after an update and by the Reload button."""
        with self.lock:
            for fid in list(self.active):
                self._stop(fid)
            self.errors = {}
            self.found = self.scan()
            for fid in self.found:
                if self.enabled(fid):
                    self._start(fid)
            self.revision += 1

    def enabled(self, fid):
        return self.app.settings.section("features").get(fid, self.found[fid][1].get("enabled", True))

    def _start(self, fid):
        folder, meta, _ = self.found[fid]
        api = FeatureApi(self.app, fid, folder, meta)
        name = f"mediavideo_feature_{fid}"
        try:
            sys.modules.pop(name, None)
            code = folder / "feature.py"
            if code.exists():
                spec = importlib.util.spec_from_file_location(name, code)
                mod = importlib.util.module_from_spec(spec)
                sys.modules[name] = mod
                # read the source itself, never an old compiled copy, so a changed file is always used
                exec(compile(code.read_text(encoding="utf-8"), str(code), "exec"), mod.__dict__)
                self.active[fid] = api
                mod.register(api)
            self.active[fid] = api
            self.errors.pop(fid, None)
        except Exception as e:
            self.active.pop(fid, None)
            self.errors[fid] = f"{type(e).__name__}: {e}"
            traceback.print_exc()

    def _stop(self, fid):
        api = self.active.pop(fid, None)
        if api:
            api.stopped.set()
            for fn in api.stops:
                try:
                    fn()
                except Exception:
                    traceback.print_exc()

    def toggle(self, fid, on):
        with self.lock:
            if fid not in self.found:
                raise KeyError("feature")
            self.app.settings.update("features", {fid: bool(on)})
            self._stop(fid)
            if on:
                self._start(fid)
            self.revision += 1

    def save_settings(self, fid, values):
        with self.lock:
            meta = self.found[fid][1]
            clean = {}
            for s in meta.get("settings", []):
                if s["key"] not in values:
                    continue
                v = values[s["key"]]
                if s["type"] == "number":
                    v = max(s.get("min", -1e9), min(s.get("max", 1e9), float(v)))
                elif s["type"] == "bool":
                    v = bool(v)
                elif s["type"] == "choice":
                    if v not in [o[0] for o in s["options"]]:
                        continue
                else:
                    v = str(v)[:2000]
                clean[s["key"]] = v
            self.app.settings.update("feature." + fid, clean)
            if self.active.get(fid) and meta.get("restart_on_settings"):
                self._stop(fid)
                self._start(fid)

    def call(self, fid, route, body):
        api = self.active.get(fid)
        if not api or route not in api.routes:
            raise KeyError(f"{fid}/{route}")
        return api.routes[route](body)

    def views(self):
        rows = []
        for fid, (folder, meta, builtin) in self.found.items():
            api = self.active.get(fid) or FeatureApi(self.app, fid, folder, meta)
            values = api.settings()
            for s in meta.get("settings", []):
                if s["type"] == "secret":            # a saved key is never sent back to the page
                    values[s["key"]] = ""
                    values[s["key"] + "_saved"] = bool(api.settings().get(s["key"]))
            ui = folder / "ui.js"
            rows.append({"id": fid, "name": meta.get("name", fid), "version": meta.get("version", "1.0"), "icon": meta.get("icon", ""),
                         "description": meta.get("description", ""), "order": meta.get("order", 50), "builtin": builtin,
                         "on": fid in self.active, "error": self.errors.get(fid), "settings": meta.get("settings", []), "values": values,
                         "ui": f"/features/{fid}/ui.js?r={self.revision}-{int(ui.stat().st_mtime)}" if ui.exists() else None})
        return sorted(rows, key=lambda r: (r["order"], r["id"]))
