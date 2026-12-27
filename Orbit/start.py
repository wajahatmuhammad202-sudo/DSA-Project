"""First-run installer and local launcher. Run with Python 3.10 or newer."""

import os
import subprocess
import sys
import venv
from pathlib import Path


def main() -> None:
    if sys.version_info < (3, 10):  # noqa: UP036 - users may launch from older Pythons
        raise SystemExit("Orbit requires Python 3.10+.")
    root = Path(__file__).resolve().parent
    os.chdir(root)
    env = root / ".venv"
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        print("Creating a virtual environment…", flush=True)
        venv.create(env, with_pip=True)
    requirements = (root / "requirements.txt").read_bytes()
    stamp = env / ".orbit-requirements"
    if not stamp.exists() or stamp.read_bytes() != requirements:
        subprocess.run(
            [str(python), "-m", "pip", "install", "-r", "requirements.txt"], check=True
        )
        stamp.write_bytes(requirements)
    port = str(int(os.environ.get("ORBIT_PORT", "8000")))
    print(f"Open http://127.0.0.1:{port} in your browser. Press Ctrl+C to stop.", flush=True)
    os.execv(
        str(python),
        [
            str(python),
            "-m",
            "uvicorn",
            "main:app",
            "--host",
            "127.0.0.1",
            "--port",
            port,
            "--workers",
            "1",
            "--no-access-log",
            "--ws-max-size",
            "32768",
        ],
    )


if __name__ == "__main__":
    main()
