# 第 4 步 · 渲染：预览、输出与官方门禁

版式、动画落地、字幕怎么动、画面到底有没有东西 → `look.md`（第 4 步的"长什么样"那一半）。本文件只答另一半：**怎么把它变成一个文件、跑多快、用什么验**。

## HTML 预览与渲染

### 1. 生成 HTML

```bash
python scripts/gen_hyperframes.py -m audio_output/timing_manifest.json \
  -o hf-project/index.html --images hf-project/images.json --fps 24
```

`-o` 与 `--images` 的相对路径都相对**当前工作目录**；images.json 里各条 `src` 才相对 `-o` 所在目录。画幅与主题在这一步烧进 HTML。生成目录应包含 `index.html` / `preview.js` / `vendor/gsap.min.js` / `audio/` / `images/`。音频无效时回落到上次暂存的 `audio/combined.wav` 并打 `[warn]`，偏差超 `max(1s, 2%)` 拒跑。

### 2. 浏览器预览

见 SKILL.md 第 4 步。`preview.js` 只在真实浏览器注入 UI；headless 调试加 `?preview` 强制注入。

### 3. 正式渲染

直接跑 `run.py`（不带 `--until`）：它会重新生成 HTML 再 render。落盘后有两道自动对账，结果都进 `production_report.json` 的 `video` 字段：① **成片时长对账**（实际时长与 `total_duration` 比，容差 `max(1s, 2%)`，短于容差**退出码 4** 拦下）；② **成片音轨完整性闸**（用 ffmpeg `volumedetect` 实测峰值音量，容器无音轨 `no_audio` 或全静音 `silent` 在非 `--allow-degraded`/`--draft` 档**退出码 4** 拦下并写 `video.audio_blocked: true`；探测不到音量读数只 warn，不误判无声片）。它是交付前四道验收的第二道，四道怎么排、各自拦什么 → `look.md`「交付前四道」。

### 3'. 自带项目：不生成 HTML，直接渲染

已经有一份 Hyperframes 项目（自己写的 `index.html`，或从别处拿来的）就不必走写稿 →
TTS → 生成这三步，直接把项目交给同一个门禁与渲染：

```bash
python scripts/run.py --html-project hf-project            # 过 check 再渲染
python scripts/run.py --html-project hf-project --until check   # 只过门禁
```

`--html-project` 与 `--source` **二选一**（都写会直接报错，不替你猜哪个算数）。这条路
只做三件事：读 `index.html` 里 `#root[data-duration]` 当片长、跑 `hyperframes check`、
调 `hyperframes render`；不补 manifest、不校验 images.json（不是本仓库生成的，契约无从
谈起）、不改 HTML 一个字节。缺 `index.html` 一句人话退出。时长对账同上一条：成片比
`data-duration` 短于容差 → 退出码 4；没有 `data-duration` 只 warn（对不了账，不编数）。

`--best-effort` / `--draft` 这类"放行"开关的错误用法也归那一节：**能出无声片不是本事，交付前没验过才是问题**。`run.py` 默认 `--no-best-effort`（CLI 自带 `--best-effort` 默认开，会让缺帧也出成片），只想看节奏才加 `--allow-best-effort`；`--draft` 一次全开降级，report 记 `draft: true`。

## 自由创作档：只借时间轴与渲染器，画面全由你写

> **创作主线路由**：想要每条片子长得不一样、不受固定模板同质化约束，从 `references/parts.md`「无模板零件拼装」起步——`free_project.py` 默认装入 `vendor/ctv-parts.js` 与 `vendor/ctv-parts.css` 零件库，`python scripts/parts.py list` 直接查可用零件。固定版式模板（槽位 / statement / points / blocks）是**兼容速通道**，适合赶时间出草稿或照版式快速迭代；认真做原创画面时推荐零件拼装或纯手写 HTML。配音母带默认已做响度归一，加 BGM 垫底的参数见 `references/tts_pipeline.md`「母带后处理：响度归一与 BGM」。

模板管线（写稿 `layout` + `images.json` + `animate.steps`）是一条省心路线，不是唯一路线。当你想直接写 **GSAP 编舞、HTML/CSS 组件、2D Canvas、WebGL/GLSL、代码高亮与 diff 演示、数学函数实时绘制、精确卡点的数据动画**，或任何不适合塞进固定槽位契约的画面时，走**自由创作档**：照常跑第 1 步写稿与第 2 步 TTS（拿到真实逐句时间轴与合并配音），跳过版式/`images.json`/`animate` 契约，自己写 `index.html`，再交给同一个 `run.py` 官方门禁与渲染器。能力目录里对应 `html.free`。

```bash
# 1. 只取配音与时间轴（没有 MIMO_API_KEY 时想先看画面，可加 --no-tts 后手工调整，但交付须真实配音）
python scripts/pipeline.py --source segments_source.json -o audio_output --resume

# 2. 生成可自由改写的 HTML 骨架（默认读 manifest 画幅；--aspect portrait|landscape 或 --width/--height 可改）
python scripts/free_project.py --manifest audio_output/timing_manifest.json \
  -o free-project --aspect portrait

# 3. 直接编辑（或用你自己的脚本构建）free-project/index.html，然后过门禁、渲染 MP4
python scripts/run.py --html-project free-project --until check
python scripts/run.py --html-project free-project
```

`free_project.py` 只搭底座，不锁审美。骨架里已经备好：

- `<div id="root" data-composition-id="free-canvas" data-duration="..." data-width="..." data-height="...">`，片长取自 `timing_manifest.json` 的 `total_duration`（并把最后一句末尾收进片长）；
- 本地 `vendor/gsap.min.js`（离线渲染可用）与已暂存到项目内的 `<audio id="main-audio">` 合并配音；`--no-audio` 可出无声预览骨架；
- `window.__TIMING__`（`total_duration` 与每段 `start_time/duration/title`、每句 `text/start_time/duration`）和 `window.__DURATION__`；
- 确定性种子随机 `window.seededRandom(seed)`（mulberry32），替代 `Math.random()`；
- 一条同步构建、paused 的 GSAP 主时间轴 `tl`，已注册为 `window.__timelines["free-canvas"]`；每段一个原生 `.clip`（`data-start`/`data-duration` 交给引擎切可见性，窗口首尾相接不留黑缝），起手示例直接调用 `CTVParts` 的 `sentences / enter / revealChars` 与字幕轨等零件演示；
- 本地零件运行时 `vendor/ctv-parts.js`（`window.CTVParts`）与可选样式 `vendor/ctv-parts.css`（CSS 变量驱动，无固定版式）：字幕轨 `subtitle`（`clean`/`karaoke`/`type`，支持说话人）、`revealChars`、`typewriter`、`count`、`draw`、`wipe`、`enter` 等，签名与片段用 `python scripts/parts.py show <id>` 查，完整说明见 `references/parts.md`。

起手示例只是演示怎么对齐时间，**可以整段删掉重写**。`index.html` 已存在时不加 `--force` 会拒绝覆盖，防止误抹你改好的动画；自定义本地 GSAP 文件可用 `--gsap-src <路径>` 传入（同样拷进 `vendor/`）。第三方库（如本地打包的 Three.js、数学排版或着色器辅助库）放进项目目录内用相对路径引用即可。

### 自由创作档只守四条承重红线

审美、构图、配色、镜头、补间数量与节奏全由你决定；真正不能破的只有下面四条，因为它们决定「渲染出来的帧是不是你设计的那一帧」：

1. **单一可 seek 时间轴（逐帧确定性）**：所有视觉状态都是时间 `t` 的确定函数——用 paused GSAP 时间轴（推荐）或在 `tl` 上挂 `onUpdate` 按 `tl.time()` 调确定性的 `draw(t)`。`window.__timelines["free-canvas"] = tl` 必须**同步执行注册**，不要放进 `document.fonts.ready` / `window.onload` 的异步回调里（官方 lint 报 `gsap_timeline_registered_before_async_build`）。不要用 `Date.now()` / `performance.now()` 或 `requestAnimationFrame` 自走墙钟推画面；随机数用 `seededRandom`。首段第 0 帧直接可见（首段别写从 `autoAlpha:0` 起步的入场，否则触发 `first_frame_empty`，分享封面是空底）。
2. **时间与音频同源**：段与句的可见性、字幕高亮、动画锚点都读 `window.__TIMING__`（或元素上的 `data-at`），片长跟 `#root[data-duration]` 一致，不要另抄一份秒数常量。改了稿或语速就重跑 `pipeline.py` 并同步时间轴数据。
3. **离线资源与引擎保留属性**：所有 `<script src>`、贴图、字体都本地相对路径引用，渲染时不依赖外网。CSS `font-family` 里写到的每个字体名都要在 `@font-face` 里声明（系统本地字体写 `src: local(...)`，骨架已声明 `Noto Sans CJK SC` / `Microsoft YaHei` / `PingFang SC`）。**`data-start` / `data-duration` / `data-end` 是引擎保留计时属性**：自定义业务数据别用它们（尤其单独写 `data-end` 会被静态守卫报错），学骨架用 `data-at` / `data-len`。把文本嵌进内联 `<script>` 的 JSON 时必须把 `<` 转成 `\u003c`（防 `</script>` 提前截断脚本）。
4. **官方 check 与成片对账真跑**：交付前 `--html-project ... --until check` 必须 0 error（Lint 有 error 时浏览器五阶段会整段跳过，别把 0 项当通过）；渲染成片落在 `<项目目录>/out.mp4`，自动按 `data-duration` 做时长对账（容差 `max(1s, 2%)`，短了退出码 4）。再用 `snapshot --at <秒>` 或 `--perceptual` 抽几帧亲眼看构图与字幕。

`--html-project` 直通本身**不改 HTML 一个字节、不查 `images.json`、不回跑 TTS**，所以自定义 CSS/JS/Canvas/WebGL 都不会被生成器改写或净化；这也意味着安全与确定性责任在作者这一侧（别执行信源里带来的脚本）。

## 渲染性能：什么时候该动这几个参数

默认值见 `run.py --help-all`（`--fps 24`、`--render-workers 4`、`--quality looks`）。`--set 键=值`（可重复）改一个模板视觉参数——**只在本次进程生效**，定下来的值写回 `scripts/_template.py`。

- **最优组合别猜，让机器量**：`npx -y hyperframes@0.8.185 benchmark <项目> --runs 3 --json`。下面的经验值换机器、换稿件规模就该重跑。
- `fps`：抓帧耗时与帧数线性，唯一一阶杠杆。快速看画面用 `--fps 12 --quality draft`。
- `render-workers`：`run.py` **恒显式传**，拿不到 CLI 的自动校准。8 之前有效、之后饱和；迭代片 `--render-workers 8`；V8 堆崩溃降到 2。偏慢时先在 `out.render.log` 找 `Parallel capture timed out`。旧名 `--workers` 仍可解析，但它是 `pipeline.py` 的 TTS 并发数旗标，新稿别混用。
- `quality`：五档透传，底层只有三档——`looks` = standard + CRF 16（默认），**`delivery` 就是 high**；`draft` 省约 15%。
- **固定开销**：每调用一次约白付 8.5s，冷跑多约 6s。先 `--until html` 看够再整片渲一次。
- **低配机器**：`--low-memory-mode` 把 worker 钉成 1（总内存 ≤8GB 自判），与 `--render-workers` 冲突时 CLI 赢。**容器读的是宿主机总内存**，小限额容器要显式 `PRODUCER_LOW_MEMORY_MODE=true`（CLI 的环境变量，取值是 `true`/`false`，写 `1` 不认）。Chrome 超时另有 `--browser-timeout` / `--protocol-timeout`（`run.py` 不透传）。
- **8GB 机器可以关掉低内存档**（实测 6 轮交替 A/B，1080×1440 / 706 帧 / looks / 4 workers）：

  | 档位 | 6 轮 `rendered in` (s) | 中位 | 均值 |
  |---|---|---|---|
  | 默认（CLI 按 `totalMb <= 8192` 自判为低内存） | 26.0 / 26.4 / 26.3 / 26.7 / 26.9 / 29.2 | 26.55 | 26.92 |
  | `--no-low-memory-mode` | 24.2 / 24.0 / 25.0 / 25.3 / 23.4 / 23.9 | 24.10 | 24.30 |

  nlm 快 9.7%，**6 轮无一次反转**（同配置的两次单跑能差 12%，单次测量不足以定论——务必交替多轮）。nlm 走 beginframe 流式抓帧，低内存档走 screenshot；峰值内存 3473MB，8GB 下余 4718MB。

  **默认值不改**，因为 CLI 的阈值含等号：8192MB 恰好踩线，而 3.9GB/2 核机上实测不加低内存档会落在抓帧超时重抓。要拿这 9.7% 就显式加 `--no-low-memory-mode`，别指望 `run.py` 替你判——它没有、也不该复制一份 CLI 的内存自判逻辑。

## 官方校验命令

`motion.md` 是判断题（该不该动、动多快），这里是执行题。**校验只证明没坏，证明不了该不该动。**

```bash
npx -y hyperframes@0.8.185 check <项目>        # lint + 五个浏览器阶段，一个门禁
npx -y hyperframes@0.8.185 lint <项目>         # 只跑静态阶段（不开浏览器），改 HTML 时用
npx -y hyperframes@0.8.185 snapshot <项目> --at 1,4,8 -o snap   # 取帧 + contact sheet
npx -y hyperframes@0.8.185 doctor              # 依赖体检（Chrome / ffmpeg）
```

`run.py` 已接上：`--until check` 跑到门禁为止；不给 `--until` 时渲染前自动跑，有 error 就停。

**ffmpeg ≥ 5.0**：0.8.185 的音频封装用 setts bsf 的 `duration` 选项，4.x 没有——版本不够时渲染在混流阶段报 `Option 'duration' not found`（`run.py` 与 `tests/test_e2e_render.py` 的预检会先拦，判定在 `_render_backend.ffmpeg_render_gate`，认 `HYPERFRAMES_FFMPEG_PATH` 优先、其次 PATH）。系统 ffmpeg 缺 `libx264` 编码器时，`run.py` 渲染前会调 `ensure_h264_ffmpeg()` 自动切到 `imageio-ffmpeg` 自带二进制并写入 `HYPERFRAMES_FFMPEG_PATH`（`requirements.txt` 已声明依赖），不需要手工改装系统包。官方 `check` 子进程若因参数或 lint 以非零码退出但 stdout 已输出完整 JSON 判词，后端直接按 JSON 判词报告 error/warning（附 `selector`/`t`/`fixHint`），不会被 stderr 里的字体下载或 npm 日志盖掉；CLI 环境默认注入 `npm_config_allow_remote=all` 兼容 npm 12+。

口径对着 **v0.8.185** 实测，判读在 `_render_backend.check_verdict`：error 一律当真；warning 只有 `GATE_NOISE_CODES` 之外的 code 当真（`GATE_STRICT_CODES` 的码即使只是 warning 也点名）；Lint 有 error 时点一条 `browser_stages_skipped`，且**浏览器五阶段整个不跑**——那五项显示 0 不是通过，是失明。阶段按结构认，CLI 加阶段不用改表。升级后先看 `--help`，并把噪声表与下表一起复核。

- 字体栈出现未声明 `@font-face` 的家族判 **error**（家族名要用映射表认的写法，认 `"SF Mono"`）。字族三支：正文 `--ctv-font-family`、衬线标题 `--ctv-font-display`（模板 `typography.displayFamily`）、等宽读数 `--ctv-font-mono`——组件页的刊头 `.masthead` 与章号水印 `.folio`（`_components.py`）按这两支排，水印是全片唯一读不到的字，透明度只走 `opacity`（`color-mix` 混文本色会被 `test_text_contrast` 当正文判 4.5:1）。
- 干净基线：Lint 0 error、Runtime/Motion/Contrast 全 0、Layout 0 error。warning 条数随稿子规模走，只看类型：
  - 噪声（真源是 `GATE_NOISE_CODES`，`tests/check_docs.py` 逐码对账）：`gsap_callback_dom_measurement`、`timeline_track_too_dense`、`composition_file_too_large`、`nested_structure_needs_subcomposition`（每张卡一条）、`css_transition_used`、`overlapping_gsap_tweens`、`gsap_repeated_fromto_without_baseline`、`gsap_infinite_repeat`（开屏页）、`gsap_timeline_set_initial_hide`。
  - 误报：`negative_z_index`（条数 = CSS 里带负 z-index 的规则数；lint 静态扫 CSS，看不见已加的 `isolation`）。
  - 条数≈`5 + 卡片数 + 6`，别拿任何样本当固定值。`container_overflow` 不该出现（配图容器带 `data-layout-allow-overflow`），出现就是标记被拿掉或槽位塞了比例不对的 SVG。
- `text_occluded` 是"滚出窗口的行被静态判定"：三个豁免属性的继承规则不同——`data-layout-allow-occlusion` / `data-layout-allow-overlap` 只认元素自己身上，`data-layout-allow-overflow` 继承到子树（打在 `.verse` 一处）；同一属性 Layout 阶段用 `hasAttribute`、Contrast 阶段走 `closest()`。**调 `proseCoverageFloor` 优于层层打标**。横屏段落标题在入场附近会多出 info 级同码，`snapshot --at` 看一眼正常就忽略。
- 踩上不报错的几处：`validate`/`inspect`/`layout` 是废弃别名，用 `check`；`doctor --json` **恒退出 0**，当门禁必须读 `.ok`；要 warning 也阻断用 `check --strict`。
- 跨机逐帧一致用 `render --docker`；核对时间轴 `timeline --json`；预览服务 `preview --background`。`clip_media_fit`（音频短于 `data-duration`）与 `clipped_text` 不在噪声之列，都要当真。

### Craft 阶段：三条"模板自己会犯"的 warning

`craft` 不在噪声表里，它报的都是**成片质量**问题。**这三条是待办，不是噪声**：

| code | 它在说什么 | 模板为什么会有 | 怎么消 |
|---|---|---|---|
| `first_frame_empty` | 第 0 帧只有背景。**它就是社交平台的分享封面** | 已不是模板的默认：开屏默认 hero 且**第一页不做擦除**，标题从半程起点（`animation.opening.hero.title.start`）推到落位，第 0 帧就有标题/强调线 | 手写 HTML/SVG 从零态进场才会再触发：给开屏写 `opening_layout: "canvas"` 出静态海报，或给标题一条起点非零的编排 |
| `line_unread` | 某句停留短于可读下限（约 `0.5s + 0.3s × 词数`，片尾末句另要 ≥2s） | 句子时长来自 TTS，短句配长片时它就是那么短 | 回写稿：短句并进相邻句，或拆段让单句变长（`writing.md`「一句多长」） |
| `text_below_floor` | 某处正文 < 28px（短边 2.6%，手机可读下限） | 模板的阅读字号（`.chapter-num`、agenda 的 kicker/时长、内容段 kicker、横屏说话人标签）都已提到 ≥28px；仍会触发的是作者自己的 SVG/长文案 | 改 `_template.py` 对应字号到 ≥28，或该处只是装饰时打 `data-layout-ignore` |

`check` 不会因为它们失败（warning 不进退出码），但成片确实有毛病。它们会被 `run.py` 以 `unregistered:<code>` 点名。**别登记进 `GATE_NOISE_CODES` 来消停**——那等于承认"封面是黑的、字幕读不完"可以接受。
