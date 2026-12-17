#!/usr/bin/env python3
"""交付验收：一次跑一套判据，输出统一判词表。

判据仍然在各自的脚本里（`_source_schema.validate_segments_source`、`audit.analyze`、
`check_svg.check_file`、`perceptual.analyze`、`_beats.audit`）——本文件只负责
**组合与汇报**，不重算任何一条。所以判词的真源永远只有一处。

## 三种用法

    # 1) 一套验收（profile）——按体裁/交付阶段挑好的子集
    python scripts/gate.py --profile delivery --source seg.json -o out/

    # 2) 一串检查（check id）——只要其中某一两道
    python scripts/gate.py --check source.contract --check look.hook --source seg.json

    # 3) 只问一个问题：有哪些检查、哪个 profile 包含它
    python scripts/gate.py --list
    python scripts/gate.py --profiles

判词统一成一条记录：`{id, level, msg, where}`：

  level = "hard"  让交付不成立（这件的产物不该被放行）——有 N 条退出码就是 1
        = "soft"  只是建议，改不改由你定
        = "info"  在记录里但不代表有问题

**硬/软不是"重要不重要"，是"过不过"。** `--json` 给程序读。

## 与其它两层的关系

  `_capabilities.py`  答「这一步有什么工具」
  `_routes.py`        答「这个问题该读哪一段」
  `_gate.py`          答「我这份东西过没过、差在哪」

Python 3.9 兼容，只用标准库。
"""
import argparse
import json
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _script_utils import setup_stdio  # noqa: E402
import _gate  # noqa: E402
from _gate import has_hard  # noqa: E402

# 缺件错误里的「这个件是什么、去哪拿」——只给一句人话，不列参数表。
NEED_HINT = {
    "source": lambda a: "缺 --source <segments_source.json>（第 1 步写好的结构化稿件）",
    "manifest": lambda a: "缺 --manifest <timing_manifest.json>（第 2 步配音产出的时间轴）",
    "images": lambda a: "缺 --images <images.json 或 svg 目录>（第 3 步的配图清单／目录）",
    "frames": lambda a: ("缺 --frames <帧目录> 或 --project <项目目录>"
                         "（取帧要 Node+Chrome；见 scripts/perceptual.py）"),
}



# ── 输入一次解析 ────────────────────────────────────────────────────────
# 同一份文件只读一遍、只校验一遍：检查之间共用这一份。解析/契约失败记成
# `_xxx_err`，由用到它的检查各报一条判词——不在这里提前退出，因为别的检查
# 可能根本不需要这个件。

def prepare(args):
    """把输入解析出来放进 args。失败记 `_xxx_err`，不抛。"""
    args = dict(args)
    for key, name in (("source", "_raw_source"), ("manifest", "_manifest"),
                      ("images", "_images")):
        path = args.get(key)
        if not path:
            continue
        try:
            if key == "images" and os.path.isdir(path):
                continue          # svg 目录：不是 JSON，各检查自己读
            args[name] = _read_raw(path)
        except ValueError as e:
            args[name + "_err"] = str(e)
    if args.get("_raw_source") is not None:
        try:
            from _source_schema import validate_segments_source
            args["_source"] = validate_segments_source(args["_raw_source"])
        except ValueError as e:
            args["_source_err"] = str(e)
    if args.get("_manifest") is not None:
        try:
            from _manifest_schema import validate_timing_manifest
            args["_manifest"] = validate_timing_manifest(args["_manifest"])
        except ValueError as e:
            args["_manifest_err"] = str(e)
    if args.get("_images") is not None:
        try:
            from _images_schema import validate_images_json
            args["_images"] = validate_images_json(args["_images"])
        except ValueError as e:
            args["_images_err"] = str(e)
    return args


# ── 各条检查的执行器 ────────────────────────────────────────────────────
# 每个函数只做两件事：调那一处真源、把结果翻成 _gate.verdict()。
# 不许在这里复述判定逻辑——判据在它自己的脚本里，这里抄一遍就会两处各说一套。

def _v(cid, level, msg, where=""):
    return _gate.verdict(cid, level, msg, where)


def _read_raw(path):
    """读 JSON 原文——一次解析，各检查共用（同一份文件不读两遍）。"""
    from _script_utils import read_json_file
    return read_json_file(path)


def _run_source_contract(a):
    """稿件契约：validate_segments_source 抛 ValueError 就是不过。"""
    raw = a.get("_raw_source")
    if raw is None:
        # 原文解析失败（缺文件 / 不是 JSON）在 prep 里就说过了，这里不重复
        return [_v("source.contract", "hard", a.get("_source_err") or "读不了稿件",
                   a["source"])]
    try:
        from _source_schema import validate_segments_source
        validate_segments_source(raw)
    except ValueError as e:
        return [_v("source.contract", "hard", str(e), a["source"])]
    return []


def _audit_verdicts(a):
    """爆款体检的一次分析（四组共用这一份报告，不跑四遍）。"""
    import audit
    return audit.analyze(a["_source"], a.get("_manifest"))


def _run_audit_group(group, a):
    """爆款体检的四组之一：同一份报告里的一个读数。"""
    if a.get("_source") is None:
        # 稿件读不进来：每一组都如实说"没读成"，而不是装作通过
        return [_v("look." + group, "hard",
                   "没法做体检：%s" % (a.get("_source_err") or "读不了稿件"), "")]
    try:
        rep = _audit_verdicts(a)
    except (ValueError, OSError, KeyError) as e:
        return [_v("look." + group, "hard", "没法做体检：%s" % e, "")]
    out = []
    for v in rep["verdicts"]:
        if audit_kind_group(v["kind"]) != group:
            continue
        # audit 的 warn 是「建议改」→ soft；hint 是「可以听听」→ info。
        # 这一层只报不拦（audit 自己也是只报不拦），所以没有 hard。
        out.append(_v("look." + group, "soft" if v["level"] == "warn" else "info",
                      v["msg"], v["seg"] or ""))
    return out


def audit_kind_group(kind):
    """audit 的 kind → 四组之一。分组真源在 audit._GROUPS（这里只转出）。"""
    import audit
    return audit._KIND_GROUP.get(kind, "")


def _svg_files(images):
    """--images 可以是 images.json（取其引用的 svg）或一个 svg 目录。"""
    if os.path.isdir(images):
        from check_svg import collect
        return collect([images])
    from _images_schema import load_images_json
    data = load_images_json(images)
    files = []
    for entry in data.values():
        if not isinstance(entry, dict):
            continue
        src = entry.get("src")
        if not isinstance(src, str) or not src.lower().endswith(".svg"):
            continue
        # images.json 的 src 相对项目目录；这里只认它指向的绝对/相对路径
        p = src if os.path.isabs(src) else os.path.join(os.path.dirname(images), src)
        if os.path.isfile(p):
            files.append(p)
    return files


def _run_svg(a):
    """SVG 静态自查：check_svg.check_file 的 error → hard，warn → soft。"""
    from check_svg import check_file
    from _theme import DEFAULT_THEME
    try:
        files = _svg_files(a["images"])
    except (ValueError, OSError) as e:
        return [_v("look.svg", "hard", "读不了配图清单：%s" % e, a["images"])]
    if not files:
        # 没有 svg（这一稿走文字页/画布占位）不是错：记一条 info，别硬塞 hard。
        return [_v("look.svg", "info", "没有可查的 SVG（这一稿没有配图 svg，跳过）",
                   a["images"])]
    out = []
    for f in files:
        # 版式按每个文件自己推：混用目录（槽位图 + 整页画布）要 auto 才对
        box = {}
        errors, warns = check_file(f, "auto", a.get("aspect", "portrait"),
                                   DEFAULT_THEME, resolved=box)
        for e in dict.fromkeys(errors):
            out.append(_v("look.svg", "hard", e, f))
        for w in dict.fromkeys(warns):
            out.append(_v("look.svg", "soft", w, f))
    return out


def _run_canvas(a):
    """科普专项：beats 与推演步数对得上（_beats.audit）。"""
    from _beats import audit as beats_audit
    from _manifest_schema import load_timing_manifest
    manifest = a.get("_manifest")
    if manifest is None:
        return [_v("look.canvas", "hard", a.get("_manifest_err") or "读不了时间轴",
                   a["manifest"])]
    images = a.get("_images")
    if a.get("images") and images is None:
        return [_v("look.canvas", "hard", a.get("_images_err") or "读不了配图清单",
                   a["images"])]
    errs, warns, _note = beats_audit(manifest, images)
    out = [_v("look.canvas", "hard", m, a["manifest"]) for m in errs]
    out += [_v("look.canvas", "soft", m, a["manifest"]) for m in warns]
    return out


def _run_perceive(a):
    """观感门禁：perceptual.analyze 的 issues——默认 error → hard。

    两种取帧路径：`--frames` 有现成帧（CI 可缓存），`--project` 当场取帧。
    """
    import perceptual
    manifest = a.get("_manifest")
    if manifest is None:
        return [_v("look.perceive", "hard", a.get("_manifest_err") or "读不了时间轴",
                   a["manifest"])]

    frames = a.get("frames")
    if frames:
        pairs = perceptual._scan_frames(frames)
        if not pairs:
            return [_v("look.perceive", "hard",
                       "帧目录里没有 frame-N-at-Xs.png：%s" % frames, frames)]
    elif a.get("project"):
        try:
            from perceptual import sample_times
            times = sample_times(manifest["segments"])
            all_t = sorted({t for ts in times.values() for t in ts})
            out_dir = a.get("out") or os.path.join(a["project"], "perceptual")
            pairs = perceptual._snapshot(a["project"], all_t,
                                         os.path.join(out_dir, "frames"),
                                         ["npx", "--yes", perceptual.hyperframes_spec()])
        except Exception as e:  # noqa: BLE001 - 取帧是外部进程，什么都能抛
            return [_v("look.perceive", "hard", "取帧失败：%s" % e, a["project"])]
    else:
        return [_v("look.perceive", "hard", NEED_HINT["frames"](a), "")]

    result = perceptual.analyze([{"t": t, "path": p} for t, p in pairs],
                                manifest["segments"],
                                aspect=a.get("aspect", "portrait"))
    out = []
    for it in result.get("issues") or []:
        sev = it.get("severity") or perceptual.severity(it.get("kind"))
        level = "hard" if sev == perceptual.ISSUE_ERROR else "soft"
        out.append(_v("look.perceive", level, it.get("msg", ""), it.get("seg") or ""))
    return out


_RUNNERS = {
    "source.contract": _run_source_contract,
    "look.svg": _run_svg,
    "look.canvas": _run_canvas,
    "look.perceive": _run_perceive,
}
for _g in ("hook", "rhythm", "payoff", "proof"):
    _RUNNERS["look." + _g] = (lambda g: (lambda a: _run_audit_group(g, a)))(_g)


def run_checks(ids, args):
    """按 id 顺序跑一串检查，返回 {id: [verdict...]}（顺序 = ids 顺序）。"""
    results = {}
    for cid in ids:
        results[cid] = _RUNNERS[cid](args)
    return results


# ── 缺件检查 ────────────────────────────────────────────────────────────

def _missing(ids, args):
    """这些检查要的输入里，哪些这次没给。返回 [(need, 说明)]。"""
    out = []
    for need in _gate.needs_of(ids):
        if need == "images":
            if not args.get("images"):
                out.append((need, NEED_HINT["images"](args)))
        elif need == "frames":
            if not (args.get("frames") or args.get("project")):
                out.append((need, NEED_HINT["frames"](args)))
        elif not args.get(need):
            out.append((need, NEED_HINT[need](args)))
    return out


# ── 展示 ────────────────────────────────────────────────────────────────

def _list_text():
    lines = ["检查（%d 条）：" % len(_gate.check_ids())]
    for cid in _gate.check_ids():
        c = _gate.get(cid)
        lines.append("  %-16s 第 %d 步  %s" % (cid, c["stage"], c["title"]))
        lines.append("      %s" % c["what"])
        lines.append("      要：%s  在：%s" % ("、".join(c["needs"]), c["profile"]))
    return "\n".join(lines)


def _profiles_text():
    lines = ["验收档（%d 个）：" % len(_gate.profile_ids())]
    for name in _gate.profile_ids():
        p = _gate.PROFILES[name]
        lines.append("  %-10s %s" % (name, p["title"]))
        lines.append("      %s" % p["when"])
        lines.append("      检查：%s" % "、".join(p["checks"]))
    return "\n".join(lines)


def _json_shape(agg, profile, ids):
    out = dict(agg)
    out["schema_version"] = _gate.SCHEMA_VERSION
    out["profile"] = profile
    out["checks"] = ids
    return out


# ── CLI ─────────────────────────────────────────────────────────────────

def main(argv=None):
    setup_stdio()
    ap = argparse.ArgumentParser(
        description="交付验收：一次跑一套判据，输出统一判词表（hard 才拦，soft 只报）",
        epilog="三种用法：--profile 一套（delivery/viral/science/quick）｜--check 指定"
               "几条｜--list / --profiles 只看清单。判据不在这里重算——每条仍由它"
               "自己的脚本判（契约校验 / audit / check_svg / perceptual / beats）。")
    ap.add_argument("--profile", default=None,
                    help="一套验收（delivery / viral / science / quick；--profiles 看全）")
    ap.add_argument("--check", action="append", default=None, metavar="ID",
                    help="只跑这一条检查（可重复；--list 看 id）")
    ap.add_argument("--source", help="segments_source.json")
    ap.add_argument("--manifest", help="timing_manifest.json")
    ap.add_argument("--images", help="images.json 或 SVG 目录")
    ap.add_argument("--frames", help="已有帧目录（含 frame-N-at-Xs.png）")
    ap.add_argument("--project", help="HTML 项目目录（当场取帧）")
    ap.add_argument("-o", "--out", default=None, help="取帧/报告的落盘目录")
    ap.add_argument("--aspect", default="portrait", choices=["portrait", "landscape"])
    ap.add_argument("--json", action="store_true", help="把判词表以 JSON 打到 stdout")
    ap.add_argument("--list", action="store_true", help="列出全部检查")
    ap.add_argument("--profiles", action="store_true", help="列出全部验收档")
    args = ap.parse_args(argv)

    if args.list:
        print(_list_text() if not args.json
              else json.dumps({"schema_version": _gate.SCHEMA_VERSION,
                               "checks": [dict(_gate.get(c)) for c in _gate.check_ids()]},
                              ensure_ascii=False, indent=1))
        return 0
    if args.profiles:
        print(_profiles_text() if not args.json
              else json.dumps({"schema_version": _gate.SCHEMA_VERSION,
                               "profiles": {k: dict(v) for k, v in _gate.PROFILES.items()}},
                              ensure_ascii=False, indent=1))
        return 0

    problems = _gate.validate()
    if problems:
        # 注册表本身坏了：这是仓库的问题，不是用户的输入问题
        for p in problems:
            print("[gate] 注册表坏了：%s" % p, file=sys.stderr)
        return 2

    try:
        ids = _gate.resolve(profile=args.profile, checks=args.check)
    except ValueError as e:
        print("[gate] %s" % e, file=sys.stderr)
        return 2

    a = {"source": args.source, "manifest": args.manifest, "images": args.images,
         "frames": args.frames, "project": args.project, "out": args.out,
         "aspect": args.aspect}
    miss = _missing(ids, a)
    if miss:
        for _need, msg in miss:
            print("[gate] %s" % msg, file=sys.stderr)
        print("[gate] 这批检查要的输入：%s（--list 看每条要什么）"
              % "、".join(_gate.needs_of(ids)), file=sys.stderr)
        return 2

    a = prepare(a)
    agg = _gate.aggregate(run_checks(ids, a))
    if args.json:
        print(json.dumps(_json_shape(agg, args.profile, ids),
                         ensure_ascii=False, indent=1))
    else:
        print(_gate.format_text(agg, title="交付验收"))
    return 1 if has_hard(agg) else 0


if __name__ == "__main__":
    sys.exit(main())
