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


def split_title_html(title):
    """标题逐字拆成「裁窗 + 内层字」两层 span（.t-mk > .t-ch > .t-in）。

    与开屏 agenda 的揭示边同一套结构：字不透明、只被裁窗边推上来。
    空格也保留为 .t-sp，配合 white-space:pre 不能塌掉。
    """
    out = []
    for ch in str(title):
        if ch.isspace():
            out.append('<span class="t-mk"><span class="t-ch t-sp">'
                       f'<span class="t-in">{esc(ch)}</span></span></span>')
        else:
            out.append('<span class="t-mk"><span class="t-ch">'
                       f'<span class="t-in">{esc(ch)}</span></span></span>')
    return "".join(out)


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
                    chapter_no=None, chapter_total=None):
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
        % (masthead_html(seg, chapter_no, chapter_total),
           _kicker_line(tagline, "hero-kicker"),
           meta,
           sid, sid, title_size,
           split_title_html(seg["title"]),
           chapters_html,
           verse_html)
    )


def recap_html(seg, rows, tail_rows, title_size, verse_html,
               chapter_no=None, chapter_total=None):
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
        % (masthead_html(seg, chapter_no, chapter_total),
           _kicker_line(tagline, "hero-kicker"),
           meta,
           sid, sid, title_size, esc(seg["title"]),
           list_html, cta, verse_html)
    )


def _eyebrow_row(chapter_html, kicker_row):
    """把章节角标与 kicker 装进同一行弹性题头：角标永远右对齐、绝不压标题。"""
    if not chapter_html and not kicker_row:
        return ""
    return f'<div class="comp-eyebrow-row">{kicker_row}{chapter_html}</div>'


def statement_html(seg, title_size, kicker_row, chapter_html, verse_html,
                   chapter_no=None, chapter_total=None):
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
           title_size, esc(seg["title"]), tag_html, verse_html)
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
        % (masthead_html(seg, chapter_no, chapter_total), folio_html(chapter_no),
           _eyebrow_row(chapter_html, kicker_row), sid, sid, title_size,
           esc(seg["title"]), rows, verse_html)
    )
