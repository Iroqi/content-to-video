#!/usr/bin/env python3
"""场景块（scripts/_blocks.py，layout:"blocks"）的契约：块型校验、渲染、时间线。

场景块是「模板打散」的第二层：一页不再只能选一个固定版式，而是由 1–4 块
语义积木拼成。这里锁四件事：
  1. 块型注册表是唯一真源：未知块型/未知字段/超限文字在入口就被拒（不是渲染时崩）；
  2. 与版式双向绑定、不依赖配图（needs_image 豁免）；
  3. 渲染产物真的按块型出 DOM（五种块型各自的类名都出现），文本经过转义；
  4. 第 i 块绑到旁白第 i 个句子区间（不是手写 beats），块数=句子数时按句落位。
"""
import contextlib
import io
import unittest

import _helpers as H  # noqa: F401  仅副作用：把 scripts/ 放进 sys.path
import _blocks as BLK
import _segments as SEG
import _source_schema as SRC
from _manifest_schema import validate_timing_manifest


def bad(fn, arg, contains):
    with pytest_raises_value_error(contains):
        fn(arg)


class pytest_raises_value_error:
    """极简断言上下文：ValueError 且消息里含 contains（不引入 pytest）。"""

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
            raise AssertionError(
                f"报错信息里没有 {self.contains!r}：{exc}")
        return True


def blocks_source():
    """一份三页积木稿：stat+quote、steps+bullets、compare 各一页。"""
    return {
        "title": "为什么这一步留不住人",
        "segments": [
            {"id": "seg1", "title": "前三秒决定一切", "kicker": "钩子",
             "layout": "blocks",
             "blocks": [
                 {"type": "stat", "value": "73%", "label": "第三秒还在看的人"},
                 {"type": "quote", "text": "观众不是没耐心，是没理由留下。",
                  "by": "创作者手记"},
             ],
             "text": "第一句抛出问题。第二句给出证据。第三句收个尾。"},
            {"id": "seg2", "title": "爆款结构只有三步", "layout": "blocks",
             "blocks": [
                 {"type": "steps", "items": ["抛问题", "给证据", "收结论"]},
                 {"type": "bullets", "items": ["开头先给冲突", "每十五秒换画面"]},
             ],
             "text": "第一步抛问题。第二步给证据。第三步收结论。"},
            {"id": "seg3", "title": "模板和爆款的区别", "layout": "blocks",
             "blocks": [
                 {"type": "compare",
                  "left": {"label": "模板", "text": "先介绍背景"},
                  "right": {"label": "爆款", "text": "先给冲突"}},
             ],
             "text": "模板先介绍背景。爆款先给冲突。"},
        ],
        "closing": "记住这三步。",
        "cta": "关注我",
    }


class BlockContracts(unittest.TestCase):
    """块型校验：注册表收口 + 字段/字数上限 + 与版式双向绑定。"""

    def test_blocks_layout_needs_no_image(self):
        self.assertFalse(SEG.needs_image({"id": "seg1", "layout": "blocks"}))
        self.assertTrue(SEG.needs_image({"id": "seg1"}))
        self.assertIn("blocks", SEG.NO_SLOT_LAYOUTS)
        self.assertIn("blocks", SEG.CONTENT_ONLY_LAYOUTS)

    def test_blocks_field_is_bound_to_blocks_layout(self):
        s = blocks_source()
        s["segments"][0].pop("blocks")
        bad(SRC.validate_segments_source, s, contains="blocks")
        s = blocks_source()
        s["segments"][0].pop("layout")
        bad(SRC.validate_segments_source, s, contains="blocks")
        # opening_layout 不接受 blocks（只有结构性页自己的版式能写在顶层）
        s = blocks_source()
        s["opening_layout"] = "blocks"
        s["opening"] = "开场一句话。"
        bad(SRC.validate_segments_source, s, contains="blocks")

    def test_unknown_block_type_and_unknown_key_are_rejected(self):
        s = blocks_source()
        s["segments"][0]["blocks"] = [{"type": "chart", "value": "73%"}]
        bad(SRC.validate_segments_source, s, contains="块型")
        s = blocks_source()
        s["segments"][0]["blocks"] = [
            {"type": "stat", "value": "73%", "title": "错的键"}]
        bad(SRC.validate_segments_source, s, contains="未知")

    def test_block_field_limits_are_enforced(self):
        s = blocks_source()
        s["segments"][0]["blocks"] = [
            {"type": "stat", "value": "1", "label": "一"}] * (BLK.BLOCKS_MAX + 1)
        bad(SRC.validate_segments_source, s, contains="超过上限")
        s = blocks_source()
        s["segments"][0]["blocks"][0] = {
            "type": "stat", "value": "1" * (BLK.STAT_VALUE_MAX + 1), "label": "x"}
        bad(SRC.validate_segments_source, s, contains="超过上限")
        s = blocks_source()
        s["segments"][0]["blocks"][0] = {
            "type": "quote", "text": "有分号；的两句话"}
        bad(SRC.validate_segments_source, s, contains="分号")
        s = blocks_source()
        s["segments"][1]["blocks"][0] = {
            "type": "steps", "items": ["只有一步"]}
        bad(SRC.validate_segments_source, s, contains="2–4")
        s = blocks_source()
        s["segments"][2]["blocks"][0] = {
            "type": "compare", "left": {"label": "模板", "text": "正"},
            "right": {"label": "爆款"}}
        bad(SRC.validate_segments_source, s, contains="text")

    def test_blocks_survive_source_to_manifest(self):
        from build_from_structured import build_parts
        _speech, segments = build_parts(blocks_source())
        self.assertEqual(len(segments[0]["blocks"]), 2)
        m = H.make_manifest(source=blocks_source(), dur=2.0)
        seg = m["segments"][0]
        self.assertEqual(seg["blocks"][0], {
            "type": "stat", "value": "73%", "label": "第三秒还在看的人"})
        validate_timing_manifest(m)
        from pipeline import PASSTHROUGH_SEG_KEYS
        self.assertIn("blocks", PASSTHROUGH_SEG_KEYS)
        # manifest 侧同一套双向绑定（手写 manifest 也不能漏字段）
        m["segments"][0].pop("blocks")
        bad(validate_timing_manifest, m, contains="blocks")


class BlockRender(unittest.TestCase):
    """渲染后果：五种块型各自的 DOM、转义、按句绑定的时间线。"""

    def _render(self, source=None, dur=3.0):
        from html_renderer import generate_html
        m = H.make_manifest(source=source or blocks_source(), dur=dur)
        with contextlib.redirect_stderr(io.StringIO()):
            return generate_html(m, "audio/combined.wav",
                                 images=H.sample_images(m),
                                 aspect="portrait", theme="dark")

    def test_all_block_types_render_their_dom(self):
        html = self._render()
        self.assertEqual(html.count("blocks-card"), 3)
        for cls in ("blk-stat-value", "blk-quote-text", "blk-step-text",
                    "blk-bullet-text", "blk-cmp-label", "blk-cmp-vs"):
            self.assertIn(cls, html)
        # 一页两块 → 两个 .block-item 子项
        self.assertEqual(html.count('class="block-item'), 5)

    def test_block_text_is_escaped(self):
        s = blocks_source()
        s["segments"][2]["blocks"][0]["left"]["text"] = "<b>转义</b>"
        html = self._render(s)
        self.assertNotIn("<b>转义</b>", html)
        self.assertIn("&lt;b&gt;转义&lt;/b&gt;", html)

    def test_blocks_enter_on_their_sentence(self):
        """第 i 块锚在第 i 个句子的起点（块数 2、句子 3 → 第 0 / 1 句区间）。"""
        from html_renderer import generate_html
        m = H.make_manifest(source=blocks_source(), dur=3.0)
        with contextlib.redirect_stderr(io.StringIO()):
            html = generate_html(m, "audio/combined.wav",
                                 images=H.sample_images(m),
                                 aspect="portrait", theme="dark")
        seg = m["segments"][0]
        self.assertEqual(len(seg["sentences"]), 3)
        self.assertIn('#seg1 .block-item:nth-child(1)', html)
        self.assertIn('#seg1 .block-item:nth-child(2)', html)
        # 第 1 块（index 1）落在第 1 句的发声区间附近（词/标签匹配或句开口兜底）
        import re as _re
        m_ts = _re.search(r'#seg1 \.block-item:nth-child\(2\)",\{opacity:0\.42,y:20,'
                          r'duration:0\.45,ease:"power3\.out"\},([0-9.]+)', html)
        self.assertIsNotNone(m_ts)
        t_got = float(m_ts.group(1))
        s1_t0 = float(seg["sentences"][1]["start_time"])
        s2_t0 = float(seg["sentences"][2]["start_time"])
        self.assertTrue(s1_t0 - 0.05 <= t_got < s2_t0, (t_got, s1_t0, s2_t0))


if __name__ == "__main__":
    unittest.main()
