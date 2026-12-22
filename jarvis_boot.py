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
import urllib.error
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


def tell(message: str) -> None:
    """Say it where it will be seen. start_jarvis.bat runs without a console."""
    print(f"[central] {message}")
    if os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, "LA CENTRAL SRT", 0x40)


def who_answers() -> str:
    """'ours' when the app is already running, 'other' for anything else on the port, '' for nothing."""
    ask = urllib.request.Request(f"http://localhost:{PORT}/api/getMarketClock", data=b"[]", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(ask, timeout=3) as reply:
            return "ours" if b"next_session" in reply.read() else "other"
    except urllib.error.HTTPError:
        return "other"
    except (OSError, ValueError):
        return ""


_problem = [""]


def start_server() -> None:
    """Run the web server. Returns only when it could not start."""
    try:
        from demo_server import app, start_engine
        start_engine()
        app.run(host=HOST, port=PORT, debug=False, use_reloader=False, threaded=True)
    except ImportError as e:
        _problem[0] = f"The Python package '{e.name}' is missing. Open a terminal and run:  pip install flask requests"
    except (Exception, SystemExit) as e:
        _problem[0] = f"The server could not start ({type(e).__name__}: {e})."


def wait_for_server(timeout: float = 25.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline and not _problem[0]:
        if who_answers() == "ours":
            return True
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
    there = who_answers()
    if there == "ours":
        print("[central] already running, opening the window")
        open_app_window()
        return
    if there:
        tell(f"Another program is using port {PORT}, most likely an older copy of this app that is still running. "
             "Restart the computer, or end pythonw.exe in Task Manager. Then start LA CENTRAL SRT again.")
        return

    print(f"[central] LA CENTRAL SRT is starting on {URL}")
    threading.Thread(target=start_server, daemon=True).start()
    if wait_for_server():
        print(f"[central] ready at {BOOT_URL}")
    elif _problem[0]:
        tell(_problem[0])
        return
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
