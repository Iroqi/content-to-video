#!/usr/bin/env python3
"""路由表的契约：每条路由指向的标题真的存在、查询真的能搜到、缺口真的会漏。

路由表（scripts/_routes.py）是「症状 → 文档节」的唯一真源；本文件守四件事：
  1. 表本身能自校验（键集封闭、doc 存在、heading 真在文档里）；
  2. 校验器会响——喂一条写坏的，必须逐条点出来，不能是永远绿的摆设；
  3. 查询真的能搜到：给几个症状词，第一个命中就是那条路由（不是"能返回点东西"）；
  4. --gaps 真的会漏：没人指到的 .md 标题必须出现在缺口里。
"""
import json
import os
import subprocess
import sys
import unittest

import _helpers as H  # noqa: F401  仅副作用：把 scripts/ 放进 sys.path
import _routes as R

LOOKUP = os.path.join(H.SCRIPTS_DIR, "lookup.py")


def _cli(*args):
    return subprocess.run([sys.executable, LOOKUP] + list(args),
                          capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


class RouteTable(unittest.TestCase):
    def test_table_validates_clean(self):
        self.assertEqual(R.validate_routes(), [])
        # id 唯一、必有 required/optional 那一列之外的基本面
        self.assertEqual(len(R.route_ids()), len(set(R.route_ids())))
        self.assertTrue(all(r["stage"] in (1, 2, 3, 4) for r in R.ROUTES))
        self.assertTrue(all(r["level"] in R.LEVELS for r in R.ROUTES))

    def test_validator_catches_broken_routes(self):
        """反向验证：每条坏法都必须被点名，而不是静默通过。"""
        broken = [dict(r) for r in R.ROUTES[:4]]
        broken[0]["heading"] = "这一节根本不存在"
        broken[1]["doc"] = "references/不存在.md"
        broken[2]["stage"] = 9
        broken[3]["keywords"] = []
        extra = dict(broken[0]); extra["随便写的键"] = 1; extra["id"] = "x.extra"
        broken.append(extra)
        problems = "\n".join(R.validate_routes(broken))
        self.assertIn("这一节根本不存在", problems)
        self.assertIn("references/不存在.md", problems)
        self.assertIn("stage", problems)
        self.assertIn("keywords", problems)
        self.assertIn("随便写的键", problems)

    def test_query_finds_the_route_you_mean(self):
        cases = {
            "画面空": "fix.svg",
            "这一页太空": "img.canvas.density",
            "字幕太长": "write.length",
            "换页没东西": "fix.perceive",
            "渲染太慢": "out.perf",
            "有没有生图": "img.gen",
        }
        for q, want in cases.items():
            with self.subTest(q=q):
                p = _cli("--json", q)
                self.assertEqual(p.returncode, 0, p.stderr)
                rows = json.loads(p.stdout)
                self.assertTrue(rows, "「%s」没搜到任何路由" % q)
                self.assertEqual(rows[0]["id"], want,
                                 "「%s」第一条是 %s，不是 %s"
                                 % (q, rows[0]["id"], want))

    def test_gaps_lists_unrouted_sections(self):
        p = _cli("--gaps", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        gaps = json.loads(p.stdout)
        self.assertTrue(gaps)
        heads = {(g["doc"], g["heading"]) for g in gaps}
        # 一个明确没被路由到的（canvas.md 的「不铺满幅底」）
        self.assertIn(("references/canvas.md", "不铺满幅底"), heads)

    def test_cli_is_wired_into_all_three_gate_lists(self):
        """三道门禁清单（文件 / CI / README）都认这道闸，且 README 道数跟着改。"""
        import check_docs as D
        files = D._gate_files()
        self.assertIn("check_routes.py", files)
        ci = D._read(D.GATE_CI)
        rd = D._read(D.GATE_DOC)
        self.assertIn("python tests/check_routes.py", ci)
        self.assertIn("python tests/check_routes.py", rd)
        self.assertEqual(D.gate_lists(), [])

    def test_json_list_shape_and_stage_filter(self):
        p = _cli("--list", "--stage", "2", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        rows = json.loads(p.stdout)
        self.assertTrue(rows)
        self.assertTrue(all(r["stage"] == 2 for r in rows))
        self.assertTrue(all(r["doc"].startswith("references/") for r in rows))
        # 文本模式带「字节」成本
        p2 = _cli("字幕")
        self.assertEqual(p2.returncode, 0)
        self.assertIn("字节", p2.stdout)


if __name__ == "__main__":
    unittest.main()
