#!/usr/bin/env python3
"""推演图编译器（layout:"diagram"）：模型给语义结构，代码算坐标、配色与逐拍补间。

science.md 曾指出链路上缺一台「意图 → 实现」的翻译机：写稿侧只有 `beats`
（{on, change} 人话），实现侧却要人手写 SVG 坐标与 images.json 的 animate.steps。
本模块补上这台翻译机的画面侧——作者只声明五种科普高频场景之一：

  flow     机制流 / 因果链 / 循环（nodes + edges，支持分支汇合、回边与 cycle 环流）
  layers   分层结构 / 剖面层级（layers：大气、地壳、皮肤、协议栈……）
  chart    定量对比 / 趋势（items：bar 横条 / col 柱状 / line 折线，自动刻度与网格）
  formula  公式与符号释义（terms：公式大字 + 符号解释卡同组点亮）
  matrix   多属性对照矩阵（cols × rows：行揭示、列聚焦）

工程红线（与仓库既有约束同源）：
  - 纯 Python 标准库、生成期一次算完；运行时零 DOM 测量、零随机、零墙钟。
  - 所有 SVG id 以 `dg-{sid}-` 开头，页与页之间不撞 id，GSAP 选择器不串台。
  - 坐标确定性推导；文字按 CJK/ASCII 宽度模型换行，字数与字号在契约/渲染双层设防。
  - 文字色过 `ensure_text_contrast`（对卡片底与页底 ≥4.6），图内字号全部 ≥26px。
  - 元素分组只补间 `opacity`（包围盒全程恒定，补间中途不制造文字重叠或越界）；
    聚光用预置 halo 描边的 `opacity` 表达；初始状态在生成期直接写进 SVG 属性。
"""
import math
import re

from _theme import css_color_to_hex, ensure_text_contrast, is_safe_css_color, mix, relative_luminance
from _validate import _reject_unknown_keys, _validate_display_text, is_finite_number

# ── 作者决策阈值（写稿写法据此而定）────────────────────────────────────────
FLOW_NODES_MIN, FLOW_NODES_MAX = 2, 6
FLOW_EDGES_MAX = 9
FLOW_LABEL_MAX, FLOW_SUB_MAX, FLOW_EDGE_LABEL_MAX = 10, 14, 8
LAYERS_MIN, LAYERS_MAX = 2, 5
LAYER_LABEL_MAX, LAYER_SUB_MAX, LAYER_TAG_MAX = 10, 16, 8
CHART_ITEMS_MIN, CHART_ITEMS_MAX = 2, 6
CHART_LABEL_MAX, CHART_DISPLAY_MAX, CHART_UNIT_MAX = 10, 8, 6
FORMULA_TERMS_MIN, FORMULA_TERMS_MAX = 2, 7
FORMULA_TERM_MAX, FORMULA_NOTE_MAX = 10, 14
MATRIX_COLS_MIN, MATRIX_COLS_MAX = 2, 3
MATRIX_ROWS_MIN, MATRIX_ROWS_MAX = 2, 4
MATRIX_HEAD_MAX, MATRIX_LABEL_MAX, MATRIX_CELL_MAX = 8, 8, 10
CUES_MAX, NOTE_MAX, CENTER_MAX = 12, 22, 8

DIAGRAM_KINDS = ("flow", "layers", "chart", "formula", "matrix")
TONES = ("accent", "cool", "warm", "good", "warn", "bad", "muted")

MIN_FONT_PX = 28          # 与官方 hyperframes craft 28px 字下限对齐（_fs 统一兜底）
DIM_OPACITY = 0.62        # 显式 focus 聚光时未聚焦元素保留的不透明度（仍保证可读）
_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,23}$")
_OPS = frozenset("=+-−×÷*/≈→←<>≤≥")


# ── 基础工具 ───────────────────────────────────────────────────────────────
def esc(value):
    import html as _html
    return _html.escape(str(value), quote=True)


def _num(v):
    s = f"{float(v):.2f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s == "-0" else s


def _fs(v):
    return max(MIN_FONT_PX, int(round(v)))


def _line(value, where, limit):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where} 必须是非空字符串")
    text = value.strip()
    if "\n" in text or "\r" in text:
        raise ValueError(f"{where} 必须是单行文字（不含换行）")
    _validate_display_text(text, where)
    if len(text) > limit:
        raise ValueError(
            f"{where}（{text!r}）有 {len(text)} 字，超过上限 {limit} 字"
            "——推演图按固定卡位排版，超长文字请压短或拆到旁白里讲")
    return text


def _check_tone(value, where):
    if value is None:
        return None
    if not isinstance(value, str) or (value not in TONES and not is_safe_css_color(value)):
        raise ValueError(
            f"{where} 的 tone={value!r} 不是合法色调：可用语义色 "
            f"{'、'.join(TONES)}，或 6 位 hex（如 #38bdf8）")
    return value


def _check_id(value, where):
    if not isinstance(value, str) or not _ID_RE.match(value):
        raise ValueError(
            f"{where} 的 id={value!r} 不合法：须字母开头、只含字母/数字/_/-、1–24 字符"
            "（它会拼进 SVG 元素 id 与 GSAP 选择器）")
    return value


def _tw_units(text):
    """文本宽度估算（单位 = 一个 CJK 全角字宽）：CJK 1.0、数字 0.58、大写 0.68、其余 0.54。"""
    u = 0.0
    for ch in str(text):
        o = ord(ch)
        if ch.isspace():
            u += 0.30
        elif o > 0x2E7F:
            u += 1.0
        elif ch.isdigit():
            u += 0.58
        elif ch.isupper():
            u += 0.68
        else:
            u += 0.54
    return u


def _wrap(text, max_units, max_lines=2):
    """按估算宽度贪心折行，最多 max_lines 行（契约层字数上限已保证行数装得下）。"""
    text = str(text).strip()
    max_units = max(1.0, max_units)
    if _tw_units(text) <= max_units:
        return [text]
    lines, cur = [], ""
    for ch in text:
        if _tw_units(cur + ch) > max_units and cur:
            lines.append(cur.rstrip())
            cur = ch.lstrip()
        else:
            cur += ch
    if cur.strip():
        lines.append(cur.strip())
    if len(lines) <= max_lines:
        return lines
    return lines[:max_lines - 1] + ["".join(lines[max_lines - 1:])]


def _is_operator(text):
    return bool(text) and all(ch in _OPS for ch in str(text))


def _fmt_val(v):
    f = float(v)
    if abs(f - round(f)) < 1e-9:
        return str(int(round(f)))
    return f"{f:.2f}".rstrip("0").rstrip(".")


def _nice_max(v):
    if v <= 0:
        return 1.0
    base = 10.0 ** math.floor(math.log10(v))
    frac = v / base
    for m in (1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0):
        if frac <= m + 1e-9:
            return m * base
    return 10.0 * base


# ── 契约校验 ───────────────────────────────────────────────────────────────
_FLOW_KEYS = ("kind", "nodes", "edges", "cycle", "center", "cues")
_LAYERS_KEYS = ("kind", "layers", "cues")
_CHART_KEYS = ("kind", "items", "unit", "style", "max", "highlight", "cues")
_FORMULA_KEYS = ("kind", "terms", "cues")
_MATRIX_KEYS = ("kind", "cols", "rows", "cues")


def _default_edges(nodes):
    return [{"from": nodes[i]["id"], "to": nodes[i + 1]["id"]}
            for i in range(len(nodes) - 1)]


def _flow_edges(spec):
    return spec["edges"] if spec.get("edges") is not None else _default_edges(spec["nodes"])


def _layer_id(item, i, prefix):
    return item.get("id") or f"{prefix}{i}"


def _formula_term_id(item, i):
    return (item.get("id") if isinstance(item, dict) else None) or f"t{i}"


def diagram_element_ids(spec):
    """该 diagram 可在 cue.show / cue.focus 里寻址的元素 id（按声明顺序）。"""
    kind = spec.get("kind")
    if kind == "flow":
        out = [n["id"] for n in spec["nodes"]]
        for i, e in enumerate(_flow_edges(spec)):
            out.append(e.get("id") or f"e{i}")
        return out
    if kind == "layers":
        return [_layer_id(x, i, "l") for i, x in enumerate(spec["layers"])]
    if kind == "chart":
        return [_layer_id(x, i, "i") for i, x in enumerate(spec["items"])]
    if kind == "formula":
        return [_formula_term_id(x, i) for i, x in enumerate(spec["terms"])]
    if kind == "matrix":
        return [f"c{j}" for j in range(len(spec["cols"]))] + [
            _layer_id(r, i, "r") for i, r in enumerate(spec["rows"])]
    raise ValueError(f"diagram.kind={kind!r} 不合法：只接受 {'、'.join(DIAGRAM_KINDS)}")


def _validate_cues(raw, valid_ids, where):
    if raw is None:
        return
    if not isinstance(raw, list) or not (1 <= len(raw) <= CUES_MAX):
        raise ValueError(f"{where} 必须是 1–{CUES_MAX} 条的数组（或不写，由代码按句自动编排）")
    seen_on = set()
    for i, cue in enumerate(raw):
        cw = f"{where}[{i}]"
        if not isinstance(cue, dict):
            raise ValueError(f"{cw} 必须是对象 {{on, show?, focus?, note?}}")
        _reject_unknown_keys(cue, ("on", "show", "focus", "note"), cw)
        on = cue.get("on")
        if isinstance(on, bool) or not isinstance(on, int) or on < 0:
            raise ValueError(f"{cw} 的 'on' 必须是非负整数（0 = 本段第一句旁白），实际 {on!r}")
        if on in seen_on:
            raise ValueError(f"{cw} 的 on={on} 与同段另一条 cue 重复：一句旁白对应一个画面状态")
        seen_on.add(on)
        for key in ("show", "focus"):
            val = cue.get(key)
            if val is None:
                continue
            if not isinstance(val, list):
                raise ValueError(f"{cw} 的 '{key}' 必须是元素 id 数组")
            for x in val:
                if not isinstance(x, str) or x not in valid_ids:
                    raise ValueError(
                        f"{cw} 的 '{key}' 里有 '{x}'，不是本图可寻址元素 id：可选 {sorted(valid_ids)}")
        if cue.get("note") is not None:
            _line(cue["note"], f"{cw} 的 'note'", NOTE_MAX)


def validate_diagram(spec, where):
    """校验 `diagram` 字段（source 与 manifest 共用一份）。坏输入抛带定位的 ValueError。"""
    if not isinstance(spec, dict):
        raise ValueError(f"{where} 的 'diagram' 必须是对象（含 kind 与该种图的字段）")
    kind = spec.get("kind")
    if kind not in DIAGRAM_KINDS:
        raise ValueError(
            f"{where} 的 diagram.kind={kind!r} 不合法：只接受 "
            f"{'、'.join(DIAGRAM_KINDS)}（机制流/分层/图表/公式/对照矩阵）")

    if kind == "flow":
        _reject_unknown_keys(spec, _FLOW_KEYS, where)
        nodes = spec.get("nodes")
        if not isinstance(nodes, list) or not (FLOW_NODES_MIN <= len(nodes) <= FLOW_NODES_MAX):
            raise ValueError(f"{where} 的 'nodes' 必须是 {FLOW_NODES_MIN}–{FLOW_NODES_MAX} 个节点的数组")
        nids = set()
        for i, n in enumerate(nodes):
            nw = f"{where} 的 nodes[{i}]"
            if not isinstance(n, dict):
                raise ValueError(f"{nw} 必须是对象")
            _reject_unknown_keys(n, ("id", "label", "sub", "tone"), nw)
            nid = _check_id(n.get("id"), nw)
            if nid in nids:
                raise ValueError(f"{nw} 的 id={nid!r} 与其它节点重复")
            nids.add(nid)
            _line(n.get("label"), f"{nw} 的 label", FLOW_LABEL_MAX)
            if n.get("sub") is not None:
                _line(n["sub"], f"{nw} 的 sub", FLOW_SUB_MAX)
            _check_tone(n.get("tone"), nw)
        edges = spec.get("edges")
        if edges is not None:
            if not isinstance(edges, list) or len(edges) > FLOW_EDGES_MAX:
                raise ValueError(f"{where} 的 'edges' 必须是 0–{FLOW_EDGES_MAX} 条边的数组")
            eids = set()
            for i, e in enumerate(edges):
                ew = f"{where} 的 edges[{i}]"
                if not isinstance(e, dict):
                    raise ValueError(f"{ew} 必须是对象")
                _reject_unknown_keys(e, ("from", "to", "label", "id", "tone"), ew)
                if e.get("from") not in nids or e.get("to") not in nids:
                    raise ValueError(f"{ew} 的 from/to 必须指向 nodes 里声明过的 id"
                                     f"（{sorted(nids)}），实际 {e.get('from')!r}→{e.get('to')!r}")
                if e.get("from") == e.get("to"):
                    raise ValueError(f"{ew} 的起点与终点都是 {e.get('from')!r}（自环）"
                                     "——请把自反馈写进节点 sub 或改用 cycle:true 环流")
                eid = e.get("id")
                if eid is not None:
                    _check_id(eid, ew)
                    if eid in nids or eid in eids:
                        raise ValueError(f"{ew} 的 id={eid!r} 与节点或其它边 id 冲突")
                    eids.add(eid)
                if e.get("label") is not None:
                    _line(e["label"], f"{ew} 的 label", FLOW_EDGE_LABEL_MAX)
                _check_tone(e.get("tone"), ew)
        if spec.get("cycle") is not None and not isinstance(spec["cycle"], bool):
            raise ValueError(f"{where} 的 'cycle' 必须是 JSON 布尔 true/false")
        if spec.get("center") is not None:
            _line(spec["center"], f"{where} 的 'center'", CENTER_MAX)

    elif kind == "layers":
        _reject_unknown_keys(spec, _LAYERS_KEYS, where)
        items = spec.get("layers")
        if not isinstance(items, list) or not (LAYERS_MIN <= len(items) <= LAYERS_MAX):
            raise ValueError(f"{where} 的 'layers' 必须是 {LAYERS_MIN}–{LAYERS_MAX} 层的数组")
        ids = set()
        for i, it in enumerate(items):
            lw = f"{where} 的 layers[{i}]"
            if not isinstance(it, dict):
                raise ValueError(f"{lw} 必须是对象")
            _reject_unknown_keys(it, ("id", "label", "sub", "tag", "tone"), lw)
            lid = _layer_id(it, i, "l")
            _check_id(lid, lw)
            if lid in ids:
                raise ValueError(f"{lw} 的 id={lid!r} 重复")
            ids.add(lid)
            _line(it.get("label"), f"{lw} 的 label", LAYER_LABEL_MAX)
            if it.get("sub") is not None:
                _line(it["sub"], f"{lw} 的 sub", LAYER_SUB_MAX)
            if it.get("tag") is not None:
                _line(it["tag"], f"{lw} 的 tag", LAYER_TAG_MAX)
            _check_tone(it.get("tone"), lw)

    elif kind == "chart":
        _reject_unknown_keys(spec, _CHART_KEYS, where)
        items = spec.get("items")
        if not isinstance(items, list) or not (CHART_ITEMS_MIN <= len(items) <= CHART_ITEMS_MAX):
            raise ValueError(f"{where} 的 'items' 必须是 {CHART_ITEMS_MIN}–{CHART_ITEMS_MAX} 项的数组")
        style = spec.get("style") or "bar"
        if style not in ("bar", "col", "line"):
            raise ValueError(f"{where} 的 'style'={style!r} 不合法：只接受 'bar'(横条)、'col'(柱状)、'line'(折线)")
        if spec.get("unit") is not None:
            _line(spec["unit"], f"{where} 的 'unit'", CHART_UNIT_MAX)
        if spec.get("max") is not None and (
                not is_finite_number(spec["max"]) or float(spec["max"]) <= 0):
            raise ValueError(f"{where} 的 'max' 必须是正数（坐标轴上限），实际 {spec['max']!r}")
        ids = set()
        for i, it in enumerate(items):
            iw = f"{where} 的 items[{i}]"
            if not isinstance(it, dict):
                raise ValueError(f"{iw} 必须是对象")
            _reject_unknown_keys(it, ("id", "label", "value", "display", "tone"), iw)
            iid = _layer_id(it, i, "i")
            _check_id(iid, iw)
            if iid in ids:
                raise ValueError(f"{iw} 的 id={iid!r} 重复")
            ids.add(iid)
            _line(it.get("label"), f"{iw} 的 label", CHART_LABEL_MAX)
            if not is_finite_number(it.get("value")) or float(it["value"]) < 0:
                raise ValueError(f"{iw} 的 'value' 必须是非负有限数，实际 {it.get('value')!r}")
            if it.get("display") is not None:
                _line(it["display"], f"{iw} 的 display", CHART_DISPLAY_MAX)
            _check_tone(it.get("tone"), iw)
        hl = spec.get("highlight")
        if hl is not None:
            if isinstance(hl, bool) or not (
                    (isinstance(hl, int) and 0 <= hl < len(items))
                    or (isinstance(hl, str) and hl in ids)):
                raise ValueError(f"{where} 的 'highlight' 要指到 items 里的某一项"
                                 f"（0–{len(items) - 1} 的序号或该项 id），实际 {hl!r}")

    elif kind == "formula":
        _reject_unknown_keys(spec, _FORMULA_KEYS, where)
        terms = spec.get("terms")
        if not isinstance(terms, list) or not (FORMULA_TERMS_MIN <= len(terms) <= FORMULA_TERMS_MAX):
            raise ValueError(f"{where} 的 'terms' 必须是 {FORMULA_TERMS_MIN}–{FORMULA_TERMS_MAX} 项的数组")
        tids = set()
        for i, t in enumerate(terms):
            tw = f"{where} 的 terms[{i}]"
            if isinstance(t, str):
                _line(t, tw, FORMULA_TERM_MAX)
            elif isinstance(t, dict):
                _reject_unknown_keys(t, ("id", "t", "note", "tone"), tw)
                _check_id(_formula_term_id(t, i), tw)
                _line(t.get("t"), f"{tw} 的 't'", FORMULA_TERM_MAX)
                if t.get("note") is not None:
                    _line(t["note"], f"{tw} 的 note", FORMULA_NOTE_MAX)
                _check_tone(t.get("tone"), tw)
            else:
                raise ValueError(f"{tw} 必须是字符串或 {{t, note?, tone?}} 对象")
            tid = _formula_term_id(t, i)
            if tid in tids:
                raise ValueError(f"{tw} 的 id={tid!r} 重复")
            tids.add(tid)

    else:  # matrix
        _reject_unknown_keys(spec, _MATRIX_KEYS, where)
        cols = spec.get("cols")
        if not isinstance(cols, list) or not (MATRIX_COLS_MIN <= len(cols) <= MATRIX_COLS_MAX):
            raise ValueError(f"{where} 的 'cols' 必须是 {MATRIX_COLS_MIN}–{MATRIX_COLS_MAX} 列标题的字符串数组")
        for j, c in enumerate(cols):
            _line(c, f"{where} 的 cols[{j}]", MATRIX_HEAD_MAX)
        rows = spec.get("rows")
        if not isinstance(rows, list) or not (MATRIX_ROWS_MIN <= len(rows) <= MATRIX_ROWS_MAX):
            raise ValueError(f"{where} 的 'rows' 必须是 {MATRIX_ROWS_MIN}–{MATRIX_ROWS_MAX} 行的数组")
        rids = set()
        for i, r in enumerate(rows):
            rw = f"{where} 的 rows[{i}]"
            if not isinstance(r, dict):
                raise ValueError(f"{rw} 必须是对象")
            _reject_unknown_keys(r, ("id", "label", "values"), rw)
            rid = _layer_id(r, i, "r")
            _check_id(rid, rw)
            if rid in {f"c{j}" for j in range(len(cols))}:
                raise ValueError(f"{rw} 的 id={rid!r} 与矩阵列表头内建 id（c0/c1…）冲突")
            if rid in rids:
                raise ValueError(f"{rw} 的 id={rid!r} 重复")
            rids.add(rid)
            _line(r.get("label"), f"{rw} 的 label", MATRIX_LABEL_MAX)
            vals = r.get("values")
            if not isinstance(vals, list) or len(vals) != len(cols):
                raise ValueError(f"{rw} 的 'values' 必须是 {len(cols)} 个字符串（与 cols 一一对应）")
            for j, v in enumerate(vals):
                _line(v, f"{rw} 的 values[{j}]", MATRIX_CELL_MAX)

    _validate_cues(spec.get("cues"), set(diagram_element_ids(spec)), f"{where} 的 cues")


# ── 调色板与 cues 归一 ─────────────────────────────────────────────────────
_TONE_HEX = {
    "cool": "#6aa9c0",
    "warm": "#d9965a",
    "good": "#6aa883",
    "warn": "#d4b25e",
    "bad": "#cf7068",
}


def diagram_palette(ac, bgs, theme_colors):
    """从段落 accent 与主题底推导图内全部用色；文字色一律过对比度保底。"""
    bg_ref = bgs[-1] if bgs else "#080b10"
    text_hex = theme_colors.get("text_color", "#f1f5f2")
    stops = [s for s in bgs if css_color_to_hex(s)]
    bg_base = stops[0] if stops else bg_ref
    lum = relative_luminance(bg_base) or 0.0
    surf = mix(bg_base, text_hex, 0.055 if lum < 0.4 else 0.035)
    surf2 = mix(bg_base, text_hex, 0.10 if lum < 0.4 else 0.07)
    ink = ensure_text_contrast(text_hex, [surf, surf2, bg_base], 4.8)
    dim = ensure_text_contrast(mix(text_hex, bg_base, 0.28), [surf, surf2, bg_base], 4.6)
    line = mix(bg_base, text_hex, 0.22 if lum < 0.4 else 0.18)
    grid = mix(bg_base, text_hex, 0.13 if lum < 0.4 else 0.11)
    tones = {"accent": css_color_to_hex(ac) or "#2dd4bf", "muted": dim}
    tones.update(_TONE_HEX)
    tone_ink = {k: ensure_text_contrast(v, [surf, surf2, bg_base], 4.6)
                for k, v in tones.items()}
    return {"bg": bg_base, "surf": surf, "surf2": surf2, "ink": ink, "dim": dim,
            "line": line, "grid": grid, "accent": tones["accent"],
            "tones": tones, "tone_ink": tone_ink, "dark": lum < 0.4}


def _tone_color(tone, pal):
    if not tone:
        return pal["tones"]["accent"], pal["tone_ink"]["accent"]
    if tone in pal["tones"]:
        return pal["tones"][tone], pal["tone_ink"][tone]
    hx = css_color_to_hex(tone) or pal["tones"]["accent"]
    return hx, ensure_text_contrast(hx, [pal["surf"], pal["surf2"], pal["bg"]], 4.6)


def normalize_cues(spec, n_sentences, beats=None):
    """归一化 cue 列表 [{on, show, focus, note}]：on 升序且互不相同。

    - 显式 `cues`：按 on 排序；focus 缺省取 show（show 也缺省则继承上一拍 focus）。
    - 省略 `cues`：主元素按句序自动编排（有 `beats` 用其 `on`），同 on 合并成一拍。
    """
    kind = spec["kind"]
    ns = max(1, int(n_sentences or 1))
    raw_cues = spec.get("cues")
    if raw_cues:
        prev_focus = []
        out = []
        for c in sorted(raw_cues, key=lambda x: x["on"]):
            show = list(dict.fromkeys(c.get("show") or []))
            if c.get("focus") is not None:
                focus = list(dict.fromkeys(c["focus"]))
            elif show:
                focus = list(show)
            else:
                focus = list(prev_focus)
            out.append({"on": int(c["on"]), "show": show, "focus": focus,
                        "note": (c.get("note") or "").strip() or None})
            prev_focus = focus
        return out

    if kind == "flow":
        primary = [n["id"] for n in spec["nodes"]]
        node_idx = {nid: i for i, nid in enumerate(primary)}
        edges = _flow_edges(spec)
        # 一条边在两端点都已揭示的那一拍出现：挂到 from/to 中后出场的节点上
        extra_for = {nid: [] for nid in primary}
        for ei, e in enumerate(edges):
            eid = e.get("id") or f"e{ei}"
            anchor = e["to"] if node_idx.get(e["to"], 0) >= node_idx.get(e["from"], 0) else e["from"]
            extra_for.setdefault(anchor, []).append(eid)
        groups = [[nid] + extra_for.get(nid, []) for nid in primary]
        focus_groups = [[nid] for nid in primary]
    elif kind == "layers":
        primary = [_layer_id(x, i, "l") for i, x in enumerate(spec["layers"])]
        groups = [[p] for p in primary]
        focus_groups = groups
    elif kind == "chart":
        primary = [_layer_id(x, i, "i") for i, x in enumerate(spec["items"])]
        groups = [[p] for p in primary]
        focus_groups = groups
    elif kind == "formula":
        groups, focus_groups = [], []
        for i, t in enumerate(spec["terms"]):
            tid = _formula_term_id(t, i)
            txt = t if isinstance(t, str) else t["t"]
            if _is_operator(txt) and groups:
                groups[-1].append(tid)
            else:
                groups.append([tid])
                focus_groups.append([tid])
    else:  # matrix
        primary = [_layer_id(r, i, "r") for i, r in enumerate(spec["rows"])]
        groups = [[p] for p in primary]
        focus_groups = groups

    k = len(groups)
    ons = []
    for i in range(k):
        if beats and i < len(beats):
            ons.append(max(0, min(ns - 1, int(beats[i]["on"]))))
        else:
            ons.append(min(ns - 1, (i * ns) // max(1, k)))
    for i in range(1, len(ons)):
        ons[i] = max(ons[i - 1], ons[i])

    merged = {}
    for i in range(k):
        o = ons[i]
        if o not in merged:
            merged[o] = {"show": [], "focus": []}
        merged[o]["show"] = list(dict.fromkeys(merged[o]["show"] + groups[i]))
        merged[o]["focus"] = list(dict.fromkeys(merged[o]["focus"] + focus_groups[i]))
    out = []
    for o in sorted(merged):
        out.append({"on": o, "show": merged[o]["show"],
                    "focus": merged[o]["focus"], "note": None})
    if out and out[0]["on"] != 0:
        out[0]["on"] = 0
    dedup = []
    for c in out:
        if dedup and dedup[-1]["on"] == c["on"]:
            dedup[-1]["show"] = list(dict.fromkeys(dedup[-1]["show"] + c["show"]))
            dedup[-1]["focus"] = list(dict.fromkeys(dedup[-1]["focus"] + c["focus"]))
        else:
            dedup.append(c)
    return dedup


def _initial_states(ids, cues):
    ever_show = set()
    for c in cues:
        ever_show.update(c["show"])
    c0_show = set(cues[0]["show"]) if cues else set()
    visible = {eid for eid in ids if (eid not in ever_show) or (eid in c0_show)}
    focused = set(cues[0]["focus"]) if cues else set()
    return visible, focused


# ── SVG 基础构件 ───────────────────────────────────────────────────────────
def _txt(x, y, text, fs, fill, anchor="middle", weight=600, extra=""):
    return (f'<text x="{_num(x)}" y="{_num(y)}" font-size="{_fs(fs)}" '
            f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}"{extra}>'
            f'{esc(text)}</text>')


def _arrow_head(x, y, angle_rad, color, size=11):
    ux, uy = math.cos(angle_rad), math.sin(angle_rad)
    nx, ny = -uy, ux
    b1 = (x - ux * size * 1.35 + nx * size * 0.72,
          y - uy * size * 1.35 + ny * size * 0.72)
    b2 = (x - ux * size * 1.35 - nx * size * 0.72,
          y - uy * size * 1.35 - ny * size * 0.72)
    pts = " ".join(f"{_num(px)},{_num(py)}" for px, py in ((x, y), b1, b2))
    return f'<polygon points="{pts}" fill="{color}"/>'


def _rect_border_point(cx, cy, w, h, tx, ty):
    dx, dy = tx - cx, ty - cy
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return cx, cy - h / 2
    sx = (w / 2) / abs(dx) if abs(dx) > 1e-6 else float("inf")
    sy = (h / 2) / abs(dy) if abs(dy) > 1e-6 else float("inf")
    s = min(sx, sy)
    return cx + dx * s, cy + dy * s


class _SceneState:
    """初始可见/聚焦集合与后续 timeline 共用的查表（写进 SVG 初始属性）。"""

    def __init__(self, ids, cues, has_focus, dim_others=False):
        self.ids = list(ids)
        self.visible0, self.focused0 = _initial_states(self.ids, cues)
        self.has_focus = has_focus
        self.dim_others = dim_others

    def group_op(self, eid):
        if eid not in self.visible0:
            return 0.0
        if (self.dim_others and self.has_focus and self.focused0
                and eid not in self.focused0):
            return DIM_OPACITY
        return 1.0

    def halo_op(self, eid):
        return 1.0 if (eid in self.visible0 and eid in self.focused0 and self.has_focus) else 0.0

    def is_late(self, eid):
        return eid not in self.visible0


# ── flow ───────────────────────────────────────────────────────────────────
def _compile_flow(spec, sid, W, H, pal, st):
    nodes = spec["nodes"]
    nids = [n["id"] for n in nodes]
    edges = _flow_edges(spec)
    cycle = bool(spec.get("cycle"))
    pos = {}
    paths = {}      # eid -> (d, ang, ex, ey, lx, ly, dashed, tone)

    if cycle:
        n = len(nodes)
        cx, cy = W * 0.5, H * 0.5
        rx = W * 0.28 if W <= 1200 else W * 0.33
        ry = H * 0.31
        # Ramanujan 椭圆周长近似 → 按弧长预算每格宽度，环上卡片互不碰撞
        circ = math.pi * (3 * (rx + ry) - math.sqrt((3 * rx + ry) * (rx + 3 * ry)))
        nw = min(320, max(200, (circ / n) * 0.78))
        nh = min(124, max(102, H * 0.15))
        ths = {}
        for i, nid in enumerate(nids):
            th = -math.pi / 2 + 2 * math.pi * i / n
            ths[nid] = th
            pos[nid] = (cx + rx * math.cos(th), cy + ry * math.sin(th), nw, nh)
        for ei, e in enumerate(edges):
            eid = e.get("id") or f"e{ei}"
            th0, th1 = ths[e["from"]], ths[e["to"]]
            dth = (th1 - th0) % (2 * math.pi)
            if dth > math.pi:
                dth = dth - 2 * math.pi
            thm = th0 + dth * 0.5
            # 控制点沿外法线外推，曲线绕在卡片外侧形成圆环弧
            bx, by = cx + rx * math.cos(thm), cy + ry * math.sin(thm)
            ctrl = (cx + (bx - cx) * 1.34, cy + (by - cy) * 1.34)
            x0, y0, w0, h0 = pos[e["from"]]
            x2, y2, w2, h2 = pos[e["to"]]
            p0 = _rect_border_point(x0, y0, w0, h0, ctrl[0], ctrl[1])
            p3 = _rect_border_point(x2, y2, w2, h2, ctrl[0], ctrl[1])
            dx, dy = p3[0] - p0[0], p3[1] - p0[1]
            ang = math.atan2(dy, dx) if abs(dx) + abs(dy) > 1e-3 else thm + math.pi / 2
            ex, ey = p3[0] - math.cos(ang) * 8, p3[1] - math.sin(ang) * 8
            d = (f"M {_num(p0[0])} {_num(p0[1])} Q {_num(ctrl[0])} {_num(ctrl[1])} "
                 f"{_num(ex)} {_num(ey)}")
            # 标签落在二次 Bezier 中点略外侧
            mx = 0.25 * p0[0] + 0.5 * ctrl[0] + 0.25 * ex
            my = 0.25 * p0[1] + 0.5 * ctrl[1] + 0.25 * ey
            lx, ly = cx + (mx - cx) * 1.13, cy + (my - cy) * 1.13
            # 曲线终点切线：B'(1) = 2*(P3 - C)
            end_ang = math.atan2(ey - ctrl[1], ex - ctrl[0])
            paths[eid] = (d, end_ang, ex, ey, lx, ly, False, e.get("tone"))
    else:
        indeg = {nid: 0 for nid in nids}
        adj = {nid: [] for nid in nids}
        for e in edges:
            indeg[e["to"]] += 1
            adj[e["from"]].append(e["to"])
        rank = {nid: 0 for nid in nids}
        q = [nid for nid in nids if indeg[nid] == 0]
        head = 0
        while head < len(q):
            u = q[head]
            head += 1
            for v in adj[u]:
                rank[v] = max(rank[v], rank[u] + 1)
                indeg[v] -= 1
                if indeg[v] == 0:
                    q.append(v)
        if len(q) < len(nids):  # 存在环但未标 cycle：退化为声明顺序分层
            rank = {nid: i for i, nid in enumerate(nids)}

        wide = W > 1200
        groups = {}
        for nid in nids:
            groups.setdefault(rank[nid], []).append(nid)
        ranks_sorted = sorted(groups)
        R = len(ranks_sorted)
        pad = 34
        if wide:
            band = (W - 2 * pad) / max(1, R)
            avail_h = H - 2 * pad
            for ri, r in enumerate(ranks_sorted):
                col = groups[r]
                m = len(col)
                nh = max(96, min(172, avail_h / m - 36))
                nw = max(220, min(band * 0.76, 420))
                for j, nid in enumerate(col):
                    pos[nid] = (pad + (ri + 0.5) * band,
                                H * 0.5 + (j - (m - 1) / 2.0) * (avail_h / m), nw, nh)
        else:
            band = (H - 2 * pad) / max(1, R)
            for ri, r in enumerate(ranks_sorted):
                row = groups[r]
                m = len(row)
                nw = min(650, (W - 2 * pad - (m - 1) * 36) / m)
                nh = max(98, min(148, band * 0.64))
                for j, nid in enumerate(row):
                    pos[nid] = (W * 0.5 + (j - (m - 1) / 2.0) * (nw + 36),
                                pad + (ri + 0.5) * band, nw, nh)

        back_i = 0
        for ei, e in enumerate(edges):
            eid = e.get("id") or f"e{ei}"
            u, v = e["from"], e["to"]
            x1, y1, w1, h1 = pos[u]
            x2, y2, w2, h2 = pos[v]
            if rank[v] <= rank[u]:
                # feedback 回边：外侧贝塞尔绕行，虚线表达回流方向
                out_x = min(W - 22, max(x1 + w1 / 2, x2 + w2 / 2) + 58 + back_i * 20)
                back_i += 1
                p0 = (x1 + w1 / 2, y1)
                p3 = (x2 + w2 / 2, y2)
                # 从右边缘出/入更干净：横向偏离时从右侧进出
                if abs(p0[0] - p3[0]) < w1 * 0.4:
                    p0 = (x1 + w1 / 2, y1 - h1 * 0.2)
                    p3 = (x2 + w2 / 2, y2 - h2 * 0.2)
                    d = (f"M {_num(p0[0])} {_num(p0[1])} C {_num(out_x)} {_num(p0[1])}, "
                         f"{_num(out_x)} {_num(p3[1])}, {_num(p3[0])} {_num(p3[1])}")
                else:
                    p0 = _rect_border_point(x1, y1, w1, h1, out_x, y1)
                    p3 = _rect_border_point(x2, y2, w2, h2, out_x, y2)
                    d = (f"M {_num(p0[0])} {_num(p0[1])} C {_num(out_x)} {_num(p0[1])}, "
                         f"{_num(out_x)} {_num(p3[1])}, {_num(p3[0])} {_num(p3[1])}")
                lx, ly = min(W - 86, out_x), (p0[1] + p3[1]) / 2 - 16
                paths[eid] = (d, math.pi, p3[0], p3[1], lx, ly, True, e.get("tone"))
            else:
                p0 = _rect_border_point(x1, y1, w1, h1, x2, y2)
                p3 = _rect_border_point(x2, y2, w2, h2, x1, y1)
                dx, dy = p3[0] - p0[0], p3[1] - p0[1]
                dist = math.hypot(dx, dy) or 1.0
                ex, ey = p3[0] - dx / dist * 8, p3[1] - dy / dist * 8
                sx, sy = p0
                if abs(ex - sx) >= abs(ey - sy) * 0.85:
                    c1 = (sx + (ex - sx) * 0.45, sy)
                    c2 = (ex - (ex - sx) * 0.45, ey)
                else:
                    c1 = (sx, sy + (ey - sy) * 0.45)
                    c2 = (ex, ey - (ey - sy) * 0.45)
                d = (f"M {_num(sx)} {_num(sy)} C {_num(c1[0])} {_num(c1[1])}, "
                     f"{_num(c2[0])} {_num(c2[1])}, {_num(ex)} {_num(ey)}")
                end_ang = math.atan2(ey - c2[1], ex - c2[0])
                lx, ly = (sx + ex) / 2, (sy + ey) / 2 - 22
                paths[eid] = (d, end_ang, ex, ey, lx, ly, False, e.get("tone"))

    # 边组（画在节点下层，线端被卡片遮住的部分自然消失）
    edge_groups = []
    draw_paths = {}
    el_groups = {}
    for ei, e in enumerate(edges):
        eid = e.get("id") or f"e{ei}"
        if eid not in paths:
            continue
        d, ang, ex, ey, lx, ly, dashed, tone = paths[eid]
        tc = _tone_color(tone, pal)[0] if tone else pal["tones"]["cool"]
        gid = f"dg-{sid}-el-{eid}"
        pid = f"dg-{sid}-p-{eid}"
        op = _num(st.group_op(eid))
        extra = ' stroke-dasharray="9 8"' if dashed else ' pathLength="1"'
        if not dashed and st.is_late(eid):
            extra = ' pathLength="1" stroke-dashoffset="1"'
            draw_paths[eid] = pid
        # 非 dashed 且晚揭示：初始 stroke-dashoffset=1 收起，补间到 0
        path_svg = (f'<path id="{pid}" d="{d}" fill="none" stroke="{tc}" '
                    f'stroke-width="3.5" stroke-linecap="round"{extra}/>')
        head_svg = "" if dashed else _arrow_head(ex, ey, ang, tc, 12)
        lbl_svg = ""
        if e.get("label"):
            fs = _fs(28)
            lw = _tw_units(e["label"]) * fs + 30
            lbl_svg = (f'<rect x="{_num(lx - lw / 2)}" y="{_num(ly - 20)}" width="{_num(lw)}" '
                       f'height="40" rx="8" fill="{pal["surf2"]}" stroke="{pal["line"]}" stroke-width="1.2"/>'
                       + _txt(lx, ly + 9, e["label"], fs, pal["ink"], "middle", 600))
        edge_groups.append(f'<g id="{gid}" opacity="{op}">{path_svg}{head_svg}{lbl_svg}</g>')
        el_groups[eid] = gid

    # 节点组
    node_groups = []
    halos = {}
    for nd in nodes:
        nid = nd["id"]
        x, y, w, h = pos[nid]
        tone = nd.get("tone")
        tc, t_ink = _tone_color(tone, pal)
        halo_id = f"dg-{sid}-h-{nid}"
        gid = f"dg-{sid}-el-{nid}"
        x0, y0 = x - w / 2, y - h / 2
        label_lines = _wrap(nd["label"], (w - 48) / _fs(33), 2)
        sub = nd.get("sub")
        fs_lbl, fs_sub = _fs(33), _fs(27)
        txt_y0 = y - (len(label_lines) - 1) * 19 - (10 if sub else -7)
        lbl_svg = "".join(_txt(x, txt_y0 + li * (fs_lbl + 8), ln, fs_lbl, pal["ink"], "middle", 700)
                          for li, ln in enumerate(label_lines))
        sub_svg = ""
        if sub:
            sy = txt_y0 + (len(label_lines) - 1) * (fs_lbl + 8) + fs_sub + 15
            sub_svg = _txt(x, sy, sub, fs_sub, t_ink if tone else pal["dim"], "middle", 500)
        inner = (
            f'<rect id="{halo_id}" x="{_num(x0 - 6)}" y="{_num(y0 - 6)}" width="{_num(w + 12)}" '
            f'height="{_num(h + 12)}" rx="18" fill="{tc}" fill-opacity="0.12" stroke="{tc}" '
            f'stroke-width="2.5" opacity="{_num(st.halo_op(nid))}"/>'
            f'<rect x="{_num(x0)}" y="{_num(y0)}" width="{_num(w)}" height="{_num(h)}" rx="12" '
            f'fill="{mix(pal["surf"], tc, 0.11)}" stroke="{tc}" stroke-opacity="0.30" stroke-width="1.5"/>'
            + lbl_svg + sub_svg)
        node_groups.append(f'<g id="{gid}" opacity="{_num(st.group_op(nid))}">{inner}</g>')
        el_groups[nid] = gid
        halos[nid] = halo_id

    hub = ""
    center = (spec.get("center") or "").strip()
    if cycle:
        if center:
            lines = _wrap(center, 4.4, 2)
            fs = _fs(32)
            r = min(108, max(70, max(_tw_units(l) for l in lines) * fs * 0.52 + 26))
            hub = (f'<circle cx="{_num(W * 0.5)}" cy="{_num(H * 0.5)}" r="{_num(r)}" '
                   f'fill="{pal["surf2"]}" stroke="{pal["accent"]}" stroke-width="2" stroke-opacity="0.5"/>'
                   + "".join(_txt(W * 0.5, H * 0.5 + (li - (len(lines) - 1) / 2.0) * (fs + 6) + 11,
                                  ln, fs, pal["ink"], "middle", 700) for li, ln in enumerate(lines)))
        else:
            hub = (f'<circle cx="{_num(W * 0.5)}" cy="{_num(H * 0.5)}" r="30" fill="none" '
                   f'stroke="{pal["accent"]}" stroke-width="2" stroke-opacity="0.35"/>')

    return "".join(edge_groups) + hub + "".join(node_groups), halos, draw_paths, {}


# ── layers ─────────────────────────────────────────────────────────────────
def _compile_layers(spec, sid, W, H, pal, st):
    items = spec["layers"]
    n = len(items)
    pad_y, gap = 22, 18
    band_h = max(100, min(196, (H - 2 * pad_y - (n - 1) * gap) / n))
    total_h = n * band_h + (n - 1) * gap
    y_start = (H - total_h) / 2.0
    x0 = 28 if W <= 1200 else 110
    w = W - 2 * x0
    out, el_groups, halos = [], {}, {}
    for i, it in enumerate(items):
        lid = _layer_id(it, i, "l")
        tc, t_ink = _tone_color(it.get("tone"), pal)
        y = y_start + i * (band_h + gap)
        halo_id = f"dg-{sid}-h-{lid}"
        gid = f"dg-{sid}-el-{lid}"
        fill_c = mix(pal["surf"], tc, 0.11 + 0.035 * i)
        lbl_fs = _fs(38 if band_h > 120 else 30)
        sub_fs = _fs(28)
        tag_svg, right_reserve = "", 0
        if it.get("tag"):
            tag_fs = _fs(27)
            tw = _tw_units(it["tag"]) * tag_fs + 34
            txr = x0 + w - 24 - tw
            ty = y + (band_h - 44) / 2
            tag_svg = (f'<rect x="{_num(txr)}" y="{_num(ty)}" width="{_num(tw)}" height="44" rx="8" '
                       f'fill="{tc}" fill-opacity="0.14" stroke="{tc}" stroke-opacity="0.45" stroke-width="1.5"/>'
                       + _txt(txr + tw / 2, ty + 32, it["tag"], tag_fs, t_ink, "middle", 600))
            right_reserve = tw + 30
        lx = x0 + 112
        avail_lbl = x0 + w - lx - max(right_reserve, 20) - 16
        parts = [
            f'<rect id="{halo_id}" x="{_num(x0 - 6)}" y="{_num(y - 6)}" width="{_num(w + 12)}" '
            f'height="{_num(band_h + 12)}" rx="18" fill="none" stroke="{tc}" stroke-width="3" '
            f'opacity="{_num(st.halo_op(lid))}"/>',
            f'<rect x="{_num(x0)}" y="{_num(y)}" width="{_num(w)}" height="{_num(band_h)}" rx="12" '
            f'fill="{fill_c}" stroke="{tc}" stroke-opacity="0.28" stroke-width="1.5"/>',
            f'<rect x="{_num(x0)}" y="{_num(y)}" width="6" height="{_num(band_h)}" rx="3" fill="{tc}"/>',
            _txt(x0 + 52, y + band_h * 0.5 + 12, f"{i + 1:02d}", _fs(34), t_ink, "middle", 700),
        ]
        if it.get("sub") and band_h >= 120:
            parts.append(_txt(lx, y + band_h * 0.5 - 2, it["label"], lbl_fs, pal["ink"], "start", 700))
            parts.append(_txt(lx, y + band_h * 0.5 + sub_fs + 12,
                              _wrap(it["sub"], max(4.0, avail_lbl / sub_fs), 1)[0],
                              sub_fs, pal["dim"], "start", 500))
        else:
            lbl_lines = _wrap(it["label"], max(3.0, avail_lbl / lbl_fs), 2)
            y_first = y + band_h * 0.5 + 11 - (len(lbl_lines) - 1) * (lbl_fs + 6) / 2
            for li, ln in enumerate(lbl_lines):
                parts.append(_txt(lx, y_first + li * (lbl_fs + 6), ln, lbl_fs, pal["ink"], "start", 700))
        parts.append(tag_svg)
        out.append(f'<g id="{gid}" opacity="{_num(st.group_op(lid))}">{"".join(parts)}</g>')
        el_groups[lid] = gid
        halos[lid] = halo_id
    return "".join(out), halos, {}, {}


# ── chart ──────────────────────────────────────────────────────────────────
def _compile_chart(spec, sid, W, H, pal, st):
    items = spec["items"]
    style = spec.get("style") or "bar"
    unit = (spec.get("unit") or "").strip()
    vmax = max(float(it["value"]) for it in items) or 1.0
    top_max = float(spec["max"]) if spec.get("max") is not None else _nice_max(vmax)
    hl = spec.get("highlight")
    if isinstance(hl, int) and not isinstance(hl, bool):
        hl_idx = hl
    elif isinstance(hl, str):
        hl_idx = next((i for i, it in enumerate(items) if _layer_id(it, i, "i") == hl), None)
    else:
        hl_idx = None
    if hl_idx is None:
        hl_idx = max(range(len(items)), key=lambda i: float(items[i]["value"]))

    def item_tc(it, i):
        tone = it.get("tone") or ("accent" if i == hl_idx else "cool")
        tc, t_ink = _tone_color(tone, pal)
        if i != hl_idx and not it.get("tone"):
            # 非高亮项退成"同一支色兑进底色"的弱调：一组里只有主角发亮
            return mix(tc, pal["bg"], 0.34), pal["ink"]
        return tc, t_ink

    body, el_groups, halos, bars = [], {}, {}, {}
    line_path_id = None

    if style == "bar":
        n = len(items)
        top, bottom = 40, 52
        row_h = (H - top - bottom) / n
        lbl_w = min(236, W * 0.23)
        track_x0 = lbl_w + 44
        track_x1 = W - 168
        base_y = H - bottom
        grid = []
        for k in range(5):
            gx = track_x0 + (track_x1 - track_x0) * k / 4.0
            grid.append(f'<line x1="{_num(gx)}" y1="{_num(top)}" x2="{_num(gx)}" y2="{_num(base_y)}" '
                        f'stroke="{pal["grid"]}" stroke-width="1.5"/>')
            grid.append(_txt(gx, H - 14, _fmt_val(top_max * k / 4.0), _fs(26), pal["dim"], "middle", 500))
        if unit:
            grid.append(_txt(track_x0, 26, unit, _fs(26), pal["dim"], "start", 600))
        for i, it in enumerate(items):
            iid = _layer_id(it, i, "i")
            tc, t_ink = item_tc(it, i)
            cy = top + (i + 0.5) * row_h
            bh = min(46, row_h * 0.44)
            ratio = min(1.0, float(it["value"]) / top_max)
            bw = max(8.0, (track_x1 - track_x0) * ratio)
            disp = it.get("display") or _fmt_val(it["value"])
            gid = f"dg-{sid}-el-{iid}"
            bar_id = f"dg-{sid}-bar-{iid}"
            label = _wrap(it["label"], (lbl_w - 14) / _fs(30), 1)[0]
            body.append(_txt(lbl_w, cy + 11, label, _fs(30), pal["ink"], "end", 600))
            inner = (
                f'<rect id="{bar_id}" x="{_num(track_x0)}" y="{_num(cy - bh / 2)}" width="{_num(bw)}" '
                f'height="{_num(bh)}" rx="4" fill="{tc}"/>'
                + _txt(track_x0 + bw + 18, cy + 11, disp, _fs(32), t_ink, "start", 700))
            body.append(f'<g id="{gid}" opacity="{_num(st.group_op(iid))}">{inner}</g>')
            el_groups[iid] = gid
            bars[iid] = ("bar", bar_id, _num(bw), _num(bh), _num(track_x0), _num(cy - bh / 2))
        return "".join(grid) + "".join(body), halos, {}, bars

    # col 与 line 共用绘图框
    pad_x = 88
    plot_top = 104
    base_y = H - 104
    plot_h = base_y - plot_top
    plot_w = W - 2 * pad_x
    n = len(items)
    grid = []
    for k in range(5):
        gy = base_y - plot_h * k / 4.0
        grid.append(f'<line x1="{_num(pad_x - 16)}" y1="{_num(gy)}" x2="{_num(W - pad_x + 12)}" '
                    f'y2="{_num(gy)}" stroke="{pal["grid"]}" stroke-width="1.5"/>')
        grid.append(_txt(pad_x - 28, gy + 9, _fmt_val(top_max * k / 4.0), _fs(26), pal["dim"], "end", 500))
    if unit:
        grid.append(_txt(20, 36, unit, _fs(26), pal["dim"], "start", 600))
    base_line = (f'<line x1="{_num(pad_x - 16)}" y1="{_num(base_y)}" x2="{_num(W - pad_x + 16)}" '
                 f'y2="{_num(base_y)}" stroke="{pal["line"]}" stroke-width="2.5"/>')
    slot = plot_w / n

    if style == "col":
        for i, it in enumerate(items):
            iid = _layer_id(it, i, "i")
            tc, t_ink = item_tc(it, i)
            cx = pad_x + (i + 0.5) * slot
            bw = min(slot * 0.46, 104)
            ratio = min(1.0, float(it["value"]) / top_max)
            bh = max(6.0, plot_h * ratio)
            bx, by = cx - bw / 2, base_y - bh
            disp = it.get("display") or _fmt_val(it["value"])
            lbl_lines = _wrap(it["label"], (slot - 12) / _fs(28), 2)
            lbl_svg = "".join(_txt(cx, base_y + 42 + li * 34, ln, _fs(28), pal["ink"], "middle", 600)
                              for li, ln in enumerate(lbl_lines))
            body.append(lbl_svg)
            gid = f"dg-{sid}-el-{iid}"
            bar_id = f"dg-{sid}-bar-{iid}"
            inner = (f'<rect id="{bar_id}" x="{_num(bx)}" y="{_num(by)}" width="{_num(bw)}" '
                     f'height="{_num(bh)}" rx="5" fill="{tc}"/>'
                     + _txt(cx, by - 18, disp, _fs(32), t_ink, "middle", 700))
            body.append(f'<g id="{gid}" opacity="{_num(st.group_op(iid))}">{inner}</g>')
            el_groups[iid] = gid
            bars[iid] = ("col", bar_id, _num(bw), _num(bh), _num(bx), _num(by), _num(base_y))
        return "".join(grid) + base_line + "".join(body), halos, {}, bars

    # style == "line"：折线整体在首拍画出，各数据点与数值逐拍点亮
    pts = []
    for i, it in enumerate(items):
        px = pad_x + (plot_w * (i / (n - 1)) if n > 1 else plot_w * 0.5)
        py = base_y - plot_h * min(1.0, float(it["value"]) / top_max)
        pts.append((px, py))
    line_path_id = f"dg-{sid}-line"
    d = f"M {_num(pts[0][0])} {_num(pts[0][1])}"
    for i in range(n - 1):
        p0, p1, p2, p3 = pts[max(0, i - 1)], pts[i], pts[i + 1], pts[min(n - 1, i + 2)]
        c1x, c1y = p1[0] + (p2[0] - p0[0]) / 6.0, p1[1] + (p2[1] - p0[1]) / 6.0
        c2x, c2y = p2[0] - (p3[0] - p1[0]) / 6.0, p2[1] - (p3[1] - p1[1]) / 6.0
        # 折线控制点纵向夹在绘图框内：避免 Catmull-Rom 在尖峰处 overshoot 穿出零轴
        c1y = max(plot_top, min(base_y, c1y))
        c2y = max(plot_top, min(base_y, c2y))
        d += f" C {_num(c1x)} {_num(c1y)}, {_num(c2x)} {_num(c2y)}, {_num(p2[0])} {_num(p2[1])}"
    line_svg = (f'<path id="{line_path_id}" d="{d}" fill="none" stroke="{pal["accent"]}" '
                f'stroke-width="5" stroke-linecap="round" pathLength="1" stroke-dasharray="1" '
                f'stroke-dashoffset="1"/>')
    for i, it in enumerate(items):
        iid = _layer_id(it, i, "i")
        tc, t_ink = item_tc(it, i)
        px, py = pts[i]
        disp = it.get("display") or _fmt_val(it["value"])
        lbl_lines = _wrap(it["label"], max(2.5, (plot_w / n) / _fs(28)), 2)
        lbl_svg = "".join(_txt(px, base_y + 42 + li * 34, ln, _fs(28), pal["ink"], "middle", 600)
                          for li, ln in enumerate(lbl_lines))
        body.append(lbl_svg)
        gid = f"dg-{sid}-el-{iid}"
        inner = (f'<circle cx="{_num(px)}" cy="{_num(py)}" r="18" fill="{tc}" fill-opacity="0.18"/>'
                 f'<circle cx="{_num(px)}" cy="{_num(py)}" r="9" fill="{tc}" stroke="{pal["bg"]}" stroke-width="3"/>'
                 + _txt(px, py - 28, disp, _fs(32), t_ink, "middle", 700))
        body.append(f'<g id="{gid}" opacity="{_num(st.group_op(iid))}">{inner}</g>')
        el_groups[iid] = gid
    return "".join(grid) + base_line + line_svg + "".join(body), halos, {}, bars, line_path_id


def _compile_chart_entry(spec, sid, W, H, pal, st):
    res = _compile_chart(spec, sid, W, H, pal, st)
    if len(res) == 5:
        svg, halos, draw, bars, line_id = res
        # 折线首拍画出（无论首拍可见点有哪些，折线本身在第一拍开始绘出）
        draw[line_id] = line_id
        return svg, halos, draw, bars
    return res


# ── formula ────────────────────────────────────────────────────────────────
def _compile_formula(spec, sid, W, H, pal, st):
    terms = spec["terms"]
    norm = []
    for i, t in enumerate(terms):
        if isinstance(t, str):
            norm.append({"id": f"t{i}", "t": t.strip(), "note": None, "tone": None})
        else:
            norm.append({"id": _formula_term_id(t, i), "t": t["t"].strip(),
                         "note": (t.get("note") or "").strip() or None,
                         "tone": t.get("tone")})
    notes = [t for t in norm if t["note"] and not _is_operator(t["t"])]
    eq_y = H * (0.215 if H > 700 else 0.25) if notes else H * 0.46
    avail_w = W - 120
    fs = _fs(136 if W > 1200 else 120)
    while fs >= 44:
        widths = []
        for t in norm:
            op = _is_operator(t["t"])
            fs_t = _fs(fs * 0.74) if op else fs
            t["_fs"], t["_op"] = fs_t, op
            widths.append(max(_tw_units(t["t"]) * fs_t * 1.08, fs_t * 0.8))
        if sum(widths) + fs * 0.26 * (len(norm) - 1) <= avail_w:
            break
        fs -= 4
    gap = fs * 0.26
    total_w = sum(widths) + gap * (len(norm) - 1)
    x_cur = (W - total_w) / 2.0

    token_svgs, card_parts = [], {}
    ids = []
    for i, t in enumerate(norm):
        w = widths[i]
        cx = x_cur + w / 2.0
        x_cur += w + gap
        col = pal["dim"] if t["_op"] else _tone_color(t["tone"], pal)[1]
        tc = _tone_color(t["tone"], pal)[0] if t["tone"] else pal["accent"]
        under = ""
        if not t["_op"]:
            uw = min(w, _tw_units(t["t"]) * t["_fs"] + 12)
            under = (f'<rect x="{_num(cx - uw / 2)}" y="{_num(eq_y + t["_fs"] * 0.26)}" '
                     f'width="{_num(uw)}" height="6" rx="3" fill="{tc}" fill-opacity="0.78"/>')
        token_svgs.append((t["id"], _txt(cx, eq_y, t["t"], t["_fs"], col, "middle", 700) + under))
        ids.append(t["id"])

    if notes:
        ncols = min(3, len(notes))
        nrows = math.ceil(len(notes) / ncols)
        area_top = eq_y + max(88.0, H * 0.112)
        area_h = H - area_top - 22
        cgap = 22
        cw = min(300.0, (W - 72 - (ncols - 1) * cgap) / ncols)
        total_w_cards = ncols * cw + (ncols - 1) * cgap
        grid_x0 = (W - total_w_cards) / 2.0
        ch = min(218.0, (area_h - (nrows - 1) * cgap) / nrows)
        grid_y0 = area_top + (area_h - (nrows * ch + (nrows - 1) * cgap)) / 2.0
        note_fs, sym_fs = _fs(30), _fs(46)
        for k, t in enumerate(notes):
            r, c = divmod(k, ncols)
            cx0 = grid_x0 + c * (cw + cgap)
            cy0 = grid_y0 + r * (ch + cgap)
            tc, t_ink = _tone_color(t["tone"], pal)
            nlines = _wrap(t["note"], max(3.0, (cw - 56) / note_fs), 2)
            y_note = cy0 + ch * 0.63
            card_parts[t["id"]] = (
                f'<rect x="{_num(cx0)}" y="{_num(cy0)}" width="{_num(cw)}" height="{_num(ch)}" rx="14" '
                f'fill="{pal["surf"]}" stroke="{tc}" stroke-opacity="0.34" stroke-width="1.5"/>'
                f'<rect x="{_num(cx0)}" y="{_num(cy0 + 14)}" width="5" height="{_num(ch - 28)}" rx="2.5" '
                f'fill="{tc}" fill-opacity="0.9"/>'
                + _txt(cx0 + 32, cy0 + 66, t["t"], sym_fs, t_ink, "start", 700)
                + "".join(_txt(cx0 + 32, y_note + li * (note_fs + 8), ln, note_fs, pal["ink"], "start", 500)
                          for li, ln in enumerate(nlines)))

    group_html, el_groups = [], {}
    for tid, tok_svg in token_svgs:
        gid = f"dg-{sid}-el-{tid}"
        group_html.append(f'<g id="{gid}" opacity="{_num(st.group_op(tid))}">{tok_svg}{card_parts.get(tid, "")}</g>')
        el_groups[tid] = gid
    return "".join(group_html), {}, {}, {}


# ── matrix ─────────────────────────────────────────────────────────────────
def _compile_matrix(spec, sid, W, H, pal, st):
    cols, rows = spec["cols"], spec["rows"]
    ncols, nrows = len(cols), len(rows)
    x0 = 24
    total_w = W - 2 * x0
    label_w = min(200, total_w * 0.22)
    col_w = (total_w - label_w) / ncols
    head_h = 88
    head_gap = 10
    row_h = max(96.0, min(164.0, (H - 48 - head_h - head_gap) / nrows))
    grid_h = head_h + head_gap + nrows * row_h
    y0 = max(16, (H - grid_h) / 2.0)
    head_base = y0 + head_h * 0.60
    rule_y = y0 + head_h

    ids, el_groups, halos = [], {}, {}
    body = [_txt(x0 + 4, head_base - 2, "维度", _fs(26), pal["dim"], "start", 600),
            f'<line x1="{_num(x0)}" y1="{_num(rule_y)}" x2="{_num(W - x0)}" y2="{_num(rule_y)}" '
            f'stroke="{pal["line"]}" stroke-width="1.5"/>',
            f'<line x1="{_num(x0)}" y1="{_num(rule_y)}" x2="{_num(x0 + 64)}" y2="{_num(rule_y)}" '
            f'stroke="{pal["accent"]}" stroke-width="4"/>']

    for i, r in enumerate(rows):
        rid = _layer_id(r, i, "r")
        ids.append(rid)
        ry = rule_y + head_gap + i * row_h
        gid = f"dg-{sid}-el-{rid}"
        parts = [
            f'<line x1="{_num(x0)}" y1="{_num(ry)}" x2="{_num(W - x0)}" y2="{_num(ry)}" '
            f'stroke="{pal["line"]}" stroke-width="1.5"/>',
            _txt(x0 + 4, ry + row_h * 0.5 + 10, r["label"], _fs(29), pal["dim"], "start", 700),
        ]
        for j in range(ncols):
            cx = x0 + label_w + j * col_w
            vlines = _wrap(r["values"][j], max(3.0, (col_w - 40) / _fs(31)), 2)
            y_first = ry + row_h * 0.5 + 11 - (len(vlines) - 1) * 20
            for li, ln in enumerate(vlines):
                parts.append(_txt(cx + 20, y_first + li * 40, ln, _fs(31), pal["ink"], "start", 600))
        body.append(f'<g id="{gid}" opacity="{_num(st.group_op(rid))}">{"".join(parts)}</g>')
        el_groups[rid] = gid

    for j, c in enumerate(cols):
        cid = f"c{j}"
        ids.append(cid)
        cx = x0 + label_w + j * col_w
        gid = f"dg-{sid}-el-{cid}"
        halo_id = f"dg-{sid}-h-{cid}"
        inner = (
            f'<rect x="{_num(cx + 2)}" y="{_num(y0)}" width="{_num(col_w - 4)}" height="{_num(head_h - 14)}" '
            f'rx="12" fill="{pal["surf"]}" fill-opacity="0.55"/>'
            f'<rect id="{halo_id}" x="{_num(cx + 2)}" y="{_num(y0 - 4)}" width="{_num(col_w - 4)}" '
            f'height="{_num(head_h - 8)}" rx="14" fill="none" stroke="{pal["accent"]}" stroke-width="3" '
            f'opacity="{_num(st.halo_op(cid))}"/>'
            + _txt(cx + 20, head_base, c, _fs(34), pal["ink"], "start", 700))
        body.append(f'<g id="{gid}" opacity="{_num(st.group_op(cid))}">{inner}</g>')
        el_groups[cid] = gid
        halos[cid] = halo_id

    # ids 顺序与 diagram_element_ids 对齐（列在前或行在前不影响寻址，统一用契约顺序）
    return "".join(body), halos, {}, {}


# ── 对外装配 ───────────────────────────────────────────────────────────────
_COMPILERS = {
    "flow": _compile_flow,
    "layers": _compile_layers,
    "chart": _compile_chart_entry,
    "formula": _compile_formula,
    "matrix": _compile_matrix,
}


def diagram_col_html(seg, title_size, kicker_row, chapter_html, verse_html, ac, bgs,
                     aspect, theme_colors):
    """产出 diagram 页整列 HTML，返回 (html, meta)。

    meta 供 `html_renderer._diagram_lines` 生成 GSAP 补间：
      cues / ids / el_groups / halos / draw_paths / bars / has_focus / note_cues
    """
    sid = seg["id"]
    spec = seg["diagram"]
    n_sents = len(seg.get("sentences") or [])
    cues = normalize_cues(spec, n_sents, seg.get("beats") or [])
    ids = list(diagram_element_ids(spec))

    # viewBox 与 .diagram-stage 实测盒对齐（竖屏高取「带注释条」档 888、横屏取 580，
    # 均不高于两档实际舞台高度）：宽向恒为 1:1，min(1, H_stage/H_vb) 也恒为 1，
    # SVG 内字号即画布真实像素字号，28px 下限不被 meet 缩放打折。
    W, H = (936, 888) if aspect == "vertical" else (1728, 580)
    pal = diagram_palette(ac, bgs, theme_colors)
    kind = spec["kind"]
    has_focus = any(bool(c["focus"]) for c in cues)
    # 自动编排只做「逐拍累加揭示 + 当前节点聚光环」，不把已经讲过的节点压灰；
    # 只有作者显式写 cues 时才启用 dim_others 聚光模式。
    dim_others = bool(spec.get("cues"))
    st = _SceneState(ids, cues, has_focus, dim_others)
    body_svg, halos, draw_paths, bars = _COMPILERS[kind](spec, sid, W, H, pal, st)

    svg_html = (
        f'<svg class="dg-svg" viewBox="0 0 {W} {H}" width="100%" height="100%" '
        f'preserveAspectRatio="xMidYMid meet" role="img" aria-label="{esc(seg["title"])}">'
        f'{body_svg}</svg>')

    note_cues = [(k, c["note"]) for k, c in enumerate(cues) if c.get("note")]
    notes_html = ""
    if note_cues:
        items = []
        for k, text in note_cues:
            # 只有第 0 拍就挂出的注释从段首可见；第 2 句才出现的注释若提前
            # 常亮，观众会读到旁白还没讲到的那句话。
            op = 1 if k == 0 else 0
            items.append(
                f'<div class="dg-note" id="dg-note-{sid}-{k}" style="opacity:{op}" '
                f'data-layout-allow-overlap data-layout-allow-occlusion>'
                f'<span class="dg-note-dot"></span><span class="dg-note-text">{esc(text)}</span></div>')
        notes_html = f'<div class="dg-notes" data-layout-allow-overflow>{"".join(items)}</div>'

    eyebrow_row = (f'<div class="comp-eyebrow-row">{kicker_row}{chapter_html}</div>'
                   if (chapter_html or kicker_row) else "")
    html = (
        f'<div class="agenda-col diagram-col">'
        f'{eyebrow_row}'
        f'<div class="title-reveal" id="rev-title-{sid}">'
        f'<div class="seg-title diagram-title" id="title-{sid}" style="font-size:{title_size}">'
        f'{esc(seg["title"])}</div></div>'
        f'<div class="diagram-stage" id="dgs-{sid}" data-layout-allow-overflow>{svg_html}</div>'
        f'{notes_html}'
        f'{verse_html}'
        f'</div>')
    meta = {
        "kind": kind, "cues": cues, "ids": ids,
        "el_groups": {eid: f"dg-{sid}-el-{eid}" for eid in ids},
        "halos": halos, "draw_paths": draw_paths, "bars": bars,
        "has_focus": has_focus, "dim_others": dim_others, "note_cues": note_cues,
        "op0": {eid: st.group_op(eid) for eid in ids},
        "hop0": {eid: st.halo_op(eid) for eid in halos},
        "vis0": sorted(st.visible0),
    }
    return html, meta
