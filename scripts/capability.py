#!/usr/bin/env python3
"""能力接口 CLI：查目录 → 看能力卡 → 按能力名调用。

    python scripts/capability.py list                 # 有哪些能力、各自什么时候用
    python scripts/capability.py list --stage 3       # 只看第 3 步
    python scripts/capability.py show tts.synthesize  # 一张卡：输入/输出/退出码/示例/文档
    python scripts/capability.py list --json          # 给程序或模型读（schema_version）
    python scripts/capability.py list --tier optional # 只看可以整段跳过的能力
    python scripts/capability.py show svg.check --json
    python scripts/capability.py run svg.check -- images/ --layout auto

`run` 把 `--` 之后的参数**原样**转给该能力的入口脚本，退出码**原样**返回：
参数与默认值只认入口脚本自己的 `--help`（单一真源，不在目录里抄第二份）。
目录数据与校验真源是 scripts/_capabilities.py；本文件只是一层壳，不认识任何
业务逻辑。

Python 3.9 兼容，只用标准库。
"""
import argparse
import json
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _capabilities as C  # noqa: E402
from _script_utils import setup_stdio  # noqa: E402

PROG = "capability.py"


def _fail(msg, code=2):
    print("[error] %s" % msg, file=sys.stderr)
    return code


def _catalog_or_report():
    """取目录并自校验：目录坏了是源码维护问题，不能让它假装正常。"""
    problems = C.validate_catalog()
    if problems:
        for p in problems:
            print("[error] 能力目录校验失败：%s" % p, file=sys.stderr)
        return None
    return C.catalog()


def _unknown(cap_id):
    known = "、".join(C.ids())
    return _fail("未知能力 '%s'。可用能力：%s" % (cap_id, known))


def _fmt_list(caps, stage=None, tier=None):
    if stage is not None:
        caps = [c for c in caps if c["stage"] == stage]
    if tier is not None:
        caps = [c for c in caps if c["tier"] == tier]
    if not caps:
        return "这一步（或这个可选档）没有能力。"
    width = max(len(c["id"]) for c in caps)
    lines = ["%s  步  取舍  做什么" % "id".ljust(width)]
    for c in caps:
        lines.append("%s  %d   %s  %s —— %s"
                     % (c["id"].ljust(width), c["stage"],
                        "必经" if c["tier"] == "required" else "可选",
                        c["title"], c["summary"]))
    lines.append("")
    lines.append("看一张卡：python scripts/%s show <id>；机器可读：list --json；"
                 "按能力调用：run <id> -- [参数]" % PROG)
    lines.append("这一列是「不调它链还走不走得通」：必经 = 少它交付物不成立；可选 = 旁路，"
                 "不调它照样走（`list --tier optional` 只看可跳过的）。")
    return "\n".join(lines)


def _fmt_show(cap):
    lines = ["%s · %s（第 %d 步）" % (cap["id"], cap["title"], cap["stage"])]
    lines.append("  做什么  %s" % cap["summary"])
    lines.append("  何时用  %s" % cap["when"])
    lines.append("  入口    %s" % cap["entry"])
    lines.append("  取舍    %s（%s）"
                 % ("必经" if cap["tier"] == "required" else "可选",
                    C.TIERS[cap["tier"]]))
    lines.append("  输入    %s" % ("、".join(cap["inputs"]) or "（无）"))
    lines.append("  输出    %s" % ("、".join(cap["outputs"]) or "（无产物，判词写 stdout）"))
    lines.append("  退出码  %s" % cap["exit"])
    lines.append("  示例    %s" % cap["example"])
    lines.append("  文档    %s" % "、".join(cap["docs"]))
    return "\n".join(lines)


def _cmd_run(rest):
    """`run <id> [--] [args…]`：手动分发，避免 argparse 吞掉入口脚本自己的参数。"""
    if not rest or rest[0] in ("-h", "--help"):
        print("用法：python scripts/%s run <能力 id> [--] [该能力入口的参数…]\n"
              "  参数原样转交，退出码原样返回；例：\n"
              "  python scripts/%s run svg.check -- images/ --layout auto"
              % (PROG, PROG))
        return 0
    cap_id = rest[0]
    args = rest[1:]
    if args and args[0] == "--":
        args = args[1:]
    if _catalog_or_report() is None:
        return 1
    if C.get(cap_id) is None:
        return _unknown(cap_id)
    return C.invoke(cap_id, args).returncode


def main(argv=None):
    setup_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "run":
        return _cmd_run(argv[1:])

    ap = argparse.ArgumentParser(
        prog=PROG,
        description="能力接口：查目录、看能力卡、按能力名调用（目录真源 scripts/_capabilities.py）")
    ap.add_argument("action", nargs="?", choices=("list", "show"), default="list",
                    help="list 列目录（默认）；show <id> 看一张卡；run <id> 调用")
    ap.add_argument("id", nargs="?", help="show 的能力 id")
    ap.add_argument("--json", action="store_true", dest="as_json",
                    help="机器可读输出（带 schema_version）")
    ap.add_argument("--stage", type=int, choices=[1, 2, 3, 4],
                    help="list 只看某一步（1 写稿 / 2 配音 / 3 配图 / 4 出片）")
    ap.add_argument("--tier", choices=sorted(C.TIERS),
                    help="list 只看必经或可选（optional = 不调它链照样走）")
    args = ap.parse_args(argv)

    caps = _catalog_or_report()
    if caps is None:
        return 1

    if args.action == "show":
        if not args.id:
            return _fail("show 需要一个能力 id；可用能力：%s" % "、".join(C.ids()))
        cap = C.get(args.id)
        if cap is None:
            return _unknown(args.id)
        if args.as_json:
            print(json.dumps({"schema_version": C.SCHEMA_VERSION, "capability": cap},
                             ensure_ascii=False, indent=2))
        else:
            print(_fmt_show(cap))
        return 0

    if args.id:
        return _fail("list 不接受位置参数 '%s'；看一张卡用 show %s" % (args.id, args.id))
    caps = [c for c in caps if args.stage is None or c["stage"] == args.stage]
    if args.tier is not None:
        caps = [c for c in caps if c["tier"] == args.tier]
    if args.as_json:
        # 词表一起给出来：消费方不必再翻源码就知道输出契约名指的是什么。
        print(json.dumps({"schema_version": C.SCHEMA_VERSION,
                          "artifacts": C.ARTIFACTS,
                          "capabilities": caps},
                         ensure_ascii=False, indent=2))
    else:
        print(_fmt_list(caps))
    return 0


if __name__ == "__main__":
    sys.exit(main())
