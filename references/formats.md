# 第 1 步 · 体裁适配与能力边界

这份回答一件事：**拿到一类内容，不改代码现在能交到什么程度**。写稿之前读它，选错体裁比选错动效贵得多——第 1 步定的 `layout` / `beats` 决定后面三步有没有得救。

评级口径是「不改生成代码、按现有文档写法出片」的成品质量，不是「理论上能不能做」。依据只认仓库里真有的代码与文档，不认设想中的能力。

> **适用范围**：下表的缺口都是**模板链**（`images.json` + `animate` 契约 + 版式生成器）的边界。走**自由创作档**（`scripts/free_project.py` 出时间轴骨架 + 自写 HTML + `run.py --html-project`）时，本地 WebGL/GLSL、`<canvas>`、Three.js、语法高亮 DOM、本地 KaTeX/MathJax 都能离线跑——只要守住同步可 seek 时间轴、离线资源与官方 check 那几条红线（见 `references/rendering.md`「自由创作档」）。预渲染视频素材是省事选项，不再是唯一出路。

| 档 | 含义 |
|---|---|
| **A 原生** | 现成版式与动效档直接组合，效果由 skill 自己生成 |
| **B 贴素材** | 能出片，但画面效果在 skill 之外预渲染，skill 只负责排版、配音、时间轴 |
| **C 手工** | 能做，但要手写大量 SVG，且有一类结构能力缺失 |

## 一、八类逐项评估

| 体裁 | 档 | 现成能力（真源） | 边界 / 缺口 |
|---|---|---|---|
| **1 宣传片** | A 原生 | `opening` / `closing` agenda 卡、整页海报版式、`tagline` / `cta`、wipe 转场、标题裁窗揭示、逐句 `beats` 编排、`#cam` 运镜、字幕板 | 没有整片一条音乐轨：音频侧只有一条 TTS 口播轨，时间轴由句长驱动而非 BPM。`at_time` 与语音无绑定，重配音或改 `--gap` 会整体错位且不报错。适合「念稿 + 版式」，不适合卡点剪辑 |
| **2 数据动画** | A 原生 | `canvas_kit.py` 的 axis / bars / polyline / circle / rule / text / panel，`count` 数字滚动与 `odometer` 跨档进位，`draw` 描边自绘，`check_svg.py` 的数据图几何自查 | 没有饼图 / 散点 / 热力 / 桑基 kind，坐标与刻度要自己算。补 kind 是最便宜的一次扩容，但手写 SVG 也能过门禁 |
| **3 代码讲解** | C 手工 | SVG `text` 的逐字 / `chunk:"word"`、`decode` 逐行锁定、`stagger` 逐行亮出；`check_svg.py` 有等宽字符宽度估算（CJK 1em / 拉丁 0.55em） | 模板链没有代码块版式与语法高亮；自由创作档可直接写带高亮的 `<pre><code>` DOM 并逐行补间，或补 code kind 离线转译 |
| **4 三维** | B 贴素材 | `images.json` 认 `.mp4/.webm/.mov/.avi/.mkv`（`MEDIA_VIDEO_EXTS`）；仅有 `transformPerspective` 的 peel 翻页转场 | 模板链没有 3D 场景且 `animate` 只对 `.svg` 生效（视频段不能叠逐拍图内编排）；自由创作档可直接跑本地 Three.js/WebGL，或预渲染视频接入 |
| **5 数学** | C 手工 | SVG `text` 放 Unicode 符号；`morph`（同拓扑）与参数演绎做函数 / 几何动画 | 模板链没有 LaTeX / MathJax 分式与矩阵排版；自由创作档可用本地 KaTeX/MathJax 离线渲染公式后做 DOM/SVG 补间 |
| **6 着色器** | B 贴素材 | 同三维：预渲染成合规视频素材接入；`media_start` / `fade_in` / `fade_out` / `duck` 全套素材旋钮 | 模板链无 WebGL / GLSL / `<canvas>`，预渲染 mp4 是省事路径；自由创作档可直接离线跑 GLSL/WebGL（按时间轴 `draw(t)` 重绘，禁墙钟） |
| **7 角色动画** | C 手工 | SVG 补间 + `morph` + `drag`（链尾跟随）+ `trail`（残影），适用「简笔角色 + 风格化位移」 | 模板链没有骨骼与口型同步；复杂表演可预渲染素材，或在自由创作档用本地骨骼库按时间轴驱动 |
| **8 网页导览** | B 贴素材 | 无浏览器滚动捕获入口；正解是离线逐帧录屏 → ffmpeg 固定帧率合成 → 按视频素材接入 | 标注与录屏不能同段混用（`animate` 与视频互斥）。要么把圈注烘进录屏本身，要么拆成相邻两段 |

### 结构页按体裁路由

`opening` / `closing` 是 agenda 投影卡（开屏列各段标题当目录、结尾列 `takeaway` 当小结），前提是本就有"几个并列要点"这个骨架。叙述展开型没有骨架，硬加就是目录冒充开场。

| 体裁 | 写法 |
| --- | --- |
| 章节型：周报 / 清单 / **宣传片** / 科普六步 | 写 `opening` / `closing` 当目录与小结（宣传片 A 档原生能力就用它） |
| 叙述型：故事 / 案例 / 书评 / 影评 / 播客节选 | **不写 `opening`**，首段第一句带钩子直接进场；`closing` 只在真有收束时写 |
| 只要封面、不要目录 | `opening_layout: "canvas"`；或删掉 `opening`、给首段配图 |

删结构页**不等于**解决分享封面：`first_frame_empty` 单独管，内容段标题也从零态进场，叙述型得靠首段配图或非零起点编排填上第 0 帧（见 `references/rendering.md`）。

## 二、三条跨体裁的结构性约束

这三条不是八个独立缺口，是同一处根因在不同体裁上的投影，别逐项去补。

1. **时间轴由 TTS 句长驱动**。`scripts/_timeline.py` 的 `at` 按句长插值；`at_time` 是绝对秒逃生口，与语音没有任何绑定。宣传片卡点、动态歌曲、代码演示的敲键节奏都撞在这条上。
2. **视频素材与逐拍编排互斥**。`scripts/_images_schema.py` 的 `_check_animate` 拒绝非 SVG 的 `src` 写 `animate`。三维、着色器、网页导览三项共享这条边界；要标注就把标注烘进素材，或拆段。
3. **画幅只有双分块**。`scripts/_template.py` 顶层按 `vertical` / `landscape` 分块，`--aspect` 只认 `portrait|landscape`，未知值直接报错。竖屏是 1080×1440（3:4），不是平台标准的 9:16。

## 三、B 档的统一落地路径

三维、着色器、网页导览三类共用同一条路径。可照抄的合规接入片段与生成它的命令都钉在这里，并接进官方门禁（`tests/check_image_snippets.py` 校验片段、`tests/check_examples.py` 校验整稿）——照抄一份过不了契约层的片段，比没有片段更糟。

**离线录制**（以网页导览为例；shader 与三维渲染同理，只要最终产物是一个固定帧率的 mp4）：逐帧截图到目录，固定帧数、固定帧率合成，时间轴完全确定、没有加载空转：

```bash
# 逐帧截图 → 25fps 合成；把加载等待与鼠标轨迹都烘进像素里
ffmpeg -framerate 25 -i frames/%04d.png -c:v libx264 -pix_fmt yuv420p hf-project/images/tour.mp4
```

**接入片段**（`hf-project/images.json`，键必须是真实段落 id；这里用 `seg2` 与本文档示例一致）：

```json
{
  "seg2": {"src": "images/tour.mp4", "muted": true, "loop": true,
           "media_start": 0.4, "fade_in": 0.3, "fade_out": 0.3,
           "provider": "chromium + playwright + ffmpeg",
           "source_url": "file://demo_site.html",
           "attribution": "本地示例页，离线逐帧录制"}
}
```

`muted:true` 是默认安全项：视频段一旦想起用原声当主体，必须显式写 `volume` 并配套 `duck:false`，否则原声会压着口播一起播且链上不报错。写好片段后管家 CLI 可以替你过一遍契约层，避免手抄字段名拼对一半：

```bash
python scripts/attach_media.py --images hf-project/images.json --segment seg2 \
  --src images/tour.mp4 --media-start 0.4 --loop --fade-in 0.3 --fade-out 0.3 \
  --provider "chromium + playwright + ffmpeg" \
  --source-url "file://demo_site.html" \
  --attribution "本地示例页，离线逐帧录制"
```

上面这条命令产出的条目与手写片段逐字段一致，`--dry-run` 可只打印不写盘。CLI 只生成/合并条目并在写盘前调用 `validate_images_json`；它不录制、不渲染，**不会**替视频段写 `animate`（写了也被契约层拒）。三维与着色器把 `--src` 换成自己的预渲染 mp4 即可，其余完全一致。

**用视频模型生成情景演绎素材（可选，能力 `video.generate`）**：当某段要的是真实感人物动作、生活情境或环境氛围（例如「深夜白领对着不断弹出的消息揉眉心」），静态图和卡片都演不出来时，可以在配图阶段先用 `scripts/gen_clip.py` 调 Agnes Video 生成 mp4，再自动走上面同一套 `attach_media` 契约挂进 `images.json`。它**不进 `run.py` 主链路**：视频生成是分钟级外部异步任务，应当在渲染前一次性备好素材。

先读清边界再决定要不要用它：

- **交给它**：人物动作与情绪、生活/工作场景还原、环境氛围、B-roll 过场。
- **别交给它**：画面里的精确文字（模型写汉字容易乱码，所以字幕和数字继续由管线叠加；脚本默认在提示词末尾追加「不要出现文字/字幕/水印」，确需画面文字才加 `--allow-text`）、数据图表与流程结构（继续走图表版式和 Auto-Viz）、要跟着旁白逐句换画面的段（一段生成视频是一个连续镜头）。
- **前置条件**：设环境变量 `AGNES_API_KEY`（脚本不内置密钥；`AGNES_BASE_URL` 默认 `https://api.agnes-ai.cn/v1`）。免费档同时只允许 1 个任务在跑（并发必 429），单条 4 秒 720P 实测约 1.5–3 分钟，所以批量 `--plan` **严格串行**逐条跑。

```bash
# 单条：默认按普通图槽生成 4:3 短片，落到项目 images/ 并写进 images.json（给 --source 且该段是 canvas 满幅时自动用 3:4）
python scripts/gen_clip.py --images hf-project/images.json --segment seg2 \
  --prompt "深夜办公室，年轻白领盯着不断弹出消息的屏幕，疲惫揉眉心，镜头缓慢推近，冷色屏幕光" \
  --aspect portrait --source segments_source.json --seconds 5

# 批量：clips.json 形如 [{"segment":"seg2","prompt":"..."},{"segment":"seg3","prompt":"...","seconds":6}]
# 严格串行；某段失败立即停（exit 3）但已完成段落保留，修好直接重跑同一命令即可续跑
python scripts/gen_clip.py --images hf-project/images.json --plan clips.json --aspect portrait
```

生成与挂载的默认行为都按「口播优先」设计：默认 `muted: true` + 循环播放（`loop`），渲染器把 `<video>` 精确裁在该段的可见窗口上——所以模型给出的整数秒片长和旁白段长不完全相等也不会黑屏或错位；想让视频原声当氛围垫底用 `--unmuted`（渲染端自动压低音量并在人声频段开让路 EQ，可用 `--volume` 覆盖）。重跑时**已存在的非空 mp4 默认直接复用**（不重新花几分钟生成、不重复计费），要重做镜头加 `--regenerate`，只改挂载加 `--force`。`keyframe`（`--first-frame`/`--last-frame`）与 `reference`（`--image`/`--audio`）也可用，但参考媒体只接受**公开可访问的 http(s) URL**（服务端不会自动上传本地文件）。本地预检不合法、未设 key 或契约不过退 2，生成失败/超时/下载失败退 3；任务超时后服务端仍在跑，可用 `--resume-id <video_id>` 跳过创建直接续查下载。参数全集见 `python scripts/gen_clip.py --help`。

## 四、整稿示例（网页导览）

B 档的稿子按普通解说写就行：画面在 `images.json`，不要在这一步试图写 `beats` 去驱动素材内部。

```json
{
  "title": "仓库网页导览",
  "opening": "走一遍这个真实仓库的三个入口，看看一份信源是怎么变成视频的。",
  "segments": [
    {"id": "seg1", "title": "先看最新提交", "tagline": "实录",
     "text": "首屏最新提交是一次动效档的合并记录。往下看 README 的四步流水线，从写稿到出片。",
     "takeaway": "改动都有据可查"},
    {"id": "seg2", "title": "再看编排档位", "tagline": "实录",
     "text": "动效档位表里，每一档只答一件事：这一拍该怎么动。录屏会跟着这段旁白走。",
     "takeaway": "画面跟着旁白，不跟着节拍"}
  ],
  "closing": "三个入口走完，这条链路就清楚了。",
  "cta": "关注我们"
}
```

`--dry-run` 整稿可过；`seg2` 对应上面的 `images.json` 片段。画幅、字号、字幕跟随口播的验收见 `references/look.md`；科普推演片的六步结构另见 `references/science.md`（不在八类里，按自己的专项走）。

## 五、优先级

- **先做 A 档**（宣传片 / 数据动画）：不需要改代码，也是这条流水线的设计目标。
- **B 档照第三节抄**：三类共用一份片段；「素材接入」有过门禁的契约示例与管家 CLI，不是口头建议。
- **C 档两条路**：在模板链内，代码讲解 / 数学 / 角色动画的缺口在编译期（code kind、LaTeX → SVG 离线转译、骨骼），补转译需同步登记 `tests/check_examples.py`；不想补转译就直接走自由创作档写 DOM / Canvas / WebGL。
- **想扩 9:16**：那是第二节第三条结构性约束，改动面是模板第三分块与全量 golden 基线，属于独立一轮，别和体裁适配混在一起做。
- **换画风 / 想知道画风有没有上限**：看第六节，别从渲染后端想起。

## 六、画风与动画的能力上限

「各种画风动画，SVG 是不是有做不到的」——**有上限，但不在画风这一层，在「每帧像素由谁算」和「能不能按旁白逐拍改」这两处**。分开这两处，才不会为了换画风去换渲染后端。

**画风层基本没有天花板**。画风是「对已画好的图做确定性后处理」，产出仍是一份带 `#id` 的标准 SVG，`animate` 照常挂。判据只有一句（见 `references/extensions.md`）：**换画风，不动一行 `animate.steps`**——编排按 `#id` 寻址，画风层与编排层唯一的接口就是 `#id` 集合。`scripts/_svg_sanitize.py` 只删 `script` / `foreignObject` / SMIL 墙钟标签与外链，保留 `<filter>` / `<pattern>` / `<mask>` 和内部 `url(#id)`；内置 `scripts/extensions/sketch/compile.py` 就用 `feTurbulence` 加 `feDisplacementMap` 做出 sketch / rough / pixel 三档，几何、id、text 全不动。手绘线、素描、像素、版画纸纹、霓虹辉光、故障错位都在这一层。

**真正的硬上限**是下面三条，都不是「多写几个 filter」能绕过的：

| 上限 | 表现 | 根因 | 现有解法 |
|---|---|---|---|
| 每帧像素要现算 | GLSL / 光追 / 流体 / 真三维像素场 | SVG 是声明式场景图，时间线只补间离散属性，没有「逐帧重算像素」的位置 | `asset-transcoder` 离线渲成视频素材 |
| 运行时状态机 | 骨骼 / IK / 口型同步 / 物理 / 随机粒子 | 确定性红线禁随机与墙钟，SMIL 被净化剥掉，`animate.steps` 是静态列表 | `references/imagery.md` 劝退：管线外渲成短片 |
| 自走素材与逐拍编排互斥 | 想同时「素材自己动」+「按旁白逐句改画面」 | `scripts/_images_schema.py` 的 `_check_animate` 拒绝非 SVG 的 `src` 写 `animate` | 拆相邻两段，或把标注烘进素材 |

**还有一条软上限**：图元规模与抓帧性能。原生 canvas 对照实验里它更快也更炫，但按预先定死的判据（只有明显赢在逐拍联动才值得动约束）并不成立——SVG 已经能逐拍联动，渲染器本来就是逐帧截图；`references/extensions.md` 也把「运行时注入第三方 JS」列为禁项（针对模板链画风扩展；自由创作档允许项目内本地第三方库）。别拿「元素多了会慢」当换后端的理由。

**落地路由**（换画风先看这张表）：

| 想要什么 | 走哪层 | `animate.steps` 保得住吗 |
|---|---|---|
| 换画风（手绘 / 像素 / 版画 / 辉光 / …） | `style-filter` 编译期 | 保得住 |
| 外部关键帧 / CSV 时序 / LaTeX → SVG 的动作 | `steps-compiler` | 保得住 |
| 着色器 / 三维 / 复杂角色 / 网页导览 | `asset-transcoder` + 第三节的管家 CLI | 同段不行 |
| 实时可编排像素场 / 自定义逐帧绘制 / 骨骼驱动 | 自由创作档：本地 canvas / WebGL + 确定性 `draw(t)` | 不走 `animate.steps`，直接守自由档四条承重红线即可 |

**一句话判据**：这个效果能不能在编译期写成「一组带 `#id` 的 SVG 元素 + 一组 `animate.steps`」？能 → 模板链 SVG 加画风扩展最省事；不能且卡在「每帧像素要现算」→ 想省事走预渲染素材，想原生可控走自由创作档写 `draw(t)`；不能且卡在「角色要自己动」→ 可预渲染素材，或在自由创作档把状态机改成时间的确定函数。

**画风与后端分开选**：模板链里换画风优先在编译期解（成本最低、不碰确定性红线）；需要逐帧像素或自定义场景图时，自由创作档就是已经接好时间轴与官方门禁的 canvas/WebGL 后端，不必另起一套渲染运行时。
