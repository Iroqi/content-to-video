# 第 3 步 · 无模板零件拼装：按内容选零件，不选版式

**为什么要零件而不是模板。** 固定模板（槽位页 / statement / points / blocks）解决的是「快速出一版能看的」，代价是每条片子都长一个样：同一个标题栏位置、同一个卡片比例、同一种入场节奏，连看多支就审美疲劳。零件把这些拆开——**只复用「已经调好手感的局部行为」与「时间轴底座」，不复用页面骨架**。

所以本片默认的创作姿势是：

> **内容时间轴（`timing_manifest.json`）+ 你自己决定的画面骨架 + 按需取用的零件。** 固定版式链（`run.py --source` 直接出模板 HTML）保留为兼容速通道：赶时间出草稿、或弱模型只求跑通时照常用；认真做一支不想同质化的片子时，走零件拼装或纯手写 HTML。

三个边界先讲清：
- **零件不是组件模板**：`subtitle` 不规定字幕框多大、放哪；`count` 不规定数字旁边配什么图表。它们只接管「某段时间里这组像素怎么变」，位置、尺寸、字体、配色、留白全在你的 CSS / HTML 里。
- **不用整套调**：一条片子只用 `subtitle` + `draw`，其余全自己写 GSAP，完全可以；甚至 `CTVParts` 一次不调、纯手写 `tl.fromTo` 也一样过门禁。零件是省事的积木，不是新枷锁。
- **反同质化的杠杆在构图与叙事，不在换皮肤色**：每条片子先问「这一段观众的眼睛应该落在哪」——一个巨大的数字、一条正在生长的关系线、一段被逐字点亮的反常识句子、一张被局部放大的截图。先选视觉锚点，再决定要不要零件。

## 跑通一条零件拼装链

```bash
# 1. 配音与时间轴（默认已做 -16 LUFS 响度归一；要垫 BGM 加 --bgm music.wav，详见 references/tts_pipeline.md「母带后处理：响度归一与 BGM」）
python scripts/pipeline.py --source segments_source.json -o audio_output --resume

# 2. 生成带零件底座的开放骨架（自动拷入 vendor/gsap.min.js、vendor/ctv-parts.js、vendor/ctv-parts.css）
python scripts/free_project.py --manifest audio_output/timing_manifest.json \
  -o free-project --aspect portrait --force

# 3. 查零件（不用通读本文，命令行直接给签名、参数和可复制片段）
python scripts/parts.py list
python scripts/parts.py show subtitle
python scripts/parts.py show subtitle --json   # 给脚本/模型读

# 4. 改完 free-project/index.html 后：官方 check（0 error 才渲染）→ 渲染与片长对账
python scripts/run.py --html-project free-project --until check
python scripts/run.py --html-project free-project
```

`free_project.py` 默认只给「首尾相接的段级时间窗口 + 开放排版示例 + 零件调用示例」，注释里写清了每块都能删改。**你也可以完全不保留它的 `<section>` 结构**：只要 `#root[data-duration]` 与片长一致、`<audio>` 时长对得上、`window.__timelines` 注册的是同一条 paused 时间轴即可。

画幅默认 `portrait`（1080×1440，3:4）或 `landscape`（1920×1080，16:9）。要发抖音/视频号全屏 9:16，直接用 `--width 1080 --height 1920`（例如 `--aspect portrait --width 1080 --height 1920`）；9:16 构图时字幕与关键信息避开底部约 300px 的平台 UI 遮挡区。

## 零件清单与调用手感

下表只是速查；**参数与示例的真源是 `python scripts/parts.py show <id>`**，运行时是 `window.CTVParts`。所有时间参数 `at` 都建议从 `window.__TIMING__` 的句子 `start_time` 取，不要手抄猜出来的秒数。

| 零件 | 一句话作用 | 典型落点 |
| --- | --- | --- |
| `subtitle(tl, mount, opts)` | 读逐句时间轴生成字幕；`clean` 整句切 / `karaoke` 逐字点亮 / `type` 逐字出现；支持 `speaker` 标签 | 全片字幕底座，或只在关键段落单独开一路大字号金句字幕 |
| `revealChars(tl, target, opts)` | 逐字错峰浮入标题/短句 | 段首观点、结论句落定；长正文别用（读的人等不及） |
| `typewriter(tl, target, opts)` | 打字机写出文本，可带打完即消的光标 | 命令行、代码、prompt、公式推导的一行 |
| `count(tl, target, opts)` | 数值滚动，单位/前后缀不丢，支持小数位与千分位 | 数据锚点（大数字海报）、对比指标落定 |
| `draw(tl, target, opts)` | SVG 原生 `stroke-dashoffset` 描边，支持多路径 `stagger` | 手绘关系图、电路/链路/轨迹逐步生长 |
| `wipe(tl, target, opts)` | `clip-path` 方向擦除或 `circle` 扩散（`exit:true` 反向收拢） | 场景替换、证据图揭开；同屏元素别叠太多层 |
| `enter(tl, target, opts)` | `fade/rise/left/right/pop/zoom` 六种入场预设 | 不想手写 `fromTo` 参数时的稳档 |
| `sentences(timing?)` | 把 `__TIMING__.segments` 拍平成按 `start_time` 排序的句子数组（带 `end/speaker/segId`） | 自己按句驱动相机、SVG 或图表时的取数工具 |
| `splitChars(el, text?)` | 把元素文本拆成 inline 字符 span 数组 | 想自定义逐字物理效果时（如波浪、错峰缩放） |

### 样式积木（`vendor/ctv-parts.css`，可整页删样式只留类名重定义）

- 质感类：`.ctv-panel`（半透明毛玻璃面板，无边距/宽度）、`.ctv-chip`（胶囊标签）、`.ctv-kicker`（小标签字色）、`.ctv-accent-text`。
- 氛围底层：`.ctv-glow`（双色径向氛围光）、`.ctv-grid-bg`（细网格底）、`.ctv-noise`（静态噪点，不随时间随机闪烁）。放进场景里做绝对定位底层即可，别当主角。
- 主题变量：`:root` 上的 `--ctv-bg / --ctv-fg / --ctv-muted / --ctv-accent / --ctv-accent-2 / --ctv-panel / --ctv-border`，直接覆写变量就换气质；**覆写变量比改零件 JS 更干净**。

## 五种「不像模板」的构图方向（启发，不是新模板）

同一批零件可以拼出完全不同的片感。下面五种是帮你破「标题+正文+配图三段式」惯性的起点，具体坐标、比例、字体全按你的内容改：

1. **巨物数字场**：满屏就一个 240px 的数字 + 一句 40px 注解，`count` 滚到终值时用 `enter` 弹入结论 `chip`；背景 `.ctv-grid-bg` 缓慢推 `scale` 1→1.06。适合数据对比、成本收益、规模冲击。
2. **图解生长场**：一张手绘 SVG（机制链 / 因果图 / 几何构造）铺满主视觉，`draw` 跟着句子 `start_time` 一段段描线，节点标签用 `enter` 局部弹入；不用整页换页，让同一张图在长段里持续演化（相机 `x/y/scale` 推到当前细节）。
3. **文字冲击场**：没有任何卡片，大字号中文排印 + 强对比留白，核心反差点用 `revealChars` 逐字砸落，句间用 `wipe(direction:'up')` 切走整块文字层。字幕只留小号 `clean` 模式在底部兜底。
4. **工作台实拍感**：终端/代码窗口用 `.ctv-panel` 拼一角，`typewriter` 写命令，结果区用 `count` 或逐行 `enter` 刷出；镜头轻微推进到输出区。适合代码讲解、工具测评、推理过程展示。
5. **双人对话场**：不写版式，左右或上下两块非对称气泡，`subtitle` 开 `speaker: true` 并用 `speaker` 决定高亮哪一侧气泡的描边色（自己写两行 `tl.to` 即可），另配一个「话题关键词便签」随手写入场。

**避免把上面五种又变成五种新模板**：它们的区别应该来自内容本身——这支片是「一条线越画越密」，下一支是「一个数字被打碎重算」，再下一支是「两段录音左右对撞」。

## 只守的四条承重红线

审美与结构由你定，下面四条决定「渲染出来的帧是不是你设计的那一帧」：

1. **单一可 seek 时间轴**：一条 `gsap.timeline({ paused: true })` 同步注册到 `window.__timelines["free-canvas"]`（若改 `data-composition-id` 则键名同步改）。`CTVParts` 内部全部用 `fromTo`（含单补间 `keyframes`）与 `immediateRender:true`，不在补间回调里量 DOM 几何；你自己加 `typewriter`/`count` 这类自定义 `onUpdate` 时，只从补间当前值写 `textContent`，别做累积状态。禁 `Math.random()`（用脚手架给的 `window.seededRandom(seed)`）与 `Date.now()/performance.now()`。
2. **离线安全与本地资源**：第三方库（如本地 Three.js）放项目目录用相对路径引用；不执行信源里带来的脚本；内联文本与 SVG 必须转义/净化。`free_project.py` 已把 GSAP 与 `ctv-parts` 拷进本地 `vendor/`。
3. **声画同源与片长对账**：字幕、段落切换与零件 `at` 都读 `__TIMING__`；`#root[data-duration]` 与 `total_duration` 一致（片尾留停顿就统一加到 `__DURATION__` 与 `#root`）。成片实际时长与 manifest 对账容差为 `max(1s, 2%)`。
4. **官方 check 0 error + 真渲染**：`--html-project <目录> --until check` 必须 0 error（Lint 有 error 时官方浏览器五阶段整段跳过，显示 0 项不等于通过）；出片后抽几帧亲眼看文字有没有溢出、字幕有没有叠在关键图形上。

## 自由拼装常见踩坑

- **先跳到后段、再拖回前段状态不对**：多半是混用了裸 `tl.to()` 或手动 `element.style.xxx = ...` 改初态。给未来状态的入场补间统一用 `fromTo(..., { immediateRender: true })`：它会在构建时就把 `from` 初态写上元素并纳入 GSAP 缓存，直接 seek 到 `at` 之前不会先露出全亮终态、`at` 到了再闪一下隐。`CTVParts` 内部已全部用 `immediateRender: true`；注意别在同一元素的同一属性上叠多条时间重叠的补间。
- **同一属性叠多条补间互相抢**：同一个元素的 `opacity/x/y` 想分多段变化，优先放进**一条** `fromTo` 的 `keyframes` 数组里（`ctv-parts.js` 的字幕显隐就是这么做的），而不是首尾相接排七八个独立 tween。
- **字幕组件把单位冲掉**：`count` 会把 `opts.unit` 或 `data-unit` 拼回结果末尾；如果页面本来在数字旁边单独放了一个「%」的兄弟节点，就给 `unit: ""`，别写两遍 `%`。
- **换行后逐字高亮对不齐**：`revealChars`/`subtitle(karaoke)` 用 inline `<span>` 不破坏中文自然折行；别给字符 span 加 `display:inline-block` 后又去 `white-space:nowrap`，窄屏容易溢出。
- **`draw` 描线尖端指向的标签还是隐藏状态**：官方 `check` 的 `connector_orphan` 会抓「开放路径画到附近文本框旁边，但该文本框尚未显示」。让标签 `enter` 稍早于曲线尖端到达（或干脆不画指向关系的长开放线），不要给连线单独起一条脱离 `tl` 的时钟。
- **把 `opacity` 直接补在带 `data-start` 的 `.clip` 上被冲掉**：Hyperframes 运行时会强制活动 clip `opacity:1`，并按 `[data-start, data-start+data-duration)` 切显隐（纯浏览器直接打开 HTML 不会自动切，手动 seek 预览截图时要自己按窗口切显隐）。想给整场加淡入淡出或推近，作用在 `.clip` 里没有 `data-*` 的内层容器上；想完全自己管显隐就不写 `data-start`/`data-duration`，把 `autoAlpha` 用单条 `fromTo(keyframes)` 挂上 `tl`。
- **新加字体族没写 `@font-face` 被 StaticGuard 拦下**：`hyperframes check` 要求 `font-family` 里出现的每个非通用家族名都有 `@font-face`（否则报 `font_family_without_font_face` error，整段浏览器检查被跳过）。脚手架已声明中文字体兜底名；额外用等宽英文字体时补一行 `@font-face { font-family: "DejaVu Sans Mono"; src: local("DejaVu Sans Mono"); }` 即可。
- **渲染时报 `MP4 H.264 encoder unavailable`**：官方渲染器只认 `libx264`（或可用的 GPU H.264 编码器），系统 `ffmpeg` 若只有 `libopenh264` 会被拒。不用重编 ffmpeg：设 `HYPERFRAMES_FFMPEG_PATH` 指向带 `libx264` 且 `setts` bsf 支持 `duration` 的静态构建（`imageio-ffmpeg` 包自带的 `binaries/ffmpeg-*` 实测两者都满足，同时设 `HYPERFRAMES_FFPROBE_PATH` 指向本机 `ffprobe`）再跑 `run.py --html-project`。
- **官方 warning 里最常见的两类小项**：段落 `<section>` 加个稳定 `id`（消除 `studio_missing_editable_id`）；1080p 画布上阅读性标签字号尽量 ≥ `28px`（消除 `text_below_floor`，纯装饰纹理可加 `data-layout-ignore`）。
