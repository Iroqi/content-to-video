"""CSS 里透明文字色的对比度下限：按主题页底最坏一档算，须过 4.5:1。

判据不另写一份 WCAG 公式：合成用 `_theme.mix`，对比度用 `_theme.contrast_ratio`，
页底候选色标用 `_theme.theme_bg_stops`，下限取 `ensure_text_contrast` 的
`target` 默认值。门禁、取色、这份测试共用同一份判据，才不会两边"恰好相等"。

覆盖 `color:color-mix(in srgb, var(--ctv-text-color) N%, transparent)` 这类写法：
文字色按 alpha 叠在页底渐变上，N 太小时读不清。N 既可是字面量（55%），也可是
模板注入的 `var(--ctv-fr-xxx)` 令牌——后者按渲染产物 `:root` 里的值解析回百分比，
用的是同一份注入表，不是 CSS 旁边另抄的第二份数。装饰线、渐变、::before 不在此列，
它们不承担信息；混到 `var(--ctv-bg-color)` 的不透明实色也不在此列。
"""
import contextlib
import inspect
import io
import os
import re
import unittest

import _helpers as H  # noqa: F401  副作用：把 scripts/ 放进 sys.path
import _theme as T
from html_renderer import generate_html

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def css_path():
    return os.path.join(ROOT, "scripts", "_assets", "composition.css")


# 只认"文字色往 transparent 混"这一种写法，且限定 --ctv-text-color：
# 其它 color-mix 混的是 accent 或背景色，是装饰，不承担可读性契约。
TRANSPARENT_TEXT = re.compile(
    r"color:\s*color-mix\(in srgb,\s*var\(--ctv-text-color\)\s*"
    r"(\d+%|var\(--ctv-[a-z0-9-]+\))\s*,\s*transparent\)"
)


def floor():
    """下限只此一份：ensure_text_contrast 的默认 target。"""
    return inspect.signature(T.ensure_text_contrast).parameters["target"].default


def worst(alpha, theme):
    """把 alpha 透明文字色合成到该主题每一档页底，取最坏对比度。"""
    text = T.get_theme_colors(theme)["text_color"]
    stops = T.theme_bg_stops(theme)
    return min(T.contrast_ratio(T.mix(bg, text, alpha), bg) for bg in stops)


def root_vars():
    """一次真实渲染的 `:root` 变量表（令牌写法按它解析，不另抄一份模板值）。"""
    m = H.make_manifest()
    with contextlib.redirect_stderr(io.StringIO()):
        html = generate_html(m, "audio/combined.wav",
                             images=H.sample_images(m),
                             aspect="portrait", theme="dark")
    root = re.search(r":root\{(.*?)\}", html, re.S).group(1)
    return dict(re.findall(r"(--ctv-[a-z0-9-]+)\s*:\s*([^;]+);", root))


def _alpha(raw, injected):
    if raw.endswith("%"):
        return float(raw[:-1]) / 100
    name = raw[len("var("):-1].strip()
    if name not in injected:
        raise AssertionError(f"CSS 读了 {name} 但产物 :root 里没有这个令牌")
    val = injected[name].strip()
    if not val.endswith("%"):
        raise AssertionError(f"{name} 不是百分比（{val!r}），透明文字色的 alpha 读不出来")
    return float(val[:-1]) / 100


def alphas():
    """CSS 里全部透明文字色的 alpha（0–1）。令牌写法按同一次渲染的注入表解码。"""
    injected = root_vars()
    with open(css_path(), encoding="utf-8") as f:
        return [_alpha(m.group(1), injected) for m in TRANSPARENT_TEXT.finditer(f.read())]


class TransparentTextContrast(unittest.TestCase):
    """行尾时长等次要文字：淡可以，淡到读不清不行。"""

    def test_every_transparent_text_color_meets_floor(self):
        """CSS 里每一处透明文字色，对每个主题的最坏页底都过 4.5:1。"""
        found = alphas()
        self.assertTrue(found, "没匹配到透明文字色——正则或 CSS 写法变了，别让这条锁空转")
        for theme in T._THEMES:
            stops = T.theme_bg_stops(theme)
            self.assertTrue(stops, f"{theme} 主题的页底色标解析不出来")
            for a in found:
                with self.subTest(theme=theme, alpha=a):
                    self.assertGreaterEqual(
                        worst(a, theme), floor(),
                        f"{theme} 页底上 {a:.0%} 文字色对比度不足（{worst(a, theme):.3f}:1）")

    def test_secondary_hierarchy_is_not_flattened(self):
        """次要文字仍要明显弱于主文字：别拿 100% 实色把层级抹平。"""
        for theme in T._THEMES:
            with self.subTest(theme=theme):
                main = worst(1.0, theme)
                for a in alphas():
                    self.assertLess(worst(a, theme), main * 0.5,
                                    f"{theme} 上 {a:.0%} 已经亮到接近主文字，行尾信息会抢行名")

    def test_floor_is_the_shared_target(self):
        """下限来自 ensure_text_contrast 的默认值，不是这里另写的常数。"""
        self.assertEqual(floor(), 4.5)


if __name__ == "__main__":
    unittest.main()
