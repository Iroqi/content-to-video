"""Story IR 编译器（scripts/_story.py 与 scripts/story.py）的产物级契约。

判据都落在产物上：编译后的 segments_source.json 能独立过 validate_segments_source，
images.json 能过 validate_images_json 且素材真落盘；容量超限不截字而是回退槽位并告警；
--strict-facts 在发现无出处数字时退出码 5 且磁盘上没有任何产物。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

import _helpers as H  # noqa: F401  副作用：把 scripts/ 放进 sys.path
from _images_schema import validate_images_json
from _source_schema import validate_segments_source
from _story import compile_story

CLI = os.path.join(H.SCRIPTS_DIR, "story.py")


def _base_ir(scenes, **top):
    ir = {"title": "测试片", "scenes": scenes}
    ir.update(top)
    return ir


class CompileMappings(unittest.TestCase):
    def test_flow_auto_ids_and_edge_reference_forms(self):
        src, imgs, warns = compile_story(_base_ir([{
            "id": "intro", "type": "flow", "title": "三步机制",
            "say": ["第一步先拆语义。", "第二步核对事实。"],
            "steps": ["拆语义", {"label": "核对事实", "sub": "对照原文"}, "出画面"],
            "edges": [[1, "核对事实"], {"from": "核对事实", "to": 3, "label": "确认"}],
        }]))
        seg = src["segments"][0]
        self.assertEqual(seg["id"], "seg-intro")
        self.assertEqual(seg["layout"], "diagram")
        self.assertEqual(seg["text"], "第一步先拆语义。第二步核对事实。")
        self.assertEqual([n["id"] for n in seg["diagram"]["nodes"]], ["n1", "n2", "n3"])
        self.assertEqual([(e["from"], e["to"]) for e in seg["diagram"]["edges"]],
                         [("n1", "n2"), ("n2", "n3")])
        self.assertEqual(imgs, {})
        self.assertEqual(warns, [])
        validate_segments_source(src)

    def test_chart_items_forms_and_highlight_label(self):
        src, _imgs, _w = compile_story(_base_ir([
            {"type": "chart", "say": "三季度分别是 12 万、18 万、25 万元。",
             "items": {"一季度": 12, "二季度": 18, "三季度": 25},
             "unit": "万元", "style": "col", "highlight": "三季度"},
            {"type": "chart", "say": "另外两组是 3 和 5。",
             "items": [["甲", 3], ["乙", 5]]},
        ]))
        d0 = src["segments"][0]["diagram"]
        self.assertEqual(d0["kind"], "chart")
        self.assertEqual(d0["highlight"], "i3")
        self.assertEqual(d0["items"][2]["value"], 25)
        self.assertEqual(src["segments"][1]["diagram"]["items"][0]["label"], "甲")
        validate_segments_source(src)

    def test_compare_blocks_and_overflow_fallback_keeps_full_text(self):
        long_left = "人工逐行核对每一个数据点再交叉确认三遍才肯交付"
        long_right = "机器自动交叉核对全部字段并保留原始出处记录"
        src, _imgs, warns = compile_story(_base_ir([
            {"type": "compare", "say": "不是更快，而是更少返工。",
             "left": "反复返工", "right": "一次做对"},
            {"type": "compare", "say": "旧做法是" + long_left + "，新做法是" + long_right + "。",
             "left": long_left, "right": long_right},
        ]))
        s0, s1 = src["segments"]
        self.assertEqual(s0["layout"], "blocks")
        self.assertEqual(s0["blocks"][0]["type"], "compare")
        self.assertNotIn("layout", s1, "超长对照且旁白已含全文时应退回槽位")
        self.assertIn("人工逐行核对", s1["text"])
        self.assertTrue(warns)
        validate_segments_source(src)
        with self.assertRaises(ValueError):
            compile_story(_base_ir([
                {"type": "compare", "say": "两种方案各有取舍。",
                 "left": long_left, "right": long_right}]))

    def test_stat_steps_points_statement_quote_canvas_routing(self):
        src, imgs, warns = compile_story(_base_ir([
            {"type": "stat", "say": "转化率提升了 37.5%。", "value": "37.5%", "label": "转化率提升"},
            {"type": "steps", "say": "先立项再评审。",
             "items": ["立项", "评审", "上线"]},
            {"type": "steps", "say": "先把原始需求逐条列清楚并且和相关负责人对齐背景之后再开始动手做，然后找相关负责人一起评审确认口径。",
             "items": ["先把原始需求逐条列清楚并且和相关负责人对齐背景之后再开始动手做", "然后找相关负责人一起评审确认口径"]},
            {"type": "points", "say": "记住三个要点。", "points": ["少即是多", "先跑通", "再优化"]},
            {"type": "statement", "say": "少返工才是真效率。", "statement": "少返工才是真效率"},
            {"type": "quote", "say": "他说过一句话。", "quote": "简单是终极的复杂", "by": "达·芬奇"},
            {"type": "canvas", "say": "这一页看整幅图。", "image": "wide.png"},
            {"type": "visual", "say": "这一句没有配图，走自动视觉。", "title": "自动视觉"},
        ], speakers=None))
        layouts = [s.get("layout") for s in src["segments"]]
        self.assertEqual(layouts, ["blocks", "blocks", None, "points", "statement", "blocks", "canvas", None])
        self.assertNotIn("blocks", src["segments"][2])
        self.assertEqual(len(imgs), 1)
        self.assertEqual(imgs["seg7"], "wide.png")
        self.assertTrue(any("steps" in w for w in warns))
        validate_segments_source(src)

    def test_missing_narration_unknown_type_and_bad_edge_raise_value_error(self):
        for bad in (
            {"type": "narrative", "title": "没旁白"},
            {"type": "flow", "say": "讲流程。", "steps": ["甲", "乙"], "edges": [[1, "不存在的节点"]]},
            {"type": "flwo", "say": "拼错类型。"},
        ):
            with self.assertRaises(ValueError):
                compile_story(_base_ir([bad]))

    def test_images_plan_carries_raw_path_without_copying(self):
        _src, imgs, _w = compile_story(_base_ir([
            {"type": "visual", "say": "看这张实拍。", "image": "photos/real.jpg"}]))
        self.assertEqual(imgs, {"seg1": "photos/real.jpg"})


class StoryCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def _write(self, name, obj):
        p = os.path.join(self.dir, name)
        with open(p, "w", encoding="utf-8") as f:
            if isinstance(obj, str):
                f.write(obj)
            else:
                json.dump(obj, f, ensure_ascii=False)
        return p

    def _run(self, *args):
        return subprocess.run([sys.executable, CLI] + list(args),
                              capture_output=True, text=True,
                              encoding="utf-8", errors="replace")

    def test_help_and_image_copy_and_dual_contract(self):
        help_proc = self._run("--help")
        self.assertEqual(help_proc.returncode, 0)
        self.assertIn("usage", help_proc.stdout)

        img_src = os.path.join(self.dir, "pic.png")
        with open(img_src, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\nfake")
        story = self._write("story.json", _base_ir([
            {"type": "visual", "title": "配图页", "say": "看这张图。", "image": "pic.png"},
            {"type": "narrative", "title": "无图页", "say": "这段没有图，走自动视觉。"},
        ]))
        proj = os.path.join(self.dir, "proj")
        out = os.path.join(self.dir, "out", "segments_source.json")
        proc = self._run("--story", story, "--out", out, "--project", proj, "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        summary = json.loads(proc.stdout)
        with open(out, encoding="utf-8") as f:
            src = validate_segments_source(json.load(f))
        self.assertEqual(len(src["segments"]), 2)
        with open(os.path.join(proj, "images.json"), encoding="utf-8") as f:
            images = validate_images_json(json.load(f))
        self.assertEqual(images, {"seg1": {"src": "images/seg1.png"}})
        self.assertTrue(os.path.isfile(os.path.join(proj, "images/seg1.png")))

    def test_strict_facts_exit5_writes_nothing_and_warn_only_still_outputs(self):
        story = self._write("story.json", _base_ir([
            {"type": "stat", "title": "读数", "say": "转化率提升 37.5%。",
             "value": "37.5%", "label": "转化率", "image": "pic.png"}]))
        self._write("pic.png", "not-a-real-png-but-copied-bytes")
        ref = self._write("ref.txt", "原始资料只写了转化率提升 12%。")
        out = os.path.join(self.dir, "source.json")
        proj = os.path.join(self.dir, "proj-strict")
        strict = self._run("--story", story, "--out", out, "--project", proj,
                           "--reference", ref, "--strict-facts")
        self.assertEqual(strict.returncode, 5, strict.stderr)
        self.assertFalse(os.path.exists(out), "strict 事实闸失败不得写 segments_source.json")
        self.assertFalse(os.path.exists(proj), "strict 事实闸失败不得复制素材")
        self.assertIn("37.5%", strict.stderr)

        non_strict = self._run("--story", story, "--out", out, "--project", proj,
                               "--reference", ref, "--json")
        self.assertEqual(non_strict.returncode, 0, non_strict.stderr)
        self.assertTrue(os.path.exists(out))
        self.assertEqual(len(json.loads(non_strict.stdout)["ungrounded_numbers"]), 1)

    def test_strict_facts_without_reference_is_param_error(self):
        story = self._write("story.json", _base_ir([{"type": "visual", "say": "一句话。"}]))
        out = os.path.join(self.dir, "s.json")
        proc = self._run("--story", story, "--out", out, "--strict-facts")
        self.assertEqual(proc.returncode, 2)
        self.assertFalse(os.path.exists(out))

    def test_missing_image_file_is_clean_error(self):
        story = self._write("story.json", _base_ir([
            {"type": "visual", "say": "配图没了。", "image": "missing.png"}]))
        proj = os.path.join(self.dir, "proj-missing")
        proc = self._run("--story", story, "--out", os.path.join(self.dir, "s.json"),
                         "--project", proj)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("配图文件不存在", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_grounded_numbers_from_reference_not_flagged(self):
        _src, _imgs, _w = compile_story(_base_ir([
            {"type": "stat", "say": "资料明确写了转化率提升 12.5%，耗时缩短 30%。",
             "value": "12.5%", "label": "转化率"}]))
        story = self._write("story.json", _base_ir([
            {"type": "stat", "say": "资料明确写了转化率提升 12.5%，耗时缩短 30%。",
             "value": "12.5%", "label": "转化率"}]))
        ref = self._write("ref.txt", "实验组转化率提升 12.5%，耗时缩短 30%。")
        out = os.path.join(self.dir, "ok.json")
        proc = self._run("--story", story, "--out", out, "--reference", ref, "--strict-facts")
        self.assertEqual(proc.returncode, 0, proc.stderr)
