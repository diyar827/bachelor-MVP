"""Start prototypen med én kommando:

    python3 start.py

Første gang opretter scriptet et virtuelt miljø (.venv) og installerer pakkerne.
Derefter startes serveren, og dashboardet åbnes i browseren.
Stop serveren med Ctrl+C.
"""

import hashlib
import os
import secrets
# subprocess kører kun faste kommandoer (pip, uvicorn) uden brugerinput
import subprocess  # nosec B404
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

    wanted = hashlib.md5(REQUIREMENTS.read_bytes(), usedforsecurity=False).hexdigest()
    if MARKER.exists() and MARKER.read_text() == wanted:
        return
    print("Installerer pakker (kun første gang, tager et minuts tid) …")
    subprocess.check_call([str(venv_python()), "-m", "pip", "install", "-q", "--upgrade", "pip"])  # nosec B603
    subprocess.check_call([str(venv_python()), "-m", "pip", "install", "-q", "-r", str(REQUIREMENTS)])  # nosec B603
    MARKER.write_text(wanted)


def ensure_env_file() -> None:
    """Lav .env ud fra .env.example første gang, så mail-opsætningen kan udfyldes."""
    env, example = ROOT / ".env", ROOT / ".env.example"
    if not env.exists() and example.exists():
        env.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
        print("Oprettede filen .env – udfyld den, hvis alarmer skal sendes på mail.")
    ensure_api_key(env)


def ensure_api_key(env: Path) -> None:
    """Giv API'et en tilfældig nøgle i .env, hvis der ikke er én (beskytter ændrende kald).

    Dashboardet får nøglen automatisk, når det åbnes på denne maskine, så der skal
    ikke gøres noget ekstra.
    """
    lines = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
    if any(line.startswith("API_KEY=") and line.split("=", 1)[1].strip() for line in lines):
        return
    lines = [line for line in lines if not line.startswith("API_KEY=")]
    lines += ["", "# API-nøgle til de endpoints, der ændrer noget (lavet automatisk af start.py)",
              f"API_KEY={secrets.token_urlsafe(32)}"]
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Lavede en API-nøgle i .env (API_KEY). Dashboardet bruger den automatisk.")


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
        subprocess.call(  # nosec B603
            [str(venv_python()), "-m", "uvicorn", "app.main:app", "--port", "8000", "--no-access-log"],
            cwd=ROOT,
        )
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
