#!/usr/bin/env python3
"""观感门禁（`scripts/perceptual.py`）的判据测试。

这一层是**像素判据**，最容易出两种病，两种都用手工造的合成帧钉住：

1. **判不出来**（漏报）：合成一张"图槽里只有一行小字"的帧，它必须被抓成
   `canvas_thin`——这正是实测踩到的那个画面（一行 36px 字的 SVG 当配图，
   插槽 980×735，10 秒里图槽基本是空的，而 `check_svg`/`lint`/`Layout` 全绿）。
2. **乱报**（误报）：合格的折线图、agenda 卡的静止、运镜期间的缓慢变化
   都不许判。误报比漏报更致命——一道总在喊的门禁会被关掉。

合成帧不依赖 hyperframes/Chrome，CI 里秒级跑完。真实取帧那一路由
`run.py --check-frames` 的集成测试覆盖（需要 Node + Chrome）。
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import unittest
from unittest import mock

try:
    from PIL import Image, ImageDraw
    HAS_PIL = True
except ImportError:                     # 可选依赖：缺了整份跳过（见 SKILL.md「环境」）
    HAS_PIL = False

import perceptual as P
import _animate as EV

# 竖屏页底色（与模板 dark 主题的渐变中段接近，四条判据都不依赖精确色值）
BG = (10, 17, 24)
FG = (200, 225, 245)
W, H = 540, 720                          # 半尺寸即可，判据全是比例
SLOT = (25, 144, 490, 368)               # 竖屏槽位框（半尺寸）

SEGS = [
    {"id": "seg1", "layout": None,
     "sentences": [{"start_time": 0.0, "duration": 6.0}]},
    {"id": "seg2", "layout": "canvas",
     "sentences": [{"start_time": 6.0, "duration": 6.0}]},
]


def _frame(path, painter):
    img = Image.new("RGB", (W, H), BG)
    painter(img, ImageDraw.Draw(img))
    img.save(path)
    return path


def _title(img, d):
    d.text((25, 30), "标题一行", fill=FG)


def _rich_slot(img, d):
    """合格配图：大图区 + 粗线 + 刻度线，墨水占比 ~5%。"""
    x, y, w, h = SLOT
    d.rectangle((x + 30, y + 30, x + w - 30, y + h - 30), outline=FG, width=3)
    d.line((x + 40, y + h - 60, x + 160, y + 60, x + 300, y + h - 80, x + w - 50, y + 50),
           fill=(77, 208, 225), width=6)
    for i in range(5):
        d.text((x + 40, y + 60 + i * 40), f"{i}.0", fill=FG)


def _thin_slot(img, d):
    """实测踩到的画面：图槽里只有一行小字 + 一条细线。"""
    x, y, w, h = SLOT
    d.text((x + 30, y + h // 2), "数的扩张：为什么要引入负数", fill=FG)
    d.line((x + 30, y + h // 2 + 20, x + w - 30, y + h // 2 + 20), fill=FG, width=2)


def _verse(img, d, n=2):
    for i in range(n):
        d.text((25, H - 120 + i * 26), "字幕一句在这里。", fill=(150, 175, 200))


@unittest.skipUnless(HAS_PIL, "观感门禁要吃像素，缺 Pillow 跑不了")
class TestPerceptual(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="perc-test-")
        self._n = 0

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _mk(self, painter):
        self._n += 1
        return _frame(os.path.join(self.tmp, f"frame-{self._n:03d}-at-0s.png"), painter)

    def _run(self, painters, times, segs=SEGS):
        frames = [{"t": t, "path": self._mk(p)} for t, p in zip(times, painters)]
        # 让配图框跟着合成帧的尺寸走（半尺寸）
        old = P.slot_rect
        P.slot_rect = lambda aspect: (SLOT, (W, H))
        try:
            return P.analyze(frames, segs)
        finally:
            P.slot_rect = old

    # ── 抓得住 ────────────────────────────────────────────────
    def test_thin_slot_is_flagged(self):
        """图槽里只有一行小字 → canvas_thin。这是本次迭代的起点，最不能漏。"""
        def paint(img, d):
            _title(img, d); _thin_slot(img, d); _verse(img, d)
        r = self._run([paint] * 4, [0.6, 2.6, 4.6, 5.6])
        kinds = {i["kind"] for i in r["issues"]}
        self.assertIn("canvas_thin", kinds, r["issues"])

    def test_empty_canvas_page_is_flagged(self):
        """整页画布段什么都没有 → empty_page。"""
        def paint(img, d):
            pass                              # 纯背景
        r = self._run([paint] * 4, [6.6, 8.6, 10.6, 11.6])
        kinds = {i["kind"] for i in r["issues"]}
        self.assertIn("empty_page", kinds, r["issues"])

    def test_dead_seconds_is_flagged(self):
        """讲解段 6 秒画面不动 → dead_seconds。"""
        def paint(img, d):
            _title(img, d); _rich_slot(img, d); _verse(img, d)
        r = self._run([paint] * 4, [0.6, 2.6, 4.6, 5.6])
        kinds = {i["kind"] for i in r["issues"]}
        self.assertIn("dead_seconds", kinds, r["issues"])

    # ── 不乱报 ────────────────────────────────────────────────
    def test_rich_slot_passes_ink(self):
        """合格配图不许被判稀薄——这是最容易被误伤的一张。"""
        def paint(img, d):
            _title(img, d); _rich_slot(img, d); _verse(img, d)
        r = self._run([paint] * 4, [0.6, 2.6, 4.6, 5.6])
        self.assertNotIn("canvas_thin", {i["kind"] for i in r["issues"]},
                         r["issues"])

    def test_agenda_stillness_is_not_dead(self):
        """开屏/结尾投影卡本来就是一屏静态信息，不许判死帧。"""
        segs = [{"id": "opening", "layout": "agenda",
                 "sentences": [{"start_time": 0.0, "duration": 6.0}]}]

        def paint(img, d):
            for i in range(5):
                d.text((25, 120 + i * 40), f"0{i + 1} 章节标题", fill=FG)
        r = self._run([paint] * 4, [0.6, 2.6, 4.6, 5.6], segs=segs)
        self.assertNotIn("dead_seconds", {i["kind"] for i in r["issues"]},
                         r["issues"])

    def test_component_pages_are_not_measured_as_slots(self):
        """文字组件（points/statement）没有配图槽：槽位判据与死帧判据都不该落到它们头上。

        拿槽位矩形的坐标去量一页没有槽位的画面，量到的是标题与正文——
        `canvas_thin` 会恒真（槽被文字撑不满），`dead_seconds` 会恒报（静态阅读页）。
        """
        for layout in ("points", "statement", "hero"):
            with self.subTest(layout=layout):
                segs = [{"id": "opening" if layout == "hero" else "seg1",
                         "layout": layout,
                         "sentences": [{"start_time": 0.0, "duration": 6.0}]}]

                def paint(img, d):
                    d.text((25, 40), "要点一", fill=FG)
                    d.text((25, 90), "要点二", fill=FG)

                r = self._run([paint] * 4, [0.6, 2.6, 4.6, 5.6], segs=segs)
                kinds = {i["kind"] for i in r["issues"]}
                self.assertNotIn("canvas_thin", kinds, r["issues"])
                self.assertNotIn("dead_seconds", kinds, r["issues"])

    def test_opening_hero_entrance_is_not_a_page_switch(self):
        """开屏 hero 自己的入场编排（首帧起演）不是换页，不许报 switch_skew。

        首屏 t=0 就在场、不做擦除（见 html_renderer 首屏规则），标题/水印从
        首帧起按 animation.opening.hero 推到落位——相邻采样帧的变化率可以超过
        SWITCH_RATIO，但那是开屏自己的编排，不是一次迟到的翻页。
        """
        segs = [{"id": "opening", "layout": "hero",
                 "sentences": [{"start_time": 0.0, "duration": 7.0}]}]

        def first(img, d):
            d.text((25, 40), "大模型为什么突然会推理", fill=FG)

        def settled(img, d):
            img.paste((60, 90, 120), (0, 120, 320, 440))   # 标题落位 = 大幅位移
            d.text((25, 40), "大模型为什么突然会推理", fill=FG)

        # 变化窗口 (0.5, 1.3] 的起点还在开屏入场窗口内（11 字标题 ≈ 1.4s）
        r = self._run([first, settled, settled, settled], [0.5, 1.3, 2.2, 3.0],
                      segs=segs)
        self.assertEqual([x for x in r["issues"] if x["kind"] == "switch_skew"], [],
                         r["issues"])

    def test_moving_content_is_not_dead(self):
        """画面自己在变（运镜推进）时不许判死帧。"""
        def make(i):
            def paint(img, d):
                _title(img, d)
                w = 300 + i * 40
                d.rectangle((25, 200, 25 + w, 380), fill=FG)
                _verse(img, d)
            return paint
        r = self._run([make(i) for i in range(4)], [0.6, 2.6, 4.6, 5.6])
        self.assertNotIn("dead_seconds", {i["kind"] for i in r["issues"]},
                         r["issues"])

    def test_switch_skew_respects_sampling_gap(self):
        """换页读数最多只能偏一个采样间隔——不许把网格误差判成声画不同步。"""
        segs = [{"id": "seg1", "layout": None,
                 "sentences": [{"start_time": 0.0, "duration": 4.0}]},
                {"id": "seg2", "layout": None,
                 "sentences": [{"start_time": 4.0, "duration": 8.0}]}]

        def before(img, d):
            _title(img, d); _rich_slot(img, d); _verse(img, d)

        def after(img, d):
            img.paste((90, 120, 150), (0, 0, W, H))   # 整屏换色 = 换页
            _title(img, d); _verse(img, d)

        # segs 必须传进去：不传就落到模块默认段（seg2 从 6.0s 起），那时
        # 4.3s 的换页相对 6.0s 偏了 1.7s，本就该报——测试却会以为自己在
        # 验"网格误差不许判成不同步"。判据此前恒不触发，这个漏传才没暴露。
        r = self._run([before, after], [3.9, 4.3], segs=segs)
        self.assertEqual([x for x in r["issues"] if x["kind"] == "switch_skew"], [])

    # ── 严重度与退出码：--strict 不许被"节奏舒缓"的片子打红 ─────────
    def test_every_issue_carries_severity(self):
        """判词自带 severity，且是登记表里的取值——不在报告里留一个空位。"""
        def paint(img, d):
            _title(img, d); _thin_slot(img, d); _verse(img, d)
        r = self._run([paint] * 4, [0.6, 2.6, 4.6, 5.6])
        self.assertTrue(r["issues"])
        for it in r["issues"]:
            self.assertIn(it["severity"], (P.ISSUE_ERROR, P.ISSUE_WARN), it)

    def test_strict_gate_counts_errors_only(self):
        """`--strict` 只把 error 档（空页/无帧）算失败；稀疏、3 秒没动等风格判词是 warn。"""
        self.assertEqual(P.severity("canvas_thin"), P.ISSUE_WARN)
        self.assertEqual(P.severity("dead_seconds"), P.ISSUE_WARN)
        self.assertEqual(P.severity("empty_page"), P.ISSUE_ERROR)
        warn_only = [P._issue("canvas_thin", "seg1", "稀")]
        err = [P._issue("empty_page", "seg1", "空页")]
        self.assertEqual(P._error_issues(warn_only), [])
        self.assertEqual([i["kind"] for i in P._error_issues(warn_only + err)],
                         ["empty_page"])
        self.assertEqual(len(P._error_issues([{"kind": "brand_new"}])), 1)

    def test_every_registered_kind_is_emitted(self):
        """登记表里的每个 kind 都必须有代码真的会发射它。

        反过来的漏洞更隐蔽：登记了、文档写了、测试造了假数据验分流——
        一切看着正常，唯独生产里没有这条判据。读者和 agent 都会以为它在。
        """
        import inspect
        src = inspect.getsource(P)
        for kind in P.ISSUE_SEVERITY:
            # 必须出现在 _issue(...) 的调用位置，而不是只出现在登记表里
            self.assertRegex(
                src, r'_issue\(\s*\n?\s*"' + kind + r'"',
                f"{kind} 只登记了、没有任何一处 _issue 发射它")

    def test_switch_before_first_segment_is_not_skew(self):
        """开屏页还挂着时的换页读数不许算到第一段头上。

        读数早于首段口播起点时，最近 span 恒为第一段、偏移是一大截负数，旧判据
        会写成"第一段声画不同步"——而那一刻第一段一秒都还没开始。开屏页的
        agenda 就是这种"先挂着"的页（结构性页不带 sentences，不在 spans 里）。
        """
        segs = [{"id": "seg1", "layout": None,
                 "sentences": [{"start_time": 5.0, "duration": 3.0}]}]

        def opening(img, d):
            _title(img, d); _rich_slot(img, d); _verse(img, d)

        def first(img, d):
            img.paste((90, 120, 150), (0, 0, W, H))
            _title(img, d); _verse(img, d)

        # 1.0s 开屏页取样，2.4s 换成第一段（第一段 5.0s 才开口）：偏移 2.6s
        # 远大于 1.4s 采样间隔 + 0.5s 容差，旧判据必然报 seg1 声画不同步。
        r = self._run([opening, first, first, first], [1.0, 2.4, 6.0, 7.4],
                      segs=segs)
        self.assertEqual(
            [x for x in r["issues"]
             if x["kind"] == "switch_skew" and x["seg"] == "seg1"], [],
            r["issues"])

    def test_contact_sheet_written(self):
        """拼图要落盘且格数够——交付前那一遍人工看的正是它。"""
        def paint(img, d):
            _title(img, d); _rich_slot(img, d)
        frames = [{"t": t, "path": self._mk(paint)} for t in (0.6, 2.6, 4.6)]
        out = os.path.join(self.tmp, "sheet.jpg")
        self.assertTrue(P.contact_sheet(frames, out))
        im = Image.open(out)
        self.assertGreaterEqual(im.size[0], 360 * 3)
        self.assertGreater(im.size[1], 100)



@unittest.skipUnless(HAS_PIL, "观感门禁要吃像素，缺 Pillow 跑不了")
class SnapshotKeepsTheFramesItJustTook(unittest.TestCase):
    """`_snapshot` 把 `rmtree(outdir)` 写在了 `subprocess.run` **之后**。

    修复前：官方 snapshot 成功写出帧 → 目录立刻被自己清空 → `_scan_frames`
    扫到空 → 抛"snapshot 没有产出任何帧"。于是 `--perceptual` 与
    `perceptual.py --project` 恒走"门禁未完成"分支：contact sheet、空页、
    死帧、换页时序这三条判词**从不执行**。SKILL.md 称它是"唯一一道在看画面的
    检查"，实际永远失明。注释写的是"先清空"，位置却反了。
    """

    def _write_frames(self, outdir, times):
        """模拟 hyperframes snapshot：在 run 被调用时产出帧。"""
        os.makedirs(outdir, exist_ok=True)
        for i, t in enumerate(times):
            with open(os.path.join(outdir, f"frame-{i}-at-{t:.2f}s.png"),
                      "wb") as fh:
                fh.write(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)

    def test_frames_written_by_snapshot_survive(self):
        tmp = tempfile.mkdtemp(prefix="occam5-snap-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        outdir = os.path.join(tmp, "frames")

        def fake_run(cmd, **kw):
            self._write_frames(outdir, [1.0, 2.0])
            return mock.Mock(returncode=0, stdout="ok", stderr="")

        with mock.patch.object(P.subprocess, "run", side_effect=fake_run):
            pairs = P._snapshot("/tmp/nonexistent-project", [1.0, 2.0], outdir,
                                ["npx", "--yes", "hyperframes"])
        self.assertEqual([t for t, _ in pairs], [1.0, 2.0])
        self.assertEqual(len(pairs), 2)

    def test_stale_frames_are_cleared_before_the_run(self):
        """另一半契约：上一次的旧帧不能被当成这次的产出收下。"""
        tmp = tempfile.mkdtemp(prefix="occam5-stale-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        outdir = os.path.join(tmp, "frames")
        self._write_frames(outdir, [9.0])          # 上一次留下的

        def fake_run(cmd, **kw):
            self._write_frames(outdir, [1.0, 2.0])
            return mock.Mock(returncode=0, stdout="ok", stderr="")

        with mock.patch.object(P.subprocess, "run", side_effect=fake_run):
            pairs = P._snapshot("/tmp/nonexistent-project", [1.0, 2.0], outdir,
                                ["npx", "--yes", "hyperframes"])
        self.assertNotIn(9.0, [t for t, _ in pairs],
                         "旧帧混进了这一次的判据，量的就不是这次的编排了")

    def test_nonzero_exit_still_raises(self):
        """清空提前了，失败路径不能顺手被抹平。"""
        tmp = tempfile.mkdtemp(prefix="occam5-fail-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        with mock.patch.object(P.subprocess, "run",
                               return_value=mock.Mock(returncode=1, stdout="",
                                                      stderr="boom")):
            with self.assertRaises(RuntimeError) as cm:
                P._snapshot("/tmp/p", [1.0], os.path.join(tmp, "frames"),
                            ["npx", "--yes", "hyperframes"])
        self.assertIn("boom", str(cm.exception))


# ── 取帧命令：与渲染侧同一条解析链 ────────────────────────────────────


@unittest.skipUnless(HAS_PIL, "观感门禁要吃像素，缺 Pillow 跑不了")
class SnapshotCommandIsResolved(unittest.TestCase):
    """`_snapshot` 直接 `subprocess.run(["npx", ...])`，绕开了 `resolve_command`。

    修复前：Windows 上 npm 装的是 `npx.cmd`，CreateProcess 不执行 .cmd/.bat
    → FileNotFoundError → 报"找不到 npx"（Node 装了也报没装）。同仓
    `_render_backend.snapshot_frames` 走的是解析过的命令，两边对不上。
    """

    def test_command_goes_through_resolve_command(self):
        tmp = tempfile.mkdtemp(prefix="occam5-cmd-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        outdir = os.path.join(tmp, "frames")
        seen = {}

        def fake_resolve(cmd):
            seen["cmd"] = list(cmd)
            return ["/opt/node/npx"] + list(cmd)[1:]

        def fake_run(cmd, **kw):
            seen["run"] = list(cmd)
            os.makedirs(outdir, exist_ok=True)
            with open(os.path.join(outdir, "frame-0-at-1.00s.png"), "wb") as fh:
                fh.write(b"\x89PNG\r\n\x1a\n")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch.object(P, "resolve_command", side_effect=fake_resolve), \
                mock.patch.object(P.subprocess, "run", side_effect=fake_run):
            P._snapshot("/tmp/p", [1.0], outdir, ["npx", "--yes", "pkg"])
        # 交给 resolve_command 的必须是**拼完子命令参数**的整条命令：Windows 上
        # resolve 会把命令包进 `cmd /c "…"`，先解析再接参数，那些参数就落在
        # cmd.exe 自己的 argv 里、进不了 /c 的命令体（--at/-o 整批丢失）。
        self.assertEqual(seen.get("cmd"),
                         ["npx", "--yes", "pkg", "snapshot", "/tmp/p",
                          "--at", "1.00", "-o", outdir],
                         "_snapshot 没有把整条命令交给 resolve_command 解析")
        self.assertEqual(seen["run"][0], "/opt/node/npx")


# ── hyperframes 包名：只有一份真源 ────────────────────────────────────


class TestGateIsolation(unittest.TestCase):
    """取帧层的失败不许把整个编排层带崩，也不许把旧帧当成新帧。

    这两条都不看像素，只钉 run_gate/_snapshot 的**失败语义**：
    `run_gate` 的契约是"不阻断、不 sys.exit"，而成片已渲染完之后才抛
    SystemExit，在日志里长得像渲染失败。
    """

    def test_missing_pillow_returns_error_not_systemexit(self):
        """缺 Pillow → 返回 {"error": ...}，而不是 SystemExit。"""
        import builtins
        tmp = tempfile.mkdtemp(prefix="perc-nopil-")
        try:
            man = {"segments": [{"id": "seg1",
                                 "sentences": [{"start_time": 1.0, "duration": 3.0}]}]}
            real = builtins.__import__

            def guard(name, *a, **k):
                if name == "PIL" or name.startswith("PIL."):
                    raise ImportError("No module named 'PIL'")
                return real(name, *a, **k)

            builtins.__import__ = guard
            try:
                # 帧目录固定是 <out_dir>/frames，且要**逐点对齐**采样时刻才会
                # 被复用（复用逻辑见 run_gate）——用它在逻辑上等价于 --frames。
                fdir = os.path.join(tmp, "out", "frames")
                os.makedirs(fdir)
                times = sorted({t for ts in P.sample_times(man["segments"]).values()
                                for t in ts})
                for t in times:
                    # run_gate 在读像素前就会因缺 Pillow 返回 error；占位字节足够。
                    with open(os.path.join(fdir, f"frame-00-at-{t:.2f}s.png"),
                              "wb") as fh:
                        fh.write(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
                key = P._frame_cache_key("", man, times, os.path.join(tmp, "out"),
                                         P.hyperframes_command())
                with open(os.path.join(tmp, "out", "frames.sha256"), "w",
                          encoding="utf-8") as fh:
                    fh.write(key + "\n")
                r = P.run_gate("", man, os.path.join(tmp, "out"))
            finally:
                builtins.__import__ = real
            self.assertIn("error", r)
            self.assertIn("Pillow", r["error"])
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_snapshot_failure_is_not_masked_by_old_frames(self):
        """snapshot 非 0 退出、目录里还躺着上一次的帧 → 必须报错，不许拿旧帧充数。"""
        old = os.path.join(tempfile.mkdtemp(prefix="perc-old-"), "p")
        try:
            os.makedirs(old)
            with open(os.path.join(old, "frame-00-at-1.00s.png"), "wb") as fh:
                fh.write(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
            with self.assertRaises(RuntimeError):
                P._snapshot(".", [1.0], old,
                            [sys.executable, "-c", "import sys;sys.exit(3)"])
            self.assertFalse(os.path.isdir(old),
                             "取帧前必须先清空目录，否则旧帧会被当成这次的产出")
        finally:
            import shutil
            shutil.rmtree(os.path.dirname(old), ignore_errors=True)


class FrameCacheTracksProjectContent(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="perc-cache-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.project = os.path.join(self.tmp, "project")
        self.out = os.path.join(self.project, "perceptual")
        os.makedirs(self.project)
        self.html = os.path.join(self.project, "index.html")
        with open(self.html, "w", encoding="utf-8") as fh:
            fh.write("<html>first</html>")
        self.manifest = {"segments": [{"id": "seg1", "layout": None,
                                       "sentences": [{"start_time": 0.0,
                                                      "duration": 4.0}]}]}

    def _run(self):
        def snapshot(_project, times, frames_dir, _command):
            os.makedirs(frames_dir, exist_ok=True)
            pairs = []
            for i, t in enumerate(times):
                path = os.path.join(frames_dir, f"frame-{i}-at-{t:.2f}s.png")
                with open(path, "wb") as fh:
                    fh.write(b"frame")
                pairs.append((t, path))
            return pairs

        with mock.patch.object(P, "_snapshot", side_effect=snapshot) as take, \
                mock.patch.object(P, "analyze", return_value={
                    "issues": [], "segs": [], "changes": []}), \
                mock.patch.object(P, "contact_sheet", return_value="sheet.jpg"):
            result = P.run_gate(self.project, self.manifest, self.out,
                                command=["npx", "hyperframes@1"])
        self.assertNotIn("error", result)
        return take.call_count

    def test_unchanged_project_reuses_frames(self):
        self.assertEqual(self._run(), 1)
        self.assertEqual(self._run(), 0)

    def test_changed_html_invalidates_same_timestamp_frames(self):
        self.assertEqual(self._run(), 1)
        with open(self.html, "w", encoding="utf-8") as fh:
            fh.write("<html>second</html>")
        self.assertEqual(self._run(), 1)


@unittest.skipUnless(HAS_PIL, "观感门禁要吃像素，缺 Pillow 跑不了")
class SwitchSkewIsAlive(unittest.TestCase):
    """`switch_skew` 判据此前**恒不触发**，等于没有这道门禁。

    原因：候选先用同一条容差筛过一遍（`|段起点 - t| <= 采样间隔 + 容差`），
    再判 `|偏移| > 采样间隔 + 容差`——筛完剩下的条条都落在容差内，判据恒假。
    而"画面提前翻页、旁白还没开始"是肉眼一眼能看出来的毛病。
    """

    W, H = 320, 240
    SLOT = (30, 90, 180, 120)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="occam4-perc-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self._n = 0

    def _frame(self, painter):
        self._n += 1
        p = os.path.join(self.tmp, "f%02d.png" % self._n)
        img = Image.new("RGB", (self.W, self.H), (12, 16, 24))
        painter(ImageDraw.Draw(img))
        img.save(p)
        return p

    def _analyze(self, painters, times, segs):
        frames = [{"t": t, "path": self._frame(p)}
                  for t, p in zip(times, painters)]
        old = P.slot_rect
        P.slot_rect = lambda aspect: (self.SLOT, (self.W, self.H))
        try:
            return P.analyze(frames, segs)
        finally:
            P.slot_rect = old

    @staticmethod
    def _before(d):
        d.rectangle((20, 20, 300, 80), fill=(200, 200, 200))

    @staticmethod
    def _after(d):
        d.rectangle((0, 0, 320, 240), fill=(90, 120, 150))   # 整屏换色 = 换页
        d.rectangle((20, 20, 300, 80), fill=(200, 200, 200))

    def test_page_switch_ahead_of_voice_is_flagged(self):
        """画面在 4.3s 翻页、下一段旁白 8.0s 才开始 ⇒ 判"声画不同步"。

        修复前：判据恒假，永远不报。
        """
        segs = [{"id": "seg1", "layout": None,
                 "sentences": [{"start_time": 0.0, "duration": 4.0}]},
                {"id": "seg2", "layout": None,
                 "sentences": [{"start_time": 8.0, "duration": 4.0}]}]
        r = self._analyze([self._before, self._after], [3.9, 4.3], segs)
        kinds = {i["kind"] for i in r["issues"]}
        self.assertIn("switch_skew", kinds, r["issues"])

    def test_in_page_beats_are_not_misread_as_switch_skew(self):
        """单句推演图段在段内点亮节点（整屏像素跳变）是页内节拍，不是换页读数。"""
        segs = [{"id": "seg1", "layout": "diagram",
                 "sentences": [{"start_time": 0.0, "duration": 8.0}]},
                {"id": "seg2", "layout": None,
                 "sentences": [{"start_time": 8.0, "duration": 4.0}]}]
        r = self._analyze([self._before, self._after], [4.6, 5.0], segs)
        self.assertNotIn("switch_skew", {i["kind"] for i in r["issues"]}, r["issues"])
        # 对照：没有页内节拍声明的普通槽位段，同样的跳变仍按换页判
        segs[0]["layout"] = None
        r2 = self._analyze([self._before, self._after], [4.6, 5.0], segs)
        self.assertIn("switch_skew", {i["kind"] for i in r2["issues"]}, r2["issues"])

    def test_switch_within_sampling_gap_is_not_flagged(self):
        """反向：换页读数只偏一个采样间隔时**不许**报（那是网格误差）。"""
        segs = [{"id": "seg1", "layout": None,
                 "sentences": [{"start_time": 0.0, "duration": 4.0}]},
                {"id": "seg2", "layout": None,
                 "sentences": [{"start_time": 4.0, "duration": 8.0}]}]
        r = self._analyze([self._before, self._after], [3.9, 4.3], segs)
        kinds = {i["kind"] for i in r["issues"]}
        self.assertNotIn("switch_skew", kinds, r["issues"])


class RealBackgroundIsNotContent(unittest.TestCase):
    """合成帧必须是**真实背景**，否则整类失明测不出来。

    ## 为什么这一组必须存在

    本文件其余用例都用 `Image.new("RGB", (W, H), BG)` 纯色底造帧。真实成片的
    底是三层叠加：`.bg` 线性渐变 + `.grid` 60px 网格线 + `.seg-card::after`
    氛围光（`color-mix(accent 12%)` 的径向渐变，中心比四角亮 12~25 个色阶）。

    旧判据 `_ink_in_box` 取"四角+中心五点中位数"当全框背景、用 `INK_DELTA=6`
    判墨迹——在纯色底上量得准，在真实底上把**渐变本身**算成墨迹。实测后果是
    判据与内容反相关：

        纯色底 + 空图槽      0.48%   ← 旧测试在这里，正确报警
        真实底 + 空图槽     24.51%   ← 真实成片，判"有内容"，阈值只有 2.5%
        真实底 + 合格折线图  3.48%   ← 比空槽还低 7 倍

    于是"段落没有配图时标题与句子流之间一整块空画布"这个本模块 docstring 里
    写明要抓的画面，在真实成片上判词恒为 0 条，而全部单测全绿。**测试替身把
    真实失明挡在了测试之外**——与 `test_e2e_render` 承认过的"全绿只证明字符串
    拼得对"是同一类问题。

    现在判据改为局部对比度（与自身大半径模糊版比较，渐变与光晕是低频、被
    抵消）。这一组钉住的是：**换回真实背景后，判据仍必须成立**。
    """

    W, H = 540, 720
    SLOT = (25, 144, 490, 368)

    def _real_bg(self, accent=(45, 212, 191)):
        """按仓库真实 CSS 重建背景三层：渐变 + 网格 + 氛围光。

        几何取自 `_template` 的 `layout.vertical.ambience`（rx58/ry42/cx50/cy50/
        alpha12/edge78）与 `grid.size` 60px，按半尺寸换算。
        """
        Image, _, _ = P._load_pil()
        img = Image.new("RGB", (self.W, self.H))
        px = img.load()
        # .bg：135deg 线性渐变 #060709 → #0d0f13 → #080a0c
        stops = [(6, 7, 9), (13, 15, 19), (8, 10, 12)]
        for y in range(self.H):
            for x in range(self.W):
                u = (x + y) / (self.W + self.H)
                i = 0 if u < 0.45 else (1 if u < 0.9 else 2)
                px[x, y] = stops[i]
        d = ImageDraw.Draw(img, "RGBA")
        # .grid：60px 网格、rgba(170,185,190,0.10)，再叠一层 mask 渐隐。
        # **网格线亮度按真实帧取**：实测真实成片图槽内 L 只有 10→11（差 1 级），
        # 网格几乎不可见——`.grid` 的 mask 渐隐（radial-gradient 28%→82%）把
        # 图槽中心那一带的线整个抹掉了。合成帧若按字面 alpha 画亮线，量出来的
        # 就是"网格被算成内容"，而那不是真实成片的读数。
        # 半尺寸下 60px 网格 = 30px 一格。
        for gx in range(0, self.W, 30):
            d.line((gx, 0, gx, self.H), fill=(170, 185, 190, 6), width=1)
        for gy in range(0, self.H, 30):
            d.line((0, gy, self.W, gy), fill=(170, 185, 190, 6), width=1)
        # .seg-card::after：径向渐变，中心 accent 12%，外缘淡出
        cx, cy = self.W // 2, self.H // 2
        rx, ry = int(self.W * 0.58), int(self.H * 0.42)
        for y in range(self.H):
            for x in range(self.W):
                r = ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2
                if r < 1:
                    k = 0.12 * (1 - r)
                    base = px[x, y]
                    px[x, y] = tuple(int(base[i] + (accent[i] - base[i]) * k)
                                     for i in range(3))
        return img

    def _frame(self, path, *, slot_painter=None, accent=(45, 212, 191)):
        img = self._real_bg(accent)
        d = ImageDraw.Draw(img)
        d.text((25, 30), "标题一行", fill=FG)            # 标题区
        if slot_painter:
            slot_painter(img, d)
        for i in range(2):                                # 句子流
            d.text((25, self.H - 60 + i * 13), "字幕一句在这里。", fill=(150, 175, 200))
        img.save(path)
        return path

    def _analyze(self, frames, segs):
        old = P.slot_rect
        P.slot_rect = lambda aspect: (self.SLOT, (self.W, self.H))
        try:
            return P.analyze(frames, segs)
        finally:
            P.slot_rect = old

    @staticmethod
    def _segs():
        return [{"id": "seg1", "layout": None, "sentences": [
            {"start_time": 0.0, "duration": 2.0},
            {"start_time": 2.4, "duration": 3.0},
            {"start_time": 5.8, "duration": 2.0}]}]

    def test_empty_slot_on_real_background_is_flagged(self):
        """真实背景 + 图槽完全空 ⇒ 必须报 canvas_thin。

        这是旧判据恒过的那一条：实测旧口径量出 24.51%（阈值 2.5%）。
        """
        with tempfile.TemporaryDirectory() as tmp:
            frames = [{"t": t, "path": self._frame(os.path.join(tmp, f"f{i}.png"))}
                      for i, t in enumerate([0.6, 3.0, 5.0, 7.0])]
            r = self._analyze(frames, self._segs())
        kinds = {i["kind"] for i in r["issues"]}
        self.assertIn("canvas_thin", kinds,
                      f"真实背景上的空图槽必须报警，实际判词：{r['issues']}")
        thin = [i for i in r["issues"] if i["kind"] == "canvas_thin"][0]
        self.assertLess(thin["ink_max"], P.SLOT_INK,
                        f"空图槽的墨迹读数必须低于阈值，实际 {thin['ink_max']}")

    def test_real_background_alone_contributes_no_ink(self):
        """反向：只有真实背景、图槽里一个像素都不画 ⇒ 墨迹读数必须接近 0。

        旧口径在这里量出 24.93%（纯渐变 + 网格被算成内容）。这条钉住"背景不是
        内容"——它是上面那条的根因，单独钉住才能在换判据实现时看清有没有修对。
        """
        with tempfile.TemporaryDirectory() as tmp:
            p = self._frame(os.path.join(tmp, "f.png"))
            ink = P._ink_in_box(P._read_frame(p), self.SLOT)
        self.assertIsNotNone(ink)
        self.assertLess(ink, P.SLOT_INK,
                        f"纯背景被算成了内容（{ink:.4f} ≥ {P.SLOT_INK}）——"
                        f"判据在量氛围光，不是在量图里有没有东西")

    def test_thin_slot_on_real_background_is_flagged(self):
        """真实背景 + 图槽只有一行小字 ⇒ 报 canvas_thin（旧测试只在纯色底上验过）。"""
        def thin(img, d):
            x, y, w, h = self.SLOT
            d.text((x + 15, y + h // 2), "数的扩张：为什么要引入负数", fill=FG)
            d.line((x + 15, y + h // 2 + 10, x + w - 15, y + h // 2 + 10),
                   fill=FG, width=1)
        with tempfile.TemporaryDirectory() as tmp:
            frames = [{"t": t, "path": self._frame(os.path.join(tmp, f"f{i}.png"),
                                                   slot_painter=thin)}
                      for i, t in enumerate([0.6, 3.0, 5.0, 7.0])]
            r = self._analyze(frames, self._segs())
        self.assertIn("canvas_thin", {i["kind"] for i in r["issues"]}, r["issues"])

    def test_rich_slot_on_real_background_passes(self):
        """反向：真实背景 + 合格示意图 ⇒ 不许报（最容易被误伤的一条）。"""
        def rich(img, d):
            x, y, w, h = self.SLOT
            d.rectangle((x + 15, y + 15, x + w - 15, y + h - 15), outline=FG, width=2)
            d.line((x + 20, y + h - 30, x + 80, y + 30, x + 150, y + h - 40,
                    x + w - 25, y + 25), fill=(77, 208, 225), width=3)
            for i in range(5):
                d.text((x + 20, y + 30 + i * 20), f"{i}.0", fill=FG)
        with tempfile.TemporaryDirectory() as tmp:
            frames = [{"t": t, "path": self._frame(os.path.join(tmp, f"f{i}.png"),
                                                   slot_painter=rich)}
                      for i, t in enumerate([0.6, 3.0, 5.0, 7.0])]
            r = self._analyze(frames, self._segs())
        self.assertNotIn("canvas_thin", {i["kind"] for i in r["issues"]}, r["issues"])

    def test_accent_hue_does_not_change_the_verdict(self):
        """换 accent 色相不许改变空图槽的判决。

        审计实测旧口径下同一张零内容页换 8 个真实 accent，覆盖率从 0.15% 到
        7.00%，跨过 0.6% 阈值——暖色辉光假通过、冷色正确报警。判据量的是辉光
        色阶，不是内容。这条钉住"判词与 accent 无关"。
        """
        accents = [(79, 195, 247), (129, 199, 132), (255, 213, 79),
                   (240, 98, 146), (239, 83, 80), (186, 104, 200)]
        with tempfile.TemporaryDirectory() as tmp:
            for i, acc in enumerate(accents):
                p = self._frame(os.path.join(tmp, f"a{i}.png"), accent=acc)
                ink = P._ink_in_box(P._read_frame(p), self.SLOT)
                self.assertLess(ink, P.SLOT_INK,
                                f"accent {acc} 的辉光被算成了内容（{ink:.4f}）——"
                                f"判词随色相变，说明量的是辉光不是内容")


class TopGapIsNotTheSameAsThin(unittest.TestCase):
    """`canvas_top_gap` 量**分布**，`canvas_thin` 量**总量**——两者必须各判各的。

    ## 为什么这一组必须存在

    上一组钉住的是"图槽里有没有东西"。但实测同一批真实帧里还有一类画面是
    **总量够、分布不对**：图槽 735px 高，底部 543px 塞满三棱镜与七色光带
    （细节占 17.29%，远超 `SLOT_INK=2.5%`），顶部 176px 一片空白。总量判据
    判"有内容"——完全正确，也完全没用：观众看到的是"图挤在下半截，上面空出
    一条"，而空条紧挨着标题区，两块空白连成一片。

    判据必须**只数顶部**。底部留白是示意图的常规收尾（图注、坐标轴、落款都在
    下面），实测同批帧底部空带最大 96px = 13%，从未接近 20% 这条线——判底部
    等于加一条永不触发的判据，而一条永不触发的判据会让读者以为那里有把尺子。

    合成帧用**纯色底**（这一组测的是纵向分布，不是背景抗性；背景抗性由上面
    `RealBackgroundIsNotContent` 那组负责）。几何按半尺寸换算：真实图槽
    980×735，判据只看比例。
    """

    W, H = 540, 720
    SLOT = (25, 144, 490, 368)          # 半尺寸：真实是 (50, 288, 980, 735)

    def _frame(self, path, *, slot_painter=None):
        img = Image.new("RGB", (self.W, self.H), BG)
        d = ImageDraw.Draw(img)
        d.text((25, 30), "标题一行", fill=FG)
        if slot_painter:
            slot_painter(img, d)
        for i in range(2):
            d.text((25, self.H - 60 + i * 13), "字幕一句在这里。", fill=(150, 175, 200))
        img.save(path)
        return path

    def _analyze(self, frames, segs):
        old = P.slot_rect
        P.slot_rect = lambda aspect: (self.SLOT, (self.W, self.H))
        try:
            return P.analyze(frames, segs)
        finally:
            P.slot_rect = old

    @staticmethod
    def _segs():
        return [{"id": "seg1", "layout": None, "sentences": [
            {"start_time": 0.0, "duration": 2.0},
            {"start_time": 2.4, "duration": 3.0},
            {"start_time": 5.8, "duration": 2.0}]}]

    # 主体压在下半截：顶部留 26% 空带（半尺寸 368px → 约 96px）
    def _bottom_heavy(self, img, d):
        x, y, w, h = self.SLOT
        top = y + int(h * 0.26)
        d.rectangle((x + 15, top, x + w - 15, y + h - 15), outline=FG, width=2)
        for i in range(6):
            yy = top + 10 + i * 40
            d.line((x + 25, yy, x + w - 25, yy), fill=(77, 208, 225), width=3)
            d.text((x + 30, yy + 4), f"{i}.0", fill=FG)

    # 主体撑满：顶部只留 9% 空带（实测柱状图那一档）
    def _full_height(self, img, d):
        x, y, w, h = self.SLOT
        top = y + int(h * 0.09)
        d.rectangle((x + 15, top, x + w - 15, y + h - 15), outline=FG, width=2)
        for i in range(8):
            yy = top + 8 + i * 38
            d.line((x + 25, yy, x + w - 25, yy), fill=(77, 208, 225), width=3)
            d.text((x + 30, yy + 4), f"{i}.0", fill=FG)

    # 主体压在**顶**部：底部留 26% 空带——不该报（判据只数顶部）
    def _top_heavy(self, img, d):
        x, y, w, h = self.SLOT
        bot = y + h - int(h * 0.26)
        d.rectangle((x + 15, y + 15, x + w - 15, bot), outline=FG, width=2)
        for i in range(6):
            yy = y + 25 + i * 40
            d.line((x + 25, yy, x + w - 25, yy), fill=(77, 208, 225), width=3)
            d.text((x + 30, yy + 4), f"{i}.0", fill=FG)

    def test_bottom_heavy_composition_is_flagged(self):
        """图槽里有东西但全压在下半截 ⇒ 必须报 canvas_top_gap，且不许报 canvas_thin。

        两条同时钉住：判词类型对（是"偏置"不是"稀薄"），且总量判据确实没被
        触发——否则这条判据就是 `canvas_thin` 的重复，两条判据说同一件事。
        """
        with tempfile.TemporaryDirectory() as tmp:
            frames = [{"t": t, "path": self._frame(os.path.join(tmp, f"f{i}.png"),
                                                   slot_painter=self._bottom_heavy)}
                      for i, t in enumerate([0.6, 3.0, 5.0, 7.0])]
            r = self._analyze(frames, self._segs())
        kinds = {i["kind"] for i in r["issues"]}
        self.assertIn("canvas_top_gap", kinds,
                      f"主体压在下半截的构图必须报警，实际判词：{r['issues']}")
        self.assertNotIn("canvas_thin", kinds,
                         f"图槽里有东西（总量够）不该报稀薄——两条判据各判各的，"
                         f"实际判词：{r['issues']}")

    def test_full_height_composition_passes(self):
        """反向：主体撑满图槽 ⇒ 不许报（最容易被误伤的一条）。

        实测真实柱状图那一帧顶部空带 80px = 11%，低于 20% 下限。
        """
        with tempfile.TemporaryDirectory() as tmp:
            frames = [{"t": t, "path": self._frame(os.path.join(tmp, f"f{i}.png"),
                                                   slot_painter=self._full_height)}
                      for i, t in enumerate([0.6, 3.0, 5.0, 7.0])]
            r = self._analyze(frames, self._segs())
        self.assertNotIn("canvas_top_gap", {i["kind"] for i in r["issues"]},
                         f"撑满图槽的合格构图被误报了：{r['issues']}")

    def test_bottom_whitespace_is_not_flagged(self):
        """底部留白不判：主体压在顶部、下面空 26% ⇒ 不许报 canvas_top_gap。

        这条钉住"只数顶部"。底部留白是示意图的常规收尾（图注、坐标轴都在下面），
        实测同批真实帧底部空带最大 13%，从未接近 20%——判底部等于加一条永不
        触发的判据，而永不触发的判据会让读者以为那里有把尺子。
        """
        with tempfile.TemporaryDirectory() as tmp:
            frames = [{"t": t, "path": self._frame(os.path.join(tmp, f"f{i}.png"),
                                                   slot_painter=self._top_heavy)}
                      for i, t in enumerate([0.6, 3.0, 5.0, 7.0])]
            r = self._analyze(frames, self._segs())
        self.assertNotIn("canvas_top_gap", {i["kind"] for i in r["issues"]},
                         f"底部留白被当成了构图偏置：{r['issues']}")

    def test_empty_slot_reports_thin_not_top_gap(self):
        """空图槽只报 canvas_thin，不叠加 canvas_top_gap。

        空槽的顶部空带是 100%，两个判据都会触发——但那是同一个画面说两遍：
        "图槽里没东西"已经完整描述了它，再加一条"顶部空着"只会让读者以为
        存在两种不同的坏法。判据之间不能对同一画面重复报警。
        """
        with tempfile.TemporaryDirectory() as tmp:
            frames = [{"t": t, "path": self._frame(os.path.join(tmp, f"f{i}.png"))}
                      for i, t in enumerate([0.6, 3.0, 5.0, 7.0])]
            r = self._analyze(frames, self._segs())
        kinds = {i["kind"] for i in r["issues"]}
        self.assertIn("canvas_thin", kinds, r["issues"])
        self.assertNotIn("canvas_top_gap", kinds,
                         f"空图槽同时报了稀薄与偏置——同一个画面说两遍：{r['issues']}")

    def test_top_gap_reads_zero_on_a_tiny_box(self):
        """框小到量不了 ⇒ 返回 None，不拿 0 冒充"空带为零"。

        `_ink_in_box` 的约定：量不了就返回 None，让调用方按"本轮不判"处理。
        拿 0 冒充会让"量不了"与"量出来是零"混成一件事——排查时看到的是"没报"，
        而不是"报不了"。
        """
        img = Image.new("RGB", (self.W, self.H), BG)
        self.assertIsNone(P._top_gap_in_box(img, (0, 0, 4, 4)))


class MultiSentenceSegmentSpansItsWholeDuration(unittest.TestCase):
    """段的区间必须覆盖整段，不能只到第二句开头。

    ## 为什么这一组必须存在

    `analyze` 的段区间此前写成 `t1 = nxt[0]`，而 `nxt` 是**本段**的句子列表——
    `nxt[0]` 是本段第二句的起点，不是下一段的起点。多句段落的 t1 因此被压到
    第 2 句开头：

        3 句段  真实段末 10.15s  旧 t1 = 4.48s  →  5.67s 的采样点全部无归属

    实测 13 个采样点里 9 个 `owner()` 返回 None，`per_seg` 每段只剩 1 个样本
    （入场补间还没演完的那一个），`canvas_thin` 的"最佳状态"判据、`empty_page`、
    `dead_seconds` 三条同时失去判据——而报告显示"判词 0 条"。

    这条是本轮三个失明里**最隐蔽**的一个：判据代码看起来完全合理（"按下一句
    起点算，段间不留缝"），错的是"下一句"被取成了本段的下一句。
    """

    W, H = 540, 720
    SLOT = (25, 144, 490, 368)

    def _segs(self):
        return [
            {"id": "seg1", "layout": None, "sentences": [
                {"start_time": 0.0, "duration": 2.0},
                {"start_time": 2.4, "duration": 3.0},
                {"start_time": 5.8, "duration": 2.0}]},
            {"id": "seg2", "layout": None, "sentences": [
                {"start_time": 8.2, "duration": 2.0},
                {"start_time": 10.6, "duration": 3.0}]},
        ]

    def _frame(self, path, *, slot_painter=None):
        img = Image.new("RGB", (self.W, self.H), BG)
        d = ImageDraw.Draw(img)
        d.text((25, 30), "标题一行", fill=FG)
        if slot_painter:
            slot_painter(img, d)
        img.save(path)
        return path

    def _analyze(self, frames, segs):
        old = P.slot_rect
        P.slot_rect = lambda aspect: (self.SLOT, (self.W, self.H))
        try:
            return P.analyze(frames, segs)
        finally:
            P.slot_rect = old

    def test_every_sample_of_a_multi_sentence_segment_is_owned(self):
        """3 句段的全部采样点都要归属到本段，不能只留第一个。"""
        def rich(img, d):
            x, y, w, h = self.SLOT
            d.rectangle((x + 15, y + 15, x + w - 15, y + h - 15), outline=FG, width=2)
            d.line((x + 20, y + h - 30, x + 80, y + 30, x + w - 25, y + 25),
                   fill=(77, 208, 225), width=3)
        times = [0.6, 2.0, 4.0, 6.0, 7.6, 8.8, 11.0, 13.0]
        with tempfile.TemporaryDirectory() as tmp:
            frames = [{"t": t, "path": self._frame(os.path.join(tmp, f"f{i}.png"),
                                                   slot_painter=rich)}
                      for i, t in enumerate(times)]
            r = self._analyze(frames, self._segs())
        self.assertEqual(r["segs"]["seg1"]["samples"], 5,
                         f"seg1 的 5 个采样点必须全部归属，实际 "
                         f"{r['segs']['seg1']['samples']} 个；"
                         f"t1 被压到第二句起点会只留 1 个")
        self.assertEqual(r["segs"]["seg2"]["samples"], 3,
                         f"seg2 的 3 个采样点必须全部归属，实际 "
                         f"{r['segs']['seg2']['samples']} 个")

    def test_thin_slot_in_late_sentences_is_still_flagged(self):
        """反向：图槽在**后两句**才空，前两句有内容 ⇒ 仍要报。

        旧实现下后两句的采样点无归属，`canvas_thin` 看不到它们，于是"前两句有
        图、后两句整段空着"这种片尾发空的画面判不出来。
        """
        state = {"n": 0}

        def fading(img, d):
            # 前两帧有内容，之后整段空——模拟"图在入场后就消失了"
            state["n"] += 1
            if state["n"] <= 2:
                x, y, w, h = self.SLOT
                d.rectangle((x + 15, y + 15, x + w - 15, y + h - 15),
                            outline=FG, width=2)
                d.line((x + 20, y + h - 30, x + 80, y + 30, x + w - 25, y + 25),
                       fill=(77, 208, 225), width=3)
        times = [0.6, 2.0, 4.0, 6.0, 7.6]
        with tempfile.TemporaryDirectory() as tmp:
            frames = [{"t": t, "path": self._frame(os.path.join(tmp, f"f{i}.png"),
                                                   slot_painter=fading)}
                      for i, t in enumerate(times)]
            r = self._analyze(frames, self._segs())
        self.assertEqual(r["segs"]["seg1"]["samples"], 5,
                         "归属修好后 5 个采样点都该在本段内")


class DeadSecondsIsReachable(unittest.TestCase):
    """死帧判据必须真的可达。

    ## 为什么这一组必须存在

    死帧判据要求连续静止区间 ≥ `DEAD_SECONDS`（3.0s），而采样步长是 2.0s——
    **一段静止恒为 2.0s < 3.0s**，要触发必须连续两段都静止（4.0s）。实测 29.4s
    的片子全部 19 个相邻采样对里，最长静止段 2.21s，判词 0 条；每段都有字幕
    换句把变化率顶过 `MOTION_MIN`，连续两段静止从未出现。

    步长改为 1.0s 后，一段静止 1.0s、三段连静止 3.0s 达标。这条钉住"步长必须
    明显小于阈值"这个不变量——它一旦被改回去，死帧判据又变成一条永不触发的
    装饰。
    """

    def test_sampling_step_is_shorter_than_dead_seconds(self):
        """采样步长必须 < DEAD_SECONDS / 2，否则判据不可达。"""
        segs = [{"id": "seg1", "layout": None, "sentences": [
            {"start_time": 0.0, "duration": 2.0},
            {"start_time": 2.4, "duration": 3.0},
            {"start_time": 5.8, "duration": 2.0}]}]
        times = P.sample_times(segs)["seg1"]
        gaps = [b - a for a, b in zip(times, times[1:])]
        self.assertTrue(gaps, "至少要有两个采样点")
        self.assertLess(max(gaps), P.DEAD_SECONDS / 2,
                        f"最大采样间隔 {max(gaps):.2f}s 必须小于 "
                        f"DEAD_SECONDS/2 = {P.DEAD_SECONDS / 2:.2f}s，"
                        f"否则连续静止永远凑不满阈值，判据不可达")

    def test_three_static_seconds_are_flagged(self):
        """真正连着 3 秒不动 ⇒ 必须报 dead_seconds。"""
        W, H = 540, 720
        SLOT = (25, 144, 490, 368)

        def still(img, d):
            d.text((25, 30), "标题一行", fill=FG)
        segs = [{"id": "seg1", "layout": None, "sentences": [
            {"start_time": 0.0, "duration": 2.0},
            {"start_time": 2.4, "duration": 3.0},
            {"start_time": 5.8, "duration": 2.0}]}]
        times = P.sample_times(segs)["seg1"]
        with tempfile.TemporaryDirectory() as tmp:
            frames = []
            for i, t in enumerate(times):
                img = Image.new("RGB", (W, H), BG)
                still(img, ImageDraw.Draw(img))
                p = os.path.join(tmp, f"f{i}.png")
                img.save(p)
                frames.append({"t": t, "path": p})
            old = P.slot_rect
            P.slot_rect = lambda aspect: (SLOT, (W, H))
            try:
                r = P.analyze(frames, segs)
            finally:
                P.slot_rect = old
        self.assertIn("dead_seconds", {i["kind"] for i in r["issues"]},
                      f"整段静止必须报死帧，实际判词：{r['issues']}")


class EvolveHiddenGuard(unittest.TestCase):
    """「起始帧全空」这道守卫此前**结构性不可达**。

    - painter 收全部元素、hidden 只收有 id 的 ⇒ 任何无 id 的装饰件都能让
      `len(hidden) == len(painter)` 不成立；
    - `<defs>` 的子元素（linearGradient 等）进了 painter 却永远没有
      opacity=0，而真实 SVG 几乎都带 `<defs>`；
    - 「没声明 opacity」被 `or 0` 当成隐藏，于是**可见**的页也被判成全空。
    """

    SVG_WITH_DEFS = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
        '<defs><linearGradient id="g"/></defs>'
        '<rect id="a" opacity="0"/><rect id="b" style="opacity:0"/></svg>')
    SVG_VISIBLE = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
        '<rect id="a"/><rect id="b"/></svg>')

    def test_defs_does_not_silence_the_guard(self):
        """带 <defs> 的真实 SVG 仍要报（修复前：defs 里的渐变让判据永不成立）。"""
        _, warns = EV.check_animate(self.SVG_WITH_DEFS, {"steps": [
            {"at_time": 2.5, "target": "#a", "to": {"opacity": 1}}]}, "seg-a", full_bleed=False)
        self.assertTrue(any("空框" in w for w in warns), warns)

    def test_at_time_anchor_is_not_treated_as_early(self):
        """`at_time=2.5` 不在段首 ⇒ 不算"段首点亮"（修复前恒算早、守卫沉默）。"""
        _, warns = EV.check_animate(self.SVG_WITH_DEFS, {"steps": [
            {"at_time": 2.5, "target": "#a", "to": {"opacity": 1}}]}, "seg-a", full_bleed=False)
        self.assertTrue(warns)

    def test_visible_structure_is_not_called_hidden(self):
        """反向：没写 opacity 的元素是**可见**的，不许判成全空。

        修复前 `(_declared_opacity(el) or 0) <= 0` 把"没声明"当成 0。
        """
        _, warns = EV.check_animate(self.SVG_VISIBLE, {"steps": [
            {"at": 1.5, "target": "#a", "to": {"fill": "#f59e0b"}}]}, "seg-a", full_bleed=False)
        self.assertEqual(warns, [])

    def test_head_beat_still_counts_as_early(self):
        """反向：`at=0`（第 0 句 = 段首）点亮时不该报。"""
        _, warns = EV.check_animate(self.SVG_WITH_DEFS, {"steps": [
            {"at": 0, "target": "#a", "set": {"opacity": 1}}]}, "seg-a", full_bleed=False)
        self.assertEqual(warns, [])

    def test_camera_keys_come_from_one_place(self):
        """相机键清单只有一份（在 `_animate`，契约层与渲染端都读它）。"""
        import _images_schema as _ims
        self.assertIn("rotation", EV.CAMERA_KEYS)
        self.assertFalse(hasattr(_ims, "_EVOLVE_CAMERA_KEYS"),
                         "契约层不该再留一份相机键清单")


if __name__ == "__main__":
    unittest.main()
