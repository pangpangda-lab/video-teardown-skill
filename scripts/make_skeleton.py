#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_skeleton.py — 从 probe.json 直接生成 teardown.json 骨架。

省积分设计：
  meta / shots 的 i-s-e / emotion 的明度与运动曲线 / segments 边界，
  这些机械字段全部由脚本填好。模型只需要补文字字段：
    meta 里的 title/author/publish/url
    verdict.headline + points
    segments 的 name/role/note
    shots 的 size/move/content（只填前 60 秒，后面用 shot_groups 概括）
    shot_groups / dimensions / formulas / bgm

用法:
    python3 scripts/make_skeleton.py --probe tmp/probe/probe.json --out teardown.json \
        --title "视频标题" --author "作者" --publish "2026-05-30 11:09" --url "https://..."

产出:
    teardown.json   —— 骨架，机械项已填，文字项留空待补
    skeleton.md     —— 待补清单，模型照这个填，不用自己推导结构
"""

import argparse
import json
import os

# 10 维固定模板（0 号是前置判断，排最前），模型只填 findings
DIM_TEMPLATE = [
    (0, "AI 参与度", "AI痕迹"),
    (1, "整体结构", "结构"),
    (2, "开场钩子", "钩子"),
    (3, "镜头语言", "镜头"),
    (4, "剪辑节奏", "节奏"),
    (5, "情绪曲线", "情绪"),
    (6, "声音设计", "声音"),
    (7, "文案与字幕", "文案"),
    (8, "视觉风格", "视觉"),
    (9, "可复用公式", "公式"),
]


def unp(a):
    """逗号串 -> 浮点列表"""
    if not a:
        return []
    if isinstance(a, list):
        return [float(x) for x in a]
    return [float(x) for x in str(a).split(",") if x.strip()]


def downsample(vals, src_step, dst_step):
    """按秒数降采样成均值，用于 emotion 曲线。"""
    if not vals:
        return []
    k = max(1, int(round(dst_step / src_step)))
    out = []
    for i in range(0, len(vals), k):
        chunk = vals[i: i + k]
        if chunk:
            out.append(round(sum(chunk) / len(chunk), 2))
    return out


def window_mean(vals, step, lo, hi):
    """取 [lo, hi) 区间在序列里的均值。"""
    if not vals:
        return None
    i0 = int(lo / step)
    i1 = min(int(hi / step), len(vals))
    if i1 <= i0:
        return None
    seg = vals[i0:i1]
    return sum(seg) / len(seg)


def suggest_narrative(p, dur, cuts, target):
    """用切点密度断崖 + 音频能量台阶 + 明度突变，给出"建议叙事段落边界"。

    segments_suggest 是机械等分（每块固定秒数），照抄会写成流水账。
    这里给一份按信号算出来的候选边界，每条附依据，供人工重划时参考：
      1. 30s 窗口统计切点数 / 音频能量均值 / 画面明度均值；
      2. 窗口交界处分别打分：切点密度突变 2 分、能量台阶 1.5 分、明度突变 1 分；
      3. 取分数最高的 target-1 个，相邻边界至少隔 15s；
      4. 边界吸附到 3 秒内最近的真实切点。
    仍需人工确认，但这比对着纯等分块凭空猜要省得多。
    """
    win = max(10.0, min(30.0, dur / 16.0))
    nwin = max(2, int(dur / win + 0.999))
    energy = unp(p["energy"]["values"]) if p.get("energy") else []
    e_step = p["energy"]["step"] if p.get("energy") else 1
    bright = unp(p["brightness"]["values"])
    b_step = p["brightness"]["step"]

    stats = []
    for i in range(nwin):
        lo, hi = i * win, min((i + 1) * win, dur)
        stats.append({
            "lo": lo, "hi": hi,
            "cuts": sum(1 for c in cuts if lo <= c < hi),
            "energy": window_mean(energy, e_step, lo, hi),
            "bright": window_mean(bright, b_step, lo, hi),
        })

    cands = []
    for i in range(1, nwin):
        a, b = stats[i - 1], stats[i]
        score, why = 0.0, []
        da, db = a["cuts"], b["cuts"]
        if da and db:
            r = db / da
            if r >= 1.8 or r <= 0.55:
                score += 2.0
                why.append(f"切点密度 {da}→{db}")
        elif (da == 0) != (db == 0):
            score += 1.2
            why.append(f"切点有无变化 {da}→{db}")
        if a["energy"] is not None and b["energy"] is not None:
            de = abs(b["energy"] - a["energy"])
            if de >= 0.8:
                score += 1.5
                why.append(f"音频能量 {a['energy']:.1f}→{b['energy']:.1f}")
        if a["bright"] is not None and b["bright"] is not None:
            dv = abs(b["bright"] - a["bright"])
            if dv >= 0.12:
                score += 1.0
                why.append(f"画面明度 {a['bright']:.2f}→{b['bright']:.2f}")
        if score > 0:
            cands.append({"t": b["lo"], "score": round(score, 1), "why": "；".join(why)})

    cands.sort(key=lambda x: -x["score"])
    picked = []
    for c in cands:
        if len(picked) >= target - 1:
            break
        if c["t"] < 10 or c["t"] > dur - 10:
            continue
        if any(abs(c["t"] - q["t"]) < 15 for q in picked):
            continue
        picked.append(c)
    picked.sort(key=lambda x: x["t"])

    # 补切：任何超过 dur/(target-2) 的长段，在段内补一个最高分候选，
    # 避免出现"第一段 90 秒"这种过于粗的切分（脚本无法细到字卡级别，但要保证粒度可控）
    thr = dur / max(2.0, target - 2)
    for _ in range(6):
        chosen = {id(c) for c in picked}
        pts = [0.0] + [c["t"] for c in picked] + [round(dur, 2)]
        cut_again = False
        for i in range(len(pts) - 1):
            if pts[i + 1] - pts[i] <= thr:
                continue
            inner = [c for c in cands
                     if id(c) not in chosen and pts[i] + 8 < c["t"] < pts[i + 1] - 8]
            if inner:
                picked.append(max(inner, key=lambda x: x["score"]))
                picked.sort(key=lambda x: x["t"])
                cut_again = True
                break
        if not cut_again:
            break

    bounds = [0.0]
    for c in picked:
        if cuts:
            near = min(cuts, key=lambda x: abs(x - c["t"]))
            if abs(near - c["t"]) <= 3:
                c["t"] = round(near, 2)
                c["why"] += "（已吸附至切点）"
        bounds.append(c["t"])
    bounds.append(round(dur, 2))

    segs = []
    for i in range(len(bounds) - 1):
        segs.append({
            "start": round(bounds[i], 2),
            "end": round(bounds[i + 1], 2),
            "basis": "起点" if i == 0 else picked[i - 1]["why"],
        })
    return segs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", required=True)
    ap.add_argument("--out", default="teardown.json")
    ap.add_argument("--title", default="")
    ap.add_argument("--author", default="")
    ap.add_argument("--publish", default="")
    ap.add_argument("--url", default="")
    ap.add_argument("--platform", default="")
    ap.add_argument("--emotion-step", type=int, default=5)
    ap.add_argument("--shot-fill-sec", type=float, default=60.0)
    a = ap.parse_args()

    p = json.load(open(a.probe, encoding="utf-8"))
    meta = p["meta"]
    dur = meta["duration"]
    cuts = unp(p["cuts"]["list"])

    # 镜头边界：0 + 切点 + 结尾
    bounds = [0.0] + [c for c in cuts if 0 < c < dur] + [dur]
    bounds = sorted(set(bounds))
    shots = []
    for i in range(len(bounds) - 1):
        s, e = bounds[i], bounds[i + 1]
        if e - s < 0.04:
            continue
        if s >= a.shot_fill_sec:
            break
        shots.append({"i": len(shots), "s": round(s, 2), "e": round(e, 2),
                      "size": "", "move": "", "content": ""})

    # emotion 曲线：明度和运动从 probe 转，情绪浓度待模型填
    es = a.emotion_step
    bright = downsample(unp(p["brightness"]["values"]), p["brightness"]["step"], es)
    motion = downsample(unp(p["motion"]["values"]), p["motion"]["step"], es)
    energy = None
    if p.get("energy"):
        energy = downsample(unp(p["energy"]["values"]), p["energy"]["step"], es)
    npts = int(dur // es) + 1
    bright = (bright + [0] * npts)[:npts]
    motion = (motion + [0] * npts)[:npts]
    emotion_series = [
        {"name": "画面明度", "color": "green", "unit": "", "values": bright},
        {"name": "运动量", "color": "blue", "unit": "", "values": motion},
    ]
    if energy:
        emotion_series.append({"name": "音频能量", "color": "accent", "unit": "/9", "values": energy})

    # 分段骨架
    segments = []
    for s in p.get("segments_suggest", []):
        segments.append({"name": "", "start": s["start"], "end": s["end"],
                         "role": "", "note": s["note"]})

    # 建议叙事边界：按时长定目标段数，按信号算边界
    if dur < 60:
        target = 3
    elif dur < 120:
        target = 4
    elif dur < 180:
        target = 5
    elif dur < 240:
        target = 6
    else:
        target = 7
    narr = suggest_narrative(p, dur, cuts, target)

    skel = {
        "meta": {
            "title": a.title,
            "subtitle": "",
            "author": a.author,
            "author_meta": "",
            "publish": a.publish,
            "duration": dur,
            "resolution": f'{meta["width"]}×{meta["height"]}',
            "fps": meta["fps"],
            "platform": a.platform,
            "url": a.url,
            "url_note": "",
            "analyzed": "",
            "stats": [],
        },
        "verdict": {"headline": "", "points": []},
        "segments": segments,
        "segments_suggest_narrative": narr,
        "shots_scope": {
            "from": 0.0,
            "to": round(shots[-1]["e"], 2) if shots else 0.0,
            "note": (f"shots 只覆盖前 {a.shot_fill_sec:.0f}s 内的 {len(shots)} 镜；"
                     f"全片检测到 {p['cuts']['count']} 个切点，其余部分用 shot_groups 概括，"
                     f"不要拿全片切点数当镜数用。"),
        },
        "emotion": {"step": es, "series": emotion_series, "markers": []},
        "shots": shots,
        "shot_groups": [],
        "dimensions": [{"no": n, "title": t, "tag": tg, "findings": []} for (n, t, tg) in DIM_TEMPLATE],
        "uncertain": [],
        "formulas": [],
        "bgm": {"identified": False, "title": "", "reason": "", "style": [], "keywords": []},
    }

    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(skel, f, ensure_ascii=False, indent=1)

    # 待补清单
    fill_sec = a.shot_fill_sec
    n_fill = sum(1 for s in shots if s["s"] < fill_sec)
    md = f"""# 待补清单

骨架已生成：`{a.out}`。机械字段不用动，只填下面这些。

## 机械事实（已填好，直接引用）

- 时长 {dur}s，{meta['width']}×{meta['height']}，{meta['fps']}fps，{"有" if meta['has_audio'] else "无"}音频，{meta['size_mb']}MB
- 检测到切点 {p['cuts']['count']} 个，密度 {p['cuts']['density_per_10s']}/10s
- 平均镜长 {p['cuts']['asl_mean']}s，中位 {p['cuts']['asl_median']}s，最长 {p['cuts']['longest_shot']}s
- 黑场 {len(p.get('black_spans') or [])} 处：{p.get('black_spans') or '无'}
- 已抽 {len(p.get('frames') or [])} 帧，拼图 {p.get('sheets')}

## 要你填的（按顺序）

1. **meta**：`title` `author` `publish` `url` `platform` `stats`（点赞/播放等）
2. **verdict**：一句话结论 + 3 条支撑，每条必须带时间点
3. **segments**：**先看 `segments_suggest_narrative`（按切点密度/音频能量/明度突变算出的建议边界，每段带依据），按它重划成 {target} 段左右**。
   下面 `segments` 里那 {len(segments)} 段是机械等分块，只当刻度尺用，**照抄会写成流水账**。
   边界优先用建议值，仍需按画面内容确认；`name` 要具体（「开场初遇」而不是「第一部分」），`role` 用钩子/铺垫/展开/转折/高潮/收尾。
4. **shots**：只填前 {fill_sec:.0f} 秒内的 {n_fill} 镜的 `size`（景别）`move`（运镜）`content`（画面内容）。
   全片检测到 {p['cuts']['count']} 个切点，但 `shots` 只覆盖前 {fill_sec:.0f} 秒（见 `shots_scope`），**两个数不是一回事，不要把切点数当镜数**。
   {fill_sec:.0f} 秒之后改用 `shot_groups` 概括，不要重复填进 shots
5. **shot_groups**：`[{{"range": "63.6–100.0s（第 54–77 镜）", "desc": "..."}}]`
6. **dimensions**：10 个维度（0 号 AI 参与度排最前，先判档再填其余），每个 `findings` 填 `[{{"t": "0–27.2s", "text": "...", "ev": "measured"}}]`
   0 号第一条固定是档位：`[{{"t": "0–<全片时长>s", "text": "档位=人工为主 / 人机混合 / AI 主导，依据：..."}}]`，判据见 `references/ai-trace-rules.md`
   `ev` 每条必填：`measured`=脚本算出来的数值 ｜ `seen`=拼图上直接看到的 ｜ `inferred`=从数据推出来的 ｜ `unknown`=判不出来。算不出来的别硬标 measured。
7. **uncertain**：拿不准的单独列 `[{{"t": 17.2, "what": "疑似切点", "why": "前后 0.5s 画面仍然匹配"}}]`；误检边界、证据不够的结论都写进来，没有就留 `[]`
8. **formulas**：2–4 条 `[{{"name": "...", "detail": "...", "why": "..."}}]`
9. **bgm**：识别不出就 `identified: false` + `reason` + `style` + `keywords`，**禁止编曲名**
10. **emotion.markers**：可选，标出关键时间点如 `[{{"t": 41.0, "label": "频闪双切"}}]`

## 填完跑

```
python3 scripts/build_report.py --data {a.out} --out report.html
```
"""
    mdpath = os.path.splitext(a.out)[0] + "_skeleton.md"
    with open(mdpath, "w", encoding="utf-8") as f:
        f.write(md)

    print(json.dumps({
        "ok": True,
        "out": a.out,
        "checklist": mdpath,
        "shots_total": len(shots),
        "shots_to_fill": n_fill,
        "segments": len(segments),
        "emotion_points": npts,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
