"""Helper for first-time setup.

  python tools\\devices.py list          show every RGB device and zone OpenRGB found
  python tools\\devices.py count ZONE    light ZONE in colour groups of 10 so you can
                                         see how many LEDs your fans really have

Pause Screen RGB first (tray icon > Pause), otherwise it repaints over the test.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import screen_rgb as app  # noqa: E402
from openrgb.utils import RGBColor  # noqa: E402

GROUPS = [("red", (255, 0, 0)), ("green", (0, 255, 0)), ("blue", (0, 0, 255)),
          ("yellow", (255, 255, 0)), ("cyan", (0, 255, 255)), ("pink", (255, 0, 255)),
          ("white", (255, 255, 255)), ("orange", (255, 100, 0)), ("purple", (120, 0, 255)),
          ("mint", (0, 255, 120))]


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("list", "count"):
        print(__doc__)
        return
    client = app.ensure_openrgb()
    if sys.argv[1] == "list":
        for d in client.devices:
            print(f"\n{d.name}  ({len(d.leds)} LEDs)")
            for z in d.zones:
                print(f"    zone {z.name!r:24} {len(z.leds):4} LEDs")
        print("\nZones with many LEDs on a motherboard are usually ARGB headers (fans / strips).\n"
              "Set them up in the settings window under Zones (mapping 'ring' for fans).")
        return
    if len(sys.argv) < 3:
        print("usage: devices.py count ZONE_NAME   (see `devices.py list`)")
        return
    name = sys.argv[2]
    for d in client.devices:
        for z in d.zones:
            if z.name == name:
                z.resize(100)
                client.update()
                d.set_mode("Direct")
                zone = next(zz for zz in client.devices[d.id].zones if zz.name == name)
                zone.set_colors([RGBColor(*GROUPS[i // 10][1]) for i in range(len(zone.leds))])
                print(f"{name} now shows LEDs in groups of 10:")
                for i, (label, _) in enumerate(GROUPS):
                    print(f"   LEDs {i * 10 + 1:3}-{i * 10 + 10:3}: {label}")
                print("\nThe last colour you can see tells you roughly how many LEDs there are.\n"
                      "Count the LEDs of the last colour on ONE fan for the exact number.")
                return
    print(f"zone {name!r} not found - run `devices.py list`")


if __name__ == "__main__":
    main()
