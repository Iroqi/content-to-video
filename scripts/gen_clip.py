#!/usr/bin/env python3
"""情景演绎 / B-roll 视频素材生成（可选旁路）：Agnes Video → mp4 → images.json。

定位：第 3 步配图阶段的**素材预生产器**，与 attach_media 同一层，不进 run.py 主链路。
视频生成是外部异步任务（免费档同时只准 1 个任务、单条耗时 1.5–3 分钟、结果非确定），
所以脚本只做三件事，且严格串行：

1. 调 Agnes Video 兼容 API（agnes-video-2.5-flash）创建任务、轮询状态、下载 mp4；
2. 默认幂等复用：目标 mp4 已存在且非空就直接复用（不重新花几分钟生成），重跑安全；
3. 调 attach_media 的带锁事务把视频挂成合规 images.json 条目（默认静音 loop，
   槽位窗口由渲染器按 data-duration 精确裁剪，视频长度与段长不齐也不会黑屏）。

第一性原理分工：情景演绎、人物动作、环境氛围交给视频模型；精确文字、数据图表、
逻辑推演不要交给它（模型写汉字易乱码、画结构易错），字幕与数字仍由管线叠加。
提示词默认自动追加「画面内不出现文字/字幕/水印」，--allow-text 可关闭。

API key 只从环境变量 AGNES_API_KEY 读取，本文件不含任何内置密钥。
AGNES_BASE_URL 可覆盖默认端点（默认 https://api.agnes-ai.cn/v1）。

退出码：0 成功；2 参数/契约/配置/鉴权错误；3 生成失败、超时或下载失败。
只使用标准库，兼容 Python 3.9+。边界说明见 references/formats.md。
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.dont_write_bytecode = True

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _images_schema import classify_media_path  # noqa: E402
from _script_utils import is_inside  # noqa: E402
from _segments import is_valid_sid  # noqa: E402
from attach_media import attach, build_video_entry  # noqa: E402

_skill_root = os.path.realpath(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_model_name = "agnes-video-2.5-flash"
_default_base_url = "https://api.agnes-ai.cn/v1"
_min_seconds = 4
_max_seconds = 12
_max_images = 5
_max_audios = 3
_valid_ratios = ("21:9", "16:9", "4:3", "1:1", "3:4", "9:16")
_no_text_suffix = "，画面内干净，不要出现任何文字、字幕、水印或标志"
_known_url_keys = (
    "video_url", "videoUrl", "url", "download_url", "downloadUrl",
    "file_url", "output_url", "result_url", "video_url_hd", "video",
)
_plan_keys = {
    "segment", "prompt", "seconds", "out", "aspect_ratio", "seed",
    "images", "audios", "first_frame", "last_frame", "muted", "volume",
    "media_start", "fade_in", "fade_out", "no_loop",
}


class _HttpStatusError(RuntimeError):
    def __init__(self, code, body):
        super().__init__("HTTP %s: %s" % (code, body[:400]))
        self.code = code
        self.body = body


def _err(msg):
    print("[error] %s" % msg, file=sys.stderr)


def query_url_from_base(base_url):
    p = urllib.parse.urlparse(base_url)
    return "%s://%s/agnesapi" % (p.scheme, p.netloc)


def _public_url(value, kind):
    v = str(value or "").strip()
    if v.startswith(("http://", "https://")):
        return v
    if v.startswith("data:") or os.path.isfile(v):
        raise ValueError(
            "%s 收到本地文件或 Data URI：视频生成接口只接受公开可访问 URL，不会自动上传。"
            "请先传到图床/对象存储，再把公开 https:// 链接传进来" % kind)
    raise ValueError("%s 不是 http(s) URL：%r" % (kind, value))


def build_prompt(text, allow_text=False):
    prompt = str(text or "").strip()
    if not prompt:
        raise ValueError("prompt 不能为空：请写清主体 + 动作 + 场景 + 运镜 + 氛围")
    if not allow_text and _no_text_suffix not in prompt:
        prompt = prompt.rstrip("。，, ") + _no_text_suffix
    return prompt


def build_payload(prompt, seconds=5, aspect_ratio="3:4", size="720P", seed=None,
                  images=None, audios=None, first_frame=None, last_frame=None,
                  allow_text=False):
    """构造 Agnes Video 请求体，本地预检 Flash 限制与模式互斥（与服务端 400 顺序一致）。"""
    size = str(size).strip()
    if size != "720P":
        raise ValueError("size 只支持 '720P'（收到 %r），输出像素由 aspect_ratio 决定" % size)
    sec = str(seconds).strip()
    if not sec.isdigit() or not (_min_seconds <= int(sec) <= _max_seconds):
        raise ValueError("seconds 只支持 %d–%d 的整数秒（收到 %r），接口按字符串发送"
                         % (_min_seconds, _max_seconds, seconds))

    images = [_public_url(u, "images") for u in (images or [])]
    audios = [_public_url(u, "audios") for u in (audios or [])]
    ff = _public_url(first_frame, "first_frame") if first_frame else None
    lf = _public_url(last_frame, "last_frame") if last_frame else None
    if len(images) > _max_images:
        raise ValueError("images 最多 %d 张，收到 %d 张" % (_max_images, len(images)))
    if len(audios) > _max_audios:
        raise ValueError("audios 最多 %d 段，收到 %d 段" % (_max_audios, len(audios)))
    if (ff or lf) and (images or audios):
        raise ValueError("首尾帧（keyframe）与参考图/音频（reference）不能混用")
    if (ff or lf):
        mode = "keyframe"
    elif images or audios:
        mode = "reference"
    else:
        mode = "text"

    payload = {
        "model": _model_name,
        "prompt": build_prompt(prompt, allow_text=allow_text),
        "mode": mode,
        "size": size,
        "seconds": sec,
    }
    # keyframe 画幅跟随首帧；未显式给 aspect_ratio 时不发送该字段
    if aspect_ratio is not None or mode != "keyframe":
        ratio = (aspect_ratio or "16:9").strip()
        if ratio not in _valid_ratios:
            raise ValueError("aspect_ratio 只支持 %s（收到 %r）"
                             % ("/".join(_valid_ratios), ratio))
        payload["aspect_ratio"] = ratio
    if seed is not None:
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise ValueError("seed 必须是整数")
        payload["seed"] = seed
    if ff:
        payload["first_frame"] = ff
    if lf:
        payload["last_frame"] = lf
    if images:
        payload["images"] = images
    if audios:
        payload["audios"] = audios
    return payload


def http_json(method, url, api_key, payload=None, timeout=60, retries=5, sleep_fn=time.sleep):
    """发 JSON 请求；429/503 队列满与网络错误退避重试（打印进度），401 直接报鉴权错。"""
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Authorization": "Bearer %s" % api_key}
    if body is not None:
        headers["Content-Type"] = "application/json"
    last_exc = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")
            if e.code == 401:
                raise ValueError("AGNES_API_KEY 无效或已过期（HTTP 401），请检查环境变量") from e
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                last_exc = _HttpStatusError(e.code, detail)
                # 429 限速与 503 队列满往往要等别的任务完成才释放名额，多给耐心；其余 5xx 短退避
                wait = (min(60.0, 15.0 * (attempt + 1)) if e.code in (429, 503)
                        else min(30.0, 5.0 * (attempt + 1)))
                print("[retry] HTTP %s（限速或服务端队列繁忙），%d 秒后重试 (%d/%d)"
                      % (e.code, int(wait), attempt + 1, retries), file=sys.stderr, flush=True)
                sleep_fn(wait)
                continue
            raise _HttpStatusError(e.code, detail) from e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last_exc = e
            if attempt < retries:
                sleep_fn(min(30.0, 5.0 * (attempt + 1)))
                continue
            raise RuntimeError("网络请求失败（已重试 %d 次）：%s" % (retries, e)) from e
    raise RuntimeError("请求未成功：%s" % last_exc)


def probe_video_url(resp):
    if not isinstance(resp, dict):
        return None
    for k in _known_url_keys:
        v = resp.get(k)
        if isinstance(v, str) and v.startswith(("http://", "https://")):
            return v
        if isinstance(v, dict):
            for kk in ("url", "video_url", "download_url"):
                vv = v.get(kk)
                if isinstance(vv, str) and vv.startswith(("http://", "https://")):
                    return vv
    data = resp.get("data")
    if isinstance(data, list) and data:
        first = data[0]
        if isinstance(first, dict):
            found = probe_video_url(first)
            if found:
                return found
        elif isinstance(first, str) and first.startswith(("http://", "https://")):
            return first

    def _scan(obj):
        if isinstance(obj, str):
            low = obj.lower()
            if obj.startswith(("http://", "https://")) and (
                    low.endswith(".mp4") or "video" in low or "download" in low):
                return obj
            return None
        if isinstance(obj, dict):
            for v in obj.values():
                r = _scan(v)
                if r:
                    return r
        if isinstance(obj, list):
            for v in obj:
                r = _scan(v)
                if r:
                    return r
        return None

    return _scan(resp)


def download_file(url, dest, timeout=180):
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    tmp = dest + ".part"
    req = urllib.request.Request(url, headers={"User-Agent": "content-to-video/gen_clip"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(tmp, "wb") as f:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                f.write(chunk)
        if os.path.getsize(tmp) == 0:
            raise RuntimeError("下载到的视频是空文件")
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    return dest


def suggest_seconds(manifest_path, segment, default=5):
    """从 timing_manifest.json 取段口播时长，夹到 4–12 秒作为建议生成时长。"""
    if not manifest_path:
        return default
    try:
        with open(manifest_path, encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError) as e:
        raise ValueError("读取 manifest 失败：%s" % e) from e
    for seg in m.get("segments") or []:
        if isinstance(seg, dict) and seg.get("id") == segment:
            d = seg.get("duration")
            if not (isinstance(d, (int, float)) and d > 0):
                sents = [x for x in (seg.get("sentences") or []) if isinstance(x, dict)]
                starts = [x["start_time"] for x in sents if isinstance(x.get("start_time"), (int, float))]
                ends = [x["start_time"] + (x.get("duration") or 0)
                        for x in sents if isinstance(x.get("start_time"), (int, float))]
                if starts and ends:
                    d = max(ends) - min(starts)
            if isinstance(d, (int, float)) and d > 0:
                return max(_min_seconds, min(_max_seconds, int(round(d))))
            break
    return default


def _guard_dest(dest_abs):
    ap = os.path.realpath(dest_abs)
    if is_inside(ap, _skill_root):
        raise ValueError("视频产物不能写进技能源码目录：%s（请指向项目目录）" % ap)
    parent = os.path.dirname(ap)
    if parent:
        os.makedirs(parent, exist_ok=True)
    return ap


def _resolve_dest(images_path, segment, out_arg):
    """算出成品 mp4 落盘绝对路径与写进 images.json 的项目相对 src。"""
    if images_path and not segment:
        raise ValueError("给了 --images 就必须给 --segment（或用 --plan 批量指定 segment）")
    if not out_arg and not (images_path and segment):
        raise ValueError("请给 --out <视频路径>，或给 --images <images.json> --segment <段id>")
    project_root = os.path.dirname(os.path.abspath(images_path)) if images_path else None
    if out_arg:
        dest_abs = _guard_dest(os.path.abspath(out_arg))
        if classify_media_path(dest_abs) != "video":
            raise ValueError("--out 扩展名必须是视频格式（.mp4/.webm 等）：%s" % out_arg)
        if project_root:
            rel = os.path.relpath(dest_abs, os.path.realpath(project_root)).replace(os.sep, "/")
            if rel.startswith("../") or rel == "..":
                raise ValueError("同时指定 --images 时，--out 必须位于 images.json 所在项目目录内：%s" % rel)
        else:
            rel = None
    else:
        rel = "images/%s-clip.mp4" % segment
        dest_abs = _guard_dest(os.path.join(project_root, rel))
    return dest_abs, rel


def _ratio_for(aspect, explicit_ratio, mode_hint, source_path=None, segment=None):
    if explicit_ratio:
        return explicit_ratio
    if mode_hint == "keyframe":
        return None
    # 普通图槽目标框是 4:3 横版（如竖屏项目 980×735），默认给 4:3 避免 cover 大裁切；
    # 整页满幅 canvas 段才是竖屏 3:4 / 横屏 16:9（给 --source 时可自动识别该段 layout）。
    layout = None
    if source_path and segment:
        try:
            with open(source_path, encoding="utf-8") as f:
                src = json.load(f)
            for seg in src.get("segments") or []:
                if isinstance(seg, dict) and seg.get("id") == segment:
                    layout = seg.get("layout")
                    break
        except (OSError, ValueError):
            layout = None
    if layout == "canvas":
        return "3:4" if aspect != "landscape" else "16:9"
    return "4:3"


def _generate_video(item, aspect, args, api_key, base_url, query_url):
    """生成（或复用）一条视频到目标 mp4，返回 (dest_abs, rel_src, info)。"""
    segment = item.get("segment")
    if segment is not None and not is_valid_sid(segment):
        raise ValueError("segment id 不合法：%r" % segment)
    images_path = args.images_json
    if images_path and not segment:
        raise ValueError("挂载 images.json 必须提供合法的 segment id")
    dest_abs, rel = _resolve_dest(images_path, segment, item.get("out") or args.out)
    info = {"src": rel, "out": dest_abs, "video_id": None, "reused": False}

    if os.path.isfile(dest_abs) and os.path.getsize(dest_abs) > 0 and not args.regenerate:
        info["reused"] = True
        print("[reuse] %s 已存在（%d 字节），直接复用，不重新生成"
              % (dest_abs, os.path.getsize(dest_abs)))
        return dest_abs, rel, info

    prompt = item.get("prompt")
    has_kf = bool(item.get("first_frame") or item.get("last_frame"))
    ratio = _ratio_for(aspect, item.get("aspect_ratio") or args.aspect_ratio, "keyframe" if has_kf else "text", args.source, segment)
    sec = item.get("seconds") or args.seconds
    if sec is None:
        sec = suggest_seconds(args.manifest, segment)
    payload = build_payload(
        prompt, seconds=sec, aspect_ratio=ratio, seed=item.get("seed", args.seed),
        images=item.get("images"), audios=item.get("audios"),
        first_frame=item.get("first_frame"), last_frame=item.get("last_frame"),
        allow_text=args.allow_text)
    info["mode"] = payload["mode"]
    info["seconds"] = payload["seconds"]

    sleep_fn = time.sleep
    resume_id = getattr(args, "resume_id", None)
    if resume_id and args.plan:
        raise ValueError("--resume-id 只用于单条模式（批量请直接重跑，已生成的文件会自动复用）")
    video_id = resume_id
    if not video_id:
        create_url = base_url.rstrip("/") + "/videos"
        resp = http_json("POST", create_url, api_key, payload=payload,
                         retries=args.create_retries, sleep_fn=sleep_fn)
        for k in ("video_id", "id", "task_id"):
            if isinstance(resp.get(k), str) and resp[k]:
                video_id = resp[k]
                break
        if not video_id:
            raise RuntimeError("创建任务响应里没有 video_id：%s" % json.dumps(resp)[:300])
        print("[create] segment=%s video_id=%s mode=%s seconds=%s 画幅=%s"
              % (segment, video_id, payload["mode"], payload["seconds"],
                 payload.get("aspect_ratio", "跟随首帧")), flush=True)
    else:
        print("[resume-id] 续查任务 video_id=%s（不重新创建）" % video_id, flush=True)
    info["video_id"] = video_id

    deadline = time.monotonic() + args.max_wait
    q_url = query_url.rstrip("/") + "?" + urllib.parse.urlencode(
        {"video_id": video_id, "model_name": _model_name})
    video_url = None
    last_status = None
    while True:
        resp = http_json("GET", q_url, api_key, sleep_fn=sleep_fn)
        merged_resp = resp
        if isinstance(resp, dict) and isinstance(resp.get("data"), dict) \
                and resp["data"].get("status"):
            merged_resp = dict(resp["data"])
        status = str((merged_resp or {}).get("status", "")).lower()
        if status != last_status:
            print("[poll] %s 状态 %s" % (video_id, status or "未知"), flush=True)
            last_status = status
        if status == "completed":
            video_url = probe_video_url(merged_resp) or probe_video_url(resp)
            if not video_url:
                raise RuntimeError("任务已完成但响应里找不到视频下载 URL（video_id=%s）" % video_id)
            break
        if status in ("failed", "error", "cancelled"):
            raise RuntimeError("任务失败（status=%s，video_id=%s）：%s"
                               % (status, video_id, json.dumps(resp, ensure_ascii=False)[:300]))
        if time.monotonic() >= deadline:
            raise RuntimeError("等待超过 %d 秒仍未完成（当前 %s，video_id=%s）。"
                               "任务仍在服务端跑，可稍后加 --resume-id %s 续查"
                               % (args.max_wait, status or "未知", video_id, video_id))
        sleep_fn(args.poll_interval)

    download_file(video_url, dest_abs)
    info["source_url"] = video_url
    print("[download] 已保存 %s" % dest_abs, flush=True)
    return dest_abs, rel, info


def _attach_entry(images_path, segment, rel, item, args, info):
    opts = {"muted": bool(item.get("muted", not args.unmuted)),
            "provider": _model_name}
    if item.get("volume", args.volume) is not None:
        opts["volume"] = item.get("volume", args.volume)
    for k in ("media_start", "fade_in", "fade_out"):
        v = item.get(k, getattr(args, k))
        if v is not None:
            opts[k] = v
    if item.get("no_loop", args.no_loop):
        opts["loop"] = False
    else:
        opts["loop"] = True
    if args.no_duck and not opts["muted"]:
        opts["duck"] = False
    if info.get("source_url"):
        opts["source_url"] = info["source_url"]
    entry = build_video_entry(rel, **opts)
    attach(images_path, segment, entry, force=args.force)
    return entry


def _load_plan(plan_path):
    try:
        with open(plan_path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise ValueError("读取 plan 文件失败：%s" % e) from e
    clips = data.get("clips") if isinstance(data, dict) else data
    if not isinstance(clips, list) or not clips:
        raise ValueError("plan 必须是非空列表，或含非空 clips 列表的对象")
    out = []
    for idx, item in enumerate(clips):
        if not isinstance(item, dict):
            raise ValueError("plan 第 %d 项必须是对象" % (idx + 1))
        unknown = sorted(set(item) - _plan_keys)
        if unknown:
            raise ValueError("plan 第 %d 项含不认识的键 %s（只认 %s）"
                             % (idx + 1, unknown, sorted(_plan_keys)))
        out.append(item)
    return out


def _parser():
    p = argparse.ArgumentParser(
        description="用 Agnes Video 生成情景演绎/B-roll 短片，并可选挂进 images.json（默认静音循环）")
    src = p.add_argument_group("输入与落盘")
    src.add_argument("--prompt", help="画面描述：主体 + 动作 + 场景 + 运镜 + 氛围（单条模式必填）")
    src.add_argument("--plan", help="批量任务 JSON（列表或含 clips 列表），严格串行逐条生成")
    src.add_argument("--images", dest="images_json", help="目标项目 images.json 路径（给了它就把视频挂进对应段）")
    src.add_argument("--segment", help="目标段落 id（挂 images.json 时必填）")
    src.add_argument("--out", help="视频文件落盘路径（不给则默认 <项目>/images/<segment>-clip.mp4）")
    src.add_argument("--manifest", help="可选 timing_manifest.json：未指定 --seconds 时按段口播时长建议 4–12s")

    gen = p.add_argument_group("生成参数（agnes-video-2.5-flash，720P）")
    gen.add_argument("--seconds", type=int, default=None, help="生成时长 4–12 秒（默认 5；给 --manifest 则按段长取整）")
    gen.add_argument("--aspect", choices=("portrait", "landscape"), default="portrait",
                     help="项目画幅（配合 --source 判断 canvas 满幅）：普通图槽默认 4:3，满幅 canvas 竖屏 3:4 / 横屏 16:9")
    gen.add_argument("--source", help="可选 segments_source.json：读取段 layout，满幅 canvas 自动用竖屏 3:4 / 横屏 16:9")
    gen.add_argument("--aspect-ratio", choices=_valid_ratios, default=None,
                     help="直接指定视频宽高比（覆盖 --aspect 推导值；keyframe 未指定时跟随首帧）")
    gen.add_argument("--seed", type=int, default=None, help="随机种子（便于受控复现）")
    gen.add_argument("--first-frame", help="首帧图片公开 URL（进入 keyframe 模式）")
    gen.add_argument("--last-frame", help="尾帧图片公开 URL（进入 keyframe 模式）")
    gen.add_argument("--image", action="append", dest="ref_images", help="参考图公开 URL，可重复（≤5，进入 reference 模式）")
    gen.add_argument("--audio", action="append", dest="ref_audios", help="参考音频公开 URL，可重复（≤3，进入 reference 模式）")
    gen.add_argument("--allow-text", action="store_true", help="不自动追加「画面无文字/水印」约束（默认追加防乱码字）")
    gen.add_argument("--resume-id", help="续查已创建但未下载的 video_id（跳过创建直接轮询下载）")
    gen.add_argument("--regenerate", action="store_true", help="目标 mp4 已存在时也强制重新生成（默认复用已有文件）")

    media = p.add_argument_group("挂载与执行")
    media.add_argument("--unmuted", action="store_true", help="保留视频原声（默认静音；渲染端自动做口播让路）")
    media.add_argument("--volume", type=float, help="视频原声增益倍数（不跟旁白抢音量时建议 0.3–0.6）")
    media.add_argument("--no-duck", action="store_true", help="开原声时不加人声频段让路 EQ")
    media.add_argument("--no-loop", action="store_true", help="视频短于段落时不循环（默认循环贴合段窗口）")
    media.add_argument("--media-start", type=float, help="从视频第几秒起播")
    media.add_argument("--fade-in", type=float, help="原声音频淡入秒数")
    media.add_argument("--fade-out", type=float, help="原声音频淡出秒数")
    media.add_argument("--force", action="store_true", help="允许覆盖 images.json 中该段已有条目")
    media.add_argument("--dry-run", action="store_true", help="只打印将发送的 payload 与挂载计划，不发请求、不写盘")
    media.add_argument("--max-wait", type=int, default=600, help="单条最长等待秒数（默认 600）")
    media.add_argument("--create-retries", type=int, default=5,
                       help="创建任务遇 429/队列满 503 的重试次数（默认 5 约等 3.5 分钟；批量可调到 20+）")
    media.add_argument("--poll-interval", type=float, default=5.0, help="轮询间隔秒数（默认 5，免费档建议 ≥5）")
    media.add_argument("--json", action="store_true", help="结果以 JSON 打印（含 video_id / src / reused）")
    return p


def main(argv=None):
    args = _parser().parse_args(argv)
    if args.poll_interval < 1.0:
        _err("--poll-interval 最小 1.0 秒（免费档过密轮询会 429）")
        return 2
    if args.dry_run and not args.prompt and not args.plan:
        _err("--dry-run 也需要 --prompt 或 --plan 才能预览 payload")
        return 2

    try:
        if args.plan:
            items = _load_plan(args.plan)
            if args.images_json and args.out:
                raise ValueError("批量 --plan 模式下不能同时给顶层 --out（请在各 plan 项里写 out）")
        else:
            if not args.prompt and not args.resume_id:
                raise ValueError("单条模式必须给 --prompt（或用 --resume-id 续查已建任务）")
            seg = args.segment
            if args.images_json and not seg:
                raise ValueError("给了 --images 就必须给 --segment")
            item = {"prompt": args.prompt or "（续查已有任务）", "segment": seg,
                    "out": args.out, "seconds": args.seconds,
                    "aspect_ratio": args.aspect_ratio, "seed": args.seed,
                    "images": args.ref_images, "audios": args.ref_audios,
                    "first_frame": args.first_frame, "last_frame": args.last_frame}
            items = [item]

        # 在发任何网络请求之前，先整批预检参数与路径合法性（不半途撞 400/越界）
        for it in items:
            if args.images_json and not it.get("segment"):
                raise ValueError("每个 plan 项都必须给 segment（用于写入 images.json）")
            _resolve_dest(args.images_json, it.get("segment"), it.get("out"))
            has_kf = bool(it.get("first_frame") or it.get("last_frame"))
            build_payload(
                it.get("prompt"), seconds=it.get("seconds") or args.seconds or 5,
                aspect_ratio=_ratio_for(args.aspect, it.get("aspect_ratio") or args.aspect_ratio,
                                        "keyframe" if has_kf else "text", args.source, it.get("segment")),
                seed=it.get("seed", args.seed), images=it.get("images"), audios=it.get("audios"),
                first_frame=it.get("first_frame"), last_frame=it.get("last_frame"),
                allow_text=args.allow_text)
        if args.dry_run:
            preview = []
            for it in items:
                has_kf = bool(it.get("first_frame") or it.get("last_frame"))
                p = build_payload(
                    it.get("prompt"), seconds=it.get("seconds") or args.seconds or 5,
                    aspect_ratio=_ratio_for(args.aspect, it.get("aspect_ratio") or args.aspect_ratio,
                                            "keyframe" if has_kf else "text", args.source, it.get("segment")),
                    seed=it.get("seed", args.seed), images=it.get("images"), audios=it.get("audios"),
                    first_frame=it.get("first_frame"), last_frame=it.get("last_frame"),
                    allow_text=args.allow_text)
                dest, rel = _resolve_dest(args.images_json, it.get("segment"), it.get("out"))
                preview.append({"segment": it.get("segment"), "out": dest, "src": rel, "payload": p})
            print(json.dumps(preview if args.plan else preview[0], ensure_ascii=False, indent=2))
            return 0
    except ValueError as e:
        _err(str(e))
        return 2

    api_key = os.environ.get("AGNES_API_KEY", "").strip()
    if not api_key:
        _err("未设置 AGNES_API_KEY。请先 export AGNES_API_KEY=\"你的API密钥\"（或用已配置 key 的 agnes-video 环境）")
        return 2
    base_url = os.environ.get("AGNES_BASE_URL", _default_base_url).strip() or _default_base_url
    query_url = os.environ.get("AGNES_QUERY_URL", "").strip() or query_url_from_base(base_url)

    results = []
    done_count = 0
    for it in items:
        dest_path, _ = _resolve_dest(args.images_json, it.get("segment"), it.get("out"))
        try:
            _dest, _rel, info = _generate_video(it, args.aspect, args, api_key, base_url, query_url)
            if args.images_json:
                _attach_entry(args.images_json, it["segment"], _rel, it, args, info)
                info["attached"] = True
            else:
                info["attached"] = False
            results.append(info)
            done_count += 1
            print("[ok] segment=%s src=%s video_id=%s" % (it.get("segment"), _rel, info["video_id"]), flush=True)
        except ValueError as e:
            _err("segment %s：%s" % (it.get("segment"), e))
            if os.path.isfile(dest_path):
                _err("视频文件已保留在 %s；若是 images.json 已有条目，加 --force 重跑即可（已生成视频会自动复用）" % dest_path)
            return 2 if done_count == 0 and len(items) == 1 else 3
        except Exception as e:  # 网络/超时/下载/任务失败：如实报错并保留已完成产物
            _err("segment %s 生成失败：%s" % (it.get("segment"), e))
            _err("已完成 %d/%d 段。修复后直接重跑同一命令即可续跑（已下载 mp4 默认复用）。"
                 % (done_count, len(items)))
            return 3

    if args.json:
        print(json.dumps(results if args.plan else results[0], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
