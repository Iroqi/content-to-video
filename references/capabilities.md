# 第 4 步 · 能力接口：按能力名调用，不背脚本路径

这条链上的每件事都是一个**能力**：有稳定 id、声明输入输出契约、只认一个入口脚本。
想干什么先查目录，再按能力名调用——不需要记住哪个 py 管哪一步、参数在哪拼。

## 怎么查

```bash
python scripts/capability.py list                 # 有哪些能力、各自什么时候用
python scripts/capability.py list --stage 3       # 只看第 3 步（1 写稿 / 2 配音 / 3 配图 / 4 出片）
python scripts/capability.py show tts.synthesize  # 一张卡：输入/输出/退出码/示例/文档
python scripts/capability.py list --json          # 给程序或模型读（带 schema_version）
```

`list` 的 id 是**稳定接口**：内部脚本改名、参数重构都不改 id；`_*.py` 是内部件，不是接口。

## 怎么调

```bash
python scripts/capability.py run svg.check -- images/ --layout auto
# 等价于：python scripts/check_svg.py images/ --layout auto
```

`run` 把 `--` 之后的参数**原样**转给入口脚本，退出码**原样**返回。参数与默认值只认
入口脚本自己的 `--help`（单一真源，目录里不抄第二份）。`show` 里那条「示例」是可
直接抄的完整命令。

## 能力目录

| 能力 | 步 | 什么时候用 | 输入 → 输出 | 入口 | 文档 |
| --- | --- | --- | --- | --- | --- |
| `script.check` | 1 | 写完稿/改完稿先跑；不合成不写文件 | `segments_source.json` → — | `scripts/run.py` | `references/writing.md` |
| `script.audit` | 1 | 写完稿/配音后看留存风险（钩子/节奏/收束/证据） | `segments_source.json` → — | `scripts/audit.py` | `references/viral.md` |
| `tts.synthesize` | 2 | 稿件定稿要时间轴或成片时 | `segments_source.json` → `timing_manifest.json`、`audio` | `scripts/pipeline.py` | `references/tts_pipeline.md` |
| `svg.check` | 3 | 画完 SVG、写进 images.json 之前 | `svg` → — | `scripts/check_svg.py` | `references/canvas.md` |
| `canvas.scaffold` | 3 | 整页画布段要从结构清单起手 | `spec.json` → `svg`、`steps` | `scripts/canvas_kit.py` | `references/canvas.md` |
| `extension.compile` | 3 | 要用画风滤镜/转码素材/外部编排草稿 | `spec.json`、`svg` → `svg`、`steps`、`media` | `scripts/extension.py` | `references/extensions.md` |
| `media.attach` | 3 | 预渲染视频要接成合规 images.json 条目 | `images.json`、`media` → `images.json` | `scripts/attach_media.py` | `references/formats.md` |
| `html.build` | 4 | 直接基于 manifest 出 HTML（不走 run.py） | `timing_manifest.json`、`images.json` → `index.html` | `scripts/gen_hyperframes.py` | `references/look.md` |
| `video.render` | 4 | 日常入口：--until html 看版式，再 check / render | `segments_source.json` → 全程产物 | `scripts/run.py` | `references/rendering.md` |
| `look.perceive` | 4 | 出 HTML 或成片后自检画面有没有东西 | `timing_manifest.json`、`index.html` → `perceptual_report.json` | `scripts/perceptual.py` | `references/perceptual.md` |

这张表不是手写的第二份：能力目录的真源是 `scripts/_capabilities.py`，
`tests/test_capabilities.py` 逐行对账（id、步、入口、文档），漂了会红。

## 契约

- **键集封闭**：每条能力恰好这些字段——`id` / `stage` / `title` / `summary` / `when` /
  `entry` / `inputs` / `outputs` / `exit` / `example` / `docs`。多写少写都报错。
- **产物词表**：`inputs` / `outputs` 只取 `_capabilities.ARTIFACTS` 的键
  （`segments_source.json` / `timing_manifest.json` / `images.json` / `audio` /
  `svg` / `spec.json` / `steps` / `media` / `index.html` / `out.mp4` /
  `production_report.json` / `perceptual_report.json`），`list --json` 会把词表一起给出。
- **退出码**：`exit` 字段写的是该能力自己的失败语义（例如 `video.render` 的 2 是
  入口契约/缺图、3 是降级未放行、4 是成片时长短于容差）。`run` 不改写退出码。
- **自校验**：目录在 `list` / `show` / `run` 之前都会跑一遍自校验——入口脚本不存在、
  文档不存在、产物名不在词表、示例里没出现入口脚本，都会当场 `[error]` 并退出 1。

## 和文档的关系

能力目录回答「有哪些工序、契约是什么、入口在哪」；**写法与审美判断仍在各份参考文档**
（表里最后一列）。两者不重复：目录不解释怎么画对一张 SVG，文档不重复列一遍入口参数。
