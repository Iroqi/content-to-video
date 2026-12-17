#!/usr/bin/env python3
"""能力接口的契约：目录可自校验、CLI 三件事（list / show / run）真的成立、文档表不漂。

能力目录（scripts/_capabilities.py）是「这个技能能做什么」的唯一真源；本文件守
三件事：
  1. 校验器不是摆设——喂一份改坏的目录，它必须逐条报出来；
  2. 目录里每条能力的入口脚本真实存在且 `--help` 能跑（不指向僵尸脚本）；
  3. references/capabilities.md 的表与目录逐行一致（id / 步 / 入口 / 文档），
     以及 `run` 真的把参数与退出码原样转交。
"""
import json
import os
import subprocess
import sys
import unittest

import _helpers as H  # noqa: F401  仅副作用：把 scripts/ 放进 sys.path
import _capabilities as C

CAP_CLI = os.path.join(H.SCRIPTS_DIR, "capability.py")


def _cli(*args):
    return subprocess.run([sys.executable, CAP_CLI] + list(args),
                          capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


class CapabilityCatalog(unittest.TestCase):
    def test_catalog_validates_clean(self):
        self.assertEqual(C.validate_catalog(), [])
        # 取舍列必须真的标得出来：目录是可用清单不是强制工序，tier 只有两档
        self.assertEqual(set(C.required_ids()) | set(C.optional_ids()), set(C.ids()))
        self.assertTrue(C.required_ids() and C.optional_ids())
        self.assertEqual(set(C.required_ids()) & set(C.optional_ids()), set())
        self.assertEqual(C.validate_catalog(C.catalog()), [])

    def test_validator_catches_broken_catalog(self):
        """反向验证：校验器必须会响，不能是永远绿的摆设。"""
        broken = C.catalog()
        broken[0]["inputs"] = ["不存在的产物"]
        broken[1]["entry"] = "scripts/不存在.py"
        broken[2]["stage"] = 9
        broken[3]["example"] = "python scripts/别的脚本.py"
        broken[4]["tier"] = "随便写"
        problems = "\n".join(C.validate_catalog(broken))
        self.assertIn("不存在的产物", problems)
        self.assertIn("scripts/不存在.py", problems)
        self.assertIn("stage", problems)
        self.assertIn(broken[3]["id"], problems)
        self.assertIn("example", problems)
        self.assertIn(broken[4]["id"], problems)   # tier 写坏也要点名
        self.assertIn("tier", problems)

    def test_every_entry_script_really_answers_help(self):
        for entry in sorted({c["entry"] for c in C.catalog()}):
            proc = subprocess.run(
                [sys.executable, os.path.join(H.SKILL_DIR, entry), "--help"],
                capture_output=True, text=True, encoding="utf-8", errors="replace")
            self.assertEqual(proc.returncode, 0,
                             "%s --help 退出码 %s：%s"
                             % (entry, proc.returncode, proc.stderr[-300:]))
            self.assertIn("usage", proc.stdout)


class CapabilityCli(unittest.TestCase):
    def test_list_json_is_machine_readable(self):
        proc = _cli("list", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["schema_version"], C.SCHEMA_VERSION)
        self.assertEqual(data["artifacts"], C.ARTIFACTS)
        self.assertEqual([c["id"] for c in data["capabilities"]], C.ids())
        for cap in data["capabilities"]:
            self.assertEqual(sorted(cap), sorted(C.KEYS))
        # --stage 是过滤，不是另一份目录：只留该步的能力
        data3 = json.loads(_cli("list", "--stage", "3", "--json").stdout)
        self.assertTrue(data3["capabilities"])
        self.assertTrue(all(c["stage"] == 3 for c in data3["capabilities"]))
        self.assertLess(len(data3["capabilities"]), len(data["capabilities"]))

    def test_show_json_round_trips_one_card(self):
        cap = C.get("tts.synthesize")
        proc = _cli("show", "tts.synthesize", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["capability"], cap)

    def test_show_text_carries_contract_fields(self):
        proc = _cli("show", "tts.synthesize")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for needle in ("tts.synthesize", "scripts/pipeline.py", "timing_manifest.json",
                       "退出码", "示例", "references/tts_pipeline.md"):
            self.assertIn(needle, proc.stdout)

    def test_long_tail_is_optional_not_mandatory(self):
        """目录是可用清单，不是强制工序：可选档必须真存在，且必经只留最少那几项。"""
        self.assertEqual(set(C.required_ids()),
                         {"script.check", "tts.synthesize", "html.build"})
        self.assertIn("look.perceive", C.optional_ids())
        self.assertIn("video.render", C.optional_ids())
        self.assertEqual(set(C.ids()), set(C.required_ids()) | set(C.optional_ids()))
        proc = _cli("list", "--tier", "optional", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["capabilities"])
        self.assertTrue(all(c["tier"] == "optional" for c in data["capabilities"]))
        # 文本清单里那一列要看得见取舍，不能只有 id 与摘要
        self.assertIn("取舍", _cli("list").stdout)
        self.assertIn("可选", _cli("list").stdout)

    def test_unknown_capability_is_a_human_error(self):
        proc = _cli("show", "nope.nope")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("未知能力", proc.stderr)
        self.assertIn("tts.synthesize", proc.stderr)  # 给出可用清单，不让人猜
        self.assertNotIn("Traceback", proc.stderr)

    def test_run_forwards_args_and_exit_code(self):
        ok = _cli("run", "svg.check", "--", "--help")
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertIn("usage", ok.stdout.lower())  # 由 check_svg.py 自己的 argparse 打出
        bad = _cli("run", "svg.check", "--", "--layout", "没有这个版式")
        self.assertEqual(bad.returncode, 2)        # 退出码原样透传
        self.assertIn("--layout", bad.stderr)


class CapabilityDocsInSync(unittest.TestCase):
    def test_capability_table_matches_registry(self):
        path = os.path.join(H.SKILL_DIR, "references", "capabilities.md")
        with open(path, encoding="utf-8") as f:
            rows = [ln.strip() for ln in f if ln.strip().startswith("| `")]
        got = {}
        for row in rows:
            cells = [c.strip() for c in row.strip("|").split("|")]
            got[cells[0].strip("`")] = {
                "stage": cells[1],
                "tier": cells[2],
                "entry": cells[5].strip("`"),
                "docs": [d.strip().strip("`") for d in cells[6].split("、")],
            }
        self.assertEqual(set(got), set(C.ids()))
        for cap in C.catalog():
            self.assertEqual(got[cap["id"]]["stage"], str(cap["stage"]), cap["id"])
            self.assertEqual(got[cap["id"]]["tier"],
                             "必经" if cap["tier"] == "required" else "可选",
                             cap["id"])
            self.assertEqual(got[cap["id"]]["entry"], cap["entry"], cap["id"])
            self.assertEqual(got[cap["id"]]["docs"], cap["docs"], cap["id"])

    def test_skill_md_says_use_or_bypass(self):
        """SKILL.md 必须说清「用则用，不用可以自己 vibe」——这是本层的设计意图。

        弱模型靠目录照做，强模型不被目录绑住；这句话一旦从入口文档消失，
        能力目录就退化成"强制工序"，调用方没有别的依据能判断哪些能跳过。
        """
        with open(os.path.join(H.SKILL_DIR, "SKILL.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("用则用，不用可以自己 vibe", text)
        self.assertIn("补强", text)
        self.assertIn("哪些能跳过", text)
        # 能力文档里有可跳过的那一节（不是只有表格）
        with open(os.path.join(H.SKILL_DIR, "references", "capabilities.md"),
                  encoding="utf-8") as f:
            doc = f.read()
        for needle in ("哪些必须、哪些可选", "可以自己 vibe 的地方",
                       "绕过编排", "自己写 SVG"):
            self.assertIn(needle, doc)

    def test_skill_md_routes_to_the_capability_doc(self):
        with open(os.path.join(H.SKILL_DIR, "SKILL.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("references/capabilities.md", text)
        self.assertIn("scripts/capability.py", text)


if __name__ == "__main__":
    unittest.main()
