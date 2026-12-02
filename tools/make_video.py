# -*- coding: utf-8 -*-
"""生成 B 站投稿用的短视频（1920×1080 / 30fps / 无音轨，后期自己加 BGM）。

    python tools/make_video.py --repo-url "github.com/your-name/sms-forwarder-pc"

产物：
    release/视频/手机短信接收器-介绍.mp4
    release/视频/封面-16x9.png
"""
import argparse
import os
import shutil
import subprocess
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
W, H, FPS = 1920, 1080, 30
FONT_B = r"C:\Windows\Fonts\msyhbd.ttc"
FONT_R = r"C:\Windows\Fonts\msyh.ttc"

BG_TOP = (10, 14, 28)
BG_BOT = (19, 27, 50)
ACCENT = (47, 109, 246)
ACCENT_L = (86, 145, 255)
GREEN = (35, 192, 122)
TEXT = (240, 244, 255)
DIM = (150, 162, 192)
CARD = (24, 33, 56)
ORANGE = (255, 186, 92)
RED = (255, 108, 108)

REPO_URL = "github.com/your-name/sms-forwarder-pc"
_fonts = {}


def F(size, bold=True):
    key = (size, bold)
    if key not in _fonts:
        _fonts[key] = ImageFont.truetype(FONT_B if bold else FONT_R, size, index=0)
    return _fonts[key]


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def lerp(a, b, t):
    return a + (b - a) * t


def draw_text(frame, xy, s, size, fill=TEXT, bold=True, anchor="la", alpha=255):
    """带透明度的文字（先画到小图再合成，比整幅叠加快）。"""
    if alpha <= 0 or not s:
        return
    f = F(size, bold)
    alpha = int(max(0, min(255, alpha)))
    bx0, by0, bx1, by1 = f.getbbox(s, anchor=anchor)
    tw, th = bx1 - bx0, by1 - by0
    if tw <= 0 or th <= 0:
        return
    tile = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    ImageDraw.Draw(tile).text((-bx0, -by0), s, font=f, fill=fill + (alpha,), anchor=anchor)
    frame.alpha_composite(tile, (int(xy[0]) + bx0, int(xy[1]) + by0))


def make_bg():
    bg = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(bg)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)],
               fill=tuple(int(BG_TOP[i] + (BG_BOT[i] - BG_TOP[i]) * t) for i in range(3)))
    grid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid)
    for x in range(0, W, 96):
        gd.line([(x, 0), (x, H)], fill=(120, 150, 220, 12))
    for y in range(0, H, 96):
        gd.line([(0, y), (W, y)], fill=(120, 150, 220, 12))
    bg = Image.alpha_composite(bg.convert("RGBA"), grid)

    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g2 = ImageDraw.Draw(glow)
    g2.ellipse([-260, -380, 900, 420], fill=ACCENT + (46,))
    g2.ellipse([W - 700, H - 420, W + 300, H + 260], fill=GREEN + (30,))
    glow = glow.filter(ImageFilter.GaussianBlur(160))
    bg = Image.alpha_composite(bg, glow)
    return bg.convert("RGB")


def rounded(size, radius, color, outline=None, width=0):
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle(
        [0, 0, size[0] - 1, size[1] - 1], radius=radius, fill=color, outline=outline, width=width)
    return img


def shadowed(img, blur=34, offset=(0, 16), alpha=110):
    pad = blur * 2
    canvas = Image.new("RGBA", (img.width + pad * 2, img.height + pad * 2), (0, 0, 0, 0))
    sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    sd.rectangle([pad + offset[0], pad + offset[1], pad + offset[0] + img.width,
                  pad + offset[1] + img.height], fill=(0, 0, 0, alpha))
    sh = sh.filter(ImageFilter.GaussianBlur(blur))
    canvas = Image.alpha_composite(canvas, sh)
    canvas.paste(img, (pad, pad), img)
    return canvas


def paste_fade(frame, img, xy, alpha=1.0, shadow=True):
    """img 的左上角贴在 xy（不带阴影偏移的语义位置）。"""
    if alpha <= 0:
        return
    layer = shadowed(img) if shadow else img.copy()
    if alpha < 1:
        layer.putalpha(layer.getchannel("A").point(lambda v: int(v * alpha)))
    pad = (layer.width - img.width) // 2
    frame.alpha_composite(layer, (int(xy[0]) - pad, int(xy[1]) - pad))


def load_shot(path, height, fade=0):
    im = Image.open(path).convert("RGBA")
    w = int(im.width * height / im.height)
    out = round_img(im.resize((max(1, w), height), Image.LANCZOS), 18)
    return fade_bottom(out, fade) if fade else out


def fade_bottom(img, h=96):
    """底部渐隐，暗示界面还能往下滚，也避免硬切边。"""
    h = min(h, img.height // 3)
    mask = Image.new("L", img.size, 255)
    d = ImageDraw.Draw(mask)
    for i in range(h):
        d.line([(0, img.height - h + i), (img.width, img.height - h + i)],
               fill=int(255 * (1 - i / h)))
    out = img.copy()
    out.putalpha(ImageChops.multiply(out.getchannel("A"), mask))
    return out


def round_img(img, r):
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, img.width - 1, img.height - 1], radius=r, fill=255)
    out = img.copy()
    out.putalpha(mask)
    return out


def phone_frame(shot, pad=16, radius=44):
    """给手机截图套一层深色机身，看起来像个真手机。"""
    body = rounded((shot.width + pad * 2, shot.height + pad * 2), radius, (12, 17, 30, 255),
                   outline=(70, 86, 120, 200), width=2)
    body.paste(shot, (pad, pad), shot)
    d = ImageDraw.Draw(body)
    d.rounded_rectangle([(body.width - 90) // 2, 8, (body.width + 90) // 2, 16], radius=4, fill=(8, 11, 20, 255))
    return body


# ---------------------------------------------------------------- 场景
def scene_title(t, frame, dur):
    p = ease(t / 1.1)
    draw_text(frame, (W // 2, lerp(470, 402, p)), "把验证码，送到键盘边", 106, TEXT, True, "ma", 255 * p)
    p2 = ease((t - 0.5) / 1.0)
    draw_text(frame, (W // 2, 552), "手机短信接收器 · 电脑端", 50, ACCENT_L, True, "ma", 255 * p2)
    p3 = ease((t - 1.2) / 1.2)
    badges = [("纯局域网", GREEN), ("零第三方依赖", ACCENT_L), ("开源 MIT", ORANGE)]
    total = 3 * 292 + 2 * 28
    x0 = (W - total) // 2
    for i, (label, color) in enumerate(badges):
        if p3 <= 0:
            break
        chip = rounded((292, 62), 31, CARD + (235,), outline=color + (140,), width=2)
        ImageDraw.Draw(chip).text((146, 31), label, font=F(29, False), fill=color, anchor="mm")
        paste_fade(frame, chip, (x0 + i * 320, 646), p3, shadow=False)
    p4 = ease((t - 2.2) / 1.0)
    draw_text(frame, (W // 2, 790), "SmsForwarder  →  PC", 30, DIM, False, "ma", 255 * p4)


def scene_pain(t, frame, dur):
    p = ease(t / 0.7)
    draw_text(frame, (140, 160), "以前的流程", 44, DIM, True, "la", 255 * p)
    items = [("手机震了一下 →", "放下手头的事"),
             ("拿起手机 →", "在一堆通知里找那 6 位数字"),
             ("回到电脑 →", "一个个键敲进去")]
    for i, (a, b) in enumerate(items):
        ap = ease((t - 0.8 - i * 1.1) / 0.8)
        if ap <= 0:
            continue
        y = 316 + i * 148 + int(lerp(28, 0, ap))
        draw_text(frame, (140, y), a, 52, (206, 214, 235), True, "la", 255 * ap)
        draw_text(frame, (620, y + 8), b, 42, DIM, False, "la", 255 * ap)
    last = ease((t - 4.3) / 0.9)
    if last > 0:
        draw_text(frame, (140, 790), "一天 × 十几遍", 64, RED, True, "la", 255 * last)
        bar = rounded((max(1, int(620 * last)), 8), 4, RED + (210,))
        paste_fade(frame, bar, (140, 880), 1.0, shadow=False)


def scene_flow(t, frame, dur):
    p = ease(t / 0.7)
    draw_text(frame, (W // 2, 84), "它是怎么工作的", 54, TEXT, True, "ma", 255 * p)

    phone = phone_frame(load_shot(os.path.join(ROOT, "docs", "images", "smsf-channel.png"), 556))
    pc = load_shot(os.path.join(ROOT, "docs", "images", "ui-screenshot.png"), 588, fade=110)
    px, py = 205, 322
    cx = W - 205 - pc.width
    shot_alpha = ease((t - 0.3) / 0.9)
    paste_fade(frame, phone, (px, py), shot_alpha)
    paste_fade(frame, pc, (cx, py), shot_alpha)
    draw_text(frame, (px + phone.width // 2, 288), "手机 · SmsForwarder", 29, DIM, False, "mm", 255 * shot_alpha)
    draw_text(frame, (cx + pc.width // 2, 288), "电脑 · 接收器", 29, DIM, False, "mm", 255 * shot_alpha)

    x1 = px + phone.width + 36
    x2 = cx - 20
    y0 = py + 300
    dash = Image.new("RGBA", (x2 - x1, 20), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dash)
    for gx in range(0, x2 - x1, 32):
        dd.line([(gx, 10), (gx + 16, 10)], fill=ACCENT_L + (110,), width=4)
    paste_fade(frame, dash, (x1, y0 - 12), shot_alpha, shadow=False)
    draw_text(frame, ((x1 + x2) // 2, y0 - 64), "局域网 HTTP 推送", 27, DIM, False, "ma", 255 * shot_alpha)

    for k in range(3):
        ph = (t / 2.4 + k / 3) % 1.0
        if ph < 0.05 or ph > 0.95:
            continue
        dot = Image.new("RGBA", (60, 60), (0, 0, 0, 0))
        ImageDraw.Draw(dot).ellipse([18, 18, 42, 42], fill=ACCENT_L + (255,))
        dot = dot.filter(ImageFilter.GaussianBlur(7))
        ImageDraw.Draw(dot).ellipse([21, 21, 39, 39], fill=(255, 255, 255, 235))
        paste_fade(frame, dot, (lerp(x1 + 10, x2 - 10, ph), y0 - 30), 1.0, shadow=False)

    steps = [("①", "短信到达手机"), ("②", "规则触发 Webhook POST 到家"), ("③", "认出验证码 → 剪贴板 + 通知")]
    for i, (n, s) in enumerate(steps):
        sp = ease((t - 1.6 - i * 0.7) / 0.8)
        if sp <= 0:
            continue
        bx = 190 + i * 600
        draw_text(frame, (bx, 990), n, 32, ACCENT_L, True, "la", 255 * sp)
        draw_text(frame, (bx + 44, 996), s, 27, DIM, False, "la", 255 * sp)


def scene_features(t, frame, dur):
    p = ease(t / 0.6)
    draw_text(frame, (110, 104), "电脑这边，你只需要做一件事", 50, TEXT, True, "la", 255 * p)
    draw_text(frame, (110, 186), "Ctrl + V", 90, GREEN, True, "la", 255 * ease((t - 0.5) / 0.8))

    shot = load_shot(os.path.join(ROOT, "docs", "images", "ui-screenshot.png"), 790, fade=64)
    sx = W - 110 - shot.width
    ap = ease((t - 1.0) / 1.0)
    paste_fade(frame, shot, (sx, 150 + int(lerp(40, 0, ap))), ap)

    feats = [("验证码自动进剪贴板", "新短信一到，已经复制好了"),
             ("搜索 · 筛选 · 导出 CSV", "号码 / 内容 / 验证码都能搜"),
             ("托盘常驻，关窗也在收", "右键直接复制最新验证码")]
    for i, (title, sub) in enumerate(feats):
        fp = ease((t - 2.6 - i * 1.3) / 0.9)
        if fp <= 0:
            continue
        y = 380 + i * 186 + int(lerp(30, 0, fp))
        check = Image.new("RGBA", (60, 60), (0, 0, 0, 0))
        cd = ImageDraw.Draw(check)
        cd.ellipse([1, 1, 58, 58], fill=GREEN + (44,), outline=GREEN + (210,), width=2)
        cd.line([(16, 32), (26, 42), (45, 20)], fill=GREEN + (255,), width=4)
        paste_fade(frame, check, (124, y + 10), fp, shadow=False)
        draw_text(frame, (196, y), title, 40, TEXT, True, "la", 255 * fp)
        draw_text(frame, (196, y + 60), sub, 28, DIM, False, "la", 255 * fp)


def scene_opensource(t, frame, dur):
    p = ease(t / 0.7)
    draw_text(frame, (W // 2, 118), "开源 · 免费 · 拿走就用", 58, TEXT, True, "ma", 255 * p)

    cards = [("MIT 许可", "随便改、随便用，保留版权声明就行", ACCENT_L),
             ("一键打包 exe", "tools/build_exe.py，成品不需要装 Python", GREEN),
             ("手机端 APK 已附带", "SmsForwarder 3.5.0 通用版，填个地址就能用", ORANGE)]
    for i, (title, sub, color) in enumerate(cards):
        cp = ease((t - 0.6 - i * 0.7) / 0.8)
        if cp <= 0:
            continue
        y = 232 + i * 144 + int(lerp(26, 0, cp))
        card = rounded((1720, 112), 22, CARD + (235,), outline=(255, 255, 255, 20), width=1)
        cd = ImageDraw.Draw(card)
        cd.rounded_rectangle([0, 0, 7, 112], radius=3, fill=color + (230,))
        cd.text((42, 30), title, font=F(34, True), fill=TEXT)
        cd.text((42, 74), sub, font=F(25, False), fill=DIM)
        paste_fade(frame, card, (100, y), cp)

    rp = ease((t - 2.8) / 1.0)
    box = rounded((1180, 88), 44, (0, 0, 0, 0), outline=ACCENT_L + (190,), width=2)
    ImageDraw.Draw(box).text((590, 44), REPO_URL, font=F(36, True), fill=ACCENT_L, anchor="mm")
    paste_fade(frame, box, ((W - 1180) // 2, 770), rp, shadow=False)
    draw_text(frame, (W // 2, 900), "给个 Star 就是最大的鼓励 ★", 32, DIM, False, "ma", 255 * ease((t - 3.4) / 0.9))


def scene_cta(t, frame, dur):
    p = ease(t / 0.8)
    logo = Image.open(os.path.join(ROOT, "assets", "app.ico")).convert("RGBA")
    logo = logo.resize((180, 180), Image.LANCZOS)
    paste_fade(frame, logo, ((W - 180) // 2, 290), p, shadow=False)
    draw_text(frame, (W // 2, 540), "手机短信接收器", 74, TEXT, True, "ma", 255 * p)
    draw_text(frame, (W // 2, 636), "验证码，不该让你离开键盘", 40, DIM, False, "ma", 255 * ease((t - 0.6) / 0.8))
    q = ease((t - 1.2) / 0.9)
    draw_text(frame, (W // 2, 766), REPO_URL, 36, ACCENT_L, True, "ma", 255 * q)
    draw_text(frame, (W // 2, 830), "MIT License · 欢迎 issue / PR", 27, DIM, False, "ma", 255 * q)


SCENES = [
    (4.6, scene_title),
    (7.4, scene_pain),
    (11.4, scene_flow),
    (11.4, scene_features),
    (8.8, scene_opensource),
    (5.2, scene_cta),
]


def build(outdir):
    bg = make_bg()
    frames_dir = os.path.join(outdir, "_frames")
    shutil.rmtree(frames_dir, ignore_errors=True)
    os.makedirs(frames_dir, exist_ok=True)

    idx = 0
    for dur, fn in SCENES:
        n = int(round(dur * FPS))
        for i in range(n):
            t = i / FPS
            frame = bg.copy().convert("RGBA")
            fn(t, frame, dur)
            k = ease(min(1.0, t / 0.45, (dur - t) / 0.45))
            if k < 0.999:
                dark = Image.new("RGBA", (W, H), (6, 9, 18, int(255 * (1 - k))))
                frame = Image.alpha_composite(frame, dark)
            frame.convert("RGB").save(os.path.join(frames_dir, f"{idx:05d}.png"))
            idx += 1
    print(f"帧数 {idx}，时长 {idx / FPS:.1f}s")

    out_mp4 = os.path.join(outdir, "手机短信接收器-介绍.mp4")
    ff = shutil.which("ffmpeg")
    if not ff:
        import imageio_ffmpeg
        ff = imageio_ffmpeg.get_ffmpeg_exe()
    subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error",
                    "-framerate", str(FPS), "-i", os.path.join(frames_dir, "%05d.png"),
                    "-c:v", "libx264", "-preset", "medium", "-crf", "19",
                    "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_mp4], check=True)
    shutil.rmtree(frames_dir, ignore_errors=True)
    print("视频:", out_mp4, f"{os.path.getsize(out_mp4) / 1048576:.1f} MB")
    make_cover(os.path.join(outdir, "封面-16x9.png"))


def make_cover(path):
    bg = make_bg().resize((1600, 900), Image.LANCZOS).convert("RGBA")
    draw_text(bg, (80, 110), "把验证码", 100, TEXT, True, "la", 255)
    draw_text(bg, (80, 232), "送到键盘边", 100, GREEN, True, "la", 255)
    draw_text(bg, (84, 366), "手机短信接收器 · 电脑端 · 纯局域网 · 开源", 36, DIM, False, "la", 255)
    draw_text(bg, (84, 620), REPO_URL, 32, ACCENT_L, True, "la", 255)
    draw_text(bg, (84, 800), "SmsForwarder 一键配置", 28, DIM, False, "la", 255)
    shot = load_shot(os.path.join(ROOT, "docs", "images", "ui-screenshot.png"), 640)
    paste_fade(bg, shot, (1600 - shot.width - 64, 180), 1.0)
    bg.convert("RGB").save(path)
    print("封面:", path)


def main():
    global REPO_URL
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-url", default=REPO_URL)
    ap.add_argument("--out", default=os.path.join(ROOT, "release", "视频"))
    args = ap.parse_args()
    REPO_URL = args.repo_url.replace("https://", "").replace("http://", "").strip("/")
    os.makedirs(args.out, exist_ok=True)
    return build(args.out)


if __name__ == "__main__":
    sys.exit(main())
