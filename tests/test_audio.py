"""concat_audio 的两条路径：同格式走标准库串接（ffmpeg_path=None 传进来就不能被用到），
混采样率/混声道先经 ffmpeg 归一再串接。"""
import array
import contextlib
import io
import json
import math
import os
import shutil
import subprocess
import tempfile
import types
import unittest
import wave
from unittest import mock

import _helpers as H  # noqa: F401
import pipeline
from _audio import (concat_audio, mix_bgm, normalize_loudness,
                    measure_integrated_loudness)
from _manifest_schema import validate_timing_manifest


def _mk(path, rate, channels, frames):
    with wave.open(path, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x01\x00" * (frames * channels))


class Concat(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def p(self, name):
        return os.path.join(self.dir.name, name)

    def test_two_sentences_with_gap(self):
        a, b, out = (self.p(n) for n in ("a.wav", "b.wav", "combined.wav"))
        _mk(a, 24000, 1, 4800)
        _mk(b, 24000, 1, 7200)
        self.assertTrue(concat_audio(None, [a, b], 0.4, out))
        with wave.open(out, "rb") as w:
            self.assertEqual(w.getnchannels(), 1)
            self.assertEqual(w.getframerate(), 24000)
            self.assertEqual(w.getsampwidth(), 2)
            # gap 整帧精度：0.4s × 24000 = 9600，无量化漂移
            self.assertEqual(w.getnframes(), 4800 + 9600 + 7200)

    def test_no_gap_is_pure_sum(self):
        a, b, out = (self.p(n) for n in ("a.wav", "b.wav", "combined.wav"))
        _mk(a, 44100, 2, 1000)
        _mk(b, 44100, 2, 1500)
        self.assertTrue(concat_audio(None, [a, b], 0.0, out))
        with wave.open(out, "rb") as w:
            self.assertEqual((w.getnchannels(), w.getframerate()), (2, 44100))
            self.assertEqual(w.getnframes(), 2500)

    def test_single_file_has_no_trailing_silence(self):
        a, out = self.p("a.wav"), self.p("combined.wav")
        _mk(a, 24000, 1, 3000)
        self.assertTrue(concat_audio(None, [a], 0.4, out))
        with wave.open(out, "rb") as w:
            self.assertEqual(w.getnframes(), 3000)

    def test_empty_list_fails(self):
        self.assertFalse(concat_audio(None, [], 0.4, self.p("combined.wav")))


class MixedSampleRates(unittest.TestCase):
    """混采样率/混声道必须先归一再串接——这段代码修过一个真实的静默损坏。

    注释里记着那个坑：44100 与 24000 直接拼，wave 头写的是 44100，短边的
    字节按 44100 解读出来只有原长的 0.545 倍——产物能播、时长短一大截，
    全流程零报错。所以这里用真 ffmpeg 跑一遍，钉住"归一后的总帧数对得上"。
    没有 ffmpeg 的环境整类 skip，不假装通过。
    """

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def p(self, name):
        return os.path.join(self.dir.name, name)

    def _duration(self, path):
        with wave.open(path, "rb") as w:
            return w.getnframes() / float(w.getframerate())

    @unittest.skipUnless(shutil.which("ffmpeg"), "需要 ffmpeg 做格式归一")
    def test_mixed_rates_normalized_to_majority(self):
        # 2 句 1.0s：多数派是 24000/单声道，那句 44100/立体声要被归一到它
        a, b, out = (self.p(n) for n in ("a.wav", "b.wav", "combined.wav"))
        _mk(a, 24000, 1, 24000)
        _mk(b, 44100, 2, 44100)
        self.assertTrue(concat_audio("ffmpeg", [a, b], 0.5, out))
        with wave.open(out, "rb") as w:
            self.assertEqual(w.getframerate(), 24000)
            self.assertEqual(w.getnchannels(), 1)
        # 1.0 + 0.5(gap) + 1.0 = 2.5s。归一错的话这句会缩到 0.545s，
        # 断言的是这个总长——正是当初静默损坏的那个量。
        self.assertAlmostEqual(self._duration(out), 2.5, delta=0.05)

    @unittest.skipUnless(shutil.which("ffmpeg"), "需要 ffmpeg 做格式归一")
    def test_normalized_temp_files_are_cleaned_up(self):
        """归一化中间产物不能留在输出目录：它们是 _concat_norm*.wav 残渣。"""
        a, b, out = (self.p(n) for n in ("a.wav", "b.wav", "combined.wav"))
        _mk(a, 24000, 1, 12000)
        _mk(b, 44100, 2, 44100)
        self.assertTrue(concat_audio("ffmpeg", [a, b], 0.2, out))
        leftovers = [n for n in os.listdir(self.dir.name)
                     if n.startswith("_concat_norm")]
        self.assertEqual(leftovers, [], f"归一中间产物没清掉：{leftovers}")

    @unittest.skipUnless(shutil.which("ffmpeg"), "需要 ffmpeg 做格式归一")
    def test_normalization_failure_is_not_silent(self):
        """输入坏掉时归一必须失败并返回 False，不能拼出一份半截产物。"""
        a, b, out = (self.p(n) for n in ("a.wav", "b.wav", "combined.wav"))
        _mk(a, 24000, 1, 12000)
        with open(b, "wb") as f:
            f.write(b"RIFFnot-a-real-wav-file")
        self.assertFalse(concat_audio("ffmpeg", [a, b], 0.2, out))
        self.assertFalse(os.path.exists(out),
                         "归一失败却留下了 combined.wav——会被当成有效成片缓存")


class ApplySpeedFailurePaths(unittest.TestCase):
    """atempo 失败路径的收尾：tmp 不许留残渣，一次失败不许打两条 warn。"""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.wav = os.path.join(self.dir.name, "s001.wav")
        _mk(self.wav, 24000, 1, 12000)

    def _tmps(self):
        return [n for n in os.listdir(self.dir.name) if ".spd." in n]

    def test_ffmpeg_oserror_cleans_tmp_and_degrades(self):
        """证伪：ffmpeg 半路没了时 _run_ff 原样上抛 OSError，mkstemp 建的空
        tmp 留在盘上——本次运行里就是残渣，且 apply_speed 的"失败返回 False"
        契约被裸抛破坏（resume 分支旧代码直接炸栈）。"""
        import _audio as A
        with mock.patch.object(A, "_run_ff", side_effect=OSError("ffmpeg 不见了")):
            self.assertFalse(A.apply_speed("ffmpeg", self.wav, 1.5))
        self.assertEqual(self._tmps(), [], "OSError 路径留下 tmp 残渣")

    def test_zero_frame_product_warns_once_and_cleans_tmp(self):
        """证伪：returncode=0 但产物 0 帧时，旧代码往下多走一条
        "atempo failed"——一次失败两条 warn，第二条的 stderr 还常常是空的。"""
        import _audio as A
        import io
        import contextlib
        with mock.patch.object(A, "_run_ff",
                               return_value=mock.Mock(returncode=0, stderr=b"")):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertFalse(A.apply_speed("ffmpeg", self.wav, 1.5))
        warns = [l for l in err.getvalue().splitlines() if "speed-skip" in l]
        self.assertEqual(len(warns), 1, f"一次失败打了 {len(warns)} 条 warn")
        self.assertIn("产物为空", warns[0])
        self.assertEqual(self._tmps(), [], "0 帧产物路径留下 tmp 残渣")


class MasterPostprocess(unittest.TestCase):
    """母带后处理的产物级契约：响度真达标、BGM 真混入、帧数不变、失败不毁母带。"""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.ff = shutil.which("ffmpeg") or "ffmpeg"

    def p(self, name):
        return os.path.join(self.dir.name, name)

    def _sine(self, name, freq, dur, rate=44100, channels=1, vol=0.25):
        out = self.p(name)
        subprocess.run(
            [self.ff, "-y", "-f", "lavfi", "-i",
             f"sine=frequency={freq}:duration={dur}:sample_rate={rate}",
             "-af", f"volume={vol}", "-ar", str(rate), "-ac", str(channels), out],
            check=True, capture_output=True)
        return out

    def _rms(self, path, start_s=0.0, end_s=None):
        with wave.open(path, "rb") as w:
            rate = w.getframerate()
            w.setpos(int(start_s * rate))
            n = int(end_s * rate) - int(start_s * rate) if end_s is not None else w.getnframes()
            raw = w.readframes(max(0, n))
        vals = array.array("h")
        vals.frombytes(raw)
        return math.sqrt(sum(v * v for v in vals) / max(1, len(vals))) / 32768.0

    @unittest.skipUnless(shutil.which("ffmpeg"), "需要真实 ffmpeg loudnorm")
    def test_loudnorm_two_pass_hits_target_and_preserves_frames(self):
        wav = self._sine("quiet.wav", 440, 3.0, rate=44100, channels=1, vol=0.08)
        before = measure_integrated_loudness(self.ff, wav)
        self.assertLess(before["input_i"], -22.0, f"测试夹具本身不够安静：{before}")
        info = normalize_loudness(self.ff, wav, target_i=-16.0)
        after = measure_integrated_loudness(self.ff, wav)
        with wave.open(wav, "rb") as w:
            self.assertEqual((w.getframerate(), w.getnchannels(), w.getnframes()),
                             (44100, 1, 132300), "响度归一改变了采样率、声道或物理帧数")
        self.assertTrue(info["loudnorm"])
        self.assertAlmostEqual(after["input_i"], -16.0, delta=1.0,
                               msg=f"归一后响度没到位：{before['input_i']} -> {after['input_i']}")

    @unittest.skipUnless(shutil.which("ffmpeg"), "需要真实 ffmpeg 混音")
    def test_mix_bgm_loops_short_stereo_bgm_into_mono_voice_without_length_change(self):
        # 2.5s 静音人声（固定帧数）+ 0.6s 短 BGM（立体声 48k）→ 循环铺满且帧数不变
        voice = self.p("silence_voice.wav")
        with wave.open(voice, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(b"\x00\x00" * (24000 * 5 // 2))
        bgm = self._sine("bgm.wav", 220, 0.6, rate=48000, channels=2, vol=1.0)
        info = mix_bgm(self.ff, voice, bgm, volume=0.25, fade=0.2)
        with wave.open(voice, "rb") as w:
            self.assertEqual((w.getframerate(), w.getnchannels(), w.getnframes()),
                             (24000, 1, 60000), "混 BGM 后人声母带帧数或声道变了")
        # 1.5–2.0s 已超出原 BGM 的 0.6s 长度：这段有声音才证明 -stream_loop 循环真生效了
        self.assertGreater(self._rms(voice, 1.5, 2.0), 0.008,
                           "超出 BGM 原时长后没有声音（循环没生效或 amix 丢了它）")
        self.assertEqual(info["file"], "bgm.wav")
        self.assertTrue(info["ducking"])

    @unittest.skipUnless(shutil.which("ffmpeg"), "需要真实 ffmpeg 混音")
    def test_mix_bgm_failure_never_replaces_voice_master(self):
        voice = self._sine("voice.wav", 330, 1.5, rate=24000, vol=0.3)
        with open(voice, "rb") as f:
            before_bytes = f.read()
        with self.assertRaises(RuntimeError):
            mix_bgm(self.ff, voice, self.p("missing.wav"))
        bad = self.p("corrupt.mp3")
        with open(bad, "wb") as f:
            f.write(b"not an audio stream at all")
        with self.assertRaises(RuntimeError):
            mix_bgm(self.ff, voice, bad)
        with open(voice, "rb") as f:
            self.assertEqual(f.read(), before_bytes, "混音失败却改动了原母带（原子性被破坏）")
        leftovers = [n for n in os.listdir(self.dir.name) if n.startswith(".post.")]
        self.assertEqual(leftovers, [], f"失败路径留下临时文件残渣：{leftovers}")

    @unittest.skipUnless(shutil.which("ffmpeg"), "需要真实 ffmpeg 混音")
    def test_postprocess_reconcat_is_idempotent_and_schema_checked(self):
        # 每次从逐句重拼母带再做后处理：--resume 重跑或改 BGM 参数不会叠混两次
        a, b = self.p("s1.wav"), self.p("s2.wav")
        _mk(a, 24000, 1, 24000)
        _mk(b, 24000, 1, 24000)
        bgm = self._sine("loop.wav", 180, 0.5, vol=0.3)
        args = types.SimpleNamespace(loudnorm=True, loudnorm_target=-16.0, bgm=bgm,
                                     bgm_volume=0.2, bgm_fade=0.3)
        combined = self.p("combined.wav")
        rms_runs = []
        post = None
        for _ in range(2):
            self.assertTrue(concat_audio(self.ff, [a, b], 0.2, combined))
            with contextlib.redirect_stderr(io.StringIO()), \
                    contextlib.redirect_stdout(io.StringIO()):
                post = pipeline._postprocess_combined_audio(args, self.ff, combined, 2.2)
            rms_runs.append(self._rms(combined))
        self.assertAlmostEqual(rms_runs[0], rms_runs[1], places=4,
                               msg=f"第二次跑完 BGM 变响（叠混了）：{rms_runs}")
        m = H.make_manifest()
        m["audio_post"] = post
        validate_timing_manifest(m)
        for bad_ap in ({"loudnorm": "yes"}, {"loudnorm": True, "typo": 1},
                       {"loudnorm": True, "bgm": {"file": "x.wav", "volume": 0.2}}):
            bad = dict(m, audio_post=bad_ap)
            with self.assertRaises(ValueError, msg=f"坏 audio_post 被放行：{bad_ap}"):
                validate_timing_manifest(bad)

    def test_pipeline_audio_args_fail_fast_before_tts(self):
        src = self.p("source.json")
        with open(src, "w", encoding="utf-8") as f:
            json.dump(H.sample_source(), f)
        cases = [
            ["--bgm", self.p("does-not-exist.mp3")],
            ["--no-tts", "--bgm", self.p("does-not-exist.mp3")],
            ["--bgm-volume", "1.4"],
            ["--loudnorm-target", "-2"],
        ]
        for idx, extra in enumerate(cases):
            err = io.StringIO()
            with self.assertRaises(SystemExit) as ctx, \
                    contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                pipeline.main(["--source", src, "-o", self.p(f"out-{idx}")] + extra)
            self.assertEqual(ctx.exception.code, 2, f"{extra} 未以参数错误码 2 拒绝")


if __name__ == "__main__":
    unittest.main()
