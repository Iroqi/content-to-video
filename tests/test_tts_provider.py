"""TTS provider 协议层契约：_tts.py 的请求体形状、重试裁决与
synth_sentence 只经协议参数驱动 client（不感知提供方细节）。
"""
import base64
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import _helpers as H  # noqa: F401  sys.path 装配
import _tts as T
import pipeline as P


def _audio_payload(data=b"RIFFfake"):
    return {"choices": [{"message": {"audio": {
        "data": base64.b64encode(data).decode()}}}]}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class MimoRequestShape(unittest.TestCase):
    def _capture(self, payload, text="你好。", voice_id="茉莉",
                 voice_style=None, model="m", timeout=30):
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["headers"] = dict(req.header_items())
            captured["body"] = json.loads(req.data.decode("utf-8"))
            captured["timeout"] = timeout
            return FakeResponse(json.dumps(payload).encode("utf-8"))

        client = T.MimoTtsClient("k", "https://x.example/v1/")
        with mock.patch.object(T, "_open", fake_urlopen):
            audio = client.synthesize(text, voice_id, voice_style, model, timeout)
        return captured, audio

    def test_body_matches_openai_chat_completions(self):
        captured, audio = self._capture(_audio_payload())
        self.assertEqual(captured["url"], "https://x.example/v1/chat/completions")
        self.assertEqual(captured["headers"]["Authorization"], "Bearer k")
        body = captured["body"]
        self.assertEqual(body["model"], "m")
        self.assertEqual(body["audio"], {"format": "wav", "voice": "茉莉"})
        # 正文挂 assistant 预填充；无 voice_style 时只有一条消息
        self.assertEqual(body["messages"], [{"role": "assistant", "content": "你好。"}])
        self.assertEqual(captured["timeout"], 30)
        self.assertEqual(audio, b"RIFFfake")

        # 真实本地 HTTP：跨 origin 重定向必须在发出第二个请求前被拒绝，
        # bearer token 不能跟到另一台服务器。这里不 mock 网络层。
        received = []

        class SinkHandler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def _reply(self):
                received.append(self.headers.get("Authorization"))
                body = json.dumps(_audio_payload()).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = _reply
            do_POST = _reply

        class RedirectHandler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                self.send_response(302)
                self.send_header("Location", sink_url)
                self.send_header("Content-Length", "0")
                self.end_headers()

        sink = ThreadingHTTPServer(("127.0.0.1", 0), SinkHandler)
        redirect = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
        sink_url = "http://127.0.0.1:%d/v1/chat/completions" % sink.server_address[1]
        threads = [threading.Thread(target=s.serve_forever, daemon=True)
                   for s in (sink, redirect)]
        for thread in threads:
            thread.start()
        try:
            client = T.MimoTtsClient(
                "top-secret", "http://127.0.0.1:%d/v1" % redirect.server_address[1])
            with self.assertRaises(T.BadAudioResponseError) as cm:
                client.synthesize("你好。", "茉莉", None, "m", 5)
            self.assertIn("跨 origin 重定向", str(cm.exception))
            self.assertEqual(received, [], "Authorization 被转发到了另一 origin")
        finally:
            for server in (sink, redirect):
                server.shutdown()
                server.server_close()
            for thread in threads:
                thread.join(timeout=5)

    def test_voice_style_prepended_as_user_message(self):
        captured, _ = self._capture(_audio_payload(), voice_style="轻松一些")
        msgs = captured["body"]["messages"]
        self.assertEqual(msgs[0], {"role": "user", "content": "轻松一些"})
        self.assertEqual(msgs[1]["role"], "assistant")

    def test_no_voice_omits_voice_param(self):
        captured, _ = self._capture(_audio_payload(), voice_id=None)
        self.assertEqual(captured["body"]["audio"], {"format": "wav"})

    def test_response_without_audio_is_deterministic_failure(self):
        client = T.MimoTtsClient("k", "https://x.example/v1")
        with mock.patch.object(T, "_open",
                               lambda req, timeout=None: FakeResponse(
                                   json.dumps({"choices": [{"message": {"content": "纯文本"}}]}).encode())):
            with self.assertRaises(T.BadAudioResponseError) as cm:
                client.synthesize("你好。", "茉莉", None, "m", 30)
        self.assertTrue(T.is_non_retryable(cm.exception))

    def test_malformed_payloads_are_deterministic_failures(self):
        """畸形 body 必须收敛成 BadAudioResponseError，不能漏成裸异常。

        裸的 AttributeError/TypeError/binascii.Error 不带 status_code，
        is_non_retryable 会放它进重试队列——同一个错配的端点重试 3 次结果
        一模一样，白烧 3 次计费调用。逐个 case 钉住这里的类型防线。
        """
        cases = {
            "顶层是数组": ["a", "b"],
            "顶层是字符串": "plain text",
            "顶层是数字": 42,
            "choices 是字符串": {"choices": "x"},
            "choices[0] 是字符串": {"choices": ["hello"]},
            "choices[0] 是 null": {"choices": [None]},
            "data 是整数": {"choices": [{"message": {"audio": {"data": 123}}}]},
            "data 不是 base64": {"choices": [{"message": {"audio": {"data": "@@not-b64@@"}}}]},
            "data 是列表": {"choices": [{"message": {"audio": {"data": ["a"]}}}]},
            # 下面四条是**宽松解码**（base64.b64decode 默认 validate=False）会
            # 静默放过、而结果完全错的三类形态。它把字母表外的字符直接丢掉：
            #   "!!!!"      → b''（0 字节"音频"，直到 measure_duration 量出 0 才降级）
            #   "!!!!AAAA"  → 3 字节垃圾
            #   "QUJD!!!!"  → b'ABC'（尾部垃圾被吃掉，截断的音频照样写盘）
            #   "zz zz\tzz" → 4 字节垃圾（空白在宽松模式下不算错，但会被并进去）
            #   "  \n "     → b''（剥空白后是空串，而空串是合法 base64，validate=True 也不拦）
            # 三种都不抛错，于是 docstring 承诺的"端点配错当场报出"永远打不出来，
            # 失败分类与病因脱节。validate=True + 先剥空白 + 空串显式拦，一起堵住。
            "纯垃圾且长度为 4 的倍数": {"choices": [{"message": {"audio": {"data": "!!!!"}}}]},
            "垃圾前缀 + 合法尾段": {"choices": [{"message": {"audio": {"data": "!!!!AAAA"}}}]},
            "合法前缀 + 垃圾尾段": {"choices": [{"message": {"audio": {"data": "QUJD!!!!"}}}]},
            "data 是纯空白": {"choices": [{"message": {"audio": {"data": "  \n\t "}}}]},
        }
        for name, payload in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(T.BadAudioResponseError) as cm:
                    T._audio_from_response(payload)
                self.assertTrue(T.is_non_retryable(cm.exception),
                                f"{name} 应判为确定性失败（不该进重试队列）")

    def test_valid_payload_still_decodes(self):
        """类型防线不能误伤正常响应。"""
        self.assertEqual(T._audio_from_response(_audio_payload(b"RIFFx")), b"RIFFx")
        # RFC 2045 允许 base64 带换行/空格：先剥空白再严格校验，两者都要成立
        # （b"RIFFRIFF" 的 base64 是 "UklGRlJJRkY="，按 4 字符折三行）
        wrapped = {"choices": [{"message": {"audio": {"data": "UklG\n RlJJ\n RkY="}}}]}
        self.assertEqual(T._audio_from_response(wrapped), b"RIFF" * 2)
        # 空 choices 是"端点返回了空结果"，同样没有音频
        with self.assertRaises(T.BadAudioResponseError):
            T._audio_from_response({"choices": []})
        with self.assertRaises(T.BadAudioResponseError):
            T._audio_from_response({})


class RetryVerdict(unittest.TestCase):
    def test_status_code_table(self):
        # 4xx 一律确定性（枚举表漏一个码就白烧一轮额度，所以按区间判）
        for code in (400, 401, 403, 404, 405, 410, 413, 422, 431):
            self.assertTrue(T.is_non_retryable(T.TtsHttpError(code, "x")), code)
        for code in (408, 429, 500, 503):
            self.assertFalse(T.is_non_retryable(T.TtsHttpError(code, "x")), code)

    def test_http_error_keeps_status_when_body_unreadable(self):
        """响应体读不出来时状态码必须保住：丢了它，401 会被当成可重试的网络错误。"""
        class UnreadableHTTPError(urllib.error.HTTPError):
            def read(self, *a, **k):
                raise ConnectionResetError("broken")

        def boom(req, timeout=None):
            raise UnreadableHTTPError("http://x", 401, "Unauthorized", {}, None)

        with mock.patch.object(T, "_open", boom):
            with self.assertRaises(T.TtsHttpError) as cm:
                T.MimoTtsClient("k", "http://x").synthesize("你好", "v", "", "m", 1)
        self.assertEqual(cm.exception.status_code, 401)
        self.assertTrue(T.is_non_retryable(cm.exception))

    def test_network_errors_are_retryable(self):
        self.assertFalse(T.is_non_retryable(ConnectionResetError("boom")))
        self.assertFalse(T.is_non_retryable(ValueError("no status")))

    def test_malformed_url_is_not_misreported_as_bad_json(self):
        """证伪：urlopen 对畸形 base-url 自己抛 ValueError（`unknown url type`）。

        旧的 except ValueError 把 urlopen 与 json.loads 圈在同一段 try 里，于是
        "URL 根本没发出去"被报成"TTS 响应不是合法 JSON"——病因与药方全指错；
        且裸 ValueError 被判可重试，每句白跑三轮。URL 配错是确定性失败。
        """
        def boom(req, timeout=None):
            raise ValueError("unknown url type: 'not-a-url'")

        with mock.patch.object(T, "_open", boom):
            with self.assertRaises(T.BadAudioResponseError) as cm:
                T.MimoTtsClient("k", "not-a-url").synthesize(
                    "你好", "v", "", "m", 1)
        self.assertIn("base-url", str(cm.exception))
        self.assertTrue(T.is_non_retryable(cm.exception))

    def test_http_200_html_body_is_still_bad_json(self):
        """200 但 body 是 HTML（网关错误页）：仍是确定性失败，且归因不变。"""
        with mock.patch.object(T, "_open",
                               lambda req, timeout=None: FakeResponse(
                                   b"<html>502 Bad Gateway</html>")):
            with self.assertRaises(T.BadAudioResponseError) as cm:
                T.MimoTtsClient("k", "https://x.example/v1").synthesize(
                    "你好", "v", "", "m", 1)
        self.assertIn("不是合法 JSON", str(cm.exception))
        self.assertTrue(T.is_non_retryable(cm.exception))


class TtsBodyDecoding(unittest.TestCase):
    """响应体解码错误不许被误报成 URL 配错。"""

    @staticmethod
    def _resp(payload):
        class R:
            def __init__(self, data):
                self._d = data

            def read(self):
                return self._d

            def __enter__(self):
                return self

            def __exit__(self, *a):
                    return False
        return R(payload)

    def test_non_utf8_body_reports_the_body(self):
        """修复前：报的是"TTS 请求地址不合法（'utf-8' codec can't decode …）"。"""
        with mock.patch.object(T, "_open",
                               return_value=self._resp(b"\xff\xfe\x00bad gateway")):
            c = T.MimoTtsClient("k", "https://api.example.com/v1")
            with self.assertRaises(T.BadAudioResponseError) as cm:
                c.synthesize("你好", "冰糖", "", "m", 30)
        self.assertIn("UTF-8", str(cm.exception))
        # 真正的病因是响应体；把人引去改一个没错的 --base-url 是最贵的那种误导
        self.assertNotIn("地址不合法", str(cm.exception))

    def test_unknown_url_type_still_reports_the_url(self):
        """反向：urlopen 真的抛 `unknown url type` 时，诊断仍指向地址。"""
        def boom(_req, timeout=None):
            raise ValueError("unknown url type: 'notaurl'")
        with mock.patch.object(T, "_open", side_effect=boom):
            c = T.MimoTtsClient("k", "notaurl")
            with self.assertRaises(T.BadAudioResponseError) as cm:
                c.synthesize("你好", "冰糖", "", "m", 30)
        self.assertIn("地址不合法", str(cm.exception))


class SynthSentenceThroughProtocol(unittest.TestCase):
    """synth_sentence 只传领域参数给 client.synthesize，落盘/重试/失败清理归管线。"""

    class RecordingClient:
        def __init__(self, outcomes):
            self.outcomes = list(outcomes)
            self.calls = []

        def synthesize(self, text, voice_id, voice_style, model, timeout):
            self.calls.append((text, voice_id, voice_style, model, timeout))
            outcome = self.outcomes.pop(0)
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

    def _run(self, outcomes, speed=1.0, max_retries=3, seed=None):
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "s001.wav")
            if seed is not None:
                with open(out, "wb") as f:
                    f.write(seed)
            client = self.RecordingClient(outcomes)
            with mock.patch.object(P.time, "sleep"):
                ok, applied = P.synth_sentence(
                    client, "你好。", "茉莉", None, out,
                    ffmpeg_path="ffmpeg", speed=speed, model="m",
                    api_timeout=30, max_retries=max_retries)
            content = None
            if os.path.exists(out):
                with open(out, "rb") as f:
                    content = f.read()
        return ok, applied, client, content

    def test_success_writes_audio_and_passes_domain_args(self):
        ok, applied, client, content = self._run([b"RIFFfake"])
        self.assertEqual((ok, applied), (True, True))
        self.assertEqual(client.calls, [("你好。", "茉莉", None, "m", 30)])
        self.assertEqual(content, b"RIFFfake")

    def test_non_retryable_fails_first_attempt_and_leaves_no_file(self):
        ok, applied, client, content = self._run([T.TtsHttpError(401, "bad key")])
        self.assertEqual((ok, applied), (False, False))
        self.assertEqual(len(client.calls), 1)
        self.assertIsNone(content)

    def test_retryable_exhausts_retries_then_gives_up(self):
        ok, applied, client, content = self._run(
            [ConnectionResetError("x")] * 3 + [], max_retries=3)
        self.assertFalse(ok)
        self.assertEqual(len(client.calls), 3)
        self.assertIsNone(content)

    def test_api_failure_keeps_previously_synthesized_audio(self):
        """API 阶段失败不许删盘上那份：它是上一次成功合成的同句 WAV。

        删掉它再配 --on-fail silence，等于拿静音覆盖一条好配音，而且 sidecar
        随后为这条静音重写指纹——下次 --resume 命中缓存，好音频再也回不来。
        本函数只有在写盘那一步才真正拥有 out_path。
        """
        for outcomes in ([T.TtsHttpError(401, "bad key")],
                         [ConnectionResetError("x")] * 3):
            ok, _applied, _client, content = self._run(outcomes, seed=b"RIFFgood")
            self.assertFalse(ok)
            self.assertEqual(content, b"RIFFgood")

    def test_cancellation_stops_retries_and_post_request_writes(self):
        import threading
        for phase in ("before", "response", "failure"):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as td:
                out = os.path.join(td, "s001.wav")
                cancel = threading.Event()
                if phase == "before":
                    cancel.set()

                class Client:
                    calls = 0

                    def synthesize(self, *args):
                        self.calls += 1
                        cancel.set()
                        if phase == "failure":
                            raise ConnectionResetError("cancelled")
                        return b"RIFFlate"

                client = Client()
                ok, _ = P.synth_sentence(
                    client, "你好。", "茉莉", None, out,
                    ffmpeg_path="ffmpeg", speed=1.5, model="m",
                    api_timeout=30, cancel_event=cancel)
                self.assertFalse(ok)
                self.assertEqual(client.calls, 0 if phase == "before" else 1)
                self.assertFalse(os.path.exists(out))

    def test_last_failure_logged_as_giveup_not_retry(self):
        """最后一次失败要说"放弃"，不能还打 retry 3/3。

        打 retry 会让人以为后面还排着一次重试，排障时去找并不存在的第 4 次，
        真正的原因（已经重试到头了）被这条误导盖住。
        """
        import io as _io
        import contextlib as _cl
        buf = _io.StringIO()
        with _cl.redirect_stdout(buf):
            ok, _, client, _ = self._run([ConnectionResetError("boom")] * 3,
                                        max_retries=3)
        self.assertFalse(ok)
        log = buf.getvalue()
        self.assertIn("[retry 1/3]", log)
        self.assertIn("[retry 2/3]", log)
        self.assertIn("[giveup]", log)
        self.assertNotIn("[retry 3/3]", log,
                         "最后一次失败仍打 retry N/N，会让人以为还有下一次")


if __name__ == "__main__":
    unittest.main()
