# Content to Video · 信源转视频

把文章、报告、网页链接、笔记或一段聊天记录交给 agent，取回一支带配音、逐句字幕、配图与动效的解说视频（竖屏 3:4 / 横屏 16:9）。

本文只回答三件事：**准备什么环境**、**怎么跑通**、**出了问题去哪查**。字段规范与写法不在本文，见文末的文档索引。

## 1. 它是什么

一条四步流水线，每一步都有可交付的中间产物：

| 步 | 输入 | 产出 | 谁在做 |
| --- | --- | --- | --- |
| 1 写稿 | 信源（链接 / 文件 / 正文） | `segments_source.json` | agent 整理 |
| 2 配音 | 稿件 | `timing_manifest.json`（逐句时间轴）＋ WAV | MiMo TTS 或免费 Edge 神经配音 |
| 3 配图 | 稿件 ＋ 时间轴 | `images.json` ＋ `images/*.svg\|png\|mp4` | ImageGen 或手绘 SVG |
| 4 出片 | 以上全部 | `hf-project/index.html` → `out.mp4` ＋ 生产报告 | 本地脚本 ＋ Hyperframes |

第 1–3 步都可中途停下（"先只到第 N 步"），agent 在这一步交结果让你看。第 4 步先出 HTML，浏览器直接打开预览——**此时还没有渲染成本**，改稿、换图、调结构都不重头再来，已定稿句子的配音走缓存复用。确认之后才渲染。

## 2. 环境

| 依赖 | 用途 | 缺了会怎样 |
| --- | --- | --- |
| Python 3.9+ | 全部脚本（**只依赖标准库**） | — |
| **Edge TTS（免费免 key）或 `MIMO_API_KEY`** | 配音（二选一） | `pip install edge-tts` 后无 key 也能免费配音；设了 `MIMO_API_KEY` 则默认优先 MiMo。两者都没配时 `--until html/check` 才自动降级无配音预览 |
| **ffmpeg**（**要带 libx264**；渲染侧还需 **≥ 5.0**） | 音频处理、时长测量、编码 mp4 | 第 2 步失败；缺编码器时渲染跑到最后一跳才报 `✗ MP4 H.264 encoder unavailable`；ffmpeg 4.x 会在音频封装阶段报 `Option 'duration' not found`（hyperframes 0.8.185 的 setts bsf 需要 5.0+） |
| **Node.js 22+** ＋ headless Chrome | 仅第 4 步渲染（默认 `hyperframes@0.8.185`） | 出不了 MP4，前三步照常 |
| Pillow（可选，建议装） | 判"配图够不够大、会被裁掉多少" | 退回内置头解析，只认 PNG/JPEG/WebP/GIF；AVIF/HEIC/TIFF 跳过这两道告警 |

```bash
pip install -r requirements.txt          # 装 Pillow 与免费 edge-tts 神经配音
export MIMO_API_KEY=...                  # 或 ~/.config/ai-video/.env，优先级：命令行 > 环境变量 > 该文件
```

**配音不再绑死付费 key。** 装上 `edge-tts` 后即使没有 `MIMO_API_KEY`，预览和正式出片都会自动走免费微软神经配音（真实语音、实测逐句时间轴），也可显式加 `--tts-provider edge` 或 `--tts-provider mimo` 指定提供方。Edge 音色用 `CTV_EDGE_VOICE` 覆盖（预置音色冰糖/茉莉/苏打/白桦会自动映射到对应中文声线）。只有既无 key 又未装 `edge-tts` 时，`--until html/check` 才自动走 `--no-tts` 估算预览（产物标 `degraded`），正式出片绝不用无声片充数。缺图方面，槽位段默认由诚实 **Auto-Viz** 接管（否定改写保留否定词、显式 `vs` 才做对照、带量纲读数做大数字、真实人声波形替代假频谱），加 `--require-images` 恢复严格补图闸；满幅 `canvas` 页缺图始终硬拦。成片落盘后除时长对账外，还会用 `volumedetect` 校验音轨存在且非全静音（非降级档异常退出码 4）。

其它环境变量：`MIMO_TTS_MODEL`（默认 `mimo-v2.5-tts`）、`MIMO_BASE_URL`、`CTV_TTS_PROVIDER`、`CTV_EDGE_VOICE` / `CTV_EDGE_RATE`、`CTV_HYPERFRAMES_PACKAGE`（覆盖渲染 CLI 的包名/版本）。

GSAP 不随技能包分发：生成时依次从项目 `vendor/`、`~/.cache/content-to-video/vendor/`、CDN 取用（sha256 钉固）。**新机器首次生成需联网**，之后离线；取不到 CDN 用 `--gsap-src` 指本地文件。

## 3. 跑通最小一例

一份最小的稿件——只有 `title` 与 `text` 是硬要求：

```json
{"title": "本期标题",
 "segments": [
   {"id": "seg1", "title": "第一个要点", "text": "第一句。第二句。"},
   {"id": "seg2", "title": "第二个要点", "text": "第一句。第二句。"}]}
```

```bash
python scripts/run.py --source segments_source.json -o audio_output --until html
# 装了 edge-tts 无需 key 直接免费配音；未装时才自动降级成无配音预览。打开 hf-project/index.html 看版式。
```

**结构页不是默认件**：`opening` / `closing` 是 agenda 目录/小结卡，适合章节型稿件；叙述展开型（故事、案例、影评）不写 `opening`，让第一段第一句直接进场——见 `references/formats.md`「结构页按体裁路由」。

预览满意再补配图与动效，然后去掉 `--until` 出片。**前三次迭代不要碰 `layout`、配图、`animate`**：默认槽位版式最稳，版式自带入场动画，先把链路跑通。**科普推演片例外**：画面要跟着旁白分步变的段，第 1 步写稿时就得定 `beats`，否则会落成念稿配静图——结构、图示选型与专项验收见 `references/science.md`。

五个停止点（`--until` 的全部取值）：

```bash
python scripts/run.py --source S -o OUT --until tts      # 只配音
python scripts/run.py --source S -o OUT --until images   # 到配图
python scripts/run.py --source S -o OUT --until html     # 出 HTML 即停（迭代期用这个）
python scripts/run.py --source S -o OUT --until check    # 只过官方门禁，不进渲染
python scripts/run.py --source S -o OUT                  # 定稿：TTS → 配图 → HTML → render
```

常用参数只认一处真源：`python scripts/run.py --help`（调参与逃生口在 `--help-all`）。唯一容易误解的一条：`--render-workers` 在 `run.py` 里是**渲染抓帧**并行度（`--workers` 仅为兼容别名），在 `pipeline.py` 里是 **TTS 并发**数。

## 4. 每一步的坑

**第 1 步 写稿**。7 段上限（≤6 段才放得下 `cta`）；标题一行优先，竖屏超两行直接裁掉。同时想清两件事：哪几段交给 `canvas`（整页一张 SVG 按旁白逐拍演）、哪几段的图要跟着旁白变（在该段写 `beats`）。两者答错都不会报错，只会难看。

**第 2 步 配音**。默认单句失败即 abort；`--on-fail silence` 才允许静音兜底，且渲染必须再加 `--allow-degraded`。改了文案仍走缓存，`--resume` 只重合成变更句。

**第 3 步 配图**。只有 SVG 能进导演档，ImageGen 的图只能当静态素材。**画 SVG 是最容易静默出错的一环**——画错了没有任何报错，只有 `check_svg.py` 能替你发现几何、对比度、字号、数据图的问题。动笔前先读 `references/canvas.md`。

**第 4 步 出片**。`run.py` 在渲染前自动跑 `hyperframes check`，有 error 直接停。注意：**Lint 有 error 时 browser 五阶段整个不跑，全 0 项不是通过、是失明**。日志里的 `[warn]` 要逐条处理（行数截断、配图不够大、视频不够这一段长……）。

## 5. 验证

本地这套就是 CI `test` job 的同一套：七道检查 + 单元测试，再单独验出片。`tests/check_*.py` 的实际文件、CI 里真正调用的命令、下面给维护者抄的命令，三处由 `check_docs.py` 逐项对账——加一道闸时三处必须同步，否则本地会静默漏跑。对账认的是**真正会执行的命令行**：把一条命令注释掉、改成 `echo '…check_x.py…'`，或挂个 `|| true` 吞掉退出码，脚本名仍在文本里，但那道闸已经不跑了，检查器会报成漏闸。两段 `unittest` 各用子 shell 起，粘成一整块连续执行不会把工作目录越 `cd` 越深。

```bash
# 结构门禁：七道，与 .github/workflows/ci.yml 的 test job 逐条对上
python tests/check_docs.py
python tests/check_numbers.py
python tests/check_examples.py
python tests/check_image_snippets.py
python tests/check_test_budget.py
python tests/check_subprocess_encoding.py
python tests/check_routes.py

# 测试套件（十秒级，不含真渲染）
(cd tests && python3 -m unittest discover -s .)

# 真的出一支 mp4 并看它一眼（需 Node 22+ / headless Chrome / 带 libx264 且 ≥ 5.0 的 ffmpeg）
(cd tests && python3 -m unittest test_e2e_render -v)
```

`test_e2e_render.py` 是**唯一真的出片并看画面**的用例，其余全部用假进程替掉了 Node、Chrome 和 ffmpeg。它的三种结果刻意分得开：缺依赖 → 跳过并说缺什么；渲不出来 → 跳过并说卡在哪一步（装浏览器 / 一帧没抓出 / 抓帧太慢）；渲完但结果不对 → **失败**。CI 的 `e2e` job 用 `CTV_E2E_REQUIRED=1`，缺依赖即失败——防止"全绿"再次只证明字符串拼得对。

首次运行会由 CLI 装一次 `chrome-headless-shell`（约 120MB）到 `~/.cache/hyperframes/chrome/`，之后不再下载。慢网装不下来就指一个现成浏览器：

```bash
HYPERFRAMES_BROWSER_PATH=$(command -v google-chrome) \
  python3 -m unittest test_e2e_render -v
```

**测试按契约组织，不按轮次**：文件名说明"改这个模块该读哪一份"，缺陷锁与反向断言写在同一契约里，不另开"某轮 review"文件。`python tests/check_test_budget.py` 守四道闸——用例总量、单文件条数、不许出现以轮次编号命名的文件、同一个测试类里不许重复定义同名用例（写两遍时 `unittest` 只收后一个，前一条会静默不跑）；超线先合并再加，或明确抬线并写清理由。

## 6. 目录

```
scripts/     脚本与页面资产（只依赖标准库）
  run.py         编排层：TTS → 配图 → HTML → check → render
  capability.py  能力接口：查目录 / 看能力卡 / 按能力名调用（目录真源 _capabilities.py）
  lookup.py      症状 → 文档节：问一句「画面空」，答你该读哪一节（路由真源 _routes.py）
  gate.py        交付验收：一次跑一组判据（--profile / --check），判词摊平成一张表
  story.py       可选写稿入口：Story IR 语义分镜 → 过契约的稿件 + images.json（可拦无出处数字）
  pipeline.py    第 2 步：逐句配音与时间轴
  gen_hyperframes.py  第 3–4 步：配图校验、项目生成
  html_renderer.py    稿件时间轴 → 成片 HTML（含 GSAP 时间线）
  perceptual.py       观感门禁：取帧、量画面、出 contact sheet（交付第 3 道）
  audit.py            爆款体检：钩子/节奏/收束/证据 + `--reference` 参考资料数字回查（只报不拦）
  check_svg.py        画好的 SVG 过一遍几何/对比度/字号/数据自查
  attach_media.py     主管线之外：预渲染视频素材接成合规 images.json 条目
  _template.py        视觉真源：版式、字体、动画参数的默认值来源（可被 --set 覆写）
  _layouts.py         版式注册表：元数据 + 渲染分派（卡片类名/组件/字幕层）一张表
  _blocks.py          场景块注册表：stat / quote / bullets / steps / compare 的校验与 DOM
  _theme.py           配色真源
  _assets/            页面资产：composition.css / runtime.js / preview.js
                      只放结构与选择器，不放观感常量
references/  分步文档，见下节
tests/       契约测试 ＋ 七道检查脚本
```

**三条不许破的规则**（走模板这条路时）：随画幅变的观感常量写 `_template.py`，别在 CSS 里存第二份；配色写 `_theme.py`，别散在各处；`--ctv-*` 令牌的注入与消费两侧必须对得上（`var()` 取不到值时是静默失效，页面照样生成、门禁照样全绿——由 `test_every_consumed_token_is_injected` 钉住）。

**用则用，不用可以自己 vibe**：这是**补强**，不是强制工序。`capability.py list` 的「取舍」列标出每一步哪些是必经、哪些能跳过（`--tier optional` 只看可跳的）；只取一道门禁（`check_svg` / `audit` / `perceptual`）、绕过 `run.py` 自己拼、甚至自带一份 Hyperframes `index.html` 都成立——见 `references/capabilities.md`「可以自己 vibe 的地方」。

## 7. 文档索引

按"你此刻在做什么"取一份，不必通读。**说不出是哪一份、只记得症状**时用路由：

```bash
python scripts/lookup.py "画面空"     # → 该读哪一节（带「读这一节要多少字节」）
python scripts/lookup.py --gaps       # 哪些问题还没有人答
```

路由表（`scripts/_routes.py`，50 条）与下表指向同一批锚点，由 `tests/check_routes.py` 盯着存在。

| 你正要做的事 / 症状 | 读这一份 |
| --- | --- |
| 不知道这一步用哪条命令、有哪些能力、输入输出契约是什么（能力接口） | [`references/capabilities.md`](references/capabilities.md) |
| 第 1 步写稿、字段报错、字数上墙；顺带定"演什么"（`layout` / `beats`） | [`references/writing.md`](references/writing.md) |
| 一页拼几块场景块（`layout:"blocks"`）：块型、上限、按句落位 | [`references/blocks.md`](references/blocks.md) |
| 爆款结构：前三秒钩子、留存节奏、好奇心缺口、收束与 CTA；`scripts/audit.py` 判词表 | [`references/viral.md`](references/viral.md) |
| 八类体裁各能交到什么程度；三维 / 着色器 / 网页导览共用的预渲染素材接入片段与管家 CLI | [`references/formats.md`](references/formats.md) |
| 第 2 步配音、音色表、降级行为 | [`references/tts_pipeline.md`](references/tts_pipeline.md) |
| 第 3a 步选形式、素材落 `images.json`、生图崩字；「像手画的 / 像素风 / 要个会转的东西」这类说不出名字的画面 | [`references/imagery.md`](references/imagery.md) |
| 给扩展作者：编译期扩展点的契约、红线、内置画风映射 | [`references/extensions.md`](references/extensions.md) |
| 第 3b 步画 SVG：几何、对比度、字号、数据自查 | [`references/canvas.md`](references/canvas.md) |
| 第 3b 步把台词板落成 `animate`：该不该动、动多快、镜头归谁 | [`references/motion.md`](references/motion.md) |
| 第 3b 步一组元素逐个出场：窗口、分配曲线、锚点 | [`references/stagger.md`](references/stagger.md) |
| 第 3b 步一个图形要带预备、挤压拉伸与落位跟随（惯性档 `momentum`） | [`references/momentum.md`](references/momentum.md) |
| 第 3b 步一组图形跟着同一条主运动按相位传下去、全链一起落定（拖曳档 `drag`） | [`references/drag.md`](references/drag.md) |
| 第 3b 步一张画停几帧、什么时候换画（定格档 `step`，on twos / threes） | [`references/step.md`](references/step.md) |
| 第 3b 步落位之后别让画面整段静帧：静止窗口、hold 慢推、活动度判据 | [`references/hold.md`](references/hold.md) |
| 第 3b 步要「不规则但可复现」的呼吸 / 漂浮：确定性不公度谐波（有机档 `organic`） | [`references/organic.md`](references/organic.md) |
| 第 3b 步要「主体带着一串残影」：时间回声、速度门与逐层衰减（残影档 `trail`） | [`references/trail.md`](references/trail.md) |
| 第 3b 步要「一个扰动按几何距离传过去」：波前、距离衰减、波过回原位（波场档 `wave`） | [`references/wave.md`](references/wave.md) |
| 第 3b 步要「一整片元素沿画好的曲线流过去」：弧长场、切线方向、几何落点（流线档 `flow`） | [`references/flow.md`](references/flow.md) |
| 第 3b 步要「一枚透镜扫过、元素的位移方向在拍内跟着转」：瞬时方向场、紧支撑折射、精确回原位（透镜档 `lens`） | [`references/lens.md`](references/lens.md) |
| 第 3b 步要「一整片点自己散开、互相避让、绕着彼此盘旋再收回」：闭式邻域场、元素互为源、端点精确回原位（群集档 `swarm`） | [`references/swarm.md`](references/swarm.md) |
| 第 4 步预览、渲染、调性能、官方门禁 | [`references/rendering.md`](references/rendering.md) |
| 第 4 步版式、动画落地、字幕怎么跟着念 | [`references/look.md`](references/look.md) |
| 画面空 / 不动 / 换页没东西 | [`references/troubleshooting.md`](references/troubleshooting.md) |
| 能不能交付（四道验收） | [`references/look.md`](references/look.md)「交付前四道」 |
| "这一页在屏幕上到底有没有东西"、四条判据的口径与证据 | [`references/perceptual.md`](references/perceptual.md) |

`SKILL.md` 是给 agent 的入口与核心规则，不是给人读的教程。

## 授权

MIT，见 [LICENSE](LICENSE)。
