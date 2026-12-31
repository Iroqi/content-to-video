#!/usr/bin/env python3
"""场景块：把一页拆成几块可换的积木（layout:"blocks"）。

版式一直只有"整页一张图 / 标题+图槽+句子流 / 一句海报 / 编号要点"几种固定
形状，一页只能整体选一种模板——信息类型换一下就必须换版式，换版式又得重排
整页。场景块把这一层拆开：一页里可以同时放一个大数字、一条引文、两张对照，
每块只声明"我要表达什么"，块型自己决定长什么样。

块型登记在 `BLOCK_TYPES`：每块自带字段白名单、校验与 HTML 产出。加一种块型
= 加一条注册项（+ composition.css 里一组 .blk-* 规则），不改本文件之外的
分派逻辑；`_source_schema` / `_manifest_schema` / 渲染器都只认这张表。

页面结构（由 blocks_html 拼）：
  kicker 行 + 标题 + 块栈（.blocks-list 内按顺序排）+ 句子流
块栈内的块按旁白句子均匀绑定入场（_blocks_lines），不要求作者手写 beats。
"""
import html as _html

from _validate import _reject_unknown_keys, _validate_display_text  # noqa: E402
from _components import masthead_html, folio_html  # noqa: E402

# ── 作者决策阈值（改动会改变写稿写法，登记在 tests/check_numbers.py）──────────
BLOCKS_MAX = 4            # 一页最多几块：竖屏块栈高有限，再多压到句子流
STAT_VALUE_MAX = 10       # 大数字字数上限（含单位符号）
STAT_LABEL_MAX = 16       # 大数字说明字数上限
QUOTE_TEXT_MAX = 36       # 引文正文上限（两行以内）
QUOTE_BY_MAX = 14         # 引文出处上限
BULLET_ITEMS_MAX = 4      # 清单页最多几条
BULLET_ITEM_MAX = 18      # 清单每条字数上限
STEP_ITEMS_MAX = 4        # 步骤最多几步（横排一行的格数）
STEP_ITEM_MAX = 12        # 步骤每步字数上限
CMP_TEXT_MAX = 16         # 对照两侧各自的正文上限
CMP_LABEL_MAX = 6         # 对照两侧的标签上限


def esc(value):
    """标准 HTML 转义（属性与文本同一档，与 html_renderer.esc 同源）。"""
    return _html.escape(str(value), quote=True)


def _line(value, where, limit):
    """上墙单行文字校验：非空字符串、无换行、无分号、不超字数。"""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where} 必须是非空字符串")
    text = value.strip()
    if "\n" in text or "\r" in text:
        raise ValueError(f"{where} 必须是单行文字（不含换行）")
    _validate_display_text(text, where)
    if len(text) > limit:
        raise ValueError(
            f"{where}（{text!r}）有 {len(text)} 字，超过上限 {limit} 字"
            "——积木页每块占的是固定高度，超长会挤到下一块或句子流")
    return text


def _items(block, where, min_items, max_items, item_limit):
    """清单/步骤共用的数组字段校验：长度区间 + 每条走 _line。"""
    raw = block.get("items")
    if not isinstance(raw, list) or not raw:
        raise ValueError(
            f"{where} 的 'items' 必须是非空字符串数组（{min_items}–{max_items} 条）")
    if len(raw) < min_items or len(raw) > max_items:
        raise ValueError(
            f"{where} 的 'items' 有 {len(raw)} 条，超出 {min_items}–{max_items} 条范围")
    return [_line(x, f"{where} 的 items[{i}]", item_limit)
            for i, x in enumerate(raw)]


def _validate_stat(block, where):
    _line(block.get("value"), f"{where} 的 'value'", STAT_VALUE_MAX)
    _line(block.get("label"), f"{where} 的 'label'", STAT_LABEL_MAX)


def _render_stat(block, _i):
    return (
        '<div class="block-item blk-stat">'
        f'<div class="blk-stat-value">{esc(block["value"].strip())}</div>'
        f'<div class="blk-stat-label">{esc(block["label"].strip())}</div>'
        '</div>')


def _validate_quote(block, where):
    _line(block.get("text"), f"{where} 的 'text'", QUOTE_TEXT_MAX)
    if block.get("by") is not None:
        _line(block.get("by"), f"{where} 的 'by'", QUOTE_BY_MAX)


def _render_quote(block, _i):
    by = (block.get("by") or "").strip()
    by_html = (f'<div class="blk-quote-by">— {esc(by)}</div>' if by else "")
    return (
        '<div class="block-item blk-quote">'
        f'<div class="blk-quote-text">“{esc(block["text"].strip())}”</div>'
        f'{by_html}'
        '</div>')


def _validate_bullets(block, where):
    _items(block, where, 2, BULLET_ITEMS_MAX, BULLET_ITEM_MAX)


def _render_bullets(block, _i):
    rows = "".join(
        '<div class="blk-bullet"><span class="blk-bullet-dot"></span>'
        f'<span class="blk-bullet-text">{esc(x.strip())}</span></div>'
        for x in block["items"]
    )
    return f'<div class="block-item blk-bullets">{rows}</div>'


def _validate_steps(block, where):
    _items(block, where, 2, STEP_ITEMS_MAX, STEP_ITEM_MAX)


def _render_steps(block, _i):
    rows = "".join(
        f'<div class="blk-step"><span class="blk-step-idx">{j:02d}</span>'
        f'<span class="blk-step-text">{esc(x.strip())}</span></div>'
        for j, x in enumerate(block["items"], 1)
    )
    return f'<div class="block-item blk-steps">{rows}</div>'


def _cmp_side(block, side, where):
    obj = block.get(side)
    if not isinstance(obj, dict):
        raise ValueError(f"{where} 的 '{side}' 必须是对象（含 label 与 text）")
    _reject_unknown_keys(obj, ("label", "text"), f"{where} 的 '{side}'")
    _line(obj.get("label"), f"{where} 的 {side}.label", CMP_LABEL_MAX)
    _line(obj.get("text"), f"{where} 的 {side}.text", CMP_TEXT_MAX)
    return obj


def _validate_compare(block, where):
    _cmp_side(block, "left", where)
    _cmp_side(block, "right", where)


def _render_compare(block, _i):
    def side(cls, obj):
        return (
            f'<div class="blk-cmp {cls}">'
            f'<div class="blk-cmp-label">{esc(obj["label"].strip())}</div>'
            f'<div class="blk-cmp-text">{esc(obj["text"].strip())}</div></div>')
    return (
        '<div class="block-item blk-compare">'
        + side("blk-cmp-l", block["left"])
        + '<div class="blk-cmp-vs">VS</div>'
        + side("blk-cmp-r", block["right"])
        + '</div>')


class BlockSpec:
    """块型的注册项：字段白名单由 keys 决定，validate/render 各自自包含。"""

    __slots__ = ("id", "keys", "validate", "render")

    def __init__(self, id, keys, validate, render):
        self.id = id
        self.keys = ("type",) + tuple(keys)
        self.validate = validate
        self.render = render


BLOCK_TYPES = {
    "stat": BlockSpec("stat", ("value", "label"), _validate_stat, _render_stat),
    "quote": BlockSpec("quote", ("text", "by"), _validate_quote, _render_quote),
    "bullets": BlockSpec("bullets", ("items",), _validate_bullets, _render_bullets),
    "steps": BlockSpec("steps", ("items",), _validate_steps, _render_steps),
    "compare": BlockSpec("compare", ("left", "right"),
                         _validate_compare, _render_compare),
}


def validate_blocks(blocks, where):
    """`layout:"blocks"` 的 blocks 字段：1–BLOCKS_MAX 块，每块过自己的块型校验。"""
    if not isinstance(blocks, list) or not blocks:
        raise ValueError(
            f"{where} 的 'blocks' 必须是非空数组（1–{BLOCKS_MAX} 块，每块含 type 与"
            '该块型的字段，如 {"type": "stat", "value": "73%", "label": "完播率"}）')
    if len(blocks) > BLOCKS_MAX:
        raise ValueError(
            f"{where} 的 'blocks' 有 {len(blocks)} 块，超过上限 {BLOCKS_MAX} 块"
            "——一页只放最值得看的那几块，其余放进旁白或拆到下一段")
    for i, block in enumerate(blocks):
        bwhere = f"{where} 的 blocks[{i}]"
        if not isinstance(block, dict):
            raise ValueError(f"{bwhere} 必须是对象")
        kind = block.get("type")
        spec = BLOCK_TYPES.get(kind)
        if spec is None:
            raise ValueError(
                f"{bwhere} 的 type={kind!r} 不是合法块型：只接受 "
                f"{'、'.join(repr(k) for k in BLOCK_TYPES)}")
        _reject_unknown_keys(block, spec.keys, bwhere)
        spec.validate(block, bwhere)


def blocks_list_html(blocks):
    """块栈的 HTML：第 i 块的类名固定为 .block-item（入场补间按 nth-child 选）。"""
    return "".join(BLOCK_TYPES[b["type"]].render(b, i)
                   for i, b in enumerate(blocks))


def blocks_html(seg, blocks, title_size, kicker_row, chapter_html, verse_html,
                chapter_no=None, chapter_total=None):
    """积木页整列：刊头 + 题头组 + 标题 + 块栈 + 句子流（与 points/statement 同骨架）。"""
    sid = seg["id"]
    eyebrow_row = (f'<div class="comp-eyebrow-row">{kicker_row}{chapter_html}</div>'
                   if (chapter_html or kicker_row) else "")
    return (
        '<div class="agenda-col blocks-col">'
        '%s%s%s'
        '<div class="title-reveal" id="rev-title-%s">'
        '<div class="seg-title blocks-title" id="title-%s" '
        'style="font-size:%s">%s</div></div>'
        '<div class="blocks-list">%s</div>'
        '%s'
        '</div>'
        % (masthead_html(seg, chapter_no, chapter_total, show_name=not kicker_row),
           folio_html(chapter_no),
           eyebrow_row, sid, sid, title_size,
           esc(seg["title"]), blocks_list_html(blocks), verse_html)
    )
