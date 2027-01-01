#!/usr/bin/env python3
"""能力接口层：把整条链「能做什么」收成一份可查、可校验的目录。

**为什么要有这一层。** 之前「哪一步用哪个脚本、参数怎么拼」只活在文档叙述
与模型记忆里：脚本改名、入口合并一次，文档和调用方一起漂。把每件能做的事
登记成一条**能力**——稳定 id、做什么、什么时候用、输入输出契约、入口脚本、
退出码语义、一条能直接抄的命令——目录就是唯一真源；CLI（scripts/capability.py）
和文档（references/capabilities.md）都从这里派生，并由 test_capabilities.py
逐字段对账。

**边界。** 这是「能力」不是「实现」：id 承诺稳定，入口脚本与内部函数可以换；
`_*.py` 是内部件，不是接口。能力描述符只描述**可被外部调用的工序**，不重抄
入口脚本自己的参数表——参数与默认值只认各入口的 `--help`（单一真源，抄第二
份必然漂移）。

**键集封闭。** 多一个键、少一个键都报错（与 images.json 同一口径）：
  id       稳定能力名，`<域>.<动作>`，全目录唯一
  stage    1..4，对应 SKILL.md 的四步链
  title    一句中文名
  summary  这个能力做什么（产物是什么）
  when     什么时候该用它（给模型做选择的判据）
  entry    相对仓库根的入口脚本（必须存在）
  inputs   输入契约名（取 ARTIFACTS 的键）
  outputs  输出契约名（取 ARTIFACTS 的键）
  exit     退出码语义（给调用方判断失败类型）
  example  一条可直接抄的命令（里面必须出现 entry，否则不是这个能力的示例）
  docs     参考文档（相对仓库根，必须存在）
  tier     这一步是「怎么用」（none · 自定）还是「可以不用」（core · 旁路）：
           可选能力不调它，链照样走得通

Python 3.9 兼容，只用标准库。
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 机器可读输出的格式版本：字段增删改时 +1，消费方（模型/脚本）可据此切换读法。
SCHEMA_VERSION = "1"

# 产物契约词表：inputs / outputs 只能取这里的键。新增产物先登记到这里，
# 再写进能力——不然「输出了一个没人认识的词」在目录里看起来也像真的。
ARTIFACTS = {
    "segments_source.json": "第 1 步结构化稿件（唯一入口契约）",
    "timing_manifest.json": "第 2 步逐句时间轴（时间单一来源）",
    "images.json": "配图/动效映射清单",
    "audio": "逐句 WAV 与 combined.wav（--resume 缓存）",
    "svg": "单张或目录内的 SVG 配图素材",
    "spec.json": "工具输入的规格 JSON（canvas_kit / extension）",
    "steps": "animate.steps 数组（写进 images.json）",
    "media": "预渲染视频素材路径（写进 images.json）",
    "index.html": "Hyperframes 工程与预览入口",
    "out.mp4": "成片",
    "production_report.json": "制作报告（耗时、降级、成片对账）",
    "perceptual_report.json": "观感门禁判词与 contact sheet 指针",
}

KEYS = ("id", "stage", "title", "summary", "when", "entry", "inputs",
        "outputs", "exit", "example", "docs", "tier")

# 「可选到什么程度」——这一列只回答一件事：**不调它，链还走不走得通**。
# 这条 skill 对弱模型是补强（按目录照做），对强模型不是枷锁：能力目录是
# 可用清单，不是被强制的工序。tier 让这条边界变成机器能读的字段。
#   required   链的必经工序（少它或缺它，交付物不成立）
#   optional   不调它链照样走，只是少一层保障/少一种解法
# 文案上的口径见 references/capabilities.md「哪些必须、哪些可选」。
TIERS = {
    "required": "少它交付物不成立",
    "optional": "不调它链照样走，少一层保障或多一种解法",
}

_ID_RE = re.compile(r"^[a-z]+(?:\.[a-z][a-z0-9]*)+$")
_ENTRY_RE = re.compile(r"^scripts/[\w./-]+\.py$")

# 能力目录（顺序即 list 输出顺序：按四步链从上到下）。
CAPABILITIES = [
    {
        "id": "script.check",
        "stage": 1,
        "title": "稿件契约预检",
        "summary": "把字段契约、分句与段检测跑一遍；不合成、不写任何文件。",
        "when": "写完 segments_source.json、跑 TTS 或出 HTML 之前；改稿后最便宜的回归。",
        "entry": "scripts/run.py",
        "inputs": ["segments_source.json"],
        "outputs": [],
        "exit": "0 通过；非 0 为稿件或参数契约错误（stderr 有 [error] 行）。",
        "example": "python scripts/run.py --source segments_source.json --dry-run",
        "docs": ["references/writing.md"],
        "tier": "required",
    },
    {
        "id": "story.compile",
        "stage": 1,
        "title": "Story IR 语义分镜编译",
        "summary": "把高层语义分镜（flow/chart/compare/stat/steps 等场景类型）编译成过契约的 segments_source.json，并复制配图、写 images.json；可选参考资料数字回查。",
        "when": "手里是语义分镜而不是逐字段手写的 segments_source.json，或希望编译期顺手拦下资料里查不到的数字时。",
        "entry": "scripts/story.py",
        "inputs": [],
        "outputs": ["segments_source.json", "images.json"],
        "exit": "0 成功（可有容量回退 warn）；2 参数/契约/素材错误；5 --strict-facts 下有资料中查不到的数字。",
        "example": "python scripts/story.py --story story.json --out segments_source.json --project hf-project --reference ref.txt --strict-facts",
        "docs": ["references/story.md"],
        "tier": "optional",
    },
    {
        "id": "script.audit",
        "stage": 1,
        "title": "爆款体检（钩子/节奏/收束）",
        "summary": "对稿件做留存审计：前三秒钩子、句长与画面节拍、收束与 CTA、具体数字证据；只报不拦。",
        "when": "写完稿、配音后、渲染前各跑一次；用判词定位该改哪一段（要给实测时长就传 timing_manifest.json）。",
        "entry": "scripts/audit.py",
        "inputs": ["segments_source.json"],
        "outputs": [],
        "exit": "0 跑完（有 hint/warn 仍 0）；2 稿件或参数错误；5 在 --strict 下有 warn 级判词。",
        "example": "python scripts/audit.py --source segments_source.json --manifest audio_output/timing_manifest.json --json",
        "docs": ["references/viral.md"],
        "tier": "optional",
    },
    {
        "id": "tts.synthesize",
        "stage": 2,
        "title": "配音与时间轴",
        "summary": "逐句合成配音并生成 timing_manifest.json 与逐句 WAV（--resume 复用缓存）。",
        "when": "稿件定稿、要时间轴或成片时；需要 MIMO_API_KEY（--until html 可自动降级无配音预览）。",
        "entry": "scripts/pipeline.py",
        "inputs": ["segments_source.json"],
        "outputs": ["timing_manifest.json", "audio"],
        "exit": "0 成功；2 稿件/参数契约错误；1 合成或外部依赖失败。",
        "example": "python scripts/pipeline.py --source segments_source.json -o audio_output --resume",
        "docs": ["references/tts_pipeline.md"],
        "tier": "required",
    },
    {
        "id": "svg.check",
        "stage": 3,
        "title": "SVG 静态自查",
        "summary": "手绘 SVG 过一遍安全、几何、对比度、字号与构图自查；安全/尺寸读不出判 error，比例/对比度/越界等给 warn 参考。",
        "when": "画完 SVG 之后、写进 images.json 之前（画错了不会有别的报错）。",
        "entry": "scripts/check_svg.py",
        "inputs": ["svg"],
        "outputs": [],
        "exit": "0 无 error（可有 warn）；1 有 error；2 没找到 SVG。",
        "example": "python scripts/check_svg.py images/ --layout auto",
        "docs": ["references/canvas.md"],
        "tier": "optional",
    },
    {
        "id": "canvas.scaffold",
        "stage": 3,
        "title": "整页画布脚手架",
        "summary": "spec.json → 整页画布 SVG + animate 草稿（--emit-steps 或 stdout）。",
        "when": "整页画布段要从结构清单起手画 SVG 时。",
        "entry": "scripts/canvas_kit.py",
        "inputs": ["spec.json"],
        "outputs": ["svg", "steps"],
        "exit": "0 成功；2 spec 契约错误。",
        "example": "python scripts/canvas_kit.py --spec spec.json -o images/seg2.svg --emit-steps steps.json",
        "docs": ["references/canvas.md"],
        "tier": "optional",
    },
    {
        "id": "extension.compile",
        "stage": 3,
        "title": "编译期扩展包",
        "summary": "把画风/素材交给外部工具，产出经统一校验的 svg / steps / media。",
        "when": "要用内置画风滤镜、转码素材或外部编排草稿时（不进主管线，显式调用）。",
        "entry": "scripts/extension.py",
        "inputs": ["spec.json", "svg"],
        "outputs": ["svg", "steps", "media"],
        "exit": "0 成功（产物已过统一校验）；1 契约或校验失败。",
        "example": "python scripts/extension.py --extension scripts/extensions/sketch --spec spec.json -o images/seg1.svg",
        "docs": ["references/extensions.md"],
        "tier": "optional",
    },
    {
        "id": "media.attach",
        "stage": 3,
        "title": "预渲染视频接入",
        "summary": "把预渲染视频接成合规的 images.json 条目（poster/loop/音量/ducking）。",
        "when": "三维、着色器、网页录屏等离线渲成视频后要进片时。",
        "entry": "scripts/attach_media.py",
        "inputs": ["images.json", "media"],
        "outputs": ["images.json"],
        "exit": "0 成功；2 参数或素材契约错误。",
        "example": "python scripts/attach_media.py --images hf-project/images.json --segment seg2 --src images/clip.mp4",
        "docs": ["references/formats.md"],
        "tier": "optional",
    },
    {
        "id": "video.generate",
        "stage": 3,
        "title": "情景演绎视频生成",
        "summary": "调 Agnes Video 生成情景演绎/B-roll 短片，落盘并挂进 images.json（默认静音循环）。",
        "when": "某段需要真实感人物动作、生活场景或氛围镜头，图片和卡片表达不出来时。",
        "entry": "scripts/gen_clip.py",
        "inputs": [],
        "outputs": ["media", "images.json"],
        "exit": "0 成功；2 参数/契约/鉴权错误；3 生成失败、超时或下载失败。",
        "example": "python scripts/gen_clip.py --images hf-project/images.json --segment seg2 --prompt 深夜办公室白领揉眉心，镜头缓慢推近",
        "docs": ["references/formats.md"],
        "tier": "optional",
    },
    {
        "id": "html.build",
        "stage": 4,
        "title": "生成成片 HTML",
        "summary": "由 timing_manifest.json（+ images.json）生成 Hyperframes 工程与 index.html。",
        "when": "要直接基于 manifest 出 HTML（不走 run.py 编排）时；版式/主题在入口参数里定。",
        "entry": "scripts/gen_hyperframes.py",
        "inputs": ["timing_manifest.json", "images.json"],
        "outputs": ["index.html"],
        "exit": "0 成功（warn 不拦）；1 契约错误或素材缺失。",
        "example": "python scripts/gen_hyperframes.py -m audio_output/timing_manifest.json -o hf-project --images hf-project/images.json --theme paper",
        "docs": ["references/look.md"],
        "tier": "required",
    },
    {
        "id": "html.free",
        "stage": 4,
        "title": "自由创作档脚手架",
        "summary": "从 timing_manifest.json 与合并配音生成一份可自由改写的 HTML 骨架（内嵌逐句时间轴、本地 GSAP、种子随机与同步注册的 paused 主时间轴）。",
        "when": "不想受固定版式或 animate 槽位契约限制，要直接写自定义 HTML/CSS/Canvas/WebGL/GSAP 动画时。",
        "entry": "scripts/free_project.py",
        "inputs": ["timing_manifest.json"],
        "outputs": ["index.html"],
        "exit": "0 成功；非 0 为 manifest/路径/缺音频/拒绝覆盖错误（stderr 有 [error] 或说明）。",
        "example": "python scripts/free_project.py --manifest audio_output/timing_manifest.json -o free-project",
        "docs": ["references/rendering.md"],
        "tier": "optional",
    },
    {
        "id": "html.parts",
        "stage": 4,
        "title": "无模板零件目录",
        "summary": "查询可拼装的时间轴零件（字幕轨/逐字揭示/打字机/数字滚动/描边/擦除/入场/时间轴工具）的签名、参数与可复制片段；运行时随 free_project 拷入项目。",
        "when": "想摆脱固定版式同质化、按内容自己搭画面，需要挑零件或核对参数时。",
        "entry": "scripts/parts.py",
        "inputs": [],
        "outputs": [],
        "exit": "0 成功；2 未知零件 id（stderr 列出可选 id）。",
        "example": "python scripts/parts.py show subtitle",
        "docs": ["references/parts.md"],
        "tier": "optional",
    },
    {
        "id": "video.render",
        "stage": 4,
        "title": "一键编排（预览到成片）",
        "summary": "按 --until 逐级停（tts/images/html/check/render）；定稿档渲染 MP4 并写成片报告。",
        "when": "日常入口：迭代用 --until html 看版式，过了再走 check / render（默认）；"
                "自带 Hyperframes 项目用 --html-project <目录> 跳过生成直接渲染。",
        "entry": "scripts/run.py",
        "inputs": ["segments_source.json"],
        "outputs": ["timing_manifest.json", "images.json", "index.html", "out.mp4",
                    "production_report.json"],
        "exit": "0 成功；1 步骤失败或官方门禁有 error；2 入口参数/契约/缺图；3 降级产物未放行；4 成片时长短于容差或音轨缺失/全静音（非降级档）。",
        "example": "python scripts/run.py --source segments_source.json -o audio_output --until html",
        "docs": ["references/rendering.md"],
        "tier": "optional",
    },
    {
        "id": "look.perceive",
        "stage": 4,
        "title": "观感门禁",
        "summary": "按段取帧，量空页/死帧/换页时序，产出判词与 contact sheet（只报不拦）。",
        "when": "出 HTML 或成片后自检「这一页在屏幕上到底有没有东西」。",
        "entry": "scripts/perceptual.py",
        "inputs": ["timing_manifest.json", "index.html"],
        "outputs": ["perceptual_report.json"],
        "exit": "0 跑完（有 warn 仍 0）；5 --strict 下有 error 级判词；6 取帧失败。",
        "example": "python scripts/perceptual.py -m audio_output/timing_manifest.json --project hf-project",
        "docs": ["references/perceptual.md"],
        "tier": "optional",
    },
    {
        "id": "gate.check",
        "stage": 4,
        "title": "交付验收（一次跑一套判据）",
        "summary": "按 profile 或 check id 跑一组判据，判词摊平成 {id, level, msg, where}；"
                   "hard 才拦（退出码 1），soft 只报。",
        "when": "交付前想知道「这份东西到底过没过、差在哪」——配置写好了就照它跑，"
                "不必记住四道各自的脚本与退出码；只要其中一两道用 --check。",
        "entry": "scripts/gate.py",
        "inputs": ["segments_source.json", "timing_manifest.json", "images.json"],
        "outputs": [],
        "exit": "0 没有 hard 判词；1 有 hard 判词；2 参数/缺件/注册表问题。",
        "example": "python scripts/gate.py --profile delivery --source segments_source.json",
        "docs": ["references/look.md"],
        "tier": "optional",
    },
]


def _copy(cap):
    """浅拷一层容器：调用方拿到目录后随手改，不能污染真源。"""
    out = dict(cap)
    for key in ("inputs", "outputs", "docs"):
        out[key] = list(cap[key])
    return out


def catalog():
    """整份能力目录（拷贝）。"""
    return [_copy(cap) for cap in CAPABILITIES]


def ids():
    return [cap["id"] for cap in CAPABILITIES]


def optional_ids():
    """可以整段跳过的能力：不调它链照样走得通（目录是可用清单，不是强制工序）。"""
    return [cap["id"] for cap in CAPABILITIES if cap["tier"] == "optional"]


def required_ids():
    """必经工序：少它交付物不成立。"""
    return [cap["id"] for cap in CAPABILITIES if cap["tier"] == "required"]


def get(cap_id):
    """按 id 取一张能力卡；没有就返回 None（调用方负责报人话）。"""
    for cap in CAPABILITIES:
        if cap["id"] == cap_id:
            return _copy(cap)
    return None


def validate_catalog(caps=None, root=None):
    """目录自校验：结构 / 唯一性 / 文件存在 / 产物词表 / 示例与入口一致。

    返回问题清单（[] = 合格）。校验器本身必须能被证伪：test_capabilities.py
    喂一份改坏的目录，它得报得出来——否则「全绿」只证明它没在看。
    """
    caps = CAPABILITIES if caps is None else caps
    root = ROOT if root is None else root
    problems = []
    seen = set()
    stages = set()
    if not isinstance(caps, list) or not caps:
        return ["能力目录为空"]
    for i, cap in enumerate(caps):
        where = cap.get("id") if isinstance(cap, dict) else "#%d" % i
        if not isinstance(cap, dict):
            problems.append("%s：能力项必须是对象" % where)
            continue
        missing = [k for k in KEYS if k not in cap]
        extra = sorted(set(cap) - set(KEYS))
        if missing:
            problems.append("%s：缺字段 %s" % (where, "、".join(missing)))
        if extra:
            problems.append("%s：未知字段 %s" % (where, "、".join(extra)))
        if missing or extra:
            continue
        cap_id = cap["id"]
        if not isinstance(cap_id, str) or not _ID_RE.match(cap_id):
            problems.append("%s：id 须形如 <域>.<动作>（小写字母、点分隔）" % where)
        if cap_id in seen:
            problems.append("%s：id 重复" % cap_id)
        seen.add(cap_id)
        stage = cap["stage"]
        if stage not in (1, 2, 3, 4) or isinstance(stage, bool):
            problems.append("%s：stage 必须是 1–4 的整数" % cap_id)
        else:
            stages.add(stage)
        tier = cap["tier"]
        if tier not in TIERS:
            problems.append("%s：tier 是 %r，只能是 %s 之一（不调它链还走不走得通）"
                            % (cap_id, tier, " / ".join(sorted(TIERS))))
        for key in ("title", "summary", "when", "exit", "example"):
            val = cap[key]
            if not isinstance(val, str) or not val.strip():
                problems.append("%s：%s 必须是非空字符串" % (cap_id, key))
        entry = cap["entry"]
        if not isinstance(entry, str) or not _ENTRY_RE.match(entry):
            problems.append("%s：entry 必须是 scripts/ 下的 .py 相对路径" % cap_id)
        elif not os.path.isfile(os.path.join(root, entry)):
            problems.append("%s：entry 指向的脚本不存在：%s" % (cap_id, entry))
        for key in ("inputs", "outputs"):
            vals = cap[key]
            if not isinstance(vals, list) or not all(isinstance(v, str) for v in vals):
                problems.append("%s：%s 必须是字符串数组" % (cap_id, key))
                continue
            if len(set(vals)) != len(vals):
                problems.append("%s：%s 里有重复项" % (cap_id, key))
            for name in vals:
                if name not in ARTIFACTS:
                    problems.append("%s：%s 里的 '%s' 不在 ARTIFACTS 词表里"
                                    % (cap_id, key, name))
        docs = cap["docs"]
        if not isinstance(docs, list) or not docs:
            problems.append("%s：docs 必须是非空数组" % cap_id)
        else:
            for rel in docs:
                if not isinstance(rel, str) or not os.path.isfile(os.path.join(root, rel)):
                    problems.append("%s：docs 指向的文档不存在：%s" % (cap_id, rel))
        example = cap["example"]
        if isinstance(entry, str) and isinstance(example, str) and entry not in example:
            problems.append("%s：example 里没有出现入口脚本 %s" % (cap_id, entry))
    for stage in (1, 2, 3, 4):
        if stage not in stages:
            problems.append("第 %d 步没有任何能力——四步链缺了一环" % stage)
    return problems


def invoke(cap_id, argv, root=None):
    """按能力名调用：子进程跑入口脚本，参数原样转交，退出码原样返回。

    不解释参数、不补默认值：参数表只在入口脚本的 argparse 里有一份真源。
    用子进程而不是进程内 import，是因为每个入口自己会 `sys.exit()` / 重设
    stdio / 解析 `--help`——隔离在一层进程边界外，接口层不用关心这些副作用。
    """
    cap = get(cap_id)
    if cap is None:
        raise KeyError(cap_id)
    root = ROOT if root is None else root
    entry = os.path.join(root, cap["entry"])
    cmd = [sys.executable, entry] + [str(a) for a in argv]
    return subprocess.run(cmd)


if __name__ == "__main__":
    # 直接跑本文件没有意义：真正的命令行在 scripts/capability.py。
    bad = validate_catalog()
    for p in bad:
        print("[error] %s" % p, file=sys.stderr)
    print("能力目录 %d 项，%s" % (len(CAPABILITIES),
                                  "校验通过" if not bad else "有 %d 处问题" % len(bad)))
    sys.exit(1 if bad else 0)
