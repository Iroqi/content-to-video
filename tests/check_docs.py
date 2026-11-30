#!/usr/bin/env python3
"""维护者工具：检查文档里的「章节」交叉引用是否真实存在（只依赖标准库）。

形如 `SKILL.md「环境」`、`references/writing.md「字段规范」` 的引用，目标文件里
必须有一个标题（# 开头的行）包含该章节名；另外扫描 scripts/*.py 与 scripts/_assets/
下的同类引用（references 前缀可省略，裸文件名按 references/ → 根目录解析）。
改标题、瘦身 SKILL.md 之后跑一次，能抓住"引用了已经不存在的章节"。

术语表锁：别称清单**内联**在这里（曾用 references/glossary.md 登记，术语表
文件已随"各文档一致化"删除——一致化的成果就是正文只用规范词，锁只保留防
回潮的扫描，不保留第二份文档）。别称出现在正文里就是术语漂移，一义一词
靠这个锁住。

顺带量一次 SKILL.md 的行数：它是每次调用必然整份进上下文的那一份，超出上限
说明细节又爬回主文档了，该下沉到 references/。

还有一道「钉固包名对账」：文档里的命令示例写死了 `hyperframes@<版本>`，那是
`_render_backend.DEFAULT_HYPERFRAMES_SPEC` 的第二份——升级时不带着改，读者
敲的就是一个已经弃用的版本。

还有一道「官方门禁噪声表对账」：`_render_backend.GATE_NOISE_CODES` 是判读的真源，
`references/rendering.md` 是给人看的那份复制品。复制品会漂——代码登记了、文档没写，
读者就以为那是新错误；文档写了、代码漏了，那条会被当成 error 拦下来。两边逐码对账。

还有一道「门禁清单对账」：`tests/check_*.py` 是实有的闸，CI 与 README「验证」节
是它的两份复制品。对账认的是**真正会执行的命令行**（`python tests/check_x.py`），
不是全文任意出现的脚本名：把一道闸注释掉、改成 `echo '…check_x.py…'`、或在命令
尾巴挂 `|| true`，全文搜文件名照样命中，于是「清单三方一致、闸却根本没跑」。
三处逐条命令行对账，连目录节那个手写的「几道」一起锁。

用法：python tests/check_docs.py          # 有悬空引用或漂移时退出码 1
"""
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REF = re.compile(
    # 文件名里允许连字符：`\w` 不含 `-`，收窄成 `[\w.]` 会让
    # 「`references/tts-pipeline.md`「契约」」这类引用整条匹配不上，退化成
    # 匹配末段 `pipeline.md` 这个**另一个文件**——检查器于是对着错误的文件
    # 报悬空。现网没有带连字符的文档了（`svg-motion.md` 已并入 `motion.md`），
    # 但字符类照旧放宽，免得下一份带连字符的文档又踩同一个坑。
    r"(SKILL\.md|references/[\w.-]+\.md|[\w.-]+\.md)`?"
    r"\s*的?\s*[（(]?\s*「([^」]+)」")

# references/ 的 H1 模板：`第 N 步 · 主题`（N ∈ 1..4，步骤文档都带这一步号）。
# 锁模板是为了不让下一份新文档自创「第 N 步深度参考：…」之类的第二套——步骤
# 文档必须共用同一种 H1 模板，读者一眼对得上"哪份是第几步的正文"。
H1_REF = re.compile(r"^# 第 [1-4] 步 · ")

# 术语表锁（内联，原 glossary.md 的别称列）：别称只允许出现在正文之外，其它
# 文件再用就是漂移。词边界匹配（前后都不是中文字符/字母数字）：「整页画布段」
# 不算用了别称「画布段」（后者是前者的简称，正文一律写完整形式）；单独出现
# 才报。规范词列（槽位/整页画布/导演档/句子流）是正文唯一允许的写法，
# 不需要在这里登记。
ALIASES = ("图栏", "配图框", "C 路线", "画布段", "canvas 段",
           "导演模式", "director 编排", "字幕带")


def _target_path(matched):
    """引用目标 → 仓库内路径：带前缀照用；裸文件名先试 references/ 再试根目录。"""
    matched = matched.strip("`")
    if matched.startswith("references/"):
        return os.path.join(ROOT, matched)
    if matched == "SKILL.md":
        return os.path.join(ROOT, matched)
    for base in ("references", ROOT):
        p = os.path.join(base, matched)
        if os.path.isfile(p):
            return p
    return os.path.join(ROOT, "references", matched)  # 都不存在：报"目标文件不存在"


def headings(path):
    with open(path, encoding="utf-8") as f:
        return [re.sub(r"[`*]", "", ln.lstrip("#").strip())
                for ln in f if ln.lstrip().startswith("#")]


def skill_md_lines():
    with open(os.path.join(ROOT, "SKILL.md"), encoding="utf-8") as f:
        return sum(1 for _ in f)


# SKILL.md 是每次调用**必然整份进上下文**的那一份，所以它的重量直接等于起步
# 代价。细节属于 references/：路由表指过去，别在这里复述一遍。超线说明该下沉
# 细节，而不是把上限调大。
SKILL_MD_MAX_LINES = 150

# references/ 单文件的字节上限。这个数是量出来的，不是拍的：现在最大的一份是
# writing.md 约 20KB，它按"第 1 步 · 写稿"这一个主题组织；look.md 约 18KB，按
# "第 4 步 · 观众这一刻看到什么"组织（版式 + 字幕 + 观感，读者同一人同一流程）。
# 超线通常意味着一个文件又开始服务第二个决策时刻——该拆。
# 上限随真实内容形态校准过（36KB→44KB→20KB）：44KB 那版是按"SVG 画演合一"定的，
# 结果只是给了膨胀空间——两份文件都长到 40KB，读的人一次吞四万字，判据反而更难用。
# 现在按"一次坐下读得完"定档：20KB 约等于一小时能精读并消化的技术文档量。
#
# 为什么只守字节、不守"哪句话该留"：内容臃肿是判断题，判断题写成规则就会变成
# 噪音源（实测一次全面剪除，agent 报出的21KB 候选里有过半不该剪——把"复述报错
# 文案"和"论证为什么"当成同一件事）。字节数是客观的，拦住的是"文件重新膨胀"
# 这个真实发生过的事，其余交给读文档的人判断。
REFERENCE_MAX_BYTES = 20_000


# 官方门禁噪声表的对账真源：代码里的码 → 文档里必须出现 `` `码` ``。
# 表在「官方校验命令」那一节，与它一并落在 rendering.md（第 4 步的执行题）。
# motion.md 只答"该不该动、这一拍怎么写"，答完就到上限了。
NOISE_SOURCE = os.path.join("scripts", "_render_backend.py")
NOISE_DOC = os.path.join("references", "rendering.md")


def noise_codes():
    """从 `_render_backend.py` 里抠出 GATE_NOISE_CODES 的键（不执行模块）。"""
    with open(os.path.join(ROOT, NOISE_SOURCE), encoding="utf-8") as f:
        src = f.read()
    m = re.search(r"^GATE_NOISE_CODES = \{(.*?)^\}", src, re.S | re.M)
    if not m:
        return None
    return set(re.findall(r'"([a-z0-9_]+)":', m.group(1)))


def pinned_package_drift():
    """文档里写死的 `hyperframes@<版本>` 必须与代码钉固的那一份一致。

    与噪声表同形：命令示例要能直接复制粘贴，所以文档里写版本号是必要的
    （不写就得让读者去猜 `CTV_HYPERFRAMES_PACKAGE`）；但它是第二份，升级
    `DEFAULT_HYPERFRAMES_SPEC` 时不带着改，读者敲的就是一个已经被弃用的版本。
    """
    with open(os.path.join(ROOT, NOISE_SOURCE), encoding="utf-8") as f:
        src = f.read()
    m = re.search(r'^DEFAULT_HYPERFRAMES_SPEC = "hyperframes@([\d.]+)"',
                  src, re.M)
    if not m:
        return [(NOISE_SOURCE, "DEFAULT_HYPERFRAMES_SPEC", "?", "读不到钉固版本")]
    want = m.group(1)
    docs = [os.path.join(ROOT, "SKILL.md"), os.path.join(ROOT, "README.md")]
    docs += glob.glob(os.path.join(ROOT, "references", "*.md"))
    bad = []
    for doc in sorted(docs):
        with open(doc, encoding="utf-8") as f:
            text = f.read()
        # 两种写法都要抓：`npx -y hyperframes@0.8.185 …`（命令）与
        # 「口径对着 v0.8.185 实测」（行文）。
        for got in re.findall(r"hyperframes@([\d.]+)", text):
            if got != want:
                bad.append((doc, NOISE_SOURCE, f"hyperframes@{got}",
                            f"文档写的是 {got}，代码钉固的是 {want}"))
        for got in re.findall(r"\bv(\d+\.\d+\.\d+)\b", text):
            if got != want:
                bad.append((doc, NOISE_SOURCE, f"v{got}",
                            f"文档写的是 v{got}，代码钉固的是 {want}"))
    return bad


def noise_table_drift():
    """返回噪声表两边的差异说明（[] = 一致）。"""
    code = noise_codes()
    if code is None:
        return [(NOISE_SOURCE, "GATE_NOISE_CODES", "?", "读不到这张表")]
    with open(os.path.join(ROOT, NOISE_DOC), encoding="utf-8") as f:
        doc = f.read()
    documented = set(re.findall(r"`([a-z][a-z0-9_]{5,})`", doc))
    # 只查单向（代码 → 文档）：漏写的码在文档里根本不存在，读者会把它当新错误；
    # 反方向全是误报——文档里的反引号词还有路径名、字段名、工具名。
    return [(NOISE_SOURCE, NOISE_DOC, c, "代码登记了、文档没写")
            for c in sorted(code - documented)]


# ── 门禁清单对账 ───────────────────────────────────────────────────────────
# 实有的闸是 tests/check_*.py；CI 里真正调用的那几条、README「验证」节给维护者
# 抄的那几条，都是它的复制品。三处必须同一套，否则「本地全绿」不等于「过门禁」。
GATE_CI = os.path.join(".github", "workflows", "ci.yml")
GATE_DOC = "README.md"
# 只认带 tests/ 前缀的调用：scripts/check_svg.py 是生产工具，不是检查脚本。
# 三处统一用「从仓库根跑」的写法；写成 cd tests && python check_x.py 也该被报。
#
# 关键：匹配的是**整条命令行**，不是文件名。全文 `tests/(check_*.py)` 的写法把
# 注释、散文、`echo` 字符串里的脚本名也算成「接了线」——把那一行注释掉，清单
# 依旧三方一致，而闸根本没跑。`run: |` 块里的裸命令、单步的 `run: python …`、
# README 围栏里的命令都要认；`|| true` / `&& …` 这类吞掉退出码的尾巴不认。
GATE_INVOCATION = re.compile(
    r"^(?:-\s*)?(?:run:\s*)?(?:python3?|py)\s+"
    r"(?:(?:-\w+|--[\w-]+)\s+)*"
    r"tests/(check_[a-z_]+\.py)\s*$"
)
GATE_VERIFY = ("## 5. 验证", "## 6. 目录")
GATE_COUNT = re.compile(r"([一二三四五六七八九十]+|\d+)\s*道检查脚本")
CN_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def _gate_files():
    return {os.path.basename(p)
            for p in glob.glob(os.path.join(ROOT, "tests", "check_*.py"))}


def _fenced_commands(text):
    """只取 ``` 围栏里的命令行：正文提一句脚本名不算「列了这条命令」。"""
    return "\n".join(re.findall(r"```[a-zA-Z]*\n(.*?)```", text, re.S))


def _gate_invocations(text):
    """返回文本里真正会执行的 `tests/check_*.py` 命令名集合。

    逐行判断：整行注释跳过，行首必须是 python/py 命令、行尾必须紧跟脚本名。
    这样 `echo '…check_x.py…'`、注释、带 `|| true` 的命令都算「没接线」。
    """
    found = set()
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = GATE_INVOCATION.match(s)
        if m:
            found.add(m.group(1))
    return found


def _ci_gate_blocks_with_multiple_commands(text):
    lines = text.splitlines()
    blocks = []
    i = 0
    while i < len(lines):
        match = re.match(r"^([ ]*)run:\s*\|\s*$", lines[i])
        if not match:
            i += 1
            continue
        indent = len(match.group(1))
        body = []
        i += 1
        while i < len(lines):
            line = lines[i]
            if line.strip() and len(line) - len(line.lstrip(" ")) <= indent:
                break
            body.append(line)
            i += 1
        commands = _gate_invocations("\n".join(body))
        if len(commands) > 1:
            blocks.append(sorted(commands))
    return blocks


def gate_lists(ci_text=None, readme_text=None, files=None):
    """三方对账 + 目录节道数，返回差异说明（[] = 一致）。

    `ci_text` / `readme_text` / `files` 只给测试注入用：门禁不能只会永远绿，
    喂一份删过一行的 README、把某道闸注释掉、或多一个没接线的脚本，
    它必须报得出来。
    """
    files = set(files) if files is not None else _gate_files()
    ci = _read(GATE_CI) if ci_text is None else ci_text
    readme = _read(GATE_DOC) if readme_text is None else readme_text
    problems = []

    for commands in _ci_gate_blocks_with_multiple_commands(ci):
        problems.append((GATE_CI, "CI 失败传播", "、".join(commands),
                         "多道检查不能共用 run 块：Windows pwsh 会覆盖前一条的退出码，"
                         "请拆成独立步骤"))

    verify = readme
    if GATE_VERIFY[0] in readme:
        verify = readme.split(GATE_VERIFY[0], 1)[1]
        if GATE_VERIFY[1] in verify:
            verify = verify.split(GATE_VERIFY[1], 1)[0]
    seen = {
        GATE_CI: _gate_invocations(ci),
        GATE_DOC: _gate_invocations(_fenced_commands(verify)),
    }
    for src, got in seen.items():
        for name in sorted(files - got):
            problems.append((src, "门禁清单", name,
                             "没列 %s —— 本地照文档跑会漏一道闸" % name))
        for name in sorted(got - files):
            problems.append((src, "门禁清单", name,
                             "列了 %s，但 tests/ 里没有这个脚本" % name))

    # 目录节「N 道检查脚本」是同一个数的第二份手写副本，一并锁住。
    m = GATE_COUNT.search(readme)
    if not m:
        problems.append((GATE_DOC, "门禁清单", "?", "目录节找不到「N 道检查脚本」这句"))
    else:
        raw = m.group(1)
        n = int(raw) if raw.isdigit() else CN_DIGITS.get(raw)
        if n != len(files):
            problems.append((GATE_DOC, "门禁清单", raw,
                             "目录节写「%s 道」，tests/ 里实际有 %d 个检查脚本"
                             % (raw, len(files))))
    return problems


def main():
    cache, bad = {}, []
    sources = [os.path.join(ROOT, "SKILL.md")]
    sources += glob.glob(os.path.join(ROOT, "references", "*.md"))
    sources += glob.glob(os.path.join(ROOT, "scripts", "*.py"))
    sources += glob.glob(os.path.join(ROOT, "scripts", "_assets", "*"))
    for src in sorted(sources):
        with open(src, encoding="utf-8") as f:
            text = f.read()
        for m in REF.finditer(text):
            target, name = _target_path(m.group(1)), re.sub(r"[`*]", "", m.group(2)).strip()
            if not os.path.isfile(target):
                bad.append((src, os.path.relpath(target, ROOT), name, "目标文件不存在"))
                continue
            hs = cache.setdefault(target, headings(target))
            if not any(name in h for h in hs):
                bad.append((src, os.path.relpath(target, ROOT), name, "没有标题包含该章节名"))
    # 术语表锁（内联 ALIASES）：别称出现在正文里就是漂移。
    # 词边界匹配（前后都不是中文字符/字母数字）：「整页画布段」不算用了别称
    # 「画布段」（后者是前者的简称，正文一律写完整形式）；单独出现才报。
    for alias in ALIASES:
        pat = re.compile(r"(?<![\w\u4e00-\u9fff])" + re.escape(alias) + r"(?![\w\u4e00-\u9fff])")
        for src in sorted(sources):
            with open(src, encoding="utf-8") as f:
                text = f.read()
            if pat.search(text):
                bad.append((src, "术语表锁", alias, "用了登记的别称，改回规范词"))
    # H1 模板锁：步骤文档的 H1 必须长成 `第 N 步 · 主题`
    for ref in sorted(glob.glob(os.path.join(ROOT, "references", "*.md"))):
        with open(ref, encoding="utf-8") as f:
            first = f.readline().strip()
        if not H1_REF.match(first):
            bad.append((ref, os.path.relpath(ref, ROOT), first,
                        "H1 不是 `第 N 步 · 主题` 模板，改标题或改检查"))
    bad += noise_table_drift()
    bad += pinned_package_drift()
    bad += gate_lists()
    for src, target, name, why in bad:
        print(f"[dangling] {os.path.relpath(src, ROOT)}: {target}「{name}」 — {why}")
    n = skill_md_lines()
    fat = n > SKILL_MD_MAX_LINES
    if fat:
        print(f"[too-fat] SKILL.md {n} 行，超过 {SKILL_MD_MAX_LINES} 行上限 —— "
              "细节下沉到 references/，别在这里复述")
    fat_refs = []
    for ref in sorted(glob.glob(os.path.join(ROOT, "references", "*.md"))):
        size = os.path.getsize(ref)
        if size > REFERENCE_MAX_BYTES:
            fat_refs.append((os.path.relpath(ref, ROOT), size))
    for name, size in fat_refs:
        print(f"[too-fat] {name} {size} 字节，超过 {REFERENCE_MAX_BYTES} 上限 —— "
              "一个文件又服务了第二个决策时刻，该拆")
    print(f"\n{len(bad)} 条悬空引用")
    return 1 if (bad or fat or fat_refs) else 0


if __name__ == "__main__":
    sys.exit(main())
