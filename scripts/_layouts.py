#!/usr/bin/env python3
"""版式注册表：每种页级 layout 的元数据只在这里写一份。

此前版式的"身份"被拆成五份互相指认的元组散在 `_segments.py` 里
（LAYOUT_VALUES / CONTENT_ONLY_LAYOUTS / STRUCTURAL_ONLY_LAYOUTS /
NO_IMAGE_LAYOUTS / NO_SLOT_LAYOUTS / FULL_BLEED_LAYOUTS / PAIRED_LAYOUTS）——
加一种版式要在五处各改一行，任何一处漏改都是静默分派错误（比如配图覆盖率把
一块文字页算进去、或者观感门禁拿槽位几何去量一页纯排版）。这里收成一张表，
其余集合全部由表推出；新增一种版式只改这一处 + 渲染侧对应分派。

字段语义（都是"作者选它时要承担的后果"，校验与门禁从这些列读）：
  content_only    只能写在内容段（statement / points / blocks）
  structural_only 只能写在 opening / closing（hero；agenda 另在 _validate_layout
                  里按"投影卡"单独拦）
  no_image        不依赖配图素材：needs_image 豁免、覆盖率不算它
  no_slot         页面没有配图槽：观感门禁的槽位几何判据跳过它
  full_bleed      配图铺满整幅（canvas）：转场归零、图槽量整页
  paired          images.json 里要一对图（compare）：条目形状按两份校验
"""
from collections import namedtuple

LayoutSpec = namedtuple(
    "LayoutSpec",
    "id content_only structural_only no_image no_slot full_bleed paired")

# 表序即 LAYOUT_VALUES 的报错顺序（保持稳定，别随手重排）。
LAYOUT_SPECS = (
    LayoutSpec("canvas", False, False, False, False, True, False),
    LayoutSpec("compare", False, False, False, False, False, True),
    LayoutSpec("agenda", False, True, False, True, False, False),
    LayoutSpec("hero", False, True, False, True, False, False),
    LayoutSpec("statement", True, False, True, True, False, False),
    LayoutSpec("points", True, False, True, True, False, False),
    LayoutSpec("blocks", True, False, True, True, False, False),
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

assert set(CONTENT_ONLY_LAYOUTS) | set(STRUCTURAL_ONLY_LAYOUTS) <= set(LAYOUT_VALUES)
