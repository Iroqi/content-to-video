#!/usr/bin/env python3
"""爆款体检（scripts/audit.py）的契约：判据真的会响、也真的不误报。

这份体检只报不拦，所以测试要钉两个方向：
  1. 每条判词在对应症状出现时**必须报**（喂一份真的稿子，不是调内部函数）；
  2. 合格稿子**一条 warn 都不报**——否则它会退化成"每支片子都满屏建议"的噪音源，
     读的人第二次就不看了。
CLI 的行为也在本文件：--json 可被程序读、坏输入退 2、--strict 只在 warn 时退 5。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

import _helpers as H  # noqa: F401  仅副作用：把 scripts/ 放进 sys.path
import audit


def clean_source():
    """一份照着 references/viral.md 写的合格稿：四条记分卡应当全绿。"""
    return {
        "title": "冰为什么滑",
        "opening": "冰为什么这么滑？",
        "segments": [
            {"id": "seg1", "title": "预融层",
             "text": "真正的原因是表面有一层水。它在零下三度也存在。",
             "takeaway": "表面天生有一层水", "beats": ["亮出晶格与水层"]},
            {"id": "seg2", "title": "摩擦生热",
             "text": "摩擦生热让水膜变厚，摩擦系数下降一半。",
             "takeaway": "越滑越生热"},
        ],
        "closing": "所以冰滑不是压力，是它自己长出来的水。",
        "cta": "关注我看下期",
    }


def kinds(rep, level=None):
    return {v["kind"] for v in rep["verdicts"]
            if level is None or v["level"] == level}


def long_text(chars):
    """造一句恰好 chars 字的正文（以句号收尾）。"""
    body = "这是一段用来测试长度阈值的旁白内容" * 10
    return body[:chars - 1] + "。"


class AuditVerdicts(unittest.TestCase):
    def test_clean_script_has_no_warnings(self):
        rep = audit.analyze(clean_source())
        self.assertEqual(rep["schema_version"], audit.AUDIT_SCHEMA_VERSION)
        self.assertGreater(rep["estimated_seconds"], 0)
        self.assertEqual(rep["content_segments"], 2)
        self.assertNotIn("warn", kinds(rep), [v for v in rep["verdicts"]])
        self.assertTrue(all(v == "ok" or v == "hint"
                            for v in rep["scorecard"].values()))

    def test_long_first_sentence_is_flagged_as_hook_long(self):
        src = clean_source()
        src["opening"] = long_text(40) + "为什么？"
        rep = audit.analyze(src)
        self.assertIn("hook_long", kinds(rep, "warn"))
        self.assertEqual(rep["scorecard"]["hook"], "warn")

    def test_hook_weak_only_when_no_signal(self):
        no_signal = clean_source()
        no_signal["opening"] = "今天来讲一件平常的事。"
        self.assertIn("hook_weak", kinds(audit.analyze(no_signal)))
        self.assertNotIn("hook_weak", kinds(audit.analyze(clean_source())))

    def test_short_ending_sentence_is_flagged(self):
        src = clean_source()
        src["closing"] = "完了。"
        rep = audit.analyze(src)
        self.assertIn("ending_rushed", kinds(rep, "warn"))
        self.assertEqual(rep["scorecard"]["payoff"], "warn")

    def test_manifest_timings_used_and_stale_flagged(self):
        src = clean_source()
        blocks = audit._collect_blocks(src)
        manifest = {
            "gap": 0.4, "total_duration": 42.5,
            "segments": [{"id": b.id,
                          "sentences": [{"duration": 1.0} for _ in b.sentences]}
                         for b in blocks],
        }
        rep = audit.analyze(src, manifest)
        self.assertEqual(rep["timing_source"], "manifest")
        self.assertEqual(rep["estimated_seconds"], 42.5)
        self.assertNotIn("manifest_stale", kinds(rep))
        # 句数对不上：整份回退估算并点名陈旧，而不是半真半假地混着用
        manifest["segments"][1]["sentences"].append({"duration": 1.0})
        rep2 = audit.analyze(src, manifest)
        self.assertEqual(rep2["timing_source"], "estimated")
        self.assertIn("manifest_stale", kinds(rep2))

    def test_long_segment_without_beats_is_flagged_and_beats_silence_it(self):
        src = clean_source()
        src["segments"][1]["text"] = "。".join([long_text(28)] * 4)
        src["segments"][1]["text"] = src["segments"][1]["text"].rstrip("。") + "。"
        rep = audit.analyze(src)
        self.assertIn("long_segment_no_beats", kinds(rep))
        src["segments"][1]["beats"] = ["点亮水膜"]
        self.assertNotIn("long_segment_no_beats",
                         kinds(audit.analyze(src)))

    def test_uniform_slot_layout_is_flagged_and_canvas_silences_it(self):
        src = clean_source()
        src["segments"].append(
            {"id": "seg3", "title": "边界", "text": "零下三十度以下它又变涩。",
             "takeaway": "只在接近熔点时成立"})
        self.assertIn("low_visual_variety", kinds(audit.analyze(src)))
        src["segments"][0]["layout"] = "canvas"
        self.assertNotIn("low_visual_variety", kinds(audit.analyze(src)))

    def test_missing_evidence_fields_are_flagged(self):
        src = clean_source()
        for seg in src["segments"]:
            seg.pop("takeaway", None)
            seg["text"] = "它确实很滑。这一点很多人都知道。"
        src.pop("cta")
        src.pop("closing")
        rep = audit.analyze(src)
        got = kinds(rep)
        self.assertIn("no_concrete_facts", got)
        self.assertIn("no_cta", got)
        self.assertIn("no_closing", got)
        self.assertNotIn("missing_takeaway", got)   # 没有 closing 就不谈结尾清单

    def test_missing_takeaway_only_flagged_with_closing(self):
        src = clean_source()
        src["segments"][0].pop("takeaway")
        self.assertIn("missing_takeaway", kinds(audit.analyze(src)))

    def test_cover_no_title_when_first_segment_is_canvas_without_opening(self):
        src = clean_source()
        src.pop("opening")
        src["segments"][0]["layout"] = "canvas"
        self.assertIn("cover_no_title", kinds(audit.analyze(src)))

    def test_long_video_and_title_are_flagged(self):
        src = clean_source()
        src["title"] = "这是一个特别特别特别长的封面标题会让竖屏折行或降字号"
        blocks = audit._collect_blocks(src)
        manifest = {
            "gap": 0.4, "total_duration": 200.0,
            "segments": [{"id": b.id,
                          "sentences": [{"duration": 2.0} for _ in b.sentences]}
                         for b in blocks],
        }
        rep = audit.analyze(src, manifest)
        self.assertIn("long_video", kinds(rep))
        self.assertIn("title_long", kinds(rep))


class AuditCli(unittest.TestCase):
    CLI = os.path.join(H.SCRIPTS_DIR, "audit.py")

    def _run(self, *args):
        return subprocess.run([sys.executable, self.CLI] + list(args),
                              capture_output=True, text=True,
                              encoding="utf-8", errors="replace")

    def _write(self, data):
        td = tempfile.mkdtemp()
        self.addCleanup(lambda: os.path.isdir(td) and __import__("shutil").rmtree(td, ignore_errors=True))
        path = os.path.join(td, "segments_source.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        return path

    def test_json_output_is_machine_readable_and_strict_passes_clean(self):
        src = self._write(clean_source())
        proc = self._run("--source", src, "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        for key in ("schema_version", "timing_source", "estimated_seconds",
                    "scorecard", "verdicts", "metrics"):
            self.assertIn(key, data)
        strict = self._run("--source", src, "--strict")
        self.assertEqual(strict.returncode, 0, strict.stdout + strict.stderr)

    def test_strict_returns_5_only_on_warn_and_bad_source_returns_2(self):
        src = clean_source()
        src["closing"] = "完了。"
        proc = self._run("--source", self._write(src), "--strict")
        self.assertEqual(proc.returncode, 5, proc.stdout)
        bad = self._run("--source", os.path.join(H.SKILL_DIR, "不存在.json"))
        self.assertEqual(bad.returncode, 2)
        self.assertIn("[error]", bad.stderr)
        self.assertNotIn("Traceback", bad.stderr)

    def test_text_output_names_scorecard_and_verdicts(self):
        src = clean_source()
        src["closing"] = "完了。"
        proc = self._run("--source", self._write(src))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("爆款体检", proc.stdout)
        self.assertIn("ending_rushed", proc.stdout)


class ReferenceFactCheck(unittest.TestCase):
    """数字事实回查：默认不触发；给 reference 后只查带量纲/具体数字。"""

    def test_default_analyze_unchanged_without_reference(self):
        src = clean_source()
        src["segments"][0]["text"] += " 转化率提升 37.5%。"
        self.assertNotIn("ungrounded_number", kinds(audit.analyze(src)))

    def test_ungrounded_flagged_grounded_and_small_counts_pass(self):
        src = clean_source()
        src["segments"][0]["text"] += " 转化率提升 37.5%，前后试了 2 次，第 3 年上线，参与 2 人。"
        ref = "实验记录：转化率提升 12.5%，共 2 人参与，耗时 3 个月。"
        rep = audit.analyze(src, reference_text=ref)
        ungrounded = [v for v in rep["verdicts"] if v["kind"] == "ungrounded_number"]
        labels = [v["msg"] for v in ungrounded]
        self.assertTrue(any("37.5%" in m for m in labels), labels)
        self.assertFalse(any("2 人" in m or "2人" in m for m in labels), labels)
        self.assertEqual(len(ungrounded), 1, labels)
        self.assertEqual(rep["scorecard"]["proof"], "warn")

    def test_ratio_decimal_and_unit_conversion_grounding(self):
        src = clean_source()
        src["segments"][0]["text"] = "完成率是 50%，营收达到 3000 万元。"
        # 50% 对 0.5；3000 在参考「3000 万元」中原样出现。
        rep = audit.analyze(src, reference_text="转化率 0.5，营收 3000 万元。")
        self.assertNotIn("ungrounded_number", kinds(rep))

    def test_chinese_numerals_count_as_evidence_and_cross_match_reference(self):
        """中文数字与阿拉伯数字同一口径：不再误报「全篇没有数字」，
        400毫克 ↔ 四百毫克 / 三成 ↔ 30% 视为有出处，记错照样报。"""
        src = clean_source()
        src["segments"][0]["text"] = "健康成人每日不超过四百毫克，约三成人敏感。"
        src["segments"][1]["text"] = "摩擦生热让水膜变厚，摩擦系数下降一半。"
        rep = audit.analyze(src, reference_text="资料：每日 400 毫克，约 30% 的人敏感。")
        self.assertNotIn("no_concrete_facts", kinds(rep))
        self.assertNotIn("ungrounded_number", kinds(rep))
        wrong = audit.analyze(src, reference_text="资料：每日 500 毫克，约 50% 的人敏感。")
        flagged = [v["msg"] for v in wrong["verdicts"] if v["kind"] == "ungrounded_number"]
        self.assertTrue(any("四百毫克" in m for m in flagged), flagged)
        self.assertTrue(any("三成" in m for m in flagged), flagged)

    def test_cli_reference_and_strict_exit5_and_bad_path_exit2(self):
        src = clean_source()
        src["segments"][0]["text"] += " 营收达到 9800 万元。"
        src_path = os.path.join(tempfile.mkdtemp(), "s.json")
        with open(src_path, "w", encoding="utf-8") as f:
            json.dump(src, f, ensure_ascii=False)
        ref_path = src_path + ".ref.txt"
        with open(ref_path, "w", encoding="utf-8") as f:
            f.write("资料里写的是 1200 万元。")
        cli = os.path.join(H.SCRIPTS_DIR, "audit.py")

        def run(*extra):
            return subprocess.run([sys.executable, cli, "--source", src_path] + list(extra),
                                  capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")

        ok = run("--reference", ref_path, "--json")
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertIn("ungrounded_number", [v["kind"] for v in json.loads(ok.stdout)["verdicts"]])
        strict = run("--reference", ref_path, "--strict")
        self.assertEqual(strict.returncode, 5)
        bad = run("--reference", "/nonexistent/ref.txt")
        self.assertEqual(bad.returncode, 2)


if __name__ == "__main__":
    unittest.main()
