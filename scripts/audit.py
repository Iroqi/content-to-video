#!/usr/bin/env python3
"""爆款体检：把「这条片子留不留得住人」拆成可量的判词。

为什么要有这一层：整条链的机器门禁都在回答「能不能渲、演完没有、画面有没有
东西」，没有一条回答「观众会不会划走」。渲染、动效、字幕都做对了，稿子仍然是
「第一句铺垫 15 秒、全篇没有数字、结尾没有落点」——这类问题不会让任何门禁
变红，只会让完播率难看。本文件只做**只报不拦**的体检，判词指向改哪一段，不
替你改稿。

口径（都能从稿件 + 可选的时间轴直接算出来，不猜语义）：

- 钩子：首句念完是否落在前 3 秒窗口（上限 HOOK_MAX_SECONDS）；开头有没有问题/悬念/
  反差信号；没有 opening 且首段是整页画布时，第 0 帧没有标题层。
- 节奏：超长句、无 beats 的长段（画面停在第一态）、段落数超 agenda 上限、
  全部内容段一个版式、整页画布占比、成片过长。
- 收束：片尾最后一句停留不足 2 秒、没有 cta、结尾清单缺 takeaway、没有 closing。
- 证据：全篇有没有数字/比例/时间这类具体锚点；封面/开屏标题是否过长。

时长优先取 timing_manifest.json（与成片同一份时间轴）；没有 manifest 时按
`_timeline.estimate_sentence_seconds` 同款启发式估算。manifest 与稿件句数
对不上时视为陈旧，回退估算并给一条 `manifest_stale`。

用法：
    python scripts/audit.py --source segments_source.json
    python scripts/audit.py --source segments_source.json --manifest audio_output/timing_manifest.json --json
    python scripts/audit.py --source segments_source.json --strict   # 有 warn 级判词时退出码 5

Python 3.9 兼容，只用标准库。
"""
import argparse
import json
import os
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _script_utils import setup_stdio  # noqa: E402
from _source_schema import load_segments_source  # noqa: E402
from _manifest_schema import load_timing_manifest  # noqa: E402
from build_from_structured import LONG_SENTENCE_CHARS, _collect_blocks  # noqa: E402
from _segments import FULL_BLEED_LAYOUTS, is_content_sid, seg_layout  # noqa: E402
from _timeline import (DEFAULT_CHARS_PER_SEC, DEFAULT_GAP,  # noqa: E402
                       DEFAULT_SPEED, estimate_sentence_seconds)
import _zhnum  # noqa: E402

AUDIT_SCHEMA_VERSION = "1"

# ── 判据阈值（作者的决策阈值，文档表述见 references/viral.md，check_numbers 对账）──
# 首句念完的上限：前 3 秒钩子窗口 + 1 秒余量（语速波动与句首静默）。
# 超过它说明观众听到 3 秒时还停在铺垫里——钩子落空了。
HOOK_MAX_SECONDS = 4.0
# 开屏（opening）超过这个时长还没进正文，等于给钩子前面加了一段片头。
OPENING_MAX_SECONDS = 12.0
# 内容段超过这个时长且没写 beats：画面很容易停在第一态（配图入场演完就静了）。
LONG_SEGMENT_SECONDS = 15.0
# 成片超过这个时长进入"长视频"档：短视频完播率随片长掉，建议压到 3 分钟以内。
LONG_VIDEO_SECONDS = 180.0
# 片尾最后一句的最短停留（与 writing.md「一句多长」同口径：片尾另需 ≥ 2s）。
ENDING_MIN_SECONDS = 2.0
# 开屏大标题的字数上限（竖屏约两行容量；超了会降字号）。
TITLE_MAX_CHARS = 22

# 开头两句话里的钩子信号：问题、悬念、反差、反常识。没有信号只给 hint。
_HOOK_SIGNAL_RE = re.compile(
    r"[？?]|为什么|怎么|问题|答案|原来|其实|真相|秘密|别再|千万|竟然|"
    r"居然|没想到|反转|反直觉|错了|误区|凭什么|到底|不是.{0,12}而是")
# 具体锚点（"全篇有没有数字"）走 `_zhnum` 统一扫描：阿拉伯数字、带量纲中文读数
# （「三百毫升」「六成」「二十多亿」）都算；不要再在这里维护第二套正则——
# 两份单位表各写各的，中文稿的「毫克 / 升 / 成」永远缺一边。

_GROUPS = (
    ("hook", "钩子", ("hook_long", "hook_weak", "cover_no_title",
                     "opening_long", "title_long")),
    ("rhythm", "节奏", ("long_sentence", "long_segment_no_beats",
                       "low_visual_variety", "long_video", "manifest_stale")),
    ("payoff", "收束", ("ending_rushed", "no_cta", "missing_takeaway",
                       "no_closing")),
    ("proof", "证据", ("no_concrete_facts", "ungrounded_number")),
)
_KIND_GROUP = {k: g for g, _name, kinds in _GROUPS for k in kinds}


def _ref_number_values(reference_text):
    """资料里出现过的读数（规范值 + 原始尾数）。

    规范值把中文数字、百分、成、倍率折到同一标量：六成 / 60% / 0.6 都是 0.6，
    3000 万元 / 30,000,000 / 三千万 都是 3e7——资料换一种写法就不该判成「查无此数」。
    """
    canonical, raw = set(), set()
    for q in _zhnum.find_quantities(reference_text or ""):
        canonical.add(round(float(q["value"]), 6))
        raw.add(round(float(q["num"]), 6))
        raw.add(round(float(q["value"]), 6))
        if q["percent"]:
            canonical.add(round(float(q["num"]) / 100.0, 6))
    return canonical, raw


def _fact_quantity_eligible(q):
    """这条读数要不要做事实回查（沿用「小计数不算硬事实锚点」口径）。"""
    if q["approx"] or q["value"] == 0:
        return False  # 近似读数（「二十多亿」）不按精确数字查出处
    unit = q["unit"]
    if not unit:
        if q["num"] < 20:
            return False  # 无单位的小数字多半是序号/结构计数
    elif unit not in _zhnum.FACT_UNITS:
        return False  # 杯/碗/个/条这类泛量词只进证据计数，不当外部事实锚点
    if q["num"] in (1.0, 2.0) and unit in ("次", "步", "个", "层", "条"):
        return False
    return True


def _ungrounded_number_verdicts(source, reference_text):
    ref_canonical, ref_raw = _ref_number_values(reference_text)
    out = []
    seen = set()
    candidates = []
    for key in ("opening", "closing", "cta"):
        if isinstance(source.get(key), str):
            candidates.append((key, source[key]))
    for seg in source.get("segments") or []:
        if not isinstance(seg, dict):
            continue
        sid = seg.get("id") or ""
        for key in ("title", "tagline", "takeaway", "text"):
            if isinstance(seg.get(key), str):
                candidates.append((sid, seg[key]))
        for turn in seg.get("dialogue") or []:
            if isinstance(turn, dict) and isinstance(turn.get("text"), str):
                candidates.append((sid, turn["text"]))
    for sid, text in candidates:
        for q in _zhnum.find_quantities(text):
            if not _fact_quantity_eligible(q):
                continue
            val = round(float(q["value"]), 6)
            num = round(float(q["num"]), 6)
            grounded = (
                val in ref_canonical
                or num in ref_raw
                or (q["percent"] and round(num / 100.0, 6) in ref_canonical)
            )
            if grounded:
                continue
            label = q["raw"] if q["kind"] == "zh" else f'{q["digits"]}{q["suffix"]}'
            key = (sid, label)
            if key in seen or len(out) >= 12:
                continue
            seen.add(key)
            out.append(_verdict(
                "warn", "ungrounded_number", sid,
                f"数字「{label}」在参考资料里找不到对应读数：请核对是否记错、"
                "四舍五入口径不一致，或补回原始出处（不要用未经证实的精确数字）"))
    return out


def _verdict(level, kind, seg, msg):
    return {"level": level, "kind": kind, "seg": seg, "msg": msg}


def _sentence_durations(blocks, manifest):
    """每块每句的时长（秒）+ 口径 + 是否陈旧。

    有 manifest 且句数对得上 → 用真实时间轴；任何一块对不上就整份回退估算并
    标 `stale`（半真半假的时间轴比全估算更难解释）。
    """
    estimates = {}
    for blk in blocks:
        speed = blk.extra.get("speed") or DEFAULT_SPEED
        estimates[blk.id] = [estimate_sentence_seconds(s, DEFAULT_CHARS_PER_SEC, speed)
                             for s in blk.sentences]
    if manifest is None:
        return estimates, "estimated", False
    by_id = {s["id"]: s for s in manifest.get("segments", [])}
    out, stale = {}, False
    for blk in blocks:
        mseg = by_id.get(blk.id)
        msents = mseg.get("sentences", []) if mseg else []
        if mseg is not None and len(msents) == len(blk.sentences):
            out[blk.id] = [float(s.get("duration", 0.0)) for s in msents]
        else:
            out[blk.id] = estimates[blk.id]
            stale = True
    if stale:
        return estimates, "estimated", True
    return out, "manifest", False


def analyze(source, manifest=None, reference_text=None):
    """对稿件（+ 可选时间轴）做爆款体检，返回可 JSON 化的报告 dict。"""
    blocks = _collect_blocks(source)
    durs, timing_source, stale = _sentence_durations(blocks, manifest)
    gap = float(manifest.get("gap", DEFAULT_GAP)) if (manifest and not stale) else DEFAULT_GAP
    if manifest is not None and not stale:
        total_seconds = float(manifest.get("total_duration", 0.0))
    else:
        n_sent = sum(len(b.sentences) for b in blocks)
        total_seconds = sum(sum(durs[b.id]) for b in blocks) + gap * max(0, n_sent - 1)

    def block_seconds(blk):
        d = durs[blk.id]
        return sum(d) + gap * max(0, len(d) - 1)

    content = [b for b in blocks if is_content_sid(b.id)]
    opening = next((b for b in blocks if b.id == "opening"), None)
    closing = next((b for b in blocks if b.id == "closing"), None)
    first_block = blocks[0]
    first_sent = first_block.sentences[0]
    first_dur = durs[first_block.id][0]
    last_block = blocks[-1]
    last_dur = durs[last_block.id][-1]

    layouts = {}
    for b in content:
        lay = seg_layout({"id": b.id, "layout": b.extra.get("layout")})
        layouts[lay] = layouts.get(lay, 0) + 1
    all_sentences = [s for b in blocks for s in b.sentences]
    long_sentences = [s for s in all_sentences if len(s) > LONG_SENTENCE_CHARS]
    content_text = "".join(s for b in content for s in b.sentences)
    numeric_mentions = _zhnum.count_evidence_numbers(content_text)
    hook_text = "".join(first_block.sentences[:2])
    title = source.get("opening_title") or source.get("title") or ""

    verdicts = []

    # ── 钩子 ──────────────────────────────────────────────────────
    if first_dur > HOOK_MAX_SECONDS:
        first_speed = first_block.extra.get("speed") or DEFAULT_SPEED
        budget = int(HOOK_MAX_SECONDS * DEFAULT_CHARS_PER_SEC * first_speed)
        verdicts.append(_verdict(
            "warn", "hook_long", first_block.id,
            f"首句 {len(first_sent)} 字、约 {first_dur:.1f} 秒：前 3 秒钩子窗口内还没"
            f"念完（上限 {HOOK_MAX_SECONDS:g} 秒）——压到 {budget} 字以内，"
            "只留一个悬念或一个反差（铺垫挪到第二句）"))
    if not _HOOK_SIGNAL_RE.search(hook_text):
        verdicts.append(_verdict(
            "hint", "hook_weak", first_block.id,
            "开头两句话里没有问题、悬念或反差信号：试把结论或反常识先抛出来，"
            "或用一个问句开场（观众需要一个「想知道答案」的理由）"))
    if opening is None and content:
        first_lay = seg_layout({"id": content[0].id,
                                "layout": content[0].extra.get("layout")})
        if first_lay in FULL_BLEED_LAYOUTS:
            verdicts.append(_verdict(
                "hint", "cover_no_title", content[0].id,
                "没有 opening，且首段是整页画布：第 0 帧（分享封面）没有标题层，"
                "只有画面和页底字幕——补一个 opening 钩子封面，或首段别用整页画布"))
    if opening is not None and block_seconds(opening) > OPENING_MAX_SECONDS:
        verdicts.append(_verdict(
            "hint", "opening_long", "opening",
            f"开屏约 {block_seconds(opening):.0f} 秒还没进正文：钩子讲完就切，"
            "片头超过 12 秒会吃掉前段的留存"))
    if len(title) > TITLE_MAX_CHARS:
        verdicts.append(_verdict(
            "hint", "title_long", "",
            f"封面标题 {len(title)} 字超过 {TITLE_MAX_CHARS} 字：竖屏会折行或降字号，"
            "压成一句短标题（或单独设 opening_title）"))

    # ── 节奏 ──────────────────────────────────────────────────────
    if long_sentences:
        verdicts.append(_verdict(
            "warn", "long_sentence", "",
            f"有 {len(long_sentences)} 句超过 {LONG_SENTENCE_CHARS} 字：一句一口气念完"
            "才好跟，字幕也不需要折行——在逗号处拆成两句"))
    for b in content:
        sec = block_seconds(b)
        if sec >= LONG_SEGMENT_SECONDS and not b.extra.get("beats"):
            verdicts.append(_verdict(
                "hint", "long_segment_no_beats", b.id,
                f"这一段约 {sec:.0f} 秒没有写 beats：旁白推进时画面多半停在第一态"
                "（配图入场演完就静了）——补 beats 让画面跟着旁白变，或拆成两段"))
    if len(content) >= 3 and layouts.get("slot", 0) == len(content):
        verdicts.append(_verdict(
            "hint", "low_visual_variety", "",
            "所有内容段都是默认槽位版式：至少挑一段（章首或转折）用 layout:\"canvas\"，"
            "或把结论段换成 statement / points / blocks——换版式是「换了一件事」最便宜的画面信号"))
    if total_seconds > LONG_VIDEO_SECONDS:
        verdicts.append(_verdict(
            "hint", "long_video", "",
            f"预计成片 {total_seconds:.0f} 秒超过 180 秒：短视频完播率随片长下滑，"
            "先问哪一段可以被砍掉（一段只留一个信息点）"))
    if stale:
        verdicts.append(_verdict(
            "hint", "manifest_stale", "",
            "timing_manifest 的段/句数对不上当前稿件（改稿后还没重配音？）："
            "本次按字数估算时长，重跑 TTS 后再看精确读数"))

    # ── 收束 ──────────────────────────────────────────────────────
    if last_dur < ENDING_MIN_SECONDS:
        verdicts.append(_verdict(
            "warn", "ending_rushed", last_block.id,
            f"片尾最后一句只停留 {last_dur:.2f} 秒（要 ≥2 秒）：观众还没读完就黑屏，"
            "把收尾句写长一点或把 closing_speed 调慢到 1.0"))
    if not source.get("cta"):
        verdicts.append(_verdict(
            "hint", "no_cta", "",
            "没有 cta：结尾卡少了一行行动号召 / 下期预告（关注、评论、下一集），"
            "涨粉与追更都靠这一句"))
    missing_takeaway = [b.id for b in content if not b.extra.get("takeaway")]
    if closing is not None and missing_takeaway:
        verdicts.append(_verdict(
            "hint", "missing_takeaway", "",
            f"有 {len(missing_takeaway)} 段没写 takeaway（{'、'.join(missing_takeaway)}）："
            "结尾带走清单会退回段落标题，把「观众该记住的那一句」写出来"))
    if closing is None:
        verdicts.append(_verdict(
            "hint", "no_closing", "",
            "没有 closing 页：叙述型稿件可以不写；若做收束，补一句回扣开头的话，"
            "再配 cta——结尾有没有落点决定观众记不记得住"))

    # ── 证据 ──────────────────────────────────────────────────────
    if numeric_mentions == 0:
        verdicts.append(_verdict(
            "hint", "no_concrete_facts", "",
            "全篇没有数字、比例或时间这类具体锚点：抽象形容词记不住，"
            "换成一个可复述的数字或一组对照（并给出处）"))
    if reference_text is not None:
        verdicts.extend(_ungrounded_number_verdicts(source, reference_text))

    scorecard = {}
    for gid, _name, kinds in _GROUPS:
        levels = {v["level"] for v in verdicts if v["kind"] in kinds}
        scorecard[gid] = ("warn" if "warn" in levels
                          else "hint" if "hint" in levels else "ok")

    return {
        "schema_version": AUDIT_SCHEMA_VERSION,
        "timing_source": timing_source,
        "estimated_seconds": round(total_seconds, 2),
        "content_segments": len(content),
        "sentence_count": len(all_sentences),
        "metrics": {
            "first_sentence_chars": len(first_sent),
            "first_sentence_seconds": round(first_dur, 2),
            "avg_sentence_chars": round(
                sum(len(s) for s in all_sentences) / max(1, len(all_sentences)), 1),
            "max_sentence_chars": max((len(s) for s in all_sentences), default=0),
            "long_sentences": len(long_sentences),
            "chars_per_second": round(
                len(content_text) / total_seconds, 2) if total_seconds > 0 else None,
            "layouts": layouts,
            "has_opening": opening is not None,
            "has_closing": closing is not None,
            "has_cta": bool(source.get("cta")),
            "numeric_mentions": numeric_mentions,
        },
        "scorecard": scorecard,
        "verdicts": verdicts,
    }


def format_report(rep, title="爆款体检"):
    """人读版摘要：四维记分卡 + 逐条判词。"""
    level_cn = {"warn": "需改", "hint": "建议", "ok": "通过"}
    src = "实测时间轴" if rep["timing_source"] == "manifest" else "按字数估算"
    head = "{}（{}，约 {:.0f}s，内容段 {}，{} 句）".format(
        title, src, rep["estimated_seconds"],
        rep["content_segments"], rep["sentence_count"])
    lines = [head]
    counts = {g: sum(1 for v in rep["verdicts"] if _KIND_GROUP.get(v["kind"]) == g)
              for g, _n, _k in _GROUPS}
    lines.append("  " + " · ".join(
        "{} {}（{} 条）".format(name, level_cn[rep["scorecard"][g]], counts[g])
        for g, name, _k in _GROUPS))
    for v in rep["verdicts"]:
        where = " @" + v["seg"] if v["seg"] else ""
        lines.append("  [{}] {}{}：{}".format(v["level"], v["kind"], where, v["msg"]))
    return "\n".join(lines)


def main(argv=None):
    setup_stdio()
    ap = argparse.ArgumentParser(
        prog="audit.py",
        description="爆款体检：前三秒钩子 / 留存节奏 / 收束 / 证据，只报不拦")
    ap.add_argument("--source", required=True, help="segments_source.json 路径")
    ap.add_argument("--manifest", default=None,
                    help="timing_manifest.json 路径（可选；给了就用实测时长与句时长）")
    ap.add_argument("--json", action="store_true", dest="as_json",
                    help="机器可读输出（带 schema_version）")
    ap.add_argument("--strict", action="store_true",
                    help="有 warn 级判词时退出码 5（只看 warn，hint 仍 0）")
    ap.add_argument("--reference", default=None,
                    help="原始资料文本路径：回查稿中带量纲/具体数字是否在资料里出现过")
    args = ap.parse_args(argv)

    reference_text = None
    try:
        source = load_segments_source(args.source)
        manifest = (load_timing_manifest(args.manifest)
                    if args.manifest else None)
        if args.reference:
            with open(args.reference, encoding="utf-8") as f:
                reference_text = f.read()
    except (ValueError, OSError) as e:
        print("[error] %s" % e, file=sys.stderr)
        return 2

    rep = analyze(source, manifest, reference_text=reference_text)
    if args.as_json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(format_report(rep))
    if args.strict and any(v["level"] == "warn" for v in rep["verdicts"]):
        return 5
    return 0


if __name__ == "__main__":
    sys.exit(main())
