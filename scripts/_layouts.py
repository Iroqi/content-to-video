#!/usr/bin/env python3
"""版式注册表：每种页级 layout 的元数据只在这里写一份。

此前版式的"身份"被拆成五份互相指认的元组散在 `_segments.py` 里
（LAYOUT_VALUES / CONTENT_ONLY_LAYOUTS / STRUCTURAL_ONLY_LAYOUTS /
NO_IMAGE_LAYOUTS / NO_SLOT_LAYOUTS / FULL_BLEED_LAYOUTS / PAIRED_LAYOUTS）——
加一种版式要在五处各改一行，任何一处漏改都是静默分派错误（比如配图覆盖率把
一块文字页算进去、或者观感门禁拿槽位几何去量一页纯排版）。这里收成一张表，
其余集合全部由表推出；新增一种版式只改这一处 + 渲染侧对应分派。

字段语义（都是"作者选它时要承担的后果"，校验与门禁从这些列读）：
  content_only    只能写在内容段（statement / points / blocks / diagram）
  structural_only 只能写在 opening / closing（hero；agenda 另在 _validate_layout
                  里按"投影卡"单独拦）
  no_image        不依赖配图素材：needs_image 豁免、覆盖率不算它
  no_slot         页面没有配图槽：观感门禁的槽位几何判据跳过它
  full_bleed      配图铺满整幅（canvas）：转场归零、图槽量整页
  paired          images.json 里要一对图（compare）：条目形状按两份校验

渲染侧的三列（`_prepare_card` / `_assemble_card` 从这些列读，不再自己 if 一串
版式字面量——此前"哪个版式挂哪个卡片类名、走不走组件列"全在渲染器里硬编码，
加一种版式要同时改注册表与渲染器两处，漏改一处就静默按槽位渲染）：
  card_class      卡片 `<div class="clip seg-card <这个>">` 的版式后缀（槽位版式 = ""）
  component       由 `_components.py` / `_blocks.py` / `_diagram.py` 出整列 DOM 的那几档
  caption         允许页底单句字幕层（canvas 整页画布；diagram 推演图页也用同一字幕层）
"""
from collections import namedtuple

LayoutSpec = namedtuple(
    "LayoutSpec",
    "id content_only structural_only no_image no_slot full_bleed paired"
    " card_class component caption")

# 表序即 LAYOUT_VALUES 的报错顺序（保持稳定，别随手重排）。
LAYOUT_SPECS = (
    LayoutSpec("canvas", False, False, False, False, True, False,
               "seg-canvas", False, True),
    LayoutSpec("compare", False, False, False, False, False, True,
               "", False, False),
    LayoutSpec("agenda", False, True, False, True, False, False,
               "agenda-card", False, False),
    LayoutSpec("hero", False, True, False, True, False, False,
               "hero-card", True, False),
    LayoutSpec("statement", True, False, True, True, False, False,
               "statement-card", True, False),
    LayoutSpec("points", True, False, True, True, False, False,
               "points-card", True, False),
    LayoutSpec("blocks", True, False, True, True, False, False,
               "blocks-card", True, False),
    LayoutSpec("diagram", True, False, True, True, False, False,
               "diagram-card", True, True),
)

LAYOUT_BY_ID = {s.id: s for s in LAYOUT_SPECS}


def _ids(pred):
    return tuple(s.id for s in LAYOUT_SPECS if pred(s))


LAYOUT_VALUES = tuple(s.id for s in LAYOUT_SPECS)
CONTENT_ONLY_LAYOUTS = _ids(lambda s: s.content_only)
STRUCTURAL_ONLY_LAYOUTS = _ids(lambda s: s.structural_only)
NO_IMAGE_LAYOUTS = _ids(lambda s: s.no_image)
NO_SLOT_LAYOUTS = _ids(lambda s: s.no_slot)
FULL_BLEED_LAYOUTS = _ids(lambda s: s.full_bleed)
PAIRED_LAYOUTS = _ids(lambda s: s.paired)
COMPONENT_LAYOUTS = _ids(lambda s: s.component)
CAPTION_LAYOUTS = _ids(lambda s: s.caption)
# 卡片类名表：layout id → `<div class="clip seg-card …">` 上那一个类（槽位版式
# 不在表里 = 无后缀）。渲染器拼卡头时查这一张，不写 if 链。
CARD_CLASS_BY_LAYOUT = {s.id: s.card_class for s in LAYOUT_SPECS if s.card_class}

assert set(CONTENT_ONLY_LAYOUTS) | set(STRUCTURAL_ONLY_LAYOUTS) <= set(LAYOUT_VALUES)
assert set(COMPONENT_LAYOUTS) <= set(LAYOUT_VALUES)
