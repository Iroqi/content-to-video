# 第 1 步 · 推演图：声明结构与节奏，代码管排版

`layout:"diagram"` 是科普、机制解释与数据讲解的默认主力版式：你只写**图里有什么**（节点、边、层、数据项、公式项、行列）和可选的**第几句旁白演到哪**，代码负责几何布局、SVG 图形、语义色对比度、逐拍 GSAP 编排与页底单句字幕。

它与整页画布（`layout:"canvas"`）的分工很清楚：

- **画布**：模型自己手绘整张 SVG 与逐拍 `animate.steps`（上限最高，成本也最高），契约见 `references/canvas.md`。
- **推演图**：不写坐标、不写 `images.json`、不画 SVG，用 `diagram` 字段声明五种结构之一。适合绝大多数流程、因果、分层、对比数据、公式拆解与概念矩阵段。
- 两者都不依赖配图（`needs_image` 豁免）、页底默认都是单句 `plate` 字幕；推演图额外保留 HTML 标题与 `kicker` / 章节角标抬头行。`diagram` 页写 `subtitle:false` 时改用多行句子流。

## 字段与双向绑定

- `segments[i].layout` 必须是 `"diagram"`，且该段必须带 `diagram` 对象；反过来，写了 `diagram` 字段就必须把 `layout` 设为 `"diagram"`。source 与 manifest 两处入口用同一份校验器（`scripts/_diagram.py` 的 `validate_diagram`），未知键一律报错（`_` 开头的草稿键除外）。
- 文字规则与全稿一致：单行、不含分号与换行、HTML 自动转义，图内所有文字字号 ≥ 28px（对齐官方门禁的阅读字下限）。
- `id`（节点、边、层、数据项、公式项、行可选指定）须匹配 `^[A-Za-z][A-Za-z0-9_-]{0,23}$`：字母开头，只含字母、数字、`_`、`-`。它同时是 `show` / `focus` 寻址用的键。
- `tone`（可选）是颜色身份：命名色 `accent`（跟随本段强调色）、`cool`（蓝）、`warm`（橙）、`good`（绿）、`warn`（黄）、`bad`（红）、`muted`（灰），或安全的 `#rrggbb` 十六进制色值。文字色自动过 WCAG 对比度保底；同一概念跨页请沿用同一个 `tone` 与段落 `accent`。
- 数量上限与字数上限在超限时报错并提示当前长度，不靠硬塞换行。

## 五种 kind 的写法与上限

### 1. `flow`：机制流程、因果链、回路环流

| 字段 | 类型 | 约束 |
|---|---|---|
| `kind` | `"flow"` | 必填 |
| `nodes` | `[{id, label, sub?, tone?}]` | 2–6 个节点；`label` ≤ 10 字，`sub` ≤ 14 字 |
| `edges` | `[{from, to, label?, id?, tone?}]` | 可省略（默认按声明顺序首尾相连）；≤ 9 条；`from`/`to` 必须指向已声明节点 id；不允许自环；`label` ≤ 8 字 |
| `cycle` | `bool` | 可选，默认 false；写 `true` 排成椭圆环流（适合正反馈、循环过程） |
| `center` | `string` | 可选，≤ 8 字；`cycle:true` 时的中心圆核文字 |

- 普通流程自动做拓扑分层：竖屏从上到下分层排布，横屏从左到右分层排布；同层多节点自动并排。
- 指向更早层级的边（`rank(to) ≤ rank(from)`）自动画成外侧**虚线绕行回边**，不需要额外参数；`cycle:true` 画椭圆环上的外凸弧线箭头。
- 边 `id` 可省略（默认 `e0`、`e1`…），显式写时不得与节点 id 或其它边 id 重复。

### 2. `layers`：分层剖面、结构层级、优先级堆栈

| 字段 | 类型 | 约束 |
|---|---|---|
| `layers` | `[{id?, label, sub?, tag?, tone?}]` | 2–5 层，按数组顺序自上而下；`label` ≤ 10 字，`sub` ≤ 16 字，`tag` ≤ 8 字 |
| `id` | 可选 | 缺省自动编号 `l0`、`l1`… |

每层左侧序号、主标签与说明，右侧可选 `tag` 胶囊（放数值、温度、距离等短标签）。越靠后的层色调叠加越深，形成剖面纵深。

### 3. `chart`：横条、柱状与折线数据对比

| 字段 | 类型 | 约束 |
|---|---|---|
| `style` | `"bar"` / `"col"` / `"line"` | 可选，默认 `"bar"`：横条（类别占比）、`col` 竖柱（离散量对比）、`line` 折线（随时间趋势） |
| `items` | `[{id?, label, value, display?, tone?}]` | 2–6 项；`label` ≤ 10 字；`value` 为非负有限数；`display` 可选 ≤ 8 字（自定义上屏读数如 `"78%"`） |
| `unit` | `string` | 可选，≤ 6 字，画在坐标区左上角（如 `"%"`、`"℃"`） |
| `max` | 正数 | 可选，坐标轴上限；不写时自动取整到合适刻度 |
| `highlight` | 序号或 id | 可选，0–len(items)-1 的整数或某项 id；不写时默认最高项用 `accent` 色、其余用 `cool` 色 |

- 所有 `value` 都按统一标尺反算高度/宽度，刻度与网格线常驻。
- `bar` / `col` 的轴标签常驻，彩条与数值按句序生长（直接补间几何宽高，不拉伸文字）；`line` 主线从首拍描出，数据点与数值按句序点亮。

### 4. `formula`：公式拆解与符号释义联动

`terms` 为 2–7 项的数组，每项是**字符串**或 `{id?, t, note?, tone?}` 对象：

- `t`：公式片段，≤ 10 字（如 `"E"`、`"="`、`"m"`、`"×"`、`"c²"`）。纯运算符（`= + - − × ÷ * / ≈ → ← < > ≤ ≥` 等）自动缩小字号、居中排布。
- `note`：可选，≤ 14 字，给符号写一句人话解释（如 `"质量"`、`"光速平方"`）。有 `note` 的非运算符会自动在下半区生成一张释义卡，**公式 token 与它下方的释义卡在同一组里同亮同暗**。
- 不写 `cues` 时，运算符自动并入前一个符号那一拍，保证 `=`、`×` 不会单独孤零零出现一拍。

### 5. `matrix`：多维度对照矩阵

| 字段 | 类型 | 约束 |
|---|---|---|
| `cols` | 字符串数组 | 2–3 列标题，每个 ≤ 8 字 |
| `rows` | `[{id?, label, values}]` | 2–4 行；`label` ≤ 8 字；`values` 必须是与 `cols` 等长的字符串数组，每格 ≤ 10 字 |

列表头内建寻址 id 为 `c0`、`c1`（`c2`），始终在场；行 id 可自定义（缺省 `r0`、`r1`…，不能与 `c0`/`c1`/`c2` 重名）。不写 `cues` 时按行逐行点亮；在显式 `cues` 里 `focus` 某个 `c{j}` 可给该列表头加聚光环。

## 节奏：`cues` 与 `beats` 怎么选

两种节奏来源，按需要二选一（不写 `cues` 时也可配 `beats`）：

1. **不写 `cues`（最省事）**：代码把主元素按句序摊派——首拍固定在第 0 句，后续元素摊到后续句序。若本段写了 `beats`（形如 `[{"on": 0, "change": "..."}]`），摊派时优先采用 `beats` 的 `on` 句序。自动编排只做「累加揭示 + 当前元素聚光环」，**不会把讲过的节点压暗**，整段结束画面完整明亮。
2. **写显式 `cues`**：每条形如 `{"on": 0, "show": [...], "focus": [...], "note": "..."}`：
   - `on`：非负整数句序（0 = 本段第一句旁白），同一段内不得重复，条数 1–12 条；`on` 若超出本段最终句数，`beats` 审计会按越界报错。建议只在句末终止标点切分的句子上落拍（分句规则见 `references/writing.md`「字段规范」）。
   - `show`：从这一拍开始出场的元素 id 数组（此后保持出场，默认继承）。
   - `focus`：这一拍重点聚焦的 id 数组。显式 `cues` 模式下，已出场但不在 `focus` 里的元素压暗到 `0.62` 不透明度并给聚焦元素加描边光环；不写 `focus` 则取 `show`，两者都不写则继承上一拍 `focus`。
   - `note`：可选，≤ 22 字，页底舞台下方出现的单条注释胶囊，下一拍有新 `note` 时先淡出再淡入。只有 `on` 落在第 0 拍的注释从段首可见，后面的注释到点才会出现。

未在任何 `show` 里点名过的元素视为常驻结构（坐标网格、轴标签、表头等不在 `diagram_element_ids` 寻址范围内的结构本来就常驻），始终可见。

## 一个可跑的六段示例

下面这份覆盖环流（`flow` + `cycle`）、分层（`layers`）、柱状（`chart` + `col`）、横条（`chart` + `bar`）、公式（`formula`）与矩阵（`matrix`），其中机制段用显式 `cues` 精确锁句序，其余用自动编排：

```json
{
  "title": "热量如何变成电",
  "opening": "一块烧红的金属和一根导线之间，到底发生了什么？",
  "segments": [
    {"id": "seg1", "title": "热机把热变成往复运动", "kicker": "第 1 步 · 热端",
     "layout": "diagram", "accent": "#fb923c",
     "diagram": {"kind": "flow", "cycle": true, "center": "卡诺循环",
                 "nodes": [{"id": "heat", "label": "吸热", "tone": "warm"},
                           {"id": "exp", "label": "膨胀做功", "tone": "accent"},
                           {"id": "cool", "label": "放热", "tone": "cool"},
                           {"id": "comp", "label": "压缩回位", "tone": "muted"}]},
     "text": "热机并不是把热量直接倒进导线。它先让工质吸热膨胀，推动活塞对外做功。再把余热排向冷端，压缩工质回到起点，开始下一轮。",
     "takeaway": "热先推动机械循环"},
    {"id": "seg2", "title": "蒸汽机到汽轮机的三层结构", "kicker": "第 2 步 · 结构",
     "layout": "diagram", "accent": "#38bdf8",
     "diagram": {"kind": "layers",
                 "layers": [{"label": "锅炉热源", "sub": "燃料化学能转为水蒸气势能", "tag": "500℃"},
                            {"label": "高压汽轮机", "sub": "蒸汽冲击叶片高速旋转", "tag": "3000rpm"},
                            {"label": "冷凝与回水", "sub": "凝结放热维持压差", "tag": "真空"}]},
     "text": "现代火电厂把这条循环拆成三层。锅炉负责造出高温高压蒸汽，汽轮机用叶片接住蒸汽的动能。冷凝器在末端制造真空，让蒸汽持续往前冲。",
     "takeaway": "靠压差维持连续流动"},
    {"id": "seg3", "title": "一台机组的能量都去了哪", "kicker": "第 3 步 · 能量账",
     "layout": "diagram", "accent": "#fbbf24",
     "diagram": {"kind": "chart", "style": "col", "unit": "%",
                 "items": [{"id": "loss1", "label": "烟气散热", "value": 8},
                           {"id": "gen", "label": "发出电能", "value": 45},
                           {"id": "cooling", "label": "冷却排热", "value": 47}]},
     "text": "算一笔能量账，燃料的热量并没有全变成电。大约百分之四十五变成电能输出，剩下大半顺着冷却水排走了。这也是热机效率长期卡在瓶颈的原因。",
     "takeaway": "一半以上的热被排走"},
    {"id": "seg4", "title": "温差直接发电的效率差多少", "kicker": "第 4 步 · 换条路",
     "layout": "diagram", "accent": "#2dd4bf",
     "diagram": {"kind": "chart", "style": "bar", "unit": "%", "highlight": "steam",
                 "items": [{"id": "steam", "label": "汽轮机", "value": 45},
                           {"id": "teg", "label": "热电片", "value": 6},
                           {"id": "pv", "label": "光伏", "value": 24}]},
     "text": "如果不用机械传动，能不能让温差直接发电？热电半导体确实可以，但目前商用效率只有百分之六左右。它的强项不在大功率，而在回收废热。",
     "takeaway": "热电片适合捡废热"},
    {"id": "seg5", "title": "塞贝克效应写成一个公式", "kicker": "第 5 步 · 微观原理",
     "layout": "diagram", "accent": "#a78bfa",
     "diagram": {"kind": "formula",
                 "terms": [{"t": "U", "note": "热电电压", "tone": "accent"},
                           "=", {"t": "S", "note": "塞贝克系数", "tone": "warm"},
                           "×", {"t": "ΔT", "note": "两端温差", "tone": "cool"}],
                 "cues": [{"on": 0, "show": ["t0", "t1"], "focus": ["t0"], "note": "两端出现的电势差 U"},
                          {"on": 1, "show": ["t2", "t3"], "focus": ["t2"], "note": "材料本性决定 S 大小"},
                          {"on": 2, "show": ["t4"], "focus": ["t4"], "note": "温差越大，电压越高"}]},
     "text": "背后的规律叫塞贝克效应。温差作用在导体或半导体两端，热端载流子往冷端跑，就攒出电压 U。电压大小正比于材料系数 S 乘以两端温差 ΔT。",
     "takeaway": "电压正比于温差"},
    {"id": "seg6", "title": "四条发电路线怎么选", "kicker": "第 6 步 · 适用边界",
     "layout": "diagram", "accent": "#52d49a",
     "diagram": {"kind": "matrix", "cols": ["蒸汽机组", "热电片"],
                 "rows": [{"label": "功率规模", "values": ["百万千瓦级", "毫瓦到百瓦"]},
                          {"label": "核心优势", "values": ["规模效率最高", "无运动部件"]},
                          {"label": "最佳场景", "values": ["大型集中电站", "深空与废热回收"]}]},
     "text": "于是选哪条路线就看场景。大型集中电站仍然靠蒸汽机组拿规模效率，深空探测和工业废热回收则偏爱安静耐用的热电片。物理定律不变，工程选择只是边界不同。",
     "takeaway": "按功率与场景选路线"}
  ],
  "closing": "热变电不是魔法，是循环、温差和能量账。",
  "cta": "关注我们"
}
```

```bash
python scripts/run.py --source segments_source.json --dry-run
python scripts/run.py --source segments_source.json -o audio_output --until html
```

## 与其它版式怎么选

- 抽象原理、具象物体外观、场景氛围 → ImageGen 配图 + 默认槽位版式，见 `references/imagery.md`。
- 一句金句结论、编号文字要点、自定义小卡拼接 → `statement` / `points` / `blocks`，见 `references/blocks.md`。
- 流程 / 因果 / 环流 → `diagram` 的 `flow`；层级结构 → `layers`；带数字的量对比与趋势 → `chart`；公式与符号含义 → `formula`；多维方案选型 → `matrix`。
- 需要非常规视觉（微观剖面手绘、连续物理参数驱动几何变形、定制参数曲线）→ 才上 `layout:"canvas"` 手写 SVG 与 `animate`，见 `references/canvas.md` 与 `references/motion.md`。

## 验收与常见坑

1. **图内元素命名稳定**：一旦在 `cues` 里引用了 id，后面改 `label` 文案不用改 `cues`；改 `id` 要同步改所有引用它的 `show`/`focus`。
2. **一句一拍，别把一步拍成三句话**：`cues` 的 `on` 是句序不是秒数；一句里塞三个事实会让画面只能对上其中一个。句序切分与 `beats` 越界规则见 `references/motion.md` 与 `references/science.md`。
3. **不用给推演图找配图**：`diagram` 页本身即主画面，缺图检查不点名它；`images.json` 里也不需要为它写 `src`。
4. **交付前照旧跑门禁**：`python scripts/run.py --source segments_source.json --until check` 过官方版式门禁，成片再跑 `--perceptual` 与人工 contact sheet 复核，见 `references/look.md`「交付前四道」。
