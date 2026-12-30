#!/usr/bin/env python3
"""images.json 与媒体路径的契约。

坏路径会让 HTML 静默产出裂图，所以引用完整性在 load_images_json /
validate_images_json fail-fast；路径语义由 validate_relative_project_path 收口。
媒体类型判定（扩展名 → image/video/gif）也在这里，与 html_renderer 共用。
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _animate  # noqa: E402  编排块的形状（steps/params/bind）只有一份读法
from _svg_sanitize import (  # noqa: E402  SVG 净化与 URL/CSS 判据只有一份
    _CSS_COMMENT, _css_unescape, _is_external_href,
)
from _script_utils import read_json_file  # noqa: E402
from _segments import SID_RULE, is_valid_sid  # noqa: E402
from _path_morph import check_morphable  # noqa: E402
from _ease import validate_ease  # noqa: E402
from _cam_crop import CAM_ID  # noqa: E402  相机 id 只有一份，别在这里重写字面量
import _momentum  # noqa: E402  惯性档的红线只有一份，契约层与渲染端共用
import _drag  # noqa: E402  拖曳档的红线只有一份，契约层与渲染端共用
import _step  # noqa: E402  定格档的红线只有一份，契约层与渲染端共用
import _organic  # noqa: E402  有机档的红线只有一份，契约层与渲染端共用
import _trail  # noqa: E402  残影档的红线只有一份，契约层与渲染端共用
import _wave  # noqa: E402  波场档的红线与几何口径只有一份，契约层/渲染端/体检共用
import _flow  # noqa: E402  流线档的红线与曲线几何口径只有一份，契约层/渲染端/体检/接续共用
import _lens  # noqa: E402  透镜档的红线与折射场几何口径只有一份，契约层/渲染端/体检/接续共用
import _swarm  # noqa: E402  群集档的红线与邻域场几何口径只有一份，契约层/渲染端/体检/接续共用
from _validate import (_reject_unknown_keys,  # noqa: E402  未知键拦截（panes 分格也走同一份）
                       is_finite_number)  # noqa: E402  数值守卫的单一谓词（拒 NaN/Inf）


def validate_relative_project_path(src, where):
    """Reject absolute/traversal paths and normalize separator semantics."""
    if not isinstance(src, str) or not src.strip():
        raise ValueError(f"{where} 必须是非空字符串")
    norm = src.replace("\\", "/")
    if "\x00" in norm:
        raise ValueError(f"{where} 不得包含 NUL 字节")
    # 任何前导 "/" 都要显式拦：ntpath.isabs("/tmp/a") 返回 False（盘符缺省），
    # 下游 abspath 会解析到 <当前盘>:\tmp。
    if (os.path.isabs(norm) or norm.startswith("/")
            or re.match(r"^[A-Za-z]:/", norm)
            or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", norm)):
        raise ValueError(f"{where} 禁止使用绝对路径：{src!r}")
    depth = 0
    for part in (p for p in norm.split("/") if p not in ("", ".")):
        # Win32 路径规范化会剥掉每个组件的**尾部点与空格**：`.. `、`...`、
        # `.... ` 在 Windows 上都被解析成 `..`（Linux 下它们是普通目录名，
        # 所以只在 Windows 上逃得掉、本测试全绿会掩盖它）。按 Windows 口径归一
        # 后再比：合法文件名（`v1.` 归一为 `v1`）不受影响。
        if part.rstrip(" .") == ".." or (
                part.rstrip(" .") == "" and len(part) >= 2
                and set(part) <= {".", " "}):
            depth -= 1
            if depth < 0:
                raise ValueError(f"{where} 越过项目根目录：{src!r}")
        else:
            depth += 1
    return norm

# images.json 条目里渲染端**真正会读**的键。之外的键一律 warn 点名
# （`position`/`fit`/`alt` 这类凭空发明的写法不该被静默丢掉）。
# warn 只在预检（validate_images_json）打；html_renderer._normalize_images
# 要求入参已过本预检，不重复打。
# 并置对比（layout "compare"）每格的键集：只有两档补间与三项出处。刻意不给
# 播放/音频/type——两格都是静态图或 SVG（理由见 _check_pair）。
PANE_KEYS = ("animate", "source_url", "license", "attribution")

# 条目键集（封闭）。已删除的键**不在这里**——它们由 RETIRED_ENTRY_KEYS 单列，报错时
# 教作者现在该怎么表达同一件事（见 RETIRED_ENTRY_KEYS 与 unknown_media_keys 的提示）。
MEDIA_ENTRY_KEYS = frozenset({
    "src", "type", "poster", "loop", "muted", "autoplay", "playsinline",
    "source_url", "license", "attribution", "query", "provider",
    # animate：SVG 编排（见 _animate）。写了才净化内联成活 DOM；不写就是静图。
    # steps 一拍改写某个元素（target）或推一个参数（param），带 params/bind 时几何
    # 按参数逐帧重算。
    "animate",
    # carry：显式跨段接续开关（可选布尔）。不写 = 按结构自动判（同 src + 满幅 +
    # 有 animate 即接续）；false = 强制本页独立重演；true = 满足物理前提时强制接续。
    "carry",
    # panes：并置对比（layout "compare"）的两格声明（见 _check_pair）。
    "panes",
    # inline_svg：**内部键**，由 gen_hyperframes 净化后回填。进这个集合只为不被
    # unknown_media_keys 误报；用户手写会被 validate_images_json 直接拒（否则等于
    # 开了"绕过净化、把任意字符串塞进 DOM"的注入口）。
    "inline_svg",
    # 视频音轨四件套：前三个管响度与进出，media_start 管从第几秒起播。只对
    # video 成立，写在非 video 上按"写了不会生效"拒掉（口径同 animate）。
    # <video> 的音轨是唯一不经过 TTS 却混进成片的声音（见 html_renderer._media_html），
    # 没增益旋钮就等于原声压着口播一起播，且链上没有任何报错。
    "volume", "fade_in", "fade_out", "media_start",
    # duck：让路开关，默认开。volume 压整条轨的响度，duck 只压人声占住的频段。
    # 要原声当主体（采访、同期声）显式写 duck:false。
    "duck",
})

# Hyperframes 的音轨增益上限（+12dB），抄自官方 html-schema 契约，不另立数。
MEDIA_VOLUME_MAX = 3.98

# 关掉 muted 却没写 volume 时的默认增益（见 html_renderer._video_audio_attrs）。
# 0.25 是实测可听下沿（0.15~0.3 旁白仍清楚）；1.0 作默认等于默认交付一支旁白
# 被压住的片子。显式写 volume 就不再兜底。
MEDIA_DUCK_VOLUME = 0.25

# 取值范围：(下限, 上限, 文案)。None = 不封顶。"淡入比整段还长"不是取值越界，
# 而是与片段时长的关系，交给渲染端 warn。
_VIDEO_AUDIO_OPTS = {
    "volume": (0.0, MEDIA_VOLUME_MAX, "增益倍数，1 = 0 dB"),
    "fade_in": (0.0, None, "淡入秒数"),
    "fade_out": (0.0, None, "淡出秒数"),
    "media_start": (0.0, None, "从源片第几秒起播"),
}

# gif 与 image 同档（都走 <img>），单列只为让 images.json 能显式写 type:"gif"。
MEDIA_VIDEO_EXTS = {".mp4", ".webm", ".mov", ".avi", ".mkv"}


def is_svg_path(path):
    """这条路径是不是 SVG。四处（缺图探测/整页画布/renderer bare-media/animate）
    共用这一份：各写一遍 splitext 时，改了大小写规则只会改到其中一处，
    症状是"契约说能挂 animate、渲染端却不内联"。
    """
    return os.path.splitext(str(path).lower())[1] == ".svg"


def classify_media_path(path, explicit_type="auto"):
    """根据文件扩展名和显式 type 判断媒体类型。

    Returns:
        "video" | "image" | "gif"
    """
    if explicit_type != "auto":
        return explicit_type
    ext = os.path.splitext(path.lower())[1]
    if ext in MEDIA_VIDEO_EXTS:
        return "video"
    if ext == ".gif":
        return "gif"
    return "image"

# animate 的 target：单个 #id/.class 仍走最快路径；同时放行合法的 CSS 选择器
# （后代/子代 >、属性 []、伪类 :nth-child()/:is()、逗号列表等），因为渲染端统一
# 用 JSON 字符串字面量注入脚本（_js_json），选择器字符串不会逃逸进代码；作用域
# 仍由渲染端拼在最外层 `#img-{sid} ` 之内，内联 SVG 内部再经
# `rewrite_inline_svg_selector` 收进该 SVG 根节点。
# 禁的是会改 CSS 解析结构或引入外部请求的字符（`{}`、`;`、`<`、`url(`、
# `expression(`、控制字符）与超长串。裸标签/`*` 开头不收，统一从 `#`/`.`/`[` 起头。
_DIRECTOR_TARGET_RE = re.compile(r"^([#.])[A-Za-z_][A-Za-z0-9_-]*$")
_TARGET_MAX_CHARS = 200
_TARGET_FORBIDDEN_RE = re.compile(
    r"[{}<;\x00-\x1f]|url\s*\(|expression\s*\(|javascript\s*:", re.I)
_TARGET_START_RE = re.compile(r"^[#.\[]")


def is_valid_target_selector(sel):
    """target 是不是可安全拼进 GSAP/querySelector 的选择器（简单或复合均可）。"""
    return (isinstance(sel, str) and 0 < len(sel) <= _TARGET_MAX_CHARS
            and bool(_TARGET_START_RE.match(sel))
            and not _TARGET_FORBIDDEN_RE.search(sel)
            and sel == sel.strip())
_DIRECTOR_STEP_KEYS = frozenset({"at", "at_time", "target", "from", "to", "set",
                                 "draw", "morph", "count", "type", "momentum",
                                 "drag", "step", "organic", "trail", "wave", "flow", "lens",
                                 "swarm", "stagger", "duration", "ease",
                                 "delay", "repeat", "yoyo"})
# 写在 from/to/set **里面**的旋钮：一律拒，指回 step 级。理由是这些键渲染端会自己覆盖或
# 根本不读——`ease` 会被 step 级顶掉（写了等于没写），`duration`/`delay` 却会被 GSAP 真的
# 吃掉，于是补间实际跨度与门禁拿去判窗的那个数分家（`beat_positions` 只读 step 级）。
# 一处两个真源正是最坏形状：门禁的判词就成了谎话。
_PAYLOAD_CONTROL_KEYS = frozenset({"duration", "ease", "delay", "stagger",
                                   "repeat", "yoyo"})
# GSAP 的 attr 是"SVG 属性名 → 值"的集合（d / pathLength / cx …），与 CSS 通道
# 并列。这是**跨模块真源**：接续烘焙（`_stage_carry`）从这里导入同一个键名。修复
# 前两处各写一个 "attr" 字面量，只靠注释约定"两处必须指同一个东西"——但没有任何
# 机制 enforce；一旦分家，"契约层放行的形状"和"烘焙认得的形状"就不是一回事，症状
# 是跨段接续页第 0 帧就坏且生成期零报错。跨模块相等由
# `tests/test_shared_geometry.py` 钉住。
ATTR_KEY = "attr"

# GSAP 的 attr 通道会绕过 SVG 净化器，直接对净化后的活 DOM 调 setAttribute。
# 因此这里必须再收一次口：属性名只收 SVG 的安全白名单（外加 data-*/aria-*），
# 值里的 url() 只允许内部片段。href/xlink:href/style/on* 一律不进——它们要么能
# 导航执行脚本，要么能重新引入净化器已经剥掉的外链 CSS。
_SVG_ATTR_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")
_SVG_DATA_ATTR_RE = re.compile(r"^(?:data|aria)-[A-Za-z_][A-Za-z0-9_.-]*$")
_SAFE_SVG_ATTRS = frozenset({
    # 结构 / 文本
    "id", "class", "role", "tabindex", "lang", "dir",
    "viewBox", "preserveAspectRatio", "version", "baseProfile",
    "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry",
    "width", "height", "d", "points", "pathLength", "dx", "dy", "rotate",
    "textLength", "lengthAdjust",
    # 呈现属性（动画里最常用的 fill/stroke/opacity/transform 都在这里）
    "transform", "opacity", "fill", "fill-opacity", "fill-rule",
    "stroke", "stroke-width", "stroke-opacity", "stroke-dasharray",
    "stroke-dashoffset", "stroke-linecap", "stroke-linejoin",
    "stroke-miterlimit", "color", "display", "visibility", "overflow",
    "clip", "clip-path", "clip-rule", "mask", "filter", "cursor",
    "marker-start", "marker-mid", "marker-end", "marker",
    "stop-color", "stop-opacity", "flood-color", "flood-opacity",
    "lighting-color", "color-interpolation", "color-interpolation-filters",
    "color-profile", "color-rendering", "image-rendering", "shape-rendering",
    "text-rendering", "paint-order", "vector-effect", "pointer-events",
    "font-family", "font-size", "font-size-adjust", "font-stretch",
    "font-style", "font-variant", "font-weight", "text-anchor",
    "text-decoration", "letter-spacing", "word-spacing", "kerning",
    "dominant-baseline", "alignment-baseline", "baseline-shift",
    "direction", "unicode-bidi", "writing-mode", "glyph-orientation-horizontal",
    "glyph-orientation-vertical",
    # 渐变 / 图案 / 标记 / 裁剪与滤镜的常用几何
    "gradientUnits", "gradientTransform", "spreadMethod", "offset", "fx", "fy", "fr",
    "patternUnits", "patternContentUnits", "patternTransform",
    "markerUnits", "markerWidth", "markerHeight", "refX", "refY", "orient",
    "clipPathUnits", "maskUnits", "maskContentUnits",
    "filterUnits", "primitiveUnits", "in", "in2", "result", "type", "mode",
    "operator", "values", "k1", "k2", "k3", "k4", "radius", "stdDeviation",
    "baseFrequency", "numOctaves", "seed", "scale", "xChannelSelector",
    "yChannelSelector", "edgeMode", "kernelMatrix", "divisor", "bias",
    "targetX", "targetY", "preserveAlpha", "surfaceScale", "diffuseConstant",
    "specularConstant", "specularExponent", "limitingConeAngle", "azimuth",
    "elevation", "z", "pointsAtX", "pointsAtY", "pointsAtZ",
})
_FORBIDDEN_SVG_ATTRS = frozenset({
    "href", "src", "style", "action", "formaction", "cite", "background",
    "longdesc", "poster", "data", "codebase", "classid", "profile", "usemap",
    "manifest", "icon", "ping", "srcdoc", "xmlns",
})
_CSS_URL_RE = re.compile(r"url\s*\(", re.I)
_CSS_URL_CALL_RE = re.compile(
    r"url\s*\(\s*(['\"]?)(.*?)\1\s*\)", re.I | re.S)
_CSS_FRAGMENT_RE = re.compile(r"^#[A-Za-z_][A-Za-z0-9_.:-]*$")
_CSS_DANGER_RE = re.compile(
    r"@\s*import|expression\s*\(|javascript\s*:|behavior\s*:|-moz-binding\s*:",
    re.I)
_CSS_EMBEDDED_URL_RE = re.compile(
    r"(?:^|[\s(\"',=])(?:[a-z][a-z0-9+.-]*:|//)", re.I)
# 非 attr 的 GSAP 通道最终都落到 CSS/DOM。id/class 会覆盖净化时加上的命名空间
# 身份（后续 step 与跨段接续都按它找元素）；其余键则直接改写 DOM、导航或内联样式。
# 大小写不敏感：浏览器/DOM 对这些名字按小写处理，不能靠 "ID" 绕过。
_FORBIDDEN_TWEEN_CSS_KEYS = frozenset({
    "id", "class", "innerhtml", "outerhtml", "textcontent", "innertext",
    "value", "href", "src", "style",
})
_SVG_URL_ATTRS = frozenset({
    "fill", "stroke", "filter", "clip-path", "mask", "marker-start",
    "marker-mid", "marker-end", "marker", "cursor", "color-profile",
})


def validate_svg_attr_name(name, where):
    """animate 的 ``attr`` 只允许安全 SVG 属性名。

    白名单而不是“只挡 on*”：净化后的 SVG 已是同源活 DOM，href/style 这类名字
    本身就能重新打开脚本导航或外链 CSS 的面。data-*/aria-* 是惰性元数据，按
    合法 XML 属性名放行。
    """
    if not isinstance(name, str) or not _SVG_ATTR_NAME_RE.fullmatch(name):
        raise ValueError(f"{where} 的属性名 {name!r} 不合法——只收 SVG 属性名")
    lower = name.lower()
    if (lower.startswith("on") or lower in _FORBIDDEN_SVG_ATTRS
            or lower.startswith("xmlns")):
        raise ValueError(
            f"{where} 含不安全属性 {name!r}——animate 的 attr 不接受 href/style/"
            "on* 等可执行或可导航属性")
    if name in _SAFE_SVG_ATTRS or _SVG_DATA_ATTR_RE.fullmatch(name):
        return name
    raise ValueError(
        f"{where} 含不支持的 SVG 属性 {name!r}——只收几何/呈现属性与 "
        "data-*/aria-* 元数据")


def _validate_svg_attr_text(name, value, where):
    """attr 字符串值里的 CSS/URL 安全闸门。

    先按 CSS 规则还原转义并剥注释，避免 ``\\68 ttps://`` / ``u/**/rl(...)`` 之类
    在浏览器眼里成立、在正则眼里不存在的绕过。url() 只留内部片段引用（渐变、
    滤镜、mask 都靠它），外链、协议相对与 file:/data:/javascript: 一律拒。
    """
    decoded = _CSS_COMMENT.sub("", _css_unescape(value))
    if "\x00" in decoded:
        raise ValueError(f"{where} 不得包含 NUL 字节")
    if _CSS_DANGER_RE.search(decoded):
        raise ValueError(f"{where} 含不安全 CSS（@import/expression/behavior）")
    if _CSS_URL_RE.search(decoded):
        calls = list(_CSS_URL_CALL_RE.finditer(decoded))
        for match in calls:
            target = match.group(2).strip()
            if not _CSS_FRAGMENT_RE.fullmatch(target):
                raise ValueError(
                    f"{where} 的 url() 只允许内部片段引用（如 url(#gradient)），"
                    f"实际: {value!r}")
        # finditer 可能漏掉未闭合或嵌套写法；只要 url( 的个数与完整调用数不同，
        # 就按无法证明安全拒收，不猜浏览器会怎么解析。
        if len(calls) != len(_CSS_URL_RE.findall(decoded)):
            raise ValueError(f"{where} 含无法解析的 url()，实际: {value!r}")
    if name in _SVG_URL_ATTRS and _is_external_href(decoded):
        raise ValueError(f"{where} 含外部或脚本 URL，实际: {value!r}")


def _validate_tween_css_value(value, where):
    """非 attr 通道的 CSS 字符串闸门（含数组里的每一项）。

    与 attr 共用转义/注释归一和 url() 判据，但这里连裸的外部 URL 也拒：
    这些值会被 GSAP 写进 style，`https://…` / `//…` 不能只等 url() 包裹才拦。
    """
    if isinstance(value, str):
        _validate_svg_attr_text(None, value, where)
        decoded = _CSS_COMMENT.sub("", _css_unescape(value))
        if _is_external_href(decoded) or _CSS_EMBEDDED_URL_RE.search(decoded):
            raise ValueError(f"{where} 含外部或脚本 URL，实际: {value!r}")
        return
    if isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            _validate_tween_css_value(item, f"{where}[{i}]")


def _validate_svg_attr_value(name, value, where):
    if isinstance(value, str):
        _validate_svg_attr_text(name, value, where)
        return
    if isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            _validate_svg_attr_value(name, item, f"{where}[{i}]")
        return
    if isinstance(value, dict):
        raise ValueError(f"{where} 必须是标量或数组（实际: {type(value).__name__}）")


def validate_svg_attr_map(attrs, where):
    """校验并原样返回 GSAP ``attr`` 映射（契约层与渲染端共用）。"""
    if not isinstance(attrs, dict):
        raise ValueError(f"{where} 必须是对象（SVG 属性名 → 值）")
    clash = sorted(_PAYLOAD_CONTROL_KEYS & set(attrs))
    if clash:
        raise ValueError(
            f"{where} 里写了 {clash}——这些旋钮只在 step 级有定义，"
            "放在补间变量里要么被渲染端覆盖、要么让补间的真实跨度与门禁算的"
            "那个数分家。把它们提到这一 step 上")
    for name, value in attrs.items():
        validate_svg_attr_name(name, f"{where} 的 {name!r}")
        _validate_tween_leaf(value, f"{where} 的 {name!r}")
        _validate_svg_attr_value(name, value, f"{where} 的 {name!r}")
    return attrs

# 「保留裸 repeat:-1 不折算」开关：与 `_ease.allow_extra` 同一个形状，只由
# `gen_hyperframes --allow-infinite-loop`（预览档）在进程内打开。契约层默认放行 `-1`，
# 生成期再按页可见窗口折成有限遍，避免裸 `-1` 把 GSAP 总时长撑成 1e10 量级而毁掉
# 按时刻取帧。开关只活在当前进程，绝不落进产物。
_ALLOW_INFINITE = {"on": False}


def allow_infinite_loop(on=True):
    """开/关「保留裸 repeat:-1 不折叠」的预览宽松档（默认关 = 生成期自动折有限遍）。"""
    _ALLOW_INFINITE["on"] = bool(on)


def raw_infinite_allowed():
    """当前进程是否要求保留裸 repeat:-1（仅预览档 --allow-infinite-loop 打开）。"""
    return bool(_ALLOW_INFINITE["on"])


# at_time 的相对写法：以 "+0.5" / "-0.2" 出现，含义是"上一条 beat 结束之后再过
# 这么多秒"（首条则从段落音频起点算）。让整页画布的自由时间线能顺次链接节奏，
# 不必每步手算绝对秒——重配音后绝对秒会整体漂移，相对链则跟着上一条走。
_RELATIVE_AT_TIME_RE = re.compile(r"^[+-]\d+(?:\.\d+)?$")


def _validate_tween_vars(vars_, where):
    """GSAP 补间变量：禁回调/控制旋钮，并收紧非 attr 的 CSS/DOM 通道。

    这些字典会被 json.dumps 注入内联脚本：JSON 转义挡住了字符串注入，但 on*
    回调键等于在渲染页里执行任意 JS，一律不收。允许嵌套 dict（attr:{}），逐层
    校验叶子是标量。attr 走 SVG 属性白名单；其余键会被 GSAP 写进 style，不能
    覆盖 id/class 等命名空间身份，字符串也只收无外部 URL 的 CSS 安全值。

    控制旋钮（_PAYLOAD_CONTROL_KEYS）必须在这一层判：调用点只认顶层，
    `{"to": {"attr": {"duration": 2}}}` 会漏过去。
    """
    if not isinstance(vars_, dict):
        raise ValueError(f"{where} 必须是对象（GSAP 补间变量）")
    clash = sorted(_PAYLOAD_CONTROL_KEYS & set(vars_))
    if clash:
        raise ValueError(
            f"{where} 里写了 {clash}——这些旋钮只在 step 级有定义，"
            "放在补间变量里要么被渲染端覆盖、要么让补间的真实跨度与门禁算的"
            "那个数分家。把它们提到这一 step 上")
    for k, v in vars_.items():
        if not isinstance(k, str) or not k.strip():
            raise ValueError(f"{where} 的键必须是非空字符串（实际: {k!r}）")
        if k.lower().startswith("on"):
            raise ValueError(
                f"{where} 含回调键 {k!r}——animate 只接受可序列化的补间属性，"
                "不接受 onStart/onUpdate/onComplete 这类回调（信源不可信，"
                "回调等于在渲染页执行任意逻辑）")
        if k.lower() in _FORBIDDEN_TWEEN_CSS_KEYS:
            raise ValueError(
                f"{where} 含不安全 CSS/DOM 键 {k!r}——非 attr 通道不接受会覆盖"
                "命名空间 SVG 身份或改写 DOM/导航的 id、class、href、style 等键")
        if k == ATTR_KEY:
            # GSAP 的 attr 是"SVG 属性名 → 值"的一集合。标量与数组在渲染端不报错
            # （补间静默无效），真正的坏在跨段接续：烘焙 _settle_payload 只认 dict，
            # 非 dict 掉进 CSS 通道，把 style="attr:5" 写死在下一页的起始画面上——
            # 本页看着没事，接续页第 0 帧就是坏的。
            if not isinstance(v, dict):
                raise ValueError(
                    f"{where} 的 'attr' 必须是对象（SVG 属性名 → 值，如 "
                    f"{{\"d\": \"M0 0L1 1\"}}）（实际: {v!r}）——非对象写法不会当场报错，"
                    "只会在跨段接续的烘焙里被当成 CSS 属性写进 style，"
                    "让下一页的起始画面从第一帧就是坏的")
            validate_svg_attr_map(v, f"{where} 的 'attr'")
            continue
        _validate_tween_leaf(v, f"{where} 的 {k!r}")
        _validate_tween_css_value(v, f"{where} 的 {k!r}")


def _validate_tween_leaf(v, where):
    if v is None or isinstance(v, (bool, str)):
        return
    if isinstance(v, (int, float)):
        # 补间变量会经 json.dumps 注入内联脚本。Python 的 json.dumps 默认把
        # NaN / Infinity 写成裸字面量（不是合法 JSON，浏览器 JSON.parse 直接抛
        # SyntaxError），把 10**400 写成 401 位整数（JS 读成 Infinity）。三者
        # 在生成期都不报错：成片里只是这一拍没动，门禁全绿、日志一声不吭。
        # `_validate_count` 早就用 is_finite_number 挡了这一条，这里必须走同一
        # 个谓词——补间变量是每一拍的主载荷，守卫漏在这里等于没守。
        if not is_finite_number(v):
            raise ValueError(
                f"{where} 的值必须是有限数（NaN / Infinity / 大到 float 装不下的"
                f"整数会被 json.dumps 写成非法 JSON 或 Infinity，浏览器整条补间"
                f"丢弃、成片静默没动画；实际: {v!r}）")
        return
    if isinstance(v, dict):
        _validate_tween_vars(v, where)  # 递归：键同样禁 on*
        return
    if isinstance(v, (list, tuple)):
        for item in v:
            _validate_tween_leaf(item, where)
        return
    raise ValueError(f"{where} 的值必须是 JSON 标量/数组/对象（实际: {type(v).__name__}）")


def _validate_morph(morph, where):
    """编排步骤的 morph：一条同拓扑 path 的形变（from→to 只换坐标）。

    同拓扑（命令字母序列 + 每条数值个数一致）在契约层就拦，别等生成期。核见
    _path_morph。
    """
    if not isinstance(morph, dict):
        raise ValueError(f"{where} 必须是对象 {{\"from\": path_d, \"to\": path_d}}（实际: {type(morph).__name__}）")
    unknown = set(morph) - {"from", "to"}
    if unknown:
        raise ValueError(f"{where} 含未知键 {sorted(unknown)}——只认 'from' / 'to'")
    for nm in ("from", "to"):
        v = morph.get(nm)
        if not isinstance(v, str) or not v.strip():
            raise ValueError(f"{where} 的 {nm} 必须是非空字符串 path d（实际: {v!r}）")
    check_morphable(morph["from"], morph["to"])
    return morph


def _validate_count(count, where):
    """编排步骤的 count：一个 <text> 的数字滚动（from→to 随时间缓动）。

    渲染端展开成"代理对象补间 + onUpdate 写 textContent"——那个 onUpdate 是我们
    生成的，不是信源塞进来的回调。除 to 外全可选：decimals 控制小数位，
    prefix/suffix 裹数字，odometer 决定高位是否滚过去。

    `odometer` 是"进位档"：缺省（false）每个数字同时滚，高位从 0 往上爬；
    打开后低位先自己滚满一轮，进位那一下才把高位推进一格（里程表）。缺省的写法
    在 `9→10` 上是"0 变成 1、个位 9 滑到 0"，读作两个独立变化；真机取帧见过
    "本月 9% → 10%"那半秒像误帧。
    """
    if not isinstance(count, dict):
        raise ValueError(f"{where} 必须是对象 {{\"to\": 数字, ...}}（实际: {type(count).__name__}）")
    unknown = set(count) - {"to", "from", "decimals", "prefix", "suffix", "odometer"}
    if unknown:
        raise ValueError(f"{where} 含未知键 {sorted(unknown)}——只认 to / from / decimals / "
                         "prefix / suffix / odometer")
    for nm in ("to", "from"):
        if nm in count:
            v = count[nm]
            if not is_finite_number(v):
                raise ValueError(f"{where} 的 {nm} 必须是数字且有限"
                                 f"（NaN/Infinity 写进补间，浏览器会整条丢弃，实际: {v!r}）")
    if "to" not in count:
        raise ValueError(f"{where} 必须有 to（滚动到的目标值）")
    dec = count.get("decimals", 0)
    if isinstance(dec, bool) or not isinstance(dec, int) or not 0 <= dec <= 10:
        raise ValueError(f"{where} 的 decimals 必须是 0–10 的整数（实际: {dec!r}）")
    for nm in ("prefix", "suffix"):
        v = count.get(nm)
        if v is not None and not isinstance(v, str):
            raise ValueError(f"{where} 的 {nm} 必须是字符串（实际: {v!r}）")
    odo = count.get("odometer")
    if odo is not None and not isinstance(odo, bool):
        raise ValueError(f"{where} 的 odometer 必须是 JSON 布尔 true/false（实际: {odo!r}）")
    return count


# type 的切分档。白名单是唯一真源：渲染端按它分岔、文档照抄这份口径。
# - `char`：一次一个字符（缺省，也是 `type:{}` 的写法）；
# - `word`：一次一个语义单元——拉丁词整词、CJK 两字一组、空白与标点附着到前一组。
#   逐字时观众数得出字数（见 look.md「动画：实现要点」），按单元跳格读起来是
#   "一组一组念出来"，字多的句子尤其明显。
TYPE_CHUNKS = ("char", "word")

# 解码式揭示的噪声字母表：唯一真源，渲染端与文档都从这里取，不各抄一份。
# 分宽/窄两栏是因为中文稿里一个 CJK 字占一个全角，换成半角 ASCII 会让行宽在
# 解码途中收缩、落定时又撑回去——"字还没定，整行先抖"。宽栏用全角汉字数字
# （码点 ≥ 0x2e80，与渲染端判定同一条线），读作"读数还没定下来"；窄栏用半角
# 大写字母数字。两栏都不含引号、反斜杠、尖括号与 &：这段串要原样嵌进 JS
# 字符串字面量，多一条转义规则就是一处静默失效（见 references/decode.md）。
TYPE_DECODE_NARROW = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
TYPE_DECODE_WIDE = "〇一二三四五六七八九"


def _validate_type(typ, where):
    """编排步骤的 type：把 <text> 里现成的整段文本按进度写回。

    正文取自那条 <text>（运行时读 textContent），节奏走 step 级 duration/ease。
    两个可选键各管一件事：`chunk` 管"一次写回多少"（char / word），`decode` 把
    "从空串渐长"换成"整行先在场、逐格锁定成真字"（见 references/decode.md）。
    """
    if not isinstance(typ, dict):
        raise ValueError(f"{where} 必须是对象 {{}} / {{\"chunk\": …}} / {{\"decode\": true}}"
                         f"（节奏用 step 级 duration/ease 调；实际: {type(typ).__name__}）")
    unknown = set(typ) - {"chunk", "decode"}
    if unknown:
        raise ValueError(f"{where} 含未知键 {sorted(unknown)}——只认 chunk / decode"
                         "（字数取自 <text> 本身，快慢用 duration/ease）")
    chunk = typ.get("chunk", "char")
    if chunk not in TYPE_CHUNKS:
        raise ValueError(f"{where} 的 chunk 只能是 "
                         + " / ".join(json.dumps(c) for c in TYPE_CHUNKS)
                         + f"（实际: {chunk!r}）")
    dec = typ.get("decode", False)
    if isinstance(dec, dict):
        unknown = set(dec) - {"from"}
        if unknown:
            raise ValueError(f"{where} 的 decode 含未知键 {sorted(unknown)}——只认 from")
        if "from" not in dec:
            raise ValueError(f"{where} 的 decode 写成对象就得给 from——空对象与 "
                             "true 只差一个写法，不该读成两种意思")
        anchor = dec["from"]
        if anchor not in STAGGER_ANCHORS:
            raise ValueError(f"{where} 的 decode.from 只能是 "
                             + " / ".join(json.dumps(a) for a in STAGGER_ANCHORS)
                             + f"（实际: {anchor!r}）——锚点只有这一份白名单，"
                               "与 stagger.from 同源（见 references/stagger.md）")
    elif not isinstance(dec, bool):
        raise ValueError(f"{where} 的 decode 必须是 JSON 布尔 true/false 或 "
                         f'{{"from": …}}（实际: {dec!r}）')
    return typ


# 错峰的四枚**具名锚点**（GSAP `stagger.from` 的字符串档）。白名单是唯一真源：
# 消费侧（html_renderer 透传给 GSAP）与文档都从这里取，不各抄一份字面量。
STAGGER_ANCHORS = ("start", "center", "end", "edges")


def _validate_stagger(stagger, where):
    """编排步骤的 stagger：一条 step 命中一组元素时，逐个之间的时间间隔。

    收数字（每个间隔秒数）或对象（GSAP stagger 配置：each/amount/from/grid/ease）。
    值走标量/数组校验、禁 on*。

    三处**只透传不校验**曾经各自静默失效，全部按实测钉在这里（口径是钉固
    gsap@3.14.2 的 `gsap.utils.distribute`，见 tests/test_motion_design.py
    `StaggerAnchor`）：

    1. `from` 写错一个字母就静默退化成读序。实测 `from:"middle"` 不报错——
       `distribute` 对认不出的字符串取 `0`，逐项延迟与 `start` 逐个相等。作者以为
       "从中间展开"，成片里那组元素照旧从左扫到右，而这一层恰恰是唯一决定
       "先看哪个"的旋钮。
    2. `each` 与 `amount` 并写时 GSAP **只认 each**，`amount`（整组窗口）被丢掉。
       5 项时两者收尾都是 0.4s、看不出破绽；12 项就变成 1.1s——"这一页揭示多久"
       被项数决定了；窗口必须按整组给，不能由 `each` 隐含推出。
    3. `from` 收小数会让**相邻两项落在同一帧**出发，整组窗口同时被压短。
       实测 n=5、W=0.4：`from:1.5` → [0.2, 0, 0, 0.2, 0.4]，第 2、3 项同时起。
       读出来是「一次两根」，而作者写的是"逐个错峰"。整数坐标没有这层含义，
       所以小数直接拒收（报错文案给出「改成整数或锚点名」）。

    **数字 `from` 不是项号**：GSAP 把它当二维**网格坐标**，单行时第 i 项的距离
    是 `|i − from|`，分母是 `(n−1) − from`——所以它不只改起点，还把整组窗口
    压短。n=5、`from:1` 实测 → [0.1333, 0, 0.1333, 0.2667, 0.4]：第 2 项先动、
    其余按 1/3、2/3 铺开，窗口只剩 0.3。"从某一项往外扩散、又保住整窗"要的是
    `from:"center"` 或把该项排到中位，不是写数字。文档必须按网格坐标解释它。
    """
    if not isinstance(stagger, dict):
        if not is_finite_number(stagger):
            raise ValueError(f"{where} 必须是数字（每个间隔秒）或对象（GSAP stagger 配置）"
                             f"，且数字必须有限（NaN/Infinity 不算数；实际: {stagger!r}）")
        if stagger < 0:
            raise ValueError(f"{where} 为数字时必须 ≥0（实际: {stagger!r}）")
        return stagger
    unknown = set(stagger) - {"each", "amount", "from", "grid", "ease"}
    if unknown:
        raise ValueError(f"{where} 含未知键 {sorted(unknown)}"
                         "——只认 each / amount / from / grid / ease")
    if "each" in stagger and "amount" in stagger:
        raise ValueError(
            f"{where} 同时写了 each 与 amount——这是两套口径（每项步长 / 整组窗口），"
            "GSAP 只认 each、amount 被静默丢掉：项数一多，揭示跨度就跟着项数长"
            "（5 项都是 0.4s，12 项变成 1.1s），而作者以为自己钉死了窗口。"
            "要窗口就只写 amount，要每项步长就只写 each")
    for k, v in stagger.items():
        if k == "grid":
            if (not isinstance(v, (list, tuple)) or len(v) != 2
                    or any(isinstance(x, bool) or not isinstance(x, int) or x < 1 for x in v)):
                raise ValueError(f"{where} 的 grid 必须是两个 ≥1 的整数 [列, 行]（实际: {v!r}）")
        elif k == "from":
            if isinstance(v, str):
                if v not in STAGGER_ANCHORS:
                    raise ValueError(
                        f"{where} 的 from={v!r} 不是可用的锚点——只认 "
                        f"{' / '.join(STAGGER_ANCHORS)}（读序 / 中心 / 末项 / 两端），"
                        "或一个 ≥0 的整数网格坐标。拼错的锚点 GSAP **不报错**，"
                        "直接按读序排：成片里那组元素照旧从头到尾，与作者写的"
                        "「从中间展开」相反")
            elif not is_finite_number(v):
                raise ValueError(f"{where} 的 from 必须是锚点名或 ≥0 的整数网格坐标"
                                 f"（NaN/Infinity 不算数；实际: {v!r}）")
            elif float(v) != int(v):
                raise ValueError(
                    f"{where} 的 from={v!r} 必须写成整数：GSAP 拿它当网格坐标，"
                    "小数会让相邻两项落在同一帧出发（实测 5 项、from:1.5 → "
                    "[0.2, 0, 0, 0.2, 0.4]），读出来是「一次两根」，而作者写的是"
                    "逐个错峰。逐项错峰请用整数坐标或 "
                    f"{' / '.join(STAGGER_ANCHORS)}")
            elif v < 0:
                raise ValueError(
                    f"{where} 的 from={v!r} 不能为负——GSAP 把负坐标夹回起点，"
                    "成片里与不写 from 完全一样（静默失效）")
        elif k == "ease":
            validate_ease(v, f"{where} 的 ease")
        else:  # each / amount
            if not is_finite_number(v) or v < 0:
                raise ValueError(f"{where} 的 {k} 必须是 ≥0 的有限数字"
                                 f"（NaN/Infinity 不算数；实际: {v!r}）")
    return stagger


def _validate_repeat_yoyo(step, where):
    """repeat / yoyo 的取值判据——**唯一真源**。

    images.json 的 `animate.steps[]` 与 canvas_kit 的 spec 元素共用这一份（各自
    只另加上下文约束）。两处各写一遍会在改判据那天分家：一处放行、一处拒收，
    报错文案还一模一样。

    repeat 只收整数：GSAP 吃 0.5 这种半遍，而跨段接续与出画自查都要说"最后停在
    哪一头"，半遍收尾在两者里都是猜。

    `repeat:-1` **契约层放行**，由生成期 `fold_infinite_repeats`（`_timeline.py`）
    按该页可见窗口折算成有限遍数后再交给渲染端——作者写「一直循环到翻页」即可，
    不必手算片长除周期；GSAP 不会收到 `-1`，时间线总长也仍是真实量级（1e10
    会毁掉 seek / 进度条 / 按时刻取帧）。只有显式开预览宽松档（`_ALLOW_INFINITE`）
    才不折算，让作者直接看裸无限循环的手感。
    """
    if "repeat" in step:
        v = step["repeat"]
        if isinstance(v, bool) or not isinstance(v, int) or v < -1:
            raise ValueError(f"{where} 的 repeat 必须是 ≥-1 的整数（-1=循环到本页结束，"
                             f"0=只演一遍；实际: {v!r}）")
    if "yoyo" in step:
        if not isinstance(step["yoyo"], bool):
            raise ValueError(f"{where} 的 yoyo 必须是 JSON 布尔 true/false"
                             f"（实际: {step['yoyo']!r}）")
        # 只在 yoyo 真的开着时要求 repeat：显式写 `yoyo:false` 是合法且与缺省
        # 等价的写法，按"键存在"问就会把一句没问题的声明判成错。
        if step["yoyo"] and not step.get("repeat"):
            raise ValueError(f"{where} 写了 yoyo 但 repeat 缺省或 0——只演一遍时 GSAP "
                             "根本不会回头。要来回就写 repeat:1（奇数遍收尾在 to，"
                             "偶数遍收尾回起点）")


# ── 一步里的「独立演」规格表 ────────────────────────────────────────────
# 每个档都自己负责整段位移 / 形变，所以一步里只能出现一种；它们都是生成期
# 采样或运行期自管的完整时间线，也不该再叠 stagger / repeat / ease / 相机层。
# 旧实现把同一条规则按档抄了十几遍，禁止清单逐轮漂移（flow 那份甚至把自己
# 列进禁止项），每加一档要在六处各补一行，漏一处就是「写了却静默不起作用」。
# 这里收成一张表：规则只有一份，报错列的是这一步**实际写了什么**。
#
# no_stagger / no_repeat / no_ease / no_cam = 该档拒绝的拍级旋钮 / target
# first      = validate 返回值里「首元素必须等于 target」的字段名
# no_self_in = 该成员列表不得含 target（trail 的影子不能是主体自己）
# no_cam_in  = 该成员列表不得含 #cam
_SOLO_SPECS = (
    dict(key="type", validate=_validate_type, reason="逐字揭示",
         no_stagger=False, no_repeat=False, no_ease=False, no_cam=False,
         first=None, no_self_in=None, no_cam_in=None),
    dict(key="count", validate=_validate_count, reason="数字滚动",
         no_stagger=False, no_repeat=False, no_ease=False, no_cam=False,
         first=None, no_self_in=None, no_cam_in=None),
    dict(key="morph", validate=_validate_morph, reason="path 形变",
         no_stagger=False, no_repeat=False, no_ease=False, no_cam=False,
         first=None, no_self_in=None, no_cam_in=None),
    dict(key="momentum", validate=_momentum.validate,
         reason="三段编排是一条拍的连续时间线",
         no_stagger=True, no_repeat=True, no_ease=True, no_cam=True,
         first=None, no_self_in=None, no_cam_in=None),
    dict(key="drag", validate=_drag.validate,
         reason="链序写在 chain 里、相位由 lag 定",
         no_stagger=True, no_repeat=True, no_ease=True, no_cam=True,
         first="chain", no_self_in=None, no_cam_in="chain"),
    dict(key="step", validate=_step.validate, reason="唯帧网格由 every 定",
         no_stagger=True, no_repeat=True, no_ease=True, no_cam=True,
         first=None, no_self_in=None, no_cam_in=None),
    dict(key="organic", validate=_organic.validate,
         reason="一条拍是一条连续的准周期轨迹",
         no_stagger=True, no_repeat=True, no_ease=True, no_cam=True,
         first=None, no_self_in=None, no_cam_in=None),
    dict(key="trail", validate=_trail.validate,
         reason="层序写在 ghosts 里、滞后由 lag 定",
         no_stagger=True, no_repeat=True, no_ease=True, no_cam=True,
         first=None, no_self_in="ghosts", no_cam_in="ghosts"),
    dict(key="wave", validate=_wave.validate, reason="波前由几何距离量出来",
         no_stagger=True, no_repeat=True, no_ease=True, no_cam=True,
         first="cells", no_self_in=None, no_cam_in=None),
    dict(key="flow", validate=_flow.validate, reason="各元素的起跑弧长由投影算出",
         no_stagger=True, no_repeat=True, no_ease=True, no_cam=True,
         first="riders", no_self_in=None, no_cam_in=None),
    dict(key="lens", validate=_lens.validate,
         reason="折射幅度由元素到场心的瞬时距离量出来",
         no_stagger=True, no_repeat=True, no_ease=True, no_cam=True,
         first="cells", no_self_in=None, no_cam_in=None),
    dict(key="swarm", validate=_swarm.validate,
         reason="邻域方向由全体元素的相对位置一次算出",
         no_stagger=True, no_repeat=True, no_ease=True, no_cam=True,
         first="cells", no_self_in=None, no_cam_in=None),
)
_SOLO_SPEC_BY_KEY = {s["key"]: s for s in _SOLO_SPECS}


def _validate_steps(key, block, what="steps"):
    """校验一组 steps（`animate` 与 `canvas_kit` 的 spec 共用同一套语法）。

    `what` 只换报错里的名字；判据只有这一份——锚点、target、互斥规则各写一遍
    就是下一处漂移的起点。
    """
    if not isinstance(block, dict):
        raise ValueError(f"images.json 的 '{key}' 的 {what} 必须是对象")
    unknown = set(block) - {"steps"}
    if unknown:
        raise ValueError(
            f"images.json 的 '{key}' 的 {what} 含未知键 {sorted(unknown)}——只认 'steps'")
    steps = block.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError(
            f"images.json 的 '{key}' 的 {what}.steps 必须是非空数组"
            "（每一步 = 在某句旁白时对某个 SVG 元素补间）")
    for i, step in enumerate(steps):
        where = f"images.json 的 '{key}' 的 {what}.steps[{i}]"
        if not isinstance(step, dict):
            raise ValueError(f"{where} 必须是对象")
        unknown = set(step) - _DIRECTOR_STEP_KEYS
        if unknown:
            raise ValueError(f"{where} 含未知键 {sorted(unknown)}——只认 "
                             f"{sorted(_DIRECTOR_STEP_KEYS)}")
        # 锚点二选一：at（句序）或 at_time（段落绝对秒）。两者都写或都不写都是歧义，
        # 一律拒。at_time 让导演档脱离"句子分桶"：整页画布的自由编排可以直接按秒排
        # 补间，不必迁就旁白句边界（见 references/motion.md「拍级键」）。
        has_at, has_time = "at" in step, "at_time" in step
        if has_at == has_time:
            raise ValueError(
                f"{where} 的锚点必须是 at / at_time 二选一："
                "at=该段第几句旁白（0 基，小数=句内偏移，如 1.5=第 2 句念到一半），"
                "at_time=从该段音频起点的绝对秒数（旁白无关的自由时间线）"
                f"（实际: 写了 {sorted(k for k in ('at', 'at_time') if k in step) or '两者皆无'}）")
        if has_at:
            at = step["at"]
            if not is_finite_number(at) or at < 0:
                raise ValueError(
                    f"{where} 的 at 必须是非负数（该段内第几句旁白，0 基；小数=句内偏移，"
                    f"如 1.5=第 2 句念到一半；NaN/Infinity 不算数）（实际: {at!r}）")
        else:
            at_time = step["at_time"]
            # 绝对秒（数字，≥0）或相对链（字符串 "+0.5"/"-0.2" = 上一条 beat 结束后
            # 再这么多秒，首条从段落起点算）。相对写法让画布自由时间线顺次排节奏，
            # 重配音后不必逐条改绝对秒。
            if isinstance(at_time, str):
                if not _RELATIVE_AT_TIME_RE.match(at_time):
                    raise ValueError(
                        f"{where} 的 at_time 字符串必须是相对写法 \"+秒\" / \"-秒\""
                        f"（上一条 beat 结束后的偏移；首条从段落起点算）（实际: {at_time!r}）")
            elif not is_finite_number(at_time) or at_time < 0:
                raise ValueError(
                    f"{where} 的 at_time 必须是非负数字（从该段音频起点算的秒数，"
                    f"NaN/Infinity 不算数）或相对串 \"+秒\"（实际: {at_time!r}）")
        target = step.get("target")
        if not is_valid_target_selector(target):
            raise ValueError(
                f"{where} 的 target 必须是以 #、. 或 [ 起头的合法 CSS 选择器"
                f"（单个 #id/.class 或后代/子代/属性/伪类复合选择器均可，"
                f"≤{_TARGET_MAX_CHARS} 字，不含 {{}} / < / ; / url(）"
                f"——它会被拼进 GSAP 选择器（实际: {target!r}）")
        draw = step.get("draw", False)
        if not isinstance(draw, bool):
            raise ValueError(f"{where} 的 draw 必须是 JSON 布尔 true/false（实际: {draw!r}）")
        kinds = [k for k in ("from", "to", "set") if k in step
                 and isinstance(step[k], dict)]
        if not kinds and "to" in step:
            # derive 的单步借用本函数做锚点/duration/ease 校验：它的 `to` 是**数字**
            # （参数推到多少），不是补间变量。判据不能因此放宽（`to: {}` 依旧非法），
            # 所以这里只认"数值型 to"这一种借用，其余原样往下走。
            kinds = ["to"] if is_finite_number(step["to"]) else []
        # 一次扫出这一步写了哪几种「演」；属性补间（from/to/set/draw）也算一种。
        # 旧链按档各判一次，判定结果取决于 elif 顺序；这里只看实际写了什么。
        solo = [(s["key"], step[s["key"]]) for s in _SOLO_SPECS
                if step.get(s["key"]) is not None]
        attr_kinds = list(kinds) + (["draw"] if draw else [])
        if len(solo) > 1 or (solo and attr_kinds):
            written = [k for k, _ in solo] + attr_kinds
            raise ValueError(
                f"{where} 一步只能有一种「演」，同时写了 {' / '.join(written)}——"
                "它们各自定义整段位移/形变，GSAP 后写的那条会静默覆盖前一条，"
                "成片里只剩一套。拆成两条 step，或只保留一种")

        if solo:
            kind, spec = solo[0]
            s = _SOLO_SPEC_BY_KEY[kind]
            where_kind = f"{where} 的 {kind}"
            if s["no_stagger"] and "stagger" in step:
                raise ValueError(
                    f"{where_kind} 不收 stagger：{s['reason']}；"
                    "要一组元素各自演就写多条拍")
            if s["no_repeat"] and (step.get("repeat") or step.get("yoyo")):
                raise ValueError(
                    f"{where_kind} 不收 repeat / yoyo：这一拍的落点由生成期采样"
                    "算死，重放会让落点与采样跨度分家、门禁游标读作另一条时间线")
            if s["no_ease"] and "ease" in step:
                raise ValueError(
                    f"{where_kind} 不收拍级 ease：包络是生成期算死的，"
                    "写进 GSAP 缓动只会静默失效")
            if s["no_cam"] and target == "#" + CAM_ID:
                raise ValueError(
                    f"{where_kind} 不能打在 #{CAM_ID}：相机层归整页取景，"
                    "它的收尾态由折层负责；要演主视觉，就给那个元素单独命名")
            c = s["validate"](spec, where_kind)
            if s["first"]:
                field = s["first"]
                if c[field][0] != target:
                    raise ValueError(
                        f"{where_kind}.{field}[0] 必须等于 target={target!r}："
                        "首元素就是这一拍的目标，接续烘焙与按文件拦都只认 "
                        f"step 级 target（实际: {c[field][0]!r}）")
            if s["no_self_in"]:
                field = s["no_self_in"]
                if target in c[field]:
                    raise ValueError(
                        f"{where_kind}.{field} 不能含 target={target!r}："
                        "主体由这一拍自己驱动，把自己列进去会被后写的那条静默覆盖")
            if s["no_cam_in"]:
                field = s["no_cam_in"]
                if "#" + CAM_ID in c[field]:
                    raise ValueError(
                        f"{where_kind}.{field} 不能含 #{CAM_ID}：相机层归整页取景，"
                        "收尾姿态由折层负责；给每个元素单独命名")
        else:
            if not kinds and not draw:
                raise ValueError(
                    f"{where} 至少要有一个 from / to / set，或写 draw:true 做自绘、"
                    "morph 做 path 形变、count 做数字滚动、type 做逐字揭示、"
                    "momentum 做惯性入场、drag 做拖曳链、step 做定格拍、"
                    "organic 做有机起伏、trail 做残影拖尾、"
                    "wave 做距离传播、flow 做曲线流场、lens 做折射场、"
                    "swarm 做邻域群集场"
                    "（补间起止/瞬时赋值/描边生长/形状互变/数值递增/打字机/"
                    "预备拉伸跟随/相位滞后波/唯帧阶梯/不公度谐波/时间回声/"
                    "瞬时方向场/元素互为源）")
            for k in kinds:
                # 控制旋钮（duration/ease/…）的拦截在 _validate_tween_vars 里，跟着
                # 它一起递归——这里只查顶层的话，attr:{} 那类嵌套层就是漏网。
                _validate_tween_vars(step[k], f"{where} 的 {k}")
        # stagger 只对"命中一组元素、逐帧补间"的 step 有意义（from/to/fromTo/set）。
        # morph/count/draw 与不带 decode 的 type 各自负责整段，渲染端仍会静默忽略
        # stagger——与 repeat/yoyo 挂在纯 set 上同一类"写了等于没写"，契约层直接拒。
        # 唯一的例外是 type.decode + stagger：R3 把这条静默失效接通成「解码波」，
        # 一组 <text> 各自按锚点错峰锁定（见 references/decode.md「解码波」）。
        if "stagger" in step:
            _validate_stagger(step["stagger"], f"{where} 的 stagger")
            decoding = (bool(solo) and solo[0][0] == "type"
                        and isinstance(solo[0][1], dict)
                        and bool(solo[0][1].get("decode")))
            if not kinds and not decoding:
                raise ValueError(
                    f"{where} 写了 stagger 却没有 from / to / set 补间——stagger 只对"
                    "命中一组元素的逐帧补间有意义；morph / count / draw 与不带 decode 的"
                    "type 各自负责整段，渲染端会忽略它。要么去掉 stagger，要么改写成"
                    'from/to/set 补间；要给一组 <text> 逐行解码，写 '
                    'type:{"decode":true} + stagger（见 references/decode.md「解码波」）')
        for k in ("duration", "delay"):
            if k in step:
                v = step[k]
                if not is_finite_number(v) or v < 0:
                    raise ValueError(f"{where} 的 {k} 必须是 ≥0 的有限数字"
                                     f"（NaN/Infinity 不算数；实际: {v!r}）")
        if "ease" in step:
            validate_ease(step["ease"], f"{where} 的 ease")
        # 反复必须挂在真会"演"的步上。纯 set 是瞬时赋值：门禁按"瞬时"推进相对链的游标，
        # 而 GSAP 会把带 repeat 的 set 当 0 秒补间重放，于是报出来的落点是假时刻；yoyo
        # 在单遍上更是直接被忽略。静默失效的那一类宁可在契约层就说不通。
        replayable = bool(draw or (solo and solo[0][0] in
                                  ("type", "count", "morph", "momentum"))
                          or "from" in step or "to" in step)
        if (step.get("repeat") or step.get("yoyo")) and not replayable:
            raise ValueError(
                f"{where} 写了 repeat / yoyo 却没有可重放的补间（from / to / draw / morph /"
                " count / type 一个都没有）——纯 set 是瞬时赋值，重放它在成片里看不出区别，"
                "只会让门禁算的落点和渲染端用的落点分家")
        # repeat / yoyo：这一拍演完再演几遍、以及来回（GSAP 的同名补间变量）。
        # 判据在 _validate_repeat_yoyo（与 canvas_kit 的 spec 共用一份）。
        # 排在"有没有可重放的补间"之后：那条说的是这一拍根本不会演，比"yoyo 缺
        # repeat"更靠近病因，先说它。
        _validate_repeat_yoyo(step, where)
        # repeat:-1 在生成期已按页窗口折成有限遍数，morph 采样到的也是有限跨度。
        # morph 的形变是采样出来的：`duration: 0` 时采样器按 max(2, 0×fps) 采两个关键帧，
        # 全落在同一时刻——成片里不是"很快的形变"，是**瞬跳**，而作者看到的仍是自己写的
        # 那条曲线。duration 缺省（模板 animation.animate.duration）不在此列：那是没写，不是写了 0。
        if solo and solo[0][0] == "morph" and "duration" in step and float(step["duration"]) <= 0:
            raise ValueError(
                f"{where} 写了 morph 却给 duration={step['duration']}——形变是生成期"
                "按 duration×fps 采样成离散关键帧的，0 秒采不出中间态，成片里这一拍"
                "会退化成瞬跳。给一个 >0 的 duration，或删掉让它走模板缺省")
    return block


# 已删除的键 → "现在怎么表达同一件事"。这些键不进键集（写了照样报未知键），但报错
# 文案要替作者把路指对：只说"不认识 stage"等于把人留在原地。
RETIRED_ENTRY_KEYS = {
    "stage": ('"stage" 已退役，请改用布尔键 "carry"：默认仍按结构自动接续（两页同 '
              'src + 满幅 + 有 animate）；在 images.json 条目写 "carry": false 让'
              '下一页独立重演，或 "carry": true 显式要求接续'),
}


def unknown_media_keys(entry):
    """该 images.json 条目里渲染端不会读的键（升序列表）。"""
    return sorted(set(entry) - MEDIA_ENTRY_KEYS)


def validate_images_json(data):
    """images.json：{segment_id: 媒体对象}。

    两种写法：
        {"seg1": {"src": "images/seg1.png"},
         "seg2": {"src": "images/seg2.svg", "animate": {"steps": [...]}},
         "seg3": {"src": "images/seg3.gif"}}
      "type" 可选（auto=按扩展名；image/video/gif 显式指定），其余字段可选
      （静态图只需 src），不接受裸字符串路径。

    只校验结构，不读像素，因此**不要求图片不透明**：透明 PNG/WEBP 与 SVG 等价，
    透明处会透出主题渐变与 accent 辉光。别为"防盖背景"加 opacity 校验——那会误伤
    合法的透明前景图（信源问题见 imagery.md「透明通道」）。
    """
    if not isinstance(data, dict):
        raise ValueError("images.json 顶层必须是对象 {segment_id: 媒体对象}")
    # 分组判据是「互不依赖」：段与段之间互不依赖，按段收集，段内按组收集。
    errs = []
    for key, value in data.items():
        _validate_entry(key, value, errs)
    if errs:
        raise ValueError("images.json 有{} 处问题：\n{}".format(
            len(errs), "\n".join(errs)))
    # 未知键在**预检**点名叫出，与渲染端丢键路径同一判据但只打一次。不阻断：
    # 封闭字段集只对 source JSON 强制，images.json 保留宽松。
    for key, value in data.items():
        if isinstance(value, dict):
            unknown = unknown_media_keys(value)
            if unknown:
                # 旧写法（director / evolve / derive）留在这里几乎必然是"改了没生效"：
                # 三个键已归一为 animate，渲染端只读 animate，写旧的等于没写。
                legacy = sorted(set(unknown) & {"director", "evolve", "derive"})
                hint = (f"　── 其中 {'/'.join(legacy)} 是旧写法，三个键已归一为 animate："
                        "把它下面的 steps / params / bind 原样挪进 \"animate\" 就生效"
                        if legacy else "")
                retired = sorted(set(unknown) & set(RETIRED_ENTRY_KEYS))
                if retired:
                    hint += "".join(f"　── {RETIRED_ENTRY_KEYS[k]}" for k in retired)
                print(f"[warn] images.json 的 '{key}' 含渲染端不读的字段："
                      f"{', '.join(unknown)}——它们不会出现在画面上。{hint}"
                      f"　条目只认：{', '.join(sorted(MEDIA_ENTRY_KEYS))}；"
                      "写错了就删掉。"
                      "想改构图请改稿件或 SVG 本体，images.json 只管映射与播放属性",
                      file=sys.stderr)
    return data


def _collect(errs, what):
    """跑一项检查，把它的 ValueError 收进 errs 而不是中断整段。

    只收 ValueError（TypeError 之类是代码 bug）。按行摊平：一组检查可能一次报
    多条，不摊平开头那句"N 处问题"会少数落。
    """
    try:
        what()
    except ValueError as e:
        errs.extend(str(e).splitlines())


def _validate_entry(key, value, errs):
    """校验 images.json 的一条 {段 id: 媒体对象}，把错收进 errs。"""
    # key 与 manifest 段 id 同一口径（is_valid_sid 包住 _SID_RE）：这些键会拼进 HTML 的
    # id/选择器链路，"seg 3"、"seg.png" 之类在渲染端静默失联。
    if not is_valid_sid(key):
        errs.append(
            f"images.json 的段落 key 必须是合法段 id"
            f"（{SID_RULE}；实际: {key!r}）")
        return  # key 不合法就没法把后面的错点名给人看（每条错都要引用这个 key）
    if isinstance(value, str):
        errs.append(
            f"images.json 的 '{key}' 必须是媒体对象（如 {{\"src\": \"images/{key}.png\"}}），"
            f"不接受裸字符串路径")
        return
    if not isinstance(value, dict):
        errs.append(
            f"images.json 的 '{key}' 必须是媒体对象（实际: {type(value).__name__}）")
        return
    src = value.get("src")
    # 一对图（并置对比版式）：src 写成 ["左", "右"]，两个位各自可以挂 animate。
    # 它与单图条目是两套形状，判据也分开——先判这一支再落到单图那套，
    # 免得"src 不是字符串"那句把一对图判成错误。
    if isinstance(src, list):
        _collect(errs, lambda: _check_pair(key, value, src))
        return
    # type 组先报src 缺失/类型，之后各组只在 src 是字符串时才查路径与媒体类型——
    # 早退会把同段里其它键的错一起吞掉（比只报一条更糟：改完 src 重跑才知道
    # 还有下一处）。四个播放开关不依赖 src，缺 src 也要照报。
    _collect(errs, lambda: _check_type(key, value, src))
    _collect(errs, lambda: _check_flags(key, value))
    _collect(errs, lambda: _check_provenance(key, value))
    if "inline_svg" in value:
        errs.append(
            f"images.json 的 '{key}' 不得手写 'inline_svg'——它是生成期净化"
            "SVG 后回填的内部键；要动画请写 'animate'")
    if not isinstance(src, str):
        return
    _collect(errs, lambda: _check_video_only_opts(key, value, src))
    _collect(errs, lambda: _check_audio_opts(key, value, src))
    _collect(errs, lambda: _check_duck(key, value, src))
    _collect(errs, lambda: _check_poster(key, value))
    _collect(errs, lambda: _normalize_src(key, value, src))
    _collect(errs, lambda: _check_animate(key, value, src))


def _check_pair(key, value, src):
    """并置对比版式的条目：`src` 是一对图，`panes` 可选。

    形状：

        {"seg3": {"layout_compare": true,
                  "src": ["images/before.svg", "images/after.svg"],
                  "panes": [{"animate": {"steps": [...]}}, {}]}}

    为什么允许 `panes` 而不是把两套补间塞进一个 `animate`：两张图各自有自己
    的元素 id（`#a`、`#b` 往往重名），合成一份 steps 就分不清这一条打的是哪一格。
    分格声明是唯一不会歧义的写法。

    刻意**不接受视频**：两段视频同屏时各自的音轨、各自的循环相位、各自的
    duck 让路会互相打架，而这一版式要的是"并排看清两个状态的差别"——动态的
    并置反而让人分不清哪边在动。要动画就用 SVG（panes 里的 animate 够用）。
    """
    if len(src) != 2:
        raise ValueError(
            f"images.json 的 '{key}' 的 src 是一对图（并置对比版式），必须正好 2 项"
            f"（左 / 右），实际 {len(src)} 项")
    for i, item in enumerate(src):
        if not isinstance(item, str):
            raise ValueError(
                f"images.json 的 '{key}' 的 src[{i}] 必须是字符串路径"
                f"（实际: {type(item).__name__}）")
        if _is_video_src(value, item):
            raise ValueError(
                f"images.json 的 '{key}' 的 src[{i}]={item!r} 是视频：并置对比"
                "只收静态图与 SVG。两段视频同屏时各自的音轨、循环相位、duck "
                "让路会互相打架，动态并置也让人分不清哪边在动——"
                "要两份都动就画 SVG，用 panes 里的 animate 分别驱动")
        # 路径归一（越界/绝对路径）与单图同一条判据，回写成两边各自一项。
        src[i] = validate_relative_project_path(
            item, f"images.json 的 '{key}' 的 src[{i}]")
    # 单图专属的键在这一支上都不成立：type/poster/播放开关/音频路由按
    # 单条媒体算，一对图没有"这一条的 type"这回事。
    for _opt in ("type", "poster", "loop", "muted", "autoplay", "playsinline",
                 "volume", "fade_in", "fade_out", "media_start", "duck",
                 "source_url", "license", "attribution", "query", "provider",
                 "animate"):
        if _opt in value:
            raise ValueError(
                f"images.json 的 '{key}' 是并置对比（src 为一对图），不接受 "
                f"'{_opt}'（那是单图条目的键）。"
                "两格各自的补间写进 panes[0] / panes[1]，"
                "两格各自的出处写进 panes[i] 的同名键；整页的运镜与接续在这一版式"
                "上不适用")
    panes = value.get("panes")
    if panes is None:
        value["panes"] = _default_panes(key)
        return
    if not isinstance(panes, list) or len(panes) != 2:
        raise ValueError(
            f"images.json 的 '{key}' 的 'panes' 必须是 2 项的数组"
            "（[左格, 右格]，每格 {\"animate\"?: …}）")
    for i, pane in enumerate(panes):
        if pane is None:
            panes[i] = {}
            continue
        if not isinstance(pane, dict):
            raise ValueError(
                f"images.json 的 '{key}' 的 panes[{i}] 必须是对象"
                f"（实际: {type(pane).__name__}）")
        _reject_unknown_keys(pane, PANE_KEYS, f"images.json 的 '{key}' 的 panes[{i}]")
        if "animate" in pane:
            # 分格的编排与单图同一条契约，只是报错里点名是第几格（两格各写各的，
            # 分不清哪格写错是最常见的"改了没生效"来源）。
            _check_animate(f"{key} 的 panes[{i}]", pane, src[i])
        # 两格各自的出处：写进 pane 才不会被上面的"单图键"拦下，而它确实
        # 是逐格的事实（左边是实拍、右边是示意图，出处本来就不一样）。
        for _opt in ("source_url", "license", "attribution"):
            if _opt in pane and not isinstance(pane[_opt], str):
                raise ValueError(
                    f"images.json 的 '{key}' 的 panes[{i}].{_opt} 必须是字符串")


def _default_panes(key):
    """没写 panes 时给两格各一份空声明（= 两张静态图，各自不动）。"""
    return [{}, {}]


def _check_video_only_opts(key, value, src):
    """poster 与四个播放开关：只对 video 成立，写在非 video 上一律拒。

    与 `_check_audio_opts` 同一口径：渲染端 `<img>` 分支只输出 `src`（见
    `html_renderer._media_html`），这些键写在非视频上会被静默丢弃——它们都在
    MEDIA_ENTRY_KEYS 里，连 unknown-key 提示都没有。调用方保证 src 是字符串。
    """
    if _is_video_src(value, src):
        return
    _errs = []
    for _opt in ("poster", "loop", "muted", "autoplay", "playsinline"):
        if _opt in value:
            _errs.append(
                f"images.json 的 '{key}' 写了 {_opt}，但 src={src!r} 不是视频"
                f"（type={(value.get('type') or 'auto')!r}）——{_opt} 只对 video"
                "生效，ImageGen 图 / SVG / GIF 走 <img>，这些键会被静默丢掉")
    if _errs:
        raise ValueError("\n".join(_errs))


def _normalize_src(key, value, src):
    """src 路径归一后回写（顺带把越界/绝对路径挡掉）。

    回写是必需的：Windows 手写的 images\\seg1.png 若原样流到渲染端会被
    quote() 成 images%5Cseg1.png，跨平台即坏图。
    """
    value["src"] = validate_relative_project_path(
        src, f"images.json 的 '{key}' 的 src")


def _check_type(key, value, src):
    """type 的合法取值 + src 必须在场且是字符串。"""
    # type 先查、src 后查：写着 {"type": "chart"} 的旧稿件本来就没有
    # src，先查 src 会报"缺少 src"，把人往错的方向引。
    _t = value.get("type")
    if _t is None:
        # 显式 null 与"键不存在"在 Python 里都读到 None，但下游两种消费口径
        # 相反：_is_video_src 写 `value.get("type") or "auto"` 把 null 当缺省，
        # html_renderer._media_html 写 `media.get("type", "auto")` 把 null 当
        # 显式值——classify_media_path 见 None != "auto" 会原样返回 None，
        # 于是一条 mp4 配 "type": null 静默变成 <img>（契约层放行、渲染端
        # 坏图）。契约层统一样子：抹掉 null，让可选字段真的只有缺省一种形态
        # （与 _normalize_src 的回写归一同一模式）。
        value.pop("type", None)
    elif _t not in ("auto", "image", "video", "gif"):
        raise ValueError(
            f"images.json 的 '{key}' 的 'type' 必须是 auto/image/video/gif"
            f"（实际: {_t!r}）"
            + ("——图表 / 公式卡已从本技能移除，数据图和公式改走手绘 SVG"
               "（需要整页表达时给段落 layout: \"canvas\"）"
               if _t in ("chart", "formula") else ""))
    if "src" not in value:
        raise ValueError(f"images.json 的 '{key}' 对象格式缺少 'src' 字段（媒体路径）")
    # 非字符串（数字、列表这类手写 manifest 才会给）在这里点名；空串交给
    # validate_relative_project_path 的统一判定。
    if not isinstance(src, str):
        raise ValueError(f"images.json 的 '{key}' 的 src 必须是字符串")


def _is_video_src(value, src):
    """src 是不是视频（type 缺省即auto 时按扩展名判，与 classify_media_path
    同一条路）。调用方保证 src 是字符串。"""
    return classify_media_path(src, value.get("type") or "auto") == "video"


def _check_flags(key, value):
    """loop / muted / autoplay / playsinline / carry：布尔开关互不依赖，逐个报。"""
    # 播放开关必须是 JSON 布尔：渲染端按 `opts.get("loop", True)`
    # 取值，字符串 "false" 是真值——写成字符串会让"关掉循环"变成"永远循环"。
    _errs = []
    for _flag in ("loop", "muted", "autoplay", "playsinline", "carry"):
        if _flag in value and not isinstance(value[_flag], bool):
            _errs.append(
                f"images.json 的 '{key}' 的 {_flag} 必须是 JSON 布尔 true/false"
                f"（实际: {value[_flag]!r}）")
    if _errs:
        raise ValueError("\n".join(_errs))


def _check_audio_opts(key, value, src):
    """视频音轨四件套：只对 video 成立，且每个键的值域互不依赖。

    ImageGen 图/SVG/GIF 没有音轨也没有可 trim 的时间轴，写了不会生效 = 静默丢键，
    按契约层统一口径拒。

    调用方保证 src 是字符串。
    """
    _errs = []
    for _opt, (_lo, _hi, _hint) in _VIDEO_AUDIO_OPTS.items():
        if _opt not in value:
            continue
        if not _is_video_src(value, src):
            _errs.append(
                f"images.json 的 '{key}' 写了 {_opt}，但 src={src!r} 不是视频"
                f"（type={(value.get('type') or 'auto')!r}）——{_opt} 只对 video 生效，"
                "ImageGen 图 / SVG / GIF 没有音轨也没有可裁剪的时间轴")
            continue  # 不是视频时值域无从谈起，别再叠一句"必须是数字"
        _v = value[_opt]
        # 布尔必须单独挡：isinstance(True, int) 为真，`"volume": true`
        # 会溜过数值校验、被渲染端拼成 data-volume="True"——那是个无效
        # 增益，症状是"要了原声、成片却没声音"，与本套契约要堵的正是
        # 同一类静默退化。与 loop/muted 的布尔口径保持一致。
        if not is_finite_number(_v):
            _errs.append(
                f"images.json 的 '{key}' 的 {_opt} 必须是数字且有限"
                f"（{_hint}；NaN/Infinity 不算数；实际: {_v!r}）")
            continue
        if _v < _lo or (_hi is not None and float(_v) > _hi):
            _bound = (f"{_lo} ~ {_hi}" if _hi is not None else f"≥ {_lo}")
            _errs.append(
                f"images.json 的 '{key}' 的 {_opt} 超出范围（{_bound}）"
                f"（{_hint}；实际: {_v!r}）")
    if _errs:
        raise ValueError("\n".join(_errs))


def _check_duck(key, value, src):
    """duck 与四件套同一口径：只对 video 成立，且必须是 JSON 布尔。

    （渲染端按 `opts.get("duck", True)` 取值，字符串 "false" 是真值，
    会让"关掉让路"变成"永远让路"，与 loop/muted 那条同一个坑。）
    """
    if "duck" not in value:
        return
    _errs = []
    if not _is_video_src(value, src):
        _errs.append(
            f"images.json 的 '{key}' 写了 duck，但 src={src!r} 不是视频"
            f"（type={(value.get('type') or 'auto')!r}）——duck 只对 video 生效，"
            "ImageGen 图 / SVG / GIF 没有音轨可让")
    if not isinstance(value["duck"], bool):
        _errs.append(
            f"images.json 的 '{key}' 的 duck 必须是 JSON 布尔 true/false"
            f"（实际: {value['duck']!r}）")
    if _errs:
        raise ValueError("\n".join(_errs))


def _check_poster(key, value):
    """poster 与 src 同一校验口径：禁绝对路径/越出项目根。键存在就必须是
    非空字符串——旧写法 `if poster:` 让空串"" 与 None 同判，坏空串原样。"""
    if "poster" not in value:
        return
    poster = value["poster"]
    if not isinstance(poster, str) or not poster:
        raise ValueError(
            f"images.json 的 '{key}' 的 poster 必须是非空字符串"
            f"（不用封面就删掉这个键；实际: {poster!r}）")
    value["poster"] = validate_relative_project_path(
        poster, f"images.json 的 '{key}' 的 poster")


def _check_provenance(key, value):
    """provenance 记账字段必须是字符串。"""
    _errs = []
    for field in ("source_url", "license", "attribution", "query", "provider"):
        if field in value and not isinstance(value[field], str):
            _errs.append(f"images.json 的 '{key}' 的 {field} 必须是字符串")
    if _errs:
        raise ValueError("\n".join(_errs))


DERIVE_STEP_KEYS = frozenset({"at", "at_time", "param", "from", "to",
                              "duration", "ease", "delay"})
DERIVE_BIND_KEYS = ("target", "attr", "expr")


def validate_derive(key, block):
    """参数演绎：`animate` 里写 `params` + `bind` 的那条路（见 `_derive`）。

    与属性补间的分界：那边写"什么时候哪个元素变成什么"（属性级，一个元素
    一条）；derive 写"这个参数走到多少，几何自己算"（参数级，一拍驱动一组元素）。
    两者可以同段共存（一个管出场、一个管连续演绎），但**同一个属性不能同时被
    两者写**——那条冲突要连读 SVG 才知道，放在 gen_hyperframes 判。

    这里只做形状与取值：键集封闭、参数名合法、初值是有限数、表达式能编译、target
    形态与属性补间同一条正则（它也进 GSAP 选择器）、step 的锚点/时长/缓动与
    属性补间同一套判据（复用 `_validate_steps` 的单步检查会要求 target，
    所以锚点与时长这几条单独走一遍同名函数，判据只有一份）。
    """
    from _derive import (BIND_ATTRS, PARAM_NAME_RE, ExprError, compile_expr)
    where = f"images.json 的 '{key}' 的 derive"
    _reject_unknown_keys(block, ("params", "steps", "bind"), where)
    params = block.get("params")
    if not isinstance(params, dict) or not params:
        raise ValueError(
            f"{where}.params 必须是非空对象（参数名 → 初始值），"
            '如 {"theta": 0}——没有参数就没有可演绎的东西')
    for name, v in params.items():
        if not isinstance(name, str) or not PARAM_NAME_RE.match(name):
            raise ValueError(
                f"{where}.params 的参数名 {name!r} 不合法：它要出现在表达式里，"
                "只收字母或下划线开头、字母/数字/下划线、≤32 字符")
        if not is_finite_number(v):
            raise ValueError(f"{where}.params.{name} 的初值必须是有限数字"
                             f"（NaN/Infinity 不算数；实际: {v!r}）")
    steps = block.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError(f"{where}.steps 必须是非空数组（每一步推一个参数）")
    for i, st in enumerate(steps):
        w = f"{where}.steps[{i}]"
        if not isinstance(st, dict):
            raise ValueError(f"{w} 必须是对象")
        _reject_unknown_keys(st, DERIVE_STEP_KEYS, w)
        if ("at" in st) == ("at_time" in st):
            raise ValueError(
                f"{w} 的锚点必须是 at / at_time 二选一（at=该段第几句旁白，"
                "at_time=从该段音频起点的秒数或相对串 \"+0.5\"）")
        anchor = {k: st[k] for k in ("at", "at_time", "duration", "ease", "delay")
                  if k in st}
        anchor["to"] = st.get("to")
        # duration 的判据在这里比属性补间严一档，理由不是口味：参数演绎的每一帧都是
        # 由"进度 × 表达式"**重算**出来的，没有中间态可言——duration 缺省走模板值，写 0
        # 则整段演绎退化成一帧瞬跳，而作者写它的意图几乎必然是"没有时长"而不是"我要瞬跳"
        # （要瞬跳就把 to 写进 params 初值，或干脆别写这一步）。
        #
        # 顺序是判据的一部分：先让探针把锚点/duration/ease 全判一遍，再谈"duration
        # 恰好是 0"。修复前这条排在探针之前且裸 float()——JSON 里的 10**400 抛
        # OverflowError、None/[] 抛 TypeError，两者都不是 ValueError，只捕 ValueError
        # 的调用链直接 traceback，报错现场丢了。探针过后 duration 已是有限非负数，
        # 直接比较即可，不必再转一次。
        _validate_steps_probe(anchor, w)
        if "duration" in st and anchor["duration"] == 0:
            raise ValueError(
                f"{w} 的 duration=0——参数演绎是按进度逐帧重算几何的，时长 0 会让"
                f"整段演绎退化成一次瞬跳；要瞬跳就直接把终值写进 params 初值，"
                f"要演就给它一个 >0 的时长（省略则走模板缺省）")
        pname = st.get("param")
        if pname not in params:
            raise ValueError(
                f"{w} 的 param 必须是 params 里声明过的参数名"
                f"（{'、'.join(sorted(params))}），实际: {pname!r}")
        if "to" not in st:
            raise ValueError(f"{w} 缺 'to'（这一步要把 {pname} 推到多少）——"
                             "参数演绎必须给终点")
        for k in ("to", "from"):
            if k in st and not is_finite_number(st[k]):
                raise ValueError(f"{w} 的 {k} 必须是有限数字（实际: {st[k]!r}）")
    binds = block.get("bind")
    if not isinstance(binds, list) or not binds:
        raise ValueError(
            f"{where}.bind 必须是非空数组——没有绑定的参数不会改变画面，"
            '一条绑定形如 {"target": "#arm", "attr": "x2", "expr": "540 + 260*cos(theta)"}')
    for i, b in enumerate(binds):
        w = f"{where}.bind[{i}]"
        if not isinstance(b, dict):
            raise ValueError(f"{w} 必须是对象")
        _reject_unknown_keys(b, DERIVE_BIND_KEYS, w)
        target = b.get("target")
        if not is_valid_target_selector(target):
            raise ValueError(
                f"{w} 的 target 必须是以 #、. 或 [ 起头的合法 CSS 选择器"
                f"（简单或复合均可），与属性补间同一条约束（实际: {target!r}）")
        if b.get("attr") not in BIND_ATTRS:
            raise ValueError(
                f"{w} 的 attr 只收几何属性 {'/'.join(BIND_ATTRS)}（实际: "
                f"{b.get('attr')!r}）。`d` / `points` 这类复合几何要整条重写路径，"
                "不属于参数演绎；颜色与透明度归属性补间")
        try:
            compile_expr(b.get("expr"), params, f"{w}（{target}.{b['attr']}）")
        except ExprError as e:
            raise ValueError(str(e))
    return block


def _validate_steps_probe(step, where):
    """复用属性补间单步里"与 target 无关"的那几条判据（锚点、duration、ease）。

    为什么能复用：这些规则一旦分家，同一个 `at: 4` 在属性补间里被拒、在参数推进
    里被放行，作者会以为后者更宽松——而渲染端拿同一份 `beat_positions` 解析，它只
    认一份口径。做法是把单步塞进一个**只含这些键**的探针副本，走属性补间那份
    校验（has_at / at_time / duration / delay / ease 全部由它判），报错文案前缀换回
    本层。`to` 由调用方保证"参数 + 数值"，探针里补一个数值占位当补间变量。
    """
    probe = dict(step, target="#probe")
    # 补间变量给一个真属性，`duration` / `ease` 才走得到它们那几条判据
    # （`{}` 会先撞"至少要有一个 from / to / set"）。
    if "to" in probe:
        probe["to"] = {"opacity": 1}
    try:
        _validate_steps("?", {"steps": [probe]}, what="?")
    except ValueError as e:
        raise ValueError(str(e).replace("images.json 的 '?' 的 ?.steps[0]", where))


def _check_animate(key, value, src):
    """`animate`：SVG 的编排块（见 `_animate` 模块说明）。

    一条通吃的契约：`steps` 是属性补间或参数推进（`target` / `param` 二选一），
    `params` + `bind` 让几何按参数逐帧重算。只对 .svg 生效（要净化内联成活 DOM）。

    这里判形状与取值；两条要看 SVG 内容的判据（target 落空、槽位页调机位、起始帧
    全空）在生成期由 `_animate.check_animate` 跑——契约层读不到图。
    """
    block = _animate.animate_of(value)
    if not block:
        if "animate" in value:
            raise ValueError(
                f"images.json 的 '{key}' 的 animate 是空对象——不写 animate 就是"
                "静图，写了就至少要有 steps")
        return
    where = f"images.json 的 '{key}' 的 animate"
    if not is_svg_path(src):
        raise ValueError(
            f"images.json 的 '{key}' 写了 animate，但 src={src!r} 不是 SVG"
            "——编排靠净化后内联的 SVG 命名元素做补间，只对 .svg 生效")
    unknown = set(block) - {"steps", "params", "bind"}
    if unknown:
        raise ValueError(f"{where} 含未知键 {sorted(unknown)}——只认 steps / params / bind")

    params = block.get("params") or {}
    binds = block.get("bind") or []
    steps = block.get("steps") or []
    if not steps:
        raise ValueError(f"{where}.steps 必须是非空数组"
                         "（每一步 = 在某句旁白时改写某个元素，或把某个参数推到多少）")
    if bool(params) != bool(binds):
        raise ValueError(
            f"{where} 的 params 与 bind 要一起写或一起省：params 声明参数（初值），"
            "bind 说明谁读它。只写一边时参数不会改变画面")
    # 先逐拍判形状（键集、target/param 二选一）：两种拍记在同一块 steps 里，
    # 后面的分支才拆得开。
    for i, step in enumerate(steps):
        w = f"{where}.steps[{i}]"
        if not isinstance(step, dict):
            raise ValueError(f"{w} 必须是对象")
        unknown = set(step) - (_DIRECTOR_STEP_KEYS | {"param"})
        if unknown:
            raise ValueError(f"{w} 含未知键 {sorted(unknown)}——只认 "
                             f"{sorted(_DIRECTOR_STEP_KEYS | {'param'})}")
        has_target, has_param = "target" in step, "param" in step
        if has_target == has_param:
            raise ValueError(
                f"{w} 二选一：target（补间某个 SVG 元素）或 param（推一个参数，"
                "要配 params/bind）")
        if has_param and not params:
            raise ValueError(
                f"{w} 写了 param，但这条条目没有 params/bind——参数推进必须"
                "说明参数初值与谁读它")

    if params:
        # 两种拍同段共存是常态（一拍管出场、一组管连续演绎），各走各的判据。
        param_steps = [st for st in steps if "param" in st]
        tween_steps = [st for st in steps if "target" in st]
        if not param_steps:
            raise ValueError(
                f"{where} 声明了 params/bind，却没有任何一拍写 param——参数没有"
                "被推过，几何不会变。要演就把某一拍的 param 写出来，不演就删掉 "
                "params/bind")
        validate_derive(key, {"params": params, "steps": param_steps, "bind": binds})
        if tween_steps:
            _validate_steps(key, {"steps": tween_steps}, what="animate")
        return
    _validate_steps(key, {"steps": steps}, what="animate")


def load_images_json(path):
    """读取并校验 images.json（读取失败统一成带路径的 ValueError）。"""
    return validate_images_json(read_json_file(path))
