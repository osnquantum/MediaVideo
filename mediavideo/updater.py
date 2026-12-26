"""One-click updates from the GitHub repository this copy came from. Your projects and settings are never touched."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

from . import __version__
from .util import NOWIN, ROOT

RESTART = 42          # run.py starts MediaVideo again when it ends with this code


def git(*args, timeout=90):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    r = subprocess.run(["git", "-C", str(ROOT), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                       errors="replace", timeout=timeout, creationflags=NOWIN, env=env)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[-400:] or "git failed")
    return r.stdout.strip()


def status(fetch=True):
    info = {"version": __version__, "can_update": False, "available": False, "changes": [], "note": ""}
    if not (ROOT / ".git").exists():
        info["note"] = "This copy was downloaded as a ZIP, so it cannot update itself. Install it once with Git (see INSTALL.md) to get the Update button."
        return info
    if not shutil.which("git"):
        info["note"] = "Git is not installed on this computer. Install it from git-scm.com to use updates."
        return info
    try:
        if "origin" not in git("remote").split():
            info["note"] = "This copy is not linked to GitHub, so it cannot look for updates."
            return info
        info["branch"] = git("rev-parse", "--abbrev-ref", "HEAD")
        info["commit"] = git("rev-parse", "--short", "HEAD")
        info["remote"] = git("remote", "get-url", "origin").split("@")[-1]
        if fetch:
            git("fetch", "--quiet", "origin", info["branch"])
        ref = f"origin/{info['branch']}"
        log = git("log", "--format=%s", f"HEAD..{ref}")
        info["changes"] = [x for x in log.splitlines() if x][:30]
        info["available"] = bool(info["changes"])
        info["can_update"] = True
    except Exception as e:
        info["note"] = f"Could not check for updates: {str(e)[:260]}"
    return info


def apply(app, job):
    """Get the new version. Features reload at once; if the program itself changed, it restarts by itself."""
    job.step("Checking", 0.1)
    st = status()
    if not st["can_update"]:
        raise RuntimeError(st["note"])
    if not st["available"]:
        return {"updated": False, "restart": False}
    if git("status", "--porcelain", "--untracked-files=no"):
        raise RuntimeError("Program files were changed on this computer, so the update was not installed. "
                           "Put your own features in your MediaVideo data folder instead.")
    before = git("rev-parse", "HEAD")
    job.step("Downloading the new version", 0.3)
    git("merge", "--ff-only", f"origin/{st['branch']}")
    changed = git("diff", "--name-only", before, "HEAD").splitlines()
    try:
        if "requirements.txt" in changed:
            job.step("Installing new parts", 0.6)
            r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", str(ROOT / "requirements.txt")],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, creationflags=NOWIN)
            if r.returncode:
                raise RuntimeError("New parts could not be installed: " + r.stdout[-300:])
    except Exception:
        git("reset", "--hard", before)          # tracked files were clean before, so this only undoes the update
        raise
    core = any(f.startswith("mediavideo/") or f in ("run.py", "requirements.txt") for f in changed)
    if not core:
        app.features.load_all()
        app.lib._builtin()
    return {"updated": True, "restart": core, "changes": st["changes"]}
