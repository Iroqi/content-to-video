# 第 4 步 · 能力接口：按能力名调用，不背脚本路径

这条链上的每件事都是一个**能力**：有稳定 id、声明输入输出契约、只认一个入口脚本。
想干什么先查目录，再按能力名调用——不需要记住哪个 py 管哪一步、参数在哪拼。

## 怎么查

```bash
python scripts/capability.py list                 # 有哪些能力、各自什么时候用
python scripts/capability.py list --stage 3       # 只看第 3 步（1 写稿 / 2 配音 / 3 配图 / 4 出片）
python scripts/capability.py list --tier optional  # 只看可以整段跳过的（旁路能力）
python scripts/capability.py show tts.synthesize  # 一张卡：输入/输出/退出码/示例/文档
python scripts/capability.py list --json          # 给程序或模型读（带 schema_version）
```

`list` 的 id 是**稳定接口**：内部脚本改名、参数重构都不改 id；`_*.py` 是内部件，不是接口。

**卡住了、说不出该读哪份文档**——按症状查路由，而不是通读 30 份：

```bash
python scripts/lookup.py "画面空"        # 症状 → 该读哪一节（带「读这一节要多少字节」）
python scripts/lookup.py --gaps          # 哪些问题还没有人答（下一波补文档的入口）
python scripts/lookup.py --list          # 全表（55 条）
```

路由表（`scripts/_routes.py`）每条写 `doc` + `heading` 指向文档里的一节，`tests/check_routes.py`
盯着它们真在文档里存在——改标题忘改路由会红。它与 `capability.py list` 分工不同：那个答
「这一步有什么工具」，这个答「我现在这个问题，该读哪一段」。

## 怎么验收

```bash
python scripts/gate.py --profile delivery --source segments_source.json -o out/
python scripts/gate.py --check look.hook --source segments_source.json
python scripts/gate.py --list        # 有哪些检查（8 条）
python scripts/gate.py --profiles    # 四套验收档：delivery / viral / science / quick
```

一次跑一组判据，判词摊平成同一张表 `{id, level, msg, where}`，`level` 只有
hard / soft / info：**hard 才拦（退出码 1），soft 只报**。`--profile` 与 `--check`
二选一；`--json` 给程序读。它**不重算判据**——每一条仍由原脚本判（契约校验、
`audit.py`、`check_svg.py`、`perceptual.py`、`_beats.audit`），所以判词的真源永远
只有一处。它答的是「我这份东西过没过、差在哪」，与 `capability.py list`（有什么工具）、
`lookup.py`（该读哪一段）是三件不同的事。

## 怎么调

```bash
python scripts/capability.py run svg.check -- images/ --layout auto
# 等价于：python scripts/check_svg.py images/ --layout auto
```

`run` 把 `--` 之后的参数**原样**转给入口脚本，退出码**原样**返回。参数与默认值只认
入口脚本自己的 `--help`（单一真源，目录里不抄第二份）。`show` 里那条「示例」是可
直接抄的完整命令。

## 能力目录

| 能力 | 步 | 取舍 | 什么时候用 | 输入 → 输出 | 入口 | 文档 |
| --- | --- | --- | --- | --- | --- | --- |
| `script.check` | 1 | 必经 | 写完稿/改完稿先跑；不合成不写文件 | `segments_source.json` → — | `scripts/run.py` | `references/writing.md` |
| `story.compile` | 1 | 可选 | 手里是语义分镜 Story IR，要一键编译成过契约的稿件并落配图、可顺带拦无出处数字 | 语义分镜 JSON → `segments_source.json`、`images.json` | `scripts/story.py` | `references/story.md` |
| `script.audit` | 1 | 可选 | 写完稿/配音后看留存风险（钩子/节奏/收束/证据） | `segments_source.json` → — | `scripts/audit.py` | `references/viral.md` |
| `tts.synthesize` | 2 | 必经 | 稿件定稿要时间轴或成片时 | `segments_source.json` → `timing_manifest.json`、`audio` | `scripts/pipeline.py` | `references/tts_pipeline.md` |
| `svg.check` | 3 | 可选 | 画完 SVG、写进 images.json 之前 | `svg` → — | `scripts/check_svg.py` | `references/canvas.md` |
| `canvas.scaffold` | 3 | 可选 | 整页画布段要从结构清单起手 | `spec.json` → `svg`、`steps` | `scripts/canvas_kit.py` | `references/canvas.md` |
| `extension.compile` | 3 | 可选 | 要用画风滤镜/转码素材/外部编排草稿 | `spec.json`、`svg` → `svg`、`steps`、`media` | `scripts/extension.py` | `references/extensions.md` |
| `media.attach` | 3 | 可选 | 预渲染视频要接成合规 images.json 条目 | `images.json`、`media` → `images.json` | `scripts/attach_media.py` | `references/formats.md` |
| `video.generate` | 3 | 可选 | 情景演绎/氛围镜头需要视频模型生成短片并挂进槽位（需 `AGNES_API_KEY`） | — → `media`、`images.json` | `scripts/gen_clip.py` | `references/formats.md` |
| `html.build` | 4 | 必经 | 模板链直接基于 manifest 出 HTML（不走 run.py） | `timing_manifest.json`、`images.json` → `index.html` | `scripts/gen_hyperframes.py` | `references/look.md` |
| `html.free` | 4 | 可选 | 自由创作档：从 manifest 出带零件底座的开放 HTML 骨架 | `timing_manifest.json` → `index.html` | `scripts/free_project.py` | `references/rendering.md` |
| `html.parts` | 4 | 可选 | 无模板零件目录：查签名、参数与可复制片段 | — → — | `scripts/parts.py` | `references/parts.md` |
| `video.render` | 4 | 可选 | 日常入口：--until html 看版式，再 check / render | `segments_source.json` → 全程产物 | `scripts/run.py` | `references/rendering.md` |
| `look.perceive` | 4 | 可选 | 出 HTML 或成片后自检画面有没有东西 | `timing_manifest.json`、`index.html` → `perceptual_report.json` | `scripts/perceptual.py` | `references/perceptual.md` |
| `gate.check` | 4 | 可选 | 交付前想知道"过没过、差在哪"：一次跑一组判据 | `segments_source.json`、`timing_manifest.json`、`images.json` → — | `scripts/gate.py` | `references/look.md` |

这张表不是手写的第二份：能力目录的真源是 `scripts/_capabilities.py`，
`tests/test_capabilities.py` 逐行对账（id、步、取舍、入口、文档），漂了会红。

## 契约

- **键集封闭**：每条能力恰好这些字段——`id` / `stage` / `title` / `summary` / `when` /
  `entry` / `inputs` / `outputs` / `exit` / `example` / `docs` / `tier`。多写少写都报错。
- **取舍**：`tier` 只写 `required`（少它交付物不成立）或 `optional`（不调它链照样走）。
  它不是"重不重要"，是"不调还走不走得通"——只在 `list` 里读一列，不拦任何调用。
- **产物词表**：`inputs` / `outputs` 只取 `_capabilities.ARTIFACTS` 的键
  （`segments_source.json` / `timing_manifest.json` / `images.json` / `audio` /
  `svg` / `spec.json` / `steps` / `media` / `index.html` / `out.mp4` /
  `production_report.json` / `perceptual_report.json`），`list --json` 会把词表一起给出。
- **退出码**：`exit` 字段写的是该能力自己的失败语义（例如 `video.render` 的 2 是
  入口契约/缺图、3 是降级未放行、4 是成片时长短于容差）。`run` 不改写退出码。
- **自校验**：目录在 `list` / `show` / `run` 之前都会跑一遍自校验——入口脚本不存在、
  文档不存在、产物名不在词表、示例里没出现入口脚本，都会当场 `[error]` 并退出 1。

## 哪些必须、哪些可选

目录是**可用清单**，不是强制工序。每一步有必经项，其余是可以跳过的旁路：

- 第 1 步：`script.check` 必经；`script.audit`（爆款体检，只报不拦）可选。
- 第 2 步：`tts.synthesize` 必经。
- 第 3 步：没有必经项——缺图也能出槽位页或文字页；`svg.check` / `canvas.scaffold` /
  `extension.compile` / `media.attach` 全是可选。
- 第 4 步：模板链（兼容速通道）的 `html.build` 是生成步骤的必经项；自由拼装主线用可选的 `html.free` 出零件底座骨架、按需查 `html.parts`，改 HTML 后同样走到官方 check / render。`video.render` / `look.perceive` 可选。

`video.render` 只是把 `tts.synthesize` → 配图 → `html.build` → 渲染串成一条命令的
薄编排层——**绕过编排**自己拼、或只用其中一段（比如只跑 TTS 拿时间轴），直接调那项能力就行：
`run.py --until {tts,images,html,check}` 能把链停在任意一步，`gen_hyperframes.py`
也能单吃一份 `timing_manifest.json`。**旁路能力的输入都是标准产物**：单独调、单独
跳过、按自己的顺序调，都不影响别的工序。

## 可以自己 vibe 的地方

`_template.py` 是默认观感的真源，但它是**起点不是围栏**。下面这些都不需要先跑完整条链：

- **只取一道门禁**：`capability.py run svg.check` / `audit.py` / `perceptual.py`
  都是独立 CLI，输入是标准产物，单独跑照样成立。
- **自由创作档（推荐起手）**：先跑 `python scripts/free_project.py --manifest audio_output/timing_manifest.json -o free-project` 拿到带逐句时间轴、本地 GSAP、种子随机和已注册主时间轴的骨架，再放开手写 `index.html`（GSAP / Canvas / WebGL 随意），最后 `python scripts/run.py --html-project free-project` 过门禁并出片（详见 `references/rendering.md`「自由创作档」一节）。
- **自带 HTML**：自己写一份 Hyperframes composition（`index.html` + 同目录素材），
  用 `python scripts/run.py --html-project <项目目录>` 直接过 `hyperframes check`
  并渲染——不写稿、不 TTS、不生成（与 `--source` 二选一，见 `references/rendering.md`
  「自带项目」）。**这就是 `video.render` 之外的另一条出片路**：它只读
  `index.html` 的 `data-duration` 对账，不校验 images.json、不改 HTML 一个字节。
- **自己写 SVG**：不经过 `canvas_kit.py` 也行；`check_svg.py` 只做自查，不生成、不改写。
- **改观感参数**：`--set 键=值` 临时改 `_template.py` 的叶子路径（进程内生效、不落盘），
  要长期生效才写回真源。

这和 `references/extensions.md` 是同一条判断：**目录负责"能用什么"，怎么用得更好
由模型自己决定**。

## 和文档的关系

能力目录回答「有哪些工序、契约是什么、入口在哪」；**写法与审美判断仍在各份参考文档**
（表里最后一列）。两者不重复：目录不解释怎么画对一张 SVG，文档不重复列一遍入口参数。
