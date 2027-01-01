#!/usr/bin/env python3
"""Auto-Viz：缺图槽位段的诚实视觉导演（纯标准库、零外部素材依赖）。

第一性原理约束（替代旧版“正则猜语义 + 假频谱凑运动”的实现）：
  1. 不把被否定的话剥掉否定词再印上墙：「不是 X，而是 Y」渲染为 reframe，
     左栏显式写「不是 X」、右栏显式写「而是 Y」，读者与 DOM 文本都不会读反。
  2. 不从普通陈述的「但 / 而 / 从…到…」里硬猜对照关系。compare 只认显式 VS。
  3. 大数字只收带真实量纲的读数（排除年份、序号、四位年份数字），不配没有
     量程意义的仪表盘圆环；说明文字直接引用完整原句，不切半句、不改写。
  4. steps 只认显式步骤序词（句首或冒号/逗号后序词均算），条目保留完整子句；
     放不下时退回完整观点句，也不把一句话切成半截动词短语。
  5. 不伪造标签与情绪判断：reframe 侧标忠实写「不是/而是」「与其/不如」；spotlight
     把完整句拆成按句序排列的短分句卡组（子句全保留、不丢信息），按念到顺序点亮。
  5. 页内律动只来自两处真实信息：旁白句子的推进点亮，以及从成片母带 WAV
     计算出的真实人声波形（随时间推进揭示，逐帧可 seek）。没有音频文件时不画
     波形，绝不用随机起伏的假频谱伪装声音。

接口：build_auto_viz(seg, sid, aspect="vertical", peaks=None) -> (html, meta)。
meta 字段：mode / items（.av-item 数）/ wave（波形柱数，0 表示未启用）。
"""
import array
import html as _html
import math
import os
import re
import sys
import wave

import _zhnum as zh

WAVE_BARS = 64  # 真实人声波形柱数（固定 64，宽度 640 viewBox 内每柱占 10px）
WAVE_VIEW_W = 640
WAVE_VIEW_H = 96

_MODE_LABELS = {
    "stat": "核心数据",
    "reframe": "观点校准",
    "compare": "对照",
    "steps": "推进步骤",
    "spotlight": "核心观点",
}

_STRIP_CHARS = " \t\r\n，。！？、：；“”‘’\"'（）()《》〈〉「」【】—…·~～-"

# 只有这两类关系是显式无歧义的：A vs B（两侧带空格分隔的显式 vs），以及
# 明确的否定-肯定纠偏句式。普通「X，但 Y」「从 X 到 Y」不再自动当对照。
_REFRAME_PATTERNS = (
    (re.compile(r"不是[：:]?\s*([^，。；！？]{1,28})[，,]\s*而是\s*([^。！？；]{1,40})"), "不是", "而是"),
    (re.compile(r"与其\s*([^，。；！？]{1,28})[，,]\s*不如\s*([^。！？；]{1,40})"), "与其", "不如"),
)

_VS_PATTERN = re.compile(r"(?<![\w\u4e00-\u9fff])([\w\u4e00-\u9fff][\w\u4e00-\u9fff ·-]{0,15}?)\s+(?:vs|VS|Vs)\s+([\w\u4e00-\u9fff][\w\u4e00-\u9fff ·-]{0,15}?)(?=$|[，。；！？\s])")


_STEP_LEAD_RE = re.compile(
    r"^\s*(?:第[一二三四五六七八九十1-9](?:[步个][，,：:\s]*|[，,：:\s]+)"
    r"|首先[，,：:\s]+|其次[，,：:\s]+|接下来[，,：:\s]+|最后[，,：:\s]+)")
# 冒号/逗号后的句中序词（含口语「先…再…然后…最后」），只在子句边界匹配，
# 避免误吃「先生」「再次确认不是顺序词」之外的普通词。
_STEP_INLINE_RE = re.compile(
    r"(?:^|[：:，,；;])(?:\s*)(第[一二三四五六七八九十1-9](?:步|个)?|首先|其次|再次|接着|接下来|随后|然后|最后|先|再)(?:[，,：:\s]*)")
_CLAUSE_SPLIT_RE = re.compile(r"[，,：:；;。！？!?]+")


def esc(v):
    return _html.escape(str(v), quote=True)


def _clean(text):
    s = re.sub(r"<[^>]+>", "", str(text or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s.strip(_STRIP_CHARS).strip()


def _sentences(seg):
    out = []
    for item in seg.get("sentences") or []:
        text = _clean(item.get("text"))
        if text:
            out.append({"text": text, "start_time": item.get("start_time")})
    return out


def _find_reframe(sentences):
    for s in sentences:
        raw = s["text"] + "。"
        for pat, lmark, rmark in _REFRAME_PATTERNS:
            m = pat.search(raw)
            if not m:
                continue
            left, right = _clean(m.group(1)), _clean(m.group(2))
            if len(left) >= 2 and len(right) >= 2:
                # 否定/取舍标记作为正文前缀一起保留：任何只看文字提取的工具也不会读反。
                return f"{lmark}{left}", f"{rmark}{right}", lmark, rmark
    return None


def _find_explicit_vs(sentences):
    for s in sentences:
        m = _VS_PATTERN.search(s["text"])
        if m:
            left, right = _clean(m.group(1)), _clean(m.group(2))
            if len(left) >= 1 and len(right) >= 1 and left != right:
                return left, right
    return None


def _find_stat(sentences):
    """返回 (digits, suffix, full_sentence, raw)。找不到带量纲的非年份读数返回 None。

    读数扫描走 `_zhnum`（阿拉伯数字与中文数字同一套）：口播稿里「三百毫升」
    「一点五升」「六成」「37.5%」都是同一种东西——有量纲的读数。近似写法
    （「二十多亿」「三百多毫升」）不拿来当精确 KPI 上墙，宁可不显示也不把
    近似值印成精确数字。
    """
    best = None
    best_score = -1
    for prio, s in enumerate(sentences[:3]):
        text = s["text"]
        for q in zh.find_quantities(text):
            if q["approx"] or not q["suffix"] or q["value"] == 0:
                continue
            if q["unit"] not in zh.STAT_UNITS:
                continue
            digits = q["digits"]
            if digits.startswith("0") and len(digits) > 1 and not digits.startswith("0."):
                continue
            if len(digits) > 8:
                continue
            # 排除「2026 年」「第 3 次」这类时间/序号读数被当成 KPI。
            prefix = text[:q["start"]].rstrip()
            if prefix.endswith("第"):
                continue
            if q["unit"] == "年" and 1900 <= q["value"] <= 2200:
                continue
            score = (20 - min(prio, 5)) + (30 if q["strong"] else 0)
            if score > best_score:
                best_score = score
                best = (digits, q["suffix"], text, q["raw"])
    return best


def _extract_steps(sentences):
    """显式步骤词开头（或冒号/逗号后句中序词）且剥离序词后 ≤40 字（不切半截）。

    支持两种常见中文口播结构：
      A. 跨句分述：「第一步拆语义。第二步配版式。第三步绑时间。」
      B. 一句列举：「好的链路只有四步：先理解信源，再拆出逻辑，然后生成结构，最后对齐人声。」
    """
    items = []
    for s in sentences:
        raw = s["text"]
        m = _STEP_LEAD_RE.match(raw)
        if not m:
            continue
        body = _clean(raw[m.end():])
        if 2 <= len(body) <= 40 and body not in items:
            items.append(body)
    if len(items) >= 3:
        return items[:4]
    # B：单句内部 3–4 个连续序词切片；任何一条超长就整组放弃，不截断也不重编号。
    for s in sentences:
        raw = s["text"]
        ms = list(_STEP_INLINE_RE.finditer(raw))
        if not (3 <= len(ms) <= 4):
            continue
        parts = []
        ok = True
        for i, m in enumerate(ms):
            end = ms[i + 1].start() if i + 1 < len(ms) else len(raw)
            # 下一序词前若带逗号，把逗号留在 end 前由 _clean 剥掉
            body = _clean(raw[m.end():end])
            if not (2 <= len(body) <= 40):
                ok = False
                break
            parts.append(body)
        if ok and len(parts) == len(ms):
            return parts[:4]
    return []


def _spotlight_sentence(seg, sentences):
    """选一条完整句子（或作者显式 takeaway）站住，绝不截成半截短语。"""
    title = _clean(seg.get("title"))
    takeaway = _clean(seg.get("takeaway"))
    if takeaway and takeaway != title and len(takeaway) <= 68:
        return takeaway
    candidates = [s["text"] for s in sentences if s["text"] != title]
    # 优先选 14–44 字、读起来一口气的完整句；都不合适时用最短的一条完整句。
    sweet = [t for t in candidates if 12 <= len(t) <= 44]
    if sweet:
        # 保留原顺序的第一条甜区句（观点段的第一句通常就是主张）。
        return sweet[0]
    if candidates:
        shortest = min(candidates, key=len)
        if len(shortest) <= 76:
            return shortest
    return title


def _spotlight_phrases(core):
    """把完整句切成 2–4 个短分句（每条 2–20 字，全部分句都保留，不挑着丢信息）。"""
    parts = [_clean(p) for p in _CLAUSE_SPLIT_RE.split(core or "")]
    parts = [p for p in parts if p]
    if 2 <= len(parts) <= 4 and all(2 <= len(p) <= 20 for p in parts):
        return parts
    return []


def _stat_subtitle(seg, src_sentence, raw_span):
    sub = _clean(seg.get("title"))
    if sub and sub not in src_sentence and len(sub) <= 28:
        return sub
    for clause in _CLAUSE_SPLIT_RE.split(src_sentence or ""):
        if raw_span and raw_span in clause:
            short = _clean(clause.replace(raw_span, "", 1))
            if 4 <= len(short) <= 24:
                return short
    return _MODE_LABELS["stat"]


def _fit_cls(text, kind):
    n = len(text)
    if kind == "core":
        if n <= 14:
            return "av-core-txt av-core-xl"
        if n <= 26:
            return "av-core-txt av-core-lg"
        if n <= 44:
            return "av-core-txt"
        return "av-core-txt av-core-sm"
    return "av-cmp-text"


def compute_segment_waveforms(manifest, bars=WAVE_BARS):
    """从母带 WAV 计算每个内容段的真实人声波形峰值（0..1 浮点数组）。

    纯标准库读取 16-bit PCM WAV（pipeline 统一写 pcm_s16le）。以全片非零桶 RMS 的
    第 90 百分位作为满幅参考（而非逐段各自归一），保留段与段之间的真实响度差，
    句间停顿处自然回落。文件不存在或格式不支持时返回 {}，调用方不画波形。
    """
    path = manifest.get("combined_audio")
    if not path or not os.path.isfile(path):
        return {}
    try:
        with wave.open(path, "rb") as wf:
            if wf.getsampwidth() != 2 or wf.getcomptype() != "NONE":
                return {}
            rate = wf.getframerate()
            channels = max(1, wf.getnchannels())
            raw = wf.readframes(wf.getnframes())
        samples = array.array("h")
        samples.frombytes(raw)
        if sys.byteorder != "little":
            samples.byteswap()
    except (OSError, wave.Error, EOFError):
        return {}
    if rate <= 0 or not samples:
        return {}

    segs = []
    for seg in manifest.get("segments") or []:
        sents = seg.get("sentences") or []
        if not sents:
            continue
        t0 = max(0.0, float(sents[0].get("start_time") or 0.0))
        last = sents[-1]
        t1 = float(last.get("start_time") or 0.0) + float(last.get("duration") or 0.0)
        if t1 - t0 > 0.05:
            segs.append((seg.get("id"), t0, t1))
    if not segs:
        return {}

    # 先按全片固定 100ms 桶算 RMS，取第 90 百分位作全局满幅参考，避免静音段噪底被拉满。
    ref_bucket_sec = 0.1
    total_frames = len(samples) // channels
    total_sec = total_frames / rate
    n_ref = max(1, int(total_sec / ref_bucket_sec))
    stride = max(1, rate // 8000)

    def _bucket_rms(start_f, end_f):
        lo = max(0, start_f)
        hi = min(total_frames, end_f)
        if hi <= lo:
            return 0.0
        acc = 0
        cnt = 0
        for f in range(lo, hi, stride):
            base = f * channels
            acc += samples[base] * samples[base]
            cnt += 1
        return math.sqrt(acc / max(1, cnt))

    ref_values = []
    for i in range(n_ref):
        a = int(i * ref_bucket_sec * rate)
        b = int((i + 1) * ref_bucket_sec * rate)
        ref_values.append(_bucket_rms(a, b))
    nz = sorted(v for v in ref_values if v > 0)
    if not nz:
        return {}
    ref_peak = nz[min(len(nz) - 1, int(len(nz) * 0.90))] or 1.0

    out = {}
    for sid, t0, t1 in segs:
        peaks = []
        span = t1 - t0
        for i in range(bars):
            a = int((t0 + span * i / bars) * rate)
            b = int((t0 + span * (i + 1) / bars) * rate)
            rms = _bucket_rms(a, b)
            peaks.append(max(0.04, min(1.0, rms / ref_peak)))
        out[sid] = peaks
    return out


def _waveform_svg(sid, peaks):
    n = len(peaks)
    paths = []
    for i, p in enumerate(peaks):
        x = round((i + 0.5) * (WAVE_VIEW_W / n), 2)
        half = max(3.0, round(p * (WAVE_VIEW_H / 2 - 6), 1))
        y0 = round(WAVE_VIEW_H / 2 - half, 1)
        paths.append(f"M{x:.2f} {y0:.1f}v{2 * half:.1f}")
    d = "".join(paths)
    clip_id = f"av-{sid}-waveclip"
    rect_id = f"{clip_id}-rect"
    play_id = f"av-{sid}-waveplay"
    return (
        f'<div class="av-wave" aria-hidden="true">'
        f'<svg class="av-wave-svg" viewBox="0 0 {WAVE_VIEW_W} {WAVE_VIEW_H}" '
        f'preserveAspectRatio="none">'
        f'<defs><clipPath id="{esc(clip_id)}">'
        f'<rect id="{esc(rect_id)}" x="0" y="0" width="{WAVE_VIEW_W}" height="{WAVE_VIEW_H}"/>'
        f'</clipPath></defs>'
        f'<path class="av-wave-base" d="{d}"/>'
        f'<path class="av-wave-live" clip-path="url(#{esc(clip_id)})" d="{d}"/>'
        f'<line id="{esc(play_id)}" class="av-wave-play" '
        f'x1="0" y1="4" x2="0" y2="{WAVE_VIEW_H - 4}"/>'
        f'</svg></div>'
    )


def _bar_html():
    return '<i class="av-bar"><b class="av-bar-fill"></b></i>'


def build_auto_viz(seg, sid, aspect="vertical", peaks=None):
    """为缺图槽位段生成诚实视觉中心，返回 (html_str, meta)。"""
    sentences = _sentences(seg)
    title = seg.get("title") or ""
    mode = "spotlight"
    body = ""
    items = 0
    extra_meta = {}

    stat = _find_stat(sentences)
    # 强量纲读数（%/倍）优先于 reframe：典型场景是第 1 句抛 KPI（65%）、第 2 句
    # 用「不是…而是…」解释原因——讲数据的页被后半句拐成观点对照，大数字就没了。
    strong_stat = stat if (stat and stat[1] in ("%", "％", "倍")) else None  # 中文 成 已归一为 %
    reframe = None if strong_stat else _find_reframe(sentences)
    vs_pair = _find_explicit_vs(sentences) if not reframe else None
    item_texts = []
    if strong_stat:
        reframe = None
        vs_pair = None
        stat = strong_stat
    if reframe:
        mode = "reframe"
        left, right, lmark, rmark = reframe
        items = 2
        item_texts = [left, right]
        body = (
            '<div class="av-cmp-grid av-reframe">'
            f'<div class="av-item av-cmp-card av-cmp-l" id="av-{esc(sid)}-it-0">'
            f'<div class="av-side-tag">{esc(lmark)}</div>'
            f'<div class="av-cmp-text">{esc(left)}</div>'
            '</div>'
            '<div class="av-cmp-mid av-arrow" aria-hidden="true">→</div>'
            f'<div class="av-item av-cmp-card av-cmp-r" id="av-{esc(sid)}-it-1">'
            f'<div class="av-side-tag">{esc(rmark)}</div>'
            f'<div class="av-cmp-text">{esc(right)}</div>'
            '</div></div>')
    elif vs_pair:
        mode = "compare"
        left, right = vs_pair
        items = 2
        item_texts = [left, right]
        body = (
            '<div class="av-cmp-grid">'
            f'<div class="av-item av-cmp-card av-cmp-l" id="av-{esc(sid)}-it-0">'
            '<div class="av-side-tag">对照 A</div>'
            f'<div class="av-cmp-text">{esc(left)}</div>'
            + _bar_html() +
            '</div>'
            '<div class="av-cmp-mid"><span>VS</span></div>'
            f'<div class="av-item av-cmp-card av-cmp-r" id="av-{esc(sid)}-it-1">'
            '<div class="av-side-tag">对照 B</div>'
            f'<div class="av-cmp-text">{esc(right)}</div>'
            + _bar_html() +
            '</div></div>')
    else:
        steps = [] if stat else _extract_steps(sentences)
        if stat:
            mode = "stat"
            digits, unit, src_sentence, raw_span = stat
            items = 1
            num_cls = "av-stat-val av-num-lg" if len(digits) <= 3 else "av-stat-val av-num-md"
            unit_html = f'<span class="av-stat-unit">{esc(unit)}</span>' if unit else ""
            sub = _stat_subtitle(seg, src_sentence, raw_span)
            item_texts = [digits]
            body = (
                '<div class="av-stat-block av-item" '
                f'id="av-{esc(sid)}-it-0">'
                f'<div class="{num_cls}">{esc(digits)}{unit_html}</div>'
                f'<div class="av-stat-sentence">{esc(sub)}</div>'
                + _bar_html() + '</div>')
        elif steps:
            mode = "steps"
            items = len(steps)
            item_texts = list(steps)
            rows = "".join(
                f'<div class="av-item av-step" id="av-{esc(sid)}-it-{i}">'
                f'<span class="av-step-no">{i + 1:02d}</span>'
                f'<span class="av-step-txt">{esc(t)}</span></div>'
                for i, t in enumerate(steps))
            body = f'<div class="av-steps">{rows}</div>'
        else:
            mode = "spotlight"
            core = _spotlight_sentence(seg, sentences)
            phrases = _spotlight_phrases(core)
            if phrases:
                items = len(phrases)
                item_texts = list(phrases)
                rows = "".join(
                    f'<div class="av-item av-phrase" id="av-{esc(sid)}-it-{i}">'
                    f'<span class="av-phrase-bar" aria-hidden="true"></span>'
                    f'<span class="av-phrase-txt">{esc(p)}</span></div>'
                    for i, p in enumerate(phrases))
                body = f'<div class="av-phrase-list">{rows}</div>'
            else:
                items = 1
                item_texts = [core]
                body = (
                    '<div class="av-core-wrap av-item" '
                    f'id="av-{esc(sid)}-it-0">'
                    '<div class="av-quote-mark" aria-hidden="true">“</div>'
                    f'<div class="{_fit_cls(core, "core")}">{esc(core)}</div>'
                    + _bar_html() + '</div>')

    wave_html = ""
    wave_n = 0
    if peaks:
        wave_n = len(peaks)
        wave_html = _waveform_svg(sid, peaks)

    label = _MODE_LABELS[mode]
    # 跨页擦除时新旧两页的 Auto-Viz 同位置叠在一起，官方 layout 检查会把两页的卡头
    # 判成不可读重叠。豁免挂在卡片根（卡片内的字都属于它，且不是场景根）——与句子流
    # verse 同一处境、同一口径；Auto-Viz 内部版式由代码固定，不靠人工排版。
    root = (
        f'<div class="auto-viz av-mode-{mode}" id="av-{esc(sid)}" data-av-mode="{mode}" '
        f'data-layout-allow-overlap data-layout-allow-occlusion>'
        f'<i class="av-sweep" aria-hidden="true" data-layout-allow-overflow>'
        f'<b class="av-sweep-band"></b></i>'
        f'<div class="av-head"><span class="av-badge">{label}</span>'
        f'<span class="av-head-line" aria-hidden="true"></span></div>'
        f'{body}{wave_html}</div>')
    meta = {"mode": mode, "items": items, "wave": wave_n, "item_texts": item_texts,
            "has_bar": "av-bar-fill" in body}
    meta.update(extra_meta)
    return root, meta
