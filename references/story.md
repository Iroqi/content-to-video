# 第 1 步 · Story IR 语义分镜编译

`scripts/story.py` 把「语义分镜」（Story IR）编译成 `segments_source.json`（以及可选的 `images.json` 与素材复制）。它是**可选入口**：你也可以直接手写 `segments_source.json`（见 `references/writing.md`），两条路殊途同归，编译产物走的是同一份契约校验。

分工原则：LLM 负责判断这一幕在讲什么、属于哪种语义结构；编译器只做确定性映射、契约自校验与容量兜底——不猜测散文语义、不硬截文字、不代写旁白。

## 一条命令

```bash
python scripts/story.py --story story.json --out segments_source.json \
    --project hf-project --reference ref.txt --strict-facts --json
```

- `--story`：Story IR JSON 路径（必填）。
- `--out`：输出的 `segments_source.json` 路径（必填）。
- `--project`：项目目录。场景里写了 `image` 时必须给：源路径相对 **Story IR 文件所在目录** 解析，复制到 `<project>/images/<sid><ext>`，并在 `<project>/images.json` 写好映射（视频自动标 `type: "video"`）。
- `--images-out`：自定义 `images.json` 写入位置（默认 `<project>/images.json`；请放在项目根目录，保证 `src` 相对它解析）。
- `--reference`：原始资料文本路径。回查旁白、标题、要点里带量纲或具体数值（如 `37.5%`、`18万`）是否在资料中出现过，结果判词为 `ungrounded_number`。
- `--strict-facts`：配合 `--reference` 使用。一旦发现资料中查不到的数字，**退出码 5，不写任何产物、不复制图片**。不加此旗标时只打印告警、照常输出。
- `--json`：输出编译摘要（产物路径、场景数、配图数、容量回退告警、无出处数字列表）。

退出码：`0` 成功；`2` 参数、JSON、契约或素材文件错误；`5` `--strict-facts` 事实闸拦截。

## Story IR 顶层与通用字段

顶层只认这些键：`title`（或 `topic`）、`scenes`（兼容 `segments` 数组）、以及透传给稿件顶层的 `opening` / `closing` / `cta` / `opening_title` / `closing_title` / `opening_tagline` / `closing_tagline` / `opening_speed` / `closing_speed` / `opening_layout` / `closing_layout` / `speakers`。未知顶层字段会被稿件契约拦截。

每个场景：

| 字段 | 说明 |
| --- | --- |
| `id` | 可选。不以 `seg` 开头会自动补 `seg-` 前缀，非法字符归一为 `-`，跨段自动去重 |
| `type` | 场景语义类型（兼容别名 `kind`），缺省 `visual`；未知类型直接报错，不静默降级 |
| `title` | 上墙短标题。缺省取旁白首个不超过 22 字的分句，太长则用「要点 N」，不硬截半句 |
| `say` | 旁白（字符串或字符串数组，数组自动补齐句号拼接）。兼容别名 `narration`、`text`；也可用 `dialogue` + 顶层 `speakers` |
| `image` | 可选，图片或视频源路径（如 `assets/chart.png`、`clips/demo.mp4`） |
| 透传字段 | `kicker` / `tagline` / `takeaway` / `accent` / `speed` / `voice_id` / `voice_style` / `subtitle` / `beats` |

**旁白必填**：每个场景必须有 `say`/`text`/`narration` 或 `dialogue`，编译器不会替你编一段旁白凑契约。

## 场景类型对照表

| `type` | 场景字段 | 编译结果 |
| --- | --- | --- |
| `flow` | `steps` 或 `nodes`（字符串或 `{label,sub?,tone?}`）；可选 `edges`（`{from,to,label?}`、`[from,to]`，引用可写节点 id、节点文字或 1 基序号；缺省顺序相连）、`cycle`、`center`、`cues` | `layout: "diagram"`，`diagram.kind: "flow"`，自动补节点 id `n1..nk` |
| `chart` | `items`（`[{label,value}]`、`[[label,value],...]` 或 `{标签:数值}`）；可选 `unit`、`style`（`bar`/`col`/`line`）、`max`、`highlight`（可写标签文字）、`cues` | `layout: "diagram"`，`diagram.kind: "chart"` |
| `layers` | `layers`（字符串或 `{label,sub?,tag?,tone?}`） | `layout: "diagram"`，`diagram.kind: "layers"` |
| `formula` | `terms`（字符串或 `{t,note?,tone?}`） | `layout: "diagram"`，`diagram.kind: "formula"` |
| `matrix` | `cols`、`rows`（`{label,values}` 数组） | `layout: "diagram"`，`diagram.kind: "matrix"` |
| `compare` | `left` / `right`（字符串或 `{label,text}`）；可选 `left_label` / `right_label` | label ≤6 字、text ≤16 字且无分号换行时 → `layout: "blocks"` 的 `compare` 块；超限时若两侧完整文字已在 `say` 旁白里则退回槽位 + Auto-Viz 并打告警，否则报错（不静默丢字） |
| `stat` | `value`（如 `"37.5%"`）、`label`；可选 `bullets` | `value` ≤10 字、`label` ≤16 字时 → `layout: "blocks"`；超限时按同一「旁白已含全文才回退，否则报错」规则处理 |
| `steps` | `items` 或 `steps`（字符串数组） | 全部 ≤12 字（2–6 条）→ `blocks` 的 `steps`；≤18 字 → `bullets`；更长时若条目已在旁白里退回槽位 + Auto-Viz，否则报错 |
| `points` | `points` 或 `items` | `layout: "points"`（2–6 条、每条 ≤18 字；不满足则退回槽位） |
| `statement` | `statement`（或直接用 `title`） | `layout: "statement"`，不需要配图 |
| `quote` | `quote`（或旁白首句）、`by` | ≤36 字 → `blocks` 的 `quote`；超长退回槽位 |
| `canvas` | 必须配 `image` | `layout: "canvas"` 整页满幅配图（缺图报错，不退回） |
| `narrative` / `visual` / `slot` | 可选 `image` | 默认槽位：有 `image` 贴图，没 `image` 由诚实 Auto-Viz 接管 |

推演图（`diagram`）场景不写 `cues` 时，渲染端会按旁白句序自动点亮节点并保留幽灵轮廓，不用手算句序。各图种与场景块的字数、条数细则以 `references/diagram.md` 和 `references/blocks.md` 为准。

## 编译之后怎么接主管线

`--project` 用与后续 `run.py` 相同的项目目录即可无缝衔接：

```bash
python scripts/run.py --source segments_source.json -o audio_output \
    --project hf-project --aspect portrait --reference ref.txt
```

`run.py --reference`（隐藏调参项，见 `--help-all`）会把同一份参考资料交给 `audit.py` 做数字事实回查，判词写进 `production_report.json` 的体检报告里（只报不拦；要拦在编译期用 `story.py --strict-facts`）。

若不想再手动落中间稿源，可让 `run.py` 直接吃 Story IR 一键走完编译、TTS、配图/HTML、门禁与渲染：

```bash
python scripts/run.py --story story.json -o audio_output \
    --project hf-project --aspect portrait --reference ref.txt
```

`--story` 与 `--source` 二选一（同给报参数错误）。正常模式下先把编译出的稿源写到 `<out>/segments_source.json`、图片素材复制到 `--project`（默认 `hf-project`），随后主链完全复用 `--source` 路径；编译返回非零直接终止并写 `production_report.json`。`run.py` 只向编译器透传 `--reference`（不透传 `--strict-facts`），需要严格事实闸先用上面的 `story.py --strict-facts` 落盘稿源再传 `--source`。`--dry-run` 时编译产物放临时目录并在返回前自动清理。推演图场景不写 `cues` 时自动 cues 同句不合并，未出场节点保留幽灵轮廓，点亮时刻优先取标签在旁白中被念到的词时间（子句带序词时锚到序词）。
