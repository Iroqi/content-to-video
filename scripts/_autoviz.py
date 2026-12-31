#!/usr/bin/env python3
"""Auto-Viz：缺图槽位段的自动视觉导演（纯标准库、零外部素材依赖）。

默认槽位版式原本是「标题 + 4:3 图槽 + 底部句子流」。当这一段没有配图时，
旧实现只剩一块死黑图槽（`--slot-no-image` 也只是把句子流拉长填洞，仍然像
一页没排完的 PPT）。Auto-Viz 在**图槽原几何盒**内按内容生成一个视觉中心：

  - stat      句子里有带单位/读数的数字 → 大数字表盘（径向进度环 + 刻度 + 转子）
              + 论据卡片，数字按表盘弧度随段长扫过；
  - compare   句子含「不是…而是… / 与其…不如… / 从…到… / A vs B / 而 / 但」对照
              → 双栏对照卡 + 中央 VS 徽标，左右随对应句序点亮；
  - steps     能抽出 ≥3 条互不相同的推进短语 → 步骤/要点卡栈（横屏 2×2 网格），
              每张卡绑定旁白句子的 start_time 点亮并长出进度条；
  - spotlight 其余段落 → 核心观点大字板 + 装饰轨道盘 + 卫星关键词卡，避免把顶部
              已经印过的标题/副标题原样再印一遍。

设计约束（全部服务于逐帧 seek 确定性渲染与官方 hyperframes check）：
  1. DOM 只由 Python 生成，文本一律 HTML 转义；无随机数（同一份输入字节级稳定）；
  2. 文字互不重叠、装饰 SVG 与文字各占独立 flex 格子（不叠在文字上方，避免
     Layout 门禁的 elementFromPoint 遮挡误判）；
  3. 组件模块只产 DOM 与 meta（模式名、条目数、频谱柱数），GSAP 时间线由
     html_renderer._auto_viz_lines 统一写入主时间线：全部补间有限时长、不写
     `repeat:-1`、不写 `transition`，未念条目保持约 0.45 可见度而非消失；
  4. 底部频谱条在整段时长内做多相位起伏补间，保证任意 1s 采样间隔都有真实的
     像素运动（观感门禁 dead_seconds 针对的正是"页内几秒纹丝不动"）。
"""
import html as _html
import math
import re

EQ_COUNT = 26  # 频谱柱数：底边一排等宽柱，占满槽位卡内宽

_MODE_LABELS = {
    "stat": "数据焦点",
    "compare": "对照拆解",
    "steps": "推进路径",
    "spotlight": "核心观点",
}

_STRIP_CHARS = " \t\r\n，。！？、：；“”‘’\"'（）()《》〈〉「」【】—…·~～-"

_COMPARE_PATTERNS = (
    re.compile(r"不是[：:]?\s*([^，。；！？]{1,26})[，,]?\s*而是\s*([^，。；！？]{1,26})"),
    re.compile(r"与其\s*([^，。；！？]{1,26})[，,]?\s*不如\s*([^，。；！？]{1,26})"),
    re.compile(r"(?:从|由)\s*([^，。；！？]{1,22}?)(?:转向|变成|到|升级为|走向)\s*([^，。；！？]{1,22})"),
    re.compile(r"([\w\u4e00-\u9fff]{1,14})\s*(?:vs|VS|Vs)\s*([\w\u4e00-\u9fff]{1,14})"),
)

_NUM_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(%|％|倍|万亿|亿|万|千|百|元|块|秒|分钟|小时|天|年|个月|月|周|次|个|条|位|名|人|倍|x|X|k|K)?")

_LEAD_FILLER_RE = re.compile(
    r"^(?:其实|所以|因为|如果|那么|然后|首先|接下来|我们|大家|你|我|这意味着|也就是说|换句话说|"
    r"本质上|关键在于|要知道|数据说明|说明|研究表明|可见|真正|最重要|关键|所谓)[，,\s：:]+")

_LEAD_VERB_FILLER_RE = re.compile(r"^(?:数据说明|研究表明|就是|可见|说明)")

_STEP_LEAD_RE = re.compile(
    r"^(?:第[一二三四五六1-4][步点]?|首先|第一步|其次|然后|接着|接下来|再|最后)[，,：:\s]*")


def esc(v):
    return _html.escape(str(v), quote=True)


def _clean(text):
    # 先剥完整标签（避免把 <script> 之类当成文字印上卡面），再规范化空白
    s = re.sub(r"<[^>]+>", "", str(text or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s.strip(_STRIP_CHARS).strip()


def _clauses(text):
    parts = re.split(r"[，。；！？,;!?]|——", _clean(text))
    return [p for p in (_clean(x) for x in parts) if len(p) >= 2]


_TAIL_FUNC = "的了和与在是把被让为于及到成最就都也能会该去来上中下里哪一"


def _short(text, limit):
    s = _clean(text)
    if len(s) <= limit:
        return s
    cut = s[:limit]
    # 截断处若把一个连续数字/英文词拦腰斩断（如 73% 只剩 73、10秒 只剩 10），
    # 宁可把这个半截数词整段退掉，也不留"73"配一个孤零零的"半"字。
    m_tail = re.search(r"[\dA-Za-z.]+$", cut)
    if m_tail and m_tail.end() == len(cut) and m_tail.start() > 0:
        cut = cut[:m_tail.start()]
    cut = re.sub(r"<[^<>]*$", "", cut)  # 去掉切到一半的残缺标签，不留孤立 "<"
    s = cut.rstrip(_TAIL_FUNC)
    return s or _clean(text)[:limit]


def _dedupe(items):
    out, seen = [], set()
    for x in items:
        k = _clean(x)
        if len(k) >= 2 and k not in seen:
            seen.add(k)
            out.append(k)
    return out


def _find_compare(sentences):
    for s in sentences:
        t = _clean(s.get("text"))
        if not t:
            continue
        for pat in _COMPARE_PATTERNS:
            m = pat.search(t)
            if m:
                left, right = _short(m.group(1), 16), _short(m.group(2), 16)
                if len(left) >= 2 and len(right) >= 2:
                    return left, right
        # 宽松转折对照：「X，但/而/却 Y」且两侧都成词、不是短虚词
        m = re.search(r"([^，。；]{3,24})[，,]\s*(?:但|但是|然而|却|而)\s*(.+)", t)
        if m:
            left, right = _short(m.group(1), 16), _short(m.group(2), 16)
            if len(left) >= 3 and len(right) >= 3:
                return left, right
    return None


def _find_stat(seg, sentences):
    """优先选「带单位数字」，找不到再退到短裸数字。返回 (数字, 单位, 标签, 原句文本)。"""
    haystacks = []
    if seg.get("tagline"):
        haystacks.append((seg["tagline"], 2))
    for i, s in enumerate(sentences):
        haystacks.append((s.get("text", ""), 1 if i < 2 else 0))
    best = None
    best_score = -1
    for text, prio in haystacks:
        for m in _NUM_RE.finditer(text):
            digits, unit = m.group(1), (m.group(2) or "")
            if digits.startswith("0") and len(digits) > 1 and not digits.startswith("0."):
                continue
            if len(digits) > 8:
                continue
            score = prio * 10 + (20 if unit else 0)
            if unit in ("%", "％", "倍"):
                score += 8
            if score > best_score:
                best_score = score
                best = (digits, unit, text, m)
    if best is None:
        return None
    digits, unit, src, m = best
    label = _clean(src[:m.start()] + " " + src[m.end():])
    # 去掉紧挨数字的空壳连接词，保留语义主干；太长就取所在分句
    clauses = [c for c in _clauses(src) if digits not in c or len(_clean(c.replace(digits, ""))) >= 2]
    cand = ""
    for c in _clauses(src):
        stripped = _clean(c.replace(digits + unit, "").replace(digits, ""))
        stripped = re.sub(r"^(?:提升|增长|提高|达到|做到|只有|占比|约为|接近|是|有|为|了)+", "", stripped)
        if len(stripped) >= 2:
            cand = stripped
            break
    if not cand:
        cand = re.sub(r"^(?:提升|增长|提高|达到|是|有)", "", label)
    label = _short(cand or "核心指标", 12)
    return digits, unit, label, src


def _evidence_phrases(sentences, exclude=(), limit=3, max_len=7):
    # 先收"天然就短"的完整分句（读起来是完整语义块），再拿长分句的短截断补位；
    # 避免三条论据全是半句话切出来的半截动词结构。
    natural, sliced = [], []
    for s in sentences:
        for c in _clauses(s.get("text")):
            if len(c) <= max_len:
                natural.append(c)
            else:
                sliced.append(_short(c, max_len))
    pool = _dedupe(natural + sliced)
    ex = [_clean(e) for e in exclude if e]
    out = []
    for p in pool:
        if len(p) < 2:
            continue
        if any(p == e or (len(p) >= 4 and p in e) or (len(e) >= 4 and e in p) for e in ex):
            continue
        out.append(p)
        if len(out) >= limit:
            break
    return out


def _extract_stat_chips(sentences, label, value_text, title):
    digits = re.match(r"\d+(?:\.\d+)?", value_text or "")
    d_str = digits.group(0) if digits else ""
    # 芯片优先选不含主数字的语义短句：主数字已经在大表盘左侧，chip 里再切一个
    # "流失率高达73"既重复又容易把数字和百分号拆到两行。
    non_num = []
    for s in sentences:
        for c in _clauses(s.get("text")):
            if d_str and d_str in c:
                continue
            c2 = _LEAD_FILLER_RE.sub("", c)
            c2 = _LEAD_VERB_FILLER_RE.sub("", c2) or c2
            non_num.append(c2)
    chips = _evidence_phrases(
        [{"text": "，".join(non_num)}] if non_num else sentences,
        exclude=(label, value_text), limit=3, max_len=9)
    if len(chips) < 2:
        extra = _short(label, 9)
        if extra and extra not in chips:
            chips.insert(0, extra)
    if len(chips) < 2:
        t_short = _short(title, 9)
        if t_short and t_short not in chips:
            chips.append(t_short)
    return chips[:3]


def _extract_steps(sentences):
    """只有 ≥3 句带显式步骤标记（第X步/首先/其次/然后/最后）才判 steps。

    普通陈述段几乎总能切出 3 条不同分句，若拿"分句数 ≥3"当步骤判据，
    观点段、金句段会全部被误送进"推进路径"，spotlight 永远没有出场机会。
    """
    marked = []
    for s in sentences:
        cl = _clauses(s.get("text"))
        if not cl:
            continue
        raw = cl[0]
        stripped = _STEP_LEAD_RE.sub("", raw)
        if stripped != raw and len(_clean(stripped)) >= 2:
            marked.append(_short(stripped, 16))
    marked = _dedupe(marked)
    return marked[:4] if len(marked) >= 3 else []


def _spotlight_core_and_sats(seg, sentences):
    title = _clean(seg.get("title"))
    core = ""
    for s in sentences[:2]:
        t = _clean(s.get("text"))
        t = _LEAD_FILLER_RE.sub("", t)
        first = _clauses(t)[0] if _clauses(t) else t
        cand = _short(first, 10)
        if len(cand) >= 4 and cand != title and cand not in title:
            core = cand
            break
    if not core:
        # 首句本身很短或正好与标题同文时，取首句后半段或标题里的关键短语
        for s in sentences[:3]:
            for c in _clauses(s.get("text")):
                if c != title and c not in title and len(c) >= 4:
                    core = _short(c, 10)
                    break
            if core:
                break
    if not core:
        core = _short(re.sub(r"[：:—-]", " ", title).split(" ")[-1] or title, 10)
    sats = _evidence_phrases(sentences, exclude=(core, title, seg.get("tagline")), limit=3, max_len=14)
    if len(sats) < 2:
        for s in sentences:
            for c in _clauses(s.get("text")):
                sc = _short(c, 14)
                if sc != core and sc not in sats and len(sc) >= 2:
                    sats.append(sc)
                if len(sats) >= 3:
                    break
            if len(sats) >= 3:
                break
    return core, sats[:3]


def _dial_svg():
    ticks = []
    for k in range(24):
        ang = math.radians(k * 15 - 90)
        r0, r1 = (88.0, 100.0) if k % 3 == 0 else (93.0, 100.0)
        x0, y0 = 130 + r0 * math.cos(ang), 130 + r0 * math.sin(ang)
        x1, y1 = 130 + r1 * math.cos(ang), 130 + r1 * math.sin(ang)
        ticks.append(
            f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" '
            f'class="av-tick{" av-tick-major" if k % 3 == 0 else ""}"/>')
    return (
        '<svg class="av-dial-svg" viewBox="0 0 260 260" aria-hidden="true">'
        '<circle cx="130" cy="130" r="116" class="av-dial-outer"/>'
        '<circle cx="130" cy="130" r="112" class="av-dial-track"/>'
        '<circle class="av-ring-arc" cx="130" cy="130" r="112" pathLength="100" '
        'stroke-dasharray="100" stroke-dashoffset="100" transform="rotate(-90 130 130)"/>'
        + "".join(ticks) +
        '<circle cx="130" cy="130" r="70" class="av-dial-inner"/>'
        '<g class="av-rotor"><circle cx="130" cy="18" r="7" class="av-rotor-dot"/>'
        '<circle cx="130" cy="30" r="3.5" class="av-rotor-tail"/></g>'
        '</svg>')


def _bar_html():
    return '<i class="av-bar"><b class="av-bar-fill"></b></i>'


def _eq_html():
    bars = "".join('<i class="av-eq-bar"></i>' for _ in range(EQ_COUNT))
    return f'<div class="av-eq" aria-hidden="true">{bars}</div>'


def build_auto_viz(seg, sid, aspect="vertical"):
    """为缺图槽位段生成视觉中心。返回 (html_str, meta)。

    meta 字段：mode / items（.av-item 数量）/ eq（频谱柱数）/ has_ring / has_rotor。
    """
    sentences = seg.get("sentences") or []
    title = seg.get("title") or ""
    mode = "spotlight"
    body = ""
    items = 0
    extra_meta = {}

    cmp_pair = _find_compare(sentences)
    stat = _find_stat(seg, sentences) if not cmp_pair else None
    if cmp_pair:
        mode = "compare"
        left, right = cmp_pair
        items = 2
        body = (
            '<div class="av-cmp-grid">'
            f'<div class="av-item av-cmp-card av-cmp-l" id="av-{esc(sid)}-it-0">'
            '<div class="av-cmp-idx">01</div>'
            f'<div class="av-cmp-text{" av-cmp-sm" if len(left) > 11 else ""}">{esc(left)}</div>'
            + _bar_html() +
            '</div>'
            '<div class="av-cmp-mid"><span>VS</span></div>'
            f'<div class="av-item av-cmp-card av-cmp-r" id="av-{esc(sid)}-it-1">'
            '<div class="av-cmp-idx">02</div>'
            f'<div class="av-cmp-text{" av-cmp-sm" if len(right) > 11 else ""}">{esc(right)}</div>'
            + _bar_html() +
            '</div></div>')
    elif stat:
        digits, unit, label, _src = stat
        mode = "stat"
        val_text = digits + unit
        chips = _extract_stat_chips(sentences, label, val_text, title)
        items = max(1, len(chips))
        chips_html = "".join(
            f'<div class="av-item av-chip" id="av-{esc(sid)}-it-{i}"><div class="av-chip-txt">{esc(c)}</div>'
            + _bar_html() + '</div>' for i, c in enumerate(chips))
        num_cls = "av-stat-val av-num-lg" if len(digits) <= 3 else "av-stat-val av-num-md"
        unit_html = f'<span class="av-stat-unit">{esc(unit)}</span>' if unit else ""
        body = (
            '<div class="av-stat-main">'
            '<div class="av-stat-left">'
            f'<div class="{num_cls}">{esc(digits)}{unit_html}</div>'
            f'<div class="av-stat-label">{esc(label)}</div>'
            '</div>'
            f'<div class="av-dial">{_dial_svg()}<div class="av-dial-tag">随叙事演进</div></div>'
            '</div>'
            f'<div class="av-chips av-n{len(chips)}">{chips_html}</div>')
        extra_meta = {"has_ring": True, "has_rotor": True}
    else:
        steps = _extract_steps(sentences)
        if steps:
            mode = "steps"
            items = len(steps)
            rows = "".join(
                f'<div class="av-item av-step" id="av-{esc(sid)}-it-{i - 1}"><span class="av-step-no">{i:02d}</span>'
                f'<span class="av-step-txt">{esc(t)}</span>'
                f'<span class="av-step-dot"></span></div>'
                for i, t in enumerate(steps, 1))
            body = f'<div class="av-steps">{rows}</div>'
        else:
            core, sats = _spotlight_core_and_sats(seg, sentences)
            mode = "spotlight"
            items = max(1, len(sats))
            sats_html = "".join(
                f'<div class="av-item av-sat" id="av-{esc(sid)}-it-{i - 1}"><span class="av-sat-no">{i:02d}</span>'
                f'<span class="av-sat-t">{esc(s)}</span></div>'
                for i, s in enumerate(sats, 1)) or (
                f'<div class="av-item av-sat" id="av-{esc(sid)}-it-0"><span class="av-sat-no">01</span>'
                f'<span class="av-sat-t">{esc(_short(title, 9))}</span></div>')
            core_px_cls = "av-core-txt av-core-lg" if len(core) <= 6 else "av-core-txt"
            sub = ""
            for st_s in sentences:
                for c0 in _clauses(st_s.get("text")):
                    c0 = _LEAD_FILLER_RE.sub("", c0) or c0
                    if 4 <= len(c0) <= 13 and c0 != core and all(c0 not in x and x not in c0 for x in sats if len(x) >= 4):
                        sub = c0
                        break
                if sub:
                    break
            sub_html = f'<div class="av-core-sub">{esc(sub)}</div>' if sub else ""
            body = (
                '<div class="av-core-wrap">'
                '<div class="av-core">'
                f'<div class="{core_px_cls}">{esc(core)}</div>'
                + sub_html + _bar_html() +
                '</div>'
                f'<div class="av-dial av-core-dial">{_dial_svg()}</div>'
                '</div>'
                f'<div class="av-sats av-n{len(sats) if sats else 1}">{sats_html}</div>')
            extra_meta = {"has_ring": True, "has_rotor": True}

    label = _MODE_LABELS[mode]
    root = (
        f'<div class="auto-viz av-mode-{mode}" id="av-{esc(sid)}" data-av-mode="{mode}">'
        f'<div class="av-head"><span class="av-badge"><i class="av-dot"></i>{label}</span>'
        f'<span class="av-head-line" aria-hidden="true"></span></div>'
        f'{body}{_eq_html()}</div>')
    meta = {"mode": mode, "items": items, "eq": EQ_COUNT}
    meta.update(extra_meta)
    return root, meta
