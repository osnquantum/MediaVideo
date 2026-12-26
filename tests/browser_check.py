"""Uses the editor like a person, in a real browser:  python tests/browser_check.py webkit|chromium [path to browser]"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp())
os.environ["MEDIAVIDEO_DATA"] = str(TMP / "data")
from mediavideo.util import run  # noqa: E402

run(["-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=30:duration=5", "-f", "lavfi", "-i", "sine=frequency=330:duration=5",
     "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", TMP / "clip.mp4"])
srv = subprocess.Popen([sys.executable, "-m", "mediavideo", "--no-browser", "--port", "8797"], cwd=ROOT)
errors = []


def until(pg, js, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        if pg.evaluate(js):
            return
        time.sleep(0.2)
    raise SystemExit(f"Waited too long for: {js}\n{errors}")


try:
    with sync_playwright() as p:
        exe = {"executable_path": sys.argv[2]} if len(sys.argv) > 2 else {}
        b = getattr(p, sys.argv[1]).launch(**exe)
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        for _ in range(60):
            try:
                pg.goto("http://127.0.0.1:8797")
                break
            except Exception:
                time.sleep(1)
        pg.click("text=9:16 Reels")
        with pg.expect_file_chooser() as fc:
            pg.click("text=Add files")
        fc.value.set_files(str(TMP / "clip.mp4"))
        until(pg, "mediavideo.state.media.some(m=>m.name==='clip.mp4'&&m.ready)")
        time.sleep(1)
        for _ in range(2):
            pg.click('.side .tile[title="clip.mp4"]')
        pg.click('nav.rail button:has-text("Text")')
        pg.click("text=Big headline")
        pg.click('nav.rail button:has-text("Brand")')
        pg.click("text=Add closing frame")
        until(pg, "mediavideo.project.clips.length===4")
        for kind in pg.evaluate("Object.keys(mediavideo.state.transitions)"):
            pg.evaluate("k=>{const c=mediavideo.project.clips.filter(c=>c.track==='video').sort((a,b)=>a.start-b.start)[1];c.trans={type:k,dur:.6};mediavideo.preview.seek(c.start+.3)}", kind)
            time.sleep(0.1)
        pg.evaluate("mediavideo.preview.seek(1)")
        pg.evaluate("mediavideo.preview.play()")
        time.sleep(2.5)
        info = pg.evaluate("({t:mediavideo.preview.t,v:[...mediavideo.preview.els.values()].filter(e=>e.v&&e.v.tagName==='VIDEO').map(e=>[e.v.currentTime,e.v.readyState,e.v.videoWidth,e.v.error&&e.v.error.message])})")
        pg.evaluate("mediavideo.preview.pause()")
        print("playing:", info)
        assert info["t"] > 2 and any(v[1] >= 2 and v[2] > 0 and v[0] > 1 for v in info["v"]), info
        n = pg.evaluate("mediavideo.project.clips.length")
        pg.evaluate("mediavideo.preview.seek(2)")
        pg.click('.tools button:has-text("Split")')
        assert pg.evaluate("mediavideo.project.clips.length") == n + 1
        pg.keyboard.press("Meta+z")
        assert pg.evaluate("mediavideo.project.clips.length") == n
        pg.click("text=Make video")
        pg.select_option("dialog select", "draft")
        pg.click("dialog footer button.main")
        pg.wait_for_selector("dialog video", timeout=120000)
        b.close()
    assert not errors, errors
    print("Browser check passed:", sys.argv[1])
finally:
    srv.kill()
