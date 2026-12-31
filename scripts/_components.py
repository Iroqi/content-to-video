#!/usr/bin/env python3
"""可组合版式组件（组件化渲染件）。

把「开屏强钩子 / 结尾带走 / 文字海报 / 要点页」从模板里拆成独立组件：
每个组件只吃已校验的稿件数据（标题、tagline、要点/章节行、句子流 HTML），
吐出该页的完整列 HTML。像素几何与动效全部由代码版式决定，模型只负责写内容
与选组件（layout），这就是「模型管意义、代码管画面」的边界。

组件清单（与 `_segments.LAYOUT_VALUES` 一一对应）：
  - `hero`：结构性页（opening/closing）的编辑式主视觉。开屏是巨型标题 +
    章节横排 + 巨型描边期号；结尾是带走清单 + CTA，不再是一行一行的 PPT 表。
  - `statement`：内容段的文字海报——没有配图时用超大标题占据画面，
    不再留一块空图槽。
  - `points`：内容段的要点页——由 `points` 字段驱动的编号编辑列表。

只做纯字符串拼装：不读模板、不碰时间线（动效在 html_renderer 的
`_hero_opening_lines` / `_recap_lines` / `_points_lines`）。这样组件可以单独
被测试，也不会与渲染器互相 import。
"""
import html as _html


def esc(value):
    """标准 HTML 转义（属性与文本同一档，与 html_renderer.esc 同源）。"""
    return _html.escape(str(value), quote=True)


# ── 巨型标题的排印：禁则 + 词界感知的折行与字号 ────────────────────────────
# 版式里最大的那层字（开屏封面 / 收尾清单 / 文字海报的标题）是观众第一眼
# 读到的东西，"断在哪"比"多大"更决定它像不像人排的。均分字数是不够的：
# 「睡眠是记忆的外挂」均分成 4+4 正好把「记忆」拦腰斩断，读起来像排版事故；
# 「睡眠不是休息，是另一班工作」按 5+5+5 切成三行会把一个逗号切成两半的孤字。
#
# 这一层做两件事：
#   1. 折行按**印刷禁则 + 词界偏好**打分（标点后最优，句首连词次之，黏着字
#      之后为禁，任意位置最差），再在候选行数之间比"字号 − 断点代价"——同样
#      干净的两个方案挑字号大的，断得难看的方案再大也不选。
#   2. 字号由**最长那一行的实测字宽**反推（avail / 行宽），不再按均分字数
#      估：否则行宽 5 字的按 4 字排，右缘永远短一截，或者反过来冲出栏宽。
# 全表只有一个地方决定标题断在哪（这里是真源），渲染侧只负责把 lines 印出来。
_CLOSE_PUNCT = "，。、；：？！）】》」』”’…—·%,.;:?!)]}"
_OPEN_PUNCT = "（【《「『“‘([{"
# 断在这些字之后 = 自然分句（"但是/而且/所以"起头，"……，是……"另起一行）
_GOOD_START = "但而就也都才却则或并且所因如若虽即"
# 断在这些字之前 = 一个新短语的开始（介词 / 连词起头："…… / 在做什么"）
_GOOD_BEFORE = "在把被对为从到向给让用跟与和或"
# 断在这些字之后读起来别扭：它们黏后一个字（"我的/猫"）
_BIND_AFTER = "的地得了着过们吗呢吧啊之"
# 断在这些字之前也读不通：它们回指前一个字（"……/的是"）
_BIND_BEFORE = "的是了着过们吗呢吧啊之"
# 单音节动词 / 介词：断在它们后面是中文排版的常规落点（"睡眠是 / 记忆的外挂"）
_GOOD_END = "是在有和与及把被对为以从到向给让用使跟同比将已不没会能要可"
# 多字虚词：不引分词依赖（这份脚本要在用户机器上零依赖跑），只收**高频虚词**——
# 它们不带话题色彩，任何稿都用得上，而且正是字符规则读不出来的那一类：
# 「为什么」的字面只是"为"(介词)+"什么"，逐字规则给"为"后断点 1.6（介词之后
# 是好断点），于是标题被切成「熬夜之后为 / 什么反而更清醒」。断点落在这些词
# 中间一律按"把词拦腰读断"计，比逐字规则准。
_WORDS = ("为什么", "什么", "怎么", "怎样", "这个", "那个", "哪个", "一个", "我们",
          "你们", "他们", "她们", "它们", "自己", "因为", "所以", "但是", "可是",
          "不过", "如果", "虽然", "即使", "而且", "并且", "或者", "还是", "就是",
          "不是", "没有", "已经", "可以", "可能", "应该", "需要", "觉得", "认为",
          "知道", "时候", "之后", "之前", "之间", "到底", "其实", "当然", "也许",
          "总是", "一直", "从来", "开始", "最后", "首先", "其次", "然后", "接着",
          "于是", "结果", "因此", "从而", "同时", "另外", "此外", "比如", "例如",
          "关于", "对于", "由于", "为了", "根据", "通过", "随着", "越来越", "这些",
          "那些", "这样", "那样", "多少", "一种", "一样", "一起", "一定", "所有",
          "每个", "每天", "第一", "第二", "第三", "反而", "甚至", "尤其", "特别",
          "几乎", "比较", "非常", "突然", "终于", "似乎", "只是")


def _glyph_w(ch):
    """一个字符的字宽（单位 = 1em，即一个汉字宽）。只用于折行与字号估算。"""
    if ch.isspace():
        return 0.3
    if ch.isascii():
        if ch.isdigit():
            return 0.56
        if ch.isalpha():
            return 0.58 if ch.islower() else 0.7
        return 0.4
    return 1.0


def _title_atoms(text):
    """切成不可再分的排版原子：连续半角字母数字串是一个原子，其余一字一个。"""
    out, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch.isascii() and (ch.isalnum() or ch in ".%+-/"):
            j = i + 1
            while j < n and text[j].isascii() and (text[j].isalnum() or text[j] in ".%+-/"):
                j += 1
            chunk = text[i:j]
            out.append((chunk, sum(_glyph_w(c) for c in chunk)))
            i = j
        else:
            out.append((ch, _glyph_w(ch)))
            i += 1
    return out


def _word_breaks(text, atoms):
    """落在多字词内部的原子断点（b 表示"在第 b 个原子之前断"）集合。"""
    offs, pos = [], 0
    for a, _w in atoms:
        offs.append(pos)
        pos += len(a)
    offs.append(pos)
    bad = set()
    for wd in _WORDS:
        i = text.find(wd)
        while i != -1:
            end = i + len(wd)
            for b in range(1, len(atoms)):
                if i < offs[b] < end:
                    bad.add(b)
            i = text.find(wd, i + 1)
    return bad


def _break_cost(atoms, b, bad=frozenset()):
    """在第 b 个原子之前断行的代价（0 最好，越大越难看）；None = 禁则不许断。"""
    prev, nxt = atoms[b - 1][0], atoms[b][0]
    if nxt[0] in _CLOSE_PUNCT or prev[-1] in _OPEN_PUNCT:
        return None                       # 行首闭标点 / 行尾开括号
    if prev[-1] in _CLOSE_PUNCT:
        return 0.0                        # 标点之后：天经地义的断点
    if b in bad:
        return 3.6                        # 把词拦腰读断（"为 / 什么"）
    if nxt[0] in _BIND_BEFORE:
        return 3.4                        # 回指前字的虚词打头
    if prev[-1] in _BIND_AFTER:
        return 3.4                        # 黏着字之后：几乎一定断错
    if nxt[0] in _GOOD_BEFORE:
        return 1.2                        # 介词起头：一个新短语的开始
    if nxt[0] in _GOOD_START:
        return 1.4                        # 连词起头：一个分句的开始
    if prev[-1] in _GOOD_END:
        return 1.6                        # 介词 / 判断动词之后
    return 3.0                            # 普通字之间：可能切在词里


def _best_split(atoms, k, bad=frozenset()):
    """把 atoms 切成恰好 k 行，代价最小。返回 (lines, 行宽列表, 断点代价) 或 None。"""
    m = len(atoms)
    if k < 1 or k > m:
        return None
    pref = [0.0]
    for _s, w in atoms:
        pref.append(pref[-1] + w)
    target = pref[m] / k
    inf = float("inf")
    dp = [[inf] * (m + 1) for _ in range(k + 1)]
    back = [[-1] * (m + 1) for _ in range(k + 1)]
    dp[0][0] = 0.0
    for j in range(1, k + 1):
        for i in range(j, m + 1):
            for s in range(j - 1, i):
                if dp[j - 1][s] == inf:
                    continue
                w = pref[i] - pref[s]
                # 行宽均衡按**相对偏差**算：与断点代价同一量纲（无量纲），
                # 0.05 的绝对平方差在 1.6~3.4 的断点代价面前几乎不存在——
                # 于是「缺觉的代价不是困，/ 是情绪先垮掉」的第三种切法
                # （6+2+7 字，中间一行只剩「困，」）会和 5+5+5 打平。均衡
                # 不是可有可无的修饰：它是「这块标题看起来是排过的」的那一半。
                c = dp[j - 1][s] + 2.5 * ((target - w) / target) ** 2
                if m > 1 and w < target * 0.42:
                    # 孤字行：中间一行只剩两三个字（「…… / 困， / ……」），
                    # 读作排版事故。旧写法只罚末行，中间那行无人看管。
                    c += 1.5
                if i < m:
                    bc = _break_cost(atoms, i, bad)
                    if bc is None:
                        continue
                    c += bc
                if c < dp[j][i]:
                    dp[j][i], back[j][i] = c, s
    if dp[k][m] == inf:
        return None
    cut, lines, widths = [], [], []
    i = m
    for j in range(k, 0, -1):
        s = back[j][i]
        lines.append("".join(a for a, _w in atoms[s:i]).strip())
        widths.append(pref[i] - pref[s])
        cut.append(s)
        i = s
    lines.reverse()
    widths.reverse()
    total_break = sum(_break_cost(atoms, b, bad) or 0.0
                      for b in cut[:-1] if 0 < b < m)
    return lines, widths, total_break


def fit_title(text, avail, cap, min_size=0.0, target_lines=2):
    """排一行巨型标题：返回 (lines, 字号 px)。

    候选行数 1..kmax 各求一次最优断点，比一个**无量纲**的分：
    `字号 × (1 − 0.09×断点代价) × 0.92^(行数−1) − 2×低于下限的像素`：
    干净的断法即使小一号也胜过把词切开的满幅字，多折一行要换来明显更大的字，
    可读下限是软的（只让"小字"输给"大字"，不淘汰候选）。字号取最长一行的字宽反推。

    `target_lines` 是**设计目标行数**（模板按这个行数 × 字号上限排的版面），
    不是行数上限：字多的标题允许折得比目标多一两行，条件是**纵向占地不变**
    ——「行数 × 字号 ≤ 目标行数 × 字号上限」。多一行就要按比例小一号，整块
    高度与设计稿相同，不会顶掉下面的章节表与句子流；只锁行数不锁高度时，
    18 字的标题被硬压进 2 行只有 73px（低于 84px 的可读下限），而同样的占地
    换成 3 行有 117px——同一个框，大三成的字。
    """
    text = str(text).strip()
    if not text:
        return [""], int(round(cap))
    atoms = _title_atoms(text)
    n = len(atoms)
    target = max(1, int(target_lines))
    budget = target * float(cap)          # 纵向占地上限（行数 × 字号，行距是公因子）
    floor = max(1.0, float(min_size))
    kmax = min(n, max(target, int(budget // floor))) if min_size > 0 else min(n, target + 2)
    bad = _word_breaks(text, atoms)
    best = None
    for k in range(1, kmax + 1):
        got = _best_split(atoms, k, bad)
        if not got:
            continue
        lines, widths, pen = got
        size = min(cap, avail / max(max(widths), 1e-6))
        # 纵向占地：多折一行就按比例小一号（夹到预算允许的最大字号），而不是
        # 把这条候选整个丢掉——丢掉等于"要么 2 行 73px，要么 3 行 139px 冲出
        # 版面"，两者都不成立。夹过之后 3 行 117px 与 2 行 176px 占地完全一样。
        size = min(size, budget / k)
        # 可读下限是**软**的：低于 min_size 的候选照样参赛，但每缺 1px 扣 2px 分。
        # 旧写法是硬 `continue`——最好的断法（逗号处，73px）因为低于 84 的下限被
        # 整条丢弃，候选表变空，落进兜底分支按 cap=176 硬折 10 字一行：1760px 的
        # 字塞进 936 的栏，标题从右边冲出画面、后半句看不见。溢出比小一号难看
        # 一万倍，下限只该让"小字"输给"大字"，不该让它输给"不存在"。
        gap = max(0.0, floor - size)
        # 三个扣分项都换成了**无量纲**的比例，不再是一枚换算成像素的常数：
        #   · 断点代价：每 1 点折掉 9% 字号（标点断 0、虚词断 ~12%、随便断 27%）；
        #     旧写法是 30px/点——在 152px 的标题上等价于 20%，在 60px 的标题上
        #     等价于 50%，同一把尺子在不同字号上量出完全不同的结果。
        #   · 多折一行：每多一行折掉 8% 的字号分——一行能放下就不折，多折一行
        #     得换来明显的字号增长才划算（9% 偏松，0.96 又拦不住「困，」那种孤行）。
        #   · 低于可读下限：每缺 1px 扣 2px——下限是软的，只是让"小字"输给"大字"。
        score = (size * (1.0 - 0.09 * pen) * (0.92 ** (k - 1))
                 - 2.0 * gap)
        if best is None or score > best[0]:
            best = (score, lines, size)
    if best is not None:
        # 向下取整：字号 × 最长行字宽必须 ≤ 栏宽，四舍五入会把 0.4% 的溢出
        # 塞进画面（实测算过 941 > 936 的一条）。
        return best[1], int(best[2])
    # 连候选原子都排不出来（空标题已在上游拦掉，剩一行一个字这种极端）：
    # 均分硬折，字号按折出来的行反推——**不能**回 cap，那是又一次溢出。
    n = len(text)
    parts = max(1, min(target, n))
    step = -(-n // parts)
    lines = [text[i:i + step] for i in range(0, n, step)]
    maxw = max(max(sum(_glyph_w(c) for c in ln), 1e-6) for ln in lines)
    return lines, int(min(cap, avail / maxw))


def title_lines_html(lines):
    """静态标题按行印出：每行一个 .t-line 块，行内不折（断点已经定死）。"""
    if len(lines) <= 1:
        return esc(lines[0] if lines else "")
    return "".join(f'<span class="t-line">{esc(x)}</span>' for x in lines)


def split_title_html(title, lines=None):
    """标题逐字拆成「裁窗 + 内层字」两层 span（.t-mk > .t-ch > .t-in）。

    与开屏 agenda 的揭示边同一套结构：字不透明、只被裁窗边推上来。
    空格也保留为 .t-sp，配合 white-space:pre 不能塌掉。
    lines 是 `fit_title` 已定好的行（断点只在那一处决定）；不传就整段一行。
    """
    if lines is None:
        lines = [str(title)]

    def _chars(chunk):
        out = []
        for ch in chunk:
            if ch.isspace():
                out.append('<span class="t-mk"><span class="t-ch t-sp">'
                           f'<span class="t-in">{esc(ch)}</span></span></span>')
            else:
                out.append('<span class="t-mk"><span class="t-ch">'
                           f'<span class="t-in">{esc(ch)}</span></span></span>')
        return "".join(out)

    if len(lines) == 1:
        # 单行也包一层 .t-line：揭示动效按「行」分组（一行一条补间），
        # 选择器写成 .t-line:nth-child(k) 就不能有"单行没有这层壳"的例外。
        return f'<span class="t-line">{_chars(lines[0])}</span>'
    return "".join(f'<span class="t-line">{_chars(line)}</span>' for line in lines)


def _kicker_line(tagline, cls):
    if not tagline:
        return ""
    return (f'<div class="{cls}"><span class="hero-kick-rule"></span>'
            f'<span class="hero-kick-text">{esc(tagline)}</span></div>')


def _meta_line(left, right=""):
    parts = [p for p in (left, right) if p]
    if not parts:
        return ""
    return f'<div class="hero-meta">{esc(" · ".join(parts))}</div>'


def masthead_html(seg, chapter_no=None, chapter_total=None, show_name=True):
    """刊头：页顶一条细线 + 左右两枚小字（栏目名 / 页码）。

    编辑主义的第一层信息——它不是装饰：一条横线把"版头"与"版心"分开，
    左边是这一页的栏目名（tagline），右边是本页在整期里的位置。
    两样都没有时返回空串（不生成空刊头）。

    show_name=False 时只留眉线 + 页码：statement 页正文里本来就有一行
    `.statement-tagline`（同一段 tagline 作落款），再在刊头写一遍就是
    同一句话出现两次。
    """
    tagline = str(seg.get("tagline") or "").strip()
    left = (f'<span class="mast-name">{esc(tagline)}</span>'
            if (tagline and show_name) else "")
    right = ""
    if chapter_no and chapter_total:
        right = (f'<span class="mast-page"><span class="mast-cur">{chapter_no:02d}</span>'
                 f'<span class="mast-slash">/</span>'
                 f'<span class="mast-tot">{chapter_total:02d}</span></span>')
    if not (left or right):
        return ""
    return (f'<div class="masthead" aria-hidden="true">'
            f'<span class="mast-rule"></span>{left}{right}</div>')


def folio_html(chapter_no=None):
    """章号水印：衬线巨型数字（只当背景层，读屏忽略）。

    它是这一页的身份——观众瞟一眼就知道"这是第几章"，不用回头找角标。
    没有章号的页（开屏/收尾/画布）不生成，否则每页都是水印、读不出特殊性。
    """
    if not chapter_no:
        return ""
    return (f'<div class="folio" aria-hidden="true">'
            f'<span class="folio-num">{chapter_no:02d}</span></div>')


def hero_cover_html(seg, rows, title_size, verse_html,
                    chapter_no=None, chapter_total=None, title_lines=None):
    """开屏钩子页：巨型标题 + 章节横排。

    rows 来自渲染器的 `_agenda_rows("opening", …)`（(序号, 标题, 时长)）。
    不渲染序时长的目录表——那正是「PPT 目录页」的来源；章节只留序号与标题，
    以横排卡片的形式压在标题之下，读作「这期的三条线」，不是「目录」。
    """
    sid = seg["id"]
    tagline = str(seg.get("tagline") or "").strip()
    chapters = "".join(
        f'<div class="hero-ch"><span class="hero-ch-i">{esc(idx)}</span>'
        f'<span class="hero-ch-t">{esc(name)}</span></div>'
        for idx, name, _dur in rows
    )
    chapters_html = (f'<div class="hero-chapters">{chapters}</div>'
                     if chapters else "")
    meta = _meta_line(f"全篇 {len(rows)} 章") if rows else ""
    return (
        '<div class="agenda-col hero-col">'
        '%s'
        '<div class="hero-top">%s%s</div>'
        '<div class="hero-main">'
        '<div class="title-reveal" id="rev-title-%s">'
        '<div class="seg-title hero-title" id="title-%s" '
        'style="font-size:%s">%s</div></div>'
        '<div class="hero-rule"></div>'
        '</div>'
        '%s'
        '%s'
        '</div>'
        % (masthead_html(seg, chapter_no, chapter_total, show_name=False),
           _kicker_line(tagline, "hero-kicker"),
           meta,
           sid, sid, title_size,
           split_title_html(seg["title"], lines=title_lines),
           chapters_html,
           verse_html)
    )


def recap_html(seg, rows, tail_rows, title_size, verse_html,
               chapter_no=None, chapter_total=None, title_lines=None):
    """结尾带走页：编辑式清单（大序号 + 结论），CTA 单独一行落款。"""
    sid = seg["id"]
    tagline = str(seg.get("tagline") or "").strip()
    meta = _meta_line("要点回顾", f"共 {len(rows)} 条") if rows else ""
    items = "".join(
        f'<div class="recap-row"><span class="recap-idx">{esc(idx)}</span>'
        f'<span class="recap-text">{esc(name)}</span></div>'
        for idx, name, _dur in rows
    )
    list_html = f'<div class="recap-list">{items}</div>' if items else ""
    cta = "".join(
        f'<div class="recap-cta"><span class="recap-arrow">{esc(idx)}</span>'
        f'<span class="recap-cta-text">{esc(name)}</span></div>'
        for idx, name, _dur in tail_rows
    )
    return (
        '<div class="agenda-col recap-col">'
        '%s'
        '<div class="hero-top">%s%s</div>'
        '<div class="title-reveal" id="rev-title-%s">'
        '<div class="seg-title recap-title" id="title-%s" '
        'style="font-size:%s">%s</div></div>'
        '%s%s%s'
        '</div>'
        % (masthead_html(seg, chapter_no, chapter_total, show_name=False),
           _kicker_line(tagline, "hero-kicker"),
           meta,
           sid, sid, title_size, title_lines_html(title_lines or [str(seg["title"])]),
           list_html, cta, verse_html)
    )


def _eyebrow_row(chapter_html, kicker_row):
    """把章节角标与 kicker 装进同一行弹性题头：角标永远右对齐、绝不压标题。"""
    if not chapter_html and not kicker_row:
        return ""
    return f'<div class="comp-eyebrow-row">{kicker_row}{chapter_html}</div>'


def statement_html(seg, title_size, kicker_row, chapter_html, verse_html,
                   chapter_no=None, chapter_total=None, title_lines=None):
    """文字海报页：超大标题即画面，副标题退成落款小字。无需配图。"""
    sid = seg["id"]
    tagline = str(seg.get("tagline") or "").strip()
    tag_html = (f'<div class="statement-tagline">{esc(tagline)}</div>'
                if tagline else "")
    return (
        '<div class="agenda-col statement-col">'
        '%s%s'
        '<div class="statement-main">'
        '<div class="title-reveal" id="rev-title-%s">'
        '<div class="seg-title statement-title" id="title-%s" '
        'style="font-size:%s">%s</div></div>'
        '<div class="statement-rule"></div>%s'
        '</div>'
        '%s'
        '</div>'
        % (masthead_html(seg, chapter_no, chapter_total, show_name=False),
           folio_html(chapter_no),
           sid, sid,
           title_size, title_lines_html(title_lines or [str(seg["title"])]),
           tag_html, verse_html)
    )


def points_html(seg, points, title_size, kicker_row, chapter_html, verse_html,
                chapter_no=None, chapter_total=None):
    """要点页：编号编辑列表，序号与要点同排，随旁白逐条落下。"""
    sid = seg["id"]
    rows = "".join(
        f'<div class="point-row"><span class="point-idx">{i:02d}</span>'
        f'<span class="point-text">{esc(txt)}</span></div>'
        for i, txt in enumerate(points, 1)
    )
    return (
        '<div class="agenda-col points-col">'
        '%s%s%s'
        '<div class="title-reveal" id="rev-title-%s">'
        '<div class="seg-title points-title" id="title-%s" '
        'style="font-size:%s">%s</div></div>'
        '<div class="points-list">%s</div>'
        '%s'
        '</div>'
        % (masthead_html(seg, chapter_no, chapter_total, show_name=not kicker_row),
           folio_html(chapter_no),
           _eyebrow_row(chapter_html, kicker_row), sid, sid, title_size,
           esc(seg["title"]), rows, verse_html)
    )
