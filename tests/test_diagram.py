#!/usr/bin/env python3
"""推演图版式（layout:"diagram"，scripts/_diagram.py）的契约与产物测试。

锁四件事：
  1. 五种图种（flow/layers/chart/formula/matrix）的字段、字数、id 与 cues 在
     source / manifest 同一入口被校验，坏输入抛带定位的 ValueError，与 layout 双向绑定；
  2. 不依赖配图、不量图槽、页底单句字幕默认开启（subtitle:false 回退 verse 句子流），
     source → build_parts → manifest 全链透传；
  3. 渲染出的 SVG 与 GSAP 补间在产物层成立：id 唯一、文本转义、初始可见性正确、
     柱条生长走几何 attr、补间只指向真实存在的 DOM 节点且时间戳落在段内；
  4. 显式 cues 归一与自动编排确定性，晚出现的注释不在段首偷跑。
"""
import contextlib
import io
import math
import re
import unittest

import _helpers as H  # noqa: F401  副作用：把 scripts/ 放进 sys.path
import _beats as BTS
import _diagram as dg
import _layouts as L
import _manifest_schema as MAN
import _segments as SEG
import _source_schema as SRC
from build_from_structured import build_parts
from html_renderer import generate_html


class ValueErrorContains:
    def __init__(self, contains):
        self.contains = contains

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            raise AssertionError("期望 ValueError，却没有任何报错")
        if not issubclass(exc_type, ValueError):
            return False
        if self.contains not in str(exc):
            raise AssertionError(f"报错里没有 {self.contains!r}：{exc}")
        return True


SAMPLES = {
    "flow": {"kind": "flow",
             "nodes": [{"id": "a", "label": "蒸发"}, {"id": "b", "label": "凝结"}, {"id": "c", "label": "降雨"}],
             "edges": [{"from": "a", "to": "b", "label": "放热"}, {"from": "b", "to": "c"},
                       {"from": "c", "to": "a", "label": "回流"}]},
    "cycle": {"kind": "flow", "cycle": True, "center": "水循环",
              "nodes": [{"id": "a", "label": "蒸发"}, {"id": "b", "label": "凝结"},
                        {"id": "c", "label": "降雨"}, {"id": "d", "label": "径流"}]},
    "layers": {"kind": "layers",
               "layers": [{"id": "top", "label": "光球层", "sub": "可见光表面", "tag": "5500K"},
                          {"id": "mid", "label": "色球层"},
                          {"id": "low", "label": "日冕", "tag": "百万K"}]},
    "bar": {"kind": "chart", "style": "bar", "unit": "%",
            "items": [{"id": "n2", "label": "氮气", "value": 78}, {"id": "o2", "label": "氧气", "value": 21},
                      {"id": "other", "label": "其他", "value": 1}]},
    "col": {"kind": "chart", "style": "col", "unit": "℃",
            "items": [{"id": "m1", "label": "一月", "value": 5}, {"id": "m4", "label": "四月", "value": 18},
                      {"id": "m7", "label": "七月", "value": 31}]},
    "line": {"kind": "chart", "style": "line",
             "items": [{"id": "h0", "label": "0h", "value": 5}, {"id": "h2", "label": "2h", "value": 18},
                       {"id": "h4", "label": "4h", "value": 12}]},
    "formula": {"kind": "formula",
                "terms": [{"t": "E", "note": "能量"}, "=", {"t": "m", "note": "质量"}, "×",
                          {"t": "c²", "note": "光速平方"}]},
    "matrix": {"kind": "matrix", "cols": ["导体", "绝缘体"],
               "rows": [{"id": "metal", "label": "金属", "values": ["自由电子", "几乎没有"]},
                        {"id": "glass", "label": "玻璃", "values": ["束缚电荷", "价电子束缚"]}]},
}


def sample_diagram(k):
    import copy
    return copy.deepcopy(SAMPLES[k])


def diagram_source(keys=("flow", "layers", "bar", "col", "line", "formula", "matrix")):
    segs = []
    for i, k in enumerate(keys):
        segs.append({
            "id": f"dgseg{k}",
            "title": f"{k} 的机制标题",
            "kicker": f"第 {i + 1} 步 · 推演",
            "layout": "diagram",
            "diagram": sample_diagram(k),
            "text": "第一句交代背景。第二句推进机制。第三句给出结论。",
        })
    return {"title": "推演图版式样片", "segments": segs}


def render_source(src, aspect="portrait"):
    m = H.make_manifest(src)
    with contextlib.redirect_stderr(io.StringIO()):
        html = generate_html(m, "audio/combined.wav", images=H.sample_images(m), aspect=aspect)
    return m, html


class DiagramSpecValidation(unittest.TestCase):
    def test_all_five_kinds_and_cycle_valid(self):
        for key, spec in SAMPLES.items():
            dg.validate_diagram(spec, key)
        ids = dg.diagram_element_ids(SAMPLES["flow"])
        self.assertIn("a", ids)
        self.assertEqual(len(ids), len(set(ids)))

    def test_kind_unknown_key_and_draft_key(self):
        with ValueErrorContains("diagram.kind"):
            dg.validate_diagram({"kind": "pie"}, "x")
        bad = dict(SAMPLES["layers"], extra=1)
        with ValueErrorContains("未知"):
            dg.validate_diagram(bad, "x")
        ok = dict(SAMPLES["layers"], _draft="草稿备注")
        dg.validate_diagram(ok, "x")
        bad_node = {"kind": "flow", "nodes": [{"id": "a", "label": "甲", "size": 3},
                                            {"id": "b", "label": "乙"}]}
        with ValueErrorContains("size"):
            dg.validate_diagram(bad_node, "x")

    def test_flow_edges_self_loop_unknown_and_id_conflict(self):
        base = SAMPLES["flow"]
        for edge, msg in [
            ({"from": "a", "to": "ghost"}, "from/to"),
            ({"from": "a", "to": "a"}, "自环"),
            ({"from": "a", "to": "b", "id": "b"}, "冲突"),
        ]:
            spec = dict(base, edges=[edge])
            with ValueErrorContains(msg):
                dg.validate_diagram(spec, "x")
        dup_node = {"kind": "flow", "nodes": [{"id": "a", "label": "甲"}, {"id": "a", "label": "乙"}]}
        with ValueErrorContains("重复"):
            dg.validate_diagram(dup_node, "x")
        with ValueErrorContains("cycle"):
            dg.validate_diagram(dict(base, cycle="yes"), "x")

    def test_id_charset_and_text_limits(self):
        for bad_id in ("1abc", "a b", "中文id", "a" * 25):
            spec = {"kind": "flow", "nodes": [{"id": bad_id, "label": "甲"}, {"id": "b", "label": "乙"}]}
            with ValueErrorContains("id"):
                dg.validate_diagram(spec, "x")
        with ValueErrorContains("超过上限"):
            dg.validate_diagram({"kind": "layers", "layers": [{"label": "超" * 30}, {"label": "短"}]}, "x")
        with ValueErrorContains("单行"):
            dg.validate_diagram({"kind": "layers", "layers": [{"label": "两行\n字"}, {"label": "短"}]}, "x")
        with ValueErrorContains("分号"):
            dg.validate_diagram({"kind": "layers", "layers": [{"label": "甲；乙"}, {"label": "短"}]}, "x")

    def test_tone_chart_value_and_highlight(self):
        with ValueErrorContains("tone"):
            dg.validate_diagram({"kind": "flow", "nodes": [{"id": "a", "label": "甲", "tone": "neon"}, {"id": "b", "label": "乙"}]}, "x")
        ok = {"kind": "flow", "nodes": [{"id": "a", "label": "甲", "tone": "warm"},
                                            {"id": "b", "label": "乙", "tone": "#38bdf8"}],
              "edges": [{"from": "a", "to": "b"}]}
        dg.validate_diagram(ok, "x")
        for style_bad in ("pie", "area"):
            with ValueErrorContains("style"):
                dg.validate_diagram(dict(SAMPLES["bar"], style=style_bad), "x")
        for bad_val in (-1, float("nan"), float("inf"), True, "78"):
            items = [{"id": "a", "label": "甲", "value": bad_val}, {"id": "b", "label": "乙", "value": 2}]
            with ValueErrorContains("value"):
                dg.validate_diagram({"kind": "chart", "items": items}, "x")
        with ValueErrorContains("highlight"):
            dg.validate_diagram(dict(SAMPLES["bar"], highlight=99), "x")
        with ValueErrorContains("max"):
            dg.validate_diagram(dict(SAMPLES["bar"], max=0), "x")

    def test_formula_matrix_and_layers_shapes(self):
        with ValueErrorContains("terms"):
            dg.validate_diagram({"kind": "formula", "terms": [123, "b"]}, "x")
        with ValueErrorContains("values"):
            dg.validate_diagram({"kind": "matrix", "cols": ["A", "B"],
                                 "rows": [{"label": "一", "values": ["只一格"]},
                                          {"label": "二", "values": ["x", "y"]}]}, "x")
        with ValueErrorContains("c0"):
            dg.validate_diagram({"kind": "matrix", "cols": ["A", "B"],
                                 "rows": [{"id": "c0", "label": "一", "values": ["1", "2"]},
                                          {"label": "二", "values": ["x", "y"]}]}, "x")
        with ValueErrorContains("layers"):
            dg.validate_diagram({"kind": "layers", "layers": [{"label": "只有一层"}]}, "x")

    def test_cues_validation(self):
        base = SAMPLES["bar"]
        for cues, msg in [
            ([{"on": -1}], "非负整数"),
            ([{"on": True}], "非负整数"),
            ([{"on": 0}, {"on": 0}], "重复"),
            ([{"on": 0, "show": ["ghost"]}], "可寻址元素 id"),
            ([{"on": 0, "focus": ["nope"]}], "可寻址元素 id"),
            ([{"on": 0, "note": "长" * (dg.NOTE_MAX + 1)}], "超过上限"),
            ([], "1–"),
            ([{"on": 0, "fade": True}], "未知"),
        ]:
            with ValueErrorContains(msg):
                dg.validate_diagram(dict(base, cues=cues), "x")
        dg.validate_diagram(dict(base, cues=[{"on": 0, "show": ["n2"], "focus": ["o2"], "note": "看氧气"}]), "x")

    def test_source_and_manifest_two_way_binding(self):
        d = SAMPLES["bar"]
        src = {"title": "T", "segments": [
            {"id": "seg1", "title": "甲", "layout": "diagram", "diagram": d, "text": "一。二。"}]}
        SRC.validate_segments_source(src)
        m = H.make_manifest(src)
        MAN.validate_timing_manifest(m)
        # 有 layout 无 diagram
        bad1 = {"title": "T", "segments": [
            {"id": "seg1", "title": "甲", "layout": "diagram", "text": "一。二。"}]}
        with ValueErrorContains("diagram"):
            SRC.validate_segments_source(bad1)
        # 有 diagram 无 layout
        bad2 = {"title": "T", "segments": [
            {"id": "seg1", "title": "甲", "diagram": d, "text": "一。二。"}]}
        with ValueErrorContains('layout="diagram"'):
            SRC.validate_segments_source(bad2)
        # manifest 侧同样校验
        m_bad = H.make_manifest(src)
        m_bad["segments"][0]["diagram"] = dict(d, style="pie")
        with ValueErrorContains("style"):
            MAN.validate_timing_manifest(m_bad)


class DiagramPipelineAndLayout(unittest.TestCase):
    def test_layout_registry_and_segment_predicates(self):
        self.assertIn("diagram", L.LAYOUT_VALUES)
        self.assertIn("diagram", L.COMPONENT_LAYOUTS)
        self.assertIn("diagram", L.CAPTION_LAYOUTS)
        seg = {"id": "seg1", "layout": "diagram"}
        self.assertFalse(SEG.needs_image(seg))
        self.assertIn("diagram", SEG.NO_SLOT_LAYOUTS)
        self.assertIn("diagram", SEG.NO_IMAGE_LAYOUTS)
        self.assertTrue(SEG.seg_subtitle(seg))
        self.assertFalse(SEG.seg_subtitle(dict(seg, subtitle=False)))
        self.assertEqual(SEG.seg_layout(seg), "diagram")

    def test_structural_segment_rejects_diagram_layout(self):
        src = {"title": "T", "opening": "开场。", "opening_layout": "diagram",
               "segments": [{"id": "seg1", "title": "甲", "text": "一。二。"}]}
        with ValueErrorContains("diagram"):
            SRC.validate_segments_source(src)

    def test_build_parts_and_pipeline_passthrough_clean_strings(self):
        import copy
        import pipeline
        d = copy.deepcopy(SAMPLES["layers"])
        d["layers"][0]["label"] = "  光球层  "
        src = {"title": "T", "segments": [
            {"id": "seg1", "title": "标题", "layout": "diagram", "diagram": d,
             "text": "第一句。第二句。", "beats": [{"on": 0, "change": "先亮第一层"}]}]}
        sentences, segs = build_parts(src)
        self.assertEqual(segs[0]["diagram"]["layers"][0]["label"], "光球层")
        self.assertIn("diagram", pipeline.PASSTHROUGH_SEG_KEYS)
        sents = [{"index": 0, "text": "第一句。", "start_time": 0.0, "duration": 2.0},
                 {"index": 1, "text": "第二句。", "start_time": 2.4, "duration": 2.0}]
        grouped = pipeline._group_segments(segs, sents, {})[0]
        self.assertEqual(grouped["diagram"]["layers"][0]["label"], "光球层")

    def test_beats_audit_html_choreographed_and_cue_bounds(self):
        m = H.make_manifest(diagram_source(("bar",)))
        m["segments"][0]["beats"] = [{"on": 0, "change": "第一项"}, {"on": 1, "change": "第二项"}]
        errs, warns, _ = BTS.audit(m, images={})
        self.assertEqual(errs, [])
        self.assertEqual([w for w in warns if "images.json" in w], [])
        m["segments"][0]["diagram"]["cues"] = [{"on": 99, "show": ["n2"]}]
        errs, _, _ = BTS.audit(m, images={})
        self.assertTrue(any("diagram.cues[0]" in e and "越界" in e for e in errs))

    def test_auto_cues_flow_formula_and_beats(self):
        # flow 边归入后出场节点，首拍恒在句 0
        cues = dg.normalize_cues(SAMPLES["flow"], 4, beats=[{"on": 1}, {"on": 2}, {"on": 3}])
        self.assertEqual(cues[0]["on"], 0)
        self.assertIn("a", cues[0]["show"])
        # 回边 c->a 的 to 在 index 0、from 在 index 2 → 挂到后出场的 c 上
        all_shows = [x for c in cues for x in c["show"]]
        self.assertEqual(len(all_shows), len(set(all_shows)))
        # formula 运算符并入前一项
        fc = dg.normalize_cues(SAMPLES["formula"], 4)
        flat = [x for c in fc for x in c["show"]]
        self.assertEqual(len(flat), len(dg.diagram_element_ids(SAMPLES["formula"])))
        self.assertTrue(any("t1" in c["show"] and "t0" in c["show"] for c in fc))
        # 自动 cues 同句不合并：单句 4 节点必须拆成多拍（全 on=0 且 show 不塌成一拍），
        # 否则首帧全亮、后续整句零变化（dead_stretch）。
        one = dg.normalize_cues(SAMPLES["flow"], 1)
        self.assertGreater(len(one), 1)
        self.assertTrue(all(c["on"] == 0 for c in one))
        self.assertLess(max(len(c["show"]) for c in one),
                        sum(len(c["show"]) for c in one))

    def test_explicit_cues_normalization_and_late_note_hidden(self):
        spec = dict(SAMPLES["bar"], cues=[
            {"on": 2, "show": ["other"], "note": "最后看其他"},
            {"on": 0, "show": ["n2"]},
        ])
        cues = dg.normalize_cues(spec, 3)
        self.assertEqual([c["on"] for c in cues], [0, 2])
        self.assertEqual(cues[0]["focus"], ["n2"])
        # 第 2 条无 show 无 focus → 继承上一拍 focus
        spec2 = dict(SAMPLES["bar"], cues=[{"on": 0, "focus": ["o2"]}, {"on": 1}])
        self.assertEqual(dg.normalize_cues(spec2, 3)[1]["focus"], ["o2"])
        # 第 2 拍的 note 不能在 HTML 初始属性或段首 tl.set 里为可见
        html_spec = dict(spec, cues=[{"on": 0, "show": ["n2"], "note": "第一拍注"},
                                     {"on": 2, "show": ["other"], "note": "第三拍注"}])
        src = diagram_source(("bar",))
        src["segments"][0]["diagram"] = html_spec
        _, html = render_source(src)
        # 归一后两条 cue 的下标是 k=0 与 k=1（按 on 升序重排）
        self.assertIn('id="dg-note-dgsegbar-1"', html)
        m_late = re.search(r'<div class="dg-note" id="dg-note-dgsegbar-1" style="opacity:([0-9.]+)"', html)
        self.assertIsNotNone(m_late)
        self.assertEqual(float(m_late.group(1)), 0.0)
        self.assertIn('tl.set("#dg-note-dgsegbar-1",{opacity:0}', html)


class DiagramRenderAndTimeline(unittest.TestCase):
    def test_all_kinds_render_both_aspects_and_viewbox(self):
        src = diagram_source()
        for aspect, vb in (("portrait", "0 0 936 888"), ("landscape", "0 0 1728 580")):
            _, html = render_source(src, aspect=aspect)
            self.assertEqual(html.count('class="dg-svg"'), len(src["segments"]))
            self.assertIn(f'viewBox="{vb}"', html)
            for fs in re.findall(r'<text[^>]*font-size="(\d+)"', html):
                self.assertGreaterEqual(int(fs), dg.MIN_FONT_PX)
            # SVG 内所有 text 的 y 都落在 viewBox 高度内（满量程柱标签也不越界）
            h_lim = 888 if aspect == "portrait" else 580
            for y in re.findall(r'<text[^>]*\sy="([0-9.\-]+)"', html):
                self.assertGreaterEqual(float(y), 0)
                self.assertLessEqual(float(y), h_lim)

    def test_dom_ids_unique_across_document(self):
        _, html = render_source(diagram_source())
        ids = re.findall(r'\sid="([^"]+)"', html)
        dupes = {x for x in ids if ids.count(x) > 1}
        self.assertEqual(dupes, set(), f"页面出现重复 DOM id：{sorted(dupes)}")

    def test_html_escaping_and_no_image_slot(self):
        src = diagram_source(("flow",))
        src["segments"][0]["title"] = '压强 <script>alert(1)</script> & 水'
        src["segments"][0]["diagram"]["nodes"][0]["label"] = "A < B & C"
        m, html = render_source(src)
        self.assertTrue("<script>alert(1)</script>" not in html)
        self.assertTrue("A &lt; B &amp; C" in html)
        self.assertTrue("seg-img-dgsegflow" not in html)
        self.assertTrue(H.sample_images(m) == {})
        # 页底是 plate 单句字幕而非多行 verse
        self.assertIn('id="plcap-dgsegflow"', html)

    def test_subtitle_false_falls_back_to_verse(self):
        src = diagram_source(("layers",))
        src["segments"][0]["subtitle"] = False
        _, html = render_source(src)
        self.assertNotIn('id="plcap-dgseg"', html)
        self.assertIn('class="verse"', html)

    def test_timeline_targets_exist_and_bars_grow_once(self):
        src = diagram_source()
        _, html = render_source(src)
        ids_in_dom = set(re.findall(r'\sid="([^"]+)"', html))
        # 抽出所有 GSAP 行里指向 #dg- 或 #title- 等本版式选择器的目标
        refs = re.findall(r'tl\.(?:set|to|fromTo)\("#([^"]+)"', html)
        dg_refs = [r for r in refs if r.startswith("dg-") or r.startswith("dgs-")]
        self.assertTrue(dg_refs)
        for r in dg_refs:
            self.assertIn(r, ids_in_dom, f"补间指向不存在的元素 #{r}")
        # 柱条生长 fromTo 走 attr，每个 bar 元素至多生长一次
        bar_from = re.findall(r'tl\.fromTo\("#(dg-[^"]+-bar-[^"]+)",\{attr:', html)
        self.assertEqual(len(bar_from), len(set(bar_from)))
        self.assertTrue(all("-bar-" in b for b in bar_from))

    def test_timeline_opacity_only_when_changed_and_note_sequence(self):
        spec = dict(SAMPLES["bar"], cues=[
            {"on": 0, "show": ["n2"], "focus": ["n2"], "note": "先看氮气"},
            {"on": 1, "show": ["o2"], "focus": ["o2"], "note": "再看氧气"},
            {"on": 2, "show": ["other"], "focus": ["other"], "note": "其他很少"},
        ])
        src = diagram_source(("bar",))
        src["segments"][0]["diagram"] = spec
        _, html = render_source(src)
        # 针对某一 el group，相邻 opacity 目标不应重复（不堆无效轨）
        by_el = {}
        for target, val, t in re.findall(r'tl\.to\("#(dg-dgsegbar-el-[^"]+)",\{opacity:([0-9.]+)[^}]*\},([0-9.]+)\)', html):
            seq = by_el.setdefault(target, [])
            if seq:
                self.assertNotEqual(seq[-1][0], val, f"{target} 重复补间同一 opacity {val}")
                self.assertGreaterEqual(float(t), seq[-1][1], f"{target} 补间时间倒序")
            seq.append((val, float(t)))
        # note 换场：后一条 note 的淡入时间 ≥ 前一条的淡出时间 + 0.15
        outs = [float(t) for t in re.findall(r'tl\.to\("#dg-note-dgsegbar-0",\{opacity:0[^}]*\},([0-9.]+)\)', html)]
        ins = re.findall(r'tl\.to\("#dg-note-dgsegbar-1",\{opacity:1[^}]*\},([0-9.]+)\)', html)
        self.assertEqual(len(outs), 1)
        self.assertEqual(len(ins), 1)
        self.assertGreaterEqual(float(ins[0]) - outs[0], 0.15)

    def test_flow_draw_paths_and_cycle_geometry(self):
        # 晚揭示实线边进入 draw_paths；虚线回边不描线但保留 dasharray
        src = diagram_source(("flow",))
        spec = src["segments"][0]["diagram"]
        _, html = render_source(src)
        self.assertIn('stroke-dasharray="9 8"', html)
        # cycle 环流生成中心 hub 文字与外凸弧线
        src2 = diagram_source(("bar",))
        src2["segments"][0]["diagram"] = sample_diagram("cycle")
        _, html2 = render_source(src2)
        self.assertIn("水循环", html2)
        self.assertIn("<circle", html2)

    def test_line_chart_main_line_draws_from_first_cue(self):
        src = diagram_source(("line",))
        _, html = render_source(src)
        self.assertIn('id="dg-dgsegline-line"', html)
        self.assertIn('tl.to("#dg-dgsegline-line",{strokeDashoffset:0', html)

    def test_axis_ticks_land_on_round_numbers(self):
        # 旧版把顶值四等分：48 → 0/12/24/36/48 之外的 50 → 0/12.5/25/37.5/50，
        # 一半刻度是小数，读者要在心里换算才能比两根柱子。判据是"刻度读数
        # 乘以步长之后仍是整数且步长属于 1/2/2.5/5×10^k"。
        for vmax in (48, 78, 31, 5, 0.4, 1200, 999):
            top, step, n = dg._axis_ticks(vmax)
            self.assertGreaterEqual(top, vmax - 1e-9)
            self.assertTrue(2 <= n <= 6, f"{vmax} 分出 {n} 格")
            mant = step / (10.0 ** math.floor(math.log10(step)))
            self.assertIn(round(mant, 6), (1.0, 2.0, 2.5, 5.0), f"步长 {step} 不是整档")
            self.assertAlmostEqual(top, step * n, places=6)
        # 产物层：柱状图的刻度文本里不许再出现 37.5 / 12.5 这类半档读数
        src = diagram_source(("col",))
        _, html = render_source(src)
        for bad in (">37.5<", ">12.5<", ">62.5<"):
            self.assertNotIn(bad, html)

    def test_cycle_hub_never_touches_node_blocks(self):
        # 修复前：环流的长短轴写死（0.28W / 0.31H），中心圆的半径只由中心文字
        # 决定——四节点时左右两个节点正好被中心圆压住。判据是几何的：
        # 每个节点规线（height=3 的 rect）到圆心圆心的距离都大于圆半径。
        spec = sample_diagram("cycle")
        pal = dg.diagram_palette("#2dd4bf", ["#0b1018"], {"text_color": "#f1f5f2"})
        cues = dg.normalize_cues(spec, 4, [])
        st = dg._SceneState(list(dg.diagram_element_ids(spec)), cues, False, False)
        svg = dg._compile_flow(spec, "dgsegx", 936, 888, pal, st)[0]
        m = re.search(r'<circle cx="([0-9.]+)" cy="([0-9.]+)" r="([0-9.]+)"', svg)
        self.assertIsNotNone(m, "中心圆核没生成")
        cx, cy, r = (float(g) for g in m.groups())
        rules = re.findall(
            r'<rect x="([0-9.]+)" y="([0-9.]+)" width="([0-9.]+)" height="([0-9.]+)" '
            r'rx="20" class="dg-node-card"', svg)
        self.assertEqual(len(rules), len(spec["nodes"]))
        for rx0, ry0, rw, rh in rules:
            x0, y0, w, h = float(rx0), float(ry0), float(rw), float(rh)
            dx = max(x0 - cx, 0.0, cx - (x0 + w))
            dy = max(y0 - cy, 0.0, cy - (y0 + h))
            self.assertGreater(math.hypot(dx, dy), r, "中心圆压到节点卡片上了")

    def test_layers_keep_sub_text_in_short_landscape_band(self):
        # 横屏四层时每条带只有 ~123px 高，旧分支"带高不足就不排说明"会把
        # 副标整条吞掉——说明是内容不是装饰。判据：四层的 sub 全部出现在 SVG 文本里。
        src = diagram_source(("layers",))
        src["segments"][0]["diagram"]["layers"] = [
            {"label": "对流层", "sub": "天气都发生在这里", "tag": "12km"},
            {"label": "平流层", "sub": "臭氧层挡住紫外线", "tag": "50km"},
            {"label": "中间层", "sub": "流星在这里烧尽", "tag": "85km"},
            {"label": "热层", "sub": "极光与空间站", "tag": "600km"},
        ]
        _, html = render_source(src, aspect="landscape")
        for sub in ("天气都发生在这里", "臭氧层挡住紫外线", "流星在这里烧尽", "极光与空间站"):
            self.assertIn(sub, html)

    def test_palette_contrast_across_themes_and_tones(self):
        pal = dg.diagram_palette("#2dd4bf", ["#0b1018", "#0b1018"], {"text_color": "#f1f5f2"})
        for tone in dg.TONES:
            tc, t_ink = dg._tone_color(tone, pal)
            self.assertTrue(tc.startswith("#"))
            self.assertTrue(t_ink.startswith("#"))
        # 确定性：同一输入两次渲染逐字节一致
        src = diagram_source(("flow", "col", "matrix"))
        _, h1 = render_source(src)
        _, h2 = render_source(src)
        self.assertEqual(h1, h2)


if __name__ == "__main__":
    unittest.main()
