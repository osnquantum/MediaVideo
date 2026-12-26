#!/usr/bin/env python3
"""Starts MediaVideo. The first time it also installs the few parts it needs, inside this folder.

Works on Windows, macOS and Linux with Python 3.9 or newer.   python run.py [--no-browser] [--port 8765]
"""
import hashlib
import os
import subprocess
import sys
import venv
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV = HERE / ".venv"
RESTART = 42


def env_python():
    return ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def prepare():
    need = hashlib.sha256((HERE / "requirements.txt").read_bytes()).hexdigest() + f"|{sys.version_info[0]}.{sys.version_info[1]}|{HERE}"
    mark = ENV / "ready.txt"
    if env_python().exists() and mark.exists() and mark.read_text(encoding="utf-8") == need:
        return
    print("Getting MediaVideo ready. This happens once and takes about a minute...", flush=True)
    venv.EnvBuilder(with_pip=True, clear=ENV.exists()).create(ENV)
    r = subprocess.call([str(env_python()), "-m", "pip", "install", "-q", "--disable-pip-version-check", "--prefer-binary", "-r", str(HERE / "requirements.txt")])
    if r:
        sys.exit("The parts could not be installed. Check the internet connection and start MediaVideo again.")
    mark.write_text(need, encoding="utf-8")


def main():
    if sys.version_info < (3, 9):
        sys.exit("MediaVideo needs Python 3.9 or newer. Get it from https://www.python.org/downloads/")
    prepare()
    args = sys.argv[1:]
    while True:
        try:
            code = subprocess.call([str(env_python()), "-m", "mediavideo", *args], cwd=str(HERE))
        except KeyboardInterrupt:
            return 0
        if code != RESTART:
            return code
        print("Starting the new version...", flush=True)
        prepare()
        if "--no-browser" not in args:      # the open page continues by itself after an update
            args.append("--no-browser")


if __name__ == "__main__":
    sys.exit(main())
