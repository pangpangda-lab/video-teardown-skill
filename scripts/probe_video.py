#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""probe_video.py — 一条命令算完视频的所有机械指标，输出紧凑摘要 + 抽帧拼图。

省积分设计：
  模型只看 probe.json（约 3-6 KB）+ N 张九宫格拼图，不再读原始 ffmpeg 输出、
  不再逐帧看单图。机械项（时长/镜数/切点/密度/ASL/明度/能量/分段）全部由脚本算好，
  模型只负责判读（景别、运镜、内容、情绪、可复用公式）。

用法:
    python3 scripts/probe_video.py --src tmp/src.mp4 --out tmp --max-frames 18

产出:
    <out>/probe.json     紧凑摘要，喂给模型
    <out>/sheet_1.jpg    九宫格拼图（右上角标 镜号 + 时间），9 格一张
    <out>/sheet_2.jpg    ...
    <out>/frames/f_xxx.jpg  单帧原件（需要放大核对时才读）

参数:
    --max-frames N   抽帧上限，默认 18（省积分档）；精细拆解可传 27
    --merge-sheet K  每张拼图放几格，默认 9
"""

import argparse
import json
import os
import shutil
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw

# ────────────────────────── 基础工具 ──────────────────────────


def run(cmd, **kw):
    return subprocess.run(cmd, shell=isinstance(cmd, str), capture_output=True, **kw)


def need(bin_name):
    if shutil.which(bin_name) is None:
        sys.exit(f"缺少依赖: {bin_name}，请先安装 ffmpeg")


def ffprobe_meta(src):
    r = run([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration,size,bit_rate",
        "-show_entries", "stream=codec_type,width,height,r_frame_rate,codec_name",
        "-of", "json", src,
    ])
    if r.returncode != 0:
        sys.exit("ffprobe 失败: " + r.stderr.decode("utf-8", "replace")[:400])
    info = json.loads(r.stdout.decode("utf-8", "replace"))
    fmt = info.get("format", {})
    meta = {
        "duration": round(float(fmt.get("duration") or 0), 1),
        "size_mb": round(float(fmt.get("size") or 0) / 1048576, 1),
        "width": None, "height": None, "fps": None,
        "vcodec": None, "has_audio": False,
    }
    for st in info.get("streams", []):
        if st.get("codec_type") == "video" and meta["width"] is None:
            meta["width"] = st.get("width")
            meta["height"] = st.get("height")
            meta["vcodec"] = st.get("codec_name")
            num, _, den = (st.get("r_frame_rate") or "0/1").partition("/")
            try:
                meta["fps"] = round(float(num) / float(den or 1), 2)
            except Exception:
                meta["fps"] = None
        elif st.get("codec_type") == "audio":
            meta["has_audio"] = True
    if not meta["duration"]:
        sys.exit("读不到时长，源文件可能损坏")
    return meta


def detect_cuts(src, threshold=0.30):
    """返回切点时间列表（秒）。预缩到 320 宽加速，metadata 打到 stdout。"""
    vf = f"scale=320:-1,select=gt(scene\\,{threshold}),metadata=print:file=-"
    r = run(["ffmpeg", "-hide_banner", "-i", src, "-vf", vf, "-an", "-f", "null", "-"])
    out = (r.stdout or b"").decode("utf-8", "replace")
    cuts = []
    for line in out.splitlines():
        if "pts_time:" not in line:
            continue
        try:
            t = float(line.split("pts_time:", 1)[1].split()[0])
        except (ValueError, IndexError):
            continue
        if t > 0.05:
            cuts.append(round(t, 2))
    return sorted(set(cuts))


def detect_black(src):
    r = run([
        "ffmpeg", "-hide_banner", "-i", src,
        "-vf", "blackdetect=d=0.05:pix_th=0.10", "-an", "-f", "null", "-",
    ])
    out = r.stderr.decode("utf-8", "replace")
    spans = []
    for line in out.splitlines():
        if "black_start:" not in line:
            continue
        d = {}
        for seg in line.split():
            if ":" in seg:
                k, _, v = seg.partition(":")
                d[k] = v
        try:
            spans.append([round(float(d["black_start"]), 2), round(float(d["black_end"]), 2)])
        except Exception:
            pass
    return spans


def audio_energy(src, step=0.5):
    """按 step 秒算 RMS，量化到 0-9。无音频返回 None。"""
    r = run([
        "ffmpeg", "-v", "error", "-i", src, "-ac", "1", "-ar", "16000",
        "-f", "f32le", "-",
    ])
    buf = r.stdout
    if not buf:
        return None
    a = np.frombuffer(buf, dtype=np.float32)
    if a.size == 0:
        return None
    win = int(16000 * step)
    n = a.size // win
    if n == 0:
        return None
    a = a[: n * win].reshape(n, win)
    rms = np.sqrt((a ** 2).mean(axis=1))
    peak = rms.max()
    if peak <= 0:
        return [0] * n
    norm = rms / peak
    return [int(round(v * 9)) for v in norm.tolist()]


def visual_series(src, fps=4, w=64, h=36):
    """一次解码同时拿到逐帧明度和帧间运动量。返回 (brightness, motion)，采样间隔 1/fps 秒。"""
    r = run([
        "ffmpeg", "-v", "error", "-i", src,
        "-vf", f"fps={fps},scale={w}:{h}", "-pix_fmt", "gray",
        "-f", "rawvideo", "-",
    ])
    buf = r.stdout
    frame = w * h
    if not buf or len(buf) < frame:
        return None, None
    n = len(buf) // frame
    a = np.frombuffer(buf[: n * frame], dtype=np.uint8).reshape(n, frame)
    bright = [round(float(v), 2) for v in (a.mean(axis=1) / 255.0).tolist()]
    if n < 2:
        return bright, None
    d = np.abs(np.diff(a.astype(np.int16), axis=0)).mean(axis=1) / 255.0
    motion = [round(float(v), 3) for v in d.tolist()]
    return bright, motion


# ────────────────────────── 分段建议 ──────────────────────────


def pack(vals, dec=2):
    """数值序列压成逗号串，JSON 体积和 token 都砍一半以上。"""
    if not vals:
        return None
    out = []
    for v in vals:
        if isinstance(v, float):
            out.append(f"{round(v, dec):g}")
        else:
            out.append(str(v))
    return ",".join(out)


def suggest_segments(meta, cuts, energy, duration):
    """按切点密度 + 音频能量突变给出粗分段，供模型校正（不是最终答案）。"""
    if not cuts:
        return []
    seg_len = 30.0
    nseg = max(1, int(round(duration / seg_len)))
    edges = [round(i * duration / nseg, 1) for i in range(nseg + 1)]
    segs = []
    for i in range(nseg):
        s, e = edges[i], edges[i + 1]
        inside = [c for c in cuts if s <= c < e]
        dens = round(len(inside) / max(0.1, e - s) * 10, 1)
        note = f"{len(inside)} 个切点，密度 {dens}/10s"
        if energy:
            step = 0.5
            i0, i1 = int(s / step), min(int(e / step), len(energy))
            if i1 > i0:
                seg_e = energy[i0:i1]
                note += f"，能量 {min(seg_e)}–{max(seg_e)}（0-9）"
        segs.append({"start": s, "end": e, "cuts_inside": len(inside), "density_10s": dens, "note": note})
    return segs


def pick_frame_times(cuts, duration, max_frames, focus=None):
    """按信息密度分配抽帧预算，不做均匀分布。

    均匀抽帧的问题：长视频里帧会被均摊到"几乎没变化"的长镜上，而剪得最碎、
    信息最密的地方反而抽不到几帧。10 分钟视频 27 帧 = 每 22 秒一帧，
    口播类的关键信息全在字幕卡上，这样必然漏。

    改成：
      1. 每 30s 一个窗口；
      2. 每窗口先保底 1 帧（全片覆盖，长镜不会被丢）；
      3. 剩余帧按窗口内切点数加权分配（剪得越碎给得越多）；
      4. focus=(起, 止) 时该区间权重 ×2，用于给实验段/信息核心段额外加密；
      5. 帧位置在窗口内等相位取，再吸附到最近的真实切点。
    """
    if max_frames <= 0:
        return []
    win = 30.0
    nwin = max(1, int(duration / win + 0.999))
    wins = []
    for i in range(nwin):
        lo, hi = i * win, min((i + 1) * win, duration)
        wins.append({"lo": lo, "hi": hi, "cuts": [c for c in cuts if lo <= c < hi]})

    if max_frames <= nwin:
        step = nwin / max_frames
        out = []
        for i in range(max_frames):
            w = wins[min(nwin - 1, int(i * step))]
            out.append(round(min(duration - 0.2, (w["lo"] + w["hi"]) / 2), 2))
        return out

    weights = []
    for w in wins:
        wt = 1.0 + len(w["cuts"])
        if focus and not (w["hi"] <= focus[0] or w["lo"] >= focus[1]):
            wt *= 2.0
        weights.append(wt)

    budget = [1] * nwin
    rest = max_frames - nwin
    total = sum(weights) or 1.0
    raw = [rest * wt / total for wt in weights]
    for i, x in enumerate(raw):
        budget[i] += int(x)
    left = max_frames - sum(budget)
    if left > 0:
        order = sorted(range(nwin), key=lambda i: -(raw[i] - int(raw[i])))
        for i in order[:left]:
            budget[i] += 1

    times = []
    for w, k in zip(wins, budget):
        span = max(0.1, w["hi"] - w["lo"])
        for j in range(k):
            pos = w["lo"] + span * (j + 0.5) / k
            cand = w["cuts"]
            t = min(cand, key=lambda x: abs(x - pos)) if cand else pos
            t = max(0.0, min(duration - 0.2, round(t, 2)))
            if not times or abs(t - times[-1]) > 0.3:
                times.append(t)
    return times[:max_frames]


# ────────────────────────── 抽帧 + 拼图 ──────────────────────────


def grab_frame(src, t, out_path):
    r = run([
        "ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", src,
        "-frames:v", "1", "-q:v", "3", "-y", out_path,
    ])
    return os.path.exists(out_path) and os.path.getsize(out_path) > 0


def build_sheet(items, out_path, cols=3, cell_w=440):
    """items: [(t, idx, path)]，画成带标签的九宫格。"""
    if not items:
        return False
    cell_h = int(cell_w * 9 / 16)
    rows = (len(items) + cols - 1) // cols
    pad = 4
    lab = 22
    W = cols * cell_w + pad * (cols + 1)
    H = rows * (cell_h + lab) + pad * (rows + 1)
    sheet = Image.new("RGB", (W, H), (18, 18, 20))
    draw = ImageDraw.Draw(sheet)
    for i, (t, idx, path) in enumerate(items):
        r, c = divmod(i, cols)
        x = pad + c * (cell_w + pad)
        y = pad + r * (cell_h + lab + pad)
        draw.text((x + 2, y + 4), f"#{idx}  {t:.1f}s", fill=(240, 220, 180))
        try:
            im = Image.open(path).convert("RGB").resize((cell_w, cell_h))
            sheet.paste(im, (x, y + lab))
        except Exception:
            draw.rectangle([x, y + lab, x + cell_w, y + lab + cell_h], fill=(60, 60, 60))
    sheet.save(out_path, quality=82)
    return True


# ────────────────────────── 主流程 ──────────────────────────


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", default="tmp")
    ap.add_argument("--max-frames", type=int, default=18)
    ap.add_argument("--focus", default="", help="给指定区间加权抽帧，格式 起-止（秒），如 92-232")
    ap.add_argument("--merge-sheet", type=int, default=9)
    ap.add_argument("--scene", type=float, default=0.30)
    a = ap.parse_args()

    need("ffmpeg")
    need("ffprobe")
    if not os.path.isfile(a.src):
        sys.exit("源文件不存在: " + a.src)

    os.makedirs(a.out, exist_ok=True)
    fdir = os.path.join(a.out, "frames")
    os.makedirs(fdir, exist_ok=True)

    meta = ffprobe_meta(a.src)
    dur = meta["duration"]

    cuts = detect_cuts(a.src, a.scene)
    black = detect_black(a.src)
    energy = audio_energy(a.src) if meta["has_audio"] else None
    bright, motion = visual_series(a.src, fps=4)

    # 镜头时长统计
    bounds = [0.0] + cuts + [dur]
    lens = [round(bounds[i + 1] - bounds[i], 2) for i in range(len(bounds) - 1)]
    lens_pos = [x for x in lens if x > 0.05]
    asl_mean = round(float(np.mean(lens_pos)), 2) if lens_pos else None
    asl_med = round(float(np.median(lens_pos)), 2) if lens_pos else None
    density = round(len(cuts) / max(0.1, dur) * 10, 1)

    focus = None
    if a.focus:
        try:
            fx, fy = a.focus.split("-")
            focus = (float(fx), float(fy))
        except ValueError:
            sys.exit("--focus 格式应为 起-止（秒），例如 92-232")

    times = pick_frame_times(cuts, dur, a.max_frames, focus)
    items = []
    for i, t in enumerate(times):
        p = os.path.join(fdir, f"f_{i:02d}_{t:07.2f}.jpg")
        if grab_frame(a.src, t, p):
            items.append((t, i, p))

    sheets = []
    k = max(1, a.merge_sheet)
    for si in range(0, len(items), k):
        sp = os.path.join(a.out, f"sheet_{si // k + 1}.jpg")
        if build_sheet(items[si: si + k], sp):
            sheets.append(sp)

    probe = {
        "meta": meta,
        "cuts": {
            "count": len(cuts),
            "density_per_10s": density,
            "asl_mean": asl_mean,
            "asl_median": asl_med,
            "longest_shot": max(lens_pos) if lens_pos else None,
            "shortest_shot": min(lens_pos) if lens_pos else None,
            "list": pack(cuts[:300]),
            "truncated": len(cuts) > 300,
        },
        "black_spans": black,
        "energy": {"step": 0.5, "scale": "0-9 相对峰值", "values": pack(energy)} if energy else None,
        "brightness": {"step": 0.25, "scale": "0-1 帧均亮度", "values": pack(bright)},
        "motion": {"step": 0.25, "scale": "0-1 帧间差", "values": pack(motion, 3)},
        "segments_suggest": suggest_segments(meta, cuts, energy, dur),
        "frames": [{"i": i, "t": t, "file": os.path.basename(p)} for (t, i, p) in items],
        "sheets": [os.path.basename(s) for s in sheets],
        "how_to_use": (
            "机械项已算完，不要重跑。读本文件 + sheets 拼图即可判读："
            "景别/运镜/内容看拼图；结构边界用 segments_suggest 校正；"
            "情绪曲线用 brightness + energy 的逗号串（按 step 切分）交叉；卡点用 cuts.list 逗号串做网格拟合。"
            "只在需要放大某个画面细节时才去读 frames/ 里的单帧。"
        ),
    }
    jp = os.path.join(a.out, "probe.json")
    with open(jp, "w", encoding="utf-8") as f:
        json.dump(probe, f, ensure_ascii=False, indent=1)

    size = os.path.getsize(jp)
    print(json.dumps({
        "ok": True,
        "probe": jp,
        "probe_kb": round(size / 1024, 1),
        "duration": dur,
        "cuts": len(cuts),
        "frames": len(items),
        "sheets": probe["sheets"],
        "has_audio": meta["has_audio"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
