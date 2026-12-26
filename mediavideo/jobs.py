"""Background work (making videos, voices, downloads) with progress and cancel."""
from __future__ import annotations

import itertools
import queue
import threading
import time
import traceback

from .util import Cancelled


class Job:
    def __init__(self, jid, kind, title, fn):
        self.id, self.kind, self.title, self.fn = jid, kind, title, fn
        self.state, self.progress, self.note = "waiting", 0.0, ""
        self.result = self.error = self.proc = None
        self.cancelled = False
        self.created = time.time()
        self.finished = 0.0
        self.started = 0.0

    def step(self, note, progress=None):
        if self.cancelled:
            raise Cancelled()
        self.note = note
        if progress is not None:
            self.progress = progress

    def cancel(self):
        self.cancelled = True
        if self.state == "waiting":
            self.state = "cancelled"
            self.finished = time.time()
        p = self.proc
        if p:
            try:
                p.kill()
            except Exception:
                pass

    def view(self):
        eta = None
        if self.state == "working" and self.progress > 0.04:
            eta = (time.time() - self.started) * (1 - self.progress) / self.progress
        return {"id": self.id, "kind": self.kind, "title": self.title, "state": self.state, "note": self.note,
                "progress": round(self.progress, 4), "eta": eta, "result": self.result, "error": self.error}


class Jobs:
    """Two lanes: heavy work (rendering) one at a time, light work (voice, import) beside it."""

    def __init__(self):
        self.items, self.lock = {}, threading.Lock()
        self.count = itertools.count(1)
        self.lanes = {"heavy": queue.Queue(), "light": queue.Queue()}
        for name, workers in (("heavy", 1), ("light", 2)):
            for _ in range(workers):
                threading.Thread(target=self._work, args=(self.lanes[name],), daemon=True).start()

    def add(self, kind, title, fn, lane="light") -> Job:
        with self.lock:
            job = Job(str(next(self.count)), kind, title, fn)
            self.items[job.id] = job
            done = [j for j in self.items.values() if j.finished]
            for old in sorted(done, key=lambda j: j.finished)[:-40]:
                self.items.pop(old.id, None)
        self.lanes[lane].put(job)
        return job

    def _work(self, q):
        while True:
            job = q.get()
            if job.cancelled:
                continue
            job.state, job.started = "working", time.time()
            try:
                job.result = job.fn(job)
                job.state, job.progress = "done", 1.0
            except Cancelled:
                job.state = "cancelled"
            except Exception as e:
                if job.cancelled:
                    job.state = "cancelled"
                else:
                    job.state, job.error = "failed", str(e)[-600:] or type(e).__name__
                    traceback.print_exc()
            job.finished = time.time()

    def views(self):
        with self.lock:
            return [j.view() for j in self.items.values()]

    def busy(self):
        with self.lock:
            return any(j.state in ("waiting", "working") for j in self.items.values())
