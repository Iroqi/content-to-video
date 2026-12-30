#!/usr/bin/env python3
"""路由表：按「此刻要回答的问题」索引到文档里的某一节，不是按文件索引。

`references/` 按能力分文件（一个档一份文档），读它得先知道「我要的是哪个档」。
但模型卡住的时候手里只有症状：「换页没东西」「这一页太空」「动画半天不动」
「字读不完」——先有症状、再找文件，才是判断时刻的访问顺序。这份注册表就是
症状 → 文档 → 锚点 的那张图，`scripts/lookup.py` 是它的 CLI。

每一档十来个字段，但真正的信息只有三条：

  keywords   症状词（口语，不是字段名）。查询时做「包含 + 字命中率」打分：
             用户问「画面空」不等于要逐字抄「画面空」，所以词可以短、可以多。
  doc        文档相对路径（references/xxx.md）。
  heading    文档里的标题文本（只写全名，不写 # 号）。`check_docs` 会确认它
             们真的存在——这是唯一防漂靠机器的地方。

`cost_bytes` 是「读这一节要花多少上下文」的粗量（到下一个同级标题为止的字符
数）：查结果时带出来，强模型据此决定要不要读全文、要不要只读这一节。

这张表与 `SKILL.md` 的「这份文档怎么用」表是**两份东西**：那一张是给第一次
读文档的人看的路线，这一份是给「已经卡住了」的人查的索引。两者都指向
`references/` 的同一批锚点。
"""

# 字段集封闭。多写一个键 = 拼错；`validate_routes` 会当场点名。
ROUTES_KEYS = (
    "id", "keywords", "doc", "heading", "stage", "when", "level",
)

# 每条路由的「该读到多深」：
#   tldr  一句话答案就够（多数情况）
#   read  要读那一节（默认）
#   full  要读整份文档（判据/红线类，跳读会漏）
LEVELS = ("tldr", "read", "full")

# 每条路由的 id 全局唯一（`lookup.py --list` 可直接按 id 查）。
ROUTES = [
    # ── 第 1 步：写稿 ──────────────────────────────────────────────
    {
        "id": "write.fields",
        "keywords": ("字段怎么写", "字段规范", "segments_source", "写稿字段",
                     "字段名", "哪些字段必填", "title", "text"),
        "doc": "references/writing.md",
        "heading": "字段规范",
        "stage": 1,
        "when": "写 segments_source.json，不确定哪个键叫什么、要不要写",
        "level": "read",
    },
    {
        "id": "write.outline",
        "keywords": ("要不要整页画布", "layout 选哪个", "版式选哪个",
                     "canvas 还是槽位", "这一页演不演", "先定编排"),
        "doc": "references/writing.md",
        "heading": "先定编排：哪些段值得交给 canvas",
        "stage": 1,
        "when": "写完稿，在「这一页用不用整页画布、要不要演」上犹豫",
        "level": "read",
    },
    {
        "id": "write.length",
        "keywords": ("句子太长", "字幕太长", "字幕读不完", "一句多长", "字数超了",
                     "标题被裁", "标题两行", "超长", "裁剪"),
        "doc": "references/writing.md",
        "heading": "一句多长：短句配长片 = 字幕读不完",
        "stage": 1,
        "when": "标题被裁、句子太长、字数预算对不对",
        "level": "read",
    },
    {
        "id": "write.genres",
        "keywords": ("体裁", "这种稿子怎么写", "周报", "书评", "播客",
                     "会议纪要", "宣传片", "内容类型"),
        "doc": "references/writing.md",
        "heading": "内容类型举例",
        "stage": 1,
        "when": "拿到一份新体裁的材料，不知道该怎么拆段",
        "level": "read",
    },
    {
        "id": "write.viral",
        "keywords": ("不抓人", "留存", "钩子", "前三秒", "完播",
                     "爆款", "开头没劲", "观众划走"),
        "doc": "references/viral.md",
        "heading": "一、钩子：把最反常识的那一句放最前面",
        "stage": 1,
        "when": "稿子跑得通但不好看，想提高完播",
        "level": "read",
    },
    {
        "id": "write.audit",
        "keywords": ("体检", "audit.py", "爆款体检", "留存审计", "证据"),
        "doc": "references/viral.md",
        "heading": "爆款体检：`scripts/audit.py`",
        "stage": 1,
        "when": "写完稿想知道留存风险在哪",
        "level": "tldr",
    },
    {
        "id": "write.blocks",
        "keywords": ("一页几块", "场景块", "blocks 版式", "积木", "拼块"),
        "doc": "references/blocks.md",
        "heading": "块型与上限",
        "stage": 1,
        "when": "要用 layout:\"blocks\" 拆一页",
        "level": "read",
    },
    {
        "id": "write.diagram",
        "keywords": ("推演图", "流程图", "机制流程", "环流", "分层图",
                     "数据对比图", "公式拆解", "对照矩阵", "diagram"),
        "doc": "references/diagram.md",
        "heading": "五种 kind 的写法与上限",
        "stage": 1,
        "when": "科普段要画流程/分层/数据图/公式/对照矩阵，不想手写 SVG 坐标",
        "level": "read",
    },
    {
        "id": "diagram.cues",
        "keywords": ("推演图节奏", "第几句亮哪个", "cues", "diagram.cues",
                     "节点什么时候出现", "聚光"),
        "doc": "references/diagram.md",
        "heading": "节奏：`cues` 与 `beats` 怎么选",
        "stage": 1,
        "when": "diagram 页要指定第几句旁白亮哪个元素或加注释条",
        "level": "read",
    },
    {
        "id": "write.science",
        "keywords": ("科普片", "讲原理", "概念怎么讲", "六步推演",
                     "术语", "边界条件", "反直觉结论"),
        "doc": "references/science.md",
        "heading": "一、结构：一个概念六步走",
        "stage": 1,
        "when": "做科普/知识讲解片",
        "level": "read",
    },
    {
        "id": "write.formats",
        "keywords": ("体裁边界", "能力上限", "三维", "数学", "代码讲解",
                     "数据动画", "网页导览", "做不做得到"),
        "doc": "references/formats.md",
        "heading": "一、八类逐项评估",
        "stage": 1,
        "when": "先判断这个体裁做不做得出来、上限在哪",
        "level": "read",
    },

    # ── 第 2 步：配音 ──────────────────────────────────────────────
    {
        "id": "audio.post",
        "keywords": ("响度", "音量小", "声音忽大忽小", "loudnorm", "BGM", "背景音乐",
                     "配乐", "bgm", "bgm-volume", "混音", "--no-loudnorm"),
        "doc": "references/tts_pipeline.md",
        "heading": "母带后处理：响度归一与 BGM",
        "stage": 2,
        "when": "配音音量偏小/不统一，或想给成片垫背景音乐、调 BGM 音量",
        "level": "read",
    },
    {
        "id": "tts.params",
        "keywords": ("音色", "voices", "语速", "pipeline 参数", "怎么配音",
                     "TTS 参数", "--voice", "配音", "有配音吗"),
        "doc": "references/tts_pipeline.md",
        "heading": "pipeline.py 参数",
        "stage": 2,
        "when": "要换音色、调语速、改配音参数",
        "level": "read",
    },
    {
        "id": "tts.degraded",
        "keywords": ("没 key", "降级", "no-tts", "静音", "on-fail",
                     "degraded", "补录"),
        "doc": "references/tts_pipeline.md",
        "heading": "降级与补录",
        "stage": 2,
        "when": "没有 key、某句合成失败、要补录",
        "level": "read",
    },
    {
        "id": "tts.manifest",
        "keywords": ("timing_manifest", "时间轴字段", "onset", "voiced",
                     "manifest 字段", "句序", "时间轴"),
        "doc": "references/tts_pipeline.md",
        "heading": "manifest 的 segments 字段",
        "stage": 2,
        "when": "要读 timing_manifest.json 的字段含义",
        "level": "read",
    },

    # ── 第 3 步：配图 ──────────────────────────────────────────────
    {
        "id": "img.name",
        "keywords": ("说不出名字的画面", "想要哪种画面", "配图怎么选",
                     "不知道要什么图", "意象", "画风"),
        "doc": "references/imagery.md",
        "heading": "先答这一问：说不出名字的画面",
        "stage": 3,
        "when": "不知道这一页配什么图、用什么形式",
        "level": "read",
    },
    {
        "id": "img.contract",
        "keywords": ("images.json", "配图契约", "槽位字段", "images 字段",
                     "配图怎么接", "唯一入口"),
        "doc": "references/imagery.md",
        "heading": "4. images.json 是唯一统一入口",
        "stage": 3,
        "when": "要往 images.json 里写条目",
        "level": "read",
    },
    {
        "id": "img.gen",
        "keywords": ("生图", "ImageGen", "prompt", "画不出来",
                     "生图崩字", "图里出现文字", "水印"),
        "doc": "references/imagery.md",
        "heading": "生图规格与 prompt",
        "stage": 3,
        "when": "要写生图 prompt、处理水印与文字乱码",
        "level": "read",
    },
    {
        "id": "img.noimg",
        "keywords": ("没图", "无图", "缺图", "没有生图能力", "降级无图"),
        "doc": "references/imagery.md",
        "heading": "5. 没有生图能力时：走无图降级档",
        "stage": 3,
        "when": "没有生图能力、或想先出无图预览",
        "level": "tldr",
    },
    {
        "id": "img.svg.geom",
        "keywords": ("SVG 尺寸", "画布几何", "根节点尺寸", "viewBox",
                     "svg 多宽", "画幅尺寸"),
        "doc": "references/canvas.md",
        "heading": "画布几何：根节点尺寸按版式分两种",
        "stage": 3,
        "when": "手绘 SVG 的根节点尺寸该写多少",
        "level": "read",
    },
    {
        "id": "img.svg.contrast",
        "keywords": ("对比度", "颜色看不清", "字太灰", "对比度不够",
                     "WCAG", "定色"),
        "doc": "references/canvas.md",
        "heading": "图内文字的对比度：定色在前，自查在后",
        "stage": 3,
        "when": "SVG 里的字看不清、要定色",
        "level": "read",
    },
    {
        "id": "img.canvas.density",
        "keywords": ("画面太满", "这一页太空", "密度", "层次", "暂停一帧",
                     "整页画布要画多少"),
        "doc": "references/canvas.md",
        "heading": "整页画布的密度与层次：这一页经得起暂停吗",
        "stage": 3,
        "when": "整页画布看着空/糊/没有层次",
        "level": "read",
    },
    {
        "id": "img.data",
        "keywords": ("数据图", "坐标轴", "刻度", "柱高", "标尺", "图表对不对"),
        "doc": "references/canvas.md",
        "heading": "数据图的几何自查",
        "stage": 3,
        "when": "要画带坐标轴/刻度的图",
        "level": "read",
    },
    {
        "id": "ext.contract",
        "keywords": ("扩展包", "extension", "画风滤镜", "转码素材", "style-filter"),
        "doc": "references/extensions.md",
        "heading": "一、这一层解决什么",
        "stage": 3,
        "when": "要用扩展包里加画风/素材",
        "level": "read",
    },
    {
        "id": "ext.add",
        "keywords": ("加一种扩展", "自己写扩展", "新扩展包", "compile.py", "manifest 扩展"),
        "doc": "references/extensions.md",
        "heading": "二、契约：一个目录，三样东西",
        "stage": 3,
        "when": "要新写一个扩展包",
        "level": "read",
    },

    # ── 第 3b 步：动效 ──────────────────────────────────────────────
    {
        "id": "anim.when",
        "keywords": ("该不该动", "要不要动画", "这页要不要演", "要不要动"),
        "doc": "references/motion.md",
        "heading": "一、该不该动",
        "stage": 3,
        "when": "决定这一页要不要写 animate",
        "level": "read",
    },
    {
        "id": "anim.board",
        "keywords": ("台词板", "beats", "一拍", "先写台词板"),
        "doc": "references/motion.md",
        "heading": "先写台词板，再写补间",
        "stage": 3,
        "when": "要在写稿时定「演什么」（beats）",
        "level": "read",
    },
    {
        "id": "anim.draft",
        "keywords": ("animate 怎么写", "steps", "补间", "动手写这一步"),
        "doc": "references/motion.md",
        "heading": "二、怎么写这一拍",
        "stage": 3,
        "when": "要把那句旁白翻成 animate.steps",
        "level": "read",
    },
    {
        "id": "anim.contract",
        "keywords": ("animate 字段", "steps 字段", "拍级键", "animate 契约"),
        "doc": "references/motion.md",
        "heading": "拍级键",
        "stage": 3,
        "when": "要查 animate.steps 里某个键叫什么",
        "level": "read",
    },
    {
        "id": "anim.stagger",
        "keywords": ("逐个出场", "错峰", "stagger", "一组元素先后放"),
        "doc": "references/stagger.md",
        "heading": "一、写窗口，不写每项步长",
        "stage": 3,
        "when": "一组元素要逐个出场",
        "level": "read",
    },
    {
        "id": "anim.decode",
        "keywords": ("逐行解码", "type.decode", "从未定到落定", "逐格锁定",
                     "数字锁定"),
        "doc": "references/decode.md",
        "heading": "三、三条红线",
        "stage": 3,
        "when": "做「从未定到落定」的解码式揭示",
        "level": "read",
    },
    {
        "id": "anim.spring",
        "keywords": ("弹簧", "spring", "阻尼", "受控弹簧", "回弹"),
        "doc": "references/spring.md",
        "heading": "四、什么时候不要用",
        "stage": 3,
        "when": "要不要用受控弹簧、怎么调阻尼比",
        "level": "tldr",
    },
    {
        "id": "anim.hold",
        "keywords": ("静帧", "画面不动", "hold", "慢推", "落位之后"),
        "doc": "references/hold.md",
        "heading": "三、窗口几何：先静、后慢推、末帧留白",
        "stage": 3,
        "when": "落位之后画面整段不动、或要写 hold 慢推",
        "level": "read",
    },
    {
        "id": "anim.field",
        "keywords": ("六种演法", "原语", "用什么档", "动效选型"),
        "doc": "references/motion.md",
        "heading": "六种够用的演法",
        "stage": 3,
        "when": "不知道这件事该用哪个动效原语",
        "level": "read",
    },
    {
        "id": "anim.checks",
        "keywords": ("生成期会拦什么", "体检", "animate 报错", "写完之后"),
        "doc": "references/motion.md",
        "heading": "体检：哪些错会当场拦住",
        "stage": 3,
        "when": "animate 写完报错、要查会被拦的那些",
        "level": "tldr",
    },

    # ── 第 4 步：出片与验收 ──────────────────────────────────────────
    {
        "id": "out.preview",
        "keywords": ("预览", "看版式", "index.html", "浏览器看", "预览页"),
        "doc": "references/rendering.md",
        "heading": "HTML 预览与渲染",
        "stage": 4,
        "when": "要出 HTML 看一遍",
        "level": "read",
    },
    {
        "id": "out.render",
        "keywords": ("渲染", "出 MP4", "正式渲染", "render", "出片", "视频"),
        "doc": "references/rendering.md",
        "heading": "3. 正式渲染",
        "stage": 4,
        "when": "要把 HTML 渲染成 MP4",
        "level": "read",
    },
    {
        "id": "out.ownhtml",
        "keywords": ("自带项目", "html-project", "自己写 HTML", "不生成 HTML 直接渲染"),
        "doc": "references/rendering.md",
        "heading": "3'. 自带项目：不生成 HTML，直接渲染",
        "stage": 4,
        "when": "自己有一份 Hyperframes 项目，想跳过生成直接渲染",
        "level": "read",
    },
    {
        "id": "out.parts",
        "keywords": ("零件", "拼装", "去模板", "不要模板", "同质化", "审美疲劳",
                     "数字滚动", "打字机", "描边", "字幕逐字", "parts.py", "自由拼装"),
        "doc": "references/parts.md",
        "heading": "无模板零件拼装：按内容选零件，不选版式",
        "stage": 4,
        "when": "不想套固定版式导致每条片子同质化，想按内容挑零件自由拼装画面",
        "level": "read",
    },
    {
        "id": "out.free",
        "keywords": ("自由创作档", "自由写动画", "自己写动画", "自定义 HTML",
                     "WebGL", "Canvas", "canvas 动画", "不受版式限制", "free_project"),
        "doc": "references/rendering.md",
        "heading": "自由创作档：只借时间轴与渲染器，画面全由你写",
        "stage": 4,
        "when": "不想套固定版式或 animate 槽位契约，要直接写自定义 HTML/Canvas/WebGL/GSAP",
        "level": "read",
    },
    {
        "id": "out.perf",
        "keywords": ("渲染太慢", "渲染慢", "性能", "参数调优", "渲染超时", "渲染卡住"),
        "doc": "references/rendering.md",
        "heading": "渲染性能：什么时候该动这几个参数",
        "stage": 4,
        "when": "渲染慢、超时、要调并发/清晰度参数",
        "level": "tldr",
    },
    {
        "id": "out.gate",
        "keywords": ("官方门禁", "hyperframes check", "官方校验", "门禁报错"),
        "doc": "references/rendering.md",
        "heading": "官方校验命令",
        "stage": 4,
        "when": "hyperframes check 报 warning/error",
        "level": "read",
    },
    {
        "id": "look.theme",
        "keywords": ("主题", "配色", "dark", "paper", "ember", "换色"),
        "doc": "references/look.md",
        "heading": "主题",
        "stage": 4,
        "when": "要换全片配色、改主题",
        "level": "read",
    },
    {
        "id": "look.layout",
        "keywords": ("版式", "组件卡", "hero", "statement", "points", "blocks",
                     "几块版式"),
        "doc": "references/look.md",
        "heading": "组件化版式：hero / statement / points / blocks",
        "stage": 4,
        "when": "要看版式长什么样、选哪一种",
        "level": "read",
    },
    {
        "id": "look.agenda",
        "keywords": ("agenda 卡", "列表卡", "agenda 行数少", "议程"),
        "doc": "references/look.md",
        "heading": "agenda 卡的行数：少于 3 行撑不住这一版式",
        "stage": 4,
        "when": "agenda 版式被警告/看着散",
        "level": "tldr",
    },
    {
        "id": "look.subtitle",
        "keywords": ("字幕", "焦点", "换句", "读字", "字幕不跟"),
        "doc": "references/look.md",
        "heading": "字幕：焦点、换句、时钟",
        "stage": 4,
        "when": "字幕焦点不对、换句时机不对",
        "level": "read",
    },
    {
        "id": "look.deliver",
        "keywords": ("交付", "验收", "四道", "能不能交付", "交付前"),
        "doc": "references/look.md",
        "heading": "交付前四道：文件能不能出、演完没有、屏幕上有没有东西、对不对得上旁白",
        "stage": 4,
        "when": "交付前对一遍四道验收",
        "level": "full",
    },
    {
        "id": "look.gate",
        "keywords": ("gate", "一次跑完", "统一判词", "profile", "判词表", "过没过"),
        "doc": "references/capabilities.md",
        "heading": "怎么查",
        "stage": 4,
        "when": "一次跑一组判据、拿统一判词表（gate.py --profile）",
        "level": "tldr",
    },

    # ── 症状（troubleshooting）──────────────────────────────────────
    {
        "id": "fix.worst",
        "keywords": ("翻车", "成功率最低", "最容易做坏", "三种"),
        "doc": "references/troubleshooting.md",
        "heading": "三种成功率最低的画面",
        "stage": 4,
        "when": "先看看别人怎么翻的车，避开",
        "level": "tldr",
    },
    {
        "id": "fix.anim",
        "keywords": ("画面不动", "动画不生效", "animate 没反应", "动画报错",
                     "换了版式动画坏"),
        "doc": "references/troubleshooting.md",
        "heading": "动画",
        "stage": 4,
        "when": "动画没动/没反应/报错",
        "level": "read",
    },
    {
        "id": "fix.subtitle",
        "keywords": ("字幕错", "字幕不显示", "字幕乱跳", "字幕重影"),
        "doc": "references/troubleshooting.md",
        "heading": "字幕",
        "stage": 4,
        "when": "字幕不对",
        "level": "read",
    },
    {
        "id": "fix.svg",
        "keywords": ("画面空", "图不见了", "SVG 没显示", "配图不显示", "图被裁"),
        "doc": "references/troubleshooting.md",
        "heading": "画面（SVG 与配图）",
        "stage": 4,
        "when": "图/画面不见了、被裁、糊",
        "level": "read",
    },
    {
        "id": "fix.gate",
        "keywords": ("门禁", "官方报错", "check 报错", "校验失败", "error 怎么修"),
        "doc": "references/troubleshooting.md",
        "heading": "官方门禁",
        "stage": 4,
        "when": "官方门禁有 error 不知道怎么改",
        "level": "read",
    },
    {
        "id": "fix.perceive",
        "keywords": ("观感门禁", "perceptual", "空页", "死帧", "换页没东西",
                     "屏幕有没有东西", "取帧"),
        "doc": "references/perceptual.md",
        "heading": "五条判据",
        "stage": 4,
        "when": "要跑观感门禁、或判词看不懂",
        "level": "read",
    },
    {
        "id": "fix.capabilities",
        "keywords": ("有哪些能力", "能做什么", "命令怎么拼", "capability",
                     "跳过哪一步", "哪些能跳过"),
        "doc": "references/capabilities.md",
        "heading": "能力目录",
        "stage": 4,
        "when": "不知道这一步有什么工具、或想知道能不能跳过",
        "level": "read",
    },
]


def validate_routes(routes=None):
    """逐条检查路由表；返回问题列表（空 = 过）。

    验的是「能机器验的」：键集、必需字段、doc 存在、heading 真在文档里。
    `keywords` 只验非空且是字符串——它们是给人看的词，不是契约。
    """
    if routes is None:
        routes = ROUTES
    problems = []
    seen = set()
    for i, r in enumerate(routes):
        where = "第 %d 条(%s)" % (i + 1, r.get("id", "?"))
        if not isinstance(r, dict):
            problems.append("%s 不是 dict" % where)
            continue
        missing = [k for k in ROUTES_KEYS if k not in r]
        extra = [k for k in r if k not in ROUTES_KEYS]
        if missing:
            problems.append("%s 缺字段 %s" % (where, "、".join(missing)))
        if extra:
            problems.append("%s 多出字段 %s" % (where, "、".join(extra)))
        rid = r.get("id")
        if not rid or rid in seen:
            problems.append("%s 的 id 缺失或重复" % where)
        seen.add(rid)
        if r.get("stage") not in (1, 2, 3, 4):
            problems.append("%s 的 stage 不是 1..4" % where)
        if r.get("level") not in LEVELS:
            problems.append("%s 的 level 不是 %s" % (where, " / ".join(LEVELS)))
        kw = r.get("keywords")
        if not isinstance(kw, (list, tuple)) or not kw:
            problems.append("%s 的 keywords 为空" % where)
        elif any(not isinstance(k, str) or not k.strip() for k in kw):
            problems.append("%s 的 keywords 里有空串" % where)
        doc = r.get("doc")
        if not isinstance(doc, str) or not doc.startswith("references/"):
            problems.append("%s 的 doc 不在 references/ 下" % where)
        # heading 真在文档里吗——这是唯一的防漂机器检查
        if isinstance(doc, str):
            import os
            root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            path = os.path.join(root, doc)
            if not os.path.isfile(path):
                problems.append("%s 的 doc 不存在：%s" % (where, doc))
            else:
                try:
                    with open(path, encoding="utf-8") as f:
                        text = f.read()
                except OSError:
                    text = ""
                hs = [l.lstrip("# ").strip()
                      for l in text.splitlines() if l.startswith("#")]
                if not any(str(r.get("heading", "")) in h for h in hs):
                    problems.append("%s 的 heading 在 %s 里找不到：%s"
                                    % (where, doc, r.get("heading")))
    return problems


def route_ids():
    return [r["id"] for r in ROUTES]
