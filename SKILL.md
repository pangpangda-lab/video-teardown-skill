---
name: video-teardown
description: 视频拉片拆解。用户给视频链接或本地文件，产出带时间点依据的结构化拆解和单文件 HTML 报告。按 8 类结构分类（MV / 纪录 / 口播 / 教程 / 带货 / 横评测评 / 短剧 / 待归类），每拆一条更新样本台账，某类攒够 3 块拼图即定型。
---

# 视频拉片拆解

## 触发

用户给视频链接/文件，要求「拆解」「拉片」「分析这条为什么火」「看它怎么剪的」。
只问选题或风格、不要报告时，不拆。

**长期机制**：用户会持续每天发一条样本，目的是让技能按类型定型。收到新链接即视为新样本——拆完必须归类并更新 `samples/ledger.json`，不能只交报告。

## 省资源铁律（先读这条）

拆一条视频的成本几乎全在「看画面」。遵守下面五条，单条消耗能从 1500 积分压到 600–800。

1. **先跑两条脚本，一条算指标一条出骨架，别手动 ffmpeg。**
   ```
   python3 scripts/probe_video.py --src <视频> --out tmp/probe --max-frames 18
   ```
   它一次算完时长/镜数/切点/密度/ASL/黑场/音频能量/明度/运动量/分段建议，并抽帧拼成九宫格。
   产出 `tmp/probe/probe.json`（约 11 KB）和 `sheet_1.jpg`…

2. **只读 probe.json + 拼图，不读原始 ffmpeg 日志，不逐帧看单图。**
   拼图带镜号和时间标签，景别、运镜、内容、字幕都看得清；只有要放大读字幕小字时，才读 `tmp/probe/frames/` 里对应那一张。

3. **参考文件默认不读。** 见文末「参考资料按需索引」，命中条件才读，且用 `sed -n '起,止p'` 读小节，不整篇读。

4. **骨架字段用脚本值，不靠模型生成。** `meta`、`cuts`、`energy`、`brightness`、`motion`、`segments_suggest` 直接搬进 teardown.json，一个字都别改写。
   模型只写 `verdict`、`segments[].name/role/note`、`shot_groups`、`dimensions[].findings`、`formulas`、`bgm`。

5. **抽帧按信息密度分配，硬上限 27 帧。**

   | 时长 | 帧数 | 拼图 | 额外动作 |
   |---|---|---|---|
   | < 60s | 18 | 2 张 | 无 |
   | 60–180s | 24 | 3 张 | 无 |
   | > 180s | 27 | 3 张 | **两段加密**：前 60 秒逐镜（第一步半）＋信息核心段（`--focus`） |

   `pick_frame_times` 不是均匀分布：每 30 秒保底 1 帧，剩余帧按窗口内切点数加权，剪得越碎给得越多。
   加 `--focus 92-232` 让指定区间权重 ×2。
   **帧要花在信息密的地方，不是花在时间轴上。** 均匀抽帧在 6 分钟视频里 = 13 秒一帧，字卡类的关键信息必然漏一半。

## 拿到源文件

- **本地文件**：直接用。
- **抖音/B站链接**：先下载到 `tmp/src.mp4`。
  B站云环境会被风控返回 412，必须带 cookie 和 UA：
  ```
  # 1) 短链先解析出 BV 号
  curl -sIL -o /dev/null -w "%{url_effective}" "https://b23.tv/xxxx"
  # 2) 带 cookie 取元数据（标题/时长/简介/数据，简介里常直接写着 BGM）
  curl -s -b tmp/bili.txt -A "$UA" -H "Referer: https://www.bilibili.com/video/BVxxx" \
    "https://api.bilibili.com/x/web-interface/view?bvid=BVxxx"
  # 3) 取播放直链再 curl 下载（同样要带 Referer）
  ```
  `yt-dlp` 在当前环境跑不通（412），别浪费时间。
  元数据里的 `title` `owner.name` `pubdate` `duration` `stat` 直接进 meta，`desc` 要先读一遍，BGM 常写在这里。

- **别指望官方字幕。** `api.bilibili.com/x/player/v2` 的 `subtitle.subtitles` 经常是空数组。
  拿到就白赚一份逐句文案；拿不到就靠「拼图字幕 + 领域知识」推叙事线，别去第三方字幕站。

## 开工前必做：查重

用户会忘，同一条可能发两次。收到链接先解析出 id（短链 `curl -sIL -o /dev/null -w "%{url_effective}"`），再查 `samples/ledger.json` 的 `bvid` 字段：
命中就直接说「这条拆过了」，给出 `path`，问要不要重拆，**不要重复下载**。早期样本没有 `bvid`，退一步比对 `title`。
拆完必须把 `bvid` + `url` 写回 ledger，否则下次还是查不出来。抖音用视频 id，小红书用 note id。

## 五步流程

**第一步 · 探针 → 骨架**
```
python3 scripts/probe_video.py --src <视频> --out tmp/probe --max-frames 18
python3 scripts/make_skeleton.py --probe tmp/probe/probe.json --out teardown.json \
    --title "标题" --author "作者" --publish "时间" --url "链接" --platform "平台"
```
第一条算出全部机械指标并抽帧拼图；第二条直接产出 teardown.json 骨架 + `teardown_skeleton.md` 待补清单。
骨架里 meta、shots 的时间轴、情绪曲线、分段边界都已经填好，**不要重算，不要改写**。

**第一步半 · 补加密帧（两条都要，别只做一条）**

```bash
# A. 前 60 秒逐镜（shots 里每个镜头的中点各一帧）
python3 scripts/first_shots.py --src tmp/src.mp4 --data teardown.json --out tmp/first60

# B. 信息核心段（区间模式，不依赖 shots，按 --step 间隔抽）
python3 scripts/first_shots.py --src tmp/src.mp4 --data teardown.json --out tmp/core --range 92-232 --step 10
```

A 解决"前 60 秒 20 多个镜头填不出来"，B 解决"实验段/演示段落在均匀抽帧的空档里"。
**B 比 A 更重要**：长视频的信息核心通常在 30%–70% 位置，而 `shots` 只覆盖前 60 秒，中间那一段用 A 补不到。
区间边界先看 `probe.json` 的切点密度曲线和 `segments_suggest_narrative` 定。

**第二步 · 看拼图定结构**
先读 `sheet_*.jpg`（全片概览），再读 `tmp/first60/sheet60_*.jpg`（首段逐镜），再读 `tmp/core/*.jpg`（信息核心段），逐格记下画面内容。

定段落用骨架里的 `segments_suggest_narrative`——它按**切点密度断崖 + 音频能量台阶 + 明度突变**算出来，每段带 `basis` 写明依据，边界已吸附到真实切点。
**别用 `segments`（机械等分块），照抄会写成流水账。**

能力边界：实验段/报告段/收尾段这类强信号边界命得准（实测落在 92.3 / 117.9 / 211.0 / 240.0 / 353.0s），前 60 秒的细碎边界算不出来，靠 `first60` 拼图自己切。

最终重划成 4–7 段，填 `name`、`role`、`note`。段名要具体（「开场三问」而不是「第一部分」），role 用钩子/铺垫/展开/转折/高潮/收尾。

**第三步 · 按清单填文字**
照 `teardown_skeleton.md` 的顺序填，逐项打勾，不要漏也不要自己加字段。
十维按下面清单填 `dimensions`，每条 finding 必须带时间点（`0–27.2s` 或 `41.0s`），并标 `ev`：`measured`（脚本算出来的数值）/ `seen`（拼图上直接看到的）/ `inferred`（推出来的）/ `unknown`（判不出来）。算不出来的不许标 measured——这是报告里唯一能被别人核对的东西。

| # | 维度 | 看什么 | 数据来源 |
|---|---|---|---|
| 0 | AI 参与度 | 这条片子有多少是自动生成的，先判档再拆其余九维 | cuts 间隔 + energy 形状 + 拼图 |
| 1 | 整体结构 | 段落划分、时长配比、信息节奏 | segments + cuts 密度 |
| 2 | 开场钩子 | 前 3 秒给什么、用什么抓人 | 首 2 帧 + 前 10 秒切点 |
| 3 | 镜头语言 | 景别分布、运镜方式、构图 | 拼图 + motion |
| 4 | 剪辑节奏 | ASL、切点密度曲线、变速点 | cuts + motion |
| 5 | 情绪曲线 | 起伏、峰值位置、明暗对比 | brightness + energy |
| 6 | 声音设计 | BGM 类型、音效点、是否卡点 | energy + 画面 |
| 7 | 文案与字幕 | 句式、信息密度、字幕样式 | 拼图 |
| 8 | 视觉风格 | 色调、质感、特效、统一性 | brightness + 拼图 |
| 9 | 可复用公式 | 能直接搬走的做法 | 0–8 归纳 |

**第 0 维为什么排最前。** 它决定其余九维的可信度——AI 参与度越高，能从片子里读出的「人的判断」越少。所以先在 `0–全片时长` 这个时间点写一条档位判定，再填别的维。

三档，档位决定后面怎么调：

- **人工为主**（AI 只碰过字幕/配音）→ 九维照常拆，「他为什么这么选」都有答案。
- **人机混合**（AI 做粗剪/清理/配乐，人做结构和精修）→ 4 节奏、6 声音、8 视觉降权，重心移到 1/2/5/9。这时最该看的是**人在哪些地方不肯放手**。
- **AI 主导**（一句 idea 出来一条片）→ 前九维基本失效，改拆两件事：指令怎么写的、哪里没做好。

判据见 `references/ai-trace-rules.md`。**存量不动：已有样本和报告不回补、不回测，这一维从下一条新样本开始填。**

**还要填 `uncertain`（不确定清单）。** 拿不准的边界、证据不够的结论单独列 `[{"t":17.2,"what":"…","why":"…"}]`，没有就留空数组。误检的切点别装作没看见——一条报告全是斩钉截铁的话，反而不可信。`build_report.py` 会把它单独渲染成一段。

**第四步 · 出报告**
```
python3 scripts/build_report.py --data teardown.json --out report.html
```
字段含义见 `build_report.py` 文件头注释，缺的留空不要编。

## 硬约束

- **所有结论必须带时间点。** 没有时间点的判断视为无效，删掉。
- **BGM 禁止编造曲名。** 识别不出来就写 `identified: false` + 风格特征 + 可检索的同类方向（如「日系电子 + 女声切片，接近 kawaii bass」）。宁可说不知道。
- **数据必须真实。** 镜数、时长、密度用 probe.json 的原始值，不许四舍五入成漂亮数字。
- **不评价「好不好」。** 只描述「做了什么、产生什么效果」，判断留给读者。
- **证据必须标来源。** `measured` 是脚本算的、可核对；`inferred` 只是假设。不许把推断写成测量。
- **单文件 HTML**，不引外部 CSS/JS/字体。

## 参考资料按需索引

默认不读。命中下列情况才读，且只读指定小节。

| 文件 | 什么时候读 | 怎么读 |
|---|---|---|
| `references/shot-vocabulary.md` | 分不清景别/运镜该怎么叫 | `grep -n "^##"` 找小节，再 `sed -n` 取 |
| `references/rhythm-patterns.md` | 判断卡点是否踩在节拍上 | 只读「节拍网格」相关小节 |
| `references/structure-patterns.md` | 认不出这条属于哪种结构模板 | 只读对应类型的段落 |
| `references/ai-taste-rules.md` | 写结论前自查措辞 | 只读「禁用表达」清单 |
| `references/ai-trace-rules.md` | 判第 0 维 AI 参与度、拿不准某处是不是自动生成的 | 只读「痕迹对照表」和「三档判定」 |
| `samples/taxonomy.md` | 归类新样本、判断该类型还缺哪块拼图 | 只读「8 个类型 × 3 块拼图」表和定型规则 |

## 交付

产出 `report.html`（单文件），另外可选一份 `teardown.json` 留档。
交付时用一句话说清：这条视频的核心公式是什么、可复用的点在哪。

## 样本台账与定型（长期机制）

用户按心情每天发一条，技能靠凑样本定型。**每拆完一条，必须更新台账，不是拆完就完。**

`samples/ledger.json` 记三件事：8 个类型 × 每类 3 块拼图、每条样本的元数据、定型状态。完整规则见 `samples/taxonomy.md`，摘要：

- **3 块拼图全齐 → 该类型标 `fixed`（定型）**，对应模板可定稿。定型后继续收，状态不变，只往 `samples` 里追加。
- **同种新结构出现 2 次 → 开新类**（先落 `misc` 槽），并在 `structure-patterns.md` 补模板。
- **新样本违反已定型模板的配比** → 状态退回 `accumulating`，模板重写。

拆完一条做三件事：

1. `samples/ledger.json`：`samples` 追加一条，命中的 `slots` 里把 `filled` 改 `true`
2. 更新 `meta.updated_at` / `total_samples` / `fixed_types`
3. **这条暴露的技能缺陷，直接改 SKILL.md 或对应 reference，不要只写进报告**

每周一自动汇报进度，只报数不催（脚本 `codeact/scripts/video_ledger_report.py`）。

---

## 常见坑

- **`segments` 是机械等分块，不是叙事段。** 用 `segments_suggest_narrative`（按切点密度断崖 / 能量台阶 / 明度突变算，每段带 `basis`）。但它只能识别实验段、报告段、收尾段这类强信号边界，**前 60 秒的细碎边界算不出来**，靠 `first60` 拼图自己切。60 秒视频给 4 段还能用，8 分钟视频会甩出 16 个 30 秒块，照抄就写成流水账。
- **`shots` 只覆盖前 60 秒，不是全片。** 骨架里 `shots_scope` 写明了范围。全片切点数（样本实测 152）和 shots 数（32）是两回事，**不要拿切点数当镜数报**，60 秒之后走 `shot_groups` 概括。
- **「前 60 秒逐镜填」是按短视频定的。** 长视频的 60 秒里可能有 20 多个短镜头（ASL < 3s），逐镜填性价比低，可放宽到前 90 秒或前 20 镜，剩下的走 `shot_groups`。
- **长视频常混真实史料。** 论文原始图表、PPT 屏幕、奖章实拍这类素材要单独点出来（如「398.4s 插入 Mouse/Human 神经活动曲线，非 AI 生成」），这是判断「AI 演绎边界在哪」的关键证据。
- 切点检测出来的数比人眼感觉多，因为转场和闪白都算切点。报数时说「检测到 N 个切点」，不要直接说「N 个镜头」。
- 无音频时 `energy` 为 null，情绪只能靠 brightness 和画面推，报告里要说明；竖屏拼图留黑边属正常。
- probe.json 里 `list`、`values` 都是逗号串，按 `step` 切分使用，不要当数组遍历。
- 音频能量曲线全程平稳（比如都卡在 4–5）本身就是结论：这条视频没做音效爆点，靠叙事推进。别硬找「高潮点」。
