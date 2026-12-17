#!/usr/bin/env python3
"""检查「症状 → 文档节」路由表没有漂（只依赖标准库）。

路由表（scripts/_routes.py）里每条都写着 `doc` + `heading`：那是「此刻卡住了，
该读哪一节」的答案。它是第二份副本——第一份是文档自己的标题——所以必须有
一道闸盯着它：

1. 每条路由的 `heading` 在它指的文档里真的存在（改标题忘改路由 → 这里红）；
2. `doc` 文件真的存在（文档改名 → 这里红）；
3. `id` 不重复、`stage` / `level` 取值合法（枚举写错 → 这里红）。

`tests/test_routes.py` 已经在 unittest 里守了同一批断言；这道闸存在的理由和
`check_docs` 一样：维护者跑门禁、不跑全量测试时也要能发现文档被改坏了。

用法：python tests/check_routes.py        # 有漂移时退出码 1
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import _routes as R  # noqa: E402


def main():
    problems = R.validate_routes()
    if problems:
        for p in problems:
            print("[drift] %s" % p)
        print("\n%d 条路由漂了 —— 改标题/改名时同步 scripts/_routes.py" % len(problems))
        return 1
    print("路由表一致：%d 条，全部指到真实标题。" % len(R.ROUTES))
    return 0


if __name__ == "__main__":
    sys.exit(main())
