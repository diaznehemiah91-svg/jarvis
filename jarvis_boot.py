"""
LA CENTRAL SRT launcher.

Starts the web server, waits until it answers, then opens the command center in
its own Chrome window. start_jarvis.bat runs this at Windows startup. The file
names keep the old "jarvis" so existing startup shortcuts go on working.

Usage:
    python jarvis_boot.py
"""
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

HOST = "127.0.0.1"
PORT = 8765
URL = f"http://localhost:{PORT}/command/"          # health check / base
BOOT_URL = f"{URL}#central"


def find_chrome() -> str | None:
    """Locate the Chrome executable across common Windows/macOS/Linux paths."""
    candidates = [
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium-browser",
        "/usr/bin/chromium",
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return None


def start_server() -> None:
    """Run the Flask web backend (blocks)."""
    # Import here so the module loads in this process/thread
    from demo_server import app, start_engine
    start_engine()
    app.run(host=HOST, port=PORT, debug=False, use_reloader=False, threaded=True)


def wait_for_server(timeout: float = 25.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            urllib.request.urlopen(URL, timeout=1.5)
            return True
        except Exception:
            time.sleep(0.4)
    return False


def open_app_window() -> None:
    chrome = find_chrome()
    if chrome:
        # --app mode = chromeless application window (premium kiosk feel)
        subprocess.Popen([
            chrome,
            f"--app={BOOT_URL}",
            "--start-maximized",
            "--new-window",
            f"--user-data-dir={os.path.join(os.path.expanduser('~'), '.jarvis-chrome')}",
        ])
    else:
        print("[central] Chrome not found, opening your default browser.")
        webbrowser.open(BOOT_URL)


def main() -> None:
    print("=" * 52)
    print("  LA CENTRAL SRT is starting")
    print("=" * 52)

    server_thread = threading.Thread(target=start_server, daemon=True)
    server_thread.start()

    print(f"[central] starting the server on {URL}")
    if wait_for_server():
        print(f"[central] ready at {BOOT_URL}")
    else:
        print("[central] the server is slow to answer; opening the window anyway")
    open_app_window()

    # Keep the process (and server) alive while the dashboard is open.
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("\n[central] stopped.")


if __name__ == "__main__":
    main()
