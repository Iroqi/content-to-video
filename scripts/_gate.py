#!/usr/bin/env python3
"""交付验收的组合层：一次跑一套判据，输出统一判词表。

四道验收（版式四道、科普五条、观感判词、爆款体检）此前散在四份文档和四个
CLI 里：模型想知道「我这份稿子到底哪里不够」，得自己记住四道各怎么跑、各自
的退出码是什么、哪一道是 error 哪一道是提示。这个文件把它们收成**一组可按名
挑选的检查**，只做两件事：调各自的判定入口、把判词摊平成同一张表。

它**不重算判据**。每一条的判定逻辑仍然在它自己的脚本里（`_source_schema`
的契约校验、`audit.analyze`、`check_svg.check_file`、`perceptual.analyze`），
这里只负责组合与汇报——所以判词的真源永远只有一处，门禁之间不会各说一套。

## 三种用法

    # 1) 一套验收（profile）——按体裁/交付阶段挑好的子集
    python scripts/gate.py --profile delivery --source s.json -o out/

    # 2) 一串检查（check id）——只要其中某一两道
    python scripts/gate.py --check source.contract --check look.hook --source s.json

    # 3) 只问一个问题：有哪些检查、哪个 profile 包含它
    python scripts/gate.py --list
    python scripts/gate.py --profiles

判词统一成一条记录：`{id, level, msg, where}`：

  level = "hard"  让交付不成立（缺这件的产物不该被放行）
        = "soft"  只是建议，改不改由你定
        = "info"  在记录里但不代表有问题

**硬/软不是"重要不重要"，是"过不过"。** 同一份输入里 hard 判词有 N 条时退出码
是 `1`（`--profile`/`--check` 都成立），否则 0。`--json` 给程序读。

## 与其它两层的关系

  `_capabilities.py`  答「这一步有什么工具」
  `_routes.py`        答「这个问题该读哪一段」
  `_gate.py`          答「我这份东西过没过、差在哪」
"""

import json
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# `--json` 表里的格式版本，与能力目录同一份（单一真源，不在这里再写一个字面量）
from _capabilities import SCHEMA_VERSION  # noqa: E402

# ── 检查注册表 ────────────────────────────────────────────────────────
# 每条检查是「一个能单独回答的问题」，不是「一个脚本」。同一个脚本可以服务
# 两道检查（audit.analyze 出四个维度，分成四组；这不是复制判据，是同一份报告
# 的四个读数）。键集封闭，`validate()` 会逐条点出来。
CHECK_KEYS = ("id", "stage", "title", "what", "profile", "needs", "reads")
CHECKS = [
    # ── 第 1 步：稿件契约与爆款 ─────────────────────────────────────
    {
        "id": "source.contract",
        "stage": 1,
        "title": "稿件契约",
        "what": "segments_source.json 的字段、取值、字数上限（validate_segments_source）",
        "profile": "delivery",
        "needs": ["source"],
        "reads": ["source"],
    },
    {
        "id": "look.hook",
        "stage": 1,
        "title": "钩子",
        "what": "前三秒钩子窗口、开屏长度、封面标题（audit 钩子组）",
        "profile": "viral",
        "needs": ["source"],
        "reads": ["source"],
    },
    {
        "id": "look.rhythm",
        "stage": 1,
        "title": "节奏",
        "what": "超长句、长段无 beats、版式单一、片长（audit 节奏组）",
        "profile": "viral",
        "needs": ["source"],
        "reads": ["source"],
    },
    {
        "id": "look.payoff",
        "stage": 1,
        "title": "收束",
        "what": "片尾停留、cta、takeaway、closing（audit 收束组）",
        "profile": "viral",
        "needs": ["source"],
        "reads": ["source"],
    },
    {
        "id": "look.proof",
        "stage": 1,
        "title": "证据",
        "what": "有没有数字/比例/时间这类具体锚点（audit 证据组）",
        "profile": "viral",
        "needs": ["source"],
        "reads": ["source"],
    },
    # ── 第 3 步：画出来的东西对不对 ─────────────────────────────────
    {
        "id": "look.svg",
        "stage": 3,
        "title": "SVG 静态自查",
        "what": "几何、对比度、字号、构图、数据图（check_svg.check_file）",
        "profile": "delivery",
        "needs": ["images"],
        "reads": ["images"],
    },
    {
        "id": "look.canvas",
        "stage": 3,
        "title": "科普专项",
        "what": "科普推演段的 beats 与步数对得上（beats 体检）",
        "profile": "science",
        "needs": ["manifest"],
        "reads": ["manifest", "images"],
    },
    # ── 第 4 步：屏幕上有没有东西 ───────────────────────────────────
    {
        "id": "look.perceive",
        "stage": 4,
        "title": "观感门禁",
        "what": "空页、死帧、换页时序（perceptual 判词；取帧要 Node+Chrome）",
        "profile": "delivery",
        "needs": ["manifest", "frames"],
        "reads": ["manifest", "frames"],
    },
]

# 一套验收 = 一串检查 id。profile 只是"挑好了的一组"，不引入新的判据：
# 判据永远在 CHECK 指向的那一处。顺序即执行顺序（前面的便宜）。
PROFILES = {
    "delivery": {
        "title": "交付验收",
        "when": "定稿前：四道验收里能机器判的部分（契约 + SVG 自查 + 观感）",
        "checks": ["source.contract", "look.svg", "look.perceive"],
    },
    "viral": {
        "title": "爆款体检",
        "when": "写完稿想知道留不留得住人（只报不拦：warn→soft、hint→info）",
        "checks": ["look.hook", "look.rhythm", "look.payoff", "look.proof"],
    },
    "science": {
        "title": "科普专项",
        "when": "科普推演片：beats 与推演步数对得上",
        "checks": ["look.canvas"],
    },
    "quick": {
        "title": "秒级体检",
        "when": "改完稿先看一眼：只跑不花时间的那几条（不含取帧）",
        "checks": ["source.contract", "look.svg", "look.hook", "look.rhythm",
                   "look.payoff", "look.proof"],
    },
}

# 检查 id → 定义 的索引（重复 id 会被 validate 点名）。
_BY_ID = {}
_ORDER = []
for _c in CHECKS:
    _BY_ID[_c["id"]] = _c
    _ORDER.append(_c["id"])


def validate():
    """自校验：键集、id 唯一、profile 指向真 id、判词形状。返回问题列表。"""
    problems = []
    seen = set()
    for i, c in enumerate(CHECKS):
        where = "第 %d 条(%s)" % (i + 1, c.get("id", "?"))
        if not isinstance(c, dict):
            problems.append("%s 不是 dict" % where)
            continue
        missing = [k for k in CHECK_KEYS if k not in c]
        extra = [k for k in c if k not in CHECK_KEYS]
        if missing:
            problems.append("%s 缺字段 %s" % (where, "、".join(missing)))
        if extra:
            problems.append("%s 多出字段 %s" % (where, "、".join(extra)))
        cid = c.get("id")
        if not cid or cid in seen:
            problems.append("%s 的 id 缺失或重复" % where)
        seen.add(cid)
        if c.get("stage") not in (1, 2, 3, 4):
            problems.append("%s 的 stage 不是 1..4" % where)
        needs = c.get("needs")
        if not isinstance(needs, (list, tuple)) or not needs:
            problems.append("%s 的 needs 为空" % where)
        elif any(n not in ("source", "manifest", "images", "frames") for n in needs):
            problems.append("%s 的 needs 有未知取值" % where)
    for c in CHECKS:
        if not isinstance(c, dict):
            continue
        reads = c.get("reads")
        if not isinstance(reads, (list, tuple)) or not reads:
            problems.append("检查 %s 的 reads 为空" % c.get("id", "?"))
        elif any(r not in ("source", "manifest", "images", "frames") for r in reads):
            problems.append("检查 %s 的 reads 有未知取值" % c.get("id", "?"))
    for name, prof in PROFILES.items():
        for cid in prof["checks"]:
            if cid not in _BY_ID:
                problems.append("profile %s 指向不存在的检查 %s" % (name, cid))
        if not prof["checks"]:
            problems.append("profile %s 是空的" % name)
    return problems


def check_ids():
    return list(_ORDER)


def get(cid):
    return _BY_ID.get(cid)


def profile_ids():
    return sorted(PROFILES)


def resolve(profile=None, checks=None):
    """从 --profile / --check 解析出一串要跑的检查 id。"""
    if profile and checks:
        raise ValueError("--profile 与 --check 二选一（或给 profile 再加 --check 就糊了）")
    if profile:
        if profile not in PROFILES:
            raise ValueError("没有这个 profile：%s（有：%s）"
                             % (profile, " / ".join(profile_ids())))
        return list(PROFILES[profile]["checks"])
    if checks:
        bad = [c for c in checks if c not in _BY_ID]
        if bad:
            raise ValueError("没有这个检查：%s（--list 看全部）" % "、".join(bad))
        return list(checks)
    raise ValueError("要给 --profile 或 --check 之一（--profiles / --list 看有哪些）")


def needs_of(ids):
    """这些检查合起来要哪些输入（用于缺件时的错误信息）。"""
    out = []
    for cid in ids:
        for n in _BY_ID[cid]["needs"]:
            if n not in out:
                out.append(n)
    return out


def verdict(check_id, level, msg, where=""):
    """一条判词。level 只取 hard / soft / info。"""
    if level not in ("hard", "soft", "info"):
        raise ValueError("level 只能是 hard / soft / info：%r" % (level,))
    return {"id": check_id, "level": level, "msg": msg, "where": where}


def aggregate(results):
    """把 {check_id: [verdict...]} 摊平成一张表 + 计数。

    返回 {"verdicts": [...], "counts": {"hard": n, "soft": n, "info": n},
          "checks": [...]}。检查顺序按注册表顺序，同一检查内保持原序——
    输出稳定才能被 diff。
    """
    flat = []
    for cid in _ORDER:
        if cid not in results:
            continue
        for v in results[cid]:
            flat.append(v)
    counts = {"hard": 0, "soft": 0, "info": 0}
    for v in flat:
        counts[v["level"]] += 1
    return {"verdicts": flat, "counts": counts, "checks": list(results)}


def has_hard(agg):
    return agg["counts"]["hard"] > 0


def format_text(agg, title="交付验收"):
    """人读版：按检查分组，逐条判词。"""
    lines = ["%s（%d 条判词：hard %d / soft %d）"
             % (title, len(agg["verdicts"]), agg["counts"]["hard"],
                agg["counts"]["soft"])]
    by_id = {}
    for v in agg["verdicts"]:
        by_id.setdefault(v["id"], []).append(v)
    for cid in agg["checks"]:
        vs = by_id.get(cid, [])
        mark = "PASS" if not vs else ("FAIL" if any(v["level"] == "hard" for v in vs)
                                     else "WARN")
        lines.append("  [%s] %s" % (mark, cid))
        for v in vs:
            loc = (" @" + v["where"]) if v.get("where") else ""
            lines.append("      %-4s %s%s" % (v["level"], v["msg"], loc))
    return "\n".join(lines)
