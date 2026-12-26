#!/bin/bash
cd "$(dirname "$0")" || exit 1
for P in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /Library/Frameworks/Python.framework/Versions/Current/bin/python3; do
  # /usr/bin/python3 only works after Apple's command line tools are installed
  if command -v "$P" >/dev/null 2>&1; then
    if [ "$(command -v "$P")" = "/usr/bin/python3" ] && ! xcode-select -p >/dev/null 2>&1; then continue; fi
    if "$P" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then exec "$P" run.py "$@"; fi
  fi
done
echo "MediaVideo needs Python 3.9 or newer."
echo "Install it from https://www.python.org/downloads/ and open this file again."
open "https://www.python.org/downloads/" 2>/dev/null
read -r -p "Press Enter to close."
