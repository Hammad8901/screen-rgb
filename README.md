# Screen RGB

**Your case lights follow your screen, or run the effects you choose.** Screen RGB is a small Windows app for ARGB fans, LED strips and RGB RAM. In **Screen** mode it reads the colours on your monitor and paints them onto your lights LED by LED, like an ambilight for your PC. In the other modes it runs effects you control from its settings window.

- **Every LED gets its own colour.** Each fan is treated as a ring: its top LED shows the top of your screen, its right LED the right side, and so on around. RAM sticks show the centre of the screen from top to bottom.
- **7 modes:** Screen, Static, Breathing, Rainbow, Wave, Cycle and Off, with your own colours and speed.
- **A proper settings window** with a live preview of every LED, plus per-zone controls and one-click calibration.
- **Picks the colour you actually see.** It uses the strongest colour in each area instead of an average, so busy scenes don't wash out to grey or white.
- **Lights off on dark screens** (a dark movie scene, a loading screen), and **night dimming** in the evening.
- **Plays nicely with OpenRGB.** While an OpenRGB window is open, Screen RGB steps aside so OpenRGB's manual colours stick.
- **Runs quietly in the background.** It starts with Windows, lives in the tray, and keeps running when you close the settings window.

## How light is it?

It's designed to stay out of the way. Measured on a 4K screen with an RTX-class GPU and a 12-thread CPU:

| | Usage |
|---|---|
| CPU | **under 1%** of the whole processor (about 0.9% in Screen mode). Effects use less, and Static/Off use almost nothing because the app goes idle. |
| GPU | too small for Windows to measure |
| Memory | **about 130 MB** for Screen RGB plus **about 55 MB** for OpenRGB. On a 16–32 GB PC that's well under 1% of your RAM. Around half of it is the buffer for one 4K screen frame, which any screen-capture tool needs; outside Screen mode the screen isn't captured at all. |
| Settings window | about 400 MB **only while it's open**. It uses Windows' built-in WebView2 engine, and closing it frees all of that. |
| Priority | below normal, so games and other apps always come first |

## What you need

- **Windows 10 or 11.** The settings window uses the Microsoft Edge WebView2 runtime, which comes with Windows.
- **Python 3.10 or newer** ([python.org](https://www.python.org/downloads/), tick *"Add python.exe to PATH"* during setup)
- **RGB hardware that [OpenRGB](https://openrgb.org/) supports.** That covers most motherboard ARGB headers (ASUS Aura, Gigabyte RGB Fusion, MSI Mystic Light, ASRock Polychrome), plus a lot of RAM, GPUs and controllers. Check the [supported devices list](https://openrgb.org/devices.html) if you're unsure.
- **Close other RGB software first** (Armoury Crate, RGB Fusion, iCUE, SignalRGB and so on). Two programs controlling the same lights will fight.

## Install

1. **Download this repo.** Use *Code → Download ZIP* and unzip it somewhere permanent, such as `C:\Tools\screen-rgb`, or run `git clone`. Don't leave it in Downloads: the app runs from this folder.
2. **Double-click `install.cmd`.** Windows asks for administrator rights; say yes. RGB RAM can only be controlled with admin rights, and admin is also needed to create the startup task.
3. **Wait about 2 minutes.** The installer:
   - creates a private Python environment in `.venv` and installs the packages from `requirements.txt`
   - downloads **OpenRGB 1.1 portable** into `.\OpenRGB` and checks its SHA-256 fingerprint (it doesn't touch any OpenRGB you already have installed)
   - adds a **"Screen RGB"** task that starts it at every login, plus **"Screen RGB Off"**
   - adds a **Screen RGB** icon to your desktop, and **Screen RGB**, **Screen RGB Settings** and **Screen RGB Off** to the Start menu
   - starts the app

Your lights should now follow the screen. You'll also see the Screen RGB icon (a coloured ring) in the tray; click **^** next to the clock if it's hidden.

> **RAM lights not changing?** OpenRGB needs the **PawnIO** driver to reach RAM. Install it from [pawnio.eu](https://pawnio.eu), restart, and RAM will work. Fans on motherboard headers work without it.

## The settings window

Open it from the **desktop icon**, by **clicking the tray icon**, or from **Start → Screen RGB Settings**. Every change applies instantly and is saved automatically. Close it whenever you like; your lights keep running and a notification reminds you of that.

- **Live preview:** what every fan, strip and RAM stick is showing right now.
- **Mode:** Screen, Static, Breathing, Rainbow, Wave, Cycle or Off, with colour pickers and a speed slider.
- **Brightness:** overall level, plus night dimming with your own times and night level.
- **Screen sync:** responsiveness, colour punch, lights-off on dark screens, a never-fully-dark floor, and updates per second.
- **Zones:** every fan header, strip and RAM stick, each with on/off, mapping, which part of the screen it follows, LEDs per fan, rotation, reverse, its own brightness, and **Calibrate**.
- **Advanced:** RAM control, automatic RAM re-detection, and stepping aside for OpenRGB.

## First-time setup: line your fans up (2 minutes)

Every fan is mounted differently, so tell Screen RGB how yours sit. Out of the box it assumes headers called `D_LED1` and `D_LED2` (the Gigabyte names) with 12 LEDs per fan; the settings window lists whatever your board actually has.

1. **Open the settings window** and scroll to **Zones**.
2. **Count the LEDs on one fan.** If you're not sure how many it has, run this in the app folder:
   ```
   .venv\Scripts\python.exe tools\devices.py count D_LED1
   ```
   Use your header's name from the Zones list. The LEDs light up in groups of 10 (red, green, blue, yellow…), and the last colour you see on **one fan** tells you its count. Enter that as **LEDs per fan**.
3. **Click Calibrate** on the header. Each fan now shows **red at the top, green on the right, blue at the bottom and yellow on the left**, according to the current settings.
4. **Drag Rotate** until red really is at the top of the fan. If green and yellow are swapped, flip **Reverse**. Changes show immediately; calibration stops by itself after a minute.
5. **Set "LEDs to drive (size)"** to at least LEDs per fan × number of fans. A larger number is harmless.

> **Fans on a splitter or hub** all receive the same signal, so they share one rotation. If some fans are mounted at a different angle (top fans vs front fans, say), line up the ones you look at most. Some fans also have an extra LED or two on a frame light bar; if your ring has, for example, 9 LEDs plus 1 bar segment, set **LEDs per fan to 9**. The extra LED still lights up.

## Using it

| You want to… | Do this |
|---|---|
| Change mode, colours or anything else | Open the settings window (desktop icon or tray icon) |
| Pause / resume | **Pause** in the settings window, or tray icon → right-click → **Pause** |
| Use OpenRGB's own manual colours | Just open OpenRGB. Screen RGB steps aside while its window is open, and takes over again when you close it. |
| Stop it completely | Tray icon → right-click → **Quit**, or Start menu → **Screen RGB Off** |
| Start it again | Desktop icon or Start menu → **Screen RGB** (it also starts at every login) |

## Settings file

Everything in the settings window is saved to `config.json` in the app folder (created on first run, never uploaded with the repo). You can edit it by hand while the app is stopped; per-zone settings live under `"zones"`, keyed by the zone name the settings window shows. A few options exist only in the file:

| Setting | Default | What it does |
|---|---|---|
| `dark_level` | `0.08` | How dark a pixel must be to count as black |
| `openrgb_path` | `""` | Use a different `OpenRGB.exe` (empty = the portable copy from the installer) |
| `ui_port` | `6750` | Local port of the settings window (it only answers on this PC) |

## Troubleshooting

- **Nothing lights up.** Check `screen_rgb.log` in the app folder. "could not connect to OpenRGB" usually means other RGB software has the controller, so close it.
- **My manual colours in OpenRGB don't stick.** Make sure **Step aside for OpenRGB** is on (Advanced). Or skip OpenRGB entirely and use **Static** mode.
- **Some fan LEDs stay dark.** Raise **LEDs to drive (size)** for that header.
- **Colours are on the wrong side of a fan.** Use **Calibrate**, then adjust **Rotate** and **Reverse**.
- **The pattern repeats too early or too late around a fan.** **LEDs per fan** is wrong. Count again (step 2 above).
- **One RAM stick is stuck on one colour after a restart.** Set **RGB RAM sticks you have** (Advanced). The app then re-detects automatically.
- **It doesn't start at login.** Open Task Scheduler, find the **Screen RGB** task, and check it's enabled.

## Uninstall

Double-click **`uninstall.cmd`**. It removes the tasks and the desktop and Start-menu shortcuts. To also delete the downloaded files (`.venv`, `OpenRGB`, `config.json`), run `uninstall.ps1 -RemoveFiles`. Then delete the folder.

## How it works (for the curious)

1. In Screen mode, every 1/20 s it grabs the screen through DXGI (`dxcam`) in the GPU's native BGRA format. It keeps only a 120×68 sample, so the full frame is never copied or converted.
2. For each LED it works out which part of the screen that LED "looks at": a direction from the centre for fan rings, a horizontal band for RAM, a column for horizontal strips.
3. In each area it picks the **dominant hue** (the colour bin with the most vivid pixels) rather than averaging, then smooths the change over time.
4. It sends the colours to [OpenRGB](https://openrgb.org/), which runs hidden as a local SDK server (`127.0.0.1:6742`, local only) and talks to the hardware.
5. The settings window (`settings_window.py`) is a native WebView2 window. It talks to the background app over a small local server on `127.0.0.1` that only answers this PC, checks the Host header, and requires a random token for every change.

## Credits and licence

- [OpenRGB](https://gitlab.com/CalcProgrammer1/OpenRGB) does the hardware work (GPL-2.0). It's downloaded by the installer, not included in this repo.
- Python libraries: openrgb-python, dxcam, mss, numpy, pystray, Pillow, pywebview.
- This project: MIT licence, see `LICENSE`.
