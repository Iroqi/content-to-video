#!/usr/bin/env python3
"""观感门禁：把「成片长什么样」变成机器能判的东西。

## 为什么需要它

本仓库原有的门禁全都在看**结构**：`lint` 看 HTML 里有没有非确定性的东西，
`Layout` 量盒子的位置，`Contrast` 算 CSS 里能读到的颜色，`check_svg` 量
SVG 源码里的坐标。这三四道加起来仍然回答不了一个最简单的问题：

> **这一页在屏幕上的那十几秒里，观众到底看到了什么？**

实测（竖屏 4 段，`--until html` 之后 `snapshot --at` 逐段取帧）出过一串
「全流程零报错、成片不能看」的画面：

- 段落没有配图时，标题与句子流之间是一整块**空画布占位**——`Layout` 认为
  一切正常（没有元素重叠、没有溢出），因为那条空带里**本来就没有元素**；
- 整页画布段只有占位框，而生成期那条 warn 说的是"旁白不会出现在画面上"，
  作者读到的却是"我确认过了"；
- 一张图在段落里 12 秒不动，观众读到的信息量 = 一张图；没有任何一道门禁
  会问"这一段到底变化了几次"。

这几条的共同点：**错误只在像素上，不在结构上**。所以这一层刻意从像素出发：
取帧 → 看帧 → 给出可复核的判词。它不替代 `check`，它是 `check` 之后
唯一还在看画面的那一道。

## 判据

五条，全部只看像素与时间轴，不看源码（源码怎么写的与屏幕上是什么无关）。
**全流程覆盖率**刻意不用：模板给每一页铺了 `.bg`/`.grid` 两层，覆盖率恒在
95% 以上，拿它判空页只会得出"每一页都有内容"的假判决（实测过）。

1. **画布稀薄**（canvas_thin，槽位版式）：**配图区域**（由插槽矩形框定，
   不靠猜）里"看得出是细节"的像素占比低于 `SLOT_INK` 就报。实测踩过：
   一张只写了一行 36px 字的 SVG 当配图，插槽 980×735 里就那一行字，
   占约 1.5%，而 `check_svg` / `lint` / `Layout` 三道全绿——图里"没有东西"
   不是这三位能看出来的。整页画布段不看这条：它的设计就是大片留白 + 少量字，
   按同一条线判会全是误报。
2. **构图偏置**（canvas_top_gap，槽位版式）：图槽**顶部**连续空带超过图槽高的
   `SLOT_TOP_GAP` 就报。这条量的是**分布**，上一条量的是**总量**——两者互补，
   缺一条就漏掉一类画面：实测三棱镜与散射示意图的图槽里细节占 17.29% / 6.91%
   （远超 `SLOT_INK`），总量判"有内容"；但主体全压在下半截，顶部 176px / 160px
   （24% / 22%）是空的，空条上面紧挨着标题区，两块空白连成一片。同一批帧里
   柱状图（80px = 11%）与开屏页（64px = 9%）不报。
3. **空页**（画面主导的页：整页画布 / 图版）：这类页面的画面就是全部（图版只多
   两条窄带上的字），细节覆盖率低于 `EMPTY_COVERAGE` 判空页——观众在这十几秒里
   什么都没有。图版**不按槽位框**量稀薄：它的图铺满整幅，按 4:3 槽位框去量只会
   量到图中间那一块，比例失真。
4. **死帧连片**：相邻两次采样之间画面几乎不动，就是一段"死帧"。连起来超过
   `DEAD_SECONDS` 就报。1.2%（`MOTION_MIN`）是"一页十几秒只有一条运镜在爬"
   的量级（实测 Ken Burns 6%/s 的推近在 2 秒间隔上只变 0.2–0.4%），比它小
   基本等于没动。**这条才是 3b1b 差距的量化版**：视频的"视频性" = 每秒的视觉
   事件数，而原仓库对此没有任何测量。
5. **换页时序**：换页（`SWITCH_RATIO` 以上像素翻新）时刻与段落口播起点的
   偏移超过 `SWITCH_TOLERANCE` 秒，就是"声画不同步"。原仓库只有导演拍点的
   `beat_report` 能看见这件事，而它只覆盖写了 `animate` 的段。

采样刻意跳过句子起点 ±0.25s：换句那一帧字幕在动，会掩盖"画面没动"。

## 判据口径为什么是"局部对比度"

模板给每一页铺了 `.seg-card::after` 氛围光——一团大半径径向渐变，中心比四角
亮 12~25 个色阶（实测五点像素 (8,9,12)/(13,15,19)/(10,12,15)/(12,16,20)/
(16,26,33)，跨度 46 色阶）。**拿任何单色当基准，这团渐变本身就被算成内容。**

旧口径取"四角+中心五点中位数"当全框背景、`INK_DELTA=6` 判墨迹，实测后果是
**判据与内容反相关**：

    空图槽（只有渐变 + 网格线）   24.93%   ← 判"有内容"，阈值只有 2.5%
    三棱镜示意图                 38.35%
    合格折线图（审计实测）         3.48%   ← 比空槽还低 7 倍

而"段落没有配图时，标题与句子流之间是一整块空画布"正是本文档开头写明要抓的
那个画面——它判词恒为 0 条。现在改为**局部对比度**：每个像素与"它自己所在位置
的大半径模糊版"比较，渐变与光晕是低频、被抵消，笔画与线条是高频、留下来：

    空图槽        0.00%
    散射示意图     7.41%
    三棱镜示意图  17.29%
    柱状图        23.72%

`empty_page` 的整帧覆盖率走同一套口径——审计实测旧口径下同一张零内容页换 8 个
真实 accent，覆盖率从 0.15% 到 7.00%，跨过 0.6% 阈值：暖色辉光假通过、冷色
正确报警，量的是辉光色阶不是内容。

## 同一轮修掉的另外两处

**段区间跨段取下一段起点**。此前 `t1 = nxt[0]`，而 `nxt` 是**本段**的句子列表
——`nxt[0]` 是本段第二句的起点，不是下一段。3 句段的 t1 因此被压到第 2 句
开头（真实段末 10.15s、旧 t1 = 4.48s），**5.67s 的采样点全部无归属**：13 个
采样点里 9 个 `owner()` 返回 None，每段只剩 1 个样本，`canvas_thin` /
`empty_page` / `dead_seconds` 三条同时失去判据。这是三处里最隐蔽的一处——代码
看起来完全合理（"按下一句起点算，段间不留缝"），错的是"下一句"取成了本段的。

**采样步长 2.0s → 1.0s**。死帧判据要求连续静止 ≥3.0s，而 2.0s 步长下**一段静止
恒为 2.0s < 3.0s**，要触发必须连续两段都静止（4.0s）。实测 29.4s 的片子全部 19
个相邻采样对里最长静止段 2.21s，判词 0 条；每段都有字幕换句把变化率顶过
`MOTION_MIN`，连续两段静止从未出现。**判据数学上不可达**。

## 与 `--until check` 的分工

`check` 判"能不能渲染"，本门禁判"渲染出来是不是观众想看的那一版"。
`check` 的 error 会挡住渲染，本门禁只在**交付前**要求人工看一遍 contact sheet：
它能指出"这里 8 秒没动"，但"这 8 秒该不该动"只能由人答。所以默认不阻断，
只有 `--strict` 才把 error 变成非零退出。

## 帧的来源

两条：`--frames`（已有 PNG 目录，CI 里可以缓存复用）或现取（调
`hyperframes snapshot`，需要 Node + Chrome）。取帧命令与口径见
`references/rendering.md`「官方校验命令」——本模块只是把它的产物变成判词。
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

# 版式判据的唯一真源在 _segments（scripts/ 已由 run_gate 的调用方放进
# sys.path）；这里只借用"哪些版式是满幅图"这一件事，不另抄一份 ("canvas","plate")。
from _segments import (FULL_BLEED_LAYOUTS, NO_SLOT_LAYOUTS,  # noqa: E402
                       is_full_bleed)
from _script_utils import remove_if_exists  # noqa: E402
# 取帧命令的构造与渲染侧同一份：包名回落、npx 定位、Windows .cmd shim 处理
# 都只在 _render_backend 里写过一遍，这里不另抄（抄的那版已经在 Windows 上
# 拉不起 npx，且 CTV_HYPERFRAMES_PACKAGE 设成空串时会把 "" 传给 npx）。
from _render_backend import (hyperframes_command,  # noqa: E402
                             hyperframes_spec, resolve_command)

# ── 判据（全部是"成片可读性"的直接翻译，不是手感）─────────────────────
# 槽位版式配图区的"稀薄"下限：图槽里不到 2.5% 的像素是**细节**，就等于图槽
# 里没有东西。**这个数是量出来的，不是拍的**——按新的局部对比度口径（见
# `_ink_in_box`）实测同批真实帧：
#   空图槽（只有渐变 + 网格线）        0.00%
#   一行 36px 字 + 一条细线（审计实测） 1.7%（旧口径量出来的数，方向一致）
#   散射示意图（细线 + 光晕）          7.41%
#   三棱镜示意图                       17.29%
#   柱状图                             23.72%
# 线画在 0% 与 7.4% 之间偏保守的一侧：宁可漏报"还算能看"，也不要把合格的极简
# 示意图（一个跨页箭头、一条时间轴）判成空。
SLOT_INK = 0.025
# 图槽内判定"有细节"的阈值：像素与**它自己所在位置的模糊版**差多少才算细节。
# 取 12 而非 6：模糊半径 24px 的高斯会把细线抹成一片缓坡，6 会把缓坡整条算成
# 细节；12 滤掉缓坡、留下笔画边缘。实测同批帧 thr=8/12/16 三档，空槽恒为
# 0.00%、有图分别为 14~38% / 6~31% / 5~26%，12 是区分度与灵敏度的平衡点。
INK_DELTA = 12
# 局部对比度的"底"由多大半径的模糊估出：必须远大于笔画宽度（CJK 正文约
# 0.07em×40px ≈ 3px）又远小于图槽短边（735px），否则要么把字一起抹平、
# 要么抹不掉渐变。24px 同时满足两头：字与线是高频，留下来；光晕与渐变是低频，
# 被抵消。
INK_BLUR_RADIUS = 24
# 像素被判"有内容"的阈值（与背景色的通道差）。取 10 是为了滤掉编码噪声与
# 渐变底那 1-2 级的抖动；压在它之下的字在手机上本来也读不出来。
#
# **这条判据只用于整帧覆盖率，而整帧覆盖率只用来判 `empty_page`（满幅页）**。
# 审计实测它同样被氛围光击穿：同一张零内容纯背景页，换 8 个真实 accent，
# 覆盖率从 0.15% 到 7.00%，跨过 EMPTY_COVERAGE=0.6% —— 暖色辉光（#ffd54f
# 7.00%）假通过、冷色（#ef5350 0.15%）正确报警，量的是辉光色阶不是内容。
# 所以满幅页的"空"也改走局部对比度（见 `_cover_detail`）：辉光被自己的模糊版
# 抵消，只剩真正的笔画与图形。
CONTENT_DELTA = 10
# 满幅页判"空"用的细节覆盖率下限。改口径后重新实测：零内容页 0.00%，而一块
# 96×96 的实心块在局部对比度下只贡献边缘（周长 384px × 约 2px 过渡带），
# 远低于 0.6%——所以这条线要重定。0.6% 在 1080×1440 上相当于约 9300 个细节
# 像素，约等于一行 40px 字的量级（实测一行字幕约 0.4%~0.9%）。
EMPTY_COVERAGE = 0.006
# 两次采样之间"动了"的像素占比下限：低于它 → 这两帧之间没有发生任何视觉事件。
# 1.2% ≈ 一页运镜在爬（Ken Burns 6%/s 在 2 秒间隔上只有 0.2–0.4%），
# 也远高于压缩噪声。这一条同时用于"换页"判据（见下面的 SWITCH_RATIO）。
MOTION_MIN = 0.012
# 换了"大半屏"的像素占比高于它 → 这是一次换页，不是页内演进。
#
# 原值 35% 是按"不透明照片铺满整屏"拍的，实测与真实换页差一个数量级：透明底
# SVG 线稿换页只翻新 2.4%~2.6%（差 14 倍），空图槽换页 5.9%~8.9%（差 5 倍），
# 只有塞不透明照片才够 33%。35% 下这条判据恒不触发——实测一次"换页早于口播
# 3.0s"的真实片子，判词里只有 dead_seconds，没有 switch_skew。
#
# 现按实测重定。分离"跨段边界"与"段内"两类采样对：
#   无配图：跨段 5.86%~19.81%，段内最大 3.86%、中位 1.66%
#   有配图：跨段 17.51%~33.65%，段内最大 11.79%、中位 2.65%
# 取 5.0%：高于无配图的段内最大值（3.86%），低于跨段最小值（5.86%）。有配图时
# 段内那 11.79% 是配图入场补间（scale 1.06→1 的收拢），它确实是一次"大动作"，
# 被判成换页后只会在段内多报一条 skew——而 skew 判的是"读数与段起点的偏移"，
# 段内读数离段起点远，会被 `gap + SWITCH_TOLERANCE` 的容差吸收（实测 1.0s 步长
# 下容差 1.5s）。真正的换页错位是整段量级的偏移，容差拦不住。
SWITCH_RATIO = 0.05
# 死帧判据：连续不动超过这么多秒就报。3 秒是"一句话说完还没等到任何画面
# 变化"的下限；3b1b 式的讲解在 3 秒里至少有一次视觉事件。
DEAD_SECONDS = 3.0
# 换页时刻与句子时间轴的容差：超过就是声画不同步。0.5s 是"看出来了"的量级。
SWITCH_TOLERANCE = 0.5
# 每段最少采样数（段很短时按段长均分，但至少要这么多点才判得动"死帧"）。
MIN_SAMPLES_PER_SEG = 3

# 图槽顶部"空带"占图槽高度的下限：超过它就是构图偏置（`canvas_top_gap`）。
#
# `canvas_thin` 只量**总量**——图槽里有多少细节；量不出**分布**。实测同一批真实
# 帧里有这么一类画面：图槽 735px 高，底部 543px 塞满了三棱镜与七色光带，
# 顶部 176~192px 一片空白。总量 17.29% 远超 `SLOT_INK`，判"有内容"；但观众
# 看到的是"图挤在下半截，上面空出一条"，而空条上面紧挨着标题区，两块空白连成
# 一片——这正是版式审美要抓的东西，量总量永远抓不到。
#
# 阈值按实测重定（逐行细节密度 < `BAND_EMPTY` 记为空行，从顶向下数连续空行）：
#   柱状图（合格，主体居中）        80px  = 11%
#   开屏页（合格）                  64px  =  9%
#   三棱镜（偏置，主体压在下半截） 160~192px = 22%~26%
# 20% 落在两侧各 1.8 倍余量处：高于合格帧最大值（11%）的两倍不到一点，低于偏置
# 帧最小值（22%）。**只判顶部**：底部留白是示意图的常规收尾（图注、坐标轴、
# 落款都在下面），实测同批帧底部空带最大 96px = 13%，从未接近这条线——判底部
# 等于加一条永不触发的判据。
SLOT_TOP_GAP = 0.20
# 逐行量细节密度的行高（px）。16px 是一行 40px CJK 字的 0.4 倍：够细到能分辨
# "这一条是空的"，又够粗到不让单根 1px 细线的行噪声把空带切碎。
BAND_STEP = 16
# 单行算"空"的细节密度上限。取 0.2%：一行 16px 里只有不到 0.2% 的像素是细节
# （约 31 个像素/980px 宽），在手机上是看不出任何图形的一行。实测偏置帧顶部
# 空带的行密度是 0.00%，而合格帧第一行有内容时最低 0.4%。
BAND_EMPTY = 0.002
# 判据的严重度。**全部是 error 档**：五条判据量的都是"这一页坏了"——图槽里
# 没东西、图槽上半截空着、整页是空的、一段里画面没替旁白做任何事、声画对不上；
# `no_frames` 量的是"这一眼没看成"。
#
# 判据的 kind 必须**有人发射**才有意义，不为假想中的判据先占坑
# （曾登记过一个 `temporal_budget` 却从未实现）。
# 登记一个不会产生的 kind，读者（和 agent）会以为那里有一条判据——测试里
# 还得造一条假判词来验分流，等于拿假数据证明真契约。真要引入"事件密度"
# 这条，先跑够真实片子取到基线、连同实现一起加，不要在表里先占位。
# `--strict` 只让 error 判非零；warn 档由 `_error_issues` 自动排除，不拖垮交付退出码。
ISSUE_ERROR = "error"
ISSUE_WARN = "warn"          # 观感/节奏建议档：提示作者看 contact sheet，不一票否决
ISSUE_SEVERITY = {
    # 只有「画面真空了」和「帧没取成」是硬问题；稀、顶空、3 秒没动、换页轻微错位
    # 都可能是作者有意的静态阅读页/慢镜头/留白构图，降为 warn（gate.py 映射 soft）。
    "canvas_thin": ISSUE_WARN,
    "canvas_top_gap": ISSUE_WARN,
    "empty_page": ISSUE_ERROR,
    "dead_seconds": ISSUE_WARN,
    "switch_skew": ISSUE_WARN,
    # 取帧/读帧层面的问题不是"画面坏了"，是"这一眼没看成"
    "no_frames": ISSUE_ERROR,
}


def severity(kind):
    """判词类型 → 严重度；未登记的按 error（新判据默认要人当真）。"""
    return ISSUE_SEVERITY.get(kind, ISSUE_ERROR)


def _error_issues(issues):
    """筛出 error 档判词。

    优先读判词自带的 `severity`（`_issue` 写进去的那一份），只有老报告/
    外部造的判词没有这个字段时才回查 kind 登记表。不能反过来——那样判词上的
    severity 就是个装饰：`_issue` 写了 warn、这里按名字一查又算成 error，
    两处各说一套而只有一处生效，将来真要加 warn 档会踩到。
    """
    return [it for it in issues
            if (it.get("severity") or severity(it.get("kind"))) == ISSUE_ERROR]


class PillowMissing(RuntimeError):
    """缺 Pillow。**不能是 SystemExit**：本模块的编排入口 `run_gate` 承诺
    "不阻断、不 sys.exit"，而 SystemExit 不是 Exception 子类，run.py 里
    `except Exception` 接不住它——成片已渲染完、报告已写一半，进程却以
    "Pillow 没装"的退出码收场，读起来像渲染失败。RuntimeError 能被现有
    `except RuntimeError` 接成一条 `{"error": ...}` 判词，走"门禁未完成"那条路。
    """


def _load_pil():
    """Pillow 是可选依赖（见 SKILL.md「环境」）。缺了就说清楚缺什么、怎么装。"""
    try:
        from PIL import Image, ImageChops, ImageFilter  # noqa: F401
        return Image, ImageChops, ImageFilter
    except ImportError:
        raise PillowMissing(
            "[error] 观感门禁需要 Pillow（它要吃帧的像素）：pip install pillow。"
            "本门禁是可选的一道验收，缺依赖不影响出片。") from None


def sample_times(segments):
    """按段生成采样时刻。

    每段取「起点 + 若干等分点 + 终点前一点点」：等分点保证段中段的死帧不会被
    漏掉，终点前那一点是"这一页最后一次变动之后还剩下多少静止"的证据。
    整页画布段（layout=canvas）没有字幕可读，采样更密——那里每一秒的静止
    都是纯空白。

    采样避开句子起点 ±0.25s：换句那一帧字幕在动，会掩盖"画面没动"这件事。
    """
    out = {}
    for seg in segments:
        sid = seg["id"]
        sents = seg.get("sentences") or []
        if not sents:
            continue
        t0 = float(sents[0]["start_time"])
        last = sents[-1]
        t1 = float(last["start_time"]) + float(last["duration"])
        span = max(0.0, t1 - t0)
        # 采样步长必须**明显小于 `DEAD_SECONDS`**，否则死帧判据数学上不可达：
        # 死帧要求连续静止区间 ≥3.0s，而 2.0s 步长下一段静止恒为 2.0s < 3.0s，
        # 要触发必须连续两段都静止（4.0s）——实测每段都有字幕换句把变化率顶过
        # MOTION_MIN，连续两段静止从未出现。实测 29.4s 的片子全部 19 个相邻
        # 采样对里，最长静止段 2.21s，判词 0 条。
        # 取 1.0s：一段静止 1.0s、三段连静止 3.0s 达标，判据真正可达；实测
        # 29.4s 片子的取帧数从 20 升到约 33，仍是秒级。
        # 满幅页（整页画布 / 图版）再密一档：那里没有字幕层在动，静一秒就是空一秒。
        step = 0.75 if is_full_bleed(seg) else 1.0
        n = max(MIN_SAMPLES_PER_SEG, int(span // step) + 1)
        # 起点后让 0.6s 起来（擦除与入场补间都在这段里），末点收在终点前 0.4s
        lo = t0 + 0.6
        hi = max(lo + 0.1, t1 - 0.4)
        marks = [round(lo + (hi - lo) * i / (n - 1), 2) for i in range(n)]
        cues = {round(float(x["start_time"]), 2) for x in sents}
        kept = []
        for m in marks:
            if any(abs(m - c) < 0.25 for c in cues):
                m = round(m + 0.3, 2)
            if m not in kept:
                kept.append(m)
        out[sid] = kept
    return out


def _read_frame(path):
    Image, _, _ = _load_pil()
    return Image.open(path).convert("RGB")


def _bg_color(img):
    """页底色：取四角与四条边中位点的中位数。

    不取"众数"是因为深色主题的底是渐变，众数会被某一条色带吃掉；四角加边中
    九点取中位数，对"角落恰好有个元素"这种情况也稳。
    """
    w, h = img.size
    pts = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1),
           (w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2),
           (w // 2, h // 2)]
    px = [img.getpixel(p) for p in pts]
    med = tuple(sorted(c[i] for c in px)[len(px) // 2] for i in range(3))
    return med


def _mask(img, bg, delta=CONTENT_DELTA):
    """内容掩膜：与页底色差超过 delta 的像素。返回 PIL 单通道图（255=有内容）。"""
    Image, ImageChops, _ = _load_pil()
    solid = Image.new("RGB", img.size, bg)
    d = ImageChops.difference(img, solid).convert("L")
    return d.point(lambda v: 255 if v > delta else 0)


def _ratio(mask):
    hist = mask.histogram()
    total = mask.size[0] * mask.size[1]
    return hist[255] / total if total else 0.0


def _diff_ratio(a, b, delta=CONTENT_DELTA):
    """两张帧之间"变了"的像素占比。"""
    _, ImageChops, _ = _load_pil()
    d = ImageChops.difference(a, b).convert("L")
    m = d.point(lambda v: 255 if v > delta else 0)
    return _ratio(m)


def _issue(kind, sid, msg, **extra):
    """一条判词。`severity` 是派生量，不让调用方自己传：传了就会有两处各说一套。"""
    d = {"kind": kind, "severity": severity(kind), "seg": sid, "msg": msg}
    d.update(extra)
    return d


def slot_rect(aspect):
    """槽位版式里**图槽**在整帧上的位置（左, 上, 宽, 高，px）。

    为什么要把这个矩形写下来而不是"整帧一起看"：图槽外的标题、tagline、
    句子流、进度条一直都占着面积，整帧覆盖率被它们撑到 95% 以上，图槽里是空
    的还是满的根本量不出来。这一条是"图里到底有没有东西"唯一量得准的口径。

    几何真源是 `_template.py` 的 `layout.<画幅>`（`image` 的宽高 + 卡内边距 +
    标题区高度）；这里只做**同一份模板的换算**，不抄任何像素常量：

    - 竖屏：卡内左右各 `segCard.padding`，图框 `image.width × image.height`，
      横向居中（`image.marginSide` 为 0 时两轴同宽，不用再算）；纵向从标题区
      下沿起算——标题区 = `title.top` + 行高 × 行数 + tagline（含 marginTop）。
    - 横屏：左栏 `textCol.width` + `columnGap` 之后是图框，纵向居中
      （`margin` 上下对称）。

    读不出模板（Pillow 之外还要读模板，缺了就退回整帧）时返回全帧矩形。
    """
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from _template import get_canvas, load_template
        tpl = load_template()
        cw, ch = get_canvas(aspect)
        L = tpl["layout"]["vertical" if aspect in ("portrait", "vertical") else "landscape"]
        iw, ih = int(L["image"]["width"]), int(L["image"]["height"])
        if aspect in ("portrait", "vertical"):
            pad = float(str(L["segCard"]["padding"]).split()[0].rstrip("px"))
            # 标题区高度：title.top（上边距）+ 两行标题（maxLines 是钳制上限，
            # 留满量的余量）+ tagline 一行 → 取"最坏情况"当图框上界，
            # 这样框只会框小、不会把标题算进配图区（框小了只会低估墨水）。
            t_fs = float(L["title"]["fontSize"])
            lines = int(L["title"].get("maxLines", 2))
            tag = float(L["tagline"]["fontSize"]) * float(L["tagline"]["lineHeight"]) \
                + float(L["tagline"]["marginTop"])
            top = float(L["title"]["top"]) + t_fs * 1.25 * lines + tag
            return (int(pad), int(top), iw, ih), (cw, ch)
        left = float(L["margin"]) + float(L["textCol"]["width"]) + float(L["textCol"]["gap"])
        top = (ch - ih) / 2
        return (int(left), int(top), iw, ih), (cw, ch)
    except (KeyError, TypeError, ValueError, OSError) as e:
        # 读不出模板**必须出声**：这里返回 (None, None) 会让上面 ink 全为 None，
        # 「画布稀薄」判据整条静默消失——排查时看到的是"没报"，而不是"报不了"。
        # 反过来接 Exception 更糟：它会把"代码写错"（AttributeError/NameError）
        # 也吞成"模板不对"，于是门禁永远绿、问题永远查不到。
        print(f"[warn] 观感门禁读不出 {aspect} 的图槽矩形"
              f"（{type(e).__name__}: {e}）——本轮跳过「画布稀薄」判据",
              file=sys.stderr)
        return None, None


def _ink_in_box(img, box):
    """图槽内的"墨水占比"：框内**细节**像素占比（与局部底色有差别的比例）。

    **背景按"该处自己的底"逐点估，不取一个全框统一的色**：模板给每一页铺了
    `.seg-card::after` 氛围光——一团大半径径向渐变，中心比四角亮 12~25 个色阶
    （实测五点像素 (8,9,12)/(13,15,19)/(10,12,15)/(12,16,20)/(16,26,33)，跨度
    46 色阶）。拿任何一个单色当基准，这团渐变本身就被算成墨迹。

    旧实现取"四角+中心五点中位数"当全框背景，再用 `INK_DELTA=6` 判墨迹，实测
    后果是**判据与内容反相关**：

        空图槽（只有渐变 + 网格线）      24.93%   ← 判"有内容"
        塞了三棱镜示意图                38.35%
        合格折线图（审计实测）           3.48%   ← 比空槽还低 7 倍

    `SLOT_INK=2.5%` 因此恒过，空图槽判词 0 条——而"段落没有配图时标题与句子流
    之间是一整块空画布"正是本模块 docstring 里写明要抓的那个画面。

    现在改为**局部对比度**：每个像素与"它自己所在位置的大半径模糊版"比较。
    渐变与光晕是低频的，被自己的模糊版抵消；文字、线条、色块是高频的，留下来。
    判据因此只对"细节"敏感，与背景怎么渐变无关。实测同批帧：

        空图槽        0.00%
        三棱镜示意图  17.29%
        散射示意图     7.41%
        柱状图        23.72%

    代价：图里若有**大片纯色块**（不透明照片的平坦区域）不计入墨迹——但那类
    素材的边缘/纹理仍会贡献读数，且槽位版式配 SVG 示意图是主要用法。整页画布
    与图版不走这条判据（它们按 `EMPTY_COVERAGE` 判整帧），不受影响。
    """
    left, top, w, h = box
    crop = img.crop((left, top, min(left + w, img.size[0]), min(top + h, img.size[1])))
    if crop.size[0] < 8 or crop.size[1] < 8:
        return None
    Image, ImageChops, ImageFilter = _load_pil()
    gray = crop.convert("L")
    blur = gray.filter(ImageFilter.GaussianBlur(radius=INK_BLUR_RADIUS))
    d = ImageChops.difference(gray, blur)
    return _ratio(d.point(lambda v: 255 if v > INK_DELTA else 0))


def _top_gap_in_box(img, box):
    """图槽**顶部**连续空带的高度（px），按逐行细节密度数出来。

    与 `_ink_in_box` 同一套局部对比度口径，只是把读数按行摊开：先算出框内每一行
    的细节密度（`BAND_STEP` 一档），再从顶向下数**连续**低于 `BAND_EMPTY` 的行。

    返回 `None` 表示量不了（框太小），调用方按"这条判据本轮不判"处理——与
    `_ink_in_box` 一致，不拿 0 冒充"空带为零"。

    为什么只数顶部：见 `SLOT_TOP_GAP` 的实测——底部留白是示意图的常规收尾
    （图注、坐标轴都在下面），同批真实帧底部空带最大 13%，判它等于加一条永不
    触发的判据。
    """
    left, top, w, h = box
    crop = img.crop((left, top, min(left + w, img.size[0]), min(top + h, img.size[1])))
    W, H = crop.size
    if W < 8 or H < 8:
        return None
    Image, ImageChops, ImageFilter = _load_pil()
    gray = crop.convert("L")
    blur = gray.filter(ImageFilter.GaussianBlur(radius=INK_BLUR_RADIUS))
    d = ImageChops.difference(gray, blur)
    mask = d.point(lambda v: 255 if v > INK_DELTA else 0)
    empty_rows = 0
    for y in range(0, H, BAND_STEP):
        y1 = min(y + BAND_STEP, H)
        hit = mask.crop((0, y, W, y1)).histogram()[255]
        if hit / (W * (y1 - y)) >= BAND_EMPTY:
            break
        empty_rows += y1 - y
    return empty_rows


def _cover_detail(img):
    """整帧的**细节**覆盖率：与 `_ink_in_box` 同一套局部对比度口径，只是框是整帧。

    满幅页（整页画布 / 图版）判"空"必须用它，不能用 `_mask(img, bg)` 那套
    "与页底色的差"：审计实测同一张零内容纯背景页，换 8 个真实 accent，覆盖率
    从 0.15% 到 7.00%，跨过 `EMPTY_COVERAGE` —— 暖色辉光假通过、冷色正确报警。
    判据量的是辉光色阶，不是内容；换成局部对比度后辉光被自己的模糊版抵消。
    """
    Image, ImageChops, ImageFilter = _load_pil()
    gray = img.convert("L")
    blur = gray.filter(ImageFilter.GaussianBlur(radius=INK_BLUR_RADIUS))
    d = ImageChops.difference(gray, blur)
    return _ratio(d.point(lambda v: 255 if v > INK_DELTA else 0))


def _hero_opening_seconds(title):
    """开屏 hero 的入场编排到几秒收尾（上界，秒）。

    从模板 `animation.opening.hero` 算：每个部件 `delay + duration`，逐字/逐行
    错峰按标题字数与章节数（上限 6，同 points 条数上限）补足余量。读不出模板
    返回 0（此时不豁免——宁可多报，不要静默放宽门禁）。
    """
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from _template import load_template
        hp = load_template()["animation"]["opening"]["hero"]
        n_chars = max(1, len(re.sub(r"\s", "", title)))
        return max(
            hp["kicker"]["delay"] + hp["kicker"]["duration"],
            hp["title"]["delay"] + hp["title"]["duration"]
            + hp["title"]["stagger"] * max(0, n_chars - 1),
            hp["title"]["delay"] + hp.get("blurDuration", 0.0),
            hp["rule"]["delay"] + hp["rule"]["duration"],
            hp["chapters"]["delay"] + hp["chapters"]["duration"]
            + hp["chapters"]["stagger"] * 5,
        )
    except (KeyError, TypeError, ValueError, OSError):
        return 0.0


def analyze(frames, segments, aspect="portrait"):
    """帧序列 → 判词。

    Args:
        frames: [{"t": 秒, "path": 帧 PNG 路径}]，按 t 升序。
        segments: manifest 的 segments（带 sentences 时间轴与 layout）。
        aspect: 画幅，决定图槽的位置。

    Returns:
        dict：issues（判词列表）、segs（每段统计）、changes（逐次采样的变化率）。
    """
    issues = []
    if not frames:
        return {"issues": [_issue("no_frames", None, "没有取到任何帧")],
                "segs": {}, "changes": []}
    frames = sorted(frames, key=lambda f: f["t"])
    imgs = [_read_frame(f["path"]) for f in frames]
    bg = _bg_color(imgs[0])
    box, _canvas = slot_rect(aspect)

    cover = [_cover_detail(im) for im in imgs]
    ink = [_ink_in_box(im, box) if box else None for im in imgs]
    gap = [_top_gap_in_box(im, box) if box else None for im in imgs]
    # 段**终点**按下一段的起点算，不是按"末句起点 + 时长"：两者之差正是句间
    # gap（默认 0.4s），按后者算会在两段之间留一条缝，缝里的换页读数就落到
    # "谁都不属"上、被判成相邻段的错。
    #
    # **下一段的起点必须跨段取**：此前写的是 `nxt[0]`——那是**本段第二句**的
    # 起点，不是下一段。多句段落的 t1 因此被压到第 2 句开头，实测 3 句段
    # 真实段末 10.15s 而 t1=4.48s，**5.67s 的采样点全部无归属**：13 个采样点
    # 里 9 个 owner() 返回 None，per_seg 每段只剩 1 个样本（入场补间还没演完
    # 的那一个），`canvas_thin` 的"最佳状态"判据、`empty_page`、`dead_seconds`
    # 三条同时失去判据——报告却显示"判词 0 条"。
    spans = []
    _starts = []
    for seg in segments:
        sents = seg.get("sentences") or []
        if not sents:
            continue
        _starts.append(float(sents[0]["start_time"]))
    for seg in segments:
        sents = seg.get("sentences") or []
        if not sents:
            continue
        t0 = float(sents[0]["start_time"])
        later = [s for s in _starts if s > t0 + 1e-9]
        t1 = (min(later) if later else
              float(sents[-1]["start_time"]) + float(sents[-1]["duration"]))
        spans.append((seg["id"], seg.get("layout"), t0, t1))

    def owner(t):
        for sid, layout, t0, t1 in spans:
            if t0 - 0.35 <= t < t1 + 0.2:
                return sid, layout
        return None, None

    per_seg = {}
    for f, c, k, g in zip(frames, cover, ink, gap):
        sid, layout = owner(f["t"])
        if sid is None:
            continue
        st = per_seg.setdefault(sid, {"layout": layout, "cover": [], "ink": [],
                                      "gap": [], "times": []})
        st["cover"].append(c)
        st["ink"].append(k)
        st["gap"].append(g)
        st["times"].append(f["t"])

    # 1) 画布稀薄（槽位版式） / 空页（满幅版式）
    for sid, st in per_seg.items():
        if st["layout"] in FULL_BLEED_LAYOUTS:
            empty = [t for t, c in zip(st["times"], st["cover"]) if c < EMPTY_COVERAGE]
            if empty:
                # 两档满幅版的空法不同：整页画布连标题层都不生成，空就是真的一片
                # 空；图版至少还压着标题与一句字幕，所以"空"说的是那张满幅图没
                # 撑起来——判据用同一个覆盖率下限，判词各说各的原因。
                why = ("整页画布段没有字幕层也没有标题层，空就是真的一片空。"
                       if st["layout"] == "canvas" else
                       "图版段那张图没撑起整幅（标题与一句字幕再满也只是几行字），"
                       "画面读起来仍是一页空的。")
                issues.append(_issue(
                    "empty_page", sid,
                    f"{len(empty)}/{len(st['times'])} 个采样点是空页"
                    f"（覆盖最高 {max(st['cover']) * 100:.2f}%，下限 "
                    f"{EMPTY_COVERAGE * 100:.1f}%）——{why}", times=empty))
            continue
        # 没有配图槽的页面（结构性卡 / 文字组件）不量图槽：槽位矩形在那些版式上
        # 框到的是标题与正文，"槽里空不空 / 顶部空多少"对它们没有意义（见
        # `_segments.NO_SLOT_LAYOUTS`）。
        if st["layout"] in NO_SLOT_LAYOUTS:
            continue
        inks = [k for k in st["ink"] if k is not None]
        if not inks:
            continue
        # 判"稀薄"看这一段的**最佳状态**（框里最多有多少东西），不看平均值：
        # 一张合格但留白很大的示意图，均值会被"大图区之外的空"拉下去，
        # 而观众看到的是"这张图到底有没有东西"——那是最大值回答的问题。
        worst = max(inks)
        if worst < SLOT_INK:
            issues.append(_issue(
                "canvas_thin", sid,
                f"图槽里最多只有 {worst * 100:.2f}% 的像素算得上内容（下限 "
                f"{SLOT_INK * 100:.1f}%，{len(st['times'])} 个采样点里没有一个超过）"
                f"——图槽里基本没有东西。这一页剩下的时间只是一块空画布，观众只"
                f"看得到标题和字幕。", ink_max=round(worst, 4)))
            continue
        # 构图偏置：图槽里**有**东西（上面已过 `SLOT_INK`），但压在下面，顶部空出
        # 一条。判"最佳状态"与 `canvas_thin` 同理——取该段**最小**空带（入场补间
        # 会让靠前的采样点整槽都还没显形，那不是构图问题）。
        gaps = [g for g in st["gap"] if g is not None]
        if gaps and box:
            best = min(gaps)
            _bh = box[3]
            if _bh > 0 and best / _bh > SLOT_TOP_GAP:
                issues.append(_issue(
                    "canvas_top_gap", sid,
                    f"图槽顶部有 {best}px（占图槽高 {best / _bh * 100:.0f}%）是空的"
                    f"（下限 {SLOT_TOP_GAP * 100:.0f}%，{len(gaps)} 个采样点里"
                    f"最少的也有这么多）——图槽里并不是没东西，但主体被压在下半截，"
                    f"上面空出一条与标题区连成一片。示意图的纵向构图应当撑满图槽，"
                    f"顶部留白是底部留白的收尾位置，不是起头位置。",
                    top_gap_px=int(best), top_gap_ratio=round(best / _bh, 4)))

    # 2) 死帧连片 / 3) 换屏
    changes = []
    for i in range(1, len(frames)):
        r = _diff_ratio(imgs[i - 1], imgs[i])
        changes.append({"t0": frames[i - 1]["t"], "t1": frames[i]["t"],
                        "ratio": round(r, 5)})
    runs = []
    for c in changes:
        if c["ratio"] >= MOTION_MIN:
            continue
        if runs and abs(runs[-1][1] - c["t0"]) < 1e-6:
            runs[-1][1] = c["t1"]
        else:
            runs.append([c["t0"], c["t1"]])
    for a, b in runs:
        if b - a >= DEAD_SECONDS:
            sid, layout = owner((a + b) / 2)
            # "停在那里让人读"的页不判死帧：agenda 投影卡与无图槽的组件版式
            # （hero 封面/带走清单、statement 文字海报、points 要点列表）本来就是
            # 一屏静态信息，"动了"反而是干扰。死帧判据针对的是**讲解段**——那里
            # 每 3 秒都该有一件新事情发生。
            if layout in NO_SLOT_LAYOUTS:
                continue
            issues.append(_issue(
                "dead_seconds", sid,
                f"{a:.1f}s–{b:.1f}s 共 {b - a:.1f}s 画面几乎不动（相邻采样变化 "
                f"< {MOTION_MIN * 100:.1f}%）——这段只能是字幕在推进，画面没有"
                f"替旁白做任何事。每 {DEAD_SECONDS:g}s 至少该有一次看得见的"
                f"视觉事件。",
                t0=a, t1=b, layout=layout))

    # 4) 换页时序
    #
    # 判据的前提：**落在某一段区间内的大动作不是换页**。配图入场的
    # scale 1.06→1 收拢、整页画布的推镜同样能翻新 11%~12% 的像素，把它们当
    # 换页会报出一串假 skew——实测有配图的片子每段都多报一条，偏移 0.6s 恰好
    # 压过 `gap + SWITCH_TOLERANCE` 的容差（2.1+0.5）。
    #
    # 而"换页"这个事件在时间轴上有两种落点，两种都要判：
    #   - **盖住段起点**（t0 < 段起点 <= t1）：正常的页界换页，判它与该段口播
    #     起点是否对齐；
    #   - **落在段间缝隙里**（不属于任何段）：换页早于或晚于口播，页界已经被
    #     错开——这正是"声画不同步"最典型的形态，绝不能因为"没盖住段起点"
    #     就放过（`test_page_switch_ahead_of_voice_is_flagged` 钉的就是这一条：
    #     画面 4.3s 翻页、下一段 8.0s 才开口）。
    #
    # 所以排除的有两种：**读数整个落在某个多句段的区间内部**（`t0 >= 段起点`
    # 且 `t1 <= 段终点`）——那是页内演进；以及**同一段已经有过一次换页读数之后**
    # 仍落在本段里的大变化（`_switched`）——那是这一页自己的入场编排（配图收拢 /
    # 标题揭示）。单句段的入场补间可以跨过一个采样间隔，不设这条就把入场尾巴读成
    # 第二次换页。单句段**第一次**出现的大变化仍然要判：一句话的段内部不会有别的
    # 整屏翻新，它只可能是换页提前或延后了——那正是要报的东西。
    # 开屏自己的入场编排不是换页。首屏 t=0 就在场、不做擦除（见 html_renderer
    # 的首屏规则），它的标题/水印/强调线从首帧起演——大位移会让相邻采样帧的
    # 变化率超过 `SWITCH_RATIO`，被下面的"与段起点对齐"读数当成一次迟到的
    # 换页。窗口上界从模板 `animation.opening.hero` 的收尾时刻算，不抄数字。
    _opening_entrance = 0.0
    if spans and spans[0][1] == "hero":
        _open_seg = next((sg for sg in segments if sg["id"] == spans[0][0]), {})
        _opening_entrance = _hero_opening_seconds(_open_seg.get("title") or "")
    _multi = {sid for sid, sents in
              ((s["id"], s.get("sentences") or []) for s in segments)
              if len(sents) > 1}
    # 自带页内演出的段：推演图自动 cues 点亮节点、整页画布/手写 beats 的分步推进，
    # 一次整组变色实测能翻新 6%~12% 像素（> SWITCH_RATIO）。这些大变化发生在段内
    # 是设计好的节拍、不是换页；不排除的话，单句段里 3~5 秒处来一次这样的跳变，会被
    # 「单句段第一次大变化 = 换页」的规则读成声画不同步（实测一张干净的推演图页被
    # 报 switch_skew）。判定同样按数据（manifest 的 layout / beats），不认画面长相。
    _beats_seg = {
        seg["id"] for seg in segments
        if seg.get("layout") in ("diagram", "canvas") or seg.get("beats")
    }
    _switched = set()
    for c in changes:
        if c["ratio"] <= SWITCH_RATIO:
            continue
        t = c["t1"]
        if not spans:
            continue
        # 看**窗口起点**：变化发生在 (t0, t1] 之间，t0 还在入场窗口里就是入场
        # 编排的尾巴（读数用 t1 会把那一帧的落定算到窗口外面去）。
        if _opening_entrance > 0.0 and c["t0"] < spans[0][2] + _opening_entrance:
            continue                      # 开屏自己的入场编排，不是换页
        inside = any(sid in _multi and s0 <= c["t0"] and t <= s1
                     for sid, _lay, s0, s1 in spans)
        if inside:
            continue                      # 多句段内的页内演进，不是换页
        if any(sid in _beats_seg and s0 <= c["t0"] and t <= s1
               for sid, _lay, s0, s1 in spans):
            continue                      # 推演图 / 画布 beats 的页内节拍，不是换页
        _near0 = min(spans, key=lambda s: abs(s[2] - t))
        if (_near0[0] in _switched and _near0[2] <= c["t0"] and t <= _near0[3]):
            # 这一段已经有过一次换页读数（哪怕在容差内）——之后仍落在本段里的
            # 大变化是该页自己的入场编排（配图收拢 / 标题揭示）或页内演进，
            # 不是又一次换页。单句段同样成立：入场补间可以跨过一个采样间隔。
            continue
        gap = t - c["t0"]
        # 容差 = 采样网格 + 渲染起点：帧是**采样时刻**拍的，一次换页的真实发生
        # 时刻落在 (上一次采样, 这一次采样] 之间，读数天然带一个"采样间隔"的
        # 正偏。所以判据是 `|off| > 采样间隔 + SWITCH_TOLERANCE`，而不是硬容差
        # ——否则采样越稀、判词越多，而那读的是网格不是片子。
        #
        # 候选必须是**全部** spans：先按同一条容差筛一遍再判，筛完剩下的条条
        # 都落在容差内，`abs(off) > 容差` 恒假、整条永不触发——这道门禁等于
        # 不存在，而成片里换页与旁白错开两三秒是能一眼看出来的。
        near = min(spans, key=lambda s: abs(s[2] - t))
        off = t - near[2]
        # "这次换页属于谁"的判据是**这一页从下一段口播起点起才算数**：读数 t
        # 早于任何一个段起点时（开屏页在容器里先挂着、第一段还没开播），
        # `near` 一定是第一段，`off` 是个大负值，判词会写成"第一段声画不同步"
        # ——而画面上此刻是开屏页，第一段一秒都还没开始。两端都把读数钳回
        # [首段起点, 末段起点]，只有"页内错位"才可能是真的声画不同步。
        if spans and not (spans[0][2] <= t <= spans[-1][2]):
            near, off = None, None
        if near is not None:
            _switched.add(near[0])
        if near is not None and abs(off) > gap + SWITCH_TOLERANCE:
            issues.append(_issue(
                "switch_skew", near[0],
                f"换页读数在 {t:.2f}s（上一次采样 {c['t0']:.2f}s），而该段口播从 "
                f"{near[2]:.2f}s 开始——即便按采样间隔 {gap:.1f}s 全算进去，偏移仍有 "
                f"{abs(off) - gap:.2f}s 说不通，画面与旁白不同步。",
                t=t, seg_start=near[2]))

    return {
        "issues": issues,
        "segs": {sid: {"layout": st["layout"],
                       "samples": len(st["times"]),
                       "cover_min": round(min(st["cover"]), 5),
                       "cover_max": round(max(st["cover"]), 5),
                       "ink_min": (round(min([k for k in st["ink"] if k is not None]), 4)
                                   if any(k is not None for k in st["ink"]) else None),
                       "top_gap_min": (min([g for g in st["gap"] if g is not None])
                                       if any(g is not None for g in st["gap"]) else None),
                       "times": st["times"]}
                 for sid, st in per_seg.items()},
        "changes": changes,
        "bg": bg,
        "slot_box": box,
    }


def contact_sheet(frames, out_path, cols=4, thumb=(360, 480)):
    """拼 contact sheet：一格一帧，左上角标时刻。给人（和模型）一眼看全片。"""
    Image, _, _ = _load_pil()
    from PIL import ImageDraw
    if not frames:
        return None
    frames = sorted(frames, key=lambda f: f["t"])
    rows = (len(frames) + cols - 1) // cols
    tw, th = thumb
    sheet = Image.new("RGB", (cols * tw, rows * th), (16, 18, 22))
    draw = ImageDraw.Draw(sheet)
    for i, f in enumerate(frames):
        im = _read_frame(f["path"])
        im.thumbnail((tw, th - 22))
        x = (i % cols) * tw
        y = (i // cols) * th
        sheet.paste(im, (x + (tw - im.size[0]) // 2, y + 22))
        draw.text((x + 8, y + 5), f"{f['t']:.1f}s", fill=(235, 240, 246))
    sheet.save(out_path, quality=88)
    return out_path


def _scan_frames(dirpath):
    """目录里的帧 → [(t, path)]，按名字里的时刻排序（snapshot 的命名是
    `frame-NN-at-XX.XXs.png`）。同时兼容 `<目录>/snapshots/` 这种上一层的布局。"""
    pairs = []
    for root, _dirs, files in os.walk(dirpath):
        for name in files:
            m = re.match(r"frame-\d+-at-([\d.]+)s\.png$", name)
            if m:
                pairs.append((float(m.group(1)), os.path.join(root, name)))
    pairs.sort()
    return pairs


def _snapshot(project, times, outdir, command):
    """调官方 snapshot 取帧。返回 [(t, path)]；失败时抛出带原因的 RuntimeError。

    `command` 是 hyperframes 的命令前缀（`run.py` 传它自己那一份，含项目内
    的 CLI 路径与钉固版本）；单跑本脚本时用默认的 `npx -y <包名>`。
    """
    if not times:
        return []
    ts = ",".join(f"{t:.2f}" for t in times)
    # 先清空，再取帧：上一次跑留下的帧如果还在，`_scan_frames` 会把**旧帧**当成
    # 这次的产出收下——判词看着有、量的是上一次的编排，而且没有任何一处会报错。
    # 官方 snapshot 默认就清目录，这里再清一次是防止 CLI 换语义 / --keep 类
    # 参数被将来接进来。清在 run 之后会把这一次刚写出来的帧一起删掉。
    shutil.rmtree(outdir, ignore_errors=True)
    # 先拼全参数、**再** resolve，顺序不能反：Windows 上 resolve_command 命中
    # .cmd 时会把整条命令包进 `cmd /c "…"` 字符串，先解析再往后面接子命令，
    # 那些参数就落在 cmd.exe 自己的 argv 里、进不了 /c 的命令体——症状是
    # snapshot 的 --at/-o 整批丢失，取帧按默认值跑（同 `_render_backend
    # .snapshot_frames`，那里踩过一次）。
    cmd = resolve_command(list(command) + ["snapshot", project, "--at", ts,
                                           "-o", outdir])
    try:
        # encoding/errors 必须与 _audio._run_ff / _speech._run_silencedetect 同款
        # 显式指定：text=True 默认按 locale 解码，中文 Windows 是 cp936，而
        # hyperframes 的输出含非 ASCII（中文项目路径、中文报错）时直接抛
        # UnicodeDecodeError。它既不在下面的 except 名单里，run.py 也没兜
        # Exception——成片渲完了、报告还没落盘，整条 run.py 裸栈退出。
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace",
                              timeout=900)
    except FileNotFoundError:
        raise RuntimeError("找不到 npx：本门禁要 Node.js 才能取帧（见 SKILL.md「环境」）")
    except subprocess.TimeoutExpired:
        raise RuntimeError("hyperframes snapshot 超时（900s）")
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "").strip()[-2000:])
    pairs = _scan_frames(outdir)
    if not pairs:
        raise RuntimeError(f"snapshot 没有产出任何帧：{(proc.stdout or '')[-800:]}")
    return pairs


def _frame_cache_key(project, manifest, times, out_dir, command):
    digest = hashlib.sha256()
    digest.update(json.dumps(manifest, sort_keys=True, ensure_ascii=False,
                             default=str).encode("utf-8"))
    digest.update(repr(list(times)).encode("utf-8"))
    digest.update(repr(list(command)).encode("utf-8"))
    root = os.path.realpath(project) if project else ""
    digest.update(root.encode("utf-8", "surrogateescape"))
    excluded = os.path.realpath(out_dir)
    if root and os.path.isdir(root):
        for current, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs
                             if os.path.realpath(os.path.join(current, d)) != excluded)
            for name in sorted(files):
                path = os.path.join(current, name)
                rel = os.path.relpath(path, root)
                digest.update(rel.encode("utf-8", "surrogateescape"))
                with open(path, "rb") as src:
                    while True:
                        chunk = src.read(1024 * 1024)
                        if not chunk:
                            break
                        digest.update(chunk)
    return digest.hexdigest()


def run_gate(project, manifest, out_dir, aspect="portrait", command=None):
    """给编排层用的入口：取帧 → 判词 → 写报告与拼图。**不阻断**、不 sys.exit。

    `run.py` 在成片渲染完之后调它（那时才有一支真片子），也可以调在 HTML 之后
    （那时看的是预览，没有编码损失，判据更干净）。

    Returns:
        dict：{"frames": n, "issues": [...], "contact_sheet": path, "report": path,
               "error": 说明（取帧失败时）}
    """
    try:
        times = sample_times(manifest["segments"])
    except (KeyError, TypeError, ValueError) as e:
        # ValueError 不能漏：段里的 start_time/duration 走 float() 转换，
        # manifest 被手改成非数字字符串时抛的是它。漏了这条，一个脏 manifest
        # 能把整个编排层（run.py）带崩，而本函数的契约是"不阻断、不 sys.exit"。
        return {"error": f"manifest 里读不出时间段：{e}"}
    all_t = sorted({t for ts in times.values() for t in ts})
    frames_dir = os.path.join(out_dir, "frames")
    cache_path = os.path.join(out_dir, "frames.sha256")
    os.makedirs(out_dir, exist_ok=True)
    cmd = command or hyperframes_command()
    try:
        cache_key = _frame_cache_key(project, manifest, all_t, out_dir, cmd)
        with open(cache_path, encoding="utf-8") as cached:
            cached_key = cached.read().strip()
    except FileNotFoundError:
        cached_key = ""
    except OSError as e:
        return {"error": f"无法生成本次取帧缓存指纹：{e}"}
    # 复用必须连内容一起证明：采样时刻相同不代表 HTML、素材或取帧命令没变。
    pairs = _scan_frames(frames_dir) if os.path.isdir(frames_dir) else []
    if (cached_key != cache_key
            or [round(t, 2) for t, _ in pairs] != [round(t, 2) for t in all_t]):
        try:
            remove_if_exists(cache_path)
            pairs = _snapshot(project, all_t, frames_dir, cmd)
        except RuntimeError as e:
            return {"error": str(e)}
        try:
            with open(cache_path, "w", encoding="utf-8") as cached:
                cached.write(cache_key + "\n")
        except OSError as e:
            return {"error": f"无法写入取帧缓存指纹：{e}"}
    frames = [{"t": t, "path": p} for t, p in pairs]
    try:
        result = analyze(frames, manifest["segments"], aspect=aspect)
        sheet = contact_sheet(frames, os.path.join(out_dir, "contact-sheet.jpg"))
    except PillowMissing as e:
        # 帧已经取到了，判不了只是缺依赖：返回 error 让编排层记"门禁未完成"，
        # 不要把它升级成一次失败退出（见 PillowMissing 的 docstring）。
        return {"error": str(e)}
    report = {"manifest": manifest.get("_path"),
              "aspect": aspect, "slot_box": result.get("slot_box"),
              "frames": len(pairs), "contact_sheet": sheet,
              "issues": result["issues"],
              "segs": result["segs"],
              "changes": result["changes"]}
    rp = os.path.join(out_dir, "perceptual_report.json")
    with open(rp, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    return {"frames": len(pairs), "issues": result["issues"],
            "contact_sheet": sheet, "report": rp, "segs": result["segs"]}


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="观感门禁：按段取帧，量空页/死帧/换页时序，产出可复核的判词与 contact sheet",
        epilog="帧来源二选一：--frames <目录>（已有 PNG，CI 可缓存）或 --project "
               "<hf-project>（当场调 hyperframes snapshot 取帧）。不替代 "
               "`hyperframes check`——check 判能不能渲，本门禁判渲出来对不对。")
    ap.add_argument("-m", "--manifest", required=True, help="timing_manifest.json")
    ap.add_argument("--aspect", default="portrait", choices=["portrait", "landscape"],
                    help="画幅（决定图槽的位置，默认 portrait；须与生成 HTML 时的 --aspect 一致）")
    ap.add_argument("--frames", default=None, help="已有帧目录（含 frame-N-at-Xs.png）")
    ap.add_argument("--project", default=None, help="HTML 项目目录（当场取帧）")
    ap.add_argument("-o", "--out", default=None, help="报告输出目录（默认 <帧目录>/perceptual）")
    ap.add_argument("--step", type=float, default=None,
                    help="采样步长（秒）；默认按段长自适应，整页画布段更密")
    ap.add_argument("--package", default=hyperframes_spec(),
                    help="取帧用的 hyperframes 包（默认与渲染同版本）")
    ap.add_argument("--strict", action="store_true",
                    help="有 error 级判词时以退出码 5 结束（交付前用）；默认只报不拦")
    ap.add_argument("--json", action="store_true", help="同时把判词以 JSON 打到 stdout")
    args = ap.parse_args(argv)

    with open(args.manifest, encoding="utf-8") as f:
        manifest = json.load(f)
    segments = manifest["segments"]

    try:
        if args.frames:
            outdir = args.frames
            pairs = _scan_frames(outdir)
            if not pairs:
                raise RuntimeError(f"{outdir} 里没有 frame-N-at-Xs.png")
        elif args.project:
            times = sample_times(segments)
            all_t = sorted({t for ts in times.values() for t in ts})
            if args.step:
                all_t = [all_t[0] + i * args.step
                         for i in range(int((all_t[-1] - all_t[0]) / args.step) + 1)]
            # 帧落到 --out 目录下：取一次帧十几秒到一分钟，而"判词不对→改判据
            # →再判一遍"是常态，留着它才能免掉重复取帧（--frames 直接复用）。
            _out = args.out or os.path.join(args.project, "perceptual")
            os.makedirs(_out, exist_ok=True)
            pairs = _snapshot(args.project, all_t, os.path.join(_out, "frames"),
                              ["npx", "--yes", args.package])
        else:
            ap.error("要 --frames 或 --project 之一")
    except RuntimeError as e:
        print(f"[error] 取帧失败：{e}", file=sys.stderr)
        return 6

    if args.project and len(pairs) < len(all_t):
        # snapshot 少给帧不会自报失败：它按能抓到的时刻交差，于是"20 个采样点
        # 只回来 3 帧"在报告里长得像"整片只有 3 个采样点"，死帧与换页两条判据
        # 因为样本不够而静默失效——判词越少，越像通过。
        print(f"[perceptual][warn] 采样 {len(all_t)} 个时刻，只取回 {len(pairs)} 帧"
              f"——死帧与换页时序两条判据的覆盖会变稀，别把『无判词』读成通过。",
              file=sys.stderr)

    result = analyze([{"t": t, "path": p} for t, p in pairs], segments,
                     aspect=args.aspect)
    out = args.out or os.path.join(args.frames or args.project, "perceptual")
    os.makedirs(out, exist_ok=True)
    sheet = contact_sheet([{"t": t, "path": p} for t, p in pairs],
                          os.path.join(out, "contact-sheet.jpg"))

    report = {"manifest": os.path.abspath(args.manifest),
              "aspect": args.aspect,
              "slot_box": result.get("slot_box"),
              "frames": len(pairs),
              "contact_sheet": sheet,
              "issues": result["issues"],
              "segs": result["segs"]}
    with open(os.path.join(out, "perceptual_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    print(f"[perceptual] {len(pairs)} 帧 → {out}")
    for sid, st in result["segs"].items():
        print(f"  {sid:<8} samples={st['samples']:<3} cover={st['cover_min'] * 100:5.2f}%"
              f"–{st['cover_max'] * 100:5.2f}%  layout={st['layout'] or 'slot'}")
    if result["issues"]:
        for it in result["issues"]:
            print(f"[warn] {it['kind']} @ {it['seg']}: {it['msg']}")
    else:
        print("[perceptual] 无判词：空页、死帧、换页时序三项都过")
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    # --strict 只让 error 档判失败（口径见 ISSUE_SEVERITY）：把 warn 也算进来，
    # 一份合格但节奏舒缓的片子会被 CI 判红，而那时人做的不是改画面、是删参数。
    errs = _error_issues(result["issues"])
    if args.strict and errs:
        print(f"[perceptual][strict] {len(errs)} 条 error 级判词（另有 "
              f"{len(result['issues']) - len(errs)} 条 warn）", file=sys.stderr)
        return 5
    return 0


if __name__ == "__main__":
    sys.exit(main())
