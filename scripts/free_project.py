#!/usr/bin/env python3
"""自由创作档脚手架：只要 timing_manifest.json（和配音），生成一份可自由改写的 HTML 项目骨架。

与 `gen_hyperframes.py` 的区别：那里把每页压进固定版式 + images.json `animate` 契约；
这里只接管**与审美无关的底座**，把画面与动画全部交给作者（人或模型）：

1. `#root` 的 `data-duration` / 画幅尺寸 / `data-composition-id`（Hyperframes 片长契约）；
2. 合并配音 `<audio>` 与项目内本地 GSAP（`vendor/gsap.min.js`，离线可渲染）；
3. `window.__TIMING__`（段落与逐句时间轴）+ 确定性的 `seededRandom` 种子随机函数；
4. 一条同步构建、paused 的 GSAP 主时间轴 `tl`，注册进 `window.__timelines`；
5. 每段一个原生 `.clip`（`data-start` / `data-duration` 交给引擎切可见性）作为起手示例。

之后作者直接改 `index.html`（可加 CSS / Canvas / WebGL / 自定义 draw(t) / 第三方本地库），
再用 `python scripts/run.py --html-project <项目目录>` 过官方 check 并渲染 MP4。
`--html-project` 不改 HTML 一个字节，所以这里没有任何版式或动效契约需要迁就。

仅依赖标准库，Python 3.9+。
"""
import argparse
import json
import os
import sys
from xml.sax.saxutils import escape

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _audio import COMBINED_AUDIO_NAME  # noqa: E402
from _manifest_schema import load_timing_manifest  # noqa: E402
from _script_utils import guard_not_in_skill_dir, setup_stdio, write_text_atomic  # noqa: E402

COMPOSITION_ID = "free-canvas"
FPS = 30
ASPECT_SIZES = {"portrait": (1080, 1440), "landscape": (1920, 1080)}
PARTS_JS = "vendor/ctv-parts.js"
PARTS_CSS = "vendor/ctv-parts.css"


def _attr(value):
    """HTML 双引号属性值转义（escape 默认不转双引号）。"""
    return escape(str(value), {'"': "&quot;"})


def _js_safe_json(obj):
    """内联进 <script> 的 JSON：转义 `<`/`>`/`&` 与行分隔符，杜绝文本里的 `</script>` 截断脚本。"""
    s = json.dumps(obj, ensure_ascii=False)
    return (s.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def timing_payload(manifest):
    """从 manifest 提取画面编排需要的最小时间轴（不泄漏本机绝对音频路径等字段）。"""
    segs = []
    for seg in manifest.get("segments") or []:
        sents = []
        for s in seg.get("sentences") or []:
            item = {"text": s.get("text", ""),
                    "start_time": round(float(s.get("start_time", 0.0)), 4),
                    "duration": round(float(s.get("duration", 0.0)), 4)}
            if s.get("speaker"):
                item["speaker"] = s["speaker"]
            sents.append(item)
        if sents:
            start = sents[0]["start_time"]
            end = max(s["start_time"] + s["duration"] for s in sents)
        else:
            start = round(float(seg.get("start_time", 0.0)), 4)
            end = start
        dur = max(0.0, round(end - start, 4))
        row = {"id": seg.get("id"), "title": seg.get("title", ""),
               "start_time": round(start, 4), "duration": dur, "sentences": sents}
        if seg.get("tagline"):
            row["tagline"] = seg["tagline"]
        if seg.get("kicker"):
            row["kicker"] = seg["kicker"]
        segs.append(row)
    total = float(manifest.get("total_duration") or 0.0)
    max_end = max([s["start_time"] + s["duration"] for sg in segs for s in sg["sentences"]]
                  + [total])
    return {"total_duration": round(max(total, max_end), 4), "segments": segs}


def _find_audio(manifest, manifest_path, out_dir, explicit_audio):
    """返回合并音频的绝对路径；找不到返回 None（由 --no-audio 或报错分支决定）。"""
    from gen_hyperframes import _audio_candidates
    manifest_dir = os.path.dirname(os.path.abspath(manifest_path))
    if explicit_audio:
        cands = _audio_candidates(explicit_audio, out_dir)
        return next((p for p in cands if os.path.isfile(p)), None)
    raw = manifest.get("combined_audio") or ""
    if raw:
        cands = _audio_candidates(raw, out_dir, manifest_dir)
        hit = next((p for p in cands if os.path.isfile(p)), None)
        if hit:
            return hit
    for name in (COMBINED_AUDIO_NAME, "combined.wav", "combined.mp3"):
        p = os.path.join(manifest_dir, name)
        if os.path.isfile(p):
            return p
    return None


def build_free_html(payload, width, height, audio_src, gsap_src):
    """生成起手版 index.html：同步时间轴 + 每段 .clip 示例。作者可直接整段改写。"""
    total = payload["total_duration"]
    segs_html = []
    for i, sg in enumerate(payload["segments"]):
        sid = _attr(sg.get("id") or f"seg{i}")
        title = escape(str(sg.get("title") or ""))
        kick = escape(str(sg.get("kicker") or sg.get("tagline") or ""))
        start = sg["start_time"]
        # 页面可见窗口：到下一段开始或片长结束（至少留本段口播长度）
        nxt = (payload["segments"][i + 1]["start_time"]
               if i + 1 < len(payload["segments"]) else total)
        span = max(0.1, round(min(max(sg["duration"], nxt - start), max(0.1, total - start)), 4))
        cap_id = f"cap-{sid}"
        # 注意：data-start / data-end / data-duration 是 Hyperframes 引擎保留的计时属性，
        # 自定义业务数据别用这三个名字（否则静态守卫会当成媒体/计时段要求配对）。
        lines = "".join(
            f'<span class="sent" data-at="{s["start_time"]:.4f}" '
            f'data-len="{s["duration"]:.4f}">{escape(s["text"])}</span>'
            for s in sg["sentences"])
        segs_html.append(
            f'    <section class="clip scene" id="scene-{sid}" data-start="{start:.4f}" '
            f'data-duration="{span:.4f}" data-track-index="1">\n'
            f'      <div class="scene-card" id="card-{sid}">\n'
            f'        <p class="kicker">{kick}</p>\n'
            f'        <h1 class="seg-title">{title}</h1>\n'
            f'        <div class="sentences" id="{cap_id}">{lines}</div>\n'
            f'      </div>\n'
            f'    </section>')
    segs_block = "\n".join(segs_html) or (
        '    <section class="clip scene" data-start="0" data-duration="' + f"{total:.4f}" +
        '" data-track-index="1"><div class="scene-card"><h1>自由创作页</h1></div></section>')
    audio_tag = ""
    if audio_src:
        audio_tag = (f'  <audio id="main-audio" data-start="0" data-duration="{total:.4f}" '
                     f'data-track-index="10" src="{_attr(audio_src)}"></audio>')

    # 起手 JS：同步构建 paused 时间轴并注册进 window.__timelines（Hyperframes 硬契约：
    # 必须同步注册，不能放进 document.fonts.ready 的异步回调里，否则 lint 报
    # gsap_timeline_registered_before_async_build）。示例只做淡入与当前句高亮，
    # 全部由 tl.set / tl.fromTo 驱动，逐帧 seek 幂等，无 onUpdate 累积副作用。
    script = """
// ── 数据与工具（可自由使用或忽略）────────────────────────────────────────
const TIMING = window.__TIMING__;
const DURATION = window.__DURATION__;
// 确定性种子随机（mulberry32）：替代 Math.random()，保证每次 seek/渲染同一帧同一结果
window.seededRandom = function(seed) {
  let a = (seed >>> 0) || 1;
  return function() {
    a |= 0; a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
};

// ── 主时间轴：在这里写你的动画 / Canvas / WebGL ──────────────────────────
// 唯一硬要求：所有视觉状态都是「时间 t」的确定函数（GSAP paused timeline，或
// 在 tl 上挂 draw(t) 驱动），不要用 Date.now()/performance.now() 推画面。
const tl = gsap.timeline({ paused: true });

// 起手示例（可直接整段删掉重写）：用零件拼装，而不是套固定版式。
// 零件只是 window.CTVParts 上的普通函数，全部挂在同一条 paused tl 上、可逐帧 seek。
// 零件内部用 fromTo + immediateRender:true，保证任意时刻直接 seek 都先拿到正确的初态；
// 你自己加同元素同属性的补间时别互相重叠，多段变化优先写进一条 fromTo 的 keyframes 数组。
// 查更多零件签名与片段：python scripts/parts.py list  /  python scripts/parts.py show <id>
const P = window.CTVParts;
const sents = P ? P.sentences() : [];

TIMING.segments.forEach(function(sg, idx) {
  const card = document.getElementById("card-" + (sg.id || ("seg" + idx)));
  if (!card) return;
  const titleEl = card.querySelector(".seg-title");
  // 首段第 0 帧直接可见（首帧就是封面，不做从全透明起步）；后续段标题用逐字揭示零件
  if (idx > 0) {
    P.enter(tl, card, { at: sg.start_time, preset: "rise", distance: 26, duration: 0.4 });
    P.revealChars(tl, titleEl, { at: sg.start_time + 0.06, stagger: 0.028 });
  }
  card.querySelectorAll(".sent").forEach(function(el) {
    const t = parseFloat(el.dataset.at);
    const end = t + parseFloat(el.dataset.len);
    tl.fromTo(el, { opacity: 0.35 }, {
      keyframes: [
        { opacity: 1, duration: 0.12 },
        { opacity: 1, duration: Math.max(0.05, end - t - 0.24) },
        { opacity: 0.35, duration: 0.12 }
      ], immediateRender: true
    }, t);
  });
});

// 随手可用的其它零件（取消注释或改写到任意场景即可，不用整套照搬）：
// P.subtitle(tl, '#subtitle', { mode: 'karaoke', activeColor: '#7dd3fc' }); // 逐字点亮字幕
// P.typewriter(tl, '#formula', { at: sents[1].start_time, cursor: true });    // 打字机
// P.count(tl, '#big-num', { at: sents[2].start_time, to: 96.4, unit: '%' });  // 数字滚动
// P.draw(tl, 'svg path', { at: 1.0, duration: 1.2, stagger: 0.12 });          // SVG 描边
// P.wipe(tl, '#scene-next', { at: 8.0, direction: 'circle' });                // 圆形擦除转场
// 把时间轴末端钉到片长，保证即使删掉示例补间时长也对得上
tl.to({}, { duration: 0 }, DURATION);

window.__timelines = window.__timelines || {};
window.__timelines["__COMP_ID__"] = tl;
""".replace("__COMP_ID__", COMPOSITION_ID)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width={width},height={height}">
<title>零件拼装起手 · 画面与动效全由你定</title>
<link rel="stylesheet" href="{PARTS_CSS}">
<script src="{_attr(gsap_src)}"></script>
<script src="{PARTS_JS}"></script>
<style>
/* 起手样式只是最小可读兜底：没有卡片栅格/固定版式，整页视觉由你自由重写 */
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
@font-face {{ font-family: "Microsoft YaHei"; src: local("Microsoft YaHei"), local("MicrosoftYaHei"), local("Noto Sans CJK SC"), local("Noto Sans CJK JP"); }}
@font-face {{ font-family: "PingFang SC"; src: local("PingFang SC"), local("PingFangSC"), local("Noto Sans CJK SC"), local("Noto Sans CJK JP"); }}
@font-face {{ font-family: "Noto Sans CJK SC"; src: local("Noto Sans CJK SC"), local("Noto Sans CJK JP"), local("Noto Sans SC"); }}
html, body {{ width: {width}px; height: {height}px; overflow: hidden;
  background: #0b1020; color: #f1f5f9;
  font-family: "Noto Sans CJK SC", "Microsoft YaHei", "PingFang SC", sans-serif; }}
#root {{ position: relative; width: {width}px; height: {height}px; overflow: hidden; }}
.scene {{ position: absolute; inset: 0; display: flex; align-items: center;
  justify-content: center; padding: 64px; }}
.scene-card {{ width: 100%; }}
.kicker {{ font-size: 28px; color: #38bdf8; letter-spacing: 2px; margin-bottom: 18px; }}
.seg-title {{ font-size: 64px; line-height: 1.25; font-weight: 700; margin-bottom: 32px; }}
.sentences {{ font-size: 36px; line-height: 1.6; }}
.sent {{ display: block; opacity: 0.35; }}
.sent.active {{ opacity: 1; color: #38bdf8; }}
</style>
</head>
<body>
<div id="root" data-composition-id="{COMPOSITION_ID}" data-start="0" data-duration="{total:.4f}" data-width="{width}" data-height="{height}" data-fps="{FPS}">
  <div class="ctv-glow" aria-hidden="true"></div>
  <div class="ctv-grid-bg" aria-hidden="true"></div>
  <main id="stage">
{segs_block}
  </main>
{audio_tag}
</div>
<script>
window.__TIMING__ = {_js_safe_json(payload)};
window.__DURATION__ = {total:.4f};
</script>
<script>
{script}</script>
</body>
</html>
"""


def main(argv=None):
    setup_stdio()
    parser = argparse.ArgumentParser(
        description="自由创作档：用 TTS 产出的 timing_manifest.json 搭一份自定义 HTML 骨架，"
                    "改完画面后跑 python scripts/run.py --html-project <目录> 出片。")
    parser.add_argument("--manifest", "-m", required=True,
                        help="pipeline.py 产出的 timing_manifest.json（提供逐句时间与片长）")
    parser.add_argument("-o", "--output", required=True,
                        help="输出的 HTML 项目目录（必须位于技能目录之外）")
    parser.add_argument("--aspect", choices=("portrait", "landscape"), default=None,
                        help="画幅（默认读 manifest 的 aspect，没有则 portrait）")
    parser.add_argument("--width", type=int, default=None, help="自定义像素宽（覆盖 --aspect）")
    parser.add_argument("--height", type=int, default=None, help="自定义像素高（覆盖 --aspect）")
    parser.add_argument("--audio", default=None, help="显式指定合并音频文件（覆盖 manifest）")
    parser.add_argument("--no-audio", action="store_true",
                        help="不挂音频轨（无配音预览骨架；--html-project 渲染出来是默片）")
    parser.add_argument("--gsap-src", default=None,
                        help="自定义本地 GSAP 路径（默认用钉固字节装入 vendor/gsap.min.js）")
    parser.add_argument("--force", action="store_true",
                        help="覆盖已存在的 index.html（不加时拒绝覆盖，防止抹掉手改的动画）")
    args = parser.parse_args(argv)

    manifest_path = os.path.abspath(args.manifest)
    out_dir = os.path.abspath(args.output)
    guard_not_in_skill_dir(("-o 输出目录", out_dir))
    try:
        manifest = load_timing_manifest(manifest_path)
    except ValueError as e:
        raise SystemExit(f"[error] timing_manifest 读入失败：{e}")

    index_path = os.path.join(out_dir, "index.html")
    if os.path.isfile(index_path) and not args.force:
        raise SystemExit(
            f"[error] {index_path} 已存在——不加 --force 不覆盖（里面可能有你改过的动画）。"
            "想重新生成请加 --force；想改画面请直接编辑该文件。")

    aspect = args.aspect or manifest.get("aspect") or "portrait"
    if aspect not in ASPECT_SIZES:
        aspect = "portrait"
    w, h = ASPECT_SIZES[aspect]
    w = args.width or w
    h = args.height or h
    if w <= 0 or h <= 0:
        raise SystemExit("[error] --width / --height 必须是正整数")

    os.makedirs(out_dir, exist_ok=True)
    payload = timing_payload(manifest)

    audio_src = None
    if not args.no_audio:
        audio_abs = _find_audio(manifest, manifest_path, out_dir, args.audio)
        if not audio_abs:
            raise SystemExit(
                "[error] 找不到合并配音（manifest 的 combined_audio 或同目录 combined.wav）。"
                "请先跑 pipeline.py 生成配音；只想先搭无声预览骨架就加 --no-audio，"
                "或加 --audio 指定音频。")
        from gen_hyperframes import _stage_audio_file
        audio_src = _stage_audio_file(audio_abs, out_dir)

    if args.gsap_src:
        gsap_src = args.gsap_src
        if not os.path.isfile(gsap_src):
            raise SystemExit(f"[error] --gsap-src 文件不存在：{gsap_src}")
        import shutil
        dest = os.path.join(out_dir, "vendor", "gsap.min.js")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copyfile(gsap_src, dest)
        gsap_src = "vendor/gsap.min.js"
    else:
        from gen_hyperframes import ensure_local_gsap
        gsap_src = ensure_local_gsap(out_dir) or "vendor/gsap.min.js"
        if gsap_src == "vendor/gsap.min.js" and not os.path.isfile(
                os.path.join(out_dir, gsap_src)):
            print("[warn] 本地 GSAP 未就绪（首次需联网下载一次钉固版本），"
                  "已先写引用 vendor/gsap.min.js；离线渲染前请把 gsap.min.js 放进 vendor/。",
                  file=sys.stderr)

    # 零件运行时与可选样式表随脚手架拷进项目 vendor/（离线可渲染，无需联网）
    import shutil
    assets_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_assets")
    for src_name, rel_dst in (("ctv-parts.js", PARTS_JS), ("ctv-parts.css", PARTS_CSS)):
        src_file = os.path.join(assets_dir, src_name)
        if not os.path.isfile(src_file):
            raise SystemExit(f"[error] 零件库资源缺失：{src_file}")
        dst_file = os.path.join(out_dir, rel_dst)
        os.makedirs(os.path.dirname(dst_file), exist_ok=True)
        shutil.copyfile(src_file, dst_file)

    html = build_free_html(payload, w, h, audio_src, gsap_src)
    write_text_atomic(index_path, html)
    print(f"[free] 骨架已生成：{index_path}（已装入 {PARTS_JS} / {PARTS_CSS}）")
    print("[free] 零件目录：python scripts/parts.py list；看单个零件：python scripts/parts.py show subtitle")
    print(f"[free] 片长 {payload['total_duration']:.2f}s · 画幅 {w}×{h} · "
          f"段落 {len(payload['segments'])} 段 · 音频 {audio_src or '无（--no-audio）'}")
    print("[free] 下一步：直接编辑 index.html 写你的画面与动画（GSAP / Canvas / WebGL 均可），然后：")
    print(f"  python scripts/run.py --html-project {out_dir} --until check")
    print(f"  python scripts/run.py --html-project {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
