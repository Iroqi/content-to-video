#!/usr/bin/env python3
"""Auto-Viz（缺图槽位自动视觉中心）与 flow 节点幽灵轮廓的产物级契约。

服务一个决策问题：**缺图的内容段在渲染产物里到底是什么**。
判据全部落在真实产物上（HTML DOM、data-av-mode、GSAP 时间线字符串），
不 mock 渲染器内部函数：

  - 四种模式的触发边界（尤其 steps 必须带显式步骤词，防止普通观点段被抢成步骤）；
  - DOM 转义安全与两次生成逐字节确定性；
  - 时间线引用的每一个 #av-* 条目与内部进度条都真实存在于 DOM 中；
  - 显式 --slot-no-image 与已定稿配图都不被 Auto-Viz 抢走；
  - flow 节点卡在旁白未念到前保留幽灵轮廓（opacity 0.40），不再留出隐形黑洞。
"""
import contextlib
import io
import re
import unittest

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


class AutoVizModes(unittest.TestCase):
    def test_mode_routing_and_strict_step_markers(self):
        def _with_sents(text, sid):
            parts = [p + "。" for p in text.rstrip("。").split("。") if p]
            return _seg(text, sid, **{"sentences": [_sent(p, i) for i, p in enumerate(parts)]})

        m1, meta1 = av.build_auto_viz(
            _with_sents("首3秒流失率高达73%。画面长期停滞让观众失去耐心。数据不会撒谎。", "a"), "a")
        self.assertEqual(meta1["mode"], "stat")
        self.assertIn('data-av-mode="stat"', m1)
        self.assertIn("73", m1)

        _m2, meta2 = av.build_auto_viz(
            _with_sents("旧工具不是把字贴上去，而是照着稿子念。新系统让画面跟着叙事走。差距就在这里。", "b"), "b")
        self.assertEqual(meta2["mode"], "compare")

        _m3, meta3 = av.build_auto_viz(
            _with_sents("第一步先拆语义。第二步匹配版式。第三步绑定时间轴。第四步逐帧渲染。", "c"), "c")
        self.assertEqual(meta3["mode"], "steps")
        self.assertEqual(meta3["items"], 4)

        # 三句普通观点句：没有任何步骤标记，绝不能被凑成"推进路径"
        _m4, meta4 = av.build_auto_viz(
            _with_sents("注意力在同一时刻只有一个焦点。观众需要清楚知道该看哪里。杂乱装饰只会分散心神。", "d"), "d")
        self.assertEqual(meta4["mode"], "spotlight")

    def test_escapes_html_and_deterministic(self):
        seg = _seg('第一步识别<script>alert(1)</script>。第二步处理<img src=x onerror=evil>标签。'
                   '第三步保持"干净"文本。', title='<b>恶意标题</b>')
        sents = [_sent("第一步识别<script>alert(1)</script>。"),
                 _sent("第二步处理<img src=x onerror=evil>标签。", 1),
                 _sent('第三步保持"干净"文本。', 2)]
        seg["sentences"] = sents
        h1, m1 = av.build_auto_viz(seg, "x")
        h2, m2 = av.build_auto_viz(seg, "x")
        self.assertEqual((h1, m1), (h2, m2))
        self.assertNotIn("<script>", h1)
        self.assertNotIn("<img", h1)
        self.assertNotIn("alert(1)<", h1)
        # 标签名不整体残留为残缺尖括号（如 "识别<"）
        self.assertNotIn(">识别&lt;<", h1)
        self.assertNotRegex(h1, r"[\u4e00-\u9fff]&lt;")

    def _render(self, **kw):
        src = {
            "title": "测试整片", "opening": "开场钩子一句话。",
            "closing": "结尾一句话收束。",
            "segments": [
                _seg("前3秒流失率高达73%。画面停滞会赶走观众。视觉停滞就是元凶。", "seg-a"),
                _seg("旧方式不是贴字幕，而是动态重组。新方式让元素逐句生长。两者路线截然不同。", "seg-b"),
                _seg("第一步拆解句子。第二步抽取关系。第三步生成卡片。第四步点亮卡片。", "seg-c"),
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
        self.assertEqual(modes, ["stat", "compare", "steps", "spotlight"])
        # 每个时间线补间的 #av-* 目标 id 与条目内进度条在 DOM 里都存在
        for target in set(re.findall(r'tl\.(?:fromTo|to|from)\("(#av-[^"]+)"', html)):
            sel_id = re.search(r"#([\w-]+)", target).group(1)
            self.assertIn(f'id="{sel_id}"', html)
            if target.endswith(" .av-bar-fill"):
                item_id = sel_id.split(" ")[0]
                self.assertIn(f'id="{item_id}"', html)
        # 条目初态非全透明（未念 0.45 可见，句到点亮到 1），且 Auto-Viz 时间线无无限循环
        av_tl = "\n".join(ln for ln in html.splitlines() if "#av-" in ln)
        self.assertIn("opacity:0.45", av_tl)
        self.assertNotIn("repeat:-1", av_tl)
        # 短语长度预算：chip ≤9 字、卫星 ≤14 字，防止卡内孤字折行
        for txt in re.findall(r'class="av-chip-txt">([^<]+)<', html):
            self.assertLessEqual(len(txt), 9, txt)
        for txt in re.findall(r'class="av-sat-t">([^<]+)<', html):
            self.assertLessEqual(len(txt), 14, txt)

    def test_respects_slot_no_image_and_existing_image(self):
        default_html = self._render(images={})
        for sid in ("seg-a", "seg-b", "seg-c", "seg-d"):
            self.assertIn(f'id="av-{sid}"', default_html)
            self.assertNotIn(f'id="img-{sid}"', default_html)

        no_img = self._render(images={}, slot_no_image=True)
        self.assertNotIn("data-av-mode=", no_img)

        # 有图槽位的段落用真图，Auto-Viz 只接管其余缺图段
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
        # 卡片加宽到单链宽卡（不再只有 420px 的窄柱）
        widths = [float(w) for w in re.findall(r'width="([0-9.]+)"[^>]*class="dg-node-card"', html)]
        self.assertTrue(widths and all(w >= 600.0 for w in widths), widths)
        # 段首 tl.set 锚定幽灵初态；后续未点亮节点不会被补间回全透明 0
        self.assertIn(f'tl.set("#dg-fl-el-b",{{opacity:{dg.GHOST_NODE_OP:.2f}}}', html)
        self.assertIsNone(re.search(r'tl\.to\("#dg-fl-el-[bcd]",\{opacity:0\.00\b', html))
        # 轮到该节点时仍会提亮到 1.0
        for nid in ("b", "c", "d"):
            self.assertIn(f'tl.to("#dg-fl-el-{nid}",{{opacity:1.00', html)


if __name__ == "__main__":
    unittest.main()
