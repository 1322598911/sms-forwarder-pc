# -*- coding: utf-8 -*-
"""生成应用图标 assets/app.ico（多尺寸，与界面 logo 同款：蓝底白信封）。

    python tools/make_icon.py
"""
import os
import sys

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "assets", "app.ico")
SIZES = [16, 24, 32, 48, 64, 128, 256]

TOP = (0x4F, 0x8C, 0xFF)      # 渐变亮蓝
BOTTOM = (0x2F, 0x6D, 0xF6)   # 渐变深蓝


def rounded_mask(size, radius):
    m = Image.new("L", (size * 4, size * 4), 0)
    d = ImageDraw.Draw(m)
    d.rounded_rectangle([0, 0, size * 4 - 1, size * 4 - 1], radius=radius * 4, fill=255)
    return m.resize((size, size), Image.LANCZOS)


def gradient(size):
    g = Image.new("RGB", (1, size))
    for y in range(size):
        t = y / max(1, size - 1)
        g.putpixel((0, y), tuple(int(TOP[i] + (BOTTOM[i] - TOP[i]) * t) for i in range(3)))
    return g.resize((size, size))


def draw_icon(size):
    S = size * 4  # 超采样，缩小后边缘更干净
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(gradient(S), (0, 0))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.22), fill=255)
    img.putalpha(mask)

    d = ImageDraw.Draw(img)
    # 信封：白色圆角矩形 + 两条斜线（封口）
    w, h = int(S * 0.62), int(S * 0.44)
    x0, y0 = (S - w) // 2, (S - h) // 2 + int(S * 0.02)
    x1, y1 = x0 + w, y0 + h
    lw = max(2, int(S * 0.035))
    d.rounded_rectangle([x0, y0, x1, y1], radius=int(S * 0.045), outline=(255, 255, 255, 255), width=lw)
    d.line([x0 + lw, y0 + lw, (x0 + x1) // 2, y0 + h // 2], fill=(255, 255, 255, 255), width=lw)
    d.line([x1 - lw, y0 + lw, (x0 + x1) // 2, y0 + h // 2], fill=(255, 255, 255, 255), width=lw)
    return img.resize((size, size), Image.LANCZOS)


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    frames = [draw_icon(s) for s in SIZES]
    frames[-1].save(OUT, format="ICO", sizes=[(s, s) for s in SIZES],
                    append_images=frames[:-1])
    print("生成图标:", OUT, os.path.getsize(OUT), "bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
