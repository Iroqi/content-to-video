"""_svg_sanitize 的净化口径：墙钟动画定义、外链 url()、以及满幅底板判据。

判据都落在 <style> 文本上，所以这里直接喂 CSS（_clean_style_text）——内联前的那层
结构化改写另由 test_canvas_kit / test_stage_carry 的端到端覆盖。满幅底板判据是
"SVG 必须透明"那条规矩的唯一真源（references/canvas.md「不铺满幅底」），这里钉住
它认哪些写法、不误报哪些。
"""
import os
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET

import _helpers as H                       # noqa: F401  sys.path 装配
import _svg_sanitize as S
import check_svg

NS = "http://www.w3.org/2000/svg"


def _check_svg_text(raw, tmpdir=None):
    """把一段 SVG 源文本交给 check_svg，返回 (errors, warns)。"""
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "t.svg")
        with open(p, "w", encoding="utf-8") as f:
            f.write(raw)
        return check_svg.check_file(p, "slot", "portrait", "dark")


def _clean(css):
    """过一遍 <style> 文本的净化，只返回产物（notes 是给人看的，这里不关心）。"""
    return S._clean_style_text(css, [])


def _matches_scoped_selector(selector, element, root, parents):
    """按生成产物的实际 DOM 关系判断选择器是否命中（不依赖字符串包含）。

    这里只实现 `_scope_selector` 会产生的形态：外层候选集是根或根后代，内层
    是类型 / #id / .class / :is()。它让回归测试真正验证“根能不能被匹配”，
    而不是再次断言我们刚写下的选择器字面量。
    """
    m = re.fullmatch(r":is\((#[^,]+),#\S+ \*\):is\((.*)\)", selector, re.S)
    if not m or root.get("id") != m.group(1)[1:]:
        return False
    if element is not root and root not in _ancestors(element, parents):
        return False

    def match_inner(inner):
        inner = inner.strip()
        if inner.startswith(":is(") and inner.endswith(")"):
            return any(match_inner(part) for part in inner[4:-1].split(","))
        if inner.startswith("#"):
            return element.get("id") == inner[1:]
        if inner.startswith("."):
            return inner[1:] in (element.get("class") or "").split()
        if inner == "*":
            return True
        return S._local(element.tag) == inner

    return match_inner(m.group(2))


def _ancestors(element, parents):
    out = []
    cur = parents.get(element)
    while cur is not None:
        out.append(cur)
        cur = parents.get(cur)
    return out



class SvgEntityGuard(unittest.TestCase):
    def test_doctype_inside_a_comment_is_not_an_entity_declaration(self):
        """注释里的 `<!DOCTYPE` 不该报废整份图。

        修复前 `re.search(r"<!DOCTYPE|<!ENTITY", raw)` 扫全文：注释、`<desc>`
        文本、属性值里的同名串一律命中，一份干净的 SVG 就此被拒。
        """
        raw = ('<svg xmlns="%s" viewBox="0 0 100 100">'
               '<!-- <!DOCTYPE svg> -->'
               '<rect x="0" y="0" width="100" height="100"/></svg>') % NS
        errs, _ = _check_svg_text(raw)
        self.assertFalse(any("DOCTYPE" in e or "ENTITY" in e for e in errs), errs)
        markup, _ = S.sanitize_svg_for_inline(raw)
        self.assertIn("rect", markup)

    def test_real_entity_declaration_still_rejected(self):
        """反向：真声明照样拒——这条守卫是为了挡实体膨胀，不能一起删掉。"""
        evil = ('<!DOCTYPE svg [<!ENTITY a "AAAAAAAAAA">]>'
                '<svg xmlns="%s"><desc>&a;</desc></svg>') % NS
        errs, _ = _check_svg_text(evil)
        self.assertTrue(any("ENTITY" in e for e in errs), errs)
        with self.assertRaises(ValueError):
            S.sanitize_svg_for_inline(evil)


class WallclockDefinitions(unittest.TestCase):
    def test_prefixed_keyframes_is_stripped_too(self):
        """厂商前缀的 @keyframes 同样是墙钟定义，存在性判定不能用裸子串。

        证伪：守卫写成 `"@keyframes" in css.lower()` 时，`@-webkit-keyframes` 整块留在
        <style> 里（实测）——_KEYFRAMES_AT 认得前缀、守卫认不得，于是"墙钟已剥净"
        那句 note 成了谎话。定义体虽是惰性的，但它正是这条不变量要兑现的对象。
        """
        out = _clean("@-webkit-keyframes spin{from{opacity:0}} .a{fill:red}")
        self.assertNotIn("keyframes", out.lower())
        self.assertIn(".a{fill:red}", out)

    def test_keyframes_named_in_a_comment_does_not_eat_the_next_rule(self):
        """注释里提一句 @keyframes，不能让后面那条真规则被当成规则体吃掉。

        证伪：不先剥注释时实测 `/* 用 @keyframes 做循环 */ .a{fill:red}` 里的 .a 被删
        ——括号配平从注释里的字样起跳，一路吃到 .a 的闭合花括号。作者只是写了句说明，
        产物却少一条样式，且没有任何提示。
        """
        out = _clean("/* 用 @keyframes 做循环 */ .a{fill:red} .b{fill:blue}")
        self.assertIn(".a{fill:red}", out)
        self.assertIn(".b{fill:blue}", out)

    def test_truncated_keyframes_keeps_the_rest(self):
        """残缺规则（括号没配平到 0）保留剩余文本：净化不越权替作者修坏 CSS。

        证伪：照原写法一路扫到末尾硬删，会把 @keyframes 之后**所有**内容一起吞掉，
        与 docstring 承诺的"保留剩余文本"正好相反。
        """
        out = _clean("@keyframes k{0%{opacity:0} .a{fill:red}")
        self.assertIn(".a{fill:red}", out)


class AtRulesAndStrings(unittest.TestCase):
    """@import / @font-face / @media 与字符串字面量：删的是"指令"，不是"这一行"。"""

    def test_import_does_not_eat_the_rule_after_it(self):
        """@import 只吃指令本身，紧跟其后的规则必须留着。

        证伪：旧写法 `@import[^;]*;?` 是贪婪的——`@import "a.css"` 漏了分号时一路
        吃到下一个分号，中间那条 `.a{fill:red}` 整条消失。**例外是漏分号**：那时按
        CSS 语法 `@import "a.css" .a{…}` 本来就是一条（坏）at-rule，浏览器同样不认
        `.a`，删掉并出声是对的——所以那一档只断言"出声了"。
        """
        out = _clean('@import "a.css";.a{fill:red}')
        self.assertNotIn("a.css", out)
        self.assertIn(".a{fill:red}", out)
        out = _clean("@import url(https://evil.com/x.css);.a{fill:red}")
        self.assertNotIn("evil.com", out)
        self.assertIn(".a{fill:red}", out)

    def test_import_without_semicolon_swallows_the_next_rule_but_says_so(self):
        """漏分号时整块被删（与浏览器同判），但必须留一条 note 说明吃掉了什么。"""
        notes = []
        out = S._clean_style_text('@import "a.css"\n.a{fill:red}', notes)
        self.assertNotIn("a.css", out)
        self.assertTrue(any("整块已删除" in n for n in notes), notes)

    def test_font_face_block_goes_whole_and_keeps_the_next_rule(self):
        """@font-face 是整块：块体（可能带 url(data:…)）必须一起删，下一条规则留着。

        证伪：只删块头时，块体里的 `src:url(...)` 变成裸声明，还会把后面的选择器
        一起拖进上一条规则里。
        """
        out = _clean('@font-face{font-family:X;src:url(data:font/woff2;base64,AAA)}'
                     '.a{fill:red}')
        self.assertNotIn("base64", out)
        self.assertNotIn("font-family", out)
        self.assertIn(".a{fill:red}", out)

    def test_media_block_goes_whole_even_with_braces_in_a_string(self):
        """@media 整块删；块体里的字符串花括号不参与配平。

        证伪：套 `_outside_strings` 按串切段时，块体被剖成几份、配平从半截开始，
        `@media (x){.a{content:"{}"}}` 会把后面那条 `.c` 一起吞掉（实测）。
        """
        out = _clean('@media (max-width:600px){.a{content:"{}";fill:url(http://e/x)}}'
                     ".c{fill:#0f0}")
        self.assertNotIn("@media", out)
        self.assertNotIn("http://e", out)
        self.assertIn(".c{fill:#0f0}", out)

    def test_prefixed_block_at_rule_goes_whole_too(self):
        """带厂商前缀的块头同样整块删：只删题头会把块体里的规则放进全局。"""
        out = _clean("@-moz-document url(x){.a{fill:red}} .swatch{fill:#0f0}")
        self.assertNotIn("@-moz-document", out)
        self.assertNotIn(".a{fill:red}", out)
        self.assertIn(".swatch{fill:#0f0}", out)

    def test_string_literals_are_never_rewritten(self):
        """字符串字面量里的 @import / @media / 花括号是内容，不是指令。

        证伪：不区分字符串时，`content:"@import x;"` 被当成真指令删掉（content 变空），
        `content:"@media{}"` 里的花括号被当成规则体配对，把整条规则删掉。实拍文案与
        图内标注常这样自嘲地引用 CSS。
        """
        css = '.a{content:"@import \\"x\\";"} .b{content:"@media{}"} .c{fill:red}'
        out = _clean(css)
        self.assertIn('content:"@import', out)
        self.assertIn('content:"@media{}"', out)
        self.assertIn(".c{fill:red}", out)

    def test_unbalanced_block_only_loses_its_head(self):
        """括号没配平时只删块头，剩余文本原样保留（不越权修作者的 CSS）。"""
        out = _clean("@media print{.a{fill:red}")
        self.assertNotIn("@media", out)
        self.assertIn(".a{fill:red}", out)


class ExternalUrls(unittest.TestCase):
    def _sanitize(self, markup, **kwargs):
        """过一遍整份 SVG 的净化器，返回 (产物, notes)。"""
        return S.sanitize_svg_for_inline(markup, **kwargs)

    def test_presentation_attribute_urls_are_neutralized_too(self):
        """呈现属性里的 url() 也是外链入口，不能只管 style 那一处。

        证伪：中和只写在 _clean_style_attr 上，于是 `fill="url(https://…)"`、
        `filter="url(data:…)"` 原样内联——内联后它是同源活 DOM，浏览器照样去取那个
        地址，`file:` 还能触及本机磁盘（产物 HTML 常以 file:// 打开）。这类写法在
        手绘 SVG 里不罕见（渐变/滤镜/marker 都往属性里放），漏了就是白做一层净化。
        内部的 `url(#id)` 必须照旧放行。
        """
        for attr in ("fill", "stroke", "filter", "mask", "clip-path", "marker-start"):
            with self.subTest(attr=attr):
                out, notes = self._sanitize(
                    f'<svg xmlns="{S.SVG_NS}"><rect {attr}="url(https://evil.com/x.png)"/></svg>')
                self.assertNotIn("evil.com", out, attr)
                self.assertIn("url(about:blank)", out, attr)
                self.assertTrue(any("已中和" in n for n in notes), attr)
        out, notes = self._sanitize(
            f'<svg xmlns="{S.SVG_NS}"><defs><linearGradient id="g"/></defs>'
            '<rect fill="url(#g)"/></svg>')
        root = ET.fromstring(out)
        gradient = next(e for e in root.iter() if e.get("data-ctv-original-id") == "g")
        self.assertEqual(gradient.get("id"), root.get("id") + "--g")
        self.assertIn('url(#' + gradient.get("id") + ')', out)
        self.assertEqual(notes, [])
        # 两张卡即使源文相同，显式 per-card namespace 也必须把它们彻底分开；
        # 同一张卡重复净化仍逐字节一致（不依赖随机数、墙钟或全局计数器）。
        again, _ = self._sanitize(
            f'<svg xmlns="{S.SVG_NS}"><defs><linearGradient id="g"/></defs>'
            '<rect fill="url(#g)"/></svg>')
        left, _ = self._sanitize(
            f'<svg xmlns="{S.SVG_NS}"><rect id="root" class="verse"/></svg>',
            namespace="seg-a")
        right, _ = self._sanitize(
            f'<svg xmlns="{S.SVG_NS}"><rect id="root" class="verse"/></svg>',
            namespace="seg-b")
        self.assertEqual(again, out)
        self.assertNotEqual(ET.fromstring(left).get("id"), ET.fromstring(right).get("id"))
        for scoped, other in ((left, right), (right, left)):
            scoped_root, other_root = ET.fromstring(scoped), ET.fromstring(other)
            self.assertNotIn(other_root.get("id"), scoped)
            self.assertNotIn(other_root.get("id") + "--", scoped)
            self.assertNotIn("verse", (scoped_root[0].get("class") or "").split())
            self.assertNotEqual(scoped_root[0].get("id"), "root")

        collision_left, _ = self._sanitize(
            f'<svg xmlns="{S.SVG_NS}"><rect id="b"/></svg>', namespace="seg-a")
        collision_right, _ = self._sanitize(
            f'<svg xmlns="{S.SVG_NS}"/>', namespace="seg-a--b")
        left_ids = {e.get("id") for e in ET.fromstring(collision_left).iter() if e.get("id")}
        right_ids = {e.get("id") for e in ET.fromstring(collision_right).iter() if e.get("id")}
        self.assertFalse(left_ids & right_ids)

    def test_local_file_url_is_neutralized(self):
        """file: 与 http 同档：遍历本机磁盘的外链不该进成片。"""
        out, _ = self._sanitize(
            f'<svg xmlns="{S.SVG_NS}"><rect fill="url(file:///etc/passwd)"/></svg>')
        self.assertNotIn("/etc/passwd", out)

    def test_url_is_neutralized_whole_not_half(self):
        """外链 url() 要整颗换成 about:blank，只吃 scheme 那一截会留下半截 URL。

        证伪：替换串原先缺收尾的 `)`，产物是 `url(about:blank//evil.com/a.png)`
        （实测）——既不是合法 CSS，要拦的地址也还明明白白写在成片里。
        """
        out = _clean(".a{background:url(http://evil.com/a.png)}")
        self.assertNotIn("evil.com", out)
        self.assertIn("url(about:blank)", out)
        self.assertEqual(out.count("url("), out.count(")"), out)


class ParserEquivalentView(unittest.TestCase):
    """判定层必须看见浏览器看见的那个值——净化与解析的同款预处理。

    三条都实证过绕过（Chromium/FireFox 均执行）：
      - XML 字符引用 &#9;/&#10;/&#13; 解析后落成制表/换行，URL 解析器会抹掉它们，
        scheme 正则不过——`java&#9;script:` 曾是漏网的 javascript:；
      - CSS 转义还原先于一切判定——`\\75rl(https://…)`、`\\68ttp://…` 曾是漏网的
        外链 url()，`\\61nimation:x 2s` 曾是漏网的墙钟声明；
      - CSS 注释在浏览器眼里不存在——`style="fill:red;/*c*/animation:x 1s"` 里
        那条 animation 曾是活的。
    """

    def _sanitize(self, markup, **kwargs):
        return S.sanitize_svg_for_inline(markup, **kwargs)

    def test_href_char_ref_tab_is_still_external(self):
        """字符引用解码出的制表/换行拦不住 scheme 判定：浏览器抹得，判定也要抹得。"""
        for raw in ("java&#9;script:alert(1)", "java&#10;script:alert(1)",
                    "java&#13;script:alert(1)"):
            with self.subTest(raw=raw):
                out, notes = self._sanitize(
                    f'<svg xmlns="{S.SVG_NS}"><a href="{raw}">x</a></svg>')
                self.assertNotIn("href", out)
                self.assertTrue(any("href" in n for n in notes), notes)
        # xlink:href 同一口径（_local 剥命名空间后一样进判定）
        out, _ = self._sanitize(
            f'<svg xmlns="{S.SVG_NS}" xmlns:xlink="{S.XLINK_NS}">'
            '<a xlink:href="java&#9;script:alert(1)">x</a></svg>')
        self.assertNotIn("href", out)
        # 内部片段与相对路径仍放行
        out, notes = self._sanitize(
            f'<svg xmlns="{S.SVG_NS}"><defs><rect id="r"/></defs>'
            '<use href="#r"/></svg>')
        root = ET.fromstring(out)
        target = next(e for e in root.iter() if e.get("data-ctv-original-id") == "r")
        self.assertIn('href="#' + target.get("id") + '"', out)
        self.assertEqual(notes, [])

    def test_css_escape_cannot_hide_a_url(self):
        """转义还原先于 url() 判定：关键字与 scheme 都能被藏，也都要被还原。"""
        bs = chr(92)
        for where, markup in (
            ("style 属性藏 url( 关键字",
             f'<svg xmlns="{S.SVG_NS}"><rect style="fill:url({bs}75rl(https://evil.com/a.png))"/></svg>'),
            ("style 属性藏 scheme",
             f'<svg xmlns="{S.SVG_NS}"><rect style="fill:url({bs}68ttp://evil.com/a.png)"/></svg>'),
            ("<style> 文本藏 scheme",
             f'<svg xmlns="{S.SVG_NS}"><style>.a{{fill:url({bs}68ttp://evil.com/a.png)}}</style></svg>'),
            ("呈现属性藏 scheme",
             f'<svg xmlns="{S.SVG_NS}"><rect fill="url({bs}68ttp://evil.com/a.png)"/></svg>'),
        ):
            with self.subTest(where=where):
                out, notes = self._sanitize(markup)
                self.assertNotIn("evil.com", out)
                self.assertIn("url(about:blank)", out)
                self.assertTrue(any("已中和" in n for n in notes), notes)

    def test_css_escape_cannot_hide_a_wallclock_declaration(self):
        """`\\61nimation:x 2s` 在浏览器眼里就是 animation 声明。"""
        bs = chr(92)
        for where, markup in (
            ("style 属性",
             f'<svg xmlns="{S.SVG_NS}"><rect style="fill:red;{bs}61nimation:x 1s"/></svg>'),
            ("<style> 文本",
             f'<svg xmlns="{S.SVG_NS}"><style>.a{{fill:red;{bs}61nimation:x 1s}}</style></svg>'),
        ):
            with self.subTest(where=where):
                out, notes = self._sanitize(markup)
                self.assertNotIn("animation", out.lower())
                self.assertTrue(any("已剥离" in n for n in notes), notes)

    def test_comment_cannot_hide_a_wallclock_declaration_in_style_attr(self):
        """注释先剥：inline style 里 `/*c*/animation:x 1s` 曾是活的墙钟声明。"""
        out, notes = self._sanitize(
            f'<svg xmlns="{S.SVG_NS}"><rect style="fill:red;/*c*/animation:x 1s"/></svg>')
        self.assertNotIn("animation", out.lower())
        self.assertIn("fill:red", out)
        self.assertTrue(any("已剥离" in n for n in notes), notes)

    def test_comment_cannot_hide_a_url_in_style_text(self):
        """<style> 文本的注释后面同样不许挂外链 url()。"""
        out = _clean("/*c*/.a{fill:red;background:url(https://evil.com/a.png)}")
        self.assertNotIn("evil.com", out)
        self.assertIn("fill:red", out)

    def test_legitimate_escape_is_rewritten_to_what_the_browser_sees(self):
        """还原只发生在判定域：合法转义（`\\2014`）被改写成浏览器眼里的字面量。

        这条钉住"整文本还原"策略的代价：产物 CSS 里不再有转义序列——语义与浏览器
        解析结果一致（content:"—" 就是 content:"\\2014" 的解析结果），不是删除。
        """
        out = _clean('.a{content:"\\2014"}')
        self.assertEqual(out, '.a{content:"—"}')


class CssCustomProperties(unittest.TestCase):
    def test_custom_property_named_animation_is_not_a_wallclock(self):
        """CSS 自定义属性不是墙钟动画，不能被拦腰截断。

        证伪：判定原先是没有左边界的 `(animation|transition)(-[a-z]+)?:`，
        `--animation-duration:2s` 里 `animation-duration:` 照样命中，剥完之后留下一个
        孤零零的 `--`，而紧随其后的那条真声明被当成值一并吃掉——实测
        `.a{--animation-duration:2s;fill:red}` 变成 `.a{--fill:red}`，作者写的颜色
        在成片里静默消失。
        """
        out = _clean(".a{--animation-duration:2s;fill:red}")
        self.assertIn("--animation-duration:2s", out)
        self.assertIn("fill:red", out)

    def test_real_animation_is_still_stripped(self):
        """加边界不能把真动画放过：几种常见位置都要照样剥掉。

        行首、 inline style 的第一条、`;` 之后、`{` 之后、以及跨行的写法。
        """
        for css in ("animation:x 2s", "-webkit-animation:x 2s",
                    ".a{animation:x 2s}", ".a{fill:red;transition:all .3s}",
                    ".a{\n  animation:x 2s\n}"):
            with self.subTest(css=css.replace("\n", "\\n")):
                out = _clean(css)
                self.assertNotIn("animation", out.lower(), css)
                self.assertNotIn("transition", out.lower(), css)


_HEAD = ('<svg xmlns="%s" width="980" height="735" viewBox="0 0 980 735">' % S.SVG_NS)


def _backdrop(body):
    """一段 SVG 主体 → 它里面有没有被判为满幅底板的图元。"""
    root = ET.fromstring(_HEAD + body + "</svg>")
    vbw, vbh = S.root_viewbox_size(root)
    return any(S.is_full_bleed_backdrop(el, vbw, vbh)
               for el in root.iter() if el is not root)


class FullBleedBackdrop(unittest.TestCase):
    """满幅底板判据：三种等价写法都认，没有可见填充/没铺满的都不误报。

    修复前只认 `<rect>`：`<path d="M0 0 H980 V735 H0 Z">` 与
    `<polygon points="0,0 980,0 980,735 0,735">` 实测零 warn 通过，成片里照样
    一张死平底板（canvas.md 明令禁止的那种）。
    """

    def test_three_equivalent_writings_all_count(self):
        for body in ('<rect width="980" height="735" fill="#123"/>',
                     '<rect width="100%" height="100%"/>',
                     '<rect width="100%" height="99%"/>',
                     '<rect width="980" height="735" rx="24"/>',
                     '<g><rect width="980" height="735" fill="#123"/></g>',
                     '<rect width="980" height="735" fill="rebeccapurple"/>',
                     '<rect width="980" height="735" style="fill:#123"/>',
                     '<polygon points="0,0 980,0 980,735 0,735"/>',
                     '<path d="M0 0 H980 V735 H0 Z" fill="#123"/>',
                     '<path d="m0 0 h980 v735 h-980 z" fill="#123"/>',
                     '<path d="M0 0 H980 V735 H0" fill="#123"/>',
                     '<path d="M0 0 980 0 980 735 0 735 Z" fill="#123"/>',
                     '<path d="M0 0 980 0 980 735 0 735" fill="#123"/>'):
            with self.subTest(body=body):
                self.assertTrue(_backdrop(body), body)

    def test_invisible_fill_is_not_a_backdrop(self):
        """fill:none / opacity:0 没有可见填充：透明的满幅 rect 无害。"""
        for body in ('<rect width="980" height="735" fill="none"/>',
                     '<rect width="980" height="735" opacity="0"/>',
                     '<rect width="980" height="735" style="fill:none"/>',
                     '<path d="M0 0 H980 V735 H0 Z" fill="none"/>'):
            with self.subTest(body=body):
                self.assertFalse(_backdrop(body), body)

    def test_not_full_bleed_is_not_a_backdrop(self):
        for body in ('<rect width="980" height="367"/>',
                     '<rect width="950" height="735"/>',
                     '<rect width="50%" height="50%"/>',
                     '<path d="M0 0 L980 735"/>',
                     '<path d="M0 0 H490 V367 H0 Z"/>',
                     '<path d="M0 0 H980 V367 H0 Z"/>',
                     '<polygon points="0,0 490,0 490,367 0,367"/>',
                     '<text x="10" y="20">hi</text>'):
            with self.subTest(body=body):
                self.assertFalse(_backdrop(body), body)

    def test_full_bleed_is_judged_in_viewbox_units(self):
        """缩放写法（width/height 与 viewBox 差一个倍数）下铺满的底板照样认得出。"""
        root = ET.fromstring(
            '<svg xmlns="%s" width="800" height="600" viewBox="0 0 400 300">'
            '<rect width="400" height="300"/></svg>' % S.SVG_NS)
        vbw, vbh = S.root_viewbox_size(root)
        el = next(e for e in root.iter() if e is not root)
        self.assertTrue(S.is_full_bleed_backdrop(el, vbw, vbh))

    def test_multi_subpath_backdrop_is_not_halved(self):
        """多子路径 path：隐式闭合补的是**最后一条子路径**自己的起点。

        修复前按 segs[0]（第一条子路径的起点）补边，`M…Z M…Z` 这种每个子路径
        都已闭合的写法会凭空多出一条贯穿画面的斜边，even-odd 的奇偶被它翻转：
        真正铺满的多边形实测只算 ~0.50，底板判据**静默失效**（安全方向的判据
        出错不报错，只是不再拦）。
        """
        for body in ('<path d="M0 0 H980 V735 H0 Z M900 700 h20 v20 h-20 Z"/>',
                     '<path d="M0 0 H980 V360 H0 Z M0 375 H980 V735 H0 Z"/>',
                     # 最后一条子路径未闭合也要照样认（浏览器补的就是回它自己起点）
                     '<path d="M0 0 H980 V360 H0 Z M0 375 H980 V735 H0"/>'):
            with self.subTest(body=body):
                self.assertTrue(_backdrop(body), body)

    def test_inner_subpath_hole_is_still_not_a_backdrop(self):
        """两条同向子路径按 even-odd 是「挖空」，跟子路径是否闭合是两件事。

        这一条不是上面那个修复的回归护栏，而是防止它被改过头：把「如今认得出
        多子路径」顺势改成「多子路径一律算铺满」，这张 4% 挖空的图就会被放行。
        """
        self.assertFalse(_backdrop('<path d="M0 0 H980 V735 H0 Z M400 300 h200 v150 h-200"/>'))

    def test_malformed_d_is_not_a_backdrop(self):
        for d in ("M0 0 L", "M0 0 Hx", "garbage"):
            with self.subTest(d=d):
                self.assertFalse(_backdrop('<path d="%s"/>' % d))


class TagCaseAndSlashEquivalence(unittest.TestCase):
    """两条浏览器同款口径：标签名大小写不敏感、`\\` 在 URL 里就是 `/`。

    ElementTree 是 XML 解析器、保留标签名原始大小写，而浏览器 HTML tokenizer
    把标签名统一转小写——`<SCRIPT>` 在小写集合眼里不存在、进了成片 HTML 就是
    script 元素（同源活 DOM，直接执行）。反斜杠同理：WHATWG URL 解析对特殊
    scheme 把 `\\` 视作 `/`，`href="/\\evil.com"` 在浏览器眼里就是 `//evil.com`。
    两条都实测绕过（净化层零 note、浏览器执行/请求），判定层必须先归一。
    """

    def _sanitize(self, markup, **kwargs):
        return S.sanitize_svg_for_inline(markup, **kwargs)

    def test_uppercase_script_and_foreignobject_are_dropped(self):
        """`<SCRIPT>` / `<FOREIGNOBJECT>`（任意大小写）都必须删：浏览器认小写。"""
        for body in ('<script>alert(1)</script>',
                     '<SCRIPT>alert(1)</SCRIPT>',
                     '<ScRiPt>alert(1)</ScRiPt>',
                     '<foreignObject><iframe src="https://evil.com/x.html"/></foreignObject>',
                     '<FOREIGNOBJECT><iframe src="https://evil.com/x.html"/></FOREIGNOBJECT>'):
            with self.subTest(body=body):
                out, notes = self._sanitize(
                    f'<svg xmlns="{S.SVG_NS}">{body}<rect width="10" height="10"/></svg>')
                low = out.lower()
                self.assertNotIn("script", low, body)
                self.assertNotIn("foreignobject", low, body)
                self.assertNotIn("evil.com", out, body)
                self.assertTrue(any("已删除" in n for n in notes), (body, notes))

    def test_html_integration_point_children_and_embed_tags_are_dropped(self):
        """`<title>` / `<desc>` 是 HTML 集成点，其子元素按 HTML 解析；HTML 嵌入元素一律删。

        修复前 `<title><iframe srcdoc="<script>…">` 过得了全部属性清理（它不带 href、
        不带 on*），内联后在 Chromium 里脚本真的执行；`<object data>` / `<base href>` /
        `<link rel=stylesheet>` 同理会变成活的 HTML 元素。`<text><tspan>` 不是集成点，
        必须原样保留——这条锁的是"只摘集成点的子元素"，不是"见子元素就删"。
        """
        payloads = (
            '<title><iframe srcdoc="&lt;script&gt;alert(1)&lt;/script&gt;"></iframe></title>',
            '<desc><object data="https://evil.com/x.html"></object></desc>',
            '<desc><embed src="https://evil.com/x.swf"/></desc>',
            '<title><img src="https://evil.com/p.png"/></title>',
            '<title><base href="https://evil.com/"/></title>',
            '<title><link rel="stylesheet" href="https://evil.com/a.css"/></title>',
            '<title><video src="https://evil.com/v.mp4"></video></title>',
            '<iframe src="https://evil.com/"></iframe>',
            '<META http-equiv="refresh" content="0;url=https://evil.com/"/>',
            # 子元素不在嵌入表里：集成点规则照样摘，文本（含 tail）留下
            '<title>说明<b/>补充</title>',
        )
        for body in payloads:
            with self.subTest(body=body):
                out, notes = self._sanitize(
                    f'<svg xmlns="{S.SVG_NS}">{body}'
                    '<rect width="10" height="10"/></svg>')
                low = out.lower()
                for tag in ("iframe", "object", "embed", "img", "base", "link",
                            "video", "meta", "srcdoc", "evil.com", "<b"):
                    self.assertNotIn(tag, low, (body, out))
                self.assertIn("<rect", out, body)          # 别把作者的画也带走了
                self.assertTrue(any("已删除" in n for n in notes), (body, notes))
        # 集成点只摘子元素：说明文字与 tail 都留，`<text>` 的 `<tspan>` 不受影响
        out, notes = self._sanitize(
            f'<svg xmlns="{S.SVG_NS}"><title>说明<b/>补充</title>'
            '<text><tspan>ok</tspan></text></svg>')
        self.assertIn("<title>说明补充</title>", out)
        self.assertIn("<tspan>ok</tspan>", out)
        self.assertTrue(any("集成点" in n for n in notes), notes)

    def test_uppercase_smil_is_dropped(self):
        """`<ANIMATE>`（任意大小写）是墙钟动画，逐帧 seek 下不可复现。"""
        for body in ('<animate attributeName="opacity" to="0" dur="1s"/>',
                     '<ANIMATE attributeName="opacity" to="0" dur="1s"/>',
                     '<animateTransform attributeName="transform" dur="2s"/>'):
            with self.subTest(body=body):
                out, notes = self._sanitize(
                    f'<svg xmlns="{S.SVG_NS}">{body}<rect width="10" height="10"/></svg>')
                self.assertNotIn("animate", out.lower(), body)
                self.assertTrue(any("SMIL" in n for n in notes), (body, notes))

    def test_uppercase_style_still_gets_css_cleaned(self):
        """`<STYLE>` 也要过 CSS 净化：浏览器 tokenizer 转小写后它就是 style 元素。"""
        out, notes = self._sanitize(
            f'<svg xmlns="{S.SVG_NS}">'
            '<STYLE>@import url("https://evil.com/x.css"); .a{fill:red}</STYLE></svg>')
        self.assertNotIn("evil.com", out)
        self.assertNotIn("@import", out)
        root = ET.fromstring(out)
        prefix = root.get("id") + "--"
        self.assertIn(":is(#" + root.get("id") + ",#" + root.get("id") + " *):is(."
                      + prefix + "a){fill:red}", out)

        # 宿主选择器、重名 id/class、内部 url()/href 与 animate 寻址共用一个作用域。
        scoped, notes = self._sanitize(
            f'<svg xmlns="{S.SVG_NS}" id="root" class="verse root-only">'
            '<style>body,#root,.verse,svg{fill:url(#g)}'
            ' .a > .b,[data-label=".verse"],[id="a"],[class~="b"]{stroke:red}'
            ' .c{fill:url("#g");content:"url(#g)"}</style>'
            '<defs><linearGradient id="g"/><clipPath id="g"/></defs>'
            '<g id="a" class="verse a"><rect class="b" fill="url(#g)" '
            'style="fill:url(#g)"/></g>'
            '<use href="#a"/></svg>', namespace="card-1")
        root = ET.fromstring(scoped)
        rid, prefix = root.get("id"), root.get("id") + "--"
        ids = [e.get("id") for e in root.iter() if e.get("id")]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn(prefix + "g", ids)
        self.assertIn(prefix + "g-dup-2", ids)
        self.assertFalse(any("verse" in (e.get("class") or "").split()
                             for e in root.iter()))
        self.assertNotIn("root", [e.get("id") for e in root.iter()])
        self.assertNotIn('href="#a"', scoped)
        self.assertIn('href="#' + prefix + 'a"', scoped)
        self.assertIn('fill:url(#' + prefix + 'g)', scoped)  # url("#id") 也重写
        styled = next(e for e in root.iter() if e.get("style"))
        self.assertEqual(styled.get("style"), "fill:url(#" + prefix + "g)")
        self.assertIn('content:"url(#g)"', scoped)           # 字符串内容不重写
        self.assertIn(":is(#" + rid + ",#" + rid + " *):is(body)", scoped)
        self.assertIn(":is(#" + rid + ",#" + rid + " *):is(#" + rid + ")", scoped)
        self.assertIn(":is(#" + rid + ",#" + rid + " *):is(." + prefix + "verse)", scoped)
        self.assertIn('[data-label=".verse"]', scoped)
        self.assertIn('[data-ctv-original-id="a"]', scoped)
        self.assertIn('[data-ctv-original-class~="b"]', scoped)

        # 真 DOM 匹配语义：根上的 :root / svg / 作者 #id 都必须命中根；body 不能
        # 因为“根 inclusive”而误命中。后代 class 仍只命中对应后代。
        parents = {c: p for p in root.iter() for c in p}
        root_rules = {
            ":root": ":is(#" + rid + ",#" + rid + " *):is(:is(#" + rid + "))",
            "svg": ":is(#" + rid + ",#" + rid + " *):is(svg)",
            "#root": ":is(#" + rid + ",#" + rid + " *):is(#" + rid + ")",
            "body": ":is(#" + rid + ",#" + rid + " *):is(body)",
        }
        for authored, scoped_selector in root_rules.items():
            with self.subTest(authored=authored):
                self.assertEqual(
                    _matches_scoped_selector(scoped_selector, root, root, parents),
                    authored != "body")
        verse = next(e for e in root.iter() if e is not root
                     and prefix + "verse" in (e.get("class") or "").split())
        verse_rule = ":is(#" + rid + ",#" + rid + " *):is(." + prefix + "verse)"
        self.assertTrue(_matches_scoped_selector(verse_rule, verse, root, parents))
        self.assertTrue(_matches_scoped_selector(verse_rule, root, root, parents))
        a_rule = ":is(#" + rid + ",#" + rid + " *):is(." + prefix + "a)"
        self.assertTrue(_matches_scoped_selector(a_rule, verse, root, parents))
        self.assertFalse(_matches_scoped_selector(a_rule, root, root, parents))

        self.assertEqual(S.rewrite_inline_svg_selector("#a", scoped),
                         "#" + rid + " #" + prefix + "a")
        self.assertEqual(S.rewrite_inline_svg_selector("#root", scoped), "#" + rid)
        self.assertEqual(S.rewrite_inline_svg_selector(".verse", scoped),
                         ":is(#" + rid + "." + prefix + "verse,#" + rid + " "
                         + prefix + "verse)")
        self.assertEqual(S.rewrite_inline_svg_selector(".root-only", scoped),
                         ":is(#" + rid + "." + prefix + "root-only,#" + rid + " "
                         + prefix + "root-only)")
        self.assertEqual(S.rewrite_inline_svg_selector("#missing", scoped),
                         "#" + rid + " #" + prefix + "missing")
        self.assertEqual(S.rewrite_inline_svg_selector("svg", scoped), "svg")
        self.assertEqual(S.inline_svg_original_ids(scoped), ["a", "root"])
        block = {"steps": [{"target": "#a", "drag": {"chain": [".verse"]}}],
                 "bind": [{"target": "#a", "attr": "cx"}], "label": "plain"}
        rewritten = S.rewrite_inline_svg_selectors(block, scoped)
        self.assertEqual(rewritten["steps"][0]["target"], "#" + rid + " #" + prefix + "a")
        self.assertEqual(rewritten["steps"][0]["drag"]["chain"],
                         [":is(#" + rid + "." + prefix + "verse,#" + rid + " "
                           + prefix + "verse)"])
        self.assertEqual(rewritten["bind"][0]["target"], "#" + rid + " #" + prefix + "a")
        self.assertEqual(rewritten["label"], "plain")
        # 复合选择器：#id/.class 换前缀名并收进本 SVG 根；多分支包 :is() 保证外层
        # `#img-sid ` 作用域对**所有**分支生效；属性字符串里的值不被误改写。
        got = S.rewrite_inline_svg_selector(
            ".grp > .verse[data-k='.a,1'], #a .verse", scoped)
        self.assertEqual(
            got,
            ":is(#" + rid + " ." + prefix + "grp > ." + prefix
            + "verse[data-k='.a,1'], #" + rid + " #" + prefix + "a ."
            + prefix + "verse)")

        # standalone 模式只做安全净化：作者身份、尺寸、CSS 选择器与内部 url(#id)
        # 原样保留，绝不提前套内联命名空间或改成 100% cover。
        standalone, _ = S.sanitize_svg_for_standalone(
            f'<svg xmlns="{S.SVG_NS}" id="root" class="verse" width="640" height="480" '
            'preserveAspectRatio="xMinYMin meet">'
            '<style>.verse{fill:url(#g)}</style><defs><linearGradient id="g"/></defs>'
            '<rect class="verse" fill="url(#g)" onload="alert(1)"/></svg>')
        sroot = ET.fromstring(standalone)
        self.assertEqual(sroot.get("id"), "root")
        self.assertEqual(sroot.get("class"), "verse")
        self.assertEqual(sroot.get("width"), "640")
        self.assertEqual(sroot.get("height"), "480")
        self.assertEqual(sroot.get("preserveAspectRatio"), "xMinYMin meet")
        self.assertIn(".verse{fill:url(#g)}", standalone)
        self.assertIn('fill="url(#g)"', standalone)
        self.assertNotIn("onload", standalone)
        self.assertNotIn(S._SCOPE_DATA, standalone)

    def test_uppercase_rect_full_bleed_is_detected(self):
        """`<RECT>` 铺满 viewBox 也是满幅底板：大小写不敏感。

        判据函数 is_full_bleed_backdrop 由 check_svg 自查与 gen_hyperframes 生成期
        门禁消费（净化路径上满幅提示也走它），这里直接喂元素。
        """
        import xml.etree.ElementTree as ET
        root = ET.fromstring(
            f'<svg xmlns="{S.SVG_NS}" viewBox="0 0 980 735">'
            '<RECT width="980" height="735" fill="#123"/></svg>')
        el = next(e for e in root.iter() if e is not root)
        self.assertTrue(S.is_full_bleed_backdrop(el, 980, 735))

    def test_href_with_backslash_is_external(self):
        """`/\\evil.com` 在浏览器眼里就是 `//evil.com`（协议相对 URL）。

        href 是 XML 属性值、不过 CSS 转义，反斜杠原样进 DOM——浏览器 URL 解析
        对特殊 scheme 把 `\\` 当 `/`。判定层不归一就整类漏过（实测零 note）。
        """
        for raw in (r"/\evil.com", r"/\/evil.com", r"\\evil.com"):
            with self.subTest(raw=raw):
                out, notes = self._sanitize(
                    f'<svg xmlns="{S.SVG_NS}"><a href="{raw}">x</a></svg>')
                self.assertNotIn("evil.com", out, raw)
                self.assertTrue(any("href" in n for n in notes), (raw, notes))

    def test_href_relative_backslash_path_is_kept(self):
        """相对路径里的 `\\`（Windows 写法）归一后仍不是外链，放行。"""
        out, notes = self._sanitize(
            f'<svg xmlns="{S.SVG_NS}"><a href="images\\foo.png">x</a></svg>')
        self.assertIn("images", out)
        self.assertEqual(notes, [])

    def test_url_with_backslash_is_neutralized(self):
        """url() 的反斜杠混写：CSS 转义还原后 WHATWG 把 `\\` 当 `/`。

        真实绕过形态的源码是**双反斜杠**：CSS 里单个 `\\` 会被转义还原吃掉
        （`\\e` 还是十六进制转义），浏览器与净化层看见的都是还原后的值——
        `url(/\\\\evil.com)` 还原成 `url(/\\evil.com)`，即协议相对 URL。
        """
        bs = chr(92)
        for raw in (f"/{bs}{bs}evil.com/x.png",       # 还原后 /\evil.com
                    f"/{bs}{bs}/{bs}{bs}evil.com/x.png",  # 还原后 /\/evil.com
                    f"{bs}{bs}evil.com/x.png",        # 还原后 \evil.com
                    f"/{bs}{bs}{bs}evil.com/x.png"):  # 还原后 /\\evil.com
            with self.subTest(raw=raw):
                for where, markup in (
                    ("<style> 文本",
                     f'<svg xmlns="{S.SVG_NS}"><style>.a{{fill:url({raw})}}</style></svg>'),
                    ("style 属性",
                     f'<svg xmlns="{S.SVG_NS}"><rect style="fill:url({raw})"/></svg>'),
                    ("呈现属性",
                     f'<svg xmlns="{S.SVG_NS}"><rect fill="url({raw})"/></svg>'),
                ):
                    with self.subTest(where=where):
                        out, notes = self._sanitize(markup)
                        self.assertNotIn("evil.com", out, (raw, where))
                        self.assertIn("url(about:blank)", out, (raw, where))

    def test_url_any_scheme_is_neutralized(self):
        """任意 scheme 的 url() 都中和：ftp:/blob: 同样发起外部请求。"""
        for raw in ("ftp://evil.com/x.png", "blob:https://evil.com/x",
                    "file:///etc/passwd", "data:text/html,<script>alert(1)</script>"):
            with self.subTest(raw=raw):
                out = _clean(f".a{{fill:url({raw})}}")
                self.assertNotIn("evil.com", out, raw)
                self.assertIn("url(about:blank)", out, raw)

    def test_url_root_relative_single_slash_is_kept(self):
        """`url(/foo.png)` 是根相对路径（不是协议相对）：现行为放行，不随本次收紧误伤。"""
        out = _clean(".a{fill:url(/foo.png)}")
        self.assertIn("/foo.png", out)
        notes = []
        S._clean_style_text(".a{fill:url(/foo.png)}", notes)
        self.assertEqual(notes, [])


class KeyframesInStringLiterals(unittest.TestCase):
    """@keyframes 的删除只经由 at-rule 整块删；字符串字面量里的字样不许被剖掉。

    证伪：_clean_style_text 在 at-rule 删除后再跑一遍 _strip_keyframes，此时
    串外的 @keyframes 已删干净，唯一命中的是串内字样——括号配平把串内容剖掉，
    `content:"@keyframes k{from{opacity:0}}"` 被改成 `content:""`（实测），
    作者的字面量平白受损，还打一条误导的净化 note。
    """

    def test_keyframes_at_rule_block_note_names_the_real_reason(self):
        """at-rule note 说清 @keyframes 被删是因为墙钟定义，不是"外部资源"。"""
        notes = []
        out = S._clean_style_text("@keyframes spin{from{opacity:0}} .a{fill:red}", notes)
        self.assertNotIn("keyframes", out.lower())
        self.assertIn(".a{fill:red}", out)
        self.assertTrue(any("墙钟" in n for n in notes), notes)

    def test_keyframes_inside_string_literal_is_untouched(self):
        """字符串字面量里的 @keyframes 字样是作者的内容，不是规则。"""
        css = '.a{content:"@keyframes k{from{opacity:0}}"}'
        notes = []
        out = S._clean_style_text(css, notes)
        self.assertEqual(out, css)
        self.assertEqual(notes, [])
