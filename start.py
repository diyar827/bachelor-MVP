"""Start prototypen med én kommando:

    python3 start.py

Første gang opretter scriptet et virtuelt miljø (.venv) og installerer pakkerne.
Derefter startes serveren, og dashboardet åbnes i browseren.
Stop serveren med Ctrl+C.
"""

import hashlib
import os
import subprocess
import sys
import threading
import time
import venv
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
REQUIREMENTS = ROOT / "requirements.txt"
MARKER = VENV / ".requirements-hash"
URL = "http://127.0.0.1:8000"


def venv_python() -> Path:
    if os.name == "nt":
        return VENV / "Scripts" / "python.exe"
    return VENV / "bin" / "python"


def ensure_environment() -> None:
    if not venv_python().exists():
        print("Opretter virtuelt miljø (.venv) …")
        venv.create(VENV, with_pip=True)

    wanted = hashlib.md5(REQUIREMENTS.read_bytes()).hexdigest()
    if MARKER.exists() and MARKER.read_text() == wanted:
        return
    print("Installerer pakker (kun første gang, tager et minuts tid) …")
    subprocess.check_call([str(venv_python()), "-m", "pip", "install", "-q", "--upgrade", "pip"])
    subprocess.check_call([str(venv_python()), "-m", "pip", "install", "-q", "-r", str(REQUIREMENTS)])
    MARKER.write_text(wanted)


def ensure_env_file() -> None:
    """Lav .env ud fra .env.example første gang, så mail-opsætningen kan udfyldes."""
    env, example = ROOT / ".env", ROOT / ".env.example"
    if not env.exists() and example.exists():
        env.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
        print("Oprettede filen .env – udfyld den, hvis alarmer skal sendes på mail.")


def open_browser_later() -> None:
    time.sleep(2.5)
    webbrowser.open(URL)


def main() -> None:
    if sys.version_info < (3, 9):
        sys.exit("Python 3.9 eller nyere kræves.")
    ensure_environment()
    ensure_env_file()
    print(f"\nDashboard:  {URL}\nAPI-docs:   {URL}/docs\nStop:       Ctrl+C\n")
    threading.Thread(target=open_browser_later, daemon=True).start()
    try:
        subprocess.call(
            [str(venv_python()), "-m", "uvicorn", "app.main:app", "--port", "8000", "--no-access-log"],
            cwd=ROOT,
        )
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
