"""Set up and start the Bengaluru Jatre watcher on this computer."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import venv

FOLDER = Path(__file__).resolve().parent
ENVIRONMENT = FOLDER / ".venv"
PLAYWRIGHT_VERSION = "1.62.0"


def main():
    if sys.version_info < (3, 10):
        raise SystemExit("Install Python 3.10 or newer from https://www.python.org/downloads/ and try again.")
    python = ENVIRONMENT / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        print("Setting up the watcher. The first run can take a few minutes.", flush=True)
        venv.EnvBuilder(with_pip=True).create(ENVIRONMENT)

    installed = subprocess.run(
        [str(python), "-c", "from importlib.metadata import version; print(version('playwright'))"],
        capture_output=True, text=True, check=False,
    )
    if installed.returncode or installed.stdout.strip() != PLAYWRIGHT_VERSION:
        subprocess.run([str(python), "-m", "pip", "install",
                        f"playwright=={PLAYWRIGHT_VERSION}"], check=True)

    if not (shutil.which("chromium") or shutil.which("google-chrome")):
        browser_exists = subprocess.run(
            [str(python), "-c",
             "from pathlib import Path; from playwright.sync_api import sync_playwright\n"
             "with sync_playwright() as p:\n"
             "    raise SystemExit(not Path(p.chromium.executable_path).is_file())"],
            check=False,
        )
        if browser_exists.returncode:
            subprocess.run([str(python), "-m", "playwright", "install", "chromium"], check=True)

    command = [str(python), str(FOLDER / "run_watcher.py")]
    if sys.platform == "darwin":
        command = ["/usr/bin/caffeinate", "-i", *command]
    if os.name == "nt":
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.SetThreadExecutionState(0x80000001)
        try:
            return subprocess.call(command)
        finally:
            kernel.SetThreadExecutionState(0x80000000)
    return subprocess.call(command)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(0)
    except (OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Could not start the watcher. {error}") from error
