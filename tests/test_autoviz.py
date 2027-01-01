#!/usr/bin/env python3
"""Auto-Viz 视觉诚实契约与 flow 节点幽灵轮廓的产物级测试。

锁定第一性原理重写后的边界：
  - 否定句绝不剥掉「不是」：reframe 左栏必须显式带「不是」，读者/DOM 都读不反；
  - 普通「但 / 而 / 从…到…」不误判为 compare；compare 只认显式带空格的 vs；
  - 年份、序号不当 KPI 大数字；stat 只收带量纲读数且不画假量程表盘；
  - steps 保留完整子句，普通无步骤词句子退回完整观点句，不硬截短语；
  - 律动只来自母带 WAV 的真实波形与句子点亮，产物里没有任何 .av-eq 假频谱；
  - 字幕容器统一带 data-track-kind="captions"（豁免官方按英文分词的 line_unread）。
"""
import contextlib
import io
import math
import os
import re
import struct
import tempfile
import unittest
import wave

import _helpers as H  # noqa: F401  副作用：把 scripts/ 放进 sys.path
import _autoviz as av
import _diagram as dg
from html_renderer import generate_html


def _seg(text, sid="s1", title="段落标题", tagline="一句副标", **extra):
    d = {"id": sid, "title": title, "tagline": tagline, "text": text}
    d.update(extra)
    return d


def _sent(text, i=0):
    return {"index": i, "text": text, "start_time": float(i * 4), "duration": 3.6}


def _with_sents(text, sid="s1", **extra):
    parts = [p + "。" for p in text.rstrip("。").split("。") if p]
    return _seg(text, sid, sentences=[_sent(p, i) for i, p in enumerate(parts)], **extra)


class AutoVizHonesty(unittest.TestCase):
    def test_negation_is_never_stripped_and_dial_gone(self):
        seg = _with_sents("真正的问题不是因为你做得更快，而是因为你不再为切换付出代价。", "neg")
        html, meta = av.build_auto_viz(seg, "neg")
        self.assertEqual(meta["mode"], "reframe")
        self.assertIn("不是因为你做得更快", html)
        self.assertIn("而是因为你不再为切换付出代价", html)
        self.assertNotIn("av-dial", html)
        self.assertNotIn("av-eq", html)

    def test_ordinary_adversative_and_from_to_are_not_compare(self):
        for text in (
            "旧方法把字贴上去，但新系统让画面跟着叙事走。",
            "从同时推进五个项目，到只保留两个核心项目。",
            "旧工具不是把字贴上去，而是照着稿子念。",
        ):
            html, meta = av.build_auto_viz(_with_sents(text), "c")
            if text.startswith("旧工具不是"):
                self.assertEqual(meta["mode"], "reframe")
                continue
            self.assertNotEqual(meta["mode"], "compare", text)
            self.assertNotEqual(meta["mode"], "reframe", text)

    def test_compare_requires_explicit_spaced_vs(self):
        html, meta = av.build_auto_viz(
            _with_sents("手工作坊 vs 自动化产线，差距在稳定交付。手写方案 vs 模板拼装。"), "vs")
        self.assertEqual(meta["mode"], "compare")
        self.assertIn("手工作坊", html)
        self.assertIn("自动化产线", html)
        self.assertEqual(meta["items"], 2)

    def test_years_and_ordinals_are_not_stats_but_real_units_are(self):
        _h, m_year = av.build_auto_viz(_with_sents("2026 年是转型的分水岭，值得记住。"), "y")
        self.assertNotEqual(m_year["mode"], "stat")
        _h, m_ord = av.build_auto_viz(_with_sents("这是第 3 次尝试，仍然值得复盘。"), "o")
        self.assertNotEqual(m_ord["mode"], "stat")
        html, m_pct = av.build_auto_viz(_with_sents("首3秒流失率高达73%，画面停滞会赶走观众。"), "p")
        self.assertEqual(m_pct["mode"], "stat")
        self.assertIn("73", html)
        self.assertIn('class="av-stat-sentence">段落标题<', html)  # 副标用段标题，不重复整句

    def test_chinese_numerals_drive_honest_stat_and_approx_skipped(self):
        """口播稿里的「三百毫升 / 六成」与 37.5% 同属带量纲读数：该上大数字卡；
        近似写法（二十多亿）不按精确数字上墙；卡片根带官方重叠豁免标记。"""
        html, meta = av.build_auto_viz(_with_sents("呼吸排水约三百毫升，排尿约一点五升。"), "zh1")
        self.assertEqual(meta["mode"], "stat")
        self.assertIn("300", html)
        self.assertIn("毫升", html)
        _h2, m2 = av.build_auto_viz(_with_sents("大约六成人对咖啡因敏感。"), "zh2")
        self.assertEqual(m2["mode"], "stat")
        html2, _ = av.build_auto_viz(_with_sents("大约六成人对咖啡因敏感。"), "zh2")
        self.assertIn(">60<", html2)
        self.assertIn("%", html2)
        _h3, m3 = av.build_auto_viz(_with_sents("全球每天喝掉二十多亿杯咖啡。"), "zh3")
        self.assertNotEqual(m3["mode"], "stat")   # 近似读数不上大数字卡
        self.assertIn('data-layout-allow-overlap', html)
        # 进度柔光带：DOM 与时间线成对出现（有限遍，不是 repeat:-1）
        self.assertIn('class="av-sweep-band"', html)
        full = AutoVizIntegration()._render(images={})
        sweep_lines = [ln for ln in full.splitlines()
                       if ".av-sweep-band" in ln and ln.lstrip().startswith("tl.")]
        self.assertTrue(sweep_lines)
        self.assertIn("repeat:", sweep_lines[0])
        self.assertNotIn("repeat:-1", sweep_lines[0])

    def test_steps_keep_full_clauses_and_fallback_is_full_sentence(self):
        seg = _with_sents("第一步拆解语义单元。第二步匹配视觉版式。第三步绑定时间轴。第四步逐帧渲染出片。")
        html, meta = av.build_auto_viz(seg, "st")
        self.assertEqual(meta["mode"], "steps")
        self.assertIn("拆解语义单元", html)
        self.assertIn("逐帧渲染出片", html)
        # 无显式步骤词 → spotlight 短语卡：完整句按逗号拆成两张卡组（子句一字不丢、
        # 不重复印成底部字幕的整段），按念到顺序点亮
        seg2 = _with_sents("注意力在同一时刻只有一个焦点，观众需要清楚知道该看哪里。")
        html2, meta2 = av.build_auto_viz(seg2, "sp")
        self.assertEqual(meta2["mode"], "spotlight")
        self.assertIn("注意力在同一时刻只有一个焦点", html2)
        self.assertIn("观众需要清楚知道该看哪里", html2)
        self.assertEqual(meta2["items"], 2)
        self.assertFalse(meta2["has_bar"])
        # 句中序词（冒号后「先…再…然后…最后」）也能识别成完整步骤卡
        seg3 = _with_sents("真正好的链路只有四步：先理解信源，再拆出逻辑，然后生成结构，最后对齐人声。")
        html3, meta3 = av.build_auto_viz(seg3, "st2")
        self.assertEqual(meta3["mode"], "steps")
        self.assertEqual(meta3["item_texts"],
                         ["理解信源", "拆出逻辑", "生成结构", "对齐人声"])
        self.assertIn("av-step-no", html3)
        # 强量纲 KPI（65%）不被后句的「不是…而是…」抢走；reframe 侧标忠实不编造
        seg4 = _with_sents("数据很残酷：65% 的观众会在前三秒划走。留住他们的不是花哨转场，而是信息密度。")
        _h4, m4 = av.build_auto_viz(seg4, "st3")
        self.assertEqual(m4["mode"], "stat")
        h5, m5 = av.build_auto_viz(
            _with_sents("效率不是因为你做得更快，而是因为你不再为切换付出代价。"), "rf")
        self.assertEqual(m5["mode"], "reframe")
        self.assertNotIn("旧认知 · 被否定", h5)
        self.assertNotIn("新结论 · 推荐", h5)

    def test_steps_long_clause_not_hard_truncated(self):
        long_clause = "把所有分散在十几个群里的需求整理成一张优先级明确的公共清单"  # 32 字，完整保留
        html, meta = av.build_auto_viz(
            _with_sents(f"第一步，{long_clause}。第二步，评审。第三步，发布。"), "lg")
        self.assertEqual(meta["mode"], "steps")
        self.assertIn(long_clause, html)
        # 超过 40 字的子句绝不硬切进步骤卡 → 退回完整观点句
        huge = "在复杂项目里如果一开始就没有统一的目标和边界条件后面再多的加班和协调也很难把结果拉回正轨"
        _h2, m2 = av.build_auto_viz(
            _with_sents(f"第一步，{huge}。第二步，评审。第三步，发布。"), "hg")
        self.assertNotEqual(m2["mode"], "steps")

    def test_escapes_html_and_deterministic(self):
        seg = _seg('第一步识别恶意脚本注入。第二步处理<img src=x onerror=evil>标签。'
                   '第三步保持"干净"文本。', title='<b>恶意标题</b>')
        seg["sentences"] = [
            _sent("第一步识别恶意<script>alert(1)</script>脚本注入。"),
            _sent("第二步处理<img src=x onerror=evil>标签。", 1),
            _sent('第三步保持"干净"文本。', 2)]
        h1, m1 = av.build_auto_viz(seg, "x")
        h2, m2 = av.build_auto_viz(seg, "x")
        self.assertEqual((h1, m1), (h2, m2))
        self.assertNotIn("<script>", h1)
        self.assertNotIn("<img", h1)
        self.assertNotIn("onerror=evil>", h1)
        self.assertNotRegex(h1, r"[\u4e00-\u9fff]&lt;")


class AutoVizWaveform(unittest.TestCase):
    def _write_wav(self, path, rate=24000):
        # 前 4 秒安静（低幅 500Hz 小信号），后 4 秒响亮（高幅 800Hz 信号）
        frames = bytearray()
        for i in range(rate * 8):
            t = i / rate
            amp = 800 if t < 4.0 else 18000
            frames += struct.pack("<h", int(amp * math.sin(2 * math.pi * 500 * t)))
        with wave.open(path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(rate)
            wf.writeframes(bytes(frames))

    def test_waveform_reflects_real_loudness_envelope(self):
        with tempfile.TemporaryDirectory() as d:
            wav = os.path.join(d, "combined.wav")
            self._write_wav(wav)
            manifest = {
                "combined_audio": wav,
                "segments": [{
                    "id": "s1",
                    "sentences": [
                        {"text": "前半句较轻。", "start_time": 0.0, "duration": 4.0},
                        {"text": "后半句很响。", "start_time": 4.0, "duration": 4.0},
                    ],
                }],
            }
            waves = av.compute_segment_waveforms(manifest)
            self.assertIn("s1", waves)
            peaks = waves["s1"]
            self.assertEqual(len(peaks), av.WAVE_BARS)
            q1 = sum(peaks[:16]) / 16
            q4 = sum(peaks[48:]) / 16
            self.assertGreater(q4, q1 * 3, f"后段响度应显著高于前段：q1={q1:.3f} q4={q4:.3f}")
            # 峰值与 DOM + GSAP 目标一一对应
            seg = _with_sents("前半句较轻。后半句很响。", "s1")
            html, meta = av.build_auto_viz(seg, "s1", peaks=peaks)
            self.assertEqual(meta["wave"], av.WAVE_BARS)
            self.assertIn('class="av-wave-live"', html)
            self.assertIn('id="av-s1-waveclip-rect"', html)
            self.assertIn('id="av-s1-waveplay"', html)

    def test_missing_or_silent_audio_returns_no_waveform(self):
        self.assertEqual(av.compute_segment_waveforms({"combined_audio": "/nonexistent/x.wav"}), {})
        with tempfile.TemporaryDirectory() as d:
            wav = os.path.join(d, "silence.wav")
            with wave.open(wav, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(8000)
                wf.writeframes(b"\x00\x00" * 8000)
            manifest = {"combined_audio": wav,
                        "segments": [{"id": "s", "sentences": [{"start_time": 0, "duration": 1}]}]}
            self.assertEqual(av.compute_segment_waveforms(manifest), {})


class AutoVizIntegration(unittest.TestCase):
    def _render(self, **kw):
        src = {
            "title": "测试整片", "opening": "开场钩子一句话。",
            "closing": "结尾一句话收束。",
            "segments": [
                _seg("前3秒流失率高达73%。画面停滞会赶走观众。", "seg-a"),
                _seg("效率不是因为你做得更快，而是因为你不再为切换付出代价。", "seg-b"),
                _seg("第一步拆解句子。第二步抽取关系。第三步生成卡片。", "seg-c"),
                _seg("好画面要有明确主角。观众只看当前这一句。层次清晰才记得住。", "seg-d"),
            ],
        }
        m = H.make_manifest(source=src)
        with contextlib.redirect_stderr(io.StringIO()):
            html = generate_html(m, "audio/combined.wav", aspect="portrait", theme="dark", **kw)
        return html

    def test_full_html_dom_and_timeline_targets_exist(self):
        html = self._render(images={})
        modes = re.findall(r'data-av-mode="([^"]+)"', html)
        self.assertEqual(modes, ["stat", "reframe", "steps", "spotlight"])
        self.assertNotIn("av-eq", html)
        targets = re.findall(r'tl\.(?:fromTo|to|from)\("(#av-[^"]+)"', html)
        for target in set(targets):
            sel_id = re.search(r"#([\w-]+)", target).group(1)
            self.assertIn(f'id="{sel_id}"', html)
        # 进度条补间只指向真实渲染了 .av-bar-fill 的条目（短语卡组/对照改写卡不排死补间）
        bar_targets = [t for t in targets if t.endswith(".av-bar-fill")]
        self.assertEqual(len(bar_targets), html.count('class="av-bar-fill"'))
        av_tl = "\n".join(ln for ln in html.splitlines() if "#av-" in ln)
        self.assertIn("opacity:0.45", av_tl)
        self.assertNotIn("repeat:-1", av_tl)
        # 所有字幕轨（verse）带官方 captions 标记，豁免按英文分词的 line_unread 误判
        verse_roots = re.findall(r'<div class="verse"[^>]*>', html)
        self.assertTrue(verse_roots)
        for tag in verse_roots:
            self.assertIn('data-track-kind="captions"', tag)

    def test_respects_slot_no_image_and_existing_image(self):
        default_html = self._render(images={})
        for sid in ("seg-a", "seg-b", "seg-c", "seg-d"):
            self.assertIn(f'id="av-{sid}"', default_html)
            self.assertNotIn(f'id="img-{sid}"', default_html)

        no_img = self._render(images={}, slot_no_image=True)
        self.assertNotIn("data-av-mode=", no_img)

        partial = self._render(images={"seg-a": {"src": "images/seg-a.svg"}})
        self.assertNotIn('id="av-seg-a"', partial)
        self.assertIn('id="img-seg-a"', partial)
        self.assertIn('id="av-seg-b"', partial)


class FlowGhostOutline(unittest.TestCase):
    def test_flow_nodes_keep_ghost_outline_before_sentence(self):
        src = {
            "title": "链路片", "opening": "开场一句。",
            "closing": "收束一句。",
            "segments": [{
                "id": "fl", "title": "编译链路", "layout": "diagram",
                "diagram": {
                    "kind": "flow",
                    "nodes": [{"id": n, "label": lbl} for n, lbl in
                              (("a", "语义拆解"), ("b", "版式路由"), ("c", "时间编排"), ("d", "逐帧渲染"))],
                    "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"},
                              {"from": "c", "to": "d"}],
                },
                "text": "先拆解语义单元。再匹配视觉路由。然后绑定时间轴。最后逐帧渲染出片。",
            }],
        }
        m = H.make_manifest(source=src)
        with contextlib.redirect_stderr(io.StringIO()):
            html = generate_html(m, "audio/combined.wav", aspect="portrait")
        ops = dict(re.findall(r'<g id="dg-fl-el-([abcd])" opacity="([0-9.]+)">', html))
        self.assertEqual(len(ops), 4)
        self.assertAlmostEqual(float(ops["a"]), 1.0)
        for nid in ("b", "c", "d"):
            self.assertAlmostEqual(float(ops[nid]), dg.GHOST_NODE_OP)
        widths = [float(w) for w in re.findall(r'width="([0-9.]+)"[^>]*class="dg-node-card"', html)]
        self.assertTrue(widths and all(w >= 600.0 for w in widths), widths)
        self.assertIn(f'tl.set("#dg-fl-el-b",{{opacity:{dg.GHOST_NODE_OP:.2f}}}', html)
        self.assertIsNone(re.search(r'tl\.to\("#dg-fl-el-[bcd]",\{opacity:0\.00\b', html))
        for nid in ("b", "c", "d"):
            self.assertIn(f'tl.to("#dg-fl-el-{nid}",{{opacity:1.00', html)


if __name__ == "__main__":
    unittest.main()
