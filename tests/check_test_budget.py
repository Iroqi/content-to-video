#!/usr/bin/env python3
"""维护者工具：守住测试套件的增长（只依赖标准库）。

这个检查要拦的不是"多"，是**多到了哪一层**：测试文件一旦按"每次改动新建一份"
组织，读者就再也找不到某个契约的测试在哪、删了代码却留着测试也发现不了
（绿着，但没锁任何东西）。

四道闸，各守一件真实发生过的事：

1. **总量**：用例数上限。红线到了不一定要删测试——但必须重新做一次
   "一条用例顶几条"的合并，或明确宣布抬线，而不是继续往上叠。
2. **单文件**：一个测试文件超过上限 = 它服务了不止一个决策时刻，该拆。
3. **以轮次编号命名**：`test_*.py` 里出现 `<数字>` 就报——那不是一个主题，
   是"某一轮 review 的收件箱"。它们当初记的账由下面的归属检查兜住。
4. **同一个类里同名用例**：`def test_x` 写两遍时 `unittest` 只收后一个，前一
   条静默不跑，而上面的总量按文本里的 `def` 数，还会把它算成两条。这是
   "绿着，但没锁住任何东西"最安静的一种：复制粘贴一次就抹掉一条契约锁。
   重复检测按类分组——不同类里同名 `test_x` 是正常写法，不算重复。

另外量一次**缺陷锁的生卒**：docstring 里写了「修复前 / 此前 / 曾经 / 会红」
这类字样的用例，在它锁的那个行为回归时才有价值。一条这样的锁如果绑的函数
早就被删了（`hasattr(x, "y") == False` 那类），它就是一条永远绿的墓碑——
它证明不了任何事，只证明它自己没被人忘掉。数出来报出去，让读的人自己判。

用法：python tests/check_test_budget.py     # 超限时退出码 1
"""
import ast
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, "tests")

# 用例数上限。红线 1925、单文件 120，量的是**查找成本**（改一个模块要读哪个
# 文件），不是运行时长：全量 10 秒、平均每条约 5ms，时间不是瓶颈。一份测试文件
# 服务一个契约，不服务一次改动；按改动开文件会让同一契约的断言散在多处，
# 改一处漏一处且全绿。
# 超线先做"一条用例顶几条"的合并；确实合并不了才抬线，并在此写清三件事：
# 新能力落在几处真源、判据是不是产物级、新增用例并进哪份契约文件。历次核算
# 过程不留在文件里——用例本身与它们的契约文件就是结果。
#
# 1936：本轮覆盖八处独立安全/确定性边界——CI 失败传播、输出路径软链接、
# 无 ffmpeg 的静音回退、生成器调用隔离、显式空 voice_style、扩展跨进程确定性与
# 观感帧缓存内容指纹，以及 Windows 原子替换的瞬时占用。新增 10 条用例全部并进
# 对应的既有契约文件；每处都有实际产物或调用状态作判据，不靠模拟实现本身，
# 也没有引入第二套生产逻辑。
#
# 1944：本轮三处能力都落在**同一处真源**（scripts/_render_backend.py），没有新增
# 模块，也没有第二套生产逻辑——check 判词缓存（check_cache_key / run_check_cached，
# 实测 55.2s → 2.2s）、本地二进制直调（hyperframes_command）、分段复用自算指纹
# （segment_fingerprint / prepare_segment_reuse / commit_segment_fingerprint）。新增 9
# 条用例全部并进既有契约文件 tests/test_render_backend.py（66 → 75，全仓最大单文件
# 仍是 animate_timeline.py 的 116 条，未破 120）。判据都是产物级而非"实现没变"：缓存命中与否以**CLI 是否真被调用**为
# 准（失败路径绝不落缓存）、直调与否则以 `--version` 的**逐字符相等**为准、分段
# 复用以**指纹文件内容 + 命令行里是否出现 --resume** 为准；素材变更那条还用真实
# e2e 复核过（换素材后拒绝复用、重抓 148.3s、新素材进成片）。先做过一轮"一条顶
# 几条"的合并（6 条并成 3 条）才抬到这里。
#
# 1953：本轮修的是**同一处真源**（scripts/perceptual.py）的三处失明，没有新增
# 模块，也没有第二套生产逻辑——段区间跨段取下一段起点（多句段 5.67s 的采样点
# 此前全部无归属）、墨迹判据改局部对比度（氛围光渐变此前被算成内容，空图槽判
# 24.51% 恒过 2.5% 阈值）、采样步长 2.0s → 1.0s（死帧要求 3.0s，2.0s 步长下判据
# 数学上不可达）。新增 9 条用例全部并进既有契约文件 tests/test_perceptual.py
# （27 → 36）。
#
# 判据都是**产物级**而非"实现没变"：真实背景上的空图槽以**墨迹读数低于阈值**
# 为准（不是"函数被调用了"）、多句段归属以**每段样本数等于采样点数**为准、死帧
# 可达性以**最大采样间隔 < DEAD_SECONDS/2** 这个不变量为准（步长改回去这条会红）。
# 关键一条是 `RealBackgroundIsNotContent`：它按仓库真实 CSS 重建背景三层（渐变 +
# 网格 + 氛围光），因为旧测试用纯色底、恰好把这类失明挡在测试之外——同一场景
# 纯色底量 0.48%（正确报警）、真实底量 24.51%（假通过）。
# **反向验证过**：把这 9 条跑在旧实现上，8 条红（5 条 error + 3 条 fail），新实现
# 全绿——它们不是空转的断言。
#
# 1958：本轮加的是**第五条判据**（canvas_top_gap，构图偏置），仍在同一处真源
# scripts/perceptual.py，没有新增模块。上一轮修的三处失明让门禁能判"图槽里有
# 没有东西"（总量），这一轮补的是"东西压在哪儿"（分布）——实测三棱镜与散射图
# 细节占 17.29% / 6.91%（远超 SLOT_INK，总量判"有内容"），但主体全压在下半截，
# 顶部 176px / 160px（24% / 22%）是空的。阈值 20% 按实测重定：合格帧最大 11%
# （柱状图 80px）、偏置帧最小 22%。**只判顶部**：底部留白是示意图的常规收尾，
# 实测最大 13%，判它等于加一条永不触发的判据。
#
# 新增 5 条用例全部并进既有契约文件 tests/test_perceptual.py（36 → 41，仍远低于
# FILE_MAX_CASES=120）。判据同样是产物级：偏置以**判词类型是 top_gap 而不是
# thin** 为准（两条判据各判各的，不许对同一画面重复报警）、底部留白以**不报**
# 为准、框小到量不了以**返回 None 而非 0** 为准。
# **反向验证过**：把这 5 条跑在旧实现上，`test_bottom_heavy_composition_is_flagged`
# 红（漏报），其余 4 条是反向用例（防新实现误报，旧实现本就不报）故通过。
# 1963：本轮把模板打散成组件——版式新增 hero / statement / points 三档，
# 结构性页默认从 agenda 目录卡换成 hero 强钩子封面，theme 注册表加 paper /
# ember。新增 5 条用例全部并进既有契约文件 tests/test_contracts.py
# （59 → 64），没有新开文件，判据是产物级：默认开屏/结尾走 hero 以
# build_parts 输出的 layout 为准、statement/points 的 needs_image 豁免以
# 不配图能渲染为准、points 与 layout 的互相绑定以契约层报错为准、组件页以
# 渲染出的 DOM 类名（hero-ghost / recap-col / statement-title / points-list）
# 为准、三主题以底色令牌互不相同且未知主题被拒为准。
# 1967：本轮修的是同一条链上的两处「官方审计看不见画面」——颗粒层从真实元素
# 改成 body::after 伪元素（否则 restoreHitTesting 把全屏 pointer-events:none
# 覆盖层临时改成可命中，带 clip-path 的页文字全被判裁掉，官方 craft 审计从
# 第二页起失明），以及观感门禁认新组件版式（无图槽版式不量图槽、静态阅读页
# 不判死帧、开屏入场编排不换算页）。新增 4 条用例并进既有契约文件：
# tests/test_perceptual.py 2 条（组件页不被当槽位量 / 开屏入场不换算页），
# tests/test_html_golden.py 2 条（颗粒层必须是伪元素 / 阅读字号不低于官方
# 28px 下限）。判据都是产物级：前者以 analyze() 的判词集合为空为准，后者以
# 渲染 HTML 无 `<div class="grain">`、有 `body::after`、模板字号 ≥ 28 为准。
# 1968：build_from_structured 加一条版式推荐 [hint]（整段每句都以「第一/第二/
# 首先/其次…」开头 → 建议试 layout:"points"），只提示不拦稿。新增 1 条用例并进
# 既有契约文件 tests/test_contracts.py：判据是产物级——build_parts 的 stderr 里
# 有 "[hint]" 与 'layout:"points"'，普通段落不得报（防止误报）。
#
# 1978：本轮把整条链的功能收成**能力接口**——新增真源 scripts/_capabilities.py
# （9 项能力的目录与自校验）、壳 scripts/capability.py（list/show/run）、文档
# references/capabilities.md。新增 10 条用例单独成文件 tests/test_capabilities.py
# （服务「能力接口」这一个契约，不并进 test_contracts.py：那次管的是稿件字段契约，
# 与目录结构是两回事）。判据都是产物级：校验器喂一份改坏的目录必须报出对应字段
# （反向验证，不是空转）；每条能力的入口脚本 `--help` 真能跑；CLI 的 --json 字段
# 与注册表逐键相等；`run` 的参数与退出码原样透传；文档表与注册表逐行对账。

# 1992：本轮补的是**写稿侧的留存维度**——新增 scripts/audit.py（爆款体检：
# 钩子/节奏/收束/证据，只报不拦）与 references/viral.md。新增 14 条用例放
# tests/test_audit.py（服务「留存审计」这一个契约，新建文件是因为它审计的是
# 稿件的时间结构，与 test_contracts.py 管的字段契约不是一回事）。判据都是
# 产物级：每条判词以 analyze() 对真实稿件的输出为准，合格稿必须零 warn
# （防止退化成满屏噪音）；CLI 三条钉住 --json、坏输入退 2、--strict 只在
# warn 时退 5。没有新增第二套生产逻辑：时长估算与分句都复用既有真源。
# 2000：本轮补的是**模板打散的第二层**——版式元数据收口进 scripts/_layouts.py
# （一张注册表推出全部枚举），新增 scripts/_blocks.py 场景块（layout:"blocks"：
# stat / quote / bullets / steps / compare 五种块型按 1–4 块拼一页）与
# references/blocks.md。新增 8 条用例单独成文件 tests/test_blocks.py（服务「场景块」
# 这一个契约：块型注册表校验、与版式双向绑定、透传进 manifest、渲染 DOM/转义、
# 按句绑定的时间线——与字段契约、版式组件契约各是两回事）。判据都是产物级：
# 坏块型/坏字段/超限文字以 validate_segments_source 真抛 ValueError 为准，渲染以
# HTML 里五种块型的 DOM 与转义结果为准，时间线以生成的 GSAP 行字面相等为准。
# 2005：本轮补的是**自带项目直通**（`run.py --html-project`）：模型自己写一份
# Hyperframes composition，不走写稿/TTS/生成，直接用同一套官方门禁与渲染。
# 新增 3 条用例全部在 tests/test_run_orchestration.py 的 HtmlProjectBypass
# （服务「编排层边界」这一个契约，不新建文件）：一条判**不碰前序步骤**（假 TTS /
# 假装失败一次都没被调用、门禁与渲染各一次、时长对账 ok）、一条判**门禁 error 不
# 进渲染**、一条判**两条前提都是人话错误**（二选一入参、缺 index.html）。
# 判据都是产物级：以假入口记下的 argv/calls 与 production_report.json 的
# steps[video] 字段为准；时长对账另以"成片 2.0s vs data-duration 6.0s → short"
# 为判据（不是"函数被调用了"）。
# 2002：本轮补的是**能力目录的取舍层**——`tier` 字段（required / optional）把
# "不调它链还走不走得通"变成机器能读的一列，外加 `list --tier` 筛选与
# `references/capabilities.md` 的「哪些必须、哪些可选」「可以自己 vibe 的地方」两节。
# 新增 2 条用例仍在 tests/test_capabilities.py（服务同一个契约文件，不新建）：
# 一条判**目录真的能筛出旁路**（required 只剩三项、--tier optional 只返回可选），
# 一条判**入口文档说了可跳过**（SKILL.md 那句「用则用，不用可以自己 vibe」与
# 能力文档那两个节标题在场）。判据是产物级而非"实现没变"：前者以 CLI 的 JSON
# 输出与文本清单的「取舍」列为准，后者以文件里是否真有那句话为准。
# 2010：本轮补的是**症状 → 文档节的路由表**（`scripts/_routes.py` + `lookup.py`）。
# 新增 6 条用例单独成文件 tests/test_routes.py（服务「路由表」这一个契约：表能
# 自校验、校验器会响、查询真能命中想要的那条、`--gaps` 真会漏、三道门禁清单都认
# 这道闸）。判据都是产物级：以 CLI 的 JSON 输出第一条 id 与「漂移的点名」为准，
# 不是"函数被调用了"。另加一道结构门禁 tests/check_routes.py（三方对账第 7 道）。
# 2021：本轮补的是**统一交付验收层**（`scripts/_gate.py` 登记表 + `scripts/gate.py` CLI）。
# 8 条检查 / 4 套 profile / 一条统一判词 {id, level, msg, where}：判据仍然在各
# 自的脚本里（契约校验、audit.analyze、check_svg.check_file、perceptual.analyze、
# _beats.audit），这一层只做组合与汇报，不重算任何一条。新增 10 条用例单独成文件
# tests/test_gate.py（服务「验收组合层」这一个契约：表能自校验、校验器会响、
# resolve 二选一且未知 id 会喊、aggregate 计数与顺序稳定、CLI 三个问题真的能答、
# **hard 才拦**——契约坏退 1、只报告退 0、缺件退 2 并说清缺哪个）。判据都是产物
# 级：以 CLI 的退出码与 JSON 判词表为准，不是"函数被调用了"。
# 2044：本轮补的是**声明式推演图版式**（真源 scripts/_diagram.py 的五种图种
# 编译器与校验器、scripts/_layouts.py 注册表、scripts/html_renderer.py 的
# _assemble_diagram / _diagram_lines 自动补间），以及题头弹性行与注释初始态两处
# 缺陷修复。新增 23 条用例单独成文件 tests/test_diagram.py（服务「推演图」这
# 一个契约：图种形状/字数/id/cues 校验、layout 双向绑定、透传深清理、自动与
# 显式 cues 归一、SVG 渲染与 DOM id 唯一/转义、GSAP 补间目标存在与状态机不堆
# 重复轨——与槽位字段契约、场景块契约各是两回事，不并入已超 60 条的
# test_contracts.py）。判据都是产物级：坏输入以 validate_* 真抛 ValueError
# 且消息含定位为准、渲染以真实 generate_html 产物的 viewBox/字号/唯一 id/
# 转义文本与 GSAP 行字面模式为准、晚出现注释以 HTML style 与段首 tl.set 的
# opacity=0 为准、确定性以两次渲染逐字节相等为准。
# 2050：本轮新增「自由创作档脚手架 + B 路硬闸松绑」6 条用例。新能力只落在两处
# 真源（脚手架入口 scripts/free_project.py、既有 animate 契约层 _images_schema.py /
# 时间轴折算 _timeline.py），没有第二套生产逻辑；6 条全部并进既有契约文件
# tests/test_run_orchestration.py（71 → 77，远低于单文件 120）。判据均为产物级：
# 以 CLI 生成的 index.html 连续窗口覆盖/转义文本/音频暂存路径、防误覆盖文件内容、
# --html-project 真实交接时 TTS 与生成器零调用且门禁渲染各跑一次、animate_prepare
# 折叠后的有限 steps 与内联产物为准，不锁内部函数调用次数。既有 `repeat:-1` 与接续
# 用例已原地改写复用，不再另开文件。
# 2061：本轮新增「母带响度归一 + BGM 混音」与「无模板零件库」共 11 条用例。新能力
# 落在三处真源（音频后处理 scripts/_audio.py、零件运行时 scripts/_assets/ctv-parts.js
# 与目录入口 scripts/parts.py，参数透传走既有 pipeline.py / run.py），没有第二套生产逻辑；
# 5 条并进 tests/test_audio.py（9 → 14），1 条并进 tests/test_run_orchestration.py
# （77 → 78），5 条按独立契约放进新文件 tests/test_parts.py，均未破单文件 120。判据
# 均为产物级：loudnorm 两遍后的实测 LUFS 与 WAV 精确帧数、超出短 BGM 原时长的窗口
# 仍有能量证明循环生效、混音失败原母带逐字节不变、重拼后两次混音 RMS 不叠涨、Node
# 沙箱里 CTVParts 真导出与目录 id 集合相等、Chromium 任意跳帧再回跳与直达同一时刻的
# DOM 状态逐项相等。抬线前已合并相近断言（schema 正反例并进幂等用例、CLI list/show/
# 未知 id 合成一条）。
# 2064：本轮是推演图（scripts/_diagram.py）的版式语汇重做——没有新模块、没有
# 新契约字段，五种图种的编译器仍是同一处真源，新增 3 条用例全部并进既有
# tests/test_diagram.py（23 → 26）。判据都是产物级：坐标轴刻度由
# `_axis_ticks` 产出后必须落在整档步长上且柱状图产物里不再出现半档读数；
# 环流中心圆与每个节点规线（SVG 里 height=3 的 rect）的几何距离大于圆半径
# （旧版写死长短轴，四节点时中心圆正压在左右两个节点上）；横屏四层的矮带里
# 四条 sub 必须全部出现在产物文本中（旧分支"带高不足就不排说明"会整条吞掉）。
# 2067：本轮修两处组件页版面的**失明**并改一处排印真源——新增 3 条用例全部并进
# tests/test_contracts.py 的 ComponentLayouts（4 → 7），没有新模块、没有新契约
# 字段；断行与字号仍只在 scripts/_components.py 的 fit_title 一处决定，模板里
# 两枚已无人读的键（titleCharsPerLine / statementWidthChars）随这次删掉。判据都是
# 产物级：无图档下组件页句子流窗口的令牌与规则必须钉回模板窗口高（修前 blocks
# 文档示例整页一块都看不见）、标题断行落在标点上且行首不出闭标点且行宽×字号不
# 越栏宽、有 kicker 的页刊头不再印第二遍栏目名（正文里同一句话只剩一处）。
# 2068：再并进一条（开屏标题改为按行分组揭示：两行两条补间、间隔等于 lineStagger、
# 行内无 stagger 渗回，单行也带 .t-line 壳）——同在 ComponentLayouts，无新模块。
# 2077：本轮成片质量重构新增 9 条用例（2068 → 2077）：4 条并进既有
# tests/test_provider_registry.py（Edge 免 key 提供方注册与音色映射、合成失败契约、
# 自动选路优先级、main() 入口闸对 keyless 放行而 mimo 空 key 仍 exit 1）；5 条放进
# 新契约文件 tests/test_autoviz.py（服务「缺图槽位自动视觉中心」这一独立契约，
# 与字段校验契约 test_contracts.py 不是同一决策时刻，未破单文件 120）。
# 真源位置：scripts/_autoviz.py（四模式 DOM 与短语预算）、scripts/html_renderer.py
# （_auto_viz_lines 与缺图 Auto-Viz 接入、_diagram_lines 幽灵目标态）、
# scripts/_diagram.py（flow 宽卡与 GHOST_NODE_OP 幽灵初态）、scripts/_tts.py
# （EdgeTtsProvider）与 scripts/pipeline.py（resolve_tts_provider 与 main() 闸）。
# 判据全部产物级：build_auto_viz / generate_html 产物里的 data-av-mode、转义文本、
# DOM id、SVG opacity 属性与 GSAP 补间字面，时间线引用的 #av-* 目标在 DOM 中均存在，
# 显式 slot_no_image 与已有图不被接管，以及 main() 真实入口的 SystemExit/异常路径。
# 2108：本轮按第一性原理做 Evidence-First 改造，抬线 2078 → 2108（净增 30 条，
# 含先前 Auto-Viz 重写已涨的 6 条）。新真源只有一处新增模块 scripts/_story.py
# （+ CLI 入口 story.py，契约仍复用 _source_schema / _images_schema 同一份校验，
# 没有第二套生产逻辑），判据全部是产物级：
# - 新增契约文件 tests/test_story.py（11 条）：编译产物过 validate_segments_source
#   与 validate_images_json、超长对照/步骤绝不静默丢字（旁白含全文才回退槽位，否则
#   报错）、图片真复制进项目、--strict-facts 退 5 且磁盘零产物。单独成文件是因为
#   它服务「语义分镜编译」这一独立契约，与字段校验 test_contracts.py 不同决策时刻。
# - 既有文件内合并增量（未破单文件 120）：tests/test_autoviz.py 扩到 12 条
#   （否定前缀保留、假表盘/假频谱绝迹、真实 WAV 包络波形、字幕轨 captions 标记）；
#   tests/test_render_backend.py +4 条（probe_audio_integrity 对 ok/silent/no_audio/
#   unmeasured 四态，打不开的文件与超时绝不误判成 no_audio）；
#   tests/test_run_orchestration.py +3 条（非降级档音轨异常 exit 4 且落报告、显式
#   降级放行、unmeasured 只 warn）；tests/test_audit.py +4 条（--reference 数字回查
#   正反例、0.5↔50% 口径换算、CLI --strict 退 5）；tests/test_e2e_render.py +2 条
#   （真实 MP4 音轨 volumedetect 非静音、故意缺图槽位走默认 Auto-Viz）。E2E fixture
#   原地从静音 WAV 改为非静音调制音调，不新增渲染次数。
# - 新增 test_gen_clip.py（9 条）：情景演绎视频生成旁路 gen_clip.py 的独立契约
#   （Flash 参数与三种模式本地预检、防乱码字默认后缀、429 退避与 401 拦截、失败
#   不污染 images.json、已生成 mp4 幂等复用、批量严格串行与 fail-fast 保留成果、
#   路径越界拦截与 --dry-run/--resume-id）。判据落在真实 images.json 与 mp4 产物上。
# - test_gen_warnings.py +1 条：loop=True 时不再误报 short/long（实测成片循环生效），empty 仍拦。
# 2126：本轮补的是**中文数字读数**这一条横切面——新增真源 scripts/_zhnum.py
# （中文/阿拉伯读数统一扫描：量纲、百分/成、倍率、近似标记），三处消费者接入同一份
# 口径：scripts/_autoviz.py 的 _find_stat、scripts/audit.py 的证据计数与
# --reference 事实回查；同一轮还有两处门禁假阳性修复（_autoviz 卡片根带官方
# 重叠豁免标记以消跨页擦除的 content_overlap；perceptual 把推演图/画布 beats
# 段落内的大跳变排出声画不同步读数）。新增 8 条用例：新契约文件
# tests/test_zhnum.py（5 条：两种写法折算同标量、倍率显示拆分、成语/省略不命中、
# 近似标记、证据计数），tests/test_autoviz.py +1（中文读数落 stat、近似不上墙、
# 卡片根带豁免标记），tests/test_audit.py +1（中文证据计数与跨写法回查正反例），
# tests/test_perceptual.py +1（页内节拍不误报，对照普通槽位段仍报）。判据全部
# 产物级：读数取 find_quantities 返回的 value/digits/suffix，Auto-Viz 取
# build_auto_viz 的 mode 与 DOM，audit 取 analyze() 判词，perceptual 取
# analyze() 判词集合。
# 2129：本轮只动一处真源 scripts/_template.py 的模板拷贝：`load_template()` 原先
# 每次 `copy.deepcopy` 整份 875 节点 JSON 模板（实测 0.16ms/次），而生成一次 HTML
# 会连带 `get_canvas` / `get_image_box` / `seg_card_pad_x` 调它 6 次，占掉
# generate_html 一半时间（实测 2.27ms → 1.16ms）。改为按覆写层缓存解析结果
# （`_resolved` / `readonly_template()`，覆写键变化即换缓存）＋ JSON 结构递归
# 快速拷贝（0.06ms），三个几何 getter 改读只读共享视图。新增 3 条用例全部并进
# 既有契约文件 tests/test_template_override.py（13 → 16）：副本隔离（改返回值
# 不污染缓存与几何 getter）、共享视图复用且随覆写层进出切换、三个标量 getter
# 读到的值跟着覆写变。判据是产物级：对象身份与几何数值以 `load_template()`
# 与 getter 的真实输出为准。
TOTAL_MAX_CASES = 2129

# 单文件上限。现存量最大的是 animate_timeline.py（110 条），它管着净化 + schema
# + 渲染 + 生成期门禁四件事；再往上就是"什么都往里塞"。120 条给一次正常增量。
FILE_MAX_CASES = 120

# 不许用轮次编号命名测试文件（`test_occam_review_3.py`）：文件名要对着一个契约
# （`motion` / `animate-schema` / `render-backend`），不是给一次改动收账。
ROUND_NAME = re.compile(r"^test_\w*_?\d+\.py$")

# 缺陷锁的措辞。命中即算"这条测试在替某个曾经坏过的行为站岗"。
DEFECT_MARK = re.compile(r"修复前|此前|曾经|回归|会红|不回来|又回来了|已删掉|不再")


def cases_in(path):
    with open(path, encoding="utf-8") as f:
        return len(re.findall(r"^\s+def test_\w+\(", f.read(), re.M))


def collect():
    rows = []
    for path in sorted(glob.glob(os.path.join(TESTS, "test_*.py"))):
        rows.append((cases_in(path), os.path.basename(path), path))
    return rows


def defect_locks(path):
    """docstring 里带「修复前」那类字样 —— 这些用例的存在理由是历史，不是契约。"""
    with open(path, encoding="utf-8") as f:
        src = f.read()
    n = 0
    for m in re.finditer(r"def (test_\w+)\(self\):\s*(?:\"\"\"(.*?)\"\"\")?", src, re.S):
        if DEFECT_MARK.search(m.group(2) or ""):
            n += 1
    return n


def duplicate_cases(path):
    """返回 [(文件, 类, 方法, 首次行, 重复行)]：同一个类里同名 `test_*` 方法。

    按类分组，只看类体里直接定义的方法：不同类里都叫 `test_x` 是正常写法，
    模块级辅助函数也不参与。用 ast 而不是正文正则——正则会把字符串素材里的
    `def test_` 也数进去，那恰好重演了"文本里有、进程里没跑"的错觉。
    """
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=path)
    name = os.path.basename(path)
    found = []
    for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
        first = {}
        for item in cls.body:
            if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not item.name.startswith("test_"):
                continue
            if item.name in first:
                found.append((name, cls.name, item.name,
                              first[item.name], item.lineno))
            else:
                first[item.name] = item.lineno
    return found


def main():
    rows = collect()
    total = sum(r[0] for r in rows)
    bad = []

    if total > TOTAL_MAX_CASES:
        bad.append(f"用例总数 {total} 超过 {TOTAL_MAX_CASES} —— 先合并再加，"
                   "或明确抬线（并在这个文件里写清为什么）")

    for n, name, _ in rows:
        if n > FILE_MAX_CASES:
            bad.append(f"{name} {n} 条，超过单文件 {FILE_MAX_CASES} —— "
                       "按契约拆文件，别让它服务第二个决策时刻")

    for _, name, path in rows:
        if ROUND_NAME.match(name):
            bad.append(f"{name} 以轮次编号命名 —— 一个测试文件应该对着一个契约"
                       "（`motion` / `animate-schema` / `render-backend`），"
                       "不是收某一轮 review 的账")

    for _, name, path in rows:
        for _, cls, meth, first, again in duplicate_cases(path):
            bad.append(f"{name} 的 {cls}.{meth} 在第 {first} / {again} 行重复定义 —— "
                       "unittest 只收集后一个，前一个永远不跑（复制粘贴会静默抹掉一条契约锁）")

    locks = sum(defect_locks(p) for _, _, p in rows)
    for msg in bad:
        print(f"[test-budget] {msg}")
    print(f"\n用例 {total} / {TOTAL_MAX_CASES} · 文件 {len(rows)} 个 · "
          f"缺陷锁 {locks} 条（{locks * 100 // max(total, 1)}%）")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
