#!/usr/bin/env python3
"""情景演绎视频生成器（scripts/gen_clip.py）的契约与幂等性测试。

全部 mock HTTP 与下载，不真联网、不依赖任何真实 API key。判据落在：
  - Flash 参数与三种模式互斥在本地预检，图片/首尾帧只接受公开 URL；
  - 提示词默认带「画面无文字/水印」约束，显式 --allow-text 才关闭；
  - 生成成功的 mp4 落盘并挂进 images.json（过 validate_images_json）；
  - 免费档 429 退避重试；失败/超时 exit 3 且半成品不污染 images.json；
  - 默认复用已存在 mp4（断点重跑不重新生成）；批量严格串行、fail-fast 保留已完成产物；
  - --dry-run 零网络零写盘；--resume-id 跳过创建直接轮询下载。
"""
import contextlib
import io
import json
import os
import tempfile
import unittest
import urllib.error
from unittest import mock

import _helpers as H  # noqa: F401  副作用：把 scripts/ 放进 sys.path
import gen_clip as GC
from _images_schema import validate_images_json

ENV_KEY = {"AGNES_API_KEY": "test-fake-key", "AGNES_BASE_URL": "https://api.agnes-ai.cn/v1"}


class _FakeResp:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        if isinstance(content, (dict, list)):
            json.dump(content, f)
        else:
            f.write(content)


def _fake_download(url, dest, timeout=180):
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "wb") as f:
        f.write(b"\x00\x00\x00\x18ftypmp42" + b"fake-video-bytes")
    return dest


class PayloadRules(unittest.TestCase):
    def test_prompt_suffix_and_flash_limits(self):
        p = GC.build_prompt("雨夜街头，行人撑伞走过")
        self.assertIn("雨夜街头", p)
        self.assertIn("不要出现任何文字", p)
        self.assertEqual(GC.build_prompt(p), p)  # 幂等，不重复追加
        self.assertNotIn("水印", GC.build_prompt("测试", allow_text=True))
        self.assertIn("水印", p)  # allow_text 只影响本次调用，不改动共享默认约束

        body = GC.build_payload("雨夜街头", seconds=6, aspect_ratio="3:4")
        self.assertEqual(body["size"], "720P")
        self.assertEqual(body["seconds"], "6")
        self.assertEqual(body["aspect_ratio"], "3:4")
        for bad_kw in ({"size": "1080P"}, {"seconds": 3}, {"seconds": 13},
                       {"images": ["https://x.com/%d.png" % i for i in range(6)]},
                       {"audios": ["https://x.com/%d.mp3" % i for i in range(4)]}):
            with self.assertRaises(ValueError, msg=str(bad_kw)):
                GC.build_payload("测试", **bad_kw)

    def test_modes_url_rules_and_mutual_exclusion(self):
        t = GC.build_payload("猫在窗台晒太阳")
        self.assertEqual(t["mode"], "text")
        self.assertNotIn("images", t)
        kf = GC.build_payload("人物转身走向窗边", aspect_ratio=None,
                              first_frame="https://x.com/first.png")
        self.assertEqual(kf["mode"], "keyframe")
        self.assertNotIn("aspect_ratio", kf)
        ref = GC.build_payload("角色奔跑", images=["https://x.com/1.png"])
        self.assertEqual(ref["mode"], "reference")

        with self.assertRaises(ValueError):
            GC.build_payload("混用", first_frame="https://x.com/a.png", images=["https://x.com/b.png"])
        with tempfile.TemporaryDirectory() as d:
            local = os.path.join(d, "pic.png")
            _write(local, "png-bytes")
            with self.assertRaisesRegex(ValueError, "公开"):
                GC.build_payload("参考本地图", images=[local])
        with self.assertRaisesRegex(ValueError, "公开"):
            GC.build_payload("data uri", images=["data:image/png;base64,AAAA"])

    def test_suggest_seconds_reads_manifest_and_clamps(self):
        with tempfile.TemporaryDirectory() as d:
            m = os.path.join(d, "timing_manifest.json")
            _write(m, {"segments": [{"id": "seg-real", "sentences": [{"start_time": 4.2, "duration": 4.0}, {"start_time": 8.5, "duration": 3.5}]}, {"id": "seg1", "duration": 7.6},
                                    {"id": "seg2", "duration": 25},
                                    {"id": "seg3", "duration": 1.5}]})
            self.assertEqual(GC.suggest_seconds(m, "seg-real"), 8)  # 8.5+3.5-4.2 = 7.8s → 8
            self.assertEqual(GC.suggest_seconds(m, "seg1"), 8)
            self.assertEqual(GC.suggest_seconds(m, "seg2"), 12)
            self.assertEqual(GC.suggest_seconds(m, "seg3"), 4)
            self.assertEqual(GC.suggest_seconds(m, "seg-missing"), 5)


class GenerationFlow(unittest.TestCase):
    def test_create_poll_download_and_attach_images_json(self):
        with tempfile.TemporaryDirectory() as d:
            img_json = os.path.join(d, "images.json")
            _write(img_json, {})
            seq = [
                {"video_id": "vid-123"},
                {"status": "pending"},
                {"status": "in_progress"},
                {"status": "completed", "data": [{"url": "https://cdn.example.com/a.mp4"}]},
            ]
            calls = []

            def fake_http(method, url, api_key, payload=None, **kw):
                calls.append((method, payload))
                self.assertEqual(api_key, "test-fake-key")
                return seq.pop(0)

            with mock.patch.dict(os.environ, ENV_KEY, clear=False), \
                    mock.patch.object(GC, "http_json", side_effect=fake_http), \
                    mock.patch.object(GC, "download_file", side_effect=_fake_download), \
                    mock.patch.object(GC.time, "sleep", return_value=None):
                rc = GC.main(["--images", img_json, "--segment", "seg2",
                              "--prompt", "雨夜街头，行人撑伞走过，镜头缓慢横移",
                              "--seconds", "6", "--aspect", "portrait"])
            self.assertEqual(rc, 0)
            self.assertEqual(len(calls), 4)  # 1 POST + 3 GET
            self.assertEqual(calls[0][0], "POST")
            self.assertIn("不要出现任何文字", calls[0][1]["prompt"])
            self.assertEqual(calls[0][1]["aspect_ratio"], "4:3")  # 普通图槽默认 4:3

            with open(img_json, encoding="utf-8") as f:
                m = json.load(f)
            validate_images_json(m)
            entry = m["seg2"]
            self.assertEqual(entry["src"], "images/seg2-clip.mp4")
            self.assertIs(entry["muted"], True)
            self.assertIs(entry["loop"], True)
            self.assertEqual(entry["provider"], "agnes-video-2.5-flash")
            self.assertTrue(os.path.getsize(os.path.join(d, entry["src"])) > 0)

    def test_existing_mp4_reused_without_http(self):
        with tempfile.TemporaryDirectory() as d:
            img_json = os.path.join(d, "images.json")
            _write(img_json, {"seg2": {"src": "images/old.mp4"}})
            mp4 = os.path.join(d, "images", "seg2-clip.mp4")
            os.makedirs(os.path.dirname(mp4), exist_ok=True)
            with open(mp4, "wb") as f:
                f.write(b"existing-mp4-bytes")

            with mock.patch.dict(os.environ, ENV_KEY, clear=False), \
                    mock.patch.object(GC, "http_json", side_effect=AssertionError("不应发请求")):
                with contextlib.redirect_stderr(io.StringIO()):
                    rc1 = GC.main(["--images", img_json, "--segment", "seg2", "--prompt", "新画面"])
                self.assertEqual(rc1, 2)  # 已有条目未加 --force 拒绝覆盖
                self.assertEqual(json.loads(open(img_json, encoding='utf-8').read())["seg2"]["src"], "images/old.mp4")

                rc2 = GC.main(["--images", img_json, "--segment", "seg2", "--prompt", "新画面", "--force"])
                self.assertEqual(rc2, 0)
            self.assertEqual(json.loads(open(img_json, encoding='utf-8').read())["seg2"]["src"], "images/seg2-clip.mp4")
            with open(mp4, "rb") as f:
                self.assertEqual(f.read(), b"existing-mp4-bytes")  # 未被重生成

    def test_http_429_retries_and_401_raises(self):
        err429 = urllib.error.HTTPError("https://x", 429, "Too Many", {}, io.BytesIO(b"rate limit"))
        err401 = urllib.error.HTTPError("https://x", 401, "Unauthorized", {}, io.BytesIO(b"bad key"))
        sleeps = []
        with mock.patch("urllib.request.urlopen", side_effect=[err429, _FakeResp({"id": "v1"})]):
            out = GC.http_json("POST", "https://api.test/v1/videos", "k", payload={"a": 1},
                               sleep_fn=sleeps.append)
        self.assertEqual(out, {"id": "v1"})
        self.assertEqual(len(sleeps), 1)  # 退避一次后成功

        with mock.patch("urllib.request.urlopen", side_effect=err401):
            with self.assertRaisesRegex(ValueError, "AGNES_API_KEY"):
                GC.http_json("POST", "https://api.test/v1/videos", "k", payload={},
                             sleep_fn=lambda s: self.fail("401 不应重试等待"))

    def test_failed_task_and_missing_key_leave_no_entry(self):
        with tempfile.TemporaryDirectory() as d:
            img_json = os.path.join(d, "images.json")
            _write(img_json, {"seg1": {"src": "images/a.mp4"}})
            # 缺 API key → exit 2
            with mock.patch.dict(os.environ, {"AGNES_API_KEY": ""}, clear=False), \
                    contextlib.redirect_stderr(io.StringIO()):
                rc = GC.main(["--images", img_json, "--segment", "seg2", "--prompt", "画面"])
            self.assertEqual(rc, 2)
            # 任务 failed → exit 3，images.json 不新增脏条目
            seq = [{"video_id": "v-fail"}, {"status": "failed", "error": "内容审核未过"}]
            with mock.patch.dict(os.environ, ENV_KEY, clear=False), \
                    mock.patch.object(GC, "http_json", side_effect=lambda *a, **k: seq.pop(0)), \
                    mock.patch.object(GC.time, "sleep", return_value=None), \
                    contextlib.redirect_stderr(io.StringIO()):
                rc2 = GC.main(["--images", img_json, "--segment", "seg2", "--prompt", "画面"])
            self.assertEqual(rc2, 3)
            self.assertEqual(json.loads(open(img_json, encoding='utf-8').read()), {"seg1": {"src": "images/a.mp4"}})

    def test_plan_strict_serial_and_fail_fast_keeps_completed(self):
        with tempfile.TemporaryDirectory() as d:
            img_json = os.path.join(d, "images.json")
            _write(img_json, {})
            plan = os.path.join(d, "plan.json")
            _write(plan, [{"segment": "seg1", "prompt": "场景一：清晨厨房做咖啡"},
                          {"segment": "seg2", "prompt": "场景二：午后公园慢跑"}])
            events = []
            ids = iter(["v-a", "v-b"])

            def fake_http(method, url, api_key, payload=None, **kw):
                if method == "POST":
                    vid = next(ids)
                    events.append("create:" + vid)
                    return {"video_id": vid}
                vid = url.split("video_id=")[1].split("&")[0]
                events.append("poll:" + vid)
                return {"status": "completed", "video_url": "https://cdn.example.com/%s.mp4" % vid}

            def fake_dl(url, dest, timeout=180):
                vid = os.path.basename(url).replace(".mp4", "")
                events.append("download:" + vid)
                return _fake_download(url, dest)

            with mock.patch.dict(os.environ, ENV_KEY, clear=False), \
                    mock.patch.object(GC, "http_json", side_effect=fake_http), \
                    mock.patch.object(GC, "download_file", side_effect=fake_dl):
                rc = GC.main(["--images", img_json, "--plan", plan])
            self.assertEqual(rc, 0)
            # v-b 的 create 必须排在 v-a 的 download 之后（免费档并发限制：严格串行）
            self.assertLess(events.index("download:v-a"), events.index("create:v-b"), events)
            m = json.loads(open(img_json, encoding='utf-8').read())
            self.assertEqual(set(m), {"seg1", "seg2"})

            # 第二条失败：fail-fast 退 3，第一条已挂载成果保留
            _write(plan, [{"segment": "seg3", "prompt": "场景三：夜景城市航拍"},
                          {"segment": "seg4", "prompt": "场景四：失败镜头"}])
            seq = [{"video_id": "v-c"}, {"status": "completed", "url": "https://cdn.example.com/v-c.mp4"},
                   {"video_id": "v-d"}, {"status": "failed"}]

            def http2(method, url, api_key, payload=None, **kw):
                return seq.pop(0)

            with mock.patch.dict(os.environ, ENV_KEY, clear=False), \
                    mock.patch.object(GC, "http_json", side_effect=http2), \
                    mock.patch.object(GC, "download_file", side_effect=_fake_download), \
                    mock.patch.object(GC.time, "sleep", return_value=None), \
                    contextlib.redirect_stderr(io.StringIO()):
                rc2 = GC.main(["--images", img_json, "--plan", plan])
            self.assertEqual(rc2, 3)
            m2 = json.loads(open(img_json, encoding='utf-8').read())
            self.assertIn("seg3", m2)
            self.assertNotIn("seg4", m2)

    def test_guards_dry_run_and_resume_id(self):
        with tempfile.TemporaryDirectory() as d:
            proj = os.path.join(d, "proj")
            os.makedirs(proj, exist_ok=True)
            img_json = os.path.join(proj, "images.json")
            _write(img_json, {})
            # --out 越出项目目录、落进 skill 源码目录均拒绝
            for bad_out in (os.path.join(d, "outside.mp4"),
                            os.path.join(H.SKILL_DIR, "tmp-clip.mp4")):
                with mock.patch.object(GC, "http_json", side_effect=AssertionError("不应发请求")), \
                        contextlib.redirect_stderr(io.StringIO()):
                    rc = GC.main(["--images", img_json, "--segment", "seg1",
                                  "--prompt", "测试", "--out", bad_out])
                self.assertEqual(rc, 2)

            # --dry-run：纯 JSON 输出、零网络、零文件落盘
            buf = io.StringIO()
            with mock.patch.object(GC, "http_json", side_effect=AssertionError("不应发请求")), \
                    contextlib.redirect_stdout(buf):
                rc_dry = GC.main(["--images", img_json, "--segment", "seg1",
                                  "--prompt", "一只柴犬在雪地奔跑", "--dry-run"])
            self.assertEqual(rc_dry, 0)
            preview = json.loads(buf.getvalue())
            self.assertEqual(preview["src"], "images/seg1-clip.mp4")
            self.assertEqual(preview["payload"]["mode"], "text")
            self.assertEqual(preview["payload"]["aspect_ratio"], "4:3")
            # --source 指定该段为 canvas 满幅时自动改用 3:4
            src_json = os.path.join(d, "src.json")
            _write(src_json, {"title": "t", "segments": [{"id": "seg1", "layout": "canvas", "image": "a.png", "text": "一句旁白测试。"}]})
            self.assertEqual(GC._ratio_for("portrait", None, "text", src_json, "seg1"), "3:4")
            self.assertEqual(json.loads(open(img_json, encoding='utf-8').read()), {})

            # --resume-id：跳过 POST 直接轮询下载
            calls = []

            def http_resume(method, url, api_key, payload=None, **kw):
                calls.append(method)
                if method == "POST":
                    raise AssertionError("resume-id 不应创建新任务")
                return {"status": "completed", "url": "https://cdn.example.com/done.mp4"}

            with mock.patch.dict(os.environ, ENV_KEY, clear=False), \
                    mock.patch.object(GC, "http_json", side_effect=http_resume), \
                    mock.patch.object(GC, "download_file", side_effect=_fake_download):
                rc_r = GC.main(["--images", img_json, "--segment", "seg1",
                                "--resume-id", "vid-existing"])
            self.assertEqual(rc_r, 0)
            self.assertEqual(calls, ["GET"])
            self.assertTrue(os.path.isfile(os.path.join(proj, "images", "seg1-clip.mp4")))


if __name__ == "__main__":
    unittest.main()
