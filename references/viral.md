# 第 1 步 · 爆款结构：钩子、留存、收束

前四步保证"能看、演完、没坏"。这一份回答另一个问题：**观众为什么看完、为什么转发**。

第一性原理：观众从来不是"来看视频的"，而是**随时准备划走**的。留人只发生在三个瞬间：

1. **前 3 秒**——他判断"这跟我有关吗 / 接下来会怎样"。没有答案就划走，画面再精致也没用。
2. **中间每一小段**——他判断"还在给我新东西吗"。信息密度一掉、画面一停，就划走。
3. **结尾**——他判断"我带走什么 / 为什么要关注"。没有落点，就没有记住、转发和关注。

爆款是这三个因子的乘积：**钩子（给理由）× 节奏（留得住）× 兑现（值得转）**。版式、动效、主题是放大器，不是乘数本身——先有内容结构，再谈观感。

这一份不新增任何写稿字段：所有爆款要素都能用 `references/writing.md` 已有字段表达；`scripts/audit.py` 把下面每条拆成可量的判词（只报不拦）。

## 一、钩子：把最反常识的那一句放最前面

观众只给一次机会。**首句就是钩子**，不要用问候、自我介绍、"今天我们来聊聊…"开场——那是把最贵的三秒花在了观众不关心的信息上。

- **首句要在 3 秒钩子窗口内念完**：实测上限按 `HOOK_MAX_SECONDS`（首句超过 4 秒判 `hook_long`，含 1 秒余量）。默认 1.5 倍语速下约 20 字出头；开屏默认 1.2 倍更慢，字要更少。超了就砍铺垫，把结论、问题或反差提到第一句。
- **开头两句话里要有一个信号**：问题（`？`）、悬念、反差、反常识（"原来/其实/竟然/不是…而是/错了/误区"）。一个都没有判 `hook_weak`——只提示，不拦。
- **封面就是钩子**：
  - 有 `opening` 时默认走 hero 组件版式（开屏钩子封面：巨型标题 + 章节横排 + 强调线，第 0 帧就有半张脸），标题用 `opening_title`，缺省回退顶层 `title`；
  - **没有 `opening` 且首段是整页画布**时，第 0 帧没有标题层、只有画面和页底字幕——分享封面会很弱，判 `cover_no_title`。补一个 `opening`，或者首段别用整页画布。
  - **标题 ≤ 22 字**（`title` / `opening_title`）：超出竖屏会折行或降字号，判 `title_long`。
- **开屏别拖**：`opening` 超过 12 秒还没进正文判 `opening_long`——钩子讲完就切。

钩子四种常用句式（挑一种，不要每期复读同一种）：

| 句式 | 例 | 适合 |
|---|---|---|
| 反常识断言 | "冰不是越冷越滑。" | 科普 / 破除误区 |
| 直接提问 | "为什么大多数人都答错过这个问题？" | 好奇心缺口 |
| 数字反差 | "同一块芯片，成本差了三倍。" | 财报 / 数据解读 |
| 场景代入 | "下次踩在冰上，别感谢压力。" | 故事 / 生活类 |

## 二、留存：每 15 秒给一次「认知更新」

留不住人的根本原因只有一个：**这一段没有新东西**。不是动效不够，是信息没有推进。

- **一段一个信息点**：一条片子 5–7 个内容段，每段只讲一件事。内容段数上限由 agenda 行数决定（7 行，留 `cta` 要 ≤6 段），写稿阶段就有 `[warn]`。
- **每 15 秒画面要变一次**：内容段超过 15 秒且没有 `beats` 判 `long_segment_no_beats`。配图入场演完画面就静了，旁白却还在推进——在写稿时把"第几句旁白时画面变成什么"写进 `beats`（见 `references/motion.md`「先写台词板，再写补间」），落成 `animate`。判据是"旁白还在讲同一件事吗"：同一件事留在同一页接着演。
- **版式换挡是免费的节奏信号**：3 段以上全是默认槽位版式判 `low_visual_variety`。章首/转折段用 `layout:"canvas"`（整页画布），结论段可以 `statement`（一页一句），并列要点用 `points`，一页混搭数字与对照用 `blocks`——观众对"换了一页的样子"最敏感，这是最便宜的 pattern interrupt。整页画布下限仍按 `references/writing.md`「先定编排：哪些段值得交给 canvas」的写稿门禁。
- **句子 15–25 字最稳**：超长句判 `long_sentence`（>45 字），字幕会折行、念着喘；短于 5 字会被分句器并进相邻句。一句只放一个事实。
- **时长**：预计成片超过 180 秒判 `long_video`。先问"哪一段可以被砍掉"，别用加速解决结构问题。

## 三、好奇心缺口与兑现：开了口子就要收

点击靠缺口，转发靠兑现。观众留下来是因为"想知道答案"，走掉是因为"问了半天没回答"。

- **开头抛出的问题，收尾必须回扣**：`closing` 写一句回扣开头的话（"所以下次踩在冰上，别感谢压力"），不要引入新概念。
- **`beats` 与旁白同拍**：写稿时承诺"画面会跟着变"，成片里就真的要在那一句变。台词板 `beats` 只有意图、没有 `animate` 会被 `run.py` 点名"画面不会动"，判词与验收见 `references/science.md`「二、`beats` 是骨架，不是装饰」。
- **每段写 `takeaway`**：观众带走的那一句。结尾 hero 带走清单展示的是 `takeaway`；缺省会退回段落标题，判 `missing_takeaway`。
- 科普/知识片按 `references/science.md`「一、结构：一个概念六步走」走：钩子错答 → 建模 → 分步推演 → 排除错答 → 边界 → 收束。六步正好用满 ≤6 段 + `cta`。

## 四、具体与可信：形容词换数字

抽象形容词记不住也不可信，具体的数字、比例、时间与对照才可复述、可转发。

- **全篇至少有一个具体锚点**（数字 / 比例 / 时间 / 量级）：一个都没有判 `no_concrete_facts`。把"提升很多"换成"从三成升到四成"，并给出处。
- **每个数字带单位与参照**：口播里说"薄到几纳米"不够，给一个观众能抓住的参照；数据图带刻度与量程（见 `references/science.md`「五、事实与术语：最容易漏的三条」）。
- **术语首次出现给一句定义**，全片同一个叫法；同概念跨页用同一 `accent`（语义色），别让默认色温弧替你换色。

## 五、收束：带走一句 + 一个动作

- **片尾最后一句停留 ≥2 秒**：短于 2 秒判 `ending_rushed`——观众还没读完就黑屏。把收尾句写长一点，或把 `closing_speed` 调到 `1.0`。
- **`cta` 写一条**（行动号召或下期预告二选一）：没有判 `no_cta`。关注、评论、下一集——涨粉与追更都靠这一句。
- **`closing` 按体裁取舍**：章节型/科普片写 `closing`，叙述型可以不写（判 `no_closing` 只是提示，见 `references/formats.md`「结构页按体裁路由」）。

## 爆款体检：`scripts/audit.py`

把上面五节里**能客观量出来的部分**做成一个只报不拦的体检工具；`run.py` 每次跑完 TTS 也会自动跑一遍，判词写进 `production_report.json` 的 `viral` 字段。

```bash
python scripts/audit.py --source segments_source.json
python scripts/audit.py --source segments_source.json --manifest audio_output/timing_manifest.json --json
python scripts/audit.py --source segments_source.json --strict   # 有 warn 级判词时退出码 5
```

时长优先取 `timing_manifest.json`（与成片同一份时间轴）；没有 manifest 时按 `_timeline` 同款字数/语速启发式估算。manifest 与当前稿件句数对不上会回退估算并给 `manifest_stale`。退出码：0 跑完（有 hint/warn 仍 0）；2 稿件或参数错误；`--strict` 下有 warn 时 5。

| 判词 | 级别 | 阈值 | 改法 |
| --- | --- | --- | --- |
| `hook_long` | warn | 首句 >4 秒 | 压到 20 字左右，铺垫挪到第二句 |
| `hook_weak` | hint | 开头两句无钩子信号 | 抛问题、悬念或反差 |
| `cover_no_title` | hint | 无 `opening` 且首段整页画布 | 补 `opening` 钩子封面 |
| `opening_long` | hint | `opening` >12 秒 | 钩子讲完就切 |
| `title_long` | hint | 标题 >22 字 | 压短或单独设 `opening_title` |
| `long_sentence` | warn | 单句 >45 字 | 在逗号处拆两句 |
| `long_segment_no_beats` | hint | 内容段 ≥15 秒且无 `beats` | 写 `beats` 或拆段 |
| `low_visual_variety` | hint | 3 段以上全是槽位版式 | 挑一段用整页画布 / statement / points / blocks |
| `long_video` | hint | 预计 >180 秒 | 砍段，别全局加速 |
| `ending_rushed` | warn | 末句 <2 秒 | 收尾句写长 / `closing_speed` 1.0 |
| `no_cta` | hint | 无 `cta` | 补一条行动号召或下期预告 |
| `missing_takeaway` | hint | 有 `closing` 而部分段无 `takeaway` | 每段补一句带走的话 |
| `no_closing` | hint | 无 `closing` | 叙述型可忽略；收束型补回扣句 |
| `no_concrete_facts` | hint | 全篇 0 个数字/比例/时间 | 换成一个可复述的数字与出处 |
| `ungrounded_number` | warn | 仅传 `--reference` 时：带量纲/具体数字在参考资料里找不到 | 核对是否记错口径或补回出处；删掉无依据的精确数字 |
| `manifest_stale` | hint | manifest 句数对不上稿件 | 重跑 TTS 后再看精确读数 |

## 参考资料数字回查（--reference）

写稿模型最容易出的硬伤不是节奏，而是**把资料里的数字记错、四舍五入换了口径，甚至编一个看起来很精确的百分比**。`audit.py` 默认不做这件事（没有资料原文时无从核对，也不会凭空报警）；传入资料文本路径才开启：

```bash
python scripts/audit.py --source segments_source.json --reference ref.txt --json
python scripts/audit.py --source segments_source.json --reference ref.txt --strict   # 有 ungrounded_number 退 5
```

核对口径：扫描旁白、标题、`tagline`、`takeaway`、对话轮次与开/结尾文本，挑出带量纲（`%`、元、万、亿、倍、人、次、年、天、小时、分钟、秒等）或具体数值的阿拉伯数字；跳过无单位且小于 20 的小计数与「1 次 / 2 步」这类结构计数。命中任一即视为有出处：原始数字串（忽略逗号与空白）在资料中出现、数值在资料数字集合中出现，或百分比除以 100 等于资料里的小数（如资料写 `0.5`、稿写 `50%`）。同段同一数字只报一次，最多列 12 条。

`run.py` 也支持隐藏参数 `--reference ref.txt`（见 `--help-all`），在 TTS 后体检时把判词一并写进 `production_report.json`，只报不拦。想在**写稿期直接拦住、不让带病稿件落盘**，用 `scripts/story.py --reference ref.txt --strict-facts`（见 `references/story.md`）。

**它只回答"有没有明显留不住人的地方"**：不许把它当质量分，也不替代 `references/look.md`「交付前四道」——画面有没有东西看 `--perceptual`，好不好看仍要人翻 contact sheet；本工具量的是写稿侧的结构。

## 最小可跑示例

一段带钩子、数字、`takeaway`、`cta` 的两段稿（可直接 `--dry-run`）：

```json
{
  "title": "为什么你总是三分钟热度",
  "opening": "为什么多数目标活不过三分钟？",
  "segments": [
    {"id": "seg1", "title": "不是意志力的问题",
     "text": "先说结论：问题不在意志力。一个目标如果看不到进度，大脑三天就会把它降级成噪音。",
     "takeaway": "看不到进度，目标三天就失效"},
    {"id": "seg2", "title": "给自己一盏进度灯",
     "text": "把目标切成一周一格，每完成一格就给它一个可见的勾。三周之后，习惯才开始替你干活。",
     "takeaway": "切小步，让进度看得见"}
  ],
  "closing": "三分钟热度不是你的错，是进度没亮起来。",
  "cta": "关注我，下期讲怎么设计进度格"
}
```
