#!/usr/bin/env python3
"""Set up whatever is missing, then start the app.

    python run.py                 # http://127.0.0.1:8000
    python run.py --port 9000 --no-browser
"""

import argparse
import hashlib
import os
import subprocess
import sys
import threading
import venv
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def ensure_dependencies() -> None:
    requirements = ROOT / "requirements.txt"
    wanted = hashlib.sha256(requirements.read_bytes()).hexdigest()
    stamp = VENV / "requirements.sha256"
    if PYTHON.exists() and stamp.exists() and stamp.read_text() == wanted:
        return
    if not PYTHON.exists():
        print("Creating a virtual environment...")
        venv.create(VENV, with_pip=True)
    print("Installing Python packages...")
    subprocess.check_call([str(PYTHON), "-m", "pip", "install", "-q", "-r", str(requirements)])
    stamp.write_text(wanted)


def ensure_engine() -> None:
    sys.path.insert(0, str(ROOT))
    from chess_coach.config import load_config

    if not load_config().engines:
        subprocess.check_call([sys.executable, str(ROOT / "scripts" / "get_stockfish.py")])


def main() -> None:
    if sys.version_info < (3, 11):
        sys.exit("Python 3.11 or newer is required.")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    ensure_dependencies()
    ensure_engine()

    url = f"http://127.0.0.1:{args.port}"
    print(f"Chess Coach: {url}  (Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(1.5, webbrowser.open, [url]).start()
    try:
        subprocess.call(
            [str(PYTHON), "-m", "uvicorn", "chess_coach.app:app",
             "--host", args.host, "--port", str(args.port), "--log-level", "warning"],
            cwd=ROOT,
        )
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
