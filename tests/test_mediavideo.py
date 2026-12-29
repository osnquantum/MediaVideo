"""Checks that run on Windows, macOS and Linux:  python -m unittest -v tests.test_mediavideo"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="mediavideo_test_"))
os.environ["MEDIAVIDEO_DATA"] = str(TMP / "डाटा folder's data")      # Nepali letters, a space and a quote on purpose

from mediavideo import parts, render, server, text, updater, util  # noqa: E402


def wait(job, seconds=240):
    end = time.time() + seconds
    while job.state in ("waiting", "working") and time.time() < end:
        time.sleep(0.1)
    if job.state in ("waiting", "working"):              # say what it was doing, so a slow machine and a stuck video can be told apart
        print(f"\nSTUCK: {job.title} | {job.state} | {job.note} | {job.progress:.2f} | after {time.time() - job.created:.0f} s", flush=True)
        for t in sys._current_frames().values():
            print("".join(traceback.format_stack(t)[-4:]), flush=True)
        if sys.platform.startswith("win"):
            for _ in range(2):
                subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Process | Sort-Object CPU -Descending | Select-Object -First 12 Id,ProcessName,CPU,StartTime | Format-Table | Out-String -Width 200; "
                                "Get-CimInstance Win32_Process -Filter \"Name like 'ffmpeg%'\" | ForEach-Object { $_.CommandLine.Substring(0, [Math]::Min(1500, $_.CommandLine.Length)) }"])
                time.sleep(5)
    return job


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ready = threading.Event()

        def on_ready(url, app):
            Base.url, Base.app = url, app
            ready.set()
        if not hasattr(Base, "url"):
            Base.thread = threading.Thread(target=server.serve, args=(0, on_ready), daemon=True)
            Base.thread.start()
            assert ready.wait(120), "MediaVideo did not start"
            v = TMP / "raw भिडियो 1.mp4"
            util.run(["-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=7", "-f", "lavfi", "-i", "sine=frequency=330:duration=7",
                      "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", v])
            Base.video = Base.app.add_media(v, copy_file=True, prepare=False)
            Base.app.lib.prepare(Base.video["id"])
            Base.app.settings.update("feature.autopromo", {"voice": False})

    def post(self, path, body=None, token=None, raw=None, headers=None):
        req = urllib.request.Request(self.url + path, data=raw if raw is not None else json.dumps(body or {}).encode(), method="POST",
                                     headers={"X-MediaVideo": self.app.token if token is None else token, **(headers or {})})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())


class Text(Base):
    def test_nepali_caption_both_engines(self):
        for force in ("", "1"):
            os.environ["MEDIAVIDEO_FORCE_HB"] = force
            if not force:
                os.environ.pop("MEDIAVIDEO_FORCE_HB")
            f, w, h = text.caption_png(f"*ग्लो* आयो{force} / ट्रिटमेन्ट", {}, 1080, TMP)
            self.assertTrue(f.exists() and w > 200 and h > 150)
        os.environ.pop("MEDIAVIDEO_FORCE_HB", None)

    def test_voice_tags_never_on_screen(self):
        self.assertEqual(text.parse_lines("[excited] नयाँ / आयो"), [["नयाँ"], ["आयो"]])


class Video(Base):
    def project(self, fmt="9:16"):
        vid = self.video["id"]
        clips, t = [], 0
        for i, kind in enumerate(render.TRANSITIONS):
            clips.append({"id": f"c{i}", "track": "video", "media": vid, "start": round(t, 3), "dur": 0.7, "in": 0.3 * (i % 5), "fit": ["cover", "blur", "contain"][i % 3],
                          "trans": {"type": kind, "dur": 0.3} if i else None, "motion": list(render.MOTIONS)[i % len(render.MOTIONS)], "look": list(render.LOOKS)[i % len(render.LOOKS)]})
            t += 0.7
        clips += [{"id": "t", "track": "text", "text": "नयाँ *आयो!*", "start": 0.2, "dur": 2, "anim": "pop", "ypos": 40},
                  {"id": "o", "track": "overlay", "media": "builtin_logo", "start": 1, "dur": 2, "scale": 40, "x": 20, "y": -20, "opacity": 80, "trans": {"type": "fade", "dur": 0.3}},
                  {"id": "v", "track": "voice", "media": vid, "start": 1, "dur": 2, "in": 1, "speed": 1.5},
                  {"id": "m", "track": "music", "media": "builtin_music", "start": 0, "dur": 99, "loop": True, "fadeOut": 1}]
        return self.app.projects.new("Test", fmt, clips=clips), t

    def test_every_transition_and_effect(self):
        p, t = self.project()
        out = TMP / "all.mp4"
        render.render(p, self.app.lib, out, quality="draft")
        info = util.probe(out)
        self.assertEqual((info["w"], info["h"], info["audio"]), (540, 960, True))
        self.assertAlmostEqual(info["dur"], t, delta=0.2)

    def test_other_shapes(self):
        for fmt, size in (("1:1", (540, 540)), ("16:9", (960, 540))):
            p, _ = self.project(fmt)
            p["clips"] = [c for c in p["clips"] if c["id"] in ("c0", "c1", "t")]
            out = TMP / f"{size[0]}.mp4"
            render.render(p, self.app.lib, out, quality="draft")
            info = util.probe(out)
            self.assertEqual((info["w"], info["h"]), size)

    def test_auto_promo_to_finished_file(self):
        r = self.post("/api/x/autopromo/make", {"media": [self.video["id"]]})
        job = wait(self.app.jobs.items[r["job"]])
        self.assertEqual(job.state, "done", job.error)
        p = self.app.projects.get(job.result["project"])
        self.assertIn("text", {c["track"] for c in p["clips"]})
        main = sorted((c for c in p["clips"] if c["track"] == "video"), key=lambda c: c["start"])
        for a, b in zip(main, main[1:]):
            self.assertAlmostEqual(a["start"] + a["dur"], b["start"], delta=0.01)
        job = wait(self.app.jobs.items[self.post("/api/export", {"id": p["id"], "quality": "draft"})["job"]])
        self.assertEqual(job.state, "done", job.error)
        f = Path(job.result["folder"]) / job.result["file"]
        self.assertTrue(f.exists() and f.with_name(f.stem + "_cover.jpg").exists() and f.with_name(f.stem + "_post_text.txt").exists())

    def test_interview_cut_arranged_with_captions_effects_and_contact(self):
        # a talk with pauses, "umm" and a repeat; the speech-to-text answer is given here, so no internet is needed
        v = TMP / "interview अन्तर्वार्ता.mp4"
        burst = "+".join(f"between(t,{a},{b})" for a, b in ((0.5, 2.0), (3.5, 6.0), (7.5, 10.0), (11.5, 13.5), (15.0, 17.0)))
        util.run(["-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=30:duration=18", "-f", "lavfi", "-i",
                  f"aevalsrc='0.4*sin(2*PI*300*t)*({burst})':s=48000:d=18", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", v])
        it = self.app.add_media(v, copy_file=True, prepare=False)
        self.app.lib.prepare(it["id"])

        def w(text, a, b):
            return {"text": text, "start": a, "end": b, "type": "word"}
        words = [w("उम्म", 0.5, 0.9), w("नमस्ते,", 1.0, 1.4), w("म", 1.45, 1.6), w("माया", 1.65, 2.0),
                 w("पिम्पल", 3.5, 4.0), w("र", 4.05, 4.2), w("दागको", 4.25, 4.8), w("समस्या", 4.85, 5.4), w("हुन्छ।", 5.45, 6.0),
                 w("तर", 7.5, 7.8), w("तर", 7.85, 8.1), w("धेरैलाई", 8.2, 8.8), w("थाहा", 8.9, 9.3), w("छैन", 9.35, 9.6), w("किन?", 9.65, 10.0),
                 w("हामीसँग", 11.5, 12.1), w("दस", 12.15, 12.4), w("वर्षको", 12.45, 12.9), w("अनुभव", 12.95, 13.3), w("छ।", 13.32, 13.5),
                 w("आजै", 15.0, 15.5), w("मेसेज", 15.55, 16.2), w("गर्नुहोस्।", 16.25, 17.0)]
        voice = self.app.features.active["voice"]
        real = voice.services["voice.transcribe"]
        voice.services["voice.transcribe"] = lambda path, verbatim=False: {"words": words}
        try:
            r = self.post("/api/x/autopromo/make", {"media": [it["id"]], "kind": "interview"})
            job = wait(self.app.jobs.items[r["job"]])
        finally:
            voice.services["voice.transcribe"] = real
        self.assertEqual(job.state, "done", job.error)
        p = self.app.projects.get(job.result["project"])
        main = sorted((c for c in p["clips"] if c["track"] == "video" and not c.get("noLogo")), key=lambda c: c["start"])
        self.assertLess(sum(c["dur"] for c in main), 14.0)                       # pauses, umm and the greeting are gone
        self.assertLess(main[0]["in"], 10.0)
        self.assertGreater(main[0]["in"], 7.0)                                   # the question opens the video
        self.assertTrue(all(c.get("clean") and c.get("enhance") for c in main))
        texts = [c["text"] for c in sorted((c for c in p["clips"] if c["track"] == "text"), key=lambda c: c["start"])]
        self.assertNotIn("उम्म", " ".join(texts))
        self.assertNotIn("तर तर", " ".join(texts))
        self.assertTrue(any("9851401623" in t for t in texts), texts)        # phone and address during the CTA
        self.assertGreaterEqual({c["media"] for c in p["clips"] if c["track"] == "sfx"}, {"builtin_sfx_whoosh", "builtin_sfx_ding"})
        job = wait(self.app.jobs.items[self.post("/api/export", {"id": p["id"], "quality": "draft"})["job"]])
        self.assertEqual(job.state, "done", job.error)

    def test_voice_over_promo_has_effects_type_and_clean_sound(self):
        r = self.post("/api/x/autopromo/make", {"media": [self.video["id"]], "kind": "training"})
        job = wait(self.app.jobs.items[r["job"]])
        self.assertEqual(job.state, "done", job.error)
        p = self.app.projects.get(job.result["project"])
        self.assertTrue(p["script"].startswith("training"))
        self.assertIn("builtin_sfx_ding", {c["media"] for c in p["clips"] if c["track"] == "sfx"})
        self.assertTrue(all(c.get("clean") for c in p["clips"] if c["track"] == "video" and not c.get("noLogo")))
        out = TMP / "effects.mp4"
        render.render(p, self.app.lib, out, quality="draft")
        self.assertGreater(util.probe(out)["dur"], 3)

    def test_watch_folder_makes_each_video_once(self):
        base = TMP / "Mayas Auto"
        (base / "1_Raw_Upload").mkdir(parents=True)
        shutil.copy(self.video["path"], base / "1_Raw_Upload" / "clip one.mp4")
        self.post("/api/feature.settings", {"id": "watch", "values": {"folder": str(base)}})
        job = wait(self.app.jobs.items[self.post("/api/x/watch/scan")["job"]])
        self.assertEqual(job.state, "done", job.error)
        self.assertEqual(len(job.result["made"]), 1)
        self.assertTrue((base / "2_Ready_to_Post" / job.result["made"][0]).exists())
        self.assertTrue((base / "3_For_Claude_Review" / "clip_one" / "info.json").exists())
        job = wait(self.app.jobs.items[self.post("/api/x/watch/scan")["job"]])
        self.assertEqual(job.result["made"], [])
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/api/x/watch/add", {"name": "../../secret.mp4"})


class ThroughDrive(Base):
    def setUp(self):
        self.base = TMP / f"drive_{time.time_ns()}" / "Mayas Auto"
        (self.base / "1_Raw_Upload").mkdir(parents=True)
        self.post("/api/feature.settings", {"id": "watch", "values": {"folder": str(self.base)}})

    def test_small_copies_and_finished_videos_are_not_made_again(self):
        raw = self.base / "1_Raw_Upload"
        for name in ("Claude_Compressed/x/parts/part_000.mp4", "new.mp4", "Folder/done.mp4"):
            (raw / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(self.video["path"], raw / name)
        s = (raw / "Folder" / "done.mp4").stat()
        (self.base / "_processed.json").write_text(json.dumps({f"Folder\\done.mp4|{s.st_size}|{int(s.st_mtime)}": {"status": "done"}}), encoding="utf-8")   # written on Windows
        v = self.post("/api/x/watch/view")
        self.assertEqual({r["name"].replace("\\", "/"): r["new"] for r in v["raw"]}, {"new.mp4": True, "Folder/done.mp4": False})

    def test_check_through_drive_and_back(self):
        frame = self.app.features.active["brand"].services["brand.frame"]("open", "9:16")
        p = self.app.projects.new("मेरो promo", "9:16", clips=[
            {"id": "f", "track": "video", "media": frame["id"], "start": 0, "dur": 1.8, "noLogo": True},
            {"id": "a", "track": "video", "media": self.video["id"], "start": 1.8, "dur": 2, "in": 0, "fit": "blur"},
            {"id": "t", "track": "text", "text": "नयाँ आयो!", "start": 2, "dur": 1.6, "ypos": 95}])
        self.assertAlmostEqual(render.cover_time(p), 2.7, delta=0.01)          # never the logo frame
        job = wait(self.app.jobs.items[self.post("/api/export", {"id": p["id"], "quality": "draft"})["job"]])
        self.assertEqual(job.state, "done", job.error)
        self.assertEqual(len(list((self.base / "2_Ready_to_Post").glob("*.mp4"))), 1)
        d = next((self.base / "3_For_Claude_Review").iterdir())
        info = json.loads((d / "project.json").read_text(encoding="utf-8"))
        self.assertTrue(any("too low" in f["text"] for f in info["check"]))
        self.assertEqual([r["file"] for r in info["parts"]], ["video_000.mp4"])
        self.assertTrue((d / "pictures.jpg").exists() and (d / "video_000.mp4").stat().st_size < 9_500_000)
        self.assertIsNone(self.post("/api/x/claude/inbox", {"id": p["id"]})["waiting"])
        (d / "claude_changes.json").write_text(json.dumps({"project": p["id"], "rev": info["rev"], "note": "Text higher", "changes": [{"do": "set", "clip": "t", "values": {"ypos": 66}}]}), encoding="utf-8")
        self.assertEqual(self.post("/api/x/claude/inbox", {"id": p["id"]})["waiting"], {"count": 1, "note": "Text higher", "older": False})
        self.assertEqual(self.app.projects.get(p["id"])["clips"][2]["ypos"], 95)     # nothing changes before the person says so
        self.post("/api/x/claude/use", {"id": p["id"]})
        self.assertEqual(self.app.projects.get(p["id"])["clips"][2]["ypos"], 66)
        self.assertIsNone(self.post("/api/x/claude/inbox", {"id": p["id"]})["waiting"])


OTHER = """
import sys, json
sys.path.insert(0, sys.argv[1])
from mediavideo import server
server.serve(0, lambda url, app: print(json.dumps({"url": url, "token": app.token}), flush=True))
"""


class TwoComputers(Base):
    """A second MediaVideo with its own data folder; both see the same Google Drive folder."""

    def setUp(self):
        self.base = TMP / f"team_{time.time_ns()}" / "Mayas Auto"
        (self.base / "1_Raw_Upload").mkdir(parents=True)
        self.shared = self.base / "4_MediaVideo_Projects"
        for p in self.app.projects.list():
            self.app.projects._file(p["id"]).unlink()
        self.app.settings.update("feature.share", {"loop": False, "claim_wait": 0.5})
        self.app.settings.update("feature.autopromo", {"voice": False})
        self.post("/api/feature.settings", {"id": "watch", "values": {"folder": str(self.base)}})
        self.post("/api/feature.settings", {"id": "share", "values": {}})
        data = self.base.parent / "second computer"
        data.mkdir()
        (data / "settings.json").write_text(json.dumps({"device": {"name": "Mac", "key": "Mac_1"}, "feature.watch": {"folder": str(self.base)}, "feature.autopromo": {"voice": False},
                                                        "feature.share": {"loop": False, "claim_wait": 0.5}}), encoding="utf-8")
        self.other = subprocess.Popen([sys.executable, "-c", OTHER, str(ROOT)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env={**os.environ, "MEDIAVIDEO_DATA": str(data)})
        self.b = json.loads(self.other.stdout.readline())

    def tearDown(self):
        self.other.kill()
        self.other.wait()
        self.other.stdout.close()

    def on(self, which, path, body=None):
        if which == "A":
            return self.post(path, body)
        req = urllib.request.Request(self.b["url"] + path, data=json.dumps(body or {}).encode(), method="POST", headers={"X-MediaVideo": self.b["token"]})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())

    def get(self, which, path):
        with urllib.request.urlopen((self.url if which == "A" else self.b["url"]) + path, timeout=30) as r:
            return json.loads(r.read())

    def finish(self, which, job):
        for _ in range(1200):
            j = next(x for x in self.get(which, "/api/jobs")["jobs"] if x["id"] == job["job"])
            if j["state"] not in ("waiting", "working"):
                self.assertEqual(j["state"], "done", j.get("error"))
                return j["result"]
            time.sleep(0.1)
        self.fail("too slow")

    def sync(self, *order):
        for w in order:
            self.finish(w, self.on(w, "/api/x/share/now"))

    def names(self, which):
        return sorted(p["name"] for p in self.get(which, "/api/state")["projects"])

    def test_continue_on_the_other_computer(self):
        p = self.app.projects.new("मेरो video", "9:16", clips=[{"id": "a", "track": "video", "media": self.video["id"], "start": 0, "dur": 2, "in": 0, "fit": "blur"}])
        self.sync("A", "B")
        self.assertEqual(self.names("B"), ["मेरो video"])
        for _ in range(100):
            m = next(x for x in self.get("B", "/api/state")["media"] if x["id"] == self.video["id"])
            if m.get("ready"):
                break
            time.sleep(0.1)
        self.assertTrue(m["ready"] and m["proxy"] and not m["missing"])
        self.assertTrue(list((self.shared / "work").glob("*/part_000.mp4")))
        self.assertIn("ready", self.finish("B", self.on("B", "/api/export", {"id": p["id"], "quality": "draft"}))["file"] + "ready")     # B can make the video itself

        q = self.on("B", "/api/project.get", {"id": p["id"]})                    # B changes it, A gets that
        q["clips"][0]["dur"] = 3
        self.on("B", "/api/project.save", {"project": q})
        self.sync("B", "A")
        self.assertEqual(self.app.projects.get(p["id"])["clips"][0]["dur"], 3)
        self.assertEqual(self.app.projects.get(p["id"])["by"], "Mac")
        before = {f.name: f.stat().st_mtime_ns for f in (self.shared / "projects").iterdir()}
        self.sync("A", "B", "A")                                                 # nothing changed, so nothing is written
        self.assertEqual(before, {f.name: f.stat().st_mtime_ns for f in (self.shared / "projects").iterdir()})

        for w, dur in (("A", 1), ("B", 1.5)):                                    # both change it before Drive catches up
            q = self.on(w, "/api/project.get", {"id": p["id"]})
            q["clips"][0]["dur"] = dur
            self.on(w, "/api/project.save", {"project": q})
            time.sleep(0.05)
        self.sync("A", "B", "A", "B", "A")
        self.assertEqual(self.names("A"), self.names("B"))
        self.assertEqual(len(self.names("A")), 2)
        for w in "AB":
            durs = {self.on(w, "/api/project.get", {"id": r["id"]})["clips"][0]["dur"] for r in self.get(w, "/api/state")["projects"]}
            self.assertEqual(durs, {1, 1.5})

        self.on("A", "/api/project.remove", {"id": p["id"]})                      # deleted here, so also there
        self.sync("A", "B", "A")
        self.assertEqual((len(self.names("A")), len(self.names("B"))), (1, 1))
        self.assertNotIn("key", json.dumps([k for f in self.shared.rglob("*.json") for k in [f.read_text(encoding="utf-8")] if "api_key" in k]))

    def test_each_new_video_is_made_once(self):
        for i in range(3):
            util.run(["-i", self.video["path"], "-t", 4 + i, "-c", "copy", self.base / "1_Raw_Upload" / f"नयाँ {i}.mp4"])
        self.sync("A", "B", "A")
        jobs = [(w, self.on(w, "/api/x/watch/scan")) for w in "AB"]
        for w, j in jobs:
            self.finish(w, j)
        for w in "AB":                                                           # what one left for the other is done or claimed by now
            self.finish(w, self.on(w, "/api/x/watch/scan"))
        self.assertEqual(len(list((self.base / "2_Ready_to_Post").glob("*.mp4"))), 3)

    def test_drive_closed_makes_no_folder(self):
        gone = TMP / "not mounted" / "My Drive" / "Mayas Auto"
        self.post("/api/feature.settings", {"id": "watch", "values": {"folder": str(gone)}})
        j = wait(self.app.jobs.items[self.post("/api/x/share/now")["job"]])
        self.assertEqual(j.state, "failed")
        self.assertFalse(gone.parent.exists())


class Stuck(Base):
    def test_a_stuck_ffmpeg_is_started_again(self):
        real, calls = util.command, []

        def fake(args):
            calls.append(1)
            if len(calls) == 1:                                                   # halfway, still talking, but not moving any more
                return [sys.executable, "-u", "-c", "import time\nwhile True: print('out_time_us=500000', flush=True); time.sleep(0.1)"]
            return real(args)
        util.command, util.STALL = fake, 3
        try:
            util.run_progress(["-f", "lavfi", "-i", "testsrc2=duration=1", TMP / "again.mp4"], 1)
        finally:
            util.command, util.STALL = real, 90
        self.assertEqual(len(calls), 2)
        self.assertGreater(util.probe(TMP / "again.mp4")["dur"], 0.9)


class Parts(Base):
    def test_parts_play_fit_and_join(self):
        src, d = TMP / "long.mp4", TMP / "parts"
        util.run(["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=30", "-f", "lavfi", "-i", "sine=duration=30", "-c:v", "libx264", "-g", "15", "-pix_fmt", "yuv420p", "-c:a", "aac", src])
        limit = src.stat().st_size // 4
        rows = parts.split_video(src, d, limit=limit)
        self.assertGreater(len(rows), 3)
        self.assertTrue(all(r["size"] <= limit and util.probe(d / r["file"])["dur"] > 1 for r in rows))
        stamps = {r["file"]: (d / r["file"]).stat().st_mtime_ns for r in rows}
        parts.split_video(src, d, limit=limit)                                    # the same video again: no part is written again
        self.assertEqual(stamps, {r["file"]: (d / r["file"]).stat().st_mtime_ns for r in rows})
        parts.join_video(d, rows, TMP / "joined.mp4")
        self.assertAlmostEqual(util.probe(TMP / "joined.mp4")["dur"], util.probe(src)["dur"], delta=0.1)
        (d / rows[1]["file"]).write_bytes(b"half")
        with self.assertRaises(RuntimeError):
            parts.join_video(d, rows, TMP / "joined2.mp4")
        heavy = TMP / "heavy.mp4"                                                 # no places to cut
        util.run(["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=30", "-c:v", "libx264", "-g", "9999", "-sc_threshold", "0", "-pix_fmt", "yuv420p", heavy])
        self.assertTrue(all(r["size"] <= 900_000 for r in parts.split_video(heavy, d, "h", limit=900_000)))


class GoogleAccounts(Base):
    def test_choose_between_two_accounts(self):
        home = TMP / "home"
        cloud = home / "Library" / "CloudStorage"
        (cloud / "GoogleDrive-a.first@example.com" / "My Drive" / "Mayas Aesthetic Center").mkdir(parents=True)
        used = cloud / "GoogleDrive-second@example.com" / "My Drive" / "Mayas Aesthetic Center" / "Mayas Auto"
        (used / "1_Raw_Upload").mkdir(parents=True)
        old = {k: os.environ.get(k) for k in ("HOME", "USERPROFILE")}
        before = self.app.settings.section("feature.watch").get("folder", "")
        os.environ.update(HOME=str(home), USERPROFILE=str(home))
        try:
            self.app.settings.update("feature.watch", {"folder": ""})
            v = self.post("/api/x/watch/view")
            self.assertEqual(v["account"], "second@example.com")           # the folder that is already in use wins
            self.assertEqual([c["account"] for c in v["choices"]], ["second@example.com", "a.first@example.com"])
            self.post("/api/feature.settings", {"id": "watch", "values": {"folder": v["choices"][1]["path"]}})
            self.assertEqual(self.post("/api/x/watch/view")["account"], "a.first@example.com")
        finally:
            for k, x in old.items():
                os.environ.pop(k, None) if x is None else os.environ.__setitem__(k, x)
            self.app.settings.update("feature.watch", {"folder": before})


class ClaudeConnector(Base):
    """Talks to claude_connector.py exactly the way Claude Desktop does."""

    def setUp(self):
        vid = self.video["id"]
        self.p = self.app.projects.new("Touch-up भिडियो", "9:16", clips=[
            {"id": "a", "track": "video", "media": vid, "start": 0, "dur": 2, "in": 0, "fit": "blur"},
            {"id": "b", "track": "video", "media": vid, "start": 2, "dur": 2, "in": 2, "fit": "blur"},
            {"id": "t1", "track": "text", "text": "यो *ग्लो* फेसियल एकदमै राम्रो छ है सबैलाई", "start": 0.2, "dur": 0.7, "ypos": 93},
            {"id": "t2", "track": "text", "text": "दोस्रो", "start": 2.2, "dur": 1.5, "ypos": 50}])
        env = dict(os.environ)
        self.mcp = subprocess.Popen([sys.executable, str(ROOT / "claude_connector.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env, text=True, encoding="utf-8")
        self.n = 0
        r = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}})
        self.assertEqual(r["protocolVersion"], "2025-06-18")
        self.mcp.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')

    def tearDown(self):
        self.mcp.stdin.close()
        self.mcp.wait(20)
        self.mcp.stdout.close()

    def rpc(self, method, params=None):
        self.n += 1
        self.mcp.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}}) + "\n")
        self.mcp.stdin.flush()
        r = json.loads(self.mcp.stdout.readline())
        self.assertEqual(r["id"], self.n)
        return r["result"]

    def tool(self, name, error=False, **a):
        r = self.rpc("tools/call", {"name": name, "arguments": a})
        self.assertEqual(r["isError"], error, r["content"])
        return r["content"]

    def test_touch_up_from_start_to_finish(self):
        names = {t["name"] for t in self.rpc("tools/list")["tools"]}
        self.assertEqual(len(names), 8)
        self.assertEqual(self.rpc("prompts/get", {"name": "final_touch_up"})["messages"][0]["role"], "user")
        pid = self.p["id"]
        self.assertIn(pid, self.tool("list_projects")[0]["text"])
        found = self.tool("check_video", project=pid)[0]["text"]
        self.assertIn("too low", found)
        self.assertIn("words need about", found)
        pics = self.tool("look_at_video", project=pid, times=[0.5, 2.5])
        self.assertEqual([c["type"] for c in pics], ["text", "image"])
        self.assertTrue(pics[1]["data"].startswith("/9j/"))
        # one wrong change stops all of them
        bad = self.tool("change_video", True, project=pid, changes=[{"do": "set", "clip": "t1", "values": {"ypos": 60}}, {"do": "set", "clip": "t1", "values": {"media": "/etc/passwd"}}])
        self.assertIn("Nothing was changed", bad[0]["text"])
        self.assertEqual(self.app.projects.get(pid)["clips"][2]["ypos"], 93)
        self.tool("change_video", project=pid, changes=[{"do": "set", "clip": "a", "values": {"dur": 3, "look": "bright"}}, {"do": "set", "clip": "t1", "values": {"ypos": 66, "dur": 2.7}},
                                                         {"do": "add_frame", "frame": "close"}, {"do": "project", "values": {"post_text": "नमस्ते"}}])
        p = {c["id"]: c for c in self.app.projects.get(pid)["clips"]}
        self.assertEqual((p["b"]["start"], p["t2"]["start"]), (3, 3.2))              # the text followed its clip
        found = self.tool("check_video", project=pid)[0]["text"]
        self.assertNotIn("too low", found)
        self.assertNotIn("closing frame with", found)
        self.tool("undo_change", project=pid)
        self.assertEqual(self.app.projects.get(pid)["clips"][0]["dur"], 2)
        self.assertIn(".mp4", self.tool("make_video", project=pid)[0]["text"])

    def test_page_and_claude_do_not_overwrite_each_other(self):
        page = self.post("/api/project.get", {"id": self.p["id"]})
        self.tool("change_video", project=page["id"], changes=[{"do": "remove", "clip": "t2"}])
        self.assertIn(page["id"], json.loads(urllib.request.urlopen(self.url + "/api/jobs").read())["touched"])
        self.assertEqual(self.post("/api/project.save", {"project": page}), {"changed": True})
        self.assertEqual(len(self.app.projects.get(page["id"])["clips"]), 3)

    def test_person_can_switch_it_off(self):
        self.post("/api/feature.settings", {"id": "claude", "values": {"edit": False, "make": False}})
        try:
            self.assertIn("switched off", self.tool("change_video", True, project=self.p["id"], changes=[{"do": "remove", "clip": "t2"}])[0]["text"])
            self.assertIn("switched off", self.tool("make_video", True, project=self.p["id"])[0]["text"])
        finally:
            self.post("/api/feature.settings", {"id": "claude", "values": {"edit": True, "make": True}})

    def test_connect_button_keeps_other_connectors(self):
        home = TMP / "claude_home"
        old = {k: os.environ.get(k) for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA")}
        os.environ.update(HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / "Roaming"), LOCALAPPDATA=str(home / "Local"))
        try:
            home.mkdir()
            with self.assertRaises(urllib.error.HTTPError):                       # Claude Desktop is not installed
                self.post("/api/x/claude/connect")
            f = sys.modules["mediavideo_feature_claude"].config_files()[0]
            f.parent.mkdir(parents=True)
            f.write_text('{"mcpServers": {"other": {"command": "x"}}, "theme": "dark"}', encoding="utf-8")
            self.assertTrue(self.post("/api/x/claude/connect")["current"])
            cfg = json.loads(f.read_text(encoding="utf-8"))
            self.assertEqual((set(cfg["mcpServers"]), cfg["theme"]), ({"other", "mediavideo"}, "dark"))
            self.assertTrue(Path(cfg["mcpServers"]["mediavideo"]["args"][0]).exists())
            self.post("/api/x/claude/disconnect")
            self.assertEqual(set(json.loads(f.read_text(encoding="utf-8"))["mcpServers"]), {"other"})
            f.write_text("{broken", encoding="utf-8")
            with self.assertRaises(urllib.error.HTTPError):
                self.post("/api/x/claude/connect")
            self.assertEqual(f.read_text(encoding="utf-8"), "{broken")
        finally:
            for k, x in old.items():
                os.environ.pop(k, None) if x is None else os.environ.__setitem__(k, x)


class Web(Base):
    def test_page_and_ranges(self):
        with urllib.request.urlopen(self.url) as r:
            self.assertIn("default-src 'self'", r.headers["Content-Security-Policy"])
        req = urllib.request.Request(f"{self.url}/media/{self.video['id']}/proxy", headers={"Range": "bytes=10-19"})
        with urllib.request.urlopen(req) as r:
            self.assertEqual((r.status, len(r.read())), (206, 10))

    def test_other_sites_cannot_use_it(self):
        for token, headers in (("wrong", {}), (None, {"Host": "evil.example"})):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.post("/api/project.new", {}, token=token, headers=headers)
            self.assertEqual(e.exception.code, 403)

    def test_no_reading_outside(self):
        for path in ("/web/../run.py", "/cache/..%2f..%2fsettings.json", "/exports/..%2f..%2fsettings.json", "/features/voice/feature.py", "/web/..%5c..%5crun.py"):
            with self.assertRaises(urllib.error.HTTPError, msg=path):
                urllib.request.urlopen(self.url + path)

    def test_bad_project_names(self):
        for bad in ("../settings", "..\\settings", "p_1/../../x"):
            with self.assertRaises(urllib.error.HTTPError):
                self.post("/api/project.get", {"id": bad})

    def test_upload_and_remove(self):
        data = Path(self.video["path"]).read_bytes()
        m = self.post("/api/upload?name=%E0%A4%AE%E0%A5%87%E0%A4%B0%E0%A5%8B.mp4", raw=data)
        self.assertEqual((m["name"], m["kind"]), ("मेरो.mp4", "video"))
        end = time.time() + 60
        while not self.app.lib.get(m["id"]).get("ready") and time.time() < end:
            time.sleep(0.1)
        self.post("/api/media.remove", {"id": m["id"]})
        self.assertFalse(Path(m["path"]).exists())
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/api/upload?name=virus.exe", raw=b"MZ")


class Features(Base):
    def test_all_built_in_features_load(self):
        self.assertEqual(self.app.features.errors, {})
        self.assertGreaterEqual(set(self.app.features.active), {"autopromo", "brand", "links", "voice", "watch"})

    def test_new_feature_while_running(self):
        d = util.data_dir() / "features" / "hello"
        d.mkdir(parents=True)
        (d / "feature.json").write_text('{"name": "Hello", "version": "1"}', encoding="utf-8")
        code = 'def register(api):\n    api.route("say", lambda b: {"text": "%s"})\n'
        for word in ("one", "two"):                     # added, then changed, without a restart
            (d / "feature.py").write_text(code % word, encoding="utf-8")
            self.post("/api/feature.reload")
            self.assertEqual(self.post("/api/x/hello/say")["text"], word)
        self.post("/api/feature.toggle", {"id": "hello", "on": False})
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/api/x/hello/say")
        (d / "feature.py").write_text("this is not python", encoding="utf-8")
        self.post("/api/feature.toggle", {"id": "hello", "on": True})
        self.assertIn("hello", self.app.features.errors)          # a broken feature never stops the others
        self.assertIn("brand", self.app.features.active)
        shutil.rmtree(d)
        self.post("/api/feature.reload")

    def test_saved_key_is_never_sent_back(self):
        self.post("/api/feature.settings", {"id": "voice", "values": {"key": "sk_test_SECRET"}})
        with urllib.request.urlopen(self.url + "/api/state") as r:
            state = r.read().decode()
        self.assertNotIn("sk_test_SECRET", state)
        voice = next(f for f in json.loads(state)["features"] if f["id"] == "voice")
        self.assertTrue(voice["values"]["key_saved"])
        self.app.settings.update("feature.voice", {"key": ""})

    def test_links(self):
        mod = sys.modules["mediavideo_feature_links"]
        self.assertIn("id=1abcDEFghiJKL", mod.direct("https://drive.google.com/file/d/1abcDEFghiJKL/view?usp=sharing"))
        self.assertIn("dl=1", mod.direct("https://www.dropbox.com/s/x/a.mp4?dl=0"))
        for bad in ("file:///etc/passwd", "drive", "https://drive.google.com/drive/folders/1abcDEFghiJKL"):
            with self.assertRaises(ValueError):
                mod.direct(bad)
        for private in ("http://127.0.0.1/x.mp4", "http://192.168.1.1/x.mp4", "http://169.254.169.254/x"):
            with self.assertRaises(ValueError):
                mod.check_public(private)

    def test_every_feature_describes_itself(self):
        for d in (ROOT / "features").iterdir():
            meta = json.loads((d / "feature.json").read_text(encoding="utf-8"))
            self.assertTrue(meta["name"] and meta["version"] and meta["description"], d.name)
            for s in meta["settings"]:
                self.assertIn(s["type"], ("text", "secret", "number", "bool", "choice", "color"))


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class Updates(Base):
    def git(self, cwd, *a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "-C", str(cwd), *a], check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def test_update_from_repository(self):
        src, copy = TMP / "repo", TMP / "installed"
        (src / "mediavideo").mkdir(parents=True)
        (src / "features").mkdir()
        (src / "requirements.txt").write_text("")
        (src / "mediavideo" / "x.py").write_text("a = 1\n")
        self.git(TMP, "init", "-q", "-b", "main", str(src))
        self.git(src, "add", "-A")
        self.git(src, "commit", "-qm", "First")
        self.git(TMP, "clone", "-q", str(src), str(copy))
        old = updater.ROOT
        updater.ROOT = copy
        try:
            self.assertFalse(updater.status()["available"])
            (src / "features" / "new.txt").write_text("new")
            self.git(src, "add", "-A")
            self.git(src, "commit", "-qm", "New feature")
            self.assertEqual(updater.status()["changes"], ["New feature"])

            class J:
                def step(self, *a):
                    pass
            r = updater.apply(self.app, J())
            self.assertEqual((r["updated"], r["restart"]), (True, False))       # features: no restart
            (src / "mediavideo" / "x.py").write_text("a = 2\n")
            self.git(src, "commit", "-qam", "Engine")
            self.assertTrue(updater.apply(self.app, J())["restart"])             # engine: restarts itself
            self.assertFalse(updater.apply(self.app, J())["updated"])
        finally:
            updater.ROOT = old


class Internet(unittest.TestCase):
    def test_trusted_websites_are_known(self):
        import ssl
        self.assertGreater(len(ssl.create_default_context().get_ca_certs()), 20)


class Speech(unittest.TestCase):
    def test_umm_repeats_pauses_and_order(self):
        from mediavideo import speech
        t, words = 0.0, []
        for x in ["उम्म", 0.4, "नमस्ते,", "म", "माया", "हुँ।", 1.2, "धेरैलाई", "पिम्पल", "र", "दागको", "समस्या", "हुन्छ।", 0.9, "अँ", 0.3, "तर", "तर",
                  "धेरैलाई", "थाहा", "छैन", "थाहा", "छैन", 1.5, "किन", "आउँछ?", 1.0, "पहिले", "छाला", "हेर्ने,", "अनि", "मिल्दो", "ट्रिटमेन्ट", "गर्नुपर्छ।", 0.8,
                  "हामीसँग", "दस", "वर्षको", "अनुभव", "छ।", 0.8, "अनि", "छाला", "चम्किलो", "र", "ग्लो", "हुन्छ।", 1.0, "आजै", "मेसेज", "गर्नुहोस्।"]:
            if isinstance(x, float):
                t += x
                continue
            words.append({"text": x, "start": t, "end": t + 0.32, "type": "word"})
            t += 0.38
        kept = speech.clean_words(words)
        text = " ".join(w["text"] for w in kept)
        self.assertNotIn("उम्म", text)
        self.assertNotIn("तर तर", text)
        self.assertEqual(text.count("थाहा छैन"), 1)
        self.assertIn("हुँ", text)                                      # a real word, not a filler
        order = speech.arrange(speech.sentences(kept))
        self.assertEqual([speech.ROLES[r] for r, _ in order], ["Hook", "Problem", "Education", "Proof", "Benefit", "CTA"])
        self.assertTrue(order[0][1]["text"].endswith("?"))
        self.assertFalse(any("नमस्ते" in x["text"] for _, x in order))
        self.assertEqual(len(speech.segments(order[0][1]["words"])), 3)    # the pauses inside the hook are cut out
        self.assertEqual(speech.speech_parts(10, [(2.0, 3.0), (6.0, 7.5)]), [[0.0, 2.15], [2.85, 6.15], [7.35, 10]])


class Files(unittest.TestCase):
    def test_no_secrets_or_client_videos_in_the_repository(self):
        for f in ROOT.rglob("*"):
            if f.is_file() and not {".venv", ".git", "__pycache__"} & set(f.relative_to(ROOT).parts):
                self.assertNotIn(f.suffix.lower(), (".mp4", ".mov", ".mkv"), f.name)
                if f.suffix in (".py", ".js", ".json", ".md", ".yml") and f.name != Path(__file__).name:
                    self.assertIsNone(re.search(r"sk_[0-9a-f]{32,}|xi-api-key['\"]?\s*[:=]\s*['\"][0-9a-f]{20,}", f.read_text(encoding="utf-8")), f.name)


def tearDownModule():
    if hasattr(Base, "app"):
        Base.app.stop()
        Base.thread.join(10)
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
