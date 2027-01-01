# 第 2 步 · TTS：管线参数、预置音色与 manifest 字段

命令见 SKILL.md 第 2 步；参数以 `python scripts/pipeline.py --help` 为准。

## pipeline.py 参数

参数、默认值与语义的**唯一真源是 `python scripts/pipeline.py --help`**（每条 help 都带语义）。写稿/调参时记住三个默认值与四个 help 会说的连带：

- 三个默认值：全局语速默认 `1.2`（`--speed`）；开场/结尾用 `1.2`（段级 `speed` 覆盖）；句间静音默认 `0.4`（`--gap`）。
- 四个连带：`--gap` 同时决定转场宽度（见 `references/look.md`「动画：实现要点」）；`--speed` 变速后字幕按实测时长对齐；`--resume` 日常调试建议始终加（缓存失效条件在 help 里）；`--on-fail silence` 的句子带 `synth_failed`，正式渲染须 `--allow-degraded`（见下节）。

## 配音提供方：Edge 免费神经配音（免 key）与 MiMo

TTS 不再绑死付费 key。提供方按 `--tts-provider`（`mimo` / `edge`）> 环境变量 `CTV_TTS_PROVIDER` > 有 `MIMO_API_KEY` 用 `mimo` > 已安装 `edge-tts` 用 `edge` 的顺序自动选择：

- **Edge 免费神经配音（默认兜底）**：`pip install edge-tts` 后无需任何 key 即可合成微软神经语音，预览与成片都直接出真实配音与逐句实测时间轴（`run.py` 不再强制降级成无配音预览）。`run.py --tts-provider edge` 或 `pipeline.py --tts-provider edge` 可显式指定。
- **音色映射**：未传 `--voice-id` 时默认 `zh-CN-YunxiNeural`；传预置音色名会自动映射到接近声线——`冰糖`/`茉莉` → `zh-CN-XiaoyiNeural`/`zh-CN-XiaoxiaoNeural`（女声），`苏打`/`白桦` → `zh-CN-YunxiNeural`/`zh-CN-YunjianNeural`（男声）；也可直接传 Edge 原生音色名（如 `zh-CN-XiaoxiaoNeural`），或用 `CTV_EDGE_VOICE` 强制覆盖。
- **语速与音调**：中文语速由管线统一变速（全局默认 `1.2`，edge 提供方内部 `CTV_EDGE_RATE` 默认 `+0%`，用 `+10%` / `-8%` 微调基速，`CTV_EDGE_PITCH` 默认 `+0Hz` 如 `+2Hz`）。`CTV_EDGE_VOICE` 与 edge 参数会写进端点命名空间隔离缓存，换音色 `--resume` 不会误用旧缓存。
- **MiMo**：`pip` 不需要额外包；设 `MIMO_API_KEY` 后优先走 MiMo，音色与 API 参数照旧。只有既无 key 又未装 `edge-tts` 时，`--until html/check` 才自动退到 `--no-tts`（产物标 `degraded`）。

## 母带后处理：响度归一与 BGM

每次从逐句 WAV 新拼出 `combined.wav` 后、写 manifest 前执行（`run.py` 同名参数透传）：

- **响度归一默认开**：两遍线性 `loudnorm` 归一到 `-16 LUFS / TP -1.5`（`--loudnorm-target` 可调范围 -40 到 -8，`--no-loudnorm` 关闭）。内部强制 `aresample` 回原采样率并核对 PCM 帧数（容差 5ms），**不改变句间 gap 与逐句时间轴**。归一失败只打 `[warn]` 并保留未归一母带（`audio_post.loudnorm=false`），不伪装成已归一。
- **BGM 默认关，按需给 `--bgm <音频>`**：短音频自动循环、按片长精确截断，首尾 `afade`（`--bgm-fade` 默认 2.0s）+ `sidechaincompress` 口播侧链压低 + `alimiter` 防爆音；`--bgm-volume` 默认 `0.18`（0–1）。混音失败直接报错退出（exit 1），不会悄悄交付没 BGM 的成片。
- **幂等与缓存**：后处理作用在每次新拼出的母带上并原子替换，改 BGM 或音量重跑 `--resume` 只会复用逐句语音缓存，**不会叠混第二次 BGM**。结果记在 manifest 顶层 `audio_post`（`loudnorm` / `loudness_target` / `input_loudness` / `bgm`）。`--no-tts` 静音预览不做后处理；`--bgm` 与 `--no-tts` 互斥。`run.py` 与 `pipeline.py` 都在调 TTS 前校验 `--bgm` 文件存在。

## 降级与补录

`manifest.status` 只取 `ok` / `degraded`；`degraded` 是封闭键集对象（由 `scripts/_degraded.py` 的 `KINDS` 派生，新增降级只改那一处）：

- `tts_silence_fallback_count`：静音占位句数。
- `tts_lost_sentence_count`：连静音都没有、已从成片消失的句数（应产出 − 实际）。
- `segments_dropped`：整段无可用音频、被剔除的段 id 列表。
- `audio_shorter_than_timeline`：拼接/混音后音频比时间轴终点短超过 250ms 的秒数（片尾有字幕没声音；`total_duration` 仍按时间轴取值）。

`degraded` 非空时 `run.py` 正式渲染前停住（exit 3），须显式 `--allow-degraded`；`--until html` 只警告。

**补录**：静音占位句带 `.failed` marker，`--resume` 会一直复用同一份静音。补录 = 删该句 `sentences/` 下的 `.wav`（连同 `.sha`/`.spd`/`.failed`），重跑 `--resume` 自动重合成；成功后 marker 自动清理。

**拼接产物与时间轴对账**：`combined.wav` 总时长应等于"逐句时长之和 + 句间静音"，实测短过 250ms 直接报错退出（兜住 WAV 头声明长度、实际只写一半的截断）。触发就删 `combined.wav` 重跑。

## 预置音色表

音色 ID 权威来源是 `scripts/_voices.py` 的 registry；下表只补性别与搭配建议。

| voice-id | 语言 | 性别 | 适用场景 |
|----------|------|------|----------|
| `冰糖` | 中文 | 女 | 默认推荐，清晰自然，适合讲解播报 |
| `茉莉` | 中文 | 女 | 温柔娓娓道来，适合故事/科普 |
| `苏打` | 中文 | 男 | 沉稳有力 |
| `白桦` | 中文 | 男 | 低沉浑厚 |
| `Mia` | 英文 | 女 | 中文稿件里的英文术语/品牌名 |
| `Chloe` | 英文 | 女 | 同上 |
| `Milo` | 英文 | 男 | 同上，正式播报 |
| `Dean` | 英文 | 男 | 同上 |

中文内容推荐 `冰糖`/`苏打`（中英混读更自然）；英文音色读中文欠佳，只用于英文术语。双人对话推荐一男一女反差组合（`茉莉`+`苏打` 或 `冰糖`+`白桦`），避免音域接近的同性别组合。

## manifest 的 segments 字段

manifest 由 pipeline 自动产出，手写少见；确需手写/裁剪时按此格式。字段集封闭（`_manifest_schema.MANIFEST_TOP_KEYS` / `SEGMENT_KEYS` / `SENTENCE_KEYS`），缺字段和多字段都直接报错：

```json
{
  "schema_version": 2,
  "status": "ok",
  "degraded": {},
  "sentences": [
    {"index": 0, "text": "大家好，今天我们来看反向传播算法。", "start_time": 0.0, "duration": 3.2, "onset": 0.18, "voiced": 2.74},
    {"index": 1, "text": "它是神经网络学习的核心机制。", "start_time": 3.6, "duration": 2.8, "onset": 0.14, "voiced": 2.31}
  ],
  "total_duration": 6.4,
  "gap": 0.4,
  "voice_id": "冰糖",
  "combined_audio": "<项目目录>/audio_output/combined.wav",
  "segments": [
    {
      "id": "seg1",
      "title": "反向传播是什么",
      "tagline": "深度学习基础",
      "accent": "#2dd4bf",
      "sentences": [
        {"index": 0, "text": "大家好，今天我们来看反向传播算法。", "start_time": 0.0, "duration": 3.2},
        {"index": 1, "text": "它是神经网络学习的核心机制。", "start_time": 3.6, "duration": 2.8}
      ]
    }
  ]
}
```

- 顶层必填：`schema_version`（只能 `2`）、`status`（`ok`/`degraded`）、`sentences`、`segments`（均非空）、数值 `total_duration`；`degraded` 仅 `status=degraded` 时必为非空对象。句子对象含 `index`/`text`/`start_time`/`duration`（对话段另有 `speaker`，降级句带 `synth_failed`）。
- 其余字段见下面几段；`onset`/`voiced` 单独写在「发声区间」一节。
- `closing_cta`（可选，单行字符串）：结尾 agenda 卡的 `→` 尾行，pipeline 从稿件顶层 `cta` 原样透传；无 agenda 版式结尾页可承载时打 `[warn] manifest 有 closing_cta，但本次没有 agenda 版式的结尾页可承载它`。
- 每段必须自带**非空** `sentences`（分组渲染的数据源）；段内版面字段只有 `id`/`title`/`tagline`/`accent`，其余（`layout`/`speed`/`voice_id`/`voice_style`/`takeaway`/`turns`）是元数据、随段携带但不参与排版。`layout` 只在显式时才出现：opening/closing 由 pipeline 必盖（默认 `"agenda"`，稿件写 `opening_layout`/`closing_layout:"canvas"` 时改盖 `"canvas"`）。
- 可选：`speed`（段级语速倍率，覆盖全局，例如开场/结尾用 `1.2`、正文段默认 `1.2`，仅影响 atempo 变速，不影响字幕时间轴精度）；`voice_id`/`voice_style`（段级音色覆盖；opening/closing 不支持）；`turns`（对话段自动产出，`{start, end, speaker, label, voice_id?, voice_style?}`）。
- `segments` 必须按时间轴顺序排列、恰好覆盖顶层每个 sentence index；缺句/重复/乱序直接拒。相邻两句区间不得重叠（正常至少隔 `--gap`，重叠说明时间轴被手改坏）；段内句子与顶层同 index 句子逐字段一致。

## 发声区间（onset / voiced）

`duration` 是**音频块**长度，里面含着句首吸气与句尾拖音。下游真正需要的是"这个人在说这话"的那一段，所以 pipeline 另量两个字段：

| 字段 | 含义 | 取值 |
| --- | --- | --- |
| `onset` | 音频块开头到**真正开口**的秒数 | `≥ 0` |
| `voiced` | 实际发声长度（首尾静默之外的部分，含句中换气停顿） | `> 0`，且 `onset + voiced ≤ duration` |

量法：`ffmpeg silencedetect=noise=-35dB:d=0.05`（`scripts/_speech.py`），边界对齐到它的 20ms 扫描网格。50ms 是最短静音——齿音/爆破间隙（<40ms）不算停顿，句尾换气（>100ms）算。−35dB 是实测 −30/−35/−40/−45 检出完全一致的中间值。

它们被谁读：

- **字幕换句**：cue 起点 = `start_time + onset`，人在开口那一刻才换字幕（否则字幕比话早半拍，页末句在没人说话时还亮着）。
- **词级强调（卡拉OK）**：有 `words` 时按词级时间戳插值读取头，词内按 `span` 字符区间线性推进、词间停顿与标点间隙在上一词末字与下一词首字间插值，念完 `voiced` 正好 100%；没有 `words` 时回退 `voiced` 分母的句内插值（`references/look.md`「动画：实现要点」）。页底字幕 `.plate-line` 与句子流 `.verse` 共用同一套读取头与压暗覆盖层。

### 词级时间戳 `words`

Edge 提供方合成时以 `WordBoundary` 收集原始词边界，在写句音 WAV 旁存 `<句>.words.json`（原始未变速秒数），再经变速与包络测量后映射为句内相对秒：

- 契约结构：`[{"start": 0.16, "end": 0.46, "span": [0, 2]}, ...]`。`start`/`end` 相对**本句音频块起点**（绝对时刻 = `start_time + start`），`span` 是该词在句文本 `text` 里的半开字符下标 `[a, b)`（`0 ≤ a < b ≤ len(text)`）。`start` 单调不降、`start < end` 且 `end ≤ duration + 0.05`，越界或缺键契约层直接报错。
- 时间锚定：优先用 `(onset, voiced)` 做首尾线性映射 `onset + (t − t_first) / raw_span × voiced`，同时消掉 MP3 解码延迟、起点抖动与 `atempo` WSOLA 的 ±3% 长度误差；量不到包络时退回 `t / _applied_speed_factor`（1/.spd）缩放。`.spd` 只缩放速度，词边界仍以盘上 WAV 为准。
- 生成 HTML 时把 `words` 写成 `data-words`（全片绝对秒 `[a, b, absStart, absEnd]`），运行时无需再加 `onset`；图节点、积木块与 Auto-Viz 条目的点亮时刻也直接读 `words` 查标签被念到的时刻，并以子句序词（`先/再/然后/最后` 等）为序锚点。`synth_failed` 或非 Edge 提供方没有 `words` 属正常路径，不记 degraded。

三条边界都是契约层直接报错（不是 warn）：只写一个、`onset + voiced > duration`、给 `synth_failed` 的静音兜底句写 `voiced`——读出来都是"说半句"，而产物看起来正常。

量不出来（整句静音、非 WAV）就不写这对字段，下游退回按文件长度计时；**不记 degraded**——只影响精度，不值得让正式渲染被 `--allow-degraded` 拦下。

手改 `start_time`/`duration` 时把这两个字段一起删掉或改对，否则会撞上面的边界。
