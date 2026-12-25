#!/usr/bin/env python3
"""產生合成簡報畫面：3 頁簡報 + 游標移動，驗證 slide_watch 只存換頁。"""
import os
from PIL import Image, ImageDraw

OUT = os.path.join(os.path.dirname(__file__), "frames")
os.makedirs(OUT, exist_ok=True)

def slide(n, title, color, cursor=None):
    im = Image.new("RGB", (1280, 720), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 1280, 120], fill=color)
    d.text((60, 45), title, fill="white")
    for i in range(5):
        d.rectangle([60, 180 + i * 90, 60 + 300 + n * 120, 210 + i * 90],
                    fill=(220, 220, 220))
    if cursor:
        d.ellipse([cursor[0], cursor[1], cursor[0] + 14, cursor[1] + 14], fill="red")
    return im

frames = [
    slide(1, "Slide 1 Intro", (30, 60, 140)),
    slide(1, "Slide 1 Intro", (30, 60, 140), (400, 300)),   # 只有游標
    slide(1, "Slide 1 Intro", (30, 60, 140), (700, 500)),   # 只有游標
    slide(2, "Slide 2 Method", (20, 120, 70)),
    slide(2, "Slide 2 Method", (20, 120, 70)),
    slide(2, "Slide 2 Method", (20, 120, 70), (200, 200)),  # 只有游標
    slide(3, "Slide 3 Results", (150, 40, 40)),
    slide(3, "Slide 3 Results", (150, 40, 40)),
]
for i, f in enumerate(frames):
    f.save(os.path.join(OUT, f"{i:02d}.png"))
print(f"{len(frames)} frames -> {OUT}")
