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
GHOST_NODE_OP = 0.40      # flow 节点卡未轮到时保留的结构轮廓不透明度（随句点亮到 1.0）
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


def _axis_ticks(vmax, target=4):
    """坐标轴刻度：返回 (顶值, 步长, 刻度数)。

    旧版把顶值四等分（48 → 0/12/24/36/48 之外的 50 → 0/12.5/25/37.5/50），
    刻度的"整数感"是读图的地基：一半的刻度是小数，读者得在心里换算才能
    比较两根柱子。这里先选一个 1/2/2.5/5×10^k 的整步长，再让顶值等于
    步长 × 整数格——刻度永远是 0、20、40、60 这种能口算的数。
    """
    if vmax <= 0:
        return 1.0, 0.25, 4
    raw = vmax / float(target)
    mag = 10.0 ** math.floor(math.log10(raw))
    step = 10.0 * mag
    for m in (1.0, 2.0, 2.5, 5.0, 10.0):
        if m * mag >= raw - 1e-9:
            step = m * mag
            break
    n = max(1, int(math.ceil(vmax / step - 1e-9)))
    return step * n, step, n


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
    """归一化 cue 列表 [{on, show, focus, note}]：on 非降（自动编排允许同句多拍）。

    - 显式 `cues`：按 on 排序；focus 缺省取 show（show 也缺省则继承上一拍 focus）。
    - 省略 `cues`：主元素按句序自动编排（有 `beats` 用其 `on`），**同句不合并**——
      合并会让 4 个步骤挤进同一句时塌成段首一拍全亮、随后整句无任何视觉推进。
      同句多拍由渲染层按标签被念到的词时间（或句内比例）铺开。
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

    order = sorted(range(k), key=lambda i: ons[i])   # stable：同句保持原分组次序
    out = [{"on": ons[i], "show": list(groups[i]),
            "focus": list(focus_groups[i]), "note": None} for i in order]
    if out and out[0]["on"] != 0:
        out[0]["on"] = 0
    return out


def _initial_states(ids, cues):
    ever_show = set()
    for c in cues:
        ever_show.update(c["show"])
    c0_show = set(cues[0]["show"]) if cues else set()
    visible = {eid for eid in ids if (eid not in ever_show) or (eid in c0_show)}
    focused = set(cues[0]["focus"]) if cues else set()
    return visible, focused


# ── SVG 基础构件 ───────────────────────────────────────────────────────────
def _txt(x, y, text, fs, fill, anchor="middle", weight=600, extra="", cls=""):
    """一段 SVG 文字。cls 走样式表里的字族类（`.dg-lbl` 衬线主标 / `.dg-mono` 等宽小字）——
    不在这里写 font-family：家族名必须由 `:root` 令牌与 @font-face 兜住，
    字面写进 SVG 属性就成了第二份字体栈。"""
    c = f' class="{cls}"' if cls else ""
    return (f'<text x="{_num(x)}" y="{_num(y)}" font-size="{_fs(fs)}" '
            f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}"{c}{extra}>'
            f'{esc(text)}</text>')


def _arrow_head(x, y, angle_rad, color, size=11):
    """窄楔形箭头：长 1.55×、半宽 0.5×，比旧版（1.35×/0.72×）瘦一档——
    印刷图的箭头是"指向"，不是"箭头图标"，面积大了就会抢走文字的重量。"""
    ux, uy = math.cos(angle_rad), math.sin(angle_rad)
    nx, ny = -uy, ux
    b1 = (x - ux * size * 1.55 + nx * size * 0.50,
          y - uy * size * 1.55 + ny * size * 0.50)
    b2 = (x - ux * size * 1.55 - nx * size * 0.50,
          y - uy * size * 1.55 - ny * size * 0.50)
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

    def __init__(self, ids, cues, has_focus, dim_others=False, ghost_ids=None):
        self.ids = list(ids)
        self.visible0, self.focused0 = _initial_states(self.ids, cues)
        self.has_focus = has_focus
        self.dim_others = dim_others
        self.ghost_ids = set(ghost_ids or ())

    def group_op(self, eid):
        if eid not in self.visible0:
            # flow 节点卡未轮到时保留幽灵轮廓：链路结构从首帧完整可读，
            # 旁白念到该节点再提亮到 1.0，避免中前段版面留下大块隐形洞。
            return GHOST_NODE_OP if eid in self.ghost_ids else 0.0
        if (self.dim_others and self.has_focus and self.focused0
                and eid not in self.focused0):
            return DIM_OPACITY
        return 1.0

    def halo_op(self, eid):
        return 1.0 if (eid in self.visible0 and eid in self.focused0 and self.has_focus) else 0.0

    def is_late(self, eid):
        return eid not in self.visible0


# ── flow ───────────────────────────────────────────────────────────────────
# 现代功能节点卡：统一的圆角卡片（实体底色 + 细描边 + 顶部内缩 accent 短杠），
# 主标居中黑体、副标 tone 色；连线**连到卡片边界**而不是文字宽度的估算值——
# 旧"去卡片化"只剩一根规线加漂浮文字，箭头停在文字边缘外，读成半成品线框。
# 卡片底色直接取 pal["surf"]/["surf2"]（diagram_palette 已保证 ink 对比度 ≥4.8）。
_FLOW_RULE_H = 4.0        # 卡片内顶部 accent 短杠厚度
_FLOW_RULE_GAP = 14.0     # 短杠底到主标字顶
_FLOW_LBL_FS = 34.0       # 主标字号
_FLOW_SUB_FS = 28.0       # 副标字号
_FLOW_PAD_X = 26.0        # 文本左右内边距（决定节点盒宽）
_FLOW_PAD_B = 22.0        # 末行字底到卡片底边的余量
_FLOW_PAD_T = 20.0        # 卡片顶边到短杠的余量
_FLOW_RADIUS = 20         # 卡片圆角（测试按 class="dg-node-card" 与 rx 定位）


def _flow_node_box(nd, max_w):
    """算一个 flow 节点卡的文本折行与盒尺寸（完整卡片外盒，含圆角内边距）。"""
    lbl_fs = _fs(_FLOW_LBL_FS)
    sub_fs = _fs(_FLOW_SUB_FS)
    lines = _wrap(nd["label"], max(2.0, (max_w - 2 * _FLOW_PAD_X) / lbl_fs), 2)
    tw = max(_tw_units(ln) for ln in lines) * lbl_fs
    sub = nd.get("sub")
    sw = _tw_units(sub) * sub_fs if sub else 0.0
    w = min(max_w, max(tw, sw) + 2 * _FLOW_PAD_X)
    lh = lbl_fs * 1.24
    h = (_FLOW_PAD_T + _FLOW_RULE_H + _FLOW_RULE_GAP + len(lines) * lh
         + ((sub_fs * 1.34 + 6.0) if sub else 0.0) + _FLOW_PAD_B)
    return lines, sub, w, h, lbl_fs, sub_fs


def _flow_node_svg(nd, sid, x, y, w, h, lines, sub, lbl_fs, sub_fs, pal, st,
                   align="middle"):
    """一个节点卡的 SVG：圆角底卡 + 顶部 accent 短杠 + 居中主标 + 副标。"""
    nid = nd["id"]
    tc, t_ink = _tone_color(nd.get("tone"), pal)
    halo_id = f"dg-{sid}-h-{nid}"
    x0, y0 = x - w / 2, y - h / 2
    card = (f'<rect x="{_num(x0)}" y="{_num(y0)}" width="{_num(w)}" '
            f'height="{_num(h)}" rx="{_FLOW_RADIUS}" class="dg-node-card" '
            f'fill="{pal["surf"]}" stroke="{tc}" stroke-opacity="0.42" stroke-width="1.8"/>')
    rule = (f'<rect x="{_num(x0 + 22)}" y="{_num(y0 + _FLOW_PAD_T - 6)}" '
            f'width="{_num(max(24.0, w - 44))}" height="{_num(_FLOW_RULE_H)}" '
            f'rx="2" fill="{tc}"/>')
    lh = lbl_fs * 1.24
    first_y = y0 + _FLOW_PAD_T + _FLOW_RULE_H + _FLOW_RULE_GAP + lbl_fs * 0.86
    tx = x if align == "middle" else x0
    lbl_svg = "".join(
        _txt(tx, first_y + li * lh, ln, lbl_fs, pal["ink"], align, 700, cls="dg-lbl")
        for li, ln in enumerate(lines))
    sub_svg = ""
    if sub:
        sy = first_y + (len(lines) - 1) * lh + sub_fs * 1.3 + 4
        sub_svg = _txt(tx, sy, sub, sub_fs, t_ink if nd.get("tone") else pal["dim"],
                       align, 600, cls="dg-mono")
    halo = (f'<rect id="{halo_id}" x="{_num(x0 - 10)}" y="{_num(y0 - 10)}" '
            f'width="{_num(w + 20)}" height="{_num(h + 20)}" rx="{_FLOW_RADIUS + 6}" '
            f'fill="{tc}" fill-opacity="0.12" stroke="{tc}" stroke-opacity="0.65" '
            f'stroke-width="2" opacity="{_num(st.halo_op(nid))}"/>')
    inner = halo + card + rule + lbl_svg + sub_svg
    gid = f"dg-{sid}-el-{nid}"
    return f'<g id="{gid}" opacity="{_num(st.group_op(nid))}">{inner}</g>', gid, halo_id


def _compile_flow(spec, sid, W, H, pal, st):
    nodes = spec["nodes"]
    nids = [n["id"] for n in nodes]
    edges = _flow_edges(spec)
    cycle = bool(spec.get("cycle"))
    pos = {}        # nid -> (cx, cy, w, h)
    boxes = {}      # nid -> (lines, sub, w, h, lbl_fs, sub_fs)
    paths = {}      # eid -> (d, ang, ex, ey, lx, ly, dashed, tone)

    if cycle:
        n = len(nodes)
        cx, cy = W * 0.5, H * 0.5
        # 先算 hub：中心文字决定圆半径，圆半径再决定环的长短轴——否则中心圆
        # 会压到左右两个节点上（旧版固定 rx/ry，四节点时正中一撞）。
        center = (spec.get("center") or "").strip()
        hub_r = 0.0
        hub_lines, hub_fs = [], _fs(32)
        if center:
            hub_lines = _wrap(center, 4.4, 2)
            hub_r = min(104.0, max(66.0, max(_tw_units(l) for l in hub_lines) * hub_fs * 0.52 + 26))
        nw_cyc = min(210.0, W * 0.24)
        for nd in nodes:
            b = _flow_node_box(nd, nw_cyc)
            boxes[nd["id"]] = (b[0], b[1], max(b[2], nw_cyc), b[3], b[4], b[5])
        wmax = max(b[2] for b in boxes.values())
        hmax = max(b[3] for b in boxes.values())
        # 长轴给"半盒 + hub + 间距"三件套让位，并封在画幅内
        rx = min(W * 0.5 - wmax / 2 - 12, max(W * 0.26, wmax / 2 + hub_r + 40))
        ry = min(H * 0.5 - hmax / 2 - 12, max(H * 0.29, hmax / 2 + hub_r + 34))
        ths = {}
        for i, nd in enumerate(nodes):
            nid = nd["id"]
            th = -math.pi / 2 + 2 * math.pi * i / n
            ths[nid] = th
            _l, _s, nw, nh, _a, _b = boxes[nid]
            pos[nid] = (cx + rx * math.cos(th), cy + ry * math.sin(th), nw, nh)
        # 连线端点收到节点卡外边界：有实体卡片后，箭头落在卡片边缘上才是
        # 完整链路；停在文字边缘会在卡片内部留下一段悬空线。
        anchor_w = {}
        for nd in nodes:
            anchor_w[nd["id"]] = boxes[nd["id"]][2]
        for ei, e in enumerate(edges):
            eid = e.get("id") or f"e{ei}"
            th0, th1 = ths[e["from"]], ths[e["to"]]
            dth = (th1 - th0) % (2 * math.pi)
            if dth > math.pi:
                dth = dth - 2 * math.pi
            thm = th0 + dth * 0.5
            # 控制点沿外法线外推，曲线绕在节点外侧形成圆环弧
            bx, by = cx + rx * math.cos(thm), cy + ry * math.sin(thm)
            ctrl = (cx + (bx - cx) * 1.30, cy + (by - cy) * 1.30)
            x0, y0, _w0, h0 = pos[e["from"]]
            x2, y2, _w2, h2 = pos[e["to"]]
            p0 = _rect_border_point(x0, y0, anchor_w[e["from"]], h0, ctrl[0], ctrl[1])
            p3 = _rect_border_point(x2, y2, anchor_w[e["to"]], h2, ctrl[0], ctrl[1])
            dx, dy = p3[0] - p0[0], p3[1] - p0[1]
            ang = math.atan2(dy, dx) if abs(dx) + abs(dy) > 1e-3 else thm + math.pi / 2
            ex, ey = p3[0] - math.cos(ang) * 6, p3[1] - math.sin(ang) * 6
            d = (f"M {_num(p0[0])} {_num(p0[1])} Q {_num(ctrl[0])} {_num(ctrl[1])} "
                 f"{_num(ex)} {_num(ey)}")
            mx = 0.25 * p0[0] + 0.5 * ctrl[0] + 0.25 * ex
            my = 0.25 * p0[1] + 0.5 * ctrl[1] + 0.25 * ey
            lx, ly = cx + (mx - cx) * 1.14, cy + (my - cy) * 1.14
            end_ang = math.atan2(ey - ctrl[1], ex - ctrl[0])
            paths[eid] = (d, end_ang, ex, ey, lx, ly, False, e.get("tone"), "middle")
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
        pad = 30
        by_id = {n["id"]: n for n in nodes}
        # 每一层的节点同宽：一排"栏头"等宽等距，规线连起来就是一条栏线，
        # 版面才像一张排过的表；宽度不一致时每根规线长短参差，读成散落的标签。
        for r in ranks_sorted:
            col = groups[r]
            m = len(col)
            if wide:
                band = (W - 2 * pad) / max(1, R)
                nw = min(300.0, band * 0.62)
            elif m == 1:
                # 竖屏单层单节点：卡宽放到画幅 ~73%，不再挤成 45% 宽的细柱
                nw = min(680.0, W - 2 * pad - 96)
            else:
                nw = min(420.0, (W - 2 * pad - (m - 1) * 40) / m)
            for nid in col:
                b = _flow_node_box(by_id[nid], nw)
                boxes[nid] = (b[0], b[1], nw, b[3], b[4], b[5])

        if wide:
            avail_h = H - 2 * pad
            for ri, r in enumerate(ranks_sorted):
                col = groups[r]
                m = len(col)
                band = (W - 2 * pad) / max(1, R)
                for j, nid in enumerate(col):
                    _l, _s, nw, nh, _a, _b = boxes[nid]
                    cy = H * 0.5 + (j - (m - 1) / 2.0) * (avail_h / m)
                    pos[nid] = (pad + (ri + 0.5) * band, cy, nw, nh)
        else:
            row_h = [max(boxes[nid][3] for nid in groups[r]) for r in ranks_sorted]
            total_h = sum(row_h)
            free = H - 2 * pad - total_h
            gap = free / (R - 1) if R > 1 else 0.0
            gap = max(58.0, min(gap, 104.0))
            stack_h = total_h + gap * (R - 1)
            y_cur = (H - stack_h) / 2.0
            for ri, r in enumerate(ranks_sorted):
                col = groups[r]
                m = len(col)
                cy = y_cur + row_h[ri] / 2.0
                nw = boxes[col[0]][2]
                row_w = m * nw + (m - 1) * 40
                cursor = W * 0.5 - row_w / 2.0
                for j, nid in enumerate(col):
                    _l, _s, _a_w, nh, _a, _b = boxes[nid]
                    pos[nid] = (cursor + nw / 2.0, cy, nw, nh)
                    cursor += nw + 40
                y_cur += row_h[ri] + gap

        anchor_w = {}
        for nd in nodes:
            anchor_w[nd["id"]] = boxes[nd["id"]][2]
        back_i = 0
        for ei, e in enumerate(edges):
            eid = e.get("id") or f"e{ei}"
            u, v = e["from"], e["to"]
            x1, y1, w1, h1 = pos[u]
            x2, y2, w2, h2 = pos[v]
            aw1, aw2 = anchor_w[u], anchor_w[v]
            if rank[v] <= rank[u] and wide:
                # 横屏（层级从左往右）的回边从整行下方绕回去：横排时"右侧外绕"
                # 会横穿中间所有节点，读者会把它读成节点之间的连线。
                back_i += 1
                yb = min(H - 26, max(y1 + h1 / 2, y2 + h2 / 2) + 54 + back_i * 16)
                p0 = (x1, y1 + h1 / 2)
                p3 = (x2, y2 + h2 / 2)
                d = (f"M {_num(p0[0])} {_num(p0[1])} C {_num(p0[0])} {_num(yb)}, "
                     f"{_num(p3[0])} {_num(yb)}, {_num(p3[0])} {_num(p3[1])}")
                lx, ly = (p0[0] + p3[0]) / 2, yb + 30
                paths[eid] = (d, -math.pi / 2, p3[0], p3[1], lx, ly, True, e.get("tone"), "middle")
            elif rank[v] <= rank[u]:
                # feedback 回边：外侧贝塞尔绕行，虚线表达回流方向
                out_x = min(W - 22, max(x1 + w1 / 2, x2 + w2 / 2) + 52 + back_i * 18)
                back_i += 1
                p0 = (x1 + w1 / 2, y1)
                p3 = (x2 + w2 / 2, y2)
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
                lx, ly = out_x + 10, (p0[1] + p3[1]) / 2 - 14
                paths[eid] = (d, math.pi, p3[0], p3[1], lx, ly, True, e.get("tone"), "start")
            else:
                p0 = _rect_border_point(x1, y1, aw1, h1, x2, y2)
                p3 = _rect_border_point(x2, y2, aw2, h2, x1, y1)
                dx, dy = p3[0] - p0[0], p3[1] - p0[1]
                dist = math.hypot(dx, dy) or 1.0
                # 箭头尖端与目标节点保持 12px 空气，不贴着规线咬字
                ex, ey = p3[0] - dx / dist * 12, p3[1] - dy / dist * 12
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
                # 边标签离开线身：竖线放右侧（左齐）、横线放上方（居中）——
                # 标签不再压在线上，也就不需要一块"挖空"的底色补丁。
                if abs(ey - sy) >= abs(ex - sx):
                    lx, ly, lanchor = (sx + ex) / 2 + 14, (sy + ey) / 2 + 9, "start"
                else:
                    lx, ly, lanchor = (sx + ex) / 2, (sy + ey) / 2 - 14, "middle"
                paths[eid] = (d, end_ang, ex, ey, lx, ly, False, e.get("tone"), lanchor)

    # 边组（画在节点下层）
    edge_groups = []
    draw_paths = {}
    el_groups = {}
    for ei, e in enumerate(edges):
        eid = e.get("id") or f"e{ei}"
        if eid not in paths:
            continue
        d, ang, ex, ey, lx, ly, dashed, tone, lanchor = paths[eid]
        tc = _tone_color(tone, pal)[0] if tone else pal["tones"]["cool"]
        gid = f"dg-{sid}-el-{eid}"
        # pid 里不能出现被 `-`/`_` 包成独立单词的 flow/edge/arrow/link 等词：
        # hyperframes 官方 check 用 `\b(flow|edge|arrow|...)\b` 匹配 <path> id/class
        # 判定"这是不是连接线"，一旦段 id 叫 seg-flow 就会把所有连线误判成连接线，
        # 再按 HTML 文字节点找端点报 connector_orphan。剥掉分隔符后词边界消失。
        _psid = re.sub(r"[^A-Za-z0-9]", "", str(sid))
        _peid = re.sub(r"[^A-Za-z0-9]", "", str(eid))
        pid = f"dg{_psid}p{_peid}"
        op = _num(st.group_op(eid))
        extra = ' stroke-dasharray="9 8"' if dashed else ' pathLength="1"'
        if not dashed and st.is_late(eid):
            extra = ' pathLength="1" stroke-dashoffset="1"'
            draw_paths[eid] = pid
        path_svg = (f'<path id="{pid}" d="{d}" fill="none" stroke="{tc}" '
                    f'stroke-width="3" stroke-linecap="round"{extra}/>')
        head_svg = "" if dashed else _arrow_head(ex, ey, ang, tc, 13)
        lbl_svg = ""
        if e.get("label"):
            fs = _fs(28)
            if lanchor == "start":
                # 回边标签贴在绕行线外侧，靠右时把起点收回画幅内
                lx = min(lx, W - 8 - _tw_units(e["label"]) * fs)
            lbl_svg = _txt(lx, ly, e["label"], fs, pal["dim"], lanchor, 600, cls="dg-mono")
        edge_groups.append(f'<g id="{gid}" opacity="{op}">{path_svg}{head_svg}{lbl_svg}</g>')
        el_groups[eid] = gid

    # 节点组
    node_groups = []
    halos = {}
    for nd in nodes:
        nid = nd["id"]
        x, y, w, h = pos[nid]
        lines, sub, nw, nh, lbl_fs, sub_fs = boxes[nid]
        svg, gid, halo_id = _flow_node_svg(nd, sid, x, y, w, h, lines, sub,
                                           lbl_fs, sub_fs, pal, st, "middle")
        node_groups.append(svg)
        el_groups[nid] = gid
        halos[nid] = halo_id

    hub = ""
    if cycle:
        if hub_lines:
            hub = (f'<circle cx="{_num(W * 0.5)}" cy="{_num(H * 0.5)}" r="{_num(hub_r)}" '
                   f'fill="none" stroke="{pal["accent"]}" stroke-opacity="0.34" stroke-width="1.5"/>'
                   + "".join(_txt(W * 0.5, H * 0.5 + (li - (len(hub_lines) - 1) / 2.0) * (hub_fs + 8) + 11,
                                  ln, hub_fs, pal["ink"], "middle", 700, cls="dg-lbl")
                             for li, ln in enumerate(hub_lines)))
        else:
            hub = (f'<circle cx="{_num(W * 0.5)}" cy="{_num(H * 0.5)}" r="26" fill="none" '
                   f'stroke="{pal["accent"]}" stroke-width="1.5" stroke-opacity="0.3"/>')

    return "".join(edge_groups) + hub + "".join(node_groups), halos, draw_paths, {}


# ── layers ─────────────────────────────────────────────────────────────────
def _compile_layers(spec, sid, W, H, pal, st):
    """分层剖面：一条条"地层"叠起来。

    不用圆角卡片：每一层是整幅宽的一条带——顶部一根发丝线分界、最左一段
    tone 竖条标色、等宽序号压在左侧、衬线主标与等宽说明居左、读数贴右。
    越往下带内底色越深一档（`0.045 + 0.02·i`），纵深由底色累积出来而不是
    靠描边，所以五层叠在一起仍然是一条连续的剖面。
    """
    items = spec["layers"]
    n = len(items)
    pad_y, gap = 26, 12
    band_h = max(104.0, min(176.0, (H - 2 * pad_y - (n - 1) * gap) / n))
    total_h = n * band_h + (n - 1) * gap
    y_start = (H - total_h) / 2.0
    x0 = 26 if W <= 1200 else 100
    w = W - 2 * x0
    out, el_groups, halos = [], {}, {}
    for i, it in enumerate(items):
        lid = _layer_id(it, i, "l")
        tc, t_ink = _tone_color(it.get("tone"), pal)
        y = y_start + i * (band_h + gap)
        halo_id = f"dg-{sid}-h-{lid}"
        gid = f"dg-{sid}-el-{lid}"
        tint = 0.03 + 0.014 * i
        lbl_fs = _fs(40 if band_h >= 132 else 32)
        sub_fs = _fs(28 if band_h >= 132 else 26)
        idx_fs = _fs(30)
        parts = []
        # 带底：极淡的 tone 混合 + 顶部分界发丝线
        parts.append(
            f'<rect id="{halo_id}" x="{_num(x0 - 12)}" y="{_num(y - 8)}" width="{_num(w + 24)}" '
            f'height="{_num(band_h + 16)}" rx="6" fill="none" stroke="{tc}" '
            f'stroke-opacity="0.55" stroke-width="1.5" '
            f'opacity="{_num(st.halo_op(lid))}"/>')
        parts.append(
            f'<rect x="{_num(x0)}" y="{_num(y)}" width="{_num(w)}" height="{_num(band_h)}" '
            f'fill="{mix(pal["bg"], tc, tint)}"/>')
        parts.append(
            f'<line x1="{_num(x0)}" y1="{_num(y)}" x2="{_num(x0 + w)}" y2="{_num(y)}" '
            f'stroke="{pal["line"]}" stroke-width="1.2"/>')
        # 左侧 tone 竖条（2.5px 窄条：色相标记，不是色块）
        parts.append(
            f'<rect x="{_num(x0)}" y="{_num(y + 10)}" width="4" height="{_num(band_h - 20)}" '
            f'fill="{tc}"/>')
        parts.append(_txt(x0 + 30, y + band_h * 0.5 + idx_fs * 0.36, f"{i + 1:02d}",
                          idx_fs, t_ink, "start", 700, cls="dg-mono"))
        lx = x0 + 96
        tag_svg, right_reserve = "", 0
        if it.get("tag"):
            tag_fs = _fs(28)
            tw = _tw_units(it["tag"]) * tag_fs
            txr = x0 + w - 18 - tw
            # 读数贴右、等宽、tone 色：没有胶囊底，靠字距与对齐立住
            tag_svg = _txt(txr, y + band_h * 0.5 + tag_fs * 0.36, it["tag"], tag_fs,
                           t_ink, "start", 700, cls="dg-mono")
            right_reserve = tw + 26
        avail_lbl = x0 + w - lx - max(right_reserve, 20) - 14
        if it.get("sub"):
            # 有说明就永远排上：矮带（横屏四层）只是把两级字号各降一档，
            # 不能让说明整条消失——那是内容，不是装饰。
            block_h = lbl_fs * 1.12 + sub_fs * 1.2
            top = y + (band_h - block_h) / 2.0
            parts.append(_txt(lx, top + lbl_fs * 0.92, it["label"], lbl_fs,
                              pal["ink"], "start", 700, cls="dg-lbl"))
            parts.append(_txt(lx, top + lbl_fs * 1.12 + sub_fs * 0.94,
                              _wrap(it["sub"], max(4.0, avail_lbl / sub_fs), 1)[0],
                              sub_fs, pal["dim"], "start", 500, cls="dg-mono"))
        else:
            lbl_lines = _wrap(it["label"], max(3.0, avail_lbl / lbl_fs), 2)
            y_first = y + band_h * 0.5 + lbl_fs * 0.34 - (len(lbl_lines) - 1) * lbl_fs * 0.62
            for li, ln in enumerate(lbl_lines):
                parts.append(_txt(lx, y_first + li * lbl_fs * 1.24, ln, lbl_fs,
                                  pal["ink"], "start", 700, cls="dg-lbl"))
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
    if spec.get("max") is not None:
        top_max, tick_step, n_ticks = float(spec["max"]), None, 4
    else:
        top_max, tick_step, n_ticks = _axis_ticks(vmax)
    if tick_step is None:
        tick_step = top_max / n_ticks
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
        for k in range(n_ticks + 1):
            gx = track_x0 + (track_x1 - track_x0) * k / float(n_ticks)
            grid.append(f'<line x1="{_num(gx)}" y1="{_num(top)}" x2="{_num(gx)}" y2="{_num(base_y)}" '
                        f'stroke="{pal["grid"]}" stroke-width="1.2"/>')
            grid.append(_txt(gx, H - 14, _fmt_val(tick_step * k), _fs(26), pal["dim"],
                             "middle", 500, cls="dg-mono"))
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
            body.append(_txt(lbl_w, cy + 11, label, _fs(30), pal["ink"], "end", 700, cls="dg-lbl"))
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
    for k in range(n_ticks + 1):
        gy = base_y - plot_h * k / float(n_ticks)
        grid.append(f'<line x1="{_num(pad_x - 16)}" y1="{_num(gy)}" x2="{_num(W - pad_x + 12)}" '
                    f'y2="{_num(gy)}" stroke="{pal["grid"]}" stroke-width="1.2"/>')
        grid.append(_txt(pad_x - 28, gy + 9, _fmt_val(tick_step * k), _fs(26), pal["dim"],
                         "end", 500, cls="dg-mono"))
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
            lbl_svg = "".join(_txt(cx, base_y + 42 + li * 34, ln, _fs(28), pal["ink"], "middle", 700,
                                  cls="dg-lbl") for li, ln in enumerate(lbl_lines))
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
        # 折线控制点纵向夹在两端点之间：Catmull-Rom 在尖峰处会 overshoot，
        # 曲线冲到数据点上方去——读者会把"画出来的弧"读成"还有更高的值"。
        lo_y, hi_y = min(p1[1], p2[1]), max(p1[1], p2[1])
        c1y = max(lo_y, min(hi_y, c1y))
        c2y = max(lo_y, min(hi_y, c2y))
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
        lbl_svg = "".join(_txt(px, base_y + 42 + li * 34, ln, _fs(28), pal["ink"], "middle", 700,
                              cls="dg-lbl") for li, ln in enumerate(lbl_lines))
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
    eq_y = H * (0.20 if H > 700 else 0.24) if notes else H * 0.46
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
                     f'width="{_num(uw)}" height="5" fill="{tc}" fill-opacity="0.85"/>')
        token_svgs.append((t["id"], _txt(cx, eq_y, t["t"], t["_fs"], col, "middle", 700,
                                         cls="dg-lbl") + under))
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
            nlines = _wrap(t["note"], max(3.0, (cw - 34) / note_fs), 2)
            y_note = cy0 + 62 + note_fs + 10
            # 释义不是"卡片"，是公式下方的一栏脚注：顶部一根 tone 规线起头，
            # 符号用衬线大字、释义用等宽小字——与 flow 节点同一套语汇。
            card_parts[t["id"]] = (
                f'<rect x="{_num(cx0)}" y="{_num(cy0)}" width="{_num(cw)}" height="3" fill="{tc}"/>'
                + _txt(cx0, cy0 + 58, t["t"], sym_fs, t_ink, "start", 700, cls="dg-lbl")
                + "".join(_txt(cx0, y_note + li * (note_fs + 8), ln, note_fs, pal["ink"],
                               "start", 500, cls="dg-mono")
                          for li, ln in enumerate(nlines)))

    group_html, el_groups = [], {}
    for tid, tok_svg in token_svgs:
        gid = f"dg-{sid}-el-{tid}"
        group_html.append(f'<g id="{gid}" opacity="{_num(st.group_op(tid))}">{tok_svg}{card_parts.get(tid, "")}</g>')
        el_groups[tid] = gid
    return "".join(group_html), {}, {}, {}


# ── matrix ─────────────────────────────────────────────────────────────────
def _compile_matrix(spec, sid, W, H, pal, st):
    """对照矩阵：一张没有竖线的表。

    行与行之间只用发丝线分界；列表头是一条 tone 下划线（不是底色块），
    表头字走衬线、行名与列名之间留出固定栏宽——读者沿栏往下扫，
    每一列就是一条可以横向比较的"属性线"。
    """
    cols, rows = spec["cols"], spec["rows"]
    ncols, nrows = len(cols), len(rows)
    x0 = 24
    total_w = W - 2 * x0
    label_w = min(200, total_w * 0.22)
    col_w = (total_w - label_w) / ncols
    head_h = 92
    head_gap = 12
    row_h = max(96.0, min(164.0, (H - 48 - head_h - head_gap) / nrows))
    grid_h = head_h + head_gap + nrows * row_h
    y0 = max(16, (H - grid_h) / 2.0)
    head_base = y0 + head_h * 0.60
    rule_y = y0 + head_h

    ids, el_groups, halos = [], {}, {}
    body = [_txt(x0 + 2, head_base - 2, "维度", _fs(26), pal["dim"], "start", 600, cls="dg-mono"),
            f'<line x1="{_num(x0)}" y1="{_num(rule_y)}" x2="{_num(W - x0)}" y2="{_num(rule_y)}" '
            f'stroke="{pal["line"]}" stroke-width="1.2"/>']

    for i, r in enumerate(rows):
        rid = _layer_id(r, i, "r")
        ids.append(rid)
        ry = rule_y + head_gap + i * row_h
        gid = f"dg-{sid}-el-{rid}"
        parts = [
            f'<line x1="{_num(x0)}" y1="{_num(ry)}" x2="{_num(W - x0)}" y2="{_num(ry)}" '
            f'stroke="{pal["line"]}" stroke-width="1.2"/>',
            _txt(x0 + 2, ry + row_h * 0.5 + 10, r["label"], _fs(30), pal["dim"],
                 "start", 700, cls="dg-mono"),
        ]
        for j in range(ncols):
            cx = x0 + label_w + j * col_w
            vlines = _wrap(r["values"][j], max(3.0, (col_w - 40) / _fs(32)), 2)
            y_first = ry + row_h * 0.5 + 11 - (len(vlines) - 1) * 20
            for li, ln in enumerate(vlines):
                parts.append(_txt(cx + 20, y_first + li * 40, ln, _fs(32), pal["ink"],
                                  "start", 600))
        body.append(f'<g id="{gid}" opacity="{_num(st.group_op(rid))}">{"".join(parts)}</g>')
        el_groups[rid] = gid

    for j, c in enumerate(cols):
        cid = f"c{j}"
        ids.append(cid)
        cx = x0 + label_w + j * col_w
        gid = f"dg-{sid}-el-{cid}"
        halo_id = f"dg-{sid}-h-{cid}"
        inner = (
            f'<rect x="{_num(cx + 2)}" y="{_num(rule_y - 4)}" width="{_num(col_w - 24)}" height="4" '
            f'fill="{pal["accent"]}"/>'
            f'<rect id="{halo_id}" x="{_num(cx + 2)}" y="{_num(y0 - 2)}" width="{_num(col_w - 24)}" '
            f'height="{_num(head_h - 6)}" rx="6" fill="{pal["accent"]}" fill-opacity="0.09" '
            f'opacity="{_num(st.halo_op(cid))}"/>'
            + _txt(cx + 20, head_base, c, _fs(36), pal["ink"], "start", 700, cls="dg-lbl"))
        body.append(f'<g id="{gid}" opacity="{_num(st.group_op(cid))}">{inner}</g>')
        el_groups[cid] = gid
        halos[cid] = halo_id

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
    ghost_ids = {n["id"] for n in spec["nodes"]} if kind == "flow" else set()
    st = _SceneState(ids, cues, has_focus, dim_others, ghost_ids=ghost_ids)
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
        "ghost": sorted(ghost_ids),
        "hop0": {eid: st.halo_op(eid) for eid in halos},
        "vis0": sorted(st.visible0),
        # 元素 id -> 画面上印的原文标签（渲染层按词/字时间点亮对应元素）
        "el_labels": _diagram_el_labels(spec),
    }
    return html, meta


def _diagram_el_labels(spec):
    kind = spec["kind"]
    labels = {}
    if kind == "flow":
        for n in spec.get("nodes") or []:
            labels[n["id"]] = n.get("label") or n["id"]
    elif kind == "layers":
        for i, x in enumerate(spec.get("layers") or []):
            lid = _layer_id(x, i, "l")
            labels[lid] = x if isinstance(x, str) else (x.get("label") or x.get("title") or lid)
    elif kind == "chart":
        for i, x in enumerate(spec.get("items") or []):
            iid = _layer_id(x, i, "i")
            labels[iid] = x.get("label") or iid
    elif kind == "formula":
        for i, t in enumerate(spec.get("terms") or []):
            tid = _formula_term_id(t, i)
            labels[tid] = t if isinstance(t, str) else t.get("t", tid)
    elif kind == "matrix":
        for i, r in enumerate(spec.get("rows") or []):
            rid = _layer_id(r, i, "r")
            labels[rid] = r if isinstance(r, str) else (r.get("label") or r.get("title") or rid)
    return labels
