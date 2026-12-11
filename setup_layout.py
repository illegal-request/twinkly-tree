"""Find the Twinkly controllers on your network and save their 3D maps to layouts.json.

    python setup_layout.py              # find controllers automatically
    python setup_layout.py 10.0.0.5     # or name them yourself (one or more IPs)

Map the tree with the Twinkly app's camera scan first (3D mapping), so each
controller knows where its lights are. layouts.json is yours alone: it holds
your controllers' local addresses, and .gitignore keeps it out of git.
"""
import json
import os
import sys

import twinkly

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    hosts = sys.argv[1:] or [ip for ip, _ in twinkly.discover()]
    if not hosts:
        sys.exit("No Twinkly controllers found. Pass their IP addresses instead.")
    layouts = {}
    for ip in hosts:
        dev = twinkly.Twinkly(ip)
        lay = dev.layout()
        coords = [[c["x"], c["y"], c.get("z", 0.0)] for c in lay["coordinates"]]
        if lay.get("source") != "3d":
            print(f"  {ip}: layout is '{lay.get('source')}', not a 3D scan; effects may look flat")
        layouts[ip] = {"name": dev.info.get("device_name", ip), "coords": coords}
        print(f"  {ip}: {len(coords)} lights")
    with open(os.path.join(HERE, "layouts.json"), "w") as f:
        json.dump(layouts, f)
    print("Saved layouts.json")


if __name__ == "__main__":
    main()
