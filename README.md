# Screen RGB

**Your case lights follow your screen.** Screen RGB is a small Windows tray app that reads the colours on your monitor and paints them onto your ARGB fans, LED strips and RGB RAM, LED by LED, like an ambilight for your PC.

- **Every LED gets its own colour.** Each fan is treated as a ring: its top LED shows the top of your screen, its right LED the right side, and so on around. RAM sticks show the centre of the screen from top to bottom.
- **Picks the colour you actually see.** It uses the strongest colour in each area instead of an average, so busy scenes don't wash out to grey or white.
- **Lights off on dark screens.** When most of the screen is black (a dark movie scene, a loading screen), the lights fade out.
- **Night mode.** Dims automatically in the evening (by default 17:00–07:00).
- **Runs quietly in the background.** It starts with Windows and lives in the tray.

## How light is it?

It's designed to stay out of the way. Measured on a 4K screen with an RTX-class GPU and a 12-thread CPU:

| | Usage |
|---|---|
| CPU | **under 1%** of the whole processor (about 0.9%) |
| GPU | too small for Windows to measure |
| Memory | **about 130 MB** for Screen RGB plus **about 55 MB** for OpenRGB. On a 16–32 GB PC that's well under 1% of your RAM. Around half of it is the buffer for one 4K screen frame, which any screen-capture tool needs. |
| Priority | below normal, so games and other apps always come first |

It also skips all work when nothing on screen changes and the lights have settled.

## What you need

- **Windows 10 or 11**
- **Python 3.10 or newer** ([python.org](https://www.python.org/downloads/), tick *"Add python.exe to PATH"* during setup)
- **RGB hardware that [OpenRGB](https://openrgb.org/) supports.** That covers most motherboard ARGB headers (ASUS Aura, Gigabyte RGB Fusion, MSI Mystic Light, ASRock Polychrome), plus a lot of RAM, GPUs and controllers. Check the [supported devices list](https://openrgb.org/devices.html) if you're unsure.
- **Close other RGB software first** (Armoury Crate, RGB Fusion, iCUE, SignalRGB and so on). Two programs controlling the same lights will fight.

## Install

1. **Download this repo.** Use *Code → Download ZIP* and unzip it somewhere permanent, such as `C:\Tools\screen-rgb`, or run `git clone`. Don't leave it in Downloads: the app runs from this folder.
2. **Double-click `install.cmd`.** Windows asks for administrator rights; say yes. RGB RAM can only be controlled with admin rights, and admin is also needed to create the startup task.
3. **Wait about 2 minutes.** The installer:
   - creates a private Python environment in `.venv` and installs the packages from `requirements.txt`
   - downloads **OpenRGB 1.1 portable** into `.\OpenRGB` and checks its SHA-256 fingerprint (it doesn't touch any OpenRGB you already have installed)
   - adds a **"Screen RGB"** task that starts it at login, plus **"Screen RGB Off"**
   - adds **Screen RGB** and **Screen RGB Off** to the Start menu
   - starts the app

You'll see an icon with three coloured dots in the tray (click **^** next to the clock if it's hidden). Your lights should now follow the screen.

> **RAM lights not changing?** OpenRGB needs the **PawnIO** driver to reach RAM. Install it from [pawnio.eu](https://pawnio.eu), restart, and RAM will work. Fans on motherboard headers work without it.

## First-time setup: tell it about your fans

Out of the box it assumes **two ARGB headers called `D_LED1` and `D_LED2`** (the Gigabyte names), with up to 4 fans of **12 LEDs** each. Your board may name things differently, so take two minutes to check:

1. **Pause Screen RGB:** click the tray icon.
2. **List your devices.** In this folder, run:
   ```
   .venv\Scripts\python.exe tools\devices.py list
   ```
   Note the names of the zones that have many LEDs, for example `D_LED1`, `Aura Addressable 1` or `JRAINBOW1`. Those are your fan and strip headers.
3. **Count the LEDs on a header:**
   ```
   .venv\Scripts\python.exe tools\devices.py count D_LED1
   ```
   The LEDs light up in groups of 10: red, green, blue, yellow and so on. Count the LEDs on **one fan** and you have its `leds_per_fan` value.
4. **Open `config.json`** (created on first run) and set your headers:
   ```json
   "argb_headers": {
     "D_LED1": { "size": 48, "leds_per_fan": 12, "offset": 0, "reverse": false }
   }
   ```
   `size` is the total number of LEDs to drive on that header. A bigger number than you need is harmless, so use `leds_per_fan × number of fans` or just 48.
5. **Tray icon → Reload config.json**, then click the icon again to resume.

## Using it

| You want to… | Do this |
|---|---|
| Pause / resume | Click the tray icon |
| Stop it | Right-click the tray icon → **Quit**, or Start menu → **Screen RGB Off** |
| Start it again | Start menu → **Screen RGB** (it also starts at every login) |
| Apply config changes | Right-click the tray icon → **Reload config.json** |
| Use OpenRGB's own effects | Stop Screen RGB first, otherwise it repaints over them |

## Settings (`config.json`)

| Setting | Default | What it does |
|---|---|---|
| `brightness` | `1.0` | Overall brightness, 0–1 |
| `night_brightness` | `0.5` | Brightness multiplier at night (`1.0` = no dimming, `0.1` = 10%) |
| `night_start` / `night_end` | `17:00` / `07:00` | When night mode is on |
| `dark_off` | `0.8` | Lights fade out when this share of the screen is black (`1.0` = never) |
| `dark_level` | `0.08` | How dark a pixel must be to count as black |
| `smoothing` | `0.35` | Higher reacts faster, lower fades more smoothly |
| `saturation_boost` | `1.4` | How punchy the colours are |
| `min_brightness` | `0.0` | Floor so the lights never go fully dark |
| `fps` | `20` | Fan updates per second (20 looks smooth; 30 costs about 50% more CPU) |
| `ram_fps` | `10` | RAM updates per second. RAM is slow, and too many updates make it ignore them. |
| `include_ram` | `true` | Set to `false` to leave RAM alone |
| `ram_width` | `0.4` | RAM samples this centre share of the screen width |
| `expected_ram` | `0` | Set it to your number of RGB RAM sticks. If fewer are detected (it can happen right after boot), OpenRGB is restarted and detection runs again. `0` = don't check. |
| `openrgb_path` | `""` | Use a different `OpenRGB.exe` (empty = the portable copy from the installer) |
| `argb_headers.<zone>.offset` | `0` | Rotate the ring if the colours look turned |
| `argb_headers.<zone>.reverse` | `false` | Flip the ring direction if left and right look swapped |

## Troubleshooting

- **Nothing lights up.** Check `screen_rgb.log` in this folder. "could not connect to OpenRGB" usually means other RGB software has the controller, so close it.
- **Some fan LEDs stay dark.** `size` for that header is too small. Raise it (step 4 above).
- **The pattern repeats too early or too late around a fan.** `leds_per_fan` is wrong. Count again with `tools\devices.py count`.
- **One RAM stick is stuck on one colour after a restart.** Set `expected_ram` to your stick count; the app then re-detects automatically.
- **Colours flicker or fight.** Another RGB program is running. Close it, or disable it at startup.
- **It doesn't start at login.** Open Task Scheduler, find the **Screen RGB** task, and check it's enabled.

## Uninstall

Double-click **`uninstall.cmd`**. It removes the tasks and Start-menu shortcuts. To also delete the downloaded files (`.venv`, `OpenRGB`, `config.json`), run `uninstall.ps1 -RemoveFiles`. Then delete the folder.

## How it works (for the curious)

1. Every 1/20 s it grabs the screen through DXGI (`dxcam`) in the GPU's native BGRA format. It keeps only a 120×68 sample, so the full frame is never copied or converted.
2. For each LED it works out which part of the screen that LED "looks at": a direction from the centre for fan rings, a horizontal band for RAM.
3. In each area it picks the **dominant hue** (the colour bin with the most vivid pixels) rather than averaging, then smooths the change over time.
4. It sends the colours to [OpenRGB](https://openrgb.org/), which runs hidden as a local SDK server (`127.0.0.1:6742`, local only) and talks to the hardware.

## Credits and licence

- [OpenRGB](https://gitlab.com/CalcProgrammer1/OpenRGB) does the hardware work (GPL-2.0). It's downloaded by the installer, not included in this repo.
- Python libraries: openrgb-python, dxcam, mss, numpy, pystray, Pillow.
- This project: MIT licence, see `LICENSE`.
