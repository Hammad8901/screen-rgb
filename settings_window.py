"""Screen RGB settings as a native Windows window (Microsoft WebView2 via pywebview).

Opened from the tray icon, the desktop icon or the Start menu. It is its own small
process: closing it frees its memory while the lights keep running in the
background app (which then shows a "still running" notification).
"""
import ctypes
import json
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

TITLE = "Screen RGB settings"
ROOT = Path(__file__).resolve().parent
ICON = ROOT / "screen_rgb.ico"
u32 = ctypes.windll.user32


def port():
    try:
        return int(json.loads((ROOT / "config.json").read_text(encoding="utf-8-sig")).get("ui_port", 6750))
    except Exception:
        return 6750


def app_running(url):
    try:
        urllib.request.urlopen(url, timeout=2).read(1)
        return True
    except Exception:
        return False


def focus_existing():
    """If the settings window is already open, bring it to the front instead of opening another."""
    hwnd = u32.FindWindowW(None, TITLE)
    if hwnd:
        u32.ShowWindow(hwnd, 9)  # SW_RESTORE
        u32.SetForegroundWindow(hwnd)
        return True
    return False


def set_window_icon():
    """WebView2 windows get Python's icon by default; give it ours (title bar + taskbar)."""
    for _ in range(50):
        hwnd = u32.FindWindowW(None, TITLE)
        if hwnd:
            break
        time.sleep(0.1)
    else:
        return
    u32.LoadImageW.restype = ctypes.c_void_p
    u32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    for size, which in ((16, 0), (32, 1)):  # ICON_SMALL, ICON_BIG
        h = u32.LoadImageW(None, str(ICON), 1, size, size, 0x10)  # IMAGE_ICON, LR_LOADFROMFILE
        if h:
            u32.SendMessageW(hwnd, 0x80, which, h)  # WM_SETICON


def notify_closed(url):
    """Tell the background app the window closed, so it can say it's still running."""
    try:
        page = urllib.request.urlopen(url, timeout=2).read().decode()
        token = page.split('const TOKEN = "', 1)[1].split('"', 1)[0]
        req = urllib.request.Request(url + "api/action", json.dumps({"action": "settings_closed"}).encode(),
                                     {"Content-Type": "application/json", "X-Token": token})
        urllib.request.urlopen(req, timeout=2).read()
    except Exception:
        pass


def main():
    # own taskbar identity, so Windows shows our icon instead of Python's
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ScreenRGB.Settings")
    if focus_existing():
        return
    url = f"http://127.0.0.1:{port()}/"
    if not app_running(url):  # start the background app (its login task) and wait for it
        subprocess.run(["schtasks", "/run", "/tn", "Screen RGB"], capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        for _ in range(40):
            time.sleep(1)
            if app_running(url):
                break
        else:
            u32.MessageBoxW(None, "Screen RGB couldn't start.\n\nCheck screen_rgb.log in its folder.",
                            "Screen RGB", 0x10)
            return
    import webview
    win = webview.create_window(TITLE, url, width=1240, height=920, min_size=(760, 600),
                                background_color="#0b0d12", text_select=False)
    win.events.shown += lambda: threading.Thread(target=set_window_icon, daemon=True).start()
    win.events.closed += lambda: notify_closed(url)
    webview.start(gui="edgechromium", private_mode=True)


if __name__ == "__main__":
    sys.exit(main())
