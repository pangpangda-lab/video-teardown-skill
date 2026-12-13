#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
first_shots.py — 给「前 N 秒逐镜填写」准备密集帧。

probe_video.py 的抽帧是全片均匀分布的，一条 8 分钟视频只会落到前 60 秒 3 帧，
但 make_skeleton.py 要求逐镜填前 60 秒的 20 多个镜头，帧不够就会靠猜。

本脚本读 teardown.json 里的 shots，按每个镜头的**中点**抽一帧，
拼成 3×3 九宫格（每格带镜号和秒数），直接读图就能逐镜填 size/move/content。

用法:
    python3 scripts/first_shots.py --src tmp/src.mp4 --data teardown.json --out tmp/first60

输出:
    tmp/first60/sheet60_1.jpg … sheet60_N.jpg
    tmp/first60/frames/s00_0.95.jpg …
"""
import argparse
import json
import os
import subprocess
import sys

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    sys.exit("需要 Pillow：pip install pillow")

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def load_font(size):
    for p in FONT_CANDIDATES:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def grab(src, t, dst):
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", src,
         "-frames:v", "1", "-q:v", "2", dst],
        check=True,
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="视频文件")
    ap.add_argument("--data", default="teardown.json", help="含 shots 的拆解 json")
    ap.add_argument("--out", default="tmp/first60", help="输出目录")
    ap.add_argument("--per-sheet", type=int, default=9, help="每张拼图几格，默认 9")
    ap.add_argument("--cell", type=int, default=400, help="单格宽度，默认 400")
    ap.add_argument("--range", default="", help="只抽该秒数区间，格式 起-止，如 92-232；不依赖 shots，按 --step 间隔抽")
    ap.add_argument("--step", type=float, default=8.0, help="--range 模式下的抽帧间隔秒数，默认 8")
    ap.add_argument("--cap", type=int, default=36, help="--range 模式最多抽几帧，默认 36")
    ap.add_argument("--shots", default="", help="只抽指定镜号，逗号分隔，如 11,12,13")
    args = ap.parse_args()

    data = json.load(open(args.data, encoding="utf-8"))
    shots = data.get("shots") or []
    if not shots:
        sys.exit("teardown.json 里没有 shots，先跑 make_skeleton.py")

    os.makedirs(os.path.join(args.out, "frames"), exist_ok=True)
    items = []

    if args.range:
        # 区间模式：不依赖 shots。shots 通常只覆盖前 60 秒，
        # 而信息核心段（实验、演示、报告）往往在 90 秒之后。
        try:
            r0, r1 = [float(x) for x in args.range.split("-")]
        except ValueError:
            sys.exit("--range 格式应为 起-止（秒），例如 92-232")
        span = max(0.5, r1 - r0)
        step = args.step if args.step > 0 else span / args.cap
        n = min(args.cap, max(1, int(span / step + 0.999)))
        step = span / n
        for j in range(n):
            t = r0 + step * (j + 0.5)
            path = os.path.join(args.out, "frames", f"r{j:02d}_{t:.2f}.jpg")
            grab(args.src, t, path)
            items.append((path, "", t))
        print(f"区间模式 {r0:g}–{r1:g}s，抽帧 {len(items)} 张（间隔 {step:.1f}s）")
    else:
        want = set()
        if args.shots:
            try:
                want = {int(x) for x in args.shots.replace(" ", "").split(",") if x}
            except ValueError:
                sys.exit("--shots 格式应为逗号分隔的镜号，例如 11,12,13")
        for s in shots:
            if want and s["i"] not in want:
                continue
            mid = (float(s["s"]) + float(s["e"])) / 2
            path = os.path.join(args.out, "frames", f"s{s['i']:02d}_{mid:.2f}.jpg")
            grab(args.src, mid, path)
            items.append((path, f"#{s['i']}", mid))
        print(f"抽帧 {len(items)} 张")

    cols = 3
    cw = args.cell
    ch = int(cw * 0.75)
    font = load_font(22)
    page = 0
    for start in range(0, len(items), args.per_sheet):
        chunk = items[start:start + args.per_sheet]
        rows = (len(chunk) + cols - 1) // cols
        sheet = Image.new("RGB", (cw * cols, ch * rows), (18, 18, 18))
        draw = ImageDraw.Draw(sheet)
        for idx, (fp, i, t) in enumerate(chunk):
            im = Image.open(fp).convert("RGB").resize((cw, ch))
            x, y = (idx % cols) * cw, (idx // cols) * ch
            sheet.paste(im, (x, y))
            draw.rectangle([x, y, x + cw, y + 26], fill=(0, 0, 0))
            label = f"{i} {t:.1f}s" if i else f"{t:.1f}s"
            draw.text((x + 6, y + 3), label, fill=(255, 220, 0), font=font)
        page += 1
        out = os.path.join(args.out, f"sheet60_{page}.jpg")
        sheet.save(out, quality=88)
        print(out)


if __name__ == "__main__":
    main()
