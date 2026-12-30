"""无模板零件库与脚手架的产物契约。

判据落在真实文件、CLI 退出码、Node 沙箱里加载出的真实导出与 Chromium 逐帧 seek
后的 DOM 状态上，不靠「源码里出现了某个字符串」的空转断言。
"""
import glob
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import _helpers as H  # noqa: F401  把 scripts/ 放进 sys.path
from _script_utils import write_json_atomic

ROOT = H.SKILL_DIR
SCRIPTS = os.path.join(ROOT, "scripts")
PARTS_JS_SRC = os.path.join(SCRIPTS, "_assets", "ctv-parts.js")
PARTS_CSS_SRC = os.path.join(SCRIPTS, "_assets", "ctv-parts.css")
PARTS_CLI = os.path.join(SCRIPTS, "parts.py")
FREE_CLI = os.path.join(SCRIPTS, "free_project.py")
CHROMIUM = shutil.which("chromium") or shutil.which("chromium-browser") or shutil.which("google-chrome")
NODE = shutil.which("node")


def _gsap_file():
    hits = sorted(glob.glob(os.path.expanduser("~/.cache/content-to-video/vendor/gsap-*.min.js")))
    return hits[0] if hits else None


def _run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=60, **kw)


def _extract_pre_json(dom):
    m = re.search(r'<pre id="out">(.*?)</pre>', dom, re.S)
    if not m:
        raise AssertionError(f"Chromium dump-dom 里没有 <pre id=out>：{dom[-800:]}")
    return json.loads(html.unescape(m.group(1)))


class PartsCatalogContract(unittest.TestCase):
    def test_catalog_ids_match_runtime_exports_and_examples_parse(self):
        self.assertIsNotNone(NODE, "Node 22+ 是本技能渲染底座必需依赖")
        js = open(PARTS_JS_SRC, encoding="utf-8").read()
        code_only = re.sub(r"/\*.*?\*/|//[^\n]*", "", js, flags=re.S)
        for banned in ("Math.random(", "Date.now(", "performance.now("):
            self.assertNotIn(banned, code_only, f"零件运行时含非确定性源 {banned}")
        probe = ("const fs=require('fs'),vm=require('vm');"
                 "const ctx={window:{}};vm.createContext(ctx);"
                 f"vm.runInContext(fs.readFileSync({json.dumps(PARTS_JS_SRC)},'utf8'),ctx);"
                 "const p=ctx.window.CTVParts;"
                 "console.log(JSON.stringify({keys:Object.keys(p).filter(k=>k!=='version'),v:p.version}));")
        proc = _run([NODE, "-e", probe])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        exported = json.loads(proc.stdout)
        sys.path.insert(0, SCRIPTS)
        import parts as PC
        ids = [c["id"] for c in PC.CATALOG]
        self.assertEqual(sorted(ids), sorted(exported["keys"]),
                         "parts.py 目录与 CTVParts 实际导出函数集合不一致")
        self.assertTrue(exported["v"])
        self.assertEqual(len(ids), len(set(ids)), "目录里有重复 id")
        # 目录里每条可复制示例都必须是语法正确的 JS（少括号/引号在复制那一刻才发现）
        examples_js = json.dumps([c["example"] for c in PC.CATALOG], ensure_ascii=False)
        syntax = ("const list=JSON.parse(process.argv[1]);"
                  "for (const code of list) { new Function('P','tl','\"use strict\";{ '+code+'\\n}'); }")
        syn = _run([NODE, "-e", syntax, examples_js])
        self.assertEqual(syn.returncode, 0, f"目录示例含 JS 语法错误：{syn.stderr}")

    def test_parts_cli_list_show_and_unknown_id(self):
        lp = _run([sys.executable, PARTS_CLI, "list", "--json"])
        self.assertEqual(lp.returncode, 0, lp.stderr)
        items = json.loads(lp.stdout)
        self.assertGreaterEqual(len(items), 8)
        for entry in items:
            sp = _run([sys.executable, PARTS_CLI, "show", entry["id"], "--json"])
            self.assertEqual(sp.returncode, 0, sp.stderr)
            got = json.loads(sp.stdout)
            self.assertEqual(got["id"], entry["id"])
            self.assertIn("(", got["signature"])
            hp = _run([sys.executable, PARTS_CLI, "show", entry["id"]])
            self.assertEqual(hp.returncode, 0, hp.stderr)
            self.assertIn("示例：", hp.stdout)
        bad = _run([sys.executable, PARTS_CLI, "show", "no_such_part"])
        self.assertEqual(bad.returncode, 2)
        self.assertIn("subtitle", bad.stderr)

    def test_scaffold_ships_local_parts_assets_and_links(self):
        tmp = tempfile.mkdtemp(prefix="ctv-parts-scaffold-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        m_dir = os.path.join(tmp, "tts")
        os.makedirs(m_dir)
        m = H.make_manifest()
        m.pop("opening_layout", None)
        write_json_atomic(os.path.join(m_dir, "timing_manifest.json"), m)
        with wave.open(os.path.join(m_dir, "combined.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(b"\x00\x00" * int(m["total_duration"] * 24000))
        gsap = _gsap_file() or os.path.join(tmp, "gsap.min.js")
        if not _gsap_file():
            with open(gsap, "w", encoding="utf-8") as f:
                f.write("window.gsap={};")
        out = os.path.join(tmp, "proj")
        proc = _run([sys.executable, FREE_CLI, "-m", os.path.join(m_dir, "timing_manifest.json"),
                     "-o", out, "--gsap-src", gsap])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for rel, src in (("vendor/ctv-parts.js", PARTS_JS_SRC),
                         ("vendor/ctv-parts.css", PARTS_CSS_SRC)):
            dst = os.path.join(out, rel)
            self.assertTrue(os.path.isfile(dst), f"脚手架没拷入 {rel}")
            self.assertEqual(open(dst, "rb").read(), open(src, "rb").read(), f"{rel} 与真源不一致")
        html_text = open(os.path.join(out, "index.html"), encoding="utf-8").read()
        self.assertIn('<script src="vendor/ctv-parts.js"></script>', html_text)
        self.assertIn('href="vendor/ctv-parts.css"', html_text)
        self.assertIn("window.CTVParts", html_text)


@unittest.skipUnless(CHROMIUM, "需要本机 Chromium 验证真实 seek 行为")
class PartsBrowserBehavior(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ctv-parts-dom-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _chromium(self, url, extra=None):
        cmd = [CHROMIUM, "--headless", "--no-sandbox", "--disable-gpu",
               "--disable-dev-shm-usage", "--no-first-run", "--hide-scrollbars",
               "--allow-file-access-from-files",
               "--virtual-time-budget=1500"] + (extra or []) + ["--dump-dom", url]
        p = _run(cmd)
        self.assertEqual(p.returncode, 0, f"Chromium 退出码非 0：{p.stderr[-400:]}")
        return p.stdout

    def test_parts_seek_determinism_and_state_progression(self):
        gsap = _gsap_file()
        if not gsap:
            self.skipTest("本机缓存没有 GSAP")
        os.makedirs(os.path.join(self.tmp, "vendor"), exist_ok=True)
        shutil.copyfile(gsap, os.path.join(self.tmp, "vendor", "gsap.min.js"))
        shutil.copyfile(PARTS_JS_SRC, os.path.join(self.tmp, "vendor", "ctv-parts.js"))
        timing = {"total_duration": 4.5, "segments": [{
            "id": "seg1", "title": "机制", "start_time": 0.0, "duration": 4.5,
            "sentences": [
                {"text": "第一句测试字幕长度", "start_time": 0.2, "duration": 2.0, "speaker": "甲"},
                {"text": "第二句收尾", "start_time": 2.6, "duration": 1.5},
            ]}]}
        page = os.path.join(self.tmp, "index.html")
        with open(page, "w", encoding="utf-8") as f:
            f.write("""<!DOCTYPE html><html><head><meta charset="utf-8">
<script src="vendor/gsap.min.js"></script><script src="vendor/ctv-parts.js"></script>
<style>body{background:#111;color:#fff} #box{width:120px;height:80px;background:#38bdf8}</style>
</head><body>
<div id="sub"></div><div id="tw"></div><div id="num" data-unit="%">0</div>
<svg width="200" height="40"><path id="p" d="M10 20 L180 20" stroke="#fff" fill="none"/></svg>
<div id="box">卡片</div><div id="enter-card">入场卡</div><h1 id="head">核心机制拆解</h1>
<pre id="out"></pre>
<script>
try {
window.__TIMING__ = __TIMING_JSON__;
window.__DURATION__ = 4.5;
const tl = gsap.timeline({ paused: true });
const P = window.CTVParts;
P.subtitle(tl, '#sub', { mode: 'karaoke', activeColor: '#7dd3fc', color: '#64748b' });
P.typewriter(tl, '#tw', { at: 0.5, text: 'entropy = f(x)', cursor: true });
P.count(tl, '#num', { at: 0.4, to: 96.5, unit: '%', duration: 1.5 });
P.draw(tl, '#p', { at: 0.5, duration: 1.5 });
P.wipe(tl, '#box', { at: 0.8, direction: 'left', duration: 1.0 });
P.enter(tl, '#enter-card', { at: 1.6, preset: 'rise' });
P.revealChars(tl, '#head', { at: 0.4, stagger: 0.04, duration: 0.4 });
window.__timelines = { 'free-canvas': tl };
window.__snap = function() {
  tl.seek(0, true);
  const seq = (new URLSearchParams(location.search).get('seq') || '0').split(',').map(Number);
  for (const t of seq) tl.seek(t, false);
  const rows = Array.from(document.querySelectorAll('.ctv-sub-row')).map(function(r) {
    const spans = Array.from(r.querySelectorAll('span')).filter(function(s) {
      return !s.classList.contains('ctv-speaker'); });
    return { alpha: +parseFloat(getComputedStyle(r).opacity).toFixed(3),
             colors: spans.map(function(s) { return getComputedStyle(s).color; }) };
  });
  return {
    rows: rows,
    tw: document.getElementById('tw').textContent,
    num: document.getElementById('num').textContent,
    cardAlpha: +parseFloat(getComputedStyle(document.getElementById('enter-card')).opacity).toFixed(3),
    dash: +parseFloat(getComputedStyle(document.getElementById('p')).strokeDashoffset).toFixed(2),
    clip: getComputedStyle(document.getElementById('box')).clipPath,
    head: Array.from(document.querySelectorAll('#head span')).map(function(s) {
      return +parseFloat(getComputedStyle(s).opacity).toFixed(3); })
  };
};
document.getElementById('out').textContent = JSON.stringify(window.__snap());
} catch (e) {
  document.getElementById('out').textContent = JSON.stringify({ error: String(e), stack: e.stack });
}
</script></body></html>""".replace("__TIMING_JSON__", json.dumps(timing, ensure_ascii=False)))

        uri = Path(page).as_uri()
        # at 之前的直达帧：入场零件必须停在 from 初态（不能未开始先露全亮终态）
        pre = _extract_pre_json(self._chromium(f"{uri}?seq=0.3"))
        self.assertNotIn("error", pre, f"零件浏览器执行报错：{pre}")
        pre_after_jump = _extract_pre_json(self._chromium(f"{uri}?seq=4.2,0.3"))
        self.assertEqual(pre, pre_after_jump,
                         "先跳到零件补间之后、再 seek 回 at 之前，初态没有还原")
        self.assertEqual(pre["tw"].replace("▍", ""), "", f"打字机在 at 前已写出文字：{pre['tw']!r}")
        self.assertEqual(pre["num"], "0.0%", f"数字滚动在 at 前已推进：{pre['num']!r}")
        self.assertGreater(pre["dash"], 150, f"draw 在 at 前线条已画出（dash={pre['dash']}）")
        self.assertEqual(pre["cardAlpha"], 0, "enter 在 at 前元素已可见")
        self.assertEqual(pre["clip"], "inset(0% 100% 0% 0%)", f"wipe 在 at 前未裁住：{pre['clip']}")

        direct = _extract_pre_json(self._chromium(f"{uri}?seq=0.9"))
        jumped_back = _extract_pre_json(self._chromium(f"{uri}?seq=4.2,1.7,0.9"))
        self.assertEqual(direct, jumped_back,
                         "零件在任意跳帧后回到同一时刻的状态不一致（违反可 seek 契约）")

        # 语义判据：不是「两边一起错」，而是行为本身符合零件定义
        self.assertEqual(len(direct["head"]), len("核心机制拆解"))
        self.assertTrue(0 < len(direct["tw"]) < len("entropy = f(x)"),
                        f"打字机中途长度不对：{direct['tw']!r}")
        self.assertTrue(direct["num"].endswith("%") and direct["num"] != "0%",
                        f"数字滚动没写单位或没推进：{direct['num']!r}")
        self.assertTrue(0 < direct["dash"] < 168, f"draw 中途 dashoffset 未推进：{direct['dash']}")
        self.assertNotEqual(direct["clip"], pre["clip"], "wipe 中途 clip-path 没变化")
        self.assertEqual(direct["cardAlpha"], 0, "1.6s 才入场的卡片在 0.9s 不该可见")
        self.assertGreater(len(set(direct["rows"][0]["colors"])), 1,
                           "卡拉OK字幕中途没有出现「部分点亮、部分未点亮」的颜色分层")
        # 换句后（3.0s 在第二句 2.6–4.1 内，第一句应已隐藏；各补间已落定终值）
        s3 = _extract_pre_json(self._chromium(f"{uri}?seq=3.0"))
        self.assertAlmostEqual(s3["rows"][0]["alpha"], 0.0, places=2)
        self.assertGreater(s3["rows"][1]["alpha"], 0.9)
        self.assertEqual(s3["num"], "96.5%")
        self.assertEqual(s3["tw"], "entropy = f(x)")
        self.assertAlmostEqual(s3["dash"], 0.0, places=1)
        self.assertEqual(s3["cardAlpha"], 1)

    def test_default_scaffold_runs_and_screenshots_in_chromium(self):
        gsap = _gsap_file()
        if not gsap:
            self.skipTest("本机缓存没有 GSAP")
        m_dir = os.path.join(self.tmp, "tts")
        os.makedirs(m_dir)
        m = H.make_manifest()
        m.pop("opening_layout", None)
        m.pop("closing_layout", None)
        write_json_atomic(os.path.join(m_dir, "timing_manifest.json"), m)
        with wave.open(os.path.join(m_dir, "combined.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(b"\x00\x00" * int(m["total_duration"] * 24000))
        proj = os.path.join(self.tmp, "proj")
        proc = _run([sys.executable, FREE_CLI, "-m", os.path.join(m_dir, "timing_manifest.json"),
                     "-o", proj, "--gsap-src", gsap])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        index = os.path.join(proj, "index.html")
        text = open(index, encoding="utf-8").read()
        import free_project
        payload_segs = free_project.timing_payload(m)["segments"]
        probe_t = float(payload_segs[min(1, len(payload_segs) - 1)]["start_time"]) + 0.35
        hook = ("<script>try { window.__timelines['free-canvas'].seek(%f); "
                "document.documentElement.setAttribute('data-probe', 'ok:' + "
                "document.querySelectorAll('.seg-title span').length); } "
                "catch (e) { document.documentElement.setAttribute('data-probe', 'err:' + e.message); }"
                "</script></body>") % probe_t
        with open(index, "w", encoding="utf-8") as f:
            f.write(text.replace("</body>", hook, 1))
        dom = self._chromium(Path(index).as_uri())
        self.assertIn('data-probe="ok:', dom, f"默认零件骨架在浏览器里运行报错：{dom[-600:]}")
        shot = os.path.join(self.tmp, "frame.png")
        p = _run([CHROMIUM, "--headless", "--no-sandbox", "--disable-gpu",
                  "--allow-file-access-from-files",
                  "--window-size=1080,1440", f"--screenshot={shot}",
                  f"{Path(index).as_uri()}?seq=0"], )
        self.assertEqual(p.returncode, 0, p.stderr[-300:])
        with open(shot, "rb") as f:
            head = f.read(8)
        self.assertEqual(head, b"\x89PNG\r\n\x1a\n")
        self.assertGreater(os.path.getsize(shot), 15000, "截图像素内容过少，疑似空白页")


if __name__ == "__main__":
    unittest.main()
