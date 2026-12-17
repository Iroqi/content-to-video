#!/usr/bin/env python3
"""路由查询 CLI：此刻卡住了，问一句，答你该读哪一节。

    python scripts/lookup.py "画面空"          # 症状 → 文档节
    python scripts/lookup.py "字幕太长" --stage 1
    python scripts/lookup.py --list            # 全表（49 条）
    python scripts/lookup.py --gaps            # 哪些问题还没有人答
    python scripts/lookup.py --json "动画不动"

与 `capability.py list` 的分工：那个答「这一步有什么工具」，这个答「我现在遇到
这个问题，该读哪一段」。数据真源是 `scripts/_routes.py`，本文件只是一层壳。
"""
import argparse
import json
import os
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _routes as R  # noqa: E402
from _script_utils import setup_stdio  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read_heading_section(route):
    """取那一节的正文（到下一个同级或更高级标题为止），用来数 cost_bytes。"""
    path = os.path.join(ROOT, route["doc"])
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return "", 0
    start = None
    level = 0
    for i, line in enumerate(lines):
        if line.startswith("#"):
            hs = line.lstrip("# ").strip()
            if route["heading"] in hs:
                start = i
                level = len(line) - len(line.lstrip("#"))
                break
    if start is None:
        return "", 0
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if lines[j].startswith("#"):
            lv = len(lines[j]) - len(lines[j].lstrip("#"))
            if lv <= level:
                end = j
                break
    body = "\n".join(lines[start:end])
    return body, len(body.encode("utf-8"))


def _bigrams(text):
    """中文按二字组，英文/数字按整词：两种切法都能互相比长度。"""
    text = text.lower()
    out = set()
    for tok in re.findall(r"[a-z0-9_]+|[^\sa-z0-9_]+", text):
        if re.fullmatch(r"[a-z0-9_]+", tok):
            out.add(tok)
        else:
            for i in range(len(tok) - 1):
                out.add(tok[i:i + 2])
    return out


def _norm(text):
    """去掉空白与标点、统一小写：中文问法里的空格和标点不该影响命中。"""
    return re.sub(r"[\s\W_]+", "", text.lower())


def _coverage(query, keyword):
    """二元组覆盖率：中文按相邻两字切，英文/数字按整词。

    问「画面空」时和「画面太满」的二元组只共「画面」一个——1 个/2 个 = 0.5，
    而和「画面（SVG 与配图）」那档的「画面没东西」共「画面」+「面空」= 1.0。
    用字集合会丢掉顺序（「画面空」和「画面太满」会算出同一份重叠），
    用二元组才看得出「空」接在「面」后面。
    """
    def grams(t):
        toks = re.findall(r"[a-z0-9_]+|[^\sa-z0-9_]+", _norm(t))
        g = set()
        for tok in toks:
            if re.fullmatch(r"[a-z0-9_]+", tok):
                if len(tok) > 3:
                    g.add(tok)
            elif len(tok) == 1:
                g.add(tok)
            else:
                for i in range(len(tok) - 1):
                    g.add(tok[i:i + 2])
        return g
    qg, kg = grams(query), grams(keyword)
    if not qg or not kg:
        return 0.0, 0.0
    shared = len(qg & kg)
    return shared / len(qg), shared / len(kg)


# 中文问法里最常挂的虚词/程度词。不去掉它们，二元组覆盖率会被摊薄：
# 「字幕太长」的二元组是 {字幕,幕太,太长}，而目录里的词是「字幕」——
# 只剩 1/3。去掉之后问的是同一件事，覆盖率就对得上了。
_SOFT = ("太长了", "太长", "怎么办", "怎么", "如何", "为什么", "为什么",
         "有没有", "能不能", "行不行", "什么", "哪个", "哪里", "哪个",
         "的", "了", "吗", "呢", "啊", "吧", "是", "在", "和", "与", "我", "个")


def _strip_soft(text):
    for w in _SOFT:
        text = text.replace(w, "")
    return text


def _score(query, route):
    """打分：覆盖率 × 长度优势 + 整词命中加成；标题命中单独封顶。

    不用「包含」单独排名（最短的词永远赢：「字幕太长」会命中「字幕」），也不用
    Dice（长词被摊薄）。用三层：
      coverage = 查询的二元组有多少落在关键词里（答「说的是一件事吗」）
      长度优势 = 关键词比查询多几个字就加点分（「字幕太长」4 字压过「字幕」2 字）
      整词命中 = 查询或关键词整体落在对方里，+60
    """
    q_raw = _norm(query)
    if not q_raw:
        return 0
    # 虚词只在查询里剥（「有没有 X」「怎么 X」）；关键词原样比——
    # 目录里的「字幕太长」是症状本身，剥掉「太长」就和「字幕」没差别了。
    q = _strip_soft(q_raw) or q_raw
    best = 0.0
    for k in route["keywords"]:
        kl = _norm(k)
        if not kl:
            continue
        coverage, _ = _coverage(q, kl)
        if coverage == 0:
            continue
        v = 100.0 * coverage + 6.0 * max(0, len(kl) - len(q))
        if kl in q_raw or q_raw in kl:
            v += 60.0          # 整词包含
        best = max(best, v)
    # 章节名就是用户原话 → 封顶：标题是完整句子，命中就是强信号
    if q_raw in _norm(route["heading"]):
        best = max(best, 300.0)
    return best


def _fmt(route, body, size):
    return ("[%s] %s\n    %s「%s」\n    %s\n    %s\n    %d 字节"
            % (route["id"], route["when"], route["doc"], route["heading"],
               " / ".join(route["keywords"][:6]), route["level"], size))


def main(argv=None):
    setup_stdio()
    p = argparse.ArgumentParser(
        prog="lookup.py",
        description="按症状查文档节：问一句，答该读哪一节。")
    p.add_argument("query", nargs="?", help="症状词，例如「画面空」")
    p.add_argument("--stage", type=int, choices=(1, 2, 3, 4), help="只看第几步")
    p.add_argument("--list", action="store_true", help="列全部路由")
    p.add_argument("--gaps", action="store_true", help="只看还没人答的问题")
    p.add_argument("--json", action="store_true", help="机器可读")
    p.add_argument("--limit", type=int, default=5, help="最多返回几条")
    a = p.parse_args(argv)

    problems = R.validate_routes()
    if problems:
        print("[error] 路由表自校验没过：", file=sys.stderr)
        for x in problems:
            print("  - " + x, file=sys.stderr)
        return 1

    if a.list:
        rows = R.ROUTES if not a.stage else [r for r in R.ROUTES if r["stage"] == a.stage]
        if a.json:
            print(json.dumps([
                {"id": r["id"], "stage": r["stage"], "doc": r["doc"],
                 "heading": r["heading"], "level": r["level"],
                 "when": r["when"]} for r in rows],
                ensure_ascii=False, indent=2))
            return 0
        print("路由 —— %d 条" % len(rows))
        for r in rows:
            print("  %-22s %s「%s」" % (r["id"], r["doc"], r["heading"]))
        return 0

    if a.gaps:
        # 「缺口」是文档里没有被任何路由指到的 section 标题。
        # 只扫 references/ 下的 ### 级（更深更细，不当作入口）。
        covered = {(r["doc"], r["heading"]) for r in R.ROUTES}
        gaps = []
        import glob
        for path in sorted(glob.glob(os.path.join(ROOT, "references", "*.md"))):
            rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
            with open(path, encoding="utf-8") as f:
                lines = f.read().splitlines()
            for line in lines:
                if re.match(r"^### ", line):
                    h = line[4:].strip()
                    if not any(d == rel and h in c for d, c in covered):
                        gaps.append((rel, h))
        if a.json:
            print(json.dumps([{"doc": d, "heading": h} for d, h in gaps],
                             ensure_ascii=False, indent=2))
            return 0
        print("没人指到的 ### 级小节（%d 个）：" % len(gaps))
        for d, h in gaps:
            print("  %s「%s」" % (d, h))
        return 0

    if not a.query:
        p.error("给一个症状词，或用 --list / --gaps")

    hits = []
    for r in R.ROUTES:
        if a.stage and r["stage"] != a.stage:
            continue
        s = _score(a.query, r)
        if s > 0:
            hits.append((s, r))
    # 同分时看「命中的词和查询差几个字」：差得越少越具体。
    # 「有没有生图」去掉虚词是「生图」，和关键词「生图」差 0 字；「没有生图能力」差 4 字。
    def _gap(r):
        qq = _strip_soft(_norm(a.query))
        best = 99
        for k in r["keywords"]:
            kk = _strip_soft(_norm(k))
            if kk and (qq in kk or kk in qq):
                best = min(best, abs(len(kk) - len(qq)))
        return best
    hits.sort(key=lambda x: (-x[0], _gap(x[1]), x[1]["id"]))
    hits = hits[:a.limit]

    if a.json:
        out = []
        for s, r in hits:
            _, size = _read_heading_section(r)
            out.append({"id": r["id"], "score": s, "doc": r["doc"],
                        "heading": r["heading"], "level": r["level"],
                        "when": r["when"], "cost_bytes": size})
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if not hits:
        print("没有匹配。试试 --list 看全部，或换一个更口语的说法。")
        return 1
    print("「%s」→ 可能该读这些：" % a.query)
    for s, r in hits:
        body, size = _read_heading_section(r)
        print(_fmt(r, body, size))
    return 0


if __name__ == "__main__":
    sys.exit(main())
