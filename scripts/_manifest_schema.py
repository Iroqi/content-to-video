#!/usr/bin/env python3
"""timing_manifest.json 的契约：加载 + 校验。

manifest 是"确需手写可按格式提供"的接口，所以三层字段集封闭（顶层 /
segments[i] / 句子对象）：读侧全是 .get()，拼错的键不报错也不生效——
takeaway 拼成 take_away 时结尾 agenda 那行悄悄退回标题、layout 拼错时段
默默回到槽位版式。pipeline 写盘前自校验走这里，坏产物出不了 TTS 步骤。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _script_utils import read_json_file  # noqa: E402
from _degraded import KEYS as DEGRADED_KEYS  # noqa: E402  降级词汇表（注册表派生，单一来源）
from _segments import (CONTENT_SID_PREFIX, KICKER_MAX_CHARS,  # noqa: E402
                       STRUCTURAL_SIDS, _validate_layout, _validate_sid,
                       is_content_sid,
                       ON_SCREEN_SEGMENT_KEYS)  # noqa: E402  与 _source_schema 共用 ON_SCREEN_SEGMENT_KEYS
from _beats import validate_beats  # noqa: E402  台词板形状校验（与 source 侧同一份）
from _blocks import validate_blocks  # noqa: E402  场景块形状校验（与 source 侧同一份）
from _diagram import validate_diagram  # noqa: E402  推演图形状校验（与 source 侧同一份）
from _timeline import TIMELINE_TOLERANCE  # noqa: E402
from _validate import (_reject_unknown_keys, _validate_accent,  # noqa: E402
                       _validate_display_text, _validate_finite_number,
                       _validate_text, validate_points)
from _voices import is_valid_voice_id, list_voice_ids  # noqa: E402

# 时间轴产物文件名：pipeline 写（output 根）、run.py 读（同一处）、gen_hyperframes
# 由 -m 收下。写侧与读侧各拼一遍时，改一侧 = run.py 静默走"文件不存在"分支。
MANIFEST_FILENAME = "timing_manifest.json"

# timing_manifest.degraded 的全部合法键 = _degraded.KEYS（注册表派生，见 _degraded.py 文件头）。

# timing_manifest 的两个对象层同样字段集封闭（清单 = pipeline 写侧的原样产出，
# 少一个键就会在 producer 自校验时立刻炸，多一个键说明有人手写过它）。
# 收这一层的理由与 source 侧不同：manifest 是文档明写"确需手写可按格式提供"的
# 接口，而读侧全是 .get()——takeaway 拼成 take_away 时结尾 agenda 那行悄悄退回
# 标题、layout 拼错时段默默回到槽位版式，产物照样"完全正常"。
MANIFEST_SENTENCE_KEYS = ("index", "text", "start_time", "duration",
                          "speaker", "synth_failed",
                          # 发声区间（_speech.py 量出来，二者成对出现）：句首静默
                          # 与真正发声的长度。`duration` 仍是音频块长度、语义不变。
                          "onset", "voiced",
                          # 词级时间戳（edge WordBoundary 锚定实测发声区间）：
                          # 可选，缺省退回按发声区间比例推进卡拉OK。
                          "words")
MANIFEST_SEGMENT_KEYS = ("id", "title", "tagline", "kicker", "accent",
                         "sentences",
                         "speed", "layout",
                         "voice_id", "voice_style",
                         "takeaway", "turns",
                         # 页底字幕开关（整页画布）：build_from_structured 透传、
                         # pipeline 写盘前自校验都用这个键，键集漏了它就变成"写了
                         # 就报未知字段"，而本文件第 300 行那条布尔校验永远执行不到
                         # ——文档里让作者写的 `"subtitle": false` 直接撞死。
                         "subtitle",
                         # 台词板（可选）：从 source 透传，不进 HTML。它是
                         # 意图层，_beats.audit 拿它和本文件的句子时间轴对账。
                         "beats",
                         # 要点页组件数据（layout:"points" 时必填，且只服务该版式）
                         "points",
                         # 积木页组件数据（layout:"blocks" 时必填，且只服务该版式）
                         "blocks",
                         # 推演图页数据（layout:"diagram" 时必填，且只服务该版式）
                         "diagram")
# 顶层也一起封闭：只封下面两层会留一半——combined_audio / closing_cta 都是可选键，
# 拼错了读侧 .get() 兜默认值，一声不吭（清单在 17 份真实 manifest 上实测稳定）。
MANIFEST_TOP_KEYS = ("schema_version", "status", "degraded", "sentences",
                     "segments", "total_duration", "gap", "voice_id",
                     "combined_audio", "closing_cta", "audio_post")
_AUDIO_POST_KEYS = ("loudnorm", "loudness_target", "input_loudness", "bgm")
_AUDIO_BGM_KEYS = ("file", "volume", "fade", "ducking")
# 对话轮的键集（build_from_structured.turns 的产出形状）。它在 manifest 里，
# 但只服务人工回查、不进 HTML——所以拼错的键同样是"静默忽略"，一并封。
_TURN_KEYS = ("start", "end", "speaker", "label", "voice_id", "voice_style")


def _validate_voice_id(value, where):
    """voice_id（单个音色或逗号拼接串）：逐 token 落在预置音色白名单里。

    顶层与段级是同一条判据、同一句报错，所以只有这一份——两边各写一遍时改一边
    另一边就漂，而"可用音色"清单是从 _voices 派生的，漂移就是报一串错的音色名。
    """
    if not isinstance(value, str) or not all(
            is_valid_voice_id(v) for v in value.split(",")):
        raise ValueError(
            f"{where} 的 voice_id={value!r} 含不在预置音色里的值"
            f"（单个音色或逗号拼接串均可；可用：{', '.join(list_voice_ids())}）")


def _validate_voiced_span(s, where):
    """`onset` / `voiced`：成对出现，且必须物理上讲得通。

    这两个字段是**精度的加分项**，不是必填——但"只写一个"永远不是有意义的状态：
    只写 `onset` 说明手写时漏了另一条，下游会读到一个说半句的句子（换句延后了、
    卡拉OK仍按整块时长走），而产物看起来完全正常。所以要么都写、要么都不写。

    取值边界不是"规范好看"的要求，是下游真的会用它做减法：
    `voiced` 超过 `duration` 时卡拉OK的分母比音频还长，进度永远走不满。
    """
    has_onset, has_voiced = "onset" in s, "voiced" in s
    if not (has_onset or has_voiced):
        return
    if not (has_onset and has_voiced):
        missing = "voiced" if has_onset else "onset"
        raise ValueError(
            f"{where} 只写了 {'onset' if has_onset else 'voiced'}，缺少 '{missing}'"
            "——发声区间（句首静默 + 实际发声长度）是一对，必须同时给出或都不给"
            "（都不给 = 按音频块从头计时，即旧行为）。正常路径是让 pipeline.py"
            " 生成，它两个一起写。")
    _validate_finite_number(s["onset"], f"{where}.onset", nonnegative=True)
    _validate_finite_number(s["voiced"], f"{where}.voiced", positive=True)
    if float(s["onset"]) + float(s["voiced"]) > float(s["duration"]) + 0.01:
        raise ValueError(
            f"{where} 的 onset({s['onset']}) + voiced({s['voiced']}) 超过了"
            f" duration({s['duration']})——发声不可能比音频块还长。"
            "手改过 start_time/duration 而没同步改这两个字段时最容易撞上这一点。")
    if s.get("synth_failed"):
        # 静音兜底句本来就没有"发声"：给它写一个正的发声长度，等于让字幕按一个
        # 不存在的说话区间推进（画面里一片安静，字幕却在逐字点亮）。
        # 判据**只留 synth_failed 这一条**：voiced 的取值由上面 positive=True
        # 兜住，再挂个 `and float(s["voiced"]) > 0` 是恒真子条件——看着在判"给
        # 了个正的发声长度"，其实什么都没判，还让后来人以为这条分支挑过。
        raise ValueError(
            f"{where} 是 synth_failed 的静音兜底句，不该有 voiced——"
            "这一句没有发声区间可言，删掉 onset/voiced 两个字段即可。")


_WORD_KEYS = ("start", "end", "span")


def _validate_words(s, where):
    """可选 `words`：[{"start", "end", "span": [字符起, 字符止]}] 的封闭校验。

    时间相对本句音频块起点（与 `duration` 同一基准），字符区间落在 `text` 内，
    start 单调不降。写错 span 会让卡拉OK点亮错位的字，所以这里直接拒掉。
    """
    if "words" not in s:
        return
    words = s["words"]
    if not isinstance(words, list) or not words:
        raise ValueError(f"{where}.words 必须是非空数组（或由 pipeline 自动省略）")
    text_len = len(s.get("text") or "")
    dur = float(s.get("duration") or 0.0)
    prev_start = -1.0
    for k, w in enumerate(words):
        ww = f"{where}.words[{k}]"
        if not isinstance(w, dict):
            raise ValueError(f"{ww} 必须是对象")
        _reject_unknown_keys(w, _WORD_KEYS, ww)
        for key in _WORD_KEYS:
            if key not in w:
                raise ValueError(f"{ww} 缺少字段 '{key}'")
        _validate_finite_number(w["start"], f"{ww}.start", nonnegative=True)
        _validate_finite_number(w["end"], f"{ww}.end", positive=True)
        st, en = float(w["start"]), float(w["end"])
        if not (st < en and en <= dur + 0.05):
            raise ValueError(f"{ww} 需满足 start < end <= duration（实际 {st}..{en} / {dur}）")
        if st < prev_start - 1e-6:
            raise ValueError(f"{ww}.start={st} 早于上一词的 start={prev_start}（须单调不降）")
        prev_start = st
        span = w["span"]
        if (not isinstance(span, list) or len(span) != 2
                or any(isinstance(v, bool) or not isinstance(v, int) for v in span)):
            raise ValueError(f"{ww}.span 必须是两个整数 [startChar, endChar]")
        if not (0 <= span[0] < span[1] <= text_len):
            raise ValueError(f"{ww}.span={span} 超出句子文本长度 {text_len}")


def _sentence_render_fields(s):
    """段内句子与顶层句子必须一致的渲染字段。

    speaker 决定行首标签，onset 决定 cue 开口，voiced 决定卡拉OK与收束的终点。
    缺省 onset 与 0 在 renderer 里等价，speaker 缺省与 None 也等价，先归一化再比。
    """
    return (s.get("speaker"),
            float(s.get("onset") or 0.0),
            float(s.get("voiced") or 0.0),
            s.get("words"))


def validate_timing_manifest(data):
    """timing_manifest.json：sentences（非空）与 total_duration（数值）必填。"""
    if not isinstance(data, dict):
        raise ValueError("timing_manifest.json 顶层必须是 JSON 对象")
    _reject_unknown_keys(data, MANIFEST_TOP_KEYS, "timing_manifest.json 顶层")
    # 结尾 agenda 尾行（pipeline 从 segments_source 顶层 cta 透传）：
    # 同样只接受单行字符串，renderer 直接切片/转义。
    if data.get("closing_cta") is not None:
        if not isinstance(data["closing_cta"], str):
            raise ValueError("timing_manifest.json 的 'closing_cta' 必须是字符串")
        if "\n" in data["closing_cta"] or "\r" in data["closing_cta"]:
            raise ValueError("timing_manifest.json 的 'closing_cta' 必须是单行文字")
        # 与 source 侧的 'cta' 同一条约束（结尾 agenda 尾行也是上墙一行）
        _validate_display_text(data["closing_cta"],
                               "timing_manifest.json 的 'closing_cta'（上墙一行）")
    if data.get("combined_audio") is not None and not isinstance(data["combined_audio"], str):
        raise ValueError("timing_manifest.json 的 'combined_audio' 必须是字符串")
    # voice_id 与 source 侧同一白名单口径：pipeline 写入的是本次真实用到的
    # 音色逗号拼接串（多音色对话稿），逐 token 都要落在预置音色里。手写
    # manifest 塞任意串会在下游报告/缓存指纹里当合法音色用。
    if data.get("voice_id") is not None:
        _validate_voice_id(data["voice_id"], "timing_manifest.json")
    if data.get("gap") is not None:
        _validate_finite_number(data["gap"], "timing_manifest.json 的 gap",
                                nonnegative=True)
    if data.get("audio_post") is not None:
        ap = data["audio_post"]
        if not isinstance(ap, dict):
            raise ValueError("timing_manifest.json 的 'audio_post' 必须是对象")
        _reject_unknown_keys(ap, _AUDIO_POST_KEYS, "timing_manifest.json 的 audio_post")
        if not isinstance(ap.get("loudnorm"), bool):
            raise ValueError("audio_post.loudnorm 必须是布尔值")
        for k in ("loudness_target", "input_loudness"):
            if k in ap and ap[k] is not None:
                _validate_finite_number(ap[k], f"audio_post.{k}")
        if ap.get("bgm") is not None:
            bgm = ap["bgm"]
            if not isinstance(bgm, dict):
                raise ValueError("audio_post.bgm 必须是对象")
            _reject_unknown_keys(bgm, _AUDIO_BGM_KEYS, "audio_post.bgm")
            if not isinstance(bgm.get("file"), str) or not bgm["file"]:
                raise ValueError("audio_post.bgm.file 必须是非空字符串")
            _validate_finite_number(bgm.get("volume"), "audio_post.bgm.volume", nonnegative=True)
            _validate_finite_number(bgm.get("fade"), "audio_post.bgm.fade", nonnegative=True)
            if not isinstance(bgm.get("ducking"), bool):
                raise ValueError("audio_post.bgm.ducking 必须是布尔值")
    # schema_version 与 status 都是必填：二者只有 pipeline.py 的两个合法取值
    # （2 / ok|degraded），"缺字段"从来不是有效状态而是漏写或旧版产物。允许
    # schema_version 缺席会留一条逃逸口——手写 manifest 少写它就能绕开 status
    # 校验，把降级产物伪装成正常成片交给下游（降级显式化是硬规则）。
    schema_version = data.get("schema_version")
    # 只认**整数** 2：`2.0 != 2` 为 False，JSON 里的 2.0（浮点写法）会悄悄放行。
    # 版本号是给人与 diff 看的声明，2 与 2.0 在 JSON/YAML 之间来回转换时会互相
    # 变体；口径收严成"int 2"一种答案（bool 是 int 的子类，True==1 不在这里但
    # 显式拒掉，免得将来改判据时被 `True != 2` 之外的路径混过去）。
    if (isinstance(schema_version, bool)
            or not isinstance(schema_version, int)
            or schema_version != 2):
        raise ValueError("timing_manifest.json 必须声明 schema_version: 2"
                         f"（实际: {schema_version!r}）——缺字段说明它出自更早版本的"
                         " pipeline 或手写时漏写，重跑 pipeline.py 生成新 manifest")
    status = data.get("status")
    if status not in ("ok", "degraded"):
        raise ValueError("timing_manifest.json 的 status 必须是 'ok' 或 'degraded'"
                         f"（实际: {status!r}）")
    degraded = data.get("degraded")
    if degraded is not None and not isinstance(degraded, dict):
        raise ValueError("timing_manifest.json 的 degraded 必须是对象")
    if isinstance(degraded, dict):
        # 降级项的键是一份跨模块词汇表：pipeline.py 写、run.py 的制作报告读、这里
        # 验。三处各知一份时，写侧把键拼错（或多一档新降级没登记）就会让报告静默
        # 少一条，只剩 status 兜底拦交付却说不清拦的是哪一项。收在这里，坏键在
        # producer 侧（pipeline 写盘前自己会 validate 一遍）就炸，不等到渲染完。
        stray = sorted(str(k) for k in degraded if k not in DEGRADED_KEYS)
        if stray:
            raise ValueError(
                f"timing_manifest.json 的 degraded 有未知键 {'、'.join(repr(k) for k in stray)}"
                f"——只认 {'、'.join(repr(k) for k in DEGRADED_KEYS)}"
                "（新增降级档要同时在这里登记，否则制作报告读不到它）")
    if status == "degraded" and not degraded:
        raise ValueError("timing_manifest.json 标记为 degraded 时必须提供非空 degraded 详情")

    sentences = data.get("sentences")
    if not isinstance(sentences, list) or not sentences:
        raise ValueError("timing_manifest.json 需要非空的 'sentences' 列表")
    total_duration = data.get("total_duration")
    _validate_finite_number(total_duration,
                            "timing_manifest.json 的 total_duration"
                            "（应为 ffmpeg 实测总时长）", positive=True)

    def _check_sentence_fields(s, where):
        if not isinstance(s, dict):
            # 手写 manifest 的头号撞点：把 sentences 写成句序号（[1]、[2]）或
            # 一句台词字符串，因为两者都"看起来像一句话列表"。
            raise ValueError(
                f"{where} 必须是对象，不是句序号也不是台词文本。"
                "每个元素是完整的一句："
                '{"index": 1, "text": "这句话的内容", "start_time": 0.0, "duration": 2.5}'
                "（segments 里的每一项还要与顶层 sentences 里同index 的那一句"
                "逐字一致）。正常路径是让 pipeline.py 生成 manifest，不要手写。")
        _reject_unknown_keys(s, MANIFEST_SENTENCE_KEYS, f"{where}")
        for key in ("index", "text", "start_time", "duration"):
            if key not in s:
                raise ValueError(f"{where} 缺少字段 '{key}'"
                                 "（pipeline.py 产出格式）")
        if not isinstance(s["text"], str) or not s["text"].strip():
            raise ValueError(f"{where}.text 必须是非空字符串")
        idx = s["index"]
        if isinstance(idx, bool) or not isinstance(idx, int) or idx < 0:
            raise ValueError(f"{where}.index 必须是非负整数")
        start = s["start_time"]
        duration = s["duration"]
        _validate_finite_number(start, f"{where}.start_time", nonnegative=True)
        _validate_finite_number(duration, f"{where}.duration", positive=True)
        if ("speaker" in s and s["speaker"] is not None
                and (not isinstance(s["speaker"], str) or not s["speaker"].strip())):
            raise ValueError(f"{where}.speaker 必须是非空字符串")
        if "synth_failed" in s and not isinstance(s["synth_failed"], bool):
            raise ValueError(f"{where}.synth_failed 必须是布尔值")
        _validate_voiced_span(s, where)
        _validate_words(s, where)
        if float(start) + float(duration) > float(total_duration) + TIMELINE_TOLERANCE:
            raise ValueError(f"{where} 超出 total_duration"
                             f"（允许 {TIMELINE_TOLERANCE * 1000:.0f}ms 浮点/编码裕量）")

    seen_indices = set()
    top_by_index = {}
    prev_index = None
    prev_start = None
    prev_end = None
    for i, s in enumerate(sentences):
        _check_sentence_fields(s, f"sentences[{i}]")
        idx = s["index"]
        if idx in seen_indices:
            raise ValueError(f"timing_manifest.json 的 sentence index 重复：{idx}")
        if prev_index is not None and idx <= prev_index:
            raise ValueError(
                f"timing_manifest.json 的 sentences[{i}].index={idx} 不是严格递增句序"
                f"——保留原始句序时允许跳号（前一句失败/丢弃），但 index 必须"
                f"唯一且按时间顺序递增（上一句为 {prev_index}）")
        prev_index = idx
        seen_indices.add(idx)
        top_by_index[idx] = s
        start = float(s["start_time"])
        if prev_start is not None and start + 1e-6 < prev_start:
            raise ValueError("timing_manifest.json 的 sentences 必须按 start_time 升序排列")
        # 相邻两句不得重叠：只查升序的话，[0,5) + 2.0 起步的第二句照样通过，
        # 于是同一时刻有两句字幕，下游按 start_time 算的 cue 时长还会算出
        # 负数。10ms 容差只够吸收 start/duration 各自 round(x,3) 的舍入，
        # 真重叠（哪怕 50ms）依然拦得住。
        if (prev_end is not None
                and start + 0.01 < prev_end):
            raise ValueError(
                f"timing_manifest.json 的 sentences[{i}]（index {idx}）与上一句"
                f"重叠：上一句到 {prev_end:.3f}s，本句 {start:.3f}s 就开始了。"
                "pipeline.py 产出的时间轴句间至少隔 --gap，出现重叠一般是"
                "手工裁剪/改过 start_time 或 duration——请把后一句整体往后挪")
        prev_end = start + float(s["duration"])
        prev_start = start
    failed_indices = {s["index"] for s in sentences if s.get("synth_failed")}
    if failed_indices and status == "ok":
        raise ValueError(
            "timing_manifest.json 含 synth_failed 句子，却标记为 status=ok；"
            "请重跑 pipeline，或将降级状态正确标记为 degraded")
    # segments 必填且非空：画面标题/tagline/accent 与开屏/结尾 agenda 只从这些分组
    # 取，没有它就没有内容段版式可渲染；每段还要自带非空 sentences 列表——
    # 段内 sentences 一并显性化：
    # gen_hyperframes.py 对 seg["sentences"] 是直接下标访问，缺失时炸裸
    # KeyError: 'sentences'，不指向真正缺的键——手写/裁剪 manifest 的报错
    # 必须第一时间报对人。
    segs = data.get("segments")
    if not isinstance(segs, list) or not segs:
        raise ValueError(
            "timing_manifest.json 需要非空的 'segments' 列表（分组渲染的数据源："
            "画面标题/tagline/accent 与开屏/结尾 agenda 只从这里取；pipeline.py 恒写"
            "该字段，手写/裁剪 manifest 请按格式给出分组）")
    _seen_sids = set()
    assigned_indices = set()
    previous_assigned_index = None
    previous_segment_end = None
    for i, sg in enumerate(segs):
        if not isinstance(sg, dict):
            raise ValueError(f"segments[{i}] 必须是对象")
        # 开场动画：开屏 agenda 卡默认强绑定，契约键已移除（见 _source_schema
        # 的指引）。手写的 manifest 若还带着旧键，这里给同样的指引。
        # **必须排在 _reject_unknown_keys 之前**——reject 会先报一句泛化的"未知
        # 字段 'opening_animation'"，这句专用指引就永远到不了作者手里（_source_schema
        # 那边就是按这个顺序写的，两边口径必须一致）。
        if sg.get("opening_animation") is not None:
            raise ValueError(
                f"timing_manifest.json 的段落 '{sg.get('id', '?')}' 写了 "
                "opening_animation，该键已随「默认强绑定」移除：开屏页（agenda "
                "版式）现在无需配置即自动获得开屏整页编排动画，请删掉这个键。")
        _reject_unknown_keys(sg, MANIFEST_SEGMENT_KEYS,
                             f"timing_manifest.json 的 segments[{i}]"
                             f"（id={sg.get('id', '?')}）")
        sid = sg.get("id")
        if not isinstance(sid, str) or not sid.strip():
            raise ValueError(f"segments[{i}].id 必须是非空字符串")
        if not (sid in STRUCTURAL_SIDS or is_content_sid(sid)):
            raise ValueError(
                f"segments[{i}].id={sid!r} 必须是 opening/closing 或以 "
                f"{CONTENT_SID_PREFIX} 开头")
        # id 会拼进 HTML 属性与 GSAP 选择器字符串（见 _SID_RE 注释），
        # 手写 manifest 里坏 sid 的失败模式是"动画静默丢失/整段脚本
        # 语法错误"，必须在契约层报对人
        _validate_sid(sg.get("id"), f"segments[{i}]", _seen_sids)
        _validate_text(sg.get("title"), f"segments[{i}].title", required=True)
        _validate_text(sg.get("tagline"), f"segments[{i}].tagline")
        # 上墙文字不收分号：与写稿入口（_source_schema）同一条约束、同一份字段
        # 清单。manifest 明写"确需手写可按格式提供"，正是手写最容易撞的地方——
        # 此前这里只查是不是字符串，带分号的 title 在写稿入口被拒、手写入口
        # 静默上墙，而 agenda 行宽是死的，第二件事在成片里被 nameTrim 悄悄裁掉。
        for key in ON_SCREEN_SEGMENT_KEYS:
            _validate_display_text(
                sg.get(key),
                f"segments[{i}]（id={sg.get('id', '?')}）的 '{key}'（上墙一行）")
        _validate_accent(sg.get("accent"), f"segments[{i}]（{sg.get('id', '?')}）")
        _validate_layout(sg.get("layout"),
                         f"timing_manifest.json 的段落 '{sg.get('id', '?')}'",
                         content=is_content_sid(sid))
        _where_mp = f"timing_manifest.json 的段落 '{sg.get('id', '?')}'"
        if sg.get("points") is not None:
            validate_points(sg.get("points"), _where_mp)
        if sg.get("layout") == "points" and not sg.get("points"):
            raise ValueError(
                f"{_where_mp} 写了 layout=\"points\" 但没有 'points' 字段")
        if sg.get("points") is not None and sg.get("layout") != "points":
            raise ValueError(
                f"{_where_mp} 写了 'points'，它只配合 layout=\"points\" 使用")
        if sg.get("blocks") is not None:
            validate_blocks(sg.get("blocks"), _where_mp)
        if sg.get("layout") == "blocks" and not sg.get("blocks"):
            raise ValueError(
                f"{_where_mp} 写了 layout=\"blocks\" 但没有 'blocks' 字段")
        if sg.get("blocks") is not None and sg.get("layout") != "blocks":
            raise ValueError(
                f"{_where_mp} 写了 'blocks'，它只配合 layout=\"blocks\" 使用")
        if sg.get("diagram") is not None:
            validate_diagram(sg.get("diagram"), _where_mp)
        if sg.get("layout") == "diagram" and not sg.get("diagram"):
            raise ValueError(
                f"{_where_mp} 写了 layout=\"diagram\" 但没有 'diagram' 字段")
        if sg.get("diagram") is not None and sg.get("layout") != "diagram":
            raise ValueError(
                f"{_where_mp} 写了 'diagram'，它只配合 layout=\"diagram\" 使用")
        # 页底字幕开关（整页画布）：只认布尔，写 "false" 会静默当真值。
        if sg.get("subtitle") is not None and not isinstance(sg["subtitle"], bool):
            raise ValueError(
                f"timing_manifest.json 的段落 '{sg.get('id', '?')}' 的 'subtitle' "
                f"必须是 JSON 布尔 true/false（实际: {sg['subtitle']!r}）")
        for _retired in ("layout",):
            if sg.get(_retired) == "plate":
                raise ValueError(
                    f"timing_manifest.json 的段落 '{sg.get('id', '?')}' 写了 "
                    "layout=\"plate\"：它已并入 \"canvas\"（字幕层默认打开），"
                    "改成 \"canvas\" 即可；不要字幕就加 \"subtitle\": false")
        # 台词板（可选，由 pipeline 从 source 透传；manifest 明写可手写，所以这里
        # 也要认）。只做形状校验，句序是否落在真实句子上由 _beats.audit 拿本
        # 文件已校验的 sentences 去核——那时才知道最终分成了几句。
        if sg.get("beats") is not None:
            sg["beats"] = validate_beats(
                sg["beats"],
                f"timing_manifest.json 的段落 '{sg.get('id', '?')}' 的 'beats'")
        # agenda 数据源字段（渲染层直接读 manifest）：类型错会在
        # renderer 的 [:trim] 切片处炸裸 TypeError，这里提前报对人。
        if sg.get("takeaway") is not None:
            if not isinstance(sg["takeaway"], str):
                raise ValueError(
                    f"timing_manifest.json 的段落 '{sg.get('id', '?')}' 的 "
                    "'takeaway' 必须是字符串")
            # 与 source 侧同一单行约束（writing.md）：manifest 可手写，
            # 含换行的 takeaway 会挤爆结尾 agenda 的行数预算
            if "\n" in sg["takeaway"] or "\r" in sg["takeaway"]:
                raise ValueError(
                    f"timing_manifest.json 的段落 '{sg.get('id', '?')}' 的 "
                    "'takeaway' 必须是单行（含换行会挤爆 agenda 行数预算）")
        # 题头小字行：渲染层直接读 manifest，形状错会在 esc() 那里炸裸异常；
        # 长度错更糟——nowrap + overflow:hidden 会把超出的部分静默吃掉，
        # 成片里只剩半截标签（与 source 侧同一个上限常量）。
        if sg.get("kicker") is not None:
            if not isinstance(sg["kicker"], str):
                raise ValueError(
                    f"timing_manifest.json 的段落 '{sg.get('id', '?')}' 的 "
                    "'kicker' 必须是字符串")
            if "\n" in sg["kicker"] or "\r" in sg["kicker"]:
                raise ValueError(
                    f"timing_manifest.json 的段落 '{sg.get('id', '?')}' 的 "
                    "'kicker' 必须是单行（题头一行，换行会被裁掉）")
            if len(sg["kicker"]) > KICKER_MAX_CHARS:
                raise ValueError(
                    f"timing_manifest.json 的段落 '{sg.get('id', '?')}' 的 "
                    f"'kicker' 有 {len(sg['kicker'])} 字，超过上限 "
                    f"{KICKER_MAX_CHARS}：{sg['kicker']!r}")
        # 段级 voice_id 与顶层同一白名单口径（pipeline 从已校验的 source
        # 透传，手写 manifest 是另一条入口）：坏音色名混进来只会在配音
        # 错位时才被发现
        if sg.get("voice_id") is not None:
            _validate_voice_id(
                sg["voice_id"],
                "timing_manifest.json 的段落 '{}'".format(sid))
        # speed / voice_style / turns 都在封闭键集里，值也一起封：键集封闭的
        # rationale 是"拼错即报错"，值类型错同样会让读侧炸裸异常或静默走
        # 默认分支——`"speed": "fast"` 到 apply_speed 那步才炸，`turns: 5`
        # 到切片处才炸（那里 [:trim] 遇 int 直接 TypeError）。
        _seg_speed = sg.get("speed")
        if _seg_speed is not None:
            _validate_finite_number(
                _seg_speed, f"timing_manifest.json 的段落 '{sid}' 的 'speed'",
                positive=True)
        _seg_style = sg.get("voice_style")
        if _seg_style is not None and not isinstance(_seg_style, str):
            raise ValueError(
                f"timing_manifest.json 的段落 '{sid}' 的 'voice_style' "
                f"必须是字符串（实际: {_seg_style!r}）")
        _seg_turns = sg.get("turns")
        if _seg_turns is not None:
            if isinstance(_seg_turns, bool) or not isinstance(_seg_turns, (list, tuple)):
                raise ValueError(
                    f"timing_manifest.json 的段落 '{sid}' 的 'turns' "
                    f"必须是列表（对话轮的元数据，实际: {_seg_turns!r}）")
            for j, turn in enumerate(_seg_turns):
                if not isinstance(turn, dict):
                    raise ValueError(
                        f"timing_manifest.json 的段落 '{sid}' 的 "
                        f"turns[{j}] 必须是对象（实际: {turn!r}）")
                where_turn = f"timing_manifest.json 的段落 '{sid}' 的 turns[{j}]"
                _reject_unknown_keys(turn, _TURN_KEYS, where_turn)
                # 轮次区间是段内 0-based 的 [start, end)：坏了不会炸在渲染端
                # （它不进 HTML），只让人工回查看错说话人归属，值域一起封。
                for edge in ("start", "end"):
                    if edge in turn:
                        _validate_finite_number(turn[edge], f"{where_turn} 的 {edge!r}",
                                                nonnegative=True)
                # 两个边只要存在，上面就已过 _validate_finite_number（非 bool 的有限
                # 数值），所以这里直接比。原先按 isinstance(…, int) 判，
                # {"start":5.0,"end":2.0} 这种浮点写法整个漏过去——注释里那句"值域
                # 一起封"就只对一半写法成立。
                if "start" in turn and "end" in turn and turn["end"] < turn["start"]:
                    raise ValueError(
                        f"{where_turn} 的 end={turn['end']} 小于 start="
                        f"{turn['start']}（轮次区间是 [start, end)）")
                if turn.get("speaker") is not None and not isinstance(turn["speaker"], str):
                    raise ValueError(
                        f"{where_turn} 的 'speaker' 必须是字符串"
                        f"（实际: {turn['speaker']!r}）")
        ss = sg.get("sentences")
        if not isinstance(ss, list) or not ss:
            raise ValueError(
                f"timing_manifest.json 的段落 '{sid}' 缺少非空 "
                f"'sentences' 列表（segments 分组渲染的数据源，"
                f"pipeline.py 产出格式）")
        # 段内句子与顶层 sentences 走同一份必需字段校验（只查
        # "非空列表"的话，段内缺 start_time 会在 gen_hyperframes/
        # 下游炸裸 KeyError，不指向真正缺的键）
        segment_seen = set()
        segment_prev = None
        for j, s in enumerate(ss):
            _check_sentence_fields(
                s, f"segments[{i}]（{sg.get('id', '?')}）.sentences[{j}]")
            if s["index"] not in seen_indices:
                raise ValueError(
                    f"timing_manifest.json 的段落 '{sg.get('id', '?')}' 引用了不存在的 sentence index {s['index']}")
            if s["index"] in segment_seen:
                raise ValueError(
                    f"timing_manifest.json 的段落 '{sg.get('id', '?')}' 内 sentence index 重复：{s['index']}")
            if s["index"] in assigned_indices:
                raise ValueError(
                    f"timing_manifest.json 的 sentence index {s['index']} 被多个段落重复引用")
            if (previous_assigned_index is not None
                    and s["index"] <= previous_assigned_index):
                raise ValueError(
                    f"timing_manifest.json 的段落 '{sg.get('id', '?')}' sentences "
                    f"必须按严格递增的原始句序排列（允许跳号，上一句 index 为 "
                    f"{previous_assigned_index}，实际 {s['index']}）")
            previous_assigned_index = s["index"]
            top_sentence = top_by_index[s["index"]]
            if s.get("text") != top_sentence.get("text"):
                raise ValueError(
                    f"timing_manifest.json 的段落 '{sg.get('id', '?')}' sentence "
                    f"index {s['index']} 的 text 与顶层 sentences 不一致")
            if abs(float(s["start_time"]) - float(top_sentence["start_time"])) > 1e-6 or \
               abs(float(s["duration"]) - float(top_sentence["duration"])) > 1e-6:
                raise ValueError(
                    f"timing_manifest.json 的段落 '{sg.get('id', '?')}' sentence "
                    f"index {s['index']} 的时间轴与顶层 sentences 不一致")
            if _sentence_render_fields(s) != _sentence_render_fields(top_sentence):
                raise ValueError(
                    f"timing_manifest.json 的段落 '{sg.get('id', '?')}' sentence "
                    f"index {s['index']} 的 speaker/onset/voiced 与顶层 sentences "
                    "（speaker/onset/voiced/words）不一致——这些字段会改变说话人标签、"
                    "字幕开口或卡拉OK进度")
            segment_seen.add(s["index"])
            assigned_indices.add(s["index"])
            start = float(s["start_time"])
            if segment_prev is not None and start + 1e-6 < segment_prev:
                raise ValueError(
                    f"timing_manifest.json 的段落 '{sg.get('id', '?')}' sentences 必须按 start_time 升序排列")
            segment_prev = start
        segment_start = float(ss[0]["start_time"])
        segment_end = float(ss[-1]["start_time"]) + float(ss[-1]["duration"])
        if previous_segment_end is not None and segment_start + 1e-6 < previous_segment_end:
            raise ValueError(
                f"timing_manifest.json 的 segments 顺序与时间轴不一致："
                f"'{sid}' 从 {segment_start:.3f}s 开始，但前一段结束于 "
                f"{previous_segment_end:.3f}s")
        previous_segment_end = segment_end
    missing_indices = seen_indices - assigned_indices
    if missing_indices:
        raise ValueError(
            "timing_manifest.json 的 segments 未覆盖全部顶层句子："
            f"缺少 index {sorted(missing_indices)}。每个句子必须恰好属于一个可视段落")
    return data


def load_timing_manifest(path):
    """读取并校验 timing_manifest.json（读取失败统一成带路径的 ValueError）。"""
    return validate_timing_manifest(read_json_file(path))
