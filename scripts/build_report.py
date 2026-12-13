#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_report.py — 把 video-teardown 的结构化拆解数据渲染成单文件 HTML 报告。

用法:
    python3 build_report.py --data teardown.json --out report.html

数据结构（JSON，全部字段除标注"可选"外均为必填）:

{
  "meta": {
    "title": "视频标题原文",
    "subtitle": "一句话定性（可选）",
    "author": "作者名",
    "author_meta": "粉丝量 / 获赞（可选）",
    "publish": "2026-05-30 11:09",
    "duration": 162.4,
    "resolution": "1280×720",
    "fps": 30,
    "platform": "抖音",
    "url": "https://...",
    "url_note": "分析源说明（可选，如"分析源为B站同源投稿，平台水印不同"）",
    "analyzed": "2026-11-03",
    "stats": [{"label": "点赞", "value": "19.3万"}]
  },
  "verdict": {
    "headline": "一句话核心结论",
    "points": ["支撑结论 1（必须带时间点）", "..."]
  },
  "segments": [
    {"name": "开场初遇", "start": 0, "end": 27.2, "role": "钩子+铺垫", "note": "..."}
  ],
  "emotion": {
    "step": 10,
    "series": [
      {"name": "情绪浓度", "color": "accent", "unit": "/10", "values": [6,7,...]},
      {"name": "画面明度", "color": "green", "unit": "", "values": [0.43,...]}
    ],
    "markers": [{"t": 41.0, "label": "频闪双切"}]
  },
  "shots": [
    {"i": 0, "s": 0.0, "e": 0.63, "size": "特写", "move": "固定", "content": "..."}
  ],
  "shot_groups": [
    {"range": "63.6–100.0s（第 54–77 镜）", "desc": "..."}
  ],
  "dimensions": [
    {"no": 1, "title": "整体结构", "tag": "结构",
     "findings": [{"t": "0–27.2s", "text": "..."}],
     "table": {"head": ["段落", "秒数"], "rows": [["开场", "27.2"]]}   // 可选
    }
  ],
  "formulas": [{"name": "公式名", "detail": "具体做法", "why": "为什么有效"}],
  "bgm": {
    "identified": false,
    "title": "未能识别具体曲目",
    "reason": "...",
    "style": ["..."],
    "keywords": ["..."],
    "refs": [{"name": "曲名 / 艺人", "note": "同风格参考，非本片 BGM"}]
  },
  "sources": [{"name": "来源名", "url": "https://..."}],
  "method": ["方法说明 1", "..."]
}
"""

import argparse
import html
import json
import math
import re
import sys

# ---------------------------------------------------------------- 设计 token
PALETTE = {
    "accent": "#ff9ec7",   # 樱花粉：主强调、情绪曲线
    "green": "#7ee08a",    # 方块绿：数据辅助
    "blue": "#7fb2ff",
    "amber": "#ffc47a",
    "violet": "#b39dff",
    "mute": "#3a3a46",
}

SIZE_COLOR = {
    "大特写": PALETTE["accent"],
    "特写": "#ff8fb8",
    "近景": PALETTE["amber"],
    "中景": PALETTE["green"],
    "全景": PALETTE["blue"],
    "远景": "#5f9ae0",
    "黑场": PALETTE["mute"],
}

CSS = """
:root{
  --canvas:#0d0e12;
  --surface:#15161c;
  --surface-2:#1b1d25;
  --line:#2a2c36;
  --ink:#eef0f5;
  --ink-2:#a8adbd;
  --ink-3:#6f7484;
  --accent:#ff9ec7;
  --accent-ink:#2a0f1c;
  --green:#7ee08a;
  --blue:#7fb2ff;
  --amber:#ffc47a;
  --violet:#b39dff;
  --radius:14px;
  --radius-sm:8px;
  --pad:clamp(16px,4vw,40px);
  --gap:clamp(14px,2.4vw,26px);
  --font: system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
  --mono: ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{
  margin:0;background:var(--canvas);color:var(--ink);
  font-family:var(--font);font-size:16px;line-height:1.65;
  -webkit-font-smoothing:antialiased;overflow-x:hidden;
}
body::before{
  content:"";position:fixed;inset:0;pointer-events:none;z-index:0;
  background:
    radial-gradient(680px 380px at 8% -6%, rgba(255,158,199,.13), transparent 70%),
    radial-gradient(720px 420px at 96% 2%, rgba(126,224,138,.09), transparent 72%);
}
.wrap{position:relative;z-index:1;max-width:1180px;margin:0 auto;padding:0 var(--pad) 72px}
a{color:var(--accent);text-decoration:none;border-bottom:1px solid rgba(255,158,199,.35)}
a:hover{border-bottom-color:var(--accent)}
:focus-visible{outline:2px solid var(--accent);outline-offset:3px;border-radius:4px}
h1,h2,h3{line-height:1.25;letter-spacing:-.01em}
code,.num{font-family:var(--mono);font-variant-numeric:tabular-nums}

/* ---------- header ---------- */
header.top{padding:clamp(30px,6vw,60px) 0 0}
.kicker{
  display:inline-flex;align-items:center;gap:8px;font-size:12px;letter-spacing:.16em;
  text-transform:uppercase;color:var(--ink-3);font-weight:600;
}
.kicker::before{content:"";width:22px;height:2px;background:var(--accent);border-radius:2px}
h1{font-size:clamp(27px,5.2vw,46px);margin:14px 0 0;font-weight:800}
h1 .lite{color:var(--ink-3);font-weight:600}
.sub{color:var(--ink-2);font-size:clamp(15px,2.2vw,18px);margin:12px 0 0;max-width:60ch}
.metagrid{
  display:grid;gap:1px;background:var(--line);border:1px solid var(--line);
  border-radius:var(--radius);overflow:hidden;margin-top:clamp(22px,3.5vw,34px);
  grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
}
.metagrid div{background:var(--surface);padding:14px 16px}
.metagrid dt{font-size:11.5px;color:var(--ink-3);letter-spacing:.1em;text-transform:uppercase;margin:0}
.metagrid dd{margin:4px 0 0;font-size:15px;font-weight:600;word-break:break-word}
.statrow{display:flex;flex-wrap:wrap;gap:10px;margin-top:16px}
.stat{
  background:var(--surface-2);border:1px solid var(--line);border-radius:999px;
  padding:7px 14px;font-size:13.5px;color:var(--ink-2);
}
.stat b{color:var(--ink);font-family:var(--mono);font-size:14px}

/* ---------- verdict ---------- */
.verdict{
  margin-top:clamp(26px,4vw,40px);border:1px solid rgba(255,158,199,.28);
  background:linear-gradient(180deg,rgba(255,158,199,.09),rgba(255,158,199,.02));
  border-radius:var(--radius);padding:clamp(20px,3.4vw,30px);
}
.verdict h2{margin:0;font-size:clamp(19px,3vw,25px);font-weight:800}
.verdict ul{margin:14px 0 0;padding-left:0;list-style:none;display:grid;gap:10px}
.verdict li{position:relative;padding-left:20px;color:var(--ink-2);font-size:15.5px}
.verdict li::before{content:"";position:absolute;left:4px;top:.62em;width:6px;height:6px;border-radius:50%;background:var(--accent)}

/* ---------- sections ---------- */
section{margin-top:clamp(44px,7vw,80px)}
.shead{display:flex;align-items:baseline;gap:14px;flex-wrap:wrap;border-bottom:1px solid var(--line);padding-bottom:12px}
.shead h2{margin:0;font-size:clamp(20px,3.4vw,29px);font-weight:800}
.shead .idx{font-family:var(--mono);font-size:13px;color:var(--accent);letter-spacing:.08em}
.shead .hint{color:var(--ink-3);font-size:13.5px;margin-left:auto}
.lede{color:var(--ink-2);font-size:15px;margin:16px 0 0;max-width:74ch}

/* ---------- timeline strip ---------- */
.strip{margin-top:22px}
.strip-band{display:flex;height:26px;border-radius:var(--radius-sm);overflow:hidden;border:1px solid var(--line)}
.strip-band i{
  display:flex;align-items:center;justify-content:center;font-style:normal;
  font-size:10.5px;color:#f6e6ee;font-weight:700;overflow:hidden;white-space:nowrap;
}
.strip-axis{display:flex;justify-content:space-between;font-family:var(--mono);font-size:11px;color:var(--ink-3);margin-top:6px}
.strip-shots{display:flex;height:14px;margin-top:8px;border-radius:4px;overflow:hidden;background:var(--surface-2)}
.strip-shots i{height:100%}
.legend{display:flex;flex-wrap:wrap;gap:12px;margin-top:14px;font-size:12.5px;color:var(--ink-2)}
.legend span{display:inline-flex;align-items:center;gap:6px}
.legend b{width:11px;height:11px;border-radius:3px;display:inline-block}

/* ---------- chart ---------- */
figure{margin:0}
.chart{margin-top:20px;background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:clamp(12px,2.4vw,20px)}
.chart svg{width:100%;height:auto;display:block;overflow:visible}
figcaption{color:var(--ink-3);font-size:12.5px;margin-top:12px;line-height:1.6}

/* ---------- tables ---------- */
.tablescroll{
  margin-top:18px;overflow-x:auto;-webkit-overflow-scrolling:touch;
  border:1px solid var(--line);border-radius:var(--radius);background:var(--surface);
}
table{border-collapse:collapse;width:100%;font-size:14.5px;min-width:520px}
caption{
  text-align:left;padding:14px 16px 10px;color:var(--ink-2);font-size:13px;
  border-bottom:1px solid var(--line);
}
th,td{padding:9px 12px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}
thead th{
  position:sticky;top:0;background:var(--surface-2);color:var(--ink-2);
  font-size:12px;letter-spacing:.06em;text-transform:uppercase;font-weight:700;white-space:nowrap;z-index:1;
}
tbody tr:last-child td{border-bottom:none}
tbody tr:hover td{background:rgba(255,255,255,.02)}
td.t,th.t{font-family:var(--mono);font-variant-numeric:tabular-nums;white-space:nowrap;color:var(--ink-2)}
td.i{font-family:var(--mono);color:var(--ink-3);white-space:nowrap}
.pill{
  display:inline-block;padding:2px 8px;border-radius:999px;font-size:11.5px;font-weight:700;
  background:var(--surface-2);border:1px solid var(--line);color:var(--ink-2);white-space:nowrap;
}

/* ---------- dimension cards ---------- */
.dims{display:grid;gap:var(--gap);margin-top:22px;grid-template-columns:1fr}
@media(min-width:900px){.dims{grid-template-columns:1fr 1fr}}
.dim{
  background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);
  padding:clamp(18px,2.6vw,24px);min-width:0;
}
.dim.wide{grid-column:1/-1}
.dim header{display:flex;align-items:center;gap:10px;margin-bottom:6px}
.dim .no{
  font-family:var(--mono);font-size:12px;color:var(--ink-3);border:1px solid var(--line);
  border-radius:6px;padding:1px 7px;
}
.dim h3{margin:0;font-size:17.5px;font-weight:750}
.dim .tag{margin-left:auto;font-size:11px;color:var(--accent);letter-spacing:.08em;text-transform:uppercase;font-weight:700}
.findings{margin:12px 0 0;padding:0;list-style:none;display:grid;gap:12px}
.findings li{display:grid;grid-template-columns:auto 1fr;gap:10px;align-items:start}
.findings .t{
  font-family:var(--mono);font-size:11.5px;color:var(--accent);background:rgba(255,158,199,.1);
  border:1px solid rgba(255,158,199,.25);border-radius:6px;padding:2px 6px;white-space:nowrap;margin-top:2px;
}
.findings p{margin:0;color:var(--ink-2);font-size:15.5px;line-height:1.62;min-width:0}
.findings b{color:var(--ink);font-weight:700}
/* ---------- 证据等级标签 ---------- */
.ev{
  font-family:var(--mono);font-size:9.5px;line-height:1;padding:1px 4px;border-radius:4px;
  margin-left:5px;font-style:normal;vertical-align:1px;letter-spacing:.04em;
}
.ev-measured{color:var(--green);background:rgba(126,224,138,.12);border:1px solid rgba(126,224,138,.32)}
.ev-seen{color:var(--blue);background:rgba(127,178,255,.12);border:1px solid rgba(127,178,255,.32)}
.ev-inferred{color:var(--amber);background:rgba(255,196,122,.12);border:1px solid rgba(255,196,122,.32)}
.ev-unknown{color:var(--ink-3);background:rgba(111,116,132,.14);border:1px solid rgba(111,116,132,.34)}
.evlegend{display:flex;flex-wrap:wrap;gap:6px 18px;margin:2px 0 8px;font-size:12.5px;color:var(--ink-3)}
.evlegend span{display:inline-flex;align-items:center;gap:6px}
.evlegend .ev{margin-left:0}
/* ---------- 不确定清单 ---------- */
.uncertain{max-width:920px}
.uncertain li p{display:flex;flex-direction:column;gap:4px}
.uncertain .why{font-size:13px;color:var(--ink-3);line-height:1.5}

/* ---------- formulas ---------- */
.formulas{margin-top:22px;display:grid;gap:var(--gap)}
.formula{
  border:1px solid var(--line);border-left:3px solid var(--accent);border-radius:var(--radius);
  background:var(--surface);padding:clamp(16px,2.4vw,22px);
}
.formula h3{margin:0;font-size:16.5px;font-weight:750}
.formula .detail{margin:10px 0 0;font-size:15.5px;color:var(--ink);line-height:1.65}
.formula .why{margin:10px 0 0;font-size:14px;color:var(--ink-3);line-height:1.6}

/* ---------- bgm ---------- */
.bgm{margin-top:22px;background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:clamp(18px,2.8vw,26px)}
.bgm .unknown{display:flex;align-items:center;gap:10px;font-size:17px;font-weight:750;color:var(--amber)}
.bgm .unknown::before{content:"?";display:grid;place-items:center;width:24px;height:24px;border-radius:50%;border:1px solid var(--amber);font-size:13px}
.kv{display:grid;gap:14px;margin-top:18px;grid-template-columns:1fr}
@media(min-width:760px){.kv{grid-template-columns:1fr 1fr}}
.kv h4{margin:0 0 6px;font-size:12px;letter-spacing:.1em;text-transform:uppercase;color:var(--ink-3)}
.kv ul{margin:0;padding-left:18px;color:var(--ink-2);font-size:15px;line-height:1.7}
.kv li{margin:2px 0}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:4px}
.chips span{
  font-family:var(--mono);font-size:12.5px;color:var(--green);
  border:1px solid rgba(126,224,138,.3);background:rgba(126,224,138,.08);
  border-radius:999px;padding:3px 10px;
}
.refs{margin-top:20px;border-top:1px solid var(--line);padding-top:16px}
.refs li{margin:6px 0}
.refs .note{color:var(--ink-3);font-size:12.5px}

/* ---------- sources ---------- */
.sources{margin-top:22px;display:grid;gap:10px}
.sources a{font-size:14px}
.method{margin-top:18px;color:var(--ink-3);font-size:13px;line-height:1.75}
.method ul{margin:8px 0 0;padding-left:18px}

footer{margin-top:clamp(48px,7vw,80px);border-top:1px solid var(--line);padding-top:22px;color:var(--ink-3);font-size:12.5px}

@media(max-width:640px){
  .strip-band{height:12px}
  .strip-band i{font-size:0}
  .findings li{grid-template-columns:1fr;gap:6px}
  .findings .t{justify-self:start;margin-top:0}
}
@media(prefers-reduced-motion:no-preference){
  .dim,.formula,.verdict{transition:border-color .25s ease}
}
@media print{
  body{background:#fff;color:#111}
  body::before{display:none}
  .wrap{max-width:none;padding:0}
  a{color:#111;border-bottom:none}
  .tablescroll{overflow:visible;border-color:#ccc}
  table{min-width:0;font-size:10px}
  thead th{position:static}
  section{break-inside:avoid-page;margin-top:22px}
  .dim,.formula,.bgm,.chart{break-inside:avoid}
}
"""


# ---------------------------------------------------------------- helpers
def esc(s):
    return html.escape(str(s), quote=True)


def fmt_t(v):
    """时间显示：统一 1 位小数（<10s 时 2 位更精确）"""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return esc(v)
    return f"{v:.1f}" if abs(v) >= 10 else f"{v:.2f}".rstrip("0").rstrip(".")


def _series_range(series):
    lo, hi = 1e9, -1e9
    for s in series:
        for v in s.get("values", []):
            lo = min(lo, v)
            hi = max(hi, v)
    if lo > hi:
        lo, hi = 0, 1
    if hi - lo < 1e-9:
        hi = lo + 1
    return lo, hi


def render_strip(meta, segments, shots):
    dur = float(meta.get("duration") or 1)
    # 段落带
    bands = []
    for sg in segments:
        w = (float(sg["end"]) - float(sg["start"])) / dur * 100
        bands.append(
            f'<i style="width:{w:.3f}%;background:rgba(255,158,199,.26);'
            f'color:#f2e4ea" title="{esc(sg["name"])} {fmt_t(sg["start"])}–{fmt_t(sg["end"])}s">{esc(sg["name"])}</i>'
        )
    # 镜头带
    segs = []
    for sh in shots:
        w = (float(sh["e"]) - float(sh["s"])) / dur * 100
        c = SIZE_COLOR.get(sh.get("size", ""), PALETTE["mute"])
        segs.append(
            f'<i style="width:{w:.4f}%;background:{c}" title="#{esc(sh["i"])} {fmt_t(sh["s"])}s {esc(sh.get("size",""))}"></i>'
        )
    ticks = "".join(
        f'<span>{fmt_t(round(dur * k / 6))}s</span>' for k in range(7)
    )
    return f"""
<figure class="strip">
  <div class="strip-band">{''.join(bands)}</div>
  <div class="strip-axis">{ticks}</div>
  <div class="strip-shots" aria-hidden="true">{''.join(segs)}</div>
  <div class="legend">
    <span><b style="background:{SIZE_COLOR['特写']}"></b>特写</span>
    <span><b style="background:{SIZE_COLOR['近景']}"></b>近景</span>
    <span><b style="background:{SIZE_COLOR['中景']}"></b>中景</span>
    <span><b style="background:{SIZE_COLOR['全景']}"></b>全景/远景</span>
    <span><b style="background:{SIZE_COLOR['黑场']}"></b>黑场</span>
  </div>
  <figcaption>上排：段落划分（宽度按时长）；下排：逐镜剪辑带，每格一个镜头、宽度为镜头时长、颜色为景别。桌面端悬停可看镜号与时间。</figcaption>
</figure>"""


def render_emotion(em):
    series = em.get("series", [])
    if not series:
        return ""
    vals = series[0]["values"]
    step = float(em.get("step", 10))
    dur = step * len(vals)
    W, H = 720, 300
    padl, padr, padt, padb = 44, 16, 18, 34
    iw, ih = W - padl - padr, H - padt - padb
    lo, hi = _series_range(series)

    n = len(vals)

    def x_of(i):
        return padl + (i / max(1, n - 1)) * iw

    def y_of(v, s_lo, s_hi):
        return padt + ih - (v - s_lo) / (s_hi - s_lo) * ih

    color_map = {"accent": PALETTE["accent"], "green": PALETTE["green"],
                 "blue": PALETTE["blue"], "amber": PALETTE["amber"], "violet": PALETTE["violet"]}
    parts = []
    # 网格
    for k in range(5):
        y = padt + ih * k / 4
        parts.append(f'<line x1="{padl}" y1="{y:.1f}" x2="{W-padr}" y2="{y:.1f}" stroke="#262832" stroke-width="1"/>')
    # 时间刻度
    for i in range(0, len(vals), max(1, len(vals) // 8)):
        parts.append(
            f'<text x="{x_of(i):.1f}" y="{H-14}" fill="#6f7484" font-size="11" text-anchor="middle" '
            f'font-family="ui-monospace,monospace">{int(i*step)}s</text>'
        )
    # 各系列
    legend = []
    for si, s in enumerate(series):
        c = color_map.get(s.get("color", "accent"), PALETTE["accent"])
        # 量程按单位声明（如 "/9"）或数据峰值自适应，避免曲线点算出画布外
        _vals = [float(v) for v in (s.get("values") or [0])]
        _m = re.search(r"/\s*([0-9.]+)", str(s.get("unit") or ""))
        if _m:
            s_lo, s_hi = 0.0, float(_m.group(1))
        else:
            s_lo = 0.0
            s_hi = (max(_vals) * 1.15) if _vals else 0.6
            if s_hi <= 0:
                s_hi = 0.6
        if s_hi - s_lo < 1e-9:
            s_hi = s_lo + 1
        pts = " ".join(f"{x_of(i):.1f},{y_of(v, s_lo, s_hi):.1f}" for i, v in enumerate(s["values"]))
        if si == 0:
            area = f"{padl},{padt+ih} " + pts + f" {x_of(len(s['values'])-1):.1f},{padt+ih}"
            parts.append(f'<polygon points="{area}" fill="{c}" opacity="0.12"/>')
        dash = ' stroke-dasharray="5 4"' if si else ""
        parts.append(f'<polyline points="{pts}" fill="none" stroke="{c}" stroke-width="{2.6 if si==0 else 1.8}"{dash} stroke-linejoin="round" stroke-linecap="round"/>')
        for i, v in enumerate(s["values"]):
            parts.append(f'<circle cx="{x_of(i):.1f}" cy="{y_of(v, s_lo, s_hi):.1f}" r="{3.1 if si==0 else 2.2}" fill="{c}"/>')
            if si == 0:
                parts.append(
                    f'<text x="{x_of(i):.1f}" y="{y_of(v, s_lo, s_hi)-9:.1f}" fill="{c}" font-size="10.5" '
                    f'text-anchor="middle" font-family="ui-monospace,monospace">{v:g}</text>'
                )
        legend.append(f'<span><b style="background:{c}"></b>{esc(s["name"])}{esc(s.get("unit",""))}</span>')

    # 标记线
    for m in em.get("markers", []):
        t = float(m["t"])
        x = padl + t / dur * iw
        parts.append(f'<line x1="{x:.1f}" y1="{padt}" x2="{x:.1f}" y2="{padt+ih}" stroke="#ff9ec7" stroke-width="1" stroke-dasharray="2 4" opacity=".55"/>')
        parts.append(f'<text x="{x:.1f}" y="{padt-5}" fill="#ff9ec7" font-size="10" text-anchor="middle" font-family="ui-monospace,monospace">{fmt_t(t)}s</text>')

    # y 轴标签（第一系列）
    for k in range(5):
        v = 10 - k * 2.5
        y = padt + ih * k / 4
        parts.append(f'<text x="{padl-8}" y="{y+4:.1f}" fill="#6f7484" font-size="10.5" text-anchor="end" font-family="ui-monospace,monospace">{v:g}</text>')

    return f"""
<figure class="chart">
  <svg viewBox="0 0 {W} {H}" role="img" aria-labelledby="emo-t emo-d">
    <title id="emo-t">情绪曲线与画面明度</title>
    <desc id="emo-d">每 {int(step)} 秒一个采样点，主曲线为情绪浓度（1-10），虚线为画面平均明度，粉色竖虚线标出关键节点。</desc>
    {''.join(parts)}
  </svg>
  <div class="legend">{''.join(legend)}</div>
  <figcaption>{esc(em.get("note", "情绪浓度为人工按“事件性质 + 音乐能量 + 剪辑密度”打分（1=平淡，10=情绪最高点）；画面明度为逐秒平均亮度，用于交叉验证色调走向。"))}</figcaption>
</figure>"""


def render_segments_table(segments, dur):
    rows = []
    for sg in segments:
        secs = float(sg["end"]) - float(sg["start"])
        pct = secs / dur * 100 if dur else 0
        rows.append(
            f'<tr><td><b>{esc(sg["name"])}</b></td>'
            f'<td class="t">{fmt_t(sg["start"])}–{fmt_t(sg["end"])}s</td>'
            f'<td class="t">{secs:.1f}s</td>'
            f'<td class="t">{pct:.1f}%</td>'
            f'<td><span class="pill">{esc(sg["role"])}</span></td>'
            f'<td>{esc(sg.get("note",""))}</td></tr>'
        )
    return f"""
<div class="tablescroll">
  <table>
    <caption>段落划分（共 {len(segments)} 段）</caption>
    <thead><tr><th scope="col">段落</th><th scope="col">起止</th><th scope="col">时长</th><th scope="col">占比</th><th scope="col">功能</th><th scope="col">判读依据 / 内容</th></tr></thead>
    <tbody>{''.join(rows)}</tbody>
  </table>
</div>"""


def render_shots_table(shots):
    rows = []
    for sh in shots:
        d = float(sh["e"]) - float(sh["s"])
        rows.append(
            f'<tr><td class="i">{esc(sh["i"])}</td>'
            f'<td class="t">{fmt_t(sh["s"])}</td>'
            f'<td class="t">{d:.2f}</td>'
            f'<td><span class="pill" style="border-color:{SIZE_COLOR.get(sh.get("size",""), "#2a2c36")};color:{SIZE_COLOR.get(sh.get("size",""), "#a8adbd")}">{esc(sh.get("size",""))}</span></td>'
            f'<td>{esc(sh.get("move",""))}</td>'
            f'<td>{esc(sh.get("content",""))}</td></tr>'
        )
    last = fmt_t(shots[-1]["e"]) if shots else "0"
    scope_txt = "完整覆盖全片" if shots and shots[-1]["e"] <= 60 else "完整覆盖前 60 秒"
    return f"""
<div class="tablescroll">
  <table>
    <caption>分镜表 · 0–{last}s 逐镜（共 {len(shots)} 镜，{scope_txt}）</caption>
    <thead><tr><th scope="col">镜</th><th scope="col">入点</th><th scope="col">时长</th><th scope="col">景别</th><th scope="col">运镜</th><th scope="col">画面内容</th></tr></thead>
    <tbody>{''.join(rows)}</tbody>
  </table>
</div>"""


def render_shot_groups(groups):
    if not groups:
        return ""
    rows = "".join(
        f'<tr><td class="t">{esc(g["range"])}</td><td>{esc(g["desc"])}</td></tr>' for g in groups
    )
    return f"""
<div class="tablescroll">
  <table>
    <caption>其余段落按段落概括（逐镜明细见上表之外的部分未逐一列出，原因见方法说明）</caption>
    <thead><tr><th scope="col">区间 / 镜号</th><th scope="col">段落概括</th></tr></thead>
    <tbody>{rows}</tbody>
  </table>
</div>"""


EV_LABEL = {"measured": "测", "seen": "见", "inferred": "推", "unknown": "未"}
EV_HINT = {
    "measured": "脚本测出来的数值（probe.json）",
    "seen": "拼图上直接看到的内容",
    "inferred": "从数据或常识推出来的",
    "unknown": "判不出来，只写能确认的部分",
}


def ev_chip(ev):
    """把 findings[].ev 渲染成一个小标签；字段缺失时返回空串，向后兼容旧数据。"""
    if not ev or ev not in EV_LABEL:
        return ""
    return f'<i class="ev ev-{esc(ev)}" title="{esc(EV_HINT[ev])}">{EV_LABEL[ev]}</i>'


def render_evlegend(dims):
    """只有真的存在 ev 字段时才对读者解释这几个标签，旧数据不显示图例。"""
    if not any(f.get("ev") for d in dims for f in d.get("findings", [])):
        return ""
    return (
        '<p class="evlegend">'
        '<span><i class="ev ev-measured">测</i>脚本测出的数值</span>'
        '<span><i class="ev ev-seen">见</i>拼图上直接看到的</span>'
        '<span><i class="ev ev-inferred">推</i>从数据推出来的</span>'
        '<span><i class="ev ev-unknown">未</i>判不出来</span>'
        '</p>'
    )


def render_dims(dims):
    out = []
    for d in dims:
        wide = " wide" if d.get("wide") else ""
        finds = "".join(
            f'<li><span class="t">{esc(f["t"])}{ev_chip(f.get("ev"))}</span><p>{f["text"]}</p></li>'
            for f in d.get("findings", [])
        )
        tbl = ""
        if d.get("table"):
            t = d["table"]
            head = "".join(f'<th scope="col">{esc(h)}</th>' for h in t["head"])
            body = "".join(
                "<tr>" + "".join(f'<td class="{"t" if i else ""}">{esc(c)}</td>' for i, c in enumerate(r)) + "</tr>"
                for r in t["rows"]
            )
            cap = f'<caption>{esc(t.get("caption",""))}</caption>' if t.get("caption") else ""
            tbl = f'<div class="tablescroll"><table>{cap}<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'
        out.append(f"""
<article class="dim{wide}">
  <header>
    <span class="no">{esc(d["no"])}</span>
    <h3>{esc(d["title"])}</h3>
    <span class="tag">{esc(d.get("tag",""))}</span>
  </header>
  <ul class="findings">{finds}</ul>
  {tbl}
</article>""")
    return f'<div class="dims">{"".join(out)}</div>'


def render_uncertain(items):
    """不确定清单：拆解过程中判断不稳的地方集中列出。没有数据就整段不渲染。"""

    def _pt(t):
        s = str(t).strip()
        if not s:
            return ""
        return s if s[-1] in "sS" else s + "s"

    if not items:
        return ""
    lis = "".join(
        f'<li><span class="t">{esc(_pt(u.get("t", "")))}</span><p>{esc(u.get("what", ""))}'
        + (f'<span class="why">依据不足：{esc(u["why"])}</span>' if u.get("why") else "")
        + "</p></li>"
        for u in items
    )
    return f"""
<section id="uncertain">
  <div class="shead"><span class="idx">04b / 自查</span><h2>不确定清单</h2><span class="hint">拿不准的都摊开</span></div>
  <p class="lede">拆的过程中判断不稳的地方集中列在这里：哪些边界可能是误检、哪些结论证据不够。宁可在报告里留一条「不确定」，也不用一句斩钉截铁的话盖过去。</p>
  <ul class="findings uncertain">{lis}</ul>
</section>"""


def render_formulas(items):
    out = []
    for i, f in enumerate(items, 1):
        out.append(f"""
<article class="formula">
  <h3>{i}. {esc(f["name"])}</h3>
  <p class="detail">{f["detail"]}</p>
  <p class="why">为什么成立：{f["why"]}</p>
</article>""")
    return f'<div class="formulas">{"".join(out)}</div>'


def render_bgm(b):
    if not b:
        return ""
    head = (f'<div class="unknown">未能识别具体曲目</div>' if not b.get("identified")
            else f'<div class="unknown" style="color:var(--green)">{esc(b.get("title",""))}</div>')
    reason = f'<p class="lede">{b["reason"]}</p>' if b.get("reason") else ""
    style = "".join(f"<li>{esc(x)}</li>" for x in b.get("style", []))
    kws = "".join(f"<span>{esc(x)}</span>" for x in b.get("keywords", []))
    refs = "".join(
        f'<li><b>{esc(r["name"])}</b> <span class="note">— {esc(r.get("note",""))}</span></li>'
        for r in b.get("refs", [])
    )
    refs_html = f'<div class="refs"><h4>同风格参考曲目（非本片 BGM）</h4><ul>{refs}</ul></div>' if refs else ""
    return f"""
<div class="bgm">
  {head}
  {reason}
  <div class="kv">
    <div><h4>风格特征</h4><ul>{style}</ul></div>
    <div><h4>可检索关键词</h4><div class="chips">{kws}</div></div>
  </div>
  {refs_html}
</div>"""


def render_sources(sources, method):
    src = "".join(
        f'<a href="{esc(s["url"])}" target="_blank" rel="noopener noreferrer">{esc(s["name"])}</a>'
        for s in sources if s.get("url")
    )
    meth = "".join(f"<li>{esc(m)}</li>" for m in method)
    return f"""
<section id="sources">
  <div class="shead"><span class="idx">附录</span><h2>来源与方法</h2></div>
  <div class="sources">{src}</div>
  <div class="method"><b>方法与边界</b><ul>{meth}</ul></div>
</section>"""


def build(data):
    meta = data["meta"]
    dur = float(meta.get("duration") or 0)
    stats = "".join(
        f'<span class="stat">{esc(s["label"])} <b>{esc(s["value"])}</b></span>' for s in meta.get("stats", [])
    )
    metas = [
        ("平台", meta.get("platform", "—")),
        ("时长", f'{dur:.1f}s'),
        ("分辨率", meta.get("resolution", "—")),
        ("帧率", f'{meta.get("fps","—")} fps'),
        ("发布", meta.get("publish", "—")),
        ("作者", meta.get("author", "—")),
    ]
    metagrid = "".join(f"<div><dt>{esc(k)}</dt><dd>{esc(v)}</dd></div>" for k, v in metas)

    v = data.get("verdict", {})
    vpoints = "".join(f"<li>{p}</li>" for p in v.get("points", []))

    seg_table = render_segments_table(data.get("segments", []), dur)
    strip = render_strip(meta, data.get("segments", []), data.get("shots", []))
    emo = render_emotion(data.get("emotion", {}))
    # 维度数按实际数据算：存量 teardown.json 是 9 维，新样本是 10 维
    _nd = len(data.get("dimensions", []))
    _dim_cn = {8: "八", 9: "九", 10: "十", 11: "十一", 12: "十二"}.get(_nd, str(_nd))
    shots_tbl = render_shots_table(data.get("shots", []))
    groups_tbl = render_shot_groups(data.get("shot_groups", []))

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(meta["title"])} · 拉片拆解报告</title>
<style>{CSS}</style>
</head>
<body>
<div class="wrap">

<header class="top">
  <div class="kicker">VIDEO TEARDOWN · 拉片拆解</div>
  <h1>{esc(meta["title"])}<span class="lite"></span></h1>
  <p class="sub">{esc(meta.get("subtitle",""))}</p>
  <dl class="metagrid">{metagrid}</dl>
  <div class="statrow">{stats}</div>
  {f'<p class="method">分析源说明：{esc(meta["url_note"])}</p>' if meta.get("url_note") else ''}
</header>

<div class="verdict">
  <h2>{esc(v.get("headline",""))}</h2>
  <ul>{vpoints}</ul>
</div>

<section id="structure">
  <div class="shead"><span class="idx">01 / 结构</span><h2>整体结构</h2><span class="hint">剪辑带 + 段落表</span></div>
  <p class="lede">先看这条 {esc(meta.get("duration") or 0)} 秒的时间是怎么被分掉的：每段占多少秒、承担什么功能。段落边界由切点密度断崖、音乐能量平台变化、场景整体切换三者交叉确认。</p>
  {strip}
  {seg_table}
</section>

<section id="emotion">
  <div class="shead"><span class="idx">02 / 情绪</span><h2>情绪曲线</h2><span class="hint">每 {int(data.get("emotion",{}).get("step",10))} 秒一个采样</span></div>
  <p class="lede">情绪值不是感觉，是打分：按“事件性质 + 音乐能量 + 剪辑密度”逐点给分，再用画面平均明度做交叉验证——明度骤降处通常是色调转折。</p>
  {emo}
</section>

<section id="shots">
  <div class="shead"><span class="idx">03 / 分镜</span><h2>分镜表</h2><span class="hint">逐镜明细</span></div>
  <p class="lede">景别按“人物占画面高度比例”判定；运镜按“首/中/末帧构图差异”判定，单帧不作数。表格可左右滑动。</p>
  {shots_tbl}
  {groups_tbl}
</section>

<section id="dims">
  <div class="shead"><span class="idx">04 / {_dim_cn}维</span><h2>{_dim_cn}个维度拆解</h2><span class="hint">每条结论都带时间点</span></div>
  <p class="lede">每一维至少两条带时间点的结论。找不到第二条的维度会写明为什么少，不用“整体不错”糊过去。</p>
  {render_evlegend(data.get("dimensions", []))}
  {render_dims(data.get("dimensions", []))}
</section>

{render_uncertain(data.get("uncertain", []))}

<section id="bgm">
  <div class="shead"><span class="idx">05 / BGM</span><h2>音乐与卡点</h2><span class="hint">识别不到就不编</span></div>
  {render_bgm(data.get("bgm", {}))}
</section>

<section id="formulas">
  <div class="shead"><span class="idx">06 / 复用</span><h2>可复用公式</h2><span class="hint">能反向照着写</span></div>
  <p class="lede">每条公式都写成“结构位 + 具体做法 + 为什么有效”，可以直接拿去套新选题。</p>
  {render_formulas(data.get("formulas", []))}
</section>

{render_sources(data.get("sources", []), data.get("method", []))}

<footer>
  报告生成于 {esc(meta.get("analyzed",""))} ｜ 拆解对象：{esc(meta.get("platform",""))} {esc(meta.get("author",""))}《{esc(meta["title"])}》
  {f'｜ 原视频：<a href="{esc(meta["url"])}" target="_blank" rel="noopener noreferrer">{esc(meta.get("platform","视频"))}链接</a>' if meta.get("url") else ''}
</footer>

</div>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser(description="渲染视频拉片 HTML 报告")
    ap.add_argument("--data", required=True, help="拆解数据 JSON 路径")
    ap.add_argument("--out", required=True, help="输出 HTML 路径")
    args = ap.parse_args()
    with open(args.data, encoding="utf-8") as f:
        data = json.load(f)
    for k in ("meta", "segments", "shots", "dimensions", "formulas"):
        if k not in data:
            print(f"[warn] 缺少字段: {k}", file=sys.stderr)
    html_str = build(data)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(html_str)
    print(f"OK -> {args.out}  ({len(html_str)} bytes)")


if __name__ == "__main__":
    main()
