"""Render an effect as the room sees the tree (front view) to a PNG strip.

    python preview.py <effect> out.png [--frames 6] [--every 0.5] [--front 125]

Each panel is one moment; bulbs are drawn at their mapped positions, nearer
bulbs on top. Needs Pillow.
"""
import argparse
import json
import math
import os

from PIL import Image, ImageDraw

import tree

ap = argparse.ArgumentParser()
ap.add_argument("effect")
ap.add_argument("out")
ap.add_argument("--frames", type=int, default=6)
ap.add_argument("--every", type=float, default=0.5)
ap.add_argument("--front", type=float, default=125)
a = ap.parse_args()

with open(os.path.join(tree.HERE, "layouts.json")) as f:
    lay = json.load(f)
px = []
for spec in lay.values():
    for x, y, z in spec["coords"]:
        px.append(tree.Pixel(len(px), x, y, z))

F = math.radians(a.front)
fx, fz = math.cos(F), math.sin(F)
W, H = 260, 420
img = Image.new("RGB", (W * a.frames, H), (12, 12, 16))
d = ImageDraw.Draw(img)
fxobj = tree.EFFECTS[a.effect]()
t, dt, shot = 0.0, 0.04, 0
order = sorted(px, key=lambda p: p.x * fx + p.z * fz)   # far side first
while shot < a.frames:
    cols = fxobj.frame(px, t, dt)
    if t + 1e-9 >= shot * a.every:
        ox = shot * W
        for p in order:
            u = -p.x * fz + p.z * fx
            sx = ox + W / 2 + u * W * 0.45
            sy = H - 20 - p.y * (H - 40)
            c = tuple(int(max(0, min(255, v))) for v in cols[p.i])
            if max(c) < 4:
                c = (30, 30, 34)                 # unlit bulb
            d.ellipse((sx - 3, sy - 3, sx + 3, sy + 3), fill=c)
        d.text((ox + 6, 6), f"t={t:.1f}s", fill=(200, 200, 200))
        shot += 1
    t += dt
img.save(a.out)
print("saved", a.out)
