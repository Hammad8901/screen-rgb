"""Screen RGB - mirrors screen colours onto every LED via OpenRGB.

Each LED samples its own part of the screen:
  * ARGB fan headers (D_LED1/D_LED2): each fan is a ring; LED k shows the
    screen colour in its direction from the screen centre (ambilight ring).
  * RAM sticks: each LED shows one horizontal band, top to bottom.
  * Single onboard LEDs: the overall screen colour.

Runs in the system tray. Starts OpenRGB (the portable copy that install.ps1
puts in the OpenRGB folder, or an installed one) as a hidden SDK server if needed.
"""
import json
import logging
import subprocess
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
import pystray
from openrgb import OpenRGBClient
from openrgb.utils import RGBColor

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
DEFAULTS = {
    "fps": 20,              # fan updates per second (20 looks smooth; 30 costs ~50% more)
    "ram_fps": 10,          # RAM is slow (SMBus); flooding it makes it ignore updates
    "smoothing": 0.35,      # 0..1, higher = reacts faster, lower = smoother fades
    "saturation_boost": 1.4,
    "min_brightness": 0.0,  # 0..1 floor so lights never go fully dark
    "brightness": 1.0,      # overall 0..1
    "include_ram": True,
    "expected_ram": 0,      # RAM controllers OpenRGB should find (0 = do not check); fewer -> restart OpenRGB
    "ram_width": 0.4,       # RAM samples this centre fraction of the screen width
    "dark_off": 0.8,        # lights off when this fraction of the screen is black (1.0 = never)
    "dark_level": 0.08,     # 0..1, pixels darker than this count as black
    "night_brightness": 0.5,  # brightness multiplier during night hours (1.0 = no dimming)
    "night_start": "17:00",
    "night_end": "07:00",
    "argb_headers": {
        # size = LEDs OpenRGB drives on the header (extra ones are harmless)
        # leds_per_fan = ring size; offset = rotate ring (LEDs); reverse = flip direction
        "D_LED1": {"size": 48, "leds_per_fan": 12, "offset": 0, "reverse": False},
        "D_LED2": {"size": 48, "leds_per_fan": 12, "offset": 0, "reverse": False},
    },
}

logging.basicConfig(filename=ROOT / "screen_rgb.log", level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("screen_rgb")


def load_config():
    cfg = json.loads(json.dumps(DEFAULTS))
    user = {}
    if CONFIG_PATH.exists():
        try:  # utf-8-sig: Notepad/PowerShell may add a BOM
            user = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
        except Exception as e:
            log.warning("bad config.json, using defaults (file left untouched): %s", e)
            return cfg
    for k, v in user.items():
        if k == "argb_headers" and isinstance(v, dict):
            for name, opts in v.items():
                cfg["argb_headers"].setdefault(name, {}).update(opts)
        else:
            cfg[k] = v
    if user != cfg:  # write back so new options show up in the file
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2))
    return cfg


# ---------------------------------------------------------------- capture
class Capture:
    """dxcam (fast, DXGI) with mss (GDI) fallback. Returns a small RGB frame.

    BGRA is dxcam's native format: asking for RGB makes it colour-convert the
    whole 4K frame every grab (~1 CPU core). With BGRA + copy=False we only
    touch the 120x68 sample we keep (~4% of one core at 20 fps).
    `new` says whether the last grab saw a changed screen."""

    STEP = 32  # 3840x2160 -> 120x68, plenty for a dozen regions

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
                frame = self.cam.grab(copy=False)  # None when screen unchanged
            except Exception as e:
                log.warning("dxcam failed (%s), switching to mss", e)
                self._use_mss()
                return self.grab()
            self.new = frame is not None
            if self.new:  # sample first, then copy only the small result
                self.last = frame[::self.STEP, ::self.STEP, 2::-1].copy()  # BGRA -> RGB
        else:
            shot = self.sct.grab(self.sct.monitors[1])
            self.last = np.asarray(shot)[::self.STEP, ::self.STEP, 2::-1].copy()
            self.new = True
        return self.last


# ---------------------------------------------------------------- colour maths
def ring_labels(h, w, n):
    """Pixel -> LED index for a ring of n LEDs, LED 0 at the top, clockwise."""
    ys, xs = np.mgrid[0:h, 0:w]
    ang = np.arctan2(xs - (w - 1) / 2, -(ys - (h - 1) / 2) * (w / h))  # 0 = up, clockwise
    return (np.round(ang / (2 * np.pi) * n).astype(int) % n).ravel()


def band_labels(h, w, n, width=0.4):
    """Pixel -> LED index for n horizontal bands, LED 0 at the top.

    Only the centre `width` fraction of the screen counts; other pixels get
    index n (ignored)."""
    rows = np.minimum((np.arange(h) * n) // h, n - 1)
    lab = np.repeat(rows[:, None], w, 1)
    margin = int(round(w * (1 - width) / 2))
    if margin > 0:
        lab[:, :margin] = n
        lab[:, w - margin:] = n
    return lab.ravel()


LABELS = {}  # (kind, h, w, n, width) -> pixel->LED index array, built once


def label_map(store, kind, h, w, n, width=0.4):
    key = (kind, h, w, n, width)
    if key not in store:
        store[key] = ring_labels(h, w, n) if kind == "ring" else band_labels(h, w, n, width)
    return store[key]


def brightness_now(cfg, now=None):
    """Overall brightness, dimmed to night_brightness between night_start and night_end."""
    import datetime as dt
    now = now or dt.datetime.now().time()
    try:
        start = dt.time.fromisoformat(cfg["night_start"])
        end = dt.time.fromisoformat(cfg["night_end"])
    except Exception:
        return cfg["brightness"]
    night = (start <= now or now < end) if start > end else (start <= now < end)
    return cfg["brightness"] * (cfg["night_brightness"] if night else 1.0)


def is_dark(px, cfg):
    """True when at least `dark_off` of the screen is black -> lights off."""
    frac = (px.max(2) < cfg["dark_level"] * 255).mean()
    return frac >= cfg["dark_off"]


HUE_BINS = 12


def region_colours(px, labels, n, sat_boost):
    """Per-region colour = the region's dominant hue, not a plain average.

    Averaging a region with several colours gives grey (which then shows as
    white), so pick the hue bin with the most vivid weight and average only
    the pixels in it. Regions with almost no colour stay grey/white.
    """
    f = px.reshape(-1, 3).astype(np.float32) / 255.0
    r, g, b = f[:, 0], f[:, 1], f[:, 2]
    mx, mn = f.max(1), f.min(1)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0)
    hue = np.arctan2(np.sqrt(3) * (g - b), 2 * r - g - b)          # -pi..pi
    hb = (np.floor((hue + np.pi) / (2 * np.pi) * HUE_BINS).astype(int)) % HUE_BINS
    vivid = sat ** 2 * mx * (sat > 0.15)
    m = n + 1                                                      # +1 = ignored pixels
    cnt = np.bincount(labels, None, m)[:n]
    level = np.bincount(labels, mx, m)[:n] / np.maximum(cnt, 1)
    # dominant hue bin per region
    hist = np.bincount(labels * HUE_BINS + hb, vivid, m * HUE_BINS)[:n * HUE_BINS]
    hist = hist.reshape(n, HUE_BINS)
    best = hist.argmax(1)
    colourful = hist.sum(1) / np.maximum(cnt, 1) > 0.02   # enough colour in region?
    lab_c = np.minimum(labels, n - 1)
    in_best = (hb == best[lab_c]) & (labels < n)
    w = np.where(in_best, vivid, 0.0)
    wsum = np.bincount(labels, w, m)[:n] + 1e-6
    c_hue = np.stack([np.bincount(labels, f[:, i] * w, m)[:n] for i in range(3)], 1) / wsum[:, None]
    # fallback for colourless regions: plain average (grey/white is right there)
    c_avg = np.stack([np.bincount(labels, f[:, i], m)[:n] for i in range(3)], 1) / np.maximum(cnt, 1)[:, None]
    c = np.where(colourful[:, None], c_hue, c_avg)
    # colourful: brightness from the hue's own pixels; grey: keep true level
    level = np.where(colourful, np.maximum(level, c.max(1)), c_avg.max(1))
    grey = c.mean(1, keepdims=True)
    c = np.clip(grey + (c - grey) * sat_boost, 0, None)
    peak = c.max(1, keepdims=True)
    c = np.where(peak > 0, c / np.maximum(peak, 1e-6) * np.minimum(1.0, level * 1.6)[:, None], 0)
    return np.clip(c, 0, 1)


# ---------------------------------------------------------------- openrgb
def ensure_openrgb():
    """Connect, then wait until OpenRGB has finished detecting devices."""
    client = _connect()
    prev = -1
    stable = 0
    for _ in range(40):
        client.update()
        n = len(client.devices)
        stable = stable + 1 if (n > 0 and n == prev) else 0
        if stable >= 2:  # same count on 3 polls in a row
            break
        prev = n
        time.sleep(2)
    return client


RECHECK_S = 600  # how often to make sure no RAM stick went missing


def ram_count(client):
    return sum(1 for d in client.devices if "DRAM" in d.name)


def connect_all(expected_ram, tries=3):
    """SMBus RAM detection sometimes misses a stick right after login.
    If fewer RAM controllers than expected show up, restart OpenRGB and retry."""
    for attempt in range(1, tries + 1):
        client = ensure_openrgb()
        found = ram_count(client)
        if found >= expected_ram or attempt == tries:
            if found < expected_ram:
                log.warning("only %d of %d RAM sticks detected, giving up retries",
                            found, expected_ram)
            return client
        log.warning("only %d of %d RAM sticks detected, restarting OpenRGB (try %d)",
                    found, expected_ram, attempt)
        try:
            client.disconnect()
        except Exception:
            pass
        subprocess.run(["taskkill", "/IM", "OpenRGB.exe", "/F"],
                       capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        time.sleep(5)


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
            subprocess.Popen([str(exe), "--server", "--startminimized"],
                             cwd=exe.parent,
                             creationflags=subprocess.CREATE_NO_WINDOW)
            for _ in range(30):
                time.sleep(1)
                try:
                    return OpenRGBClient("127.0.0.1", 6742, "Screen RGB")
                except Exception:
                    pass
    raise RuntimeError("could not connect to OpenRGB")


class Target:
    """One OpenRGB device plus the screen region each of its LEDs samples.

    `parts` is a list of (kind, count, opts) in LED order:
      ring  -> fan header, repeats a ring of leds_per_fan
      bands -> horizontal bands (RAM)
      whole -> overall colour
    """

    def __init__(self, dev, parts, fps):
        self.dev, self.parts, self.period = dev, parts, 1.0 / fps
        self.n = sum(p[1] for p in parts)
        self.cur = np.zeros((self.n, 3))
        self.sent = None
        self.next_at = 0.0
        self.target = None
        self.settled = False

    def compute(self, px, cfg, cache):
        h, w = px.shape[:2]
        out = []
        for kind, count, opts in self.parts:
            if kind == "ring":
                k = max(1, int(opts.get("leds_per_fan", 12)))
                key = ("ring", k)
                if key not in cache:  # same ring colours shared by every fan this frame
                    cache[key] = region_colours(px, label_map(LABELS, "ring", h, w, k), k,
                                                cfg["saturation_boost"])
                ring = cache[key]
                idx = np.arange(count) % k
                if opts.get("reverse"):
                    idx = (-idx) % k
                idx = (idx + int(opts.get("offset", 0))) % k
                out.append(ring[idx])
            elif kind == "bands":
                lab = label_map(LABELS, "bands", h, w, count, float(cfg["ram_width"]))
                out.append(region_colours(px, lab, count, cfg["saturation_boost"]))
            else:
                if "whole" not in cache:
                    cache["whole"] = region_colours(px, np.zeros(h * w, int), 1,
                                                    cfg["saturation_boost"])
                out.append(np.repeat(cache["whole"], count, 0))
        return np.concatenate(out)

    def push(self, px, cfg, cache, now):
        if now < self.next_at:
            return
        # `smoothing` is per 1/30 s; scale it so fades feel the same at any rate
        a = 1.0 - (1.0 - min(cfg["smoothing"], 1.0)) ** (self.period * 30)
        dark = cache.get("dark", False)
        if dark:
            self.target = np.zeros((self.n, 3))
        elif cache.get("new", True) or self.target is None:
            self.target = self.compute(px, cfg, cache)  # only when the screen changed
        self.cur += (self.target - self.cur) * a
        self.settled = float(np.abs(self.target - self.cur).max()) < 0.004
        floor = 0.0 if dark else cfg["min_brightness"]
        out = np.maximum(self.cur, floor) * cache.get("brightness", cfg["brightness"])
        rgb = (out * 255).astype(int)
        if self.sent is None or np.abs(rgb - self.sent).max() >= 2:
            self.dev.set_colors([RGBColor(*map(int, c)) for c in rgb], fast=True)
            self.sent = rgb
        self.next_at = now + self.period


class App:
    def __init__(self):
        self.cfg = load_config()
        self.paused = threading.Event()
        self.stop = threading.Event()
        self.dirty = threading.Event()   # config reloaded -> rebuild targets
        self.icon = None

    def build_targets(self, client):
        cfg = self.cfg
        headers = cfg["argb_headers"]
        targets = []
        for d in client.devices:
            is_ram = "DRAM" in d.name or d.type == 1
            if is_ram and not cfg["include_ram"]:
                continue
            for z in d.zones:  # resize ARGB headers to the configured length
                want = headers.get(z.name, {}).get("size")
                if want and len(z.leds) != want:
                    try:
                        z.resize(int(want))
                    except Exception as e:
                        log.warning("resize %s failed: %s", z.name, e)
        client.update()
        for d in client.devices:
            is_ram = "DRAM" in d.name or d.type == 1
            if is_ram and not cfg["include_ram"]:
                continue
            try:
                d.set_mode("Direct")
            except Exception as e:
                log.warning("%s: no Direct mode (%s)", d.name, e)
            parts = []
            for z in d.zones:
                n = len(z.leds)
                if n == 0:
                    continue
                if z.name in headers:
                    parts.append(("ring", n, headers[z.name]))
                elif is_ram or n > 1:
                    parts.append(("bands", n, {}))
                else:
                    parts.append(("whole", n, {}))
            if parts:
                targets.append(Target(d, parts, cfg["ram_fps"] if is_ram else cfg["fps"]))
        log.info("targets: %s", [(t.dev.name, t.n) for t in targets])
        return targets

    def loop(self):
        cap = Capture()
        client = targets = None
        next_check = 0.0
        dark, last_refresh = None, 0.0
        while not self.stop.is_set():
            t0 = time.perf_counter()
            try:
                want = int(self.cfg["expected_ram"]) if self.cfg["include_ram"] else 0
                if client is None or self.dirty.is_set():
                    self.dirty.clear()
                    client = client or connect_all(want)
                    targets = self.build_targets(client)
                    if not targets:
                        raise RuntimeError("OpenRGB reported no devices")
                    next_check = t0 + RECHECK_S
                elif t0 >= next_check:
                    # a RAM stick still missing? restart OpenRGB and detect again
                    next_check = t0 + RECHECK_S
                    have = sum(1 for t in targets if "DRAM" in t.dev.name)
                    if have < want:
                        log.warning("periodic check: %d of %d RAM sticks, redetecting",
                                    have, want)
                        try:
                            client.disconnect()
                        except Exception:
                            pass
                        subprocess.run(["taskkill", "/IM", "OpenRGB.exe", "/F"],
                                       capture_output=True,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
                        time.sleep(5)
                        client = targets = None
                        continue
                if self.paused.is_set():
                    time.sleep(0.2)
                    continue
                px = cap.grab()
                if px is not None:
                    if cap.new or dark is None:
                        dark = is_dark(px, self.cfg)
                    # static screen + lights settled: nothing to do (recheck each second
                    # so night dimming still kicks in on an unchanged screen)
                    idle = (not cap.new and all(t.settled for t in targets)
                            and t0 - last_refresh < 1.0)
                    if not idle:
                        if not cap.new and t0 - last_refresh >= 1.0:
                            last_refresh = t0
                        if cap.new:
                            last_refresh = t0
                        cache = {"dark": dark, "new": cap.new,
                                 "brightness": brightness_now(self.cfg)}
                        for t in targets:
                            t.push(px, self.cfg, cache, t0)
            except Exception as e:
                log.exception("loop error, reconnecting: %s", e)
                client = targets = None
                time.sleep(3)
            dt = time.perf_counter() - t0
            time.sleep(max(0.0, 1.0 / self.cfg["fps"] - dt))

    # ------------------------------------------------------------ tray
    def _icon_image(self):
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        for i, c in enumerate([(255, 60, 60), (60, 255, 90), (70, 120, 255)]):
            d.ellipse((4 + i * 14, 14 + (i % 2) * 8, 34 + i * 14, 44 + (i % 2) * 8), fill=c + (220,))
        return img

    def _toggle(self, icon, item):
        if self.paused.is_set():
            self.paused.clear()
        else:
            self.paused.set()

    def _reload(self, icon, item):
        self.cfg = load_config()
        self.dirty.set()

    def _quit(self, icon, item):
        self.stop.set()
        icon.stop()

    def run(self):
        threading.Thread(target=self.loop, daemon=True).start()
        menu = pystray.Menu(
            pystray.MenuItem(lambda i: "Resume" if self.paused.is_set() else "Pause",
                             self._toggle, default=True),
            pystray.MenuItem("Reload config.json", self._reload),
            pystray.MenuItem("Quit", self._quit),
        )
        self.icon = pystray.Icon("screen_rgb", self._icon_image(), "Screen RGB", menu)
        self.icon.run()


def lower_priority():
    """Below-normal priority: games and foreground apps always come first."""
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        k32.SetPriorityClass(k32.GetCurrentProcess(), 0x4000)  # BELOW_NORMAL_PRIORITY_CLASS
    except Exception as e:
        log.warning("could not lower priority: %s", e)


if __name__ == "__main__":
    lower_priority()
    App().run()
