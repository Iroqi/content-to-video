#!/usr/bin/env python3
"""零件目录 CLI：列出 / 查看可拼装的时间轴零件（签名、参数、可复制的调用片段）。

零件实现在 `scripts/_assets/ctv-parts.js`（挂 `window.CTVParts`），
`free_project.py` 会自动把它与可选样式表 `vendor/ctv-parts.css` 拷进项目。
零件不是版式：没有任何 HTML 结构被锁死，按需取一两个、改完参数或整段忽略都行。

用法：
    python scripts/parts.py list [--json]
    python scripts/parts.py show <id> [--json]

仅依赖标准库，Python 3.9+。
"""
import argparse
import json
import os
import sys

sys.dont_write_bytecode = True

# 目录顺序即 list 输出顺序。id 必须与 ctv-parts.js 暴露给 CTVParts 的函数名一致
# （tests 会在 Node/vm 沙箱里真加载 JS 对账，防止文档写了零件、运行时却没导出）。
CATALOG = [
    {
        "id": "subtitle",
        "title": "跟句字幕轨",
        "signature": "P.subtitle(tl, mount, opts?) -> HTMLElement[]",
        "summary": "直接读 window.__TIMING__ 的逐句时间与 speaker，把字幕挂进指定容器；"
                   "整句切换、逐字点亮（卡拉OK）或逐字出现三种手感任选，不规定字幕条长什么样。",
        "params": [
            "mount：CSS 选择器或 HTMLElement；不存在时自动在 #root 底部建一个绝对定位容器",
            "opts.mode：'clean'（默认，整句切换）| 'karaoke'（逐字点亮）| 'type'（逐字出现）",
            "opts.speaker：默认 true，有 speaker 时在行首挂标签",
            "opts.color / activeColor：基础字色与点亮色；opts.fontSize / bottom 可选覆盖",
            "opts.atOffset：整体提前/延后秒数（默认 0）",
        ],
        "example": "const P = window.CTVParts;\nP.subtitle(tl, '#subtitle', { mode: 'karaoke', activeColor: '#7dd3fc' });",
    },
    {
        "id": "revealChars",
        "title": "逐字揭示",
        "signature": "P.revealChars(tl, target, opts?) -> HTMLElement[]",
        "summary": "把标题或结论句拆成字符 span，按错峰补间浮入；适合做金句落点，不适合长段落正文。",
        "params": [
            "opts.at：开始的绝对秒数（一般取该句 start_time）",
            "opts.duration：单字补间时长（默认 0.45s）；opts.stagger：字间隔（默认 0.025s）",
            "opts.y / scale / ease：位移初值、缩放初值与缓动（默认 y=18、power2.out）",
        ],
        "example": "const s0 = P.sentences()[0];\nP.revealChars(tl, '.hero-title', { at: s0.start_time, stagger: 0.035, y: 28 });",
    },
    {
        "id": "typewriter",
        "title": "打字机",
        "signature": "P.typewriter(tl, target, opts?) -> HTMLElement",
        "summary": "逐字写出文本；可带一个随打字推进、写完自动消失的块状光标，纯数值补间不抖。",
        "params": [
            "opts.at：开始秒数；opts.duration：总秒数（默认按字数 × 0.045s 估算）",
            "opts.text：要写出的文字（默认取元素初始 textContent）",
            "opts.cursor / cursorChar：是否显示未打完时的光标（默认 false）",
        ],
        "example": "P.typewriter(tl, '#code-line', { at: 2.4, text: 'entropy += heat * dt', cursor: true });",
    },
    {
        "id": "count",
        "title": "数字滚动",
        "signature": "P.count(tl, target, opts?) -> HTMLElement",
        "summary": "数字从初值滚到终值，单位/前后缀独立拼接不丢字；支持小数位与千分位。",
        "params": [
            "opts.to（或元素 data-to）：终值；opts.from：初值（默认 0）",
            "opts.at / duration：开始时刻与滚动秒数（默认 1.2s）",
            "opts.decimals：小数位（默认按 to 的小数位推断）；opts.prefix / unit（或 data-unit）",
            "opts.comma：千分位分隔（默认 true）",
        ],
        "example": "P.count(tl, '#stat-num', { at: 4.2, to: 128.6, unit: '%', duration: 1.4 });",
    },
    {
        "id": "draw",
        "title": "SVG 描边生长",
        "signature": "P.draw(tl, target, opts?) -> Array",
        "summary": "对 path/circle/polyline 等 SVG 图形做原生 stroke-dashoffset 描边生长，无需付费插件。",
        "params": [
            "target：单个 SVG 元素、CSS 选择器或元素数组",
            "opts.at / duration：开始时刻与描边时长（默认 1.2s）；opts.stagger：多路径错峰秒数",
            "opts.ease：默认 'power1.inOut'；opts.from：起始完成度 0–1（默认 0 未画）；"
            "opts.reverse：true 时反向收线到 0（默认 false 画入到 1）",
        ],
        "example": "P.draw(tl, '#orbit path', { at: 1.0, duration: 1.6, stagger: 0.18 });",
    },
    {
        "id": "wipe",
        "title": "擦除转场",
        "signature": "P.wipe(tl, target, opts?) -> HTMLElement",
        "summary": "用同族 clip-path 做方向性揭开或圆形扩散（exit:true 则反向收拢消失），不会插值跳变。",
        "params": [
            "opts.at / duration：时刻与秒数（默认 0.6s）",
            "opts.direction：'left'（默认）| 'right' | 'up' | 'down' | 'circle'",
            "opts.origin：circle 方向的圆心（默认 '50% 50%'）",
            "opts.exit：true 时向外收拢并淡出；opts.ease：默认 'power3.inOut'",
        ],
        "example": "P.wipe(tl, '#panel-b', { at: 6.0, direction: 'circle', origin: '70% 40%', duration: 0.7 });",
    },
    {
        "id": "enter",
        "title": "通用入场预设",
        "signature": "P.enter(tl, target, opts?) -> HTMLElement",
        "summary": "六个常用入场手感（淡入/上浮/左右滑入/弹入/缩放推进），省去每次重写 fromTo 参数。",
        "params": [
            "opts.preset：'fade' | 'rise'（默认）| 'left' | 'right' | 'pop' | 'zoom'",
            "opts.at / duration：开始时刻与时长（默认 0.55s）；opts.distance：位移像素（默认 32）",
            "opts.ease：默认 'power3.out'",
        ],
        "example": "P.enter(tl, '#card-a', { at: 0.3, preset: 'rise', distance: 40 });",
    },
    {
        "id": "sentences",
        "title": "拍平逐句时间轴",
        "signature": "P.sentences(timing?) -> Array<{text,start_time,duration,end,speaker,segId,segTitle}>",
        "summary": "把 window.__TIMING__.segments 里的句子拍平成按 start_time 排序的扁平数组，"
                   "方便你按句索引驱动自己的图形、图表或相机（零件示例里 s0 就这么来）。",
        "params": ["timing（可选）：默认读 window.__TIMING__；返回纯数据数组，不碰 DOM"],
        "example": "const sents = window.CTVParts.sentences();\nconst s0 = sents[0];",
    },
    {
        "id": "splitChars",
        "title": "字符切片工具",
        "signature": "P.splitChars(el, text?) -> HTMLElement[]",
        "summary": "把元素文字拆成 inline 字符 span 并返回数组；想自己写逐字效果时直接用。",
        "params": ["el：目标元素；text（可选）：默认用元素当前 textContent"],
        "example": "const chars = P.splitChars(document.querySelector('.quote'));\ntl.fromTo(chars, { autoAlpha: 0 }, { autoAlpha: 1, stagger: 0.03, immediateRender: true }, 1.2);",
    },
]


def format_list():
    lines = ["零件目录（window.CTVParts · 全部可选、可单独用、可改样式、可完全忽略）："]
    for c in CATALOG:
        lines.append(f"  {c['id']:<13} {c['title']} — {c['summary'].split('；')[0]}")
    lines.append("\n查签名与可复制片段：python scripts/parts.py show <id>")
    lines.append("脚手架默认已带 vendor/ctv-parts.js 与 vendor/ctv-parts.css："
                 "python scripts/free_project.py --manifest <timing_manifest.json> -o <目录>")
    return "\n".join(lines)


def format_show(entry):
    lines = [f"{entry['id']} · {entry['title']}", f"签名：{entry['signature']}",
             f"作用：{entry['summary']}", "参数："]
    lines += [f"  - {p}" for p in entry["params"]]
    lines += ["示例：", entry["example"],
              "\n提示：at 一律取 window.__TIMING__ 里句子的 start_time，别手抄固定秒数。"]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="无模板零件目录：按需取用、自由改样式。")
    sub = parser.add_subparsers(dest="cmd")
    p_list = sub.add_parser("list", help="列出全部零件")
    p_list.add_argument("--json", action="store_true", help="机器可读 JSON 输出")
    p_show = sub.add_parser("show", help="查看某个零件的签名、参数与示例")
    p_show.add_argument("id", help="零件 id（见 list）")
    p_show.add_argument("--json", action="store_true", help="机器可读 JSON 输出")
    parser.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    cmd = args.cmd or "list"
    if cmd == "list" or (cmd is None):
        if getattr(args, "json", False):
            print(json.dumps(CATALOG, ensure_ascii=False, indent=2))
        else:
            print(format_list())
        return 0
    entry = next((c for c in CATALOG if c["id"] == args.id), None)
    if entry is None:
        known = "、".join(c["id"] for c in CATALOG)
        print(f"[error] 未知零件 id：{args.id}（可选：{known}）", file=sys.stderr)
        return 2
    if getattr(args, "json", False):
        print(json.dumps(entry, ensure_ascii=False, indent=2))
    else:
        print(format_show(entry))
    return 0


if __name__ == "__main__":
    sys.exit(main())
