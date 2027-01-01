"""Story IR 编译器：高层语义分镜 → segments_source.json 契约（纯函数，无文件副作用）。

第一性原理分工：LLM 负责把资料拆成「这一幕在讲什么、是什么语义结构」（Story IR）；
Python 只负责确定性映射、契约自校验与版式容量兜底，**不猜测散文语义、不截断文字、
不编造旁白或数字**。

Story IR 形状（顶层）：
    {"title": "...",                       # 或 topic
     "scenes": [ ... ],                    # 兼容别名 segments
     "opening"?, "closing"?, "cta"?, "speakers"?, ...结构页字段}

场景通用字段：
    id?        自定义标识（不以 seg 开头时自动补 seg- 前缀，保证跨段唯一）
    type?      flow / chart / layers / formula / matrix / compare / stat / steps /
               points / statement / quote / canvas / narrative（默认 visual）
    title?     画面短标题；缺省取旁白首个短分句（>22 字则用「要点 N」，不硬截）
    say / text / narration   旁白（字符串或字符串数组，数组拼成带句号的段落）；
               也可给 dialogue（需顶层 speakers）
    image?     配图/视频源路径（相对 Story IR 文件目录解析由 story.py 负责）
    以及 kicker / tagline / takeaway / accent / speed / voice_id / voice_style /
         subtitle / beats 透传字段

容量超限时（如 compare 单侧文字 >16 字、steps 条目 >18 字）：不硬截、不丢内容。
仅当这些文字已经完整包含在旁白里（Auto-Viz 能从旁白如实呈现）时才退回默认槽位
并记 warning；否则抛 ValueError 请作者改短或写进 say，绝不静默丢字。
编译结束统一跑 _source_schema.validate_segments_source 自校验。
"""
import re

from _source_schema import validate_segments_source

# 模块内私有常量一律小写命名（避免与别的模块形成同名大写常量双真源）。
_type_names = ("flow", "chart", "layers", "formula", "matrix", "compare",
               "stat", "steps", "points", "statement", "quote", "canvas",
               "diagram", "narrative", "visual", "slot")
_top_passthrough = ("opening", "closing", "cta", "opening_title", "closing_title",
                    "opening_tagline", "closing_tagline", "opening_speed",
                    "closing_speed", "opening_layout", "closing_layout", "speakers")
_scene_passthrough = ("tagline", "kicker", "takeaway", "accent", "speed",
                      "voice_id", "voice_style", "subtitle", "beats")
_sentence_end = ("。", "！", "？", "!", "?", ".")
_clause_split = re.compile(r"[。！？!?，,；;\n]+")


def _clean_str(value):
    return value.strip() if isinstance(value, str) else ""


def _has_bad_line_char(text):
    return any(ch in text for ch in ("\n", "\r", "；", ";"))


def _fits_line(text, limit):
    return (isinstance(text, str) and bool(text.strip())
            and len(text.strip()) <= limit and not _has_bad_line_char(text))


def _narration_text(scene):
    raw = scene.get("say")
    if raw is None:
        raw = scene.get("narration")
    if raw is None:
        raw = scene.get("text")
    if raw is None:
        return ""
    parts = raw if isinstance(raw, list) else [raw]
    out = []
    for p in parts:
        s = _clean_str(p)
        if not s:
            continue
        if not s.endswith(_sentence_end):
            s += "。"
        out.append(s)
    return "".join(out)


def _default_title(text, index):
    for clause in _clause_split.split(text or ""):
        c = clause.strip()
        if c and len(c) <= 22 and "；" not in c and ";" not in c:
            return c
    return "要点 %d" % index


def _safe_scene_id(raw_id, index, used):
    if raw_id is None:
        base = "seg%d" % index
    else:
        if not isinstance(raw_id, str) or not raw_id.strip():
            raise ValueError("第 %d 个场景的 id 必须是非空字符串" % index)
        cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", raw_id.strip()).strip("-_")
        if not cleaned:
            cleaned = "scene"
        base = cleaned if cleaned.startswith("seg") else "seg-" + cleaned
    if len(base) > 64:
        base = base[:64].rstrip("-_")
    cand = base
    n = 2
    while cand in used:
        suffix = "-%d" % n
        cand = base[:64 - len(suffix)].rstrip("-_") + suffix
        n += 1
    used.add(cand)
    return cand


def _items_as_labels(raw, where):
    if not isinstance(raw, list):
        raise ValueError("%s 必须是数组" % where)
    out = []
    for item in raw:
        if isinstance(item, str):
            out.append(item.strip())
        elif isinstance(item, dict):
            val = _clean_str(item.get("text") or item.get("label"))
            if not val:
                raise ValueError("%s 的对象项需要非空 text/label" % where)
            out.append(val)
        else:
            raise ValueError("%s 的每项必须是字符串或对象" % where)
    return out


def _flow_diagram(scene, where):
    raw_nodes = scene.get("steps")
    if raw_nodes is None:
        raw_nodes = scene.get("nodes")
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise ValueError("%s 的 flow 场景需要非空 steps/nodes 数组" % where)
    nodes = []
    labels_to_ids = {}
    for i, item in enumerate(raw_nodes):
        if isinstance(item, str):
            node = {"id": "n%d" % (i + 1), "label": item.strip()}
        elif isinstance(item, dict):
            node = {k: item[k] for k in ("id", "label", "sub", "tone") if item.get(k) is not None}
            node.setdefault("id", "n%d" % (i + 1))
        else:
            raise ValueError("%s 的节点 %d 必须是字符串或对象" % (where, i + 1))
        nodes.append(node)
        labels_to_ids.setdefault(node["label"], node["id"])
    by_id = {n["id"]: n["id"] for n in nodes}

    def resolve(ref):
        if isinstance(ref, bool):
            raise ValueError("%s 的边引用不能是布尔值" % where)
        if isinstance(ref, int):
            if 1 <= ref <= len(nodes):
                return nodes[ref - 1]["id"]
            raise ValueError("%s 的边序号 %d 超出 1–%d" % (where, ref, len(nodes)))
        if isinstance(ref, str):
            if ref in by_id:
                return ref
            if ref in labels_to_ids:
                return labels_to_ids[ref]
            raise ValueError("%s 的边引用 %r 既不是节点 id 也不是节点文字（可用 id：%s）"
                             % (where, ref, "、".join(sorted(by_id))))
        raise ValueError("%s 的边引用必须是节点 id、文字或 1 基序号" % where)

    raw_edges = scene.get("edges")
    edges = []
    if raw_edges is None:
        for i in range(len(nodes) - 1):
            edges.append({"from": nodes[i]["id"], "to": nodes[i + 1]["id"]})
    else:
        if not isinstance(raw_edges, list):
            raise ValueError("%s 的 edges 必须是数组" % where)
        for e in raw_edges:
            if isinstance(e, dict):
                edge = {k: e[k] for k in ("label", "id", "tone") if e.get(k) is not None}
                edge["from"] = resolve(e.get("from"))
                edge["to"] = resolve(e.get("to"))
            elif isinstance(e, (list, tuple)) and len(e) in (2, 3):
                edge = {"from": resolve(e[0]), "to": resolve(e[1])}
                if len(e) == 3:
                    edge["label"] = e[2]
            else:
                raise ValueError("%s 的每条边必须是 {from,to} 或 [from,to]" % where)
            edges.append(edge)
    diag = {"kind": "flow", "nodes": nodes, "edges": edges}
    if scene.get("cycle") is not None:
        diag["cycle"] = bool(scene["cycle"])
    if scene.get("center") is not None:
        diag["center"] = scene["center"]
    if scene.get("cues") is not None:
        diag["cues"] = scene["cues"]
    return diag


def _chart_diagram(scene, where):
    raw_items = scene.get("items")
    entries = []
    if isinstance(raw_items, dict):
        entries = [(k, v) for k, v in raw_items.items()]
    elif isinstance(raw_items, list):
        for it in raw_items:
            if isinstance(it, (list, tuple)) and len(it) == 2:
                entries.append((it[0], it[1]))
            else:
                entries.append(it)
    else:
        raise ValueError("%s 的 chart 场景需要 items 数组或 {标签: 数值} 对象" % where)
    items = []
    for i, entry in enumerate(entries):
        if isinstance(entry, tuple) and len(entry) == 2 and isinstance(entry[0], str):
            label, value = entry
            item = {"id": "i%d" % (i + 1), "label": label.strip(), "value": value}
        elif isinstance(entry, dict):
            item = {k: entry[k] for k in ("id", "label", "value", "display", "tone")
                    if entry.get(k) is not None}
            item.setdefault("id", "i%d" % (i + 1))
        else:
            raise ValueError("%s 的 items 每项须为 {label,value}、[label,value] 或映射项" % where)
        items.append(item)
    diag = {"kind": "chart", "items": items}
    for k in ("unit", "style", "max"):
        if scene.get(k) is not None:
            diag[k] = scene[k]
    hl = scene.get("highlight")
    if isinstance(hl, str):
        label_match = next((it["id"] for it in items if it["label"] == hl), None)
        diag["highlight"] = label_match or hl
    elif hl is not None:
        diag["highlight"] = hl
    if scene.get("cues") is not None:
        diag["cues"] = scene["cues"]
    return diag


def _simple_id_diagram(kind, scene, where):
    if kind == "layers":
        raw = scene.get("layers")
        if not isinstance(raw, list):
            raise ValueError("%s 的 layers 场景需要 layers 数组" % where)
        out = []
        for i, it in enumerate(raw):
            if isinstance(it, str):
                out.append({"id": "l%d" % (i + 1), "label": it.strip()})
            elif isinstance(it, dict):
                d = {k: it[k] for k in ("id", "label", "sub", "tag", "tone") if it.get(k) is not None}
                d.setdefault("id", "l%d" % (i + 1))
                out.append(d)
            else:
                raise ValueError("%s 的 layers 每项须为字符串或对象" % where)
        diag = {"kind": "layers", "layers": out}
    else:  # formula
        terms = scene.get("terms")
        if not isinstance(terms, list):
            raise ValueError("%s 的 formula 场景需要 terms 数组" % where)
        diag = {"kind": "formula", "terms": terms}
    if scene.get("cues") is not None:
        diag["cues"] = scene["cues"]
    return diag


def _cmp_side(raw, fallback_label, explicit_label, where):
    if isinstance(raw, str):
        side = {"label": explicit_label or fallback_label, "text": raw.strip()}
    elif isinstance(raw, dict):
        side = {"label": explicit_label or raw.get("label") or fallback_label,
                "text": raw.get("text")}
        if isinstance(side["text"], str):
            side["text"] = side["text"].strip()
    else:
        raise ValueError("%s 的对照侧必须是字符串或 {label,text}" % where)
    return side


def _compile_scene(scene, index, used_ids, warnings, images_plan):
    where = "Story IR 第 %d 个场景" % index
    if not isinstance(scene, dict):
        raise ValueError("%s 必须是 JSON 对象" % where)
    sid = _safe_scene_id(scene.get("id"), index, used_ids)
    where = "场景 %s（第 %d 个）" % (sid, index)
    stype = scene.get("type") or scene.get("kind") or "visual"
    if stype not in _type_names:
        raise ValueError("%s 的 type=%r 不受支持，可选：%s" % (where, stype, "、".join(_type_names)))

    dialogue = scene.get("dialogue")
    text = _narration_text(scene)
    if not text and not dialogue:
        raise ValueError("%s 缺少旁白（say / text / narration 或 dialogue），编译器不代写旁白" % where)
    title = _clean_str(scene.get("title")) or _default_title(text, index)

    seg = {"id": sid, "title": title}
    if dialogue:
        seg["dialogue"] = dialogue
        if text:
            seg["text"] = text
    else:
        seg["text"] = text
    for k in _scene_passthrough:
        if scene.get(k) is not None:
            seg[k] = scene[k]

    image = scene.get("image")
    if image is not None:
        if not isinstance(image, str) or not image.strip():
            raise ValueError("%s 的 image 必须是非空路径字符串" % where)
        images_plan[sid] = image.strip()

    layout = None
    fallback_note = None

    if stype in ("flow", "chart", "layers", "formula"):
        builder = {"flow": _flow_diagram, "chart": _chart_diagram}.get(stype)
        diag = builder(scene, where) if builder else _simple_id_diagram(stype, scene, where)
        layout, seg["diagram"] = "diagram", diag
    elif stype == "diagram":
        if not isinstance(scene.get("diagram"), dict):
            raise ValueError("%s 的 type=diagram 必须给 diagram 对象" % where)
        layout, seg["diagram"] = "diagram", scene["diagram"]
    elif stype == "matrix":
        if not isinstance(scene.get("cols"), list) or not isinstance(scene.get("rows"), list):
            raise ValueError("%s 的 matrix 场景需要 cols 与 rows 数组" % where)
        rows = []
        for i, r in enumerate(scene["rows"]):
            if isinstance(r, dict):
                row = {"id": r.get("id") or "r%d" % (i + 1),
                       "label": r.get("label"), "values": r.get("values")}
            else:
                row = {"id": "r%d" % (i + 1), "label": "维度%d" % (i + 1), "values": r}
            rows.append(row)
        diag = {"kind": "matrix", "cols": scene["cols"], "rows": rows}
        if scene.get("cues") is not None:
            diag["cues"] = scene["cues"]
        layout, seg["diagram"] = "diagram", diag
    elif stype == "compare":
        left = _cmp_side(scene.get("left"), "方案 A", scene.get("left_label"), where)
        right = _cmp_side(scene.get("right"), "方案 B", scene.get("right_label"), where)
        if (_fits_line(left["label"], 6) and _fits_line(right["label"], 6)
                and _fits_line(left["text"], 16) and _fits_line(right["text"], 16)):
            layout = "blocks"
            seg["blocks"] = [{"type": "compare", "left": left, "right": right}]
        else:
            parts = [left["text"], right["text"]]
            if all(isinstance(x, str) and x in text for x in parts):
                fallback_note = "compare 单侧 label>6 字或 text>16 字（或含分号/换行），完整对照已在旁白中，退回槽位 + Auto-Viz 呈现"
            else:
                raise ValueError(
                    "%s 的 compare 单侧 text 需 ≤16 字（label ≤6 字且无分号换行）才能排进积木对照块；"
                    "超长部分又不在 say 旁白里，直接退回会丢字。请压短 left/right.text，"
                    "或把完整对照写进 say 并改用 type=narrative（走 Auto-Viz 对照）" % where)
    elif stype == "stat":
        value = scene.get("value")
        if isinstance(value, bool) or value is None or not isinstance(value, (str, int, float)):
            raise ValueError("%s 的 stat 场景需要 value（字符串或数字）" % where)
        label = scene.get("label") or title
        value_s = str(value).strip()
        blocks = [{"type": "stat", "value": value_s, "label": label}]
        extra = scene.get("bullets")
        if extra is not None:
            labels = _items_as_labels(extra, where + " 的 bullets")
            blocks.append({"type": "bullets", "items": labels})
        if (all(_fits_line(b["value"], 10) and _fits_line(b["label"], 16) for b in blocks if b["type"] == "stat")
                and all(len(b.get("items", [])) >= 2 and all(_fits_line(x, 18) for x in b["items"])
                        for b in blocks if b["type"] == "bullets")):
            layout, seg["blocks"] = "blocks", blocks
        else:
            if value_s in text and str(label) in text:
                fallback_note = "stat 的 value>10 字或 label>16 字（或要点超长），读数已在旁白中，退回槽位 + Auto-Viz 呈现"
            else:
                raise ValueError(
                    "%s 的 stat 需要 value ≤10 字、label ≤16 字（要点每条 ≤18 字且 ≥2 条）；"
                    "或把读数与含义完整写进 say 后改用 type=narrative（走 Auto-Viz 大数字）" % where)
    elif stype == "steps":
        items = _items_as_labels(scene.get("items") or scene.get("steps"), where + " 的 steps/items")
        if 2 <= len(items) <= 6 and all(_fits_line(x, 12) for x in items):
            layout, seg["blocks"] = "blocks", [{"type": "steps", "items": items}]
        elif 2 <= len(items) <= 6 and all(_fits_line(x, 18) for x in items):
            layout, seg["blocks"] = "blocks", [{"type": "bullets", "items": items}]
        else:
            if items and all(x in text for x in items):
                fallback_note = "steps 条目超过 18 字或条数不在 2–6，完整条目已在旁白中，退回槽位 + Auto-Viz 呈现"
            else:
                raise ValueError(
                    "%s 的 steps/items 需 2–6 条且每条 ≤18 字（无分号换行）才能排进积木列表；"
                    "超长部分不在 say 旁白里，退回槽位会丢条目。请把完整步骤写进 say，"
                    "或精简 items 到 18 字以内" % where)
    elif stype == "points":
        items = _items_as_labels(scene.get("points") or scene.get("items"), where + " 的 points")
        if 2 <= len(items) <= 6 and all(_fits_line(x, 18) for x in items):
            layout, seg["points"] = "points", items
        else:
            fallback_note = "points 每条需 ≤18 字且 2–6 条，不截断，改由槽位呈现"
    elif stype == "statement":
        st = _clean_str(scene.get("statement")) or title
        layout, seg["title"] = "statement", st
    elif stype == "quote":
        qtext = _clean_str(scene.get("quote")) or text
        qblock = {"type": "quote", "text": qtext}
        if scene.get("by") is not None:
            qblock["by"] = scene["by"]
        if _fits_line(qtext, 36) and ("by" not in qblock or _fits_line(qblock["by"], 14)):
            layout, seg["blocks"] = "blocks", [qblock]
        else:
            fallback_note = "quote 超过 36 字（或 by 超 14 字），不截断，改由槽位呈现"
    elif stype == "canvas":
        if sid not in images_plan:
            raise ValueError("%s 的 type=canvas 必须提供 image（满幅画布缺图会被拦）" % where)
        layout = "canvas"

    if layout:
        seg["layout"] = layout
    if fallback_note:
        warnings.append("%s：%s" % (where, fallback_note))
    return seg


def compile_story(ir):
    """把 Story IR dict 编译为 (source, images_plan, warnings)。

    images_plan 为 {sid: 原始图片路径}（尚未复制，由 CLI 按 Story IR 所在目录解析）。
    编译结果已通过 validate_segments_source 自校验；任何契约错误抛带定位的 ValueError。
    """
    if not isinstance(ir, dict):
        raise ValueError("Story IR 顶层必须是 JSON 对象")
    raw_scenes = ir.get("scenes")
    if raw_scenes is None:
        raw_scenes = ir.get("segments")
    if not isinstance(raw_scenes, list) or not raw_scenes:
        raise ValueError("Story IR 需要非空的 scenes（或 segments）数组")

    title = _clean_str(ir.get("title")) or _clean_str(ir.get("topic")) or "未命名"
    source = {"title": title}
    for k in _top_passthrough:
        if ir.get(k) is not None:
            source[k] = ir[k]

    warnings = []
    images_plan = {}
    used_ids = set()
    source["segments"] = [
        _compile_scene(s, i, used_ids, warnings, images_plan)
        for i, s in enumerate(raw_scenes, 1)
    ]
    try:
        validate_segments_source(source)
    except ValueError as e:
        raise ValueError("Story IR 编译后未通过 segments_source 契约校验：%s" % e) from e
    return source, images_plan, warnings
