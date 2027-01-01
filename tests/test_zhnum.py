#!/usr/bin/env python3
"""中文数字读数扫描器（scripts/_zhnum.py）的契约测试。

它服务三处消费者（Auto-Viz 大数字 / 体检的证据计数 / --reference 事实回查），
契约是「同一套读数口径」：中文数字与阿拉伯数字折到同一个规范标量，但**只收
无歧义写法**——成语与虚词不能被当成读数，近似值必须标出来而不是伪装成精确数。
"""
import unittest

import _helpers as H  # noqa: F401  副作用：把 scripts/ 放进 sys.path
import _zhnum as zh


def one(text):
    qs = zh.find_quantities(text)
    assert len(qs) == 1, (text, qs)
    return qs[0]


class ZhNumberContract(unittest.TestCase):
    def test_chinese_and_arabic_readings_fold_to_same_scalar(self):
        cases = [
            ("三百毫升", 300.0, "300", "毫升"),
            ("一点五升", 1.5, "1.5", "升"),
            ("六成", 0.6, "60", "%"),
            ("百分之三十五", 0.35, "35", "%"),
            ("三倍", 3.0, "3", "倍"),
            ("37.5%", 0.375, "37.5", "%"),
            ("3000 万元", 30000000.0, "3000", "万元"),
        ]
        for text, value, digits, suffix in cases:
            q = one(text)
            self.assertAlmostEqual(q["value"], value, places=6, msg=text)
            self.assertEqual(q["digits"], digits, text)
            self.assertEqual(q["suffix"], suffix, text)

    def test_scale_words_are_split_for_display_not_printed_as_raw_magnitude(self):
        """「二十亿」不能印成 2000000000：显示为 20 + 亿，值是 2e9。"""
        q = one("二十亿杯")
        self.assertEqual((q["digits"], q["suffix"]), ("20", "亿杯"))
        self.assertAlmostEqual(q["value"], 2e9)

    def test_idioms_and_ambiguous_forms_are_not_readings(self):
        """「一起」「千万别」「万一」「三五天」都不是读数——宁可不认，不替作者猜。"""
        for text in ("一起走", "千万别信", "万一失败", "三五天后再看", "一点", "十四五"):
            self.assertEqual(zh.find_quantities(text), [], text)

    def test_approximate_readings_are_flagged(self):
        for text in ("二十多亿杯", "三百多人", "百分之三十多"):
            q = zh.find_quantities(text)[0]
            self.assertTrue(q["approx"], text)

    def test_evidence_counter_counts_chinese_units_the_old_digits_regex_missed(self):
        text = "全球每天喝掉二十多亿杯，健康成人每日建议不超过四百毫克。"
        self.assertGreaterEqual(zh.count_evidence_numbers(text), 2)


if __name__ == "__main__":
    unittest.main()
