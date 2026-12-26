import json, os, re, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
T = Path(tempfile.mkdtemp()); os.environ["MEDIAVIDEO_DATA"] = str(T / "data")
from mediavideo import render, server, util, jobs
kind = sys.argv[1]
src = Path(render.__file__).read_text(encoding="utf-8")
def swap(a, b):
    global src
    assert src.count(a) == 1, a
    src = src.replace(a, b)
if kind in ("finite",):
    swap("normalize=0,apad,atrim=0:{total:.3f}[", "normalize=0,apad=whole_dur={total:.3f},atrim=0:{total:.3f}[")
if kind == "silent":
    swap('f"volume={vol', 'f"volume={vol')
    swap('any_sound = bool(', 'fc[:] = [x for x in fc if not re.search(r"\\[(s\\d+|speech|music|sp1|sp2|md|mix)\\]", x)]; groups = {"speech": [], "music": []}; fc.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{total:.3f}[mix]")\n    any_sound = bool(')
render.re = re
exec(compile(src, render.__file__, "exec"), render.__dict__)
app = server.App()
v = T / "raw.mp4"
util.run(["-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=7", "-f", "lavfi", "-i", "sine=frequency=330:duration=7", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", v])
m = app.add_media(v, prepare=False); app.lib.prepare(m["id"]); app.settings.update("feature.autopromo", {"voice": False})
j = jobs.Job("x", "t", "t", None)
p = app.projects.get(app.features.active["autopromo"].services["autopromo.build"]([m["id"]], j)["project"])
print(util.ffmpeg(), "cores", os.cpu_count(), flush=True)
bad = good = 0; end = time.time() + 11 * 60; n = 0; times = []
while time.time() < end and n < 60:
    n += 1; j = jobs.Job("x", "t", "t", None); t = time.time(); res = []
    th = threading.Thread(target=lambda: res.append(_try()), daemon=True)
    def _try():
        try: render.render(p, app.lib, T / f"o{n}.mp4", j, "normal"); return "ok"
        except BaseException as e: return repr(e)[:200]
    th.start(); marks = []
    while th.is_alive() and time.time() - t < 75:
        time.sleep(1); marks.append(round(j.progress, 3))
    if th.is_alive():
        bad += 1; print("STUCK in round", n, "progress each 10 s", marks[::10], marks[-3:], flush=True); j.cancel(); th.join(20)
    else:
        good += 1; times.append(round(time.time() - t, 1)); res[0] == "ok" or print("round", n, res)
print(f"RESULT {kind}: {good} good, {bad} stuck, {sum(times)/max(1,len(times)):.1f} s each", flush=True)
