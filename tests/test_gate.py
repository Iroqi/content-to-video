#!/usr/bin/env python3
"""交付验收的契约：一张登记表 + 四个门禁的判词能被拼成同一张表。

`scripts/_gate.py` 是「我这份东西过没过、差在哪」的唯一真源：8 条检查、
4 套 profile、一条统一的判词 {id, level, msg, where}。本文件守五件事：
  1. 表本身可自校验；校验器喂坏数据必须逐条点出来（不是永远绿）；
  2. `resolve` 二选一，未知 id / 未知 profile 必须报错；
  3. `aggregate` 的计数与顺序稳定（输出要能被 diff）；
  4. CLI 三个问题真的人能答：`--list` / `--profiles` / 跑一遍拿判词；
  5. **hard 才拦**：源稿契约坏 → 退出码 1；只报告不拦的 → 退出码 0；
     缺件 → 退出码 2 并说清缺哪个。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

import _helpers as H  # noqa: F401  仅副作用：把 scripts/ 放进 sys.path
import _gate as G

GATE_CLI = os.path.join(H.SCRIPTS_DIR, "gate.py")


def _cli(*args):
    return subprocess.run([sys.executable, GATE_CLI] + list(args),
                          capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def _write(dirpath, name, data):
    p = os.path.join(dirpath, name)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return p


class GateTable(unittest.TestCase):
    def test_table_validates_clean(self):
        self.assertEqual(G.validate(), [])
        ids = G.check_ids()
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(G.get(i)["stage"] in (1, 2, 3, 4) for i in ids))
        # 每个 profile 都指向真存在的检查，且非空
        for name, prof in G.PROFILES.items():
            self.assertTrue(prof["checks"], name)
            self.assertTrue(all(c in ids for c in prof["checks"]), name)

    def test_validator_catches_broken_table(self):
        """反向验证：喂坏表，校验器必须逐条点名。"""
        orig_checks, orig_profiles = G.CHECKS[:], dict(G.PROFILES)
        try:
            bad = [dict(c) for c in G.CHECKS]
            bad[0]["needs"] = []
            bad[0]["reads"] = []
            bad[0]["随便写的键"] = 1
            bad[1]["stage"] = 9
            del bad[2]["profile"]
            bad.append(dict(bad[0]))          # 重复 id
            G.CHECKS[:] = bad
            G.PROFILES.clear()
            G.PROFILES.update({"x": {"title": "x", "when": "x",
                                     "checks": ["不存在的检查"]}})
            G._BY_ID.clear()
            G._BY_ID.update({c["id"]: c for c in G.CHECKS})
            problems = "\n".join(G.validate())
            self.assertIn("随便写的键", problems)
            self.assertIn("stage", problems)
            self.assertIn("profile", problems)
            self.assertIn("needs", problems)
            self.assertIn("不存在", problems)
            self.assertIn("重复", problems)
        finally:
            G.CHECKS[:] = orig_checks
            G.PROFILES.clear()
            G.PROFILES.update(orig_profiles)
            G._BY_ID.clear()
            G._BY_ID.update({c["id"]: c for c in G.CHECKS})
            G._ORDER[:] = [c["id"] for c in G.CHECKS]

    def test_resolve_is_exclusive_and_loud(self):
        self.assertEqual(G.resolve(profile="delivery"),
                         G.PROFILES["delivery"]["checks"])
        self.assertEqual(G.resolve(checks=["look.hook"]), ["look.hook"])
        with self.assertRaises(ValueError):
            G.resolve(profile="delivery", checks=["look.hook"])
        with self.assertRaises(ValueError):
            G.resolve(profile="不存在")
        with self.assertRaises(ValueError):
            G.resolve(checks=["不存在.的"])
        with self.assertRaises(ValueError):
            G.resolve()

    def test_needs_union_and_verdict_levels(self):
        self.assertEqual(G.needs_of(["source.contract"]), ["source"])
        self.assertEqual(G.needs_of(G.resolve(profile="delivery")),
                         ["source", "images", "manifest", "frames"])
        v = G.verdict("look.hook", "soft", "一句话")
        self.assertEqual(set(v), {"id", "level", "msg", "where"})
        with self.assertRaises(ValueError):
            G.verdict("look.hook", "fatal", "x")

    def test_aggregate_counts_and_order(self):
        """计数对、顺序稳（按注册表顺序，同检查内保原序）——输出要能被 diff。"""
        res = {
            "look.proof": [G.verdict("look.proof", "info", "p1")],
            "source.contract": [G.verdict("source.contract", "hard", "c1")],
            "look.hook": [G.verdict("look.hook", "soft", "h1"),
                          G.verdict("look.hook", "soft", "h2")],
        }
        agg = G.aggregate(res)
        self.assertEqual([v["id"] for v in agg["verdicts"]],
                         ["source.contract", "look.hook", "look.hook", "look.proof"])
        self.assertEqual(agg["counts"], {"hard": 1, "soft": 2, "info": 1})
        self.assertTrue(G.has_hard(agg))
        self.assertFalse(G.has_hard(G.aggregate(
            {"look.hook": [G.verdict("look.hook", "info", "x")]})))
        txt = G.format_text(agg)
        self.assertIn("[FAIL] source.contract", txt)
        self.assertIn("[WARN] look.hook", txt)
        self.assertIn("[WARN] look.proof", txt)


class GateCli(unittest.TestCase):
    def test_list_and_profiles_are_readable(self):
        p = _cli("--list")
        self.assertEqual(p.returncode, 0, p.stderr)
        for cid in G.check_ids():
            self.assertIn(cid, p.stdout)
        p = _cli("--list", "--json")
        data = json.loads(p.stdout)
        self.assertEqual(data["schema_version"], G.SCHEMA_VERSION)
        self.assertEqual([c["id"] for c in data["checks"]], G.check_ids())
        p = _cli("--profiles", "--json")
        self.assertEqual(set(json.loads(p.stdout)["profiles"]), set(G.PROFILES))

    def test_hard_verdict_blocks_with_exit_1(self):
        """源稿契约坏 → hard → 退出码 1（不管带不带 --json）。"""
        with tempfile.TemporaryDirectory() as d:
            bad = _write(d, "bad.json", {"segments": [{"id": "seg-a"}]})
            p = _cli("--check", "source.contract", "--source", bad)
            self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
            self.assertIn("hard", p.stdout)
            p2 = _cli("--check", "source.contract", "--source", bad, "--json")
            self.assertEqual(p2.returncode, 1)
            data = json.loads(p2.stdout)
            self.assertEqual(data["counts"]["hard"], 1)
            self.assertEqual(data["checks"], ["source.contract"])

    def test_clean_checks_exit_0(self):
        """只报告不拦的检查：有 soft/info 也照样退出 0。"""
        with tempfile.TemporaryDirectory() as d:
            sp = _write(d, "source.json", H.sample_source())
            p = _cli("--profile", "viral", "--source", sp, "--json")
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            data = json.loads(p.stdout)
            self.assertEqual(data["counts"]["hard"], 0)
            self.assertIn("look.hook", data["checks"])
            # viral 只有 soft/info，没有 hard —— 那正是「只报不拦」
            self.assertTrue(data["verdicts"])
            self.assertTrue(all(v["level"] in ("soft", "info")
                                for v in data["verdicts"]))

    def test_missing_input_is_exit_2_and_says_what(self):
        p = _cli("--check", "look.svg")
        self.assertEqual(p.returncode, 2)
        self.assertIn("--images", p.stderr)
        p = _cli("--profile", "delivery", "--source", "x.json")
        self.assertEqual(p.returncode, 2)
        self.assertIn("--frames", p.stderr)
        # 未知 profile / 未知 check 也是 2（人的输入问题，不是判据）
        p = _cli("--profile", "没有这个")
        self.assertEqual(p.returncode, 2)
        p = _cli("--check", "没有.这个")
        self.assertEqual(p.returncode, 2)

    def test_svg_check_maps_errors_to_hard(self):
        with tempfile.TemporaryDirectory() as d:
            bad = os.path.join(d, "bad.svg")
            with open(bad, "w", encoding="utf-8") as f:
                f.write('<svg xmlns="http://www.w3.org/2000/svg" width="100" '
                        'height="100"><text>hi</text></svg>')
            p = _cli("--check", "look.svg", "--images", d, "--json")
            self.assertEqual(p.returncode, 1)
            data = json.loads(p.stdout)
            self.assertGreaterEqual(data["counts"]["hard"], 1)
            self.assertTrue(all(v["id"] == "look.svg" for v in data["verdicts"]))


if __name__ == "__main__":
    unittest.main()
