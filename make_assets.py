# -*- coding: utf-8 -*-
"""生成工具箱图标（PNG-embedded ICO）。"""
import math
from pathlib import Path
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
ICON = HERE / "skill_manager.ico"


def build_icon() -> Path:
    sizes = [16, 24, 32, 48, 64, 128, 256]
    S = 256
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # 圆角背板渐变（紫蓝）
    for y in range(S):
        t = y / S
        r = int(0x63 + (0x4F - 0x63) * t)
        g = int(0x66 + (0x46 - 0x66) * t)
        b = int(0xF1 + (0xE5 - 0xF1) * t)
        d.line([(0, y), (S, y)], fill=(r, g, b, 255))

    mask = Image.new("L", (S, S), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle([8, 8, S - 8, S - 8], radius=52, fill=255)
    img.putalpha(mask)

    d = ImageDraw.Draw(img)
    d.rounded_rectangle([44, 108, 212, 190], radius=14, fill=(255, 255, 255, 240))
    d.rounded_rectangle([40, 92, 216, 124], radius=12, fill=(255, 255, 255, 255))
    d.rounded_rectangle([104, 74, 152, 100], radius=10, outline=(255, 255, 255, 255), width=9)
    d.line([(128, 124), (128, 190)], fill=(79, 70, 229, 120), width=5)
    d.rounded_rectangle([118, 116, 138, 140], radius=5, fill=(245, 198, 60, 255))

    cx, cy, ro, ri = 196, 66, 30, 21
    pts = []
    for i in range(16):
        a = i * math.pi / 8 - math.pi / 2
        rr = ro if i % 2 == 0 else ri
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    d.polygon(pts, fill=(255, 214, 90, 255))
    d.ellipse([cx - 10, cy - 10, cx + 10, cy + 10], fill=(79, 70, 229, 255))

    img.save(ICON, format="ICO", sizes=[(s, s) for s in sizes])
    print("图标已生成:", ICON)
    return ICON


if __name__ == "__main__":
    build_icon()
