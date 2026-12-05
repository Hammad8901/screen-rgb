"""Screen RGB - your RGB lights follow your screen (or run effects), via OpenRGB.

Modes
  screen    every LED samples its own part of the screen (ambilight)
  static    one colour            breathing  one colour, slowly pulsing
  rainbow   hues around each fan  wave       two colours flowing along each zone
  cycle     all LEDs fade through the colour wheel
  off       lights off

Zones map the screen in one of four ways:
  ring     fans: LED k shows the screen in its direction from the centre
  bands    vertical strips / RAM: top LED = top of the screen
  columns  horizontal strips: left LED = left of the screen
  whole    one colour for the whole zone

Runs in the tray; a settings page (webui.py) is served on 127.0.0.1 only.
Starts OpenRGB (the portable copy in ./OpenRGB, or an installed one) as a hidden
SDK server if needed, and steps aside while an OpenRGB window is open.
"""
import ctypes
import json
import logging
import subprocess
import sys
import threading
import time
import webbrowser
from ctypes import wintypes
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
import pystray
from openrgb import OpenRGBClient
from openrgb.utils import RGBColor

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
MODES = ["screen", "static", "breathing", "rainbow", "wave", "cycle", "off"]
MAPPINGS = ["ring", "bands", "columns", "whole"]
REGIONS = ["full", "center", "left", "right", "top", "bottom"]

DEFAULTS = {
    "mode": "screen",
    "color": "#ff2a6d",     # static / breathing / wave colour
    "color2": "#05d9e8",    # second wave colour
    "speed": 1.0,           # effect speed, 0.1 .. 5
    "fps": 20,              # updates per second for fans/strips
    "ram_fps": 10,          # RAM is slow (SMBus); flooding it makes it ignore updates
    "smoothing": 0.35,      # screen mode: 0..1, higher = reacts faster
    "saturation_boost": 1.4,
    "min_brightness": 0.0,  # floor so lights never go fully dark (screen mode)
    "brightness": 1.0,
    "include_ram": True,
    "expected_ram": 0,      # RGB RAM sticks you have (0 = don't check); fewer found -> re-detect
    "ram_width": 0.4,       # width of the "center" region, as a share of the screen
    "dark_off": 0.8,        # screen mode: lights off when this share of the screen is black
    "dark_level": 0.08,
    "night_enabled": True,
    "night_brightness": 0.5,
    "night_start": "17:00",
    "night_end": "07:00",
    "handover": True,       # pause while an OpenRGB window is open
    "ui_port": 6750,
    "openrgb_path": "",
    # per-zone settings, keyed by OpenRGB zone name (edit them on the settings page)
    "zones": {
        "D_LED1": {"mapping": "ring", "size": 48, "leds_per_fan": 12},
        "D_LED2": {"mapping": "ring", "size": 48, "leds_per_fan": 12},
    },
}
ZONE_DEFAULTS = {"enabled": True, "mapping": "", "size": 0, "leds_per_fan": 12, "offset": 0,
                 "reverse": False, "region": "full", "brightness": 1.0}

logging.basicConfig(filename=ROOT / "screen_rgb.log", level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("screen_rgb")
_cfg_lock = threading.Lock()


# ---------------------------------------------------------------- config
def load_config():
    cfg = json.loads(json.dumps(DEFAULTS))
    user = {}
    if CONFIG_PATH.exists():
        try:  # utf-8-sig: Notepad/PowerShell may add a BOM
            user = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
        except Exception as e:
            log.warning("bad config.json, using defaults (file left untouched): %s", e)
            return cfg
    legacy = user.pop("argb_headers", None) or {}   # settings from older versions
    for name, opts in legacy.items():
        user.setdefault("zones", {}).setdefault(name, {}).update({"mapping": "ring", **opts})
    for k, v in user.items():
        if k == "zones" and isinstance(v, dict):
            for name, opts in v.items():
                cfg["zones"].setdefault(name, {}).update(opts)
        else:
            cfg[k] = v
    if user != cfg or legacy:
        save_config(cfg)
    return cfg


def save_config(cfg):
    with _cfg_lock:
        tmp = CONFIG_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        tmp.replace(CONFIG_PATH)


def zone_settings(cfg, name, n_leds, ram):
    """Effective settings of one zone: defaults <- automatic choice <- saved settings."""
    z = dict(ZONE_DEFAULTS)
    z["mapping"] = "bands" if ram else ("whole" if n_leds <= 1 else "columns")
    if ram:
        z["region"] = "center"
    saved = cfg.get("zones", {}).get(name, {})
    z.update({k: v for k, v in saved.items() if v != ""})
    return z


def hex_rgb(s):
    s = str(s).lstrip("#")
    try:
        return np.array([int(s[i:i + 2], 16) for i in (0, 2, 4)], float) / 255.0
    except ValueError:
        return np.ones(3)


# ---------------------------------------------------------------- capture
class Capture:
    """dxcam (DXGI) with mss fallback. Returns a small RGB frame (about 120x68).

    BGRA is dxcam's native format; asking for RGB makes it colour-convert the
    whole 4K frame every grab (~1 CPU core). BGRA + copy=False only touches the
    sample we keep. `new` says whether the last grab saw a changed screen."""

    STEP = 32

    def __init__(self):
        self.cam = None
        self.sct = None
        try:
            import dxcam
            self.cam = dxcam.create(output_color="BGRA")
            log.info("capture: dxcam")
        except Exception as e:
            log.warning("dxcam unavailable (%s), using mss", e)
            self._use_mss()
        self.last = None
        self.new = False

    def _use_mss(self):
        import mss
        self.cam, self.sct = None, mss.mss()

    def grab(self):
        if self.cam is not None:
            try:
                frame = self.cam.grab(copy=False)  # None when the screen did not change
            except Exception as e:
                log.warning("dxcam failed (%s), switching to mss", e)
                self._use_mss()
                return self.grab()
            self.new = frame is not None
            if self.new:
                self.last = frame[::self.STEP, ::self.STEP, 2::-1].copy()  # BGRA -> RGB
        else:
            shot = self.sct.grab(self.sct.monitors[1])
            self.last = np.asarray(shot)[::self.STEP, ::self.STEP, 2::-1].copy()
            self.new = True
        return self.last


# ---------------------------------------------------------------- screen sampling
def crop(px, region, center_w):
    h, w = px.shape[:2]
    if region == "left":
        return px[:, : w // 2]
    if region == "right":
        return px[:, w // 2:]
    if region == "top":
        return px[: h // 2]
    if region == "bottom":
        return px[h // 2:]
    if region == "center":
        m = int(round(w * (1 - center_w) / 2))
        return px[:, m: w - m] if m > 0 else px
    return px


def ring_labels(h, w, n):
    """Pixel -> LED index for a ring of n LEDs, LED 0 at the top, clockwise."""
    ys, xs = np.mgrid[0:h, 0:w]
    ang = np.arctan2(xs - (w - 1) / 2, -(ys - (h - 1) / 2) * (w / h))
    return (np.round(ang / (2 * np.pi) * n).astype(int) % n).ravel()


def band_labels(h, w, n):
    """n horizontal bands, LED 0 at the top."""
    rows = np.minimum((np.arange(h) * n) // h, n - 1)
    return np.repeat(rows[:, None], w, 1).ravel()


def column_labels(h, w, n):
    """n vertical columns, LED 0 at the left."""
    cols = np.minimum((np.arange(w) * n) // w, n - 1)
    return np.repeat(cols[None, :], h, 0).ravel()


_LABELS = {}


def labels_for(kind, h, w, n):
    key = (kind, h, w, n)
    if key not in _LABELS:
        fn = {"ring": ring_labels, "bands": band_labels, "columns": column_labels}[kind]
        _LABELS[key] = fn(h, w, n)
    return _LABELS[key]


HUE_BINS = 12


def region_colours(px, labels, n, sat_boost):
    """Per-region colour = the region's dominant hue, not a plain average (which goes grey)."""
    f = px.reshape(-1, 3).astype(np.float32) / 255.0
    r, g, b = f[:, 0], f[:, 1], f[:, 2]
    mx, mn = f.max(1), f.min(1)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0)
    hue = np.arctan2(np.sqrt(3) * (g - b), 2 * r - g - b)
    hb = (np.floor((hue + np.pi) / (2 * np.pi) * HUE_BINS).astype(int)) % HUE_BINS
    vivid = sat ** 2 * mx * (sat > 0.15)
    m = n + 1
    cnt = np.bincount(labels, None, m)[:n]
    level = np.bincount(labels, mx, m)[:n] / np.maximum(cnt, 1)
    hist = np.bincount(labels * HUE_BINS + hb, vivid, m * HUE_BINS)[:n * HUE_BINS].reshape(n, HUE_BINS)
    best = hist.argmax(1)
    colourful = hist.sum(1) / np.maximum(cnt, 1) > 0.02
    in_best = (hb == best[np.minimum(labels, n - 1)]) & (labels < n)
    w = np.where(in_best, vivid, 0.0)
    wsum = np.bincount(labels, w, m)[:n] + 1e-6
    c_hue = np.stack([np.bincount(labels, f[:, i] * w, m)[:n] for i in range(3)], 1) / wsum[:, None]
    c_avg = np.stack([np.bincount(labels, f[:, i], m)[:n] for i in range(3)], 1) / np.maximum(cnt, 1)[:, None]
    c = np.where(colourful[:, None], c_hue, c_avg)
    level = np.where(colourful, np.maximum(level, c.max(1)), c_avg.max(1))
    grey = c.mean(1, keepdims=True)
    c = np.clip(grey + (c - grey) * sat_boost, 0, None)
    peak = c.max(1, keepdims=True)
    c = np.where(peak > 0, c / np.maximum(peak, 1e-6) * np.minimum(1.0, level * 1.6)[:, None], 0)
    return np.clip(c, 0, 1)


def is_dark(px, cfg):
    return (px.max(2) < cfg["dark_level"] * 255).mean() >= cfg["dark_off"]


def brightness_now(cfg, now=None):
    import datetime as dt
    b = float(cfg["brightness"])
    if not cfg.get("night_enabled", True):
        return b
    now = now or dt.datetime.now().time()
    try:
        start = dt.time.fromisoformat(cfg["night_start"])
        end = dt.time.fromisoformat(cfg["night_end"])
    except Exception:
        return b
    night = (start <= now or now < end) if start > end else (start <= now < end)
    return b * (float(cfg["night_brightness"]) if night else 1.0)


# ---------------------------------------------------------------- effects
def hsv_array(h):
    """Fully saturated colours for hues h (0..1)."""
    h = np.asarray(h, float) % 1.0
    k = (np.array([5, 3, 1])[None, :] + h[:, None] * 6) % 6
    return 1 - np.clip(np.minimum(k, 4 - k), 0, 1)


def effect_colours(mode, pos, cfg, t):
    """pos: 0..1 position of each LED along its zone (around the ring for fans)."""
    n = len(pos)
    c1, c2 = hex_rgb(cfg["color"]), hex_rgb(cfg["color2"])
    sp = float(cfg.get("speed", 1.0))
    if mode == "static":
        return np.tile(c1, (n, 1))
    if mode == "breathing":
        k = 0.12 + 0.88 * (0.5 - 0.5 * np.cos(2 * np.pi * t * sp / 4))
        return np.tile(c1 * k, (n, 1))
    if mode == "rainbow":
        return hsv_array(pos + t * sp * 0.15)
    if mode == "wave":
        k = (0.5 + 0.5 * np.sin(2 * np.pi * (pos - t * sp * 0.3)))[:, None]
        return c1 * (1 - k) + c2 * k
    if mode == "cycle":
        return np.tile(hsv_array([t * sp * 0.04])[0], (n, 1))
    return np.zeros((n, 3))


CAL_COLOURS = np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 1, 0]], float)  # top, right, bottom, left


# ---------------------------------------------------------------- openrgb
def find_openrgb(cfg):
    """OpenRGB.exe: configured path, the portable copy in ./OpenRGB, or a normal install."""
    if cfg.get("openrgb_path"):
        return Path(cfg["openrgb_path"])
    local = sorted((ROOT / "OpenRGB").glob("**/OpenRGB.exe"))
    if local:
        return local[0]
    return Path(r"C:\Program Files\OpenRGB\OpenRGB.exe")


def _connect():
    for _ in range(2):
        try:
            return OpenRGBClient("127.0.0.1", 6742, "Screen RGB")
        except Exception:
            log.info("starting OpenRGB server")
            exe = find_openrgb(load_config())
            subprocess.Popen([str(exe), "--server", "--startminimized"], cwd=exe.parent,
                             creationflags=subprocess.CREATE_NO_WINDOW)
            for _ in range(30):
                time.sleep(1)
                try:
                    return OpenRGBClient("127.0.0.1", 6742, "Screen RGB")
                except Exception:
                    pass
    raise RuntimeError("could not connect to OpenRGB")


def ensure_openrgb():
    """Connect, then wait until OpenRGB has finished detecting devices."""
    client = _connect()
    prev, stable = -1, 0
    for _ in range(40):
        client.update()
        n = len(client.devices)
        stable = stable + 1 if (n > 0 and n == prev) else 0
        if stable >= 2:
            break
        prev = n
        time.sleep(2)
    return client


def is_ram(dev):
    return "DRAM" in dev.name or getattr(dev.type, "value", dev.type) == 1


def ram_count(client):
    return sum(1 for d in client.devices if is_ram(d))


def kill_openrgb():
    subprocess.run(["taskkill", "/IM", "OpenRGB.exe", "/F"], capture_output=True,
                   creationflags=subprocess.CREATE_NO_WINDOW)


def connect_all(expected_ram, tries=3):
    """RAM detection sometimes misses a stick right after login: restart OpenRGB and retry."""
    for attempt in range(1, tries + 1):
        client = ensure_openrgb()
        found = ram_count(client)
        if found >= expected_ram or attempt == tries:
            if found < expected_ram:
                log.warning("only %d of %d RAM sticks detected, giving up retries", found, expected_ram)
            return client
        log.warning("only %d of %d RAM sticks detected, restarting OpenRGB (try %d)", found, expected_ram, attempt)
        try:
            client.disconnect()
        except Exception:
            pass
        kill_openrgb()
        time.sleep(5)


# "Step aside while OpenRGB is open": is any visible window owned by an OpenRGB.exe?
_user32, _k32 = ctypes.windll.user32, ctypes.windll.kernel32
_EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_user32.EnumWindows.argtypes = [_EnumProc, wintypes.LPARAM]
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                            ctypes.POINTER(wintypes.DWORD)]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]


def openrgb_window_open():
    pids = set()

    def cb(hwnd, _):
        if _user32.IsWindowVisible(hwnd) and _user32.GetWindowTextLengthW(hwnd) > 0:
            pid = wintypes.DWORD()
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            pids.add(pid.value)
        return True

    _user32.EnumWindows(_EnumProc(cb), 0)
    buf = ctypes.create_unicode_buffer(520)
    for pid in pids:
        h = _k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            continue
        size = wintypes.DWORD(520)
        ok = _k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
        _k32.CloseHandle(h)
        if ok and buf.value.lower().endswith("\\openrgb.exe"):
            return True
    return False


# ---------------------------------------------------------------- per-device target
class Target:
    """One OpenRGB device and how each of its zones is driven."""

    def __init__(self, dev, zones, fps, ram):
        self.dev, self.zones, self.period, self.ram = dev, zones, 1.0 / fps, ram  # zones: [name, n, settings]
        self.n = sum(z[1] for z in zones)
        self.cur = np.zeros((self.n, 3))
        self.target = None
        self.sent = None
        self.next_at = 0.0
        self.settled = False

    @staticmethod
    def ring_index(count, z):
        k = max(1, int(z["leds_per_fan"]))
        idx = np.arange(count) % k
        if z["reverse"]:
            idx = (-idx) % k
        return (idx + int(z["offset"])) % k, k

    def positions(self, count, z):
        """0..1 position of each LED along the zone (its direction around the ring for fans)."""
        if z["mapping"] == "ring":
            idx, k = self.ring_index(count, z)
            return idx / k
        p = np.arange(count) / max(1, count)
        return p[::-1] if z["reverse"] else p

    def compute(self, ctx):
        mode, cfg = ctx["mode"], ctx["cfg"]
        out = []
        for name, count, z in self.zones:
            if ctx.get("calibrate") == name:
                if z["mapping"] == "ring":
                    idx, k = self.ring_index(count, z)
                    quarter = np.floor((idx / k + 0.125) * 4).astype(int) % 4
                    out.append(CAL_COLOURS[quarter])
                else:  # strips: first LED red -> last LED blue
                    p = np.linspace(0, 1, count)[:, None]
                    out.append(np.array([1.0, 0, 0]) * (1 - p) + np.array([0, 0, 1.0]) * p)
                continue
            if not z["enabled"]:
                out.append(np.zeros((count, 3)))
                continue
            if mode == "screen":
                col = self.screen_zone(ctx["px"], count, z, cfg, ctx["cache"])
            else:
                col = effect_colours(mode, self.positions(count, z), cfg, ctx["t"])
            out.append(col * float(z["brightness"]))
        return np.concatenate(out) if out else np.zeros((0, 3))

    def screen_zone(self, px, count, z, cfg, cache):
        area = crop(px, z["region"], float(cfg["ram_width"]))
        h, w = area.shape[:2]
        sat = cfg["saturation_boost"]
        if z["mapping"] == "ring":
            idx, k = self.ring_index(count, z)
            key = ("ring", z["region"], k)
            if key not in cache:  # every fan with this ring size and region shares the colours
                cache[key] = region_colours(area, labels_for("ring", h, w, k), k, sat)
            return cache[key][idx]
        if z["mapping"] in ("bands", "columns"):
            col = region_colours(area, labels_for(z["mapping"], h, w, count), count, sat)
            return col[::-1] if z["reverse"] else col
        key = ("whole", z["region"])
        if key not in cache:
            cache[key] = region_colours(area, np.zeros(h * w, int), 1, sat)
        return np.repeat(cache[key], count, 0)

    def push(self, ctx, now):
        if now < self.next_at:
            return
        cfg = ctx["cfg"]
        cal = ctx.get("calibrate")
        if ctx["mode"] == "screen":
            a = 1.0 - (1.0 - min(cfg["smoothing"], 1.0)) ** (self.period * 30)
            if ctx["dark"] and not cal:
                self.target = np.zeros((self.n, 3))
            elif ctx["new"] or self.target is None or ctx["changed"] or cal:
                self.target = self.compute(ctx)
            floor = 0.0 if ctx["dark"] else cfg["min_brightness"]
        else:
            a = 0.6
            self.target = self.compute(ctx)
            floor = 0.0
        if cal:
            a = 1.0
        self.cur += (self.target - self.cur) * a
        self.settled = float(np.abs(self.target - self.cur).max()) < 0.004
        bright = 0.6 if cal else ctx["brightness"]  # calibration: clear but not blinding
        rgb = (np.maximum(self.cur, floor) * bright * 255).astype(int).clip(0, 255)
        if self.sent is None or np.abs(rgb - self.sent).max() >= 2:
            self.dev.set_colors([RGBColor(*map(int, c)) for c in rgb], fast=True)
            self.sent = rgb
        self.next_at = now + self.period


# ---------------------------------------------------------------- app
class App:
    def __init__(self):
        self.cfg = load_config()
        self.paused = threading.Event()
        self.stop = threading.Event()
        self.dirty = threading.Event()      # zone layout changed -> rebuild targets
        self.changed = threading.Event()    # settings changed -> recompute
        self.devices_info = []              # what the settings page shows
        self.targets = []
        self.status = {"connected": False, "handover": False, "fps": 0.0, "ram_found": 0, "error": ""}
        self.calibrate = None               # (zone name, until)
        self.icon = None

    # --- called by the settings page
    def update_config(self, patch):
        layout = False
        with _cfg_lock:
            for k, v in patch.items():
                if k == "zones" and isinstance(v, dict):
                    for name, opts in v.items():
                        old = self.cfg["zones"].setdefault(name, {})
                        if any(key in opts and opts[key] != old.get(key) for key in ("size", "mapping")):
                            layout = True
                        old.update(opts)
                elif k in DEFAULTS and k != "zones":
                    if k in ("include_ram", "fps", "ram_fps") and v != self.cfg.get(k):
                        layout = True
                    self.cfg[k] = v
        save_config(self.cfg)
        (self.dirty if layout else self.changed).set()

    def start_calibration(self, zone, seconds=60):
        self.calibrate = (zone, time.time() + seconds) if zone else None
        self.changed.set()

    def live(self):
        out = []
        for t in self.targets:
            # colours before brightness/night dimming, so the preview stays readable at night
            cols = (np.clip(t.cur, 0, 1) * 255).astype(int)
            i, zones = 0, []
            for name, count, z in t.zones:
                zones.append({"name": name, "mapping": z["mapping"], "leds_per_fan": z["leds_per_fan"],
                              "colors": ["#%02x%02x%02x" % tuple(int(x) for x in c) for c in cols[i:i + count]]})
                i += count
            out.append({"device": t.dev.name, "zones": zones})
        return out

    # --- engine
    def build_targets(self, client):
        cfg = self.cfg
        for d in client.devices:  # resize ARGB headers to the configured LED count
            for z in d.zones:
                want = int(cfg.get("zones", {}).get(z.name, {}).get("size") or 0)
                if want and len(z.leds) != want:
                    try:
                        z.resize(want)
                    except Exception as e:
                        log.warning("resize %s failed: %s", z.name, e)
        client.update()
        targets, info = [], []
        for d in client.devices:
            ram = is_ram(d)
            parts, zinfo = [], []
            for z in d.zones:
                n = len(z.leds)
                zs = zone_settings(cfg, z.name, n, ram)
                zinfo.append({"name": z.name, "leds": n, "settings": zs})
                if n:
                    parts.append([z.name, n, zs])
            info.append({"name": d.name, "kind": "ram" if ram else str(getattr(d.type, "name", d.type)).lower(),
                         "zones": zinfo})
            if (ram and not cfg["include_ram"]) or not parts:
                continue
            try:
                d.set_mode("Direct")
            except Exception as e:
                log.warning("%s: no Direct mode (%s)", d.name, e)
            targets.append(Target(d, parts, cfg["ram_fps"] if ram else cfg["fps"], ram))
        self.devices_info = info
        log.info("targets: %s", [(t.dev.name, t.n) for t in targets])
        return targets

    def refresh_zone_settings(self):
        for t in self.targets:
            for part in t.zones:
                part[2] = zone_settings(self.cfg, part[0], part[1], t.ram)
        for d in self.devices_info:
            for z in d["zones"]:
                z["settings"] = zone_settings(self.cfg, z["name"], z["leds"], d["kind"] == "ram")

    def loop(self):
        cap, client = None, None
        next_check = next_handover = 0.0
        dark, last_refresh, t_start = None, 0.0, time.perf_counter()
        frames, fps_t = 0, time.perf_counter()
        while not self.stop.is_set():
            t0 = time.perf_counter()
            cfg = self.cfg
            try:
                want = int(cfg["expected_ram"]) if cfg["include_ram"] else 0
                if client is None or self.dirty.is_set():
                    self.dirty.clear()
                    client = client or connect_all(want)
                    self.targets = self.build_targets(client)
                    self.status.update(connected=True, ram_found=ram_count(client), error="")
                    if not self.targets:
                        raise RuntimeError("OpenRGB reported no devices")
                    next_check = t0 + 600
                elif t0 >= next_check:
                    next_check = t0 + 600
                    if want and ram_count(client) < want:
                        log.warning("periodic check: fewer than %d RAM sticks, re-detecting", want)
                        client.disconnect()
                        kill_openrgb()
                        time.sleep(5)
                        client = None
                        continue
                changed = self.changed.is_set()
                if changed:
                    self.changed.clear()
                    self.refresh_zone_settings()
                if cfg.get("handover", True) and t0 >= next_handover:
                    next_handover = t0 + 2
                    self.status["handover"] = openrgb_window_open()
                elif not cfg.get("handover", True):
                    self.status["handover"] = False
                if self.paused.is_set() or self.status["handover"]:
                    for t in self.targets:
                        t.sent = None  # repaint everything when we take over again
                    time.sleep(0.25)
                    continue
                if self.calibrate and time.time() > self.calibrate[1]:
                    self.calibrate, changed = None, True
                mode = cfg.get("mode", "screen")
                cal = self.calibrate[0] if self.calibrate else None
                ctx = {"cfg": cfg, "mode": mode, "t": t0 - t_start, "cache": {}, "changed": changed,
                       "brightness": brightness_now(cfg), "dark": False, "new": False, "calibrate": cal}
                if mode == "screen":
                    cap = cap or Capture()
                    px = cap.grab()
                    if px is None:
                        time.sleep(0.05)
                        continue
                    if cap.new or dark is None:
                        dark = is_dark(px, cfg)
                    ctx.update(px=px, dark=dark, new=cap.new)
                    busy = cap.new
                else:
                    cap = None  # no screen capture at all outside screen mode
                    busy = mode in ("breathing", "rainbow", "wave", "cycle")
                idle = (not busy and not changed and not cal
                        and all(t.settled for t in self.targets) and t0 - last_refresh < 1.0)
                if not idle:
                    last_refresh = t0
                    for t in self.targets:
                        t.push(ctx, t0)
                    frames += 1
                if t0 - fps_t >= 2:
                    self.status["fps"] = round(frames / (t0 - fps_t), 1)
                    frames, fps_t = 0, t0
            except Exception as e:
                log.exception("loop error, reconnecting: %s", e)
                self.status.update(connected=False, error=str(e))
                client = None
                time.sleep(3)
            time.sleep(max(0.0, 1.0 / max(1, cfg["fps"]) - (time.perf_counter() - t0)))

    # --- tray
    def open_settings(self):
        """Native settings window (settings_window.py); falls back to the browser."""
        pyw = Path(sys.executable).with_name("pythonw.exe")
        try:
            subprocess.Popen([str(pyw if pyw.exists() else sys.executable), str(ROOT / "settings_window.py")],
                             cwd=ROOT, creationflags=subprocess.CREATE_NO_WINDOW)
        except Exception as e:
            log.warning("settings window failed (%s), opening the browser", e)
            webbrowser.open(self.settings_url())

    def settings_url(self):
        return f"http://127.0.0.1:{self.cfg['ui_port']}/"

    def _icon_image(self):
        try:
            return Image.open(ROOT / "screen_rgb.ico")
        except Exception:
            img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            for i, c in enumerate([(255, 60, 60), (60, 255, 90), (70, 120, 255)]):
                d.ellipse((4 + i * 14, 14 + (i % 2) * 8, 34 + i * 14, 44 + (i % 2) * 8), fill=c + (220,))
            return img

    def settings_closed(self):
        """The settings window was closed: make clear the lights keep running."""
        if self.icon:
            try:
                self.icon.notify("Your lights keep running in the background. Click the tray icon or the "
                                 "desktop icon to open settings again.", "Screen RGB is still running")
            except Exception as e:
                log.warning("notification failed: %s", e)

    def toggle_pause(self):
        if self.paused.is_set():
            self.paused.clear()
        else:
            self.paused.set()

    def quit(self):
        self.stop.set()
        if self.icon:
            self.icon.stop()

    def run(self):
        import webui
        webui.start(self)
        threading.Thread(target=self.loop, daemon=True).start()
        menu = pystray.Menu(
            pystray.MenuItem("Open settings", lambda i, it: self.open_settings(), default=True),
            pystray.MenuItem(lambda it: "Resume" if self.paused.is_set() else "Pause",
                             lambda i, it: self.toggle_pause()),
            pystray.MenuItem("Quit", lambda i, it: self.quit()),
        )
        self.icon = pystray.Icon("screen_rgb", self._icon_image(), "Screen RGB", menu)
        self.icon.run()


def lower_priority():
    """Below-normal priority: games and foreground apps always come first."""
    try:
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        k32.SetPriorityClass(k32.GetCurrentProcess(), 0x4000)
    except Exception as e:
        log.warning("could not lower priority: %s", e)


if __name__ == "__main__":
    lower_priority()
    App().run()
