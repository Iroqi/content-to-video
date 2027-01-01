"""Hyperframes 渲染后端：命令解析、进程管理、成片完整性。

本模块的全部职责：
  - 用 npx 启动钉固的 hyperframes CLI，并把命令解析成当前平台
    能直接执行的形态（含 Windows .cmd/.bat shim 的注入安全处理）；
  - 启动渲染、轮询成片、在成片稳定后不再死等 Node/Chrome 退出、
    失败/中断/超时时收掉整棵进程树并丢弃半截 mp4；
  - 提前杀掉渲染进程换来的"完成"要过 ffmpeg 全解码探测。

只依赖标准库与 `_script_utils` / `_audio`（后者仅在探测成片时懒加载）。
不认识稿件、manifest、制作报告——想换渲染后端，替换本模块即可。

对外接口（run.py 实际消费）：hyperframes_command / build_render_command /
render_wait / probe_video_duration / snapshot_frames。hyperframes_spec / resolve_command / fmt_cmd 是模块内部的命令解析
链（Windows shim 处理与日志），由 tests/test_render_backend.py 直接覆盖，不对外。
进程树清理（_try_kill_process_tree）只在本模块的失败/超时/中断路径里用，不对外。
成片容器固定 mp4（由 -o 后缀决定），透明底/mov/webm 已从本技能移除。
"""
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from typing import List, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _script_utils import remove_if_exists  # noqa: E402


DEFAULT_HYPERFRAMES_SPEC = "hyperframes@0.8.185"


def hyperframes_spec() -> str:
    return (os.environ.get("CTV_HYPERFRAMES_PACKAGE", "").strip()
            or DEFAULT_HYPERFRAMES_SPEC)


def _spec_version(spec: str) -> str:
    """从 spec 里取出钉固的版本号；不是 `<名>@<版本>` 形态时返回 None。

    只认最后一个 `@` 之后的部分：`@scope/pkg@1.2.3` 的版本在第二个 @ 之后。
    """
    name, sep, version = spec.rpartition("@")
    if not sep or not name or not version:
        return None
    return version


def _local_hyperframes_command() -> Optional[List[str]]:
    """PATH 上已装的 hyperframes，**版本与钉固 spec 完全一致**时返回直调命令。

    实测（5 核无 GPU）：`npx --yes hyperframes@0.8.185` 每次固定 1.5s，直接调
    已装二进制 0.03s。一次出片要调 3 次（check → render → snapshot），白烧 4.5s。

    **版本必须逐字符相等**，不一致就返回 None 让调用方回落 npx：这条链上所有
    版本相关门禁（GATE_NOISE_CODES 的登记码、setts bsf 的 ffmpeg 闸、browser
    各阶段的语义）都只对 DEFAULT_HYPERFRAMES_SPEC 验证过。拿本机一个"差不多"
    的版本去跑，等于把这些门禁的前提悄悄换掉——而它们正是用来拦"CLI 升级后
    新增检查被默认吞掉"的。

    量不到版本也返回 None（按"查不到"处理，与 node/ffmpeg 两道闸同一条原则）：
    没量到就当它可用，等于拿未知当已知。
    """
    want = _spec_version(hyperframes_spec())
    if not want:
        return None
    exe = shutil.which("hyperframes")
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "--version"], capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    got = ((r.stdout or b"") + (r.stderr or b"")).decode("utf-8", "replace").strip()
    # CLI 的 `--version` 只打一行版本号；多行输出（npm notice、警告）一律不认，
    # 宁可回落 npx——这里省的是 1.5 秒，认错版本的代价是整条门禁链失真。
    if got != want:
        return None
    return [exe]


def hyperframes_command() -> list[str]:
    """渲染 CLI 的基命令：命令形态与项目无关（项目路径是子命令的参数）。

    优先用 PATH 上版本**完全等于**钉固 spec 的 hyperframes（直调，省掉 npx 每次
    1.5s 的解析开销）；没有、版本不一致或量不到版本时，回落到 `npx -y <钉固 spec>`
    ——那条路永远正确，只是慢一点。

    不接 project：接了而不用，等于对外宣称"这条命令随项目变化"，那是假的。
    """
    local = _local_hyperframes_command()
    if local is not None:
        return local
    npx = shutil.which("npx")
    return [npx or "npx", "--yes", hyperframes_spec()]


# Hyperframes CLI 的 package.json 写着 `"engines": {"node": ">=22"}`。低于它的
# Node 不会在 run.py 这一侧报"版本不够"——它只看到 npx/CLI 以各种形态失败：
# npm 的 Unsupported engine、CLI 的语法错误、或者卡在 Chrome 启动上。版本是
# **渲染前就已知的前提**，不是渲染失败的产物，所以开跑前问一次。
MIN_NODE_MAJOR = 22


def node_major_version():
    """本机 `node` 的主版本号；没装 node、或输出读不懂时返回 None。

    返回 None 一律按"查不到"处理（调用方只 warn）：PATH 上没有 node 时后面
    的 Popen 本来就会报"请确认 Node.js 已安装"，这里再拦一次只是把同一件事
    说两遍，还会把"node 不在 PATH 但有别的 node"这类环境误杀。
    """
    exe = shutil.which("node")
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "--version"], capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    out = ((r.stdout or b"") + (r.stderr or b"")).decode("utf-8", "replace")
    # node 恒以 `v22.13.0` 起头；nvm/自定义构建偶有前缀噪声，所以只搜第一个
    # 三段式版本号，不要求它顶行。
    m = re.search(r"v?(\d+)\.\d+\.\d+", out)
    if not m:
        return None
    try:
        return int(m.group(1))
    except ValueError:
        return None


def node_version_gate():
    """渲染前的 Node 版本闸，返回 (判定, 说给人听的话)。

    判定为 "ok"（够，或查不到且无需多说）/ "warn"（查不到，交给旧路径报错）/
    "block"（明确不够，必须拦下）。只有"明确不够"才阻断：拿版本当门禁的前提
    是量到了版本，没量到就当门禁等于拿未知当已知。
    """
    major = node_major_version()
    if major is None:
        return ("warn",
                f"查不到 Node 版本（`node --version` 不可用）：Hyperframes 要求 Node "
                f"≥ {MIN_NODE_MAJOR}，版本不够会在 CLI 侧以难懂的形态失败。")
    if major < MIN_NODE_MAJOR:
        return ("block",
                f"本机 Node 是 v{major}，Hyperframes CLI 要求 Node ≥ {MIN_NODE_MAJOR}"
                f"（它的 package.json 里 engines 写死这一条）。旧版 Node 上渲染通常"
                f"不在这一步失败，而是表现为 npx 报 Unsupported engine、CLI 报语法"
                f"错误、或卡在 Chrome 启动上——先看 `hyperframes doctor` 确认依赖，"
                f"再决定升 Node 还是钉一个兼容的 CLI 版本"
                f"（CTV_HYPERFRAMES_PACKAGE=hyperframes@<版本>）。")
    return ("ok", "")


# Hyperframes 0.8.185 的音频封装用 setts bitstream filter 的 `duration` 选项
# （`-bsf:a setts=duration=…`）给 AAC 段补齐时长，该选项 FFmpeg 5.0 才进主分支
# （4.x 只有 ts/pts/dts）。版本不够时渲染不在这里直接报"版本低"——它只会在音频
# 混流阶段丢一句 `Option 'duration' not found`（exit 1），与 Node 版本不够是同一
# 类"渲染前已知的前提，别等渲染失败才猜"。技能自己的 `_audio.get_ffmpeg()` 供
# TTS 侧用（4.x 足够），这条闸只管渲染侧 CLI 实际会用的那个二进制。
MIN_FFMPEG_RENDER_MAJOR = 5


def _render_ffmpeg_path():
    """hyperframes 渲染实际会用的 ffmpeg 路径（与 CLI 的解析口径一致）。

    先认 HYPERFRAMES_FFMPEG_PATH（CLI 文档里的覆盖开关），其次 PATH 上的
    ffmpeg（CLI findFfBinary 的默认行为）。不认 `_audio.get_ffmpeg()` 的
    imageio-ffmpeg 兜底——那是技能自己 TTS 侧的解析，渲染侧 CLI 看不到。
    """
    explicit = os.environ.get("HYPERFRAMES_FFMPEG_PATH", "").strip()
    if explicit:
        return explicit
    return shutil.which("ffmpeg")


def ffmpeg_setts_bsf_ok(ffmpeg_path):
    """探测该 ffmpeg 的 setts bsf 是否带 `duration` 选项（渲染音频封装必需）。

    `ffmpeg -h bsf=setts` 的输出里有没有 `duration`：4.x 只有 ts/pts/dts，
    5.0+ 才有 duration。判读口径与 node 闸一致——**量不到不是"确认不支持"**：
    命令本身失败（非零退出，如没有 setts 这个 bsf）、或输出为空，都返回 None
    （调用方按 warn 处理）；只有命令成功跑完、输出里确实没有 duration，才返回
    False（确认是 4.x 那类旧构建，可以拦）。
    """
    if not ffmpeg_path:
        return None
    try:
        r = subprocess.run([ffmpeg_path, "-hide_banner", "-h", "bsf=setts"],
                           capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    out = ((r.stdout or b"") + (r.stderr or b"")).decode("utf-8", "replace")
    if not out.strip():
        return None
    return bool(re.search(r"(?im)^\s*-duration\b", out))


def ffmpeg_render_version():
    """渲染侧 ffmpeg 的版本串（如 "4.4.2"）；读不到返回 None。"""
    ff = _render_ffmpeg_path()
    if not ff:
        return None
    try:
        r = subprocess.run([ff, "-version"], capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    out = ((r.stdout or b"") + (r.stderr or b"")).decode("utf-8", "replace")
    m = re.search(r"ffmpeg version\s+([0-9.]+)", out)
    return m.group(1) if m else None


def ffmpeg_render_gate():
    """渲染前的 ffmpeg 版本闸，返回 (判定, 说给人听的话)。

    判定 "ok"（setts bsf 带 duration）/ "warn"（查不到：交给既有路径报
    "请确认 ffmpeg 已安装"）/ "block"（明确不够：setts bsf 缺 duration，
    渲染必在音频封装阶段失败）。与 node 闸同一原则：只有**量到了**才配当门禁。
    """
    ff = _render_ffmpeg_path()
    if not ff:
        return ("warn",
                f"查不到 ffmpeg（PATH 与 HYPERFRAMES_FFMPEG_PATH 都没有）：Hyperframes "
                f"{DEFAULT_HYPERFRAMES_SPEC} 渲染需要 ffmpeg ≥ {MIN_FFMPEG_RENDER_MAJOR}，"
                f"缺失会在 CLI 侧以难懂的形态失败。")
    ok = ffmpeg_setts_bsf_ok(ff)
    if ok is None:
        return ("warn",
                f"探测不到 ffmpeg（{ff}）的 setts bsf 能力：Hyperframes "
                f"{DEFAULT_HYPERFRAMES_SPEC} 渲染需要 ffmpeg ≥ {MIN_FFMPEG_RENDER_MAJOR}"
                f"（音频封装用 setts 的 duration 选项），版本不够会在音频混流阶段失败。")
    if not ok:
        ver = ffmpeg_render_version()
        detail = (f"本机 ffmpeg 是 v{ver}（{ff}）" if ver is not None
                  else f"本机 ffmpeg（{ff}）")
        return ("block",
                f"{detail}，其 setts bsf 没有 `duration` 选项（FFmpeg 4.x 只有 "
                f"ts/pts/dts）——Hyperframes {DEFAULT_HYPERFRAMES_SPEC} 的音频封装用它给 "
                f"AAC 段补齐时长，版本不够渲染会在音频混流阶段报 `Option 'duration' "
                f"not found`。装 ffmpeg ≥ {MIN_FFMPEG_RENDER_MAJOR}"
                f"（或设 HYPERFRAMES_FFMPEG_PATH 指向新版二进制）。")
    return ("ok", "")


def _resolve_npx_shim(shim_path):
    shim_dir = os.path.dirname(os.path.abspath(shim_path))
    node_exe = os.path.join(shim_dir, "node.exe")
    npx_cli = os.path.join(shim_dir, "node_modules", "npm", "bin", "npx-cli.js")
    if os.path.isfile(node_exe) and os.path.isfile(npx_cli):
        return [node_exe, npx_cli]
    return None


def _cmdline_for_batch(exe, args):
    """给 .cmd/.bat 手工拼一条 cmd.exe /c 命令行（字符串形式）。

    **不能返回列表**：cmd 会把整条命令行再解析一遍，而 list2cmdline 只给含空格的
    参数加引号——像 `x&y` 这种不含空格却含 cmd 元字符的路径会被拆成第二条命令。
    所以每个参数都包引号、再整体包一层外层引号（cmd /c 剥首尾引号的既定规则），
    Popen 收到字符串时按原样写命令行、不再二次转义。

    残留面：引号内的 `%%` 仍会展开（只影响路径恰好含环境变量名），不构成命令
    拆分注入；含双引号的参数不支持（NTFS 本就禁止文件名含 `"`，本函数只传路径）。
    """
    def q(a):
        return '"' + str(a).replace('"', '""') + '"'
    body = " ".join([q(exe)] + [q(a) for a in args])
    comspec = os.environ.get("COMSPEC", "cmd.exe")
    return f'{comspec} /c "{body}"'


def fmt_cmd(resolved):
    """打印用：resolve_command 的返回值现在可能是列表或命令行字符串。"""
    return resolved if isinstance(resolved, str) else " ".join(resolved)


def resolve_command(cmd):
    if not cmd:
        return cmd
    if isinstance(cmd, str):
        return cmd  # 已解析成命令行字符串（_cmdline_for_batch），幂等直返
    exe = shutil.which(cmd[0])
    if not exe:
        return cmd
    if os.name == "nt" and not exe.lower().endswith((".exe", ".cmd", ".bat")):
        for ext in (".exe", ".cmd", ".bat"):
            alt = shutil.which(cmd[0] + ext)
            if alt:
                exe = alt
                break
    if os.name == "nt" and exe.lower().endswith((".cmd", ".bat")):
        if exe.lower().endswith(".cmd"):
            direct = _resolve_npx_shim(exe)
            if direct is not None:
                return direct + cmd[1:]
        return _cmdline_for_batch(exe, cmd[1:])
    return [exe] + cmd[1:]


def build_render_command(output: str, quality: str, fps: int, workers: int,
                         command: List[str],
                         low_memory: Optional[bool] = None,
                         allow_best_effort: bool = False,
                         resume_segments: bool = False) -> List[str]:
    """拼一条 `hyperframes render`。恒出 mp4，不传 `--format`。

    两个旗标有默认值，别去掉：

    - **默认 `--no-best-effort`**：CLI 的 `--best-effort` 默认**开**，语义是"媒体
      缺失也出片、只给一条 warning"。它拦不住"文件在但 Chrome 侧没就绪"，而那正是
      无声成片的来源。`allow_best_effort`（run.py 的 `--allow-best-effort`）是显式
      逃生口，开了之后调用方必须把"可能无声/缺帧"记进报告。
    - **`low_memory` 三态**：`None` = 不提旗标，交给 CLI 按总内存自判；`True`/`False`
      显式传。低内存档会把 worker 钉成 1，与 `--workers N>1` 冲突时由 CLI 吃掉 N，
      拼命令这里不替它改（冲突由 run.py 在渲染前出声）。

    `resume_segments` 默认**关**，且必须与 `HF_SEGMENTED_CAPTURE` 一起由调用方
    通过 `prepare_segment_reuse` 准备（见那里的实测缺陷说明）。CLI 的 `--resume`
    只在分段模式下有意义，单开它不报错也不生效。
    """
    base = list(command)
    cmd = base + ["render"]
    cmd += ["-o", output]
    cmd += ["--quality", quality,
            "--fps", str(fps), "--workers", str(workers)]
    cmd += ["--best-effort" if allow_best_effort else "--no-best-effort"]
    if low_memory is not None:
        cmd += ["--low-memory-mode" if low_memory else "--no-low-memory-mode"]
    if resume_segments:
        cmd += ["--resume", "--keep-segments"]
    # 参数拼齐后再解析：.cmd 兜底路径返回的是整条命令行字符串，先 resolve
    # 再加参数会把参数丢在字符串外面（等于丢进 cmd 的重解析）。
    return resolve_command(cmd)


# ── 分段复用：CLI 的指纹不看素材，开着就会出错误成片 ─────────────────────
# 实测（`HF_SEGMENTED_CAPTURE=true` + `--resume`，7 段 / 5192 帧 / 22 段）：
#
#   内容未变，重跑                155.9s → 4.4s（35 倍），成片逐字节相同
#   改 1 句文案，重跑             159.8s，22 段全部重抓（零收益）
#   **素材字节变了、HTML 未变**   4.9s，**成片里印的还是旧图**
#
# 最后一行是实测出来的真缺陷：把 images/seg-a.png 整张换成纯红、HTML 一字不改，
# 带 --resume 重渲 4.9s 出片，取第 5 秒那帧比对——
#
#   换图前            均值 RGB [36.0, 43.2, 60.0]   红色占比  1.3%
#   换图后复用        均值 RGB [36.0, 43.2, 60.0]   红色占比  1.3%  ← 与旧片相同
#   换图后清段重抓    均值 RGB [125.4, 12.5, 15.2]  红色占比 45.8%  ← 新图才生效
#
# 观众看到的是一张已经被替换掉的旧图，而所有门禁全绿。根因在 CLI 里：
#
#   compositionHash = computeCompositionObservabilityHash(compiled.html)
#
# 指纹只覆盖编译后 HTML，不覆盖 images/ audio/ vendor/ 的字节。于是改 HTML 会
# 全量重抓（正确但零收益），改素材却会静默复用旧分段。
#
# 本仓库改不了 CLI 的指纹算法，但可以**在启用复用前自己算一遍覆盖素材的指纹**：
# 指纹变了就主动清掉 renders/.hf-segments/，让 CLI 老实重抓。指纹没变才放行复用。
SEGMENT_DIR_REL = os.path.join("renders", ".hf-segments")
SEGMENT_FINGERPRINT_FILENAME = "assets.sha256"


def segment_fingerprint(project, command=None):
    """渲染输入的完整指纹：整棵项目目录字节 + 命令行 + 渲染参数相关环境变量。

    与 `check_cache_key` 的区别：那里排除 `.hyperframes/`，这里**不排除**——
    渲染与 check 共用同一份项目状态，CLI 侧状态变化也该让分段失效（宁可多渲
    一次，不拿一份来源不明的分段当交付物）。额外纳入影响分段计划的 `HF_*` /
    `PRODUCER_*` / `HYPERFRAMES_*` 环境变量。

    排除两样**由渲染自己写出**的东西，否则指纹写完即失效（实测踩过）：

    - `renders/`：分段 mp4 就在里面，它是输出不是输入；
    - 指纹文件自己（`SEGMENT_FINGERPRINT_FILENAME`）：它由 `commit_*` 写入，
      算进指纹会让"写完指纹 → 下次指纹必变 → 永不命中"。

    读不到项目目录时返回 None：调用方按"没法证明输入没变"处理，即不复用。
    """
    root = os.path.realpath(project) if project else ""
    if not root or not os.path.isdir(root):
        return None
    fp_path = os.path.realpath(
        os.path.join(root, SEGMENT_FINGERPRINT_FILENAME))
    digest = hashlib.sha256()
    try:
        for current, dirs, files in os.walk(root):
            # renders/ 是输出目录：分段 mp4 自己就在里面，算进指纹会自我失效。
            dirs[:] = sorted(d for d in dirs if d != "renders")
            for name in sorted(files):
                path = os.path.join(current, name)
                if os.path.realpath(path) == fp_path:
                    continue          # 指纹文件自己不是输入
                rel = os.path.relpath(path, root)
                digest.update(rel.encode("utf-8", "surrogateescape"))
                with open(path, "rb") as src:
                    while True:
                        chunk = src.read(1024 * 1024)
                        if not chunk:
                            break
                        digest.update(chunk)
    except OSError:
        return None
    digest.update(repr(list(command or hyperframes_command())).encode("utf-8"))
    for key in sorted(os.environ):
        if key.startswith(("HF_", "PRODUCER_", "HYPERFRAMES_")):
            digest.update(f"{key}={os.environ[key]}".encode("utf-8"))
    return digest.hexdigest()


def prepare_segment_reuse(project, command=None):
    """决定这次渲染能不能复用分段，返回 (可复用?, 说明)。

    可复用当且仅当：**本仓库自己算的完整指纹**与上次渲染成功时记下的相同。
    CLI 的指纹只看 HTML，本函数额外把素材与环境变量算进去——这正是补上的那层。

    指纹不同就清掉 `renders/.hf-segments/`：CLI 的 `--resume` 找不到已完成的
    分段就会全量重抓（这正是我们要的）。不清的话，旧指纹的目录留在盘上只是
    占空间（实测 22 段约 25 MB），但留着会让"到底复用了哪一份"无从查证。

    指纹文件写不进去、读不出来，一律按"不复用"处理：多渲一次 150 秒，好过
    拿一份来源不明的分段当交付物。
    """
    root = os.path.realpath(project) if project else ""
    if not root or not os.path.isdir(root):
        return False, "项目目录不可读，不复用分段"
    fp_path = os.path.join(root, SEGMENT_FINGERPRINT_FILENAME)
    seg_dir = os.path.join(root, SEGMENT_DIR_REL)
    key = segment_fingerprint(project, command=command)
    if key is None:
        return False, "算不出渲染输入指纹（文件在遍历中途变了），不复用分段"
    try:
        with open(fp_path, encoding="utf-8") as f:
            cached = f.read().strip()
    except (OSError, ValueError):
        cached = ""
    if cached and cached == key:
        return True, "渲染输入与上次逐字节相同，复用已抓好的分段"
    # 指纹不同（或没有指纹）：清掉旧分段，让 CLI 全量重抓
    try:
        shutil.rmtree(seg_dir, ignore_errors=True)
    except OSError:
        pass
    return False, "渲染输入已变化（HTML / 素材 / 环境变量任一），清掉旧分段全量重抓"


def commit_segment_fingerprint(project, command=None):
    """渲染**成功之后**记下指纹，供下一次 `prepare_segment_reuse` 比对。

    必须在成片确认可用之后才写（与 check 缓存同一条纪律）：渲染中途被掐断
    留下的半截分段绝不能被记成"这份输入抓过了"。
    """
    root = os.path.realpath(project) if project else ""
    if not root or not os.path.isdir(root):
        return
    key = segment_fingerprint(project, command=command)
    if key is None:
        return
    try:
        with open(os.path.join(root, SEGMENT_FINGERPRINT_FILENAME), "w",
                  encoding="utf-8") as f:
            f.write(key + "\n")
    except OSError:
        pass


def segment_env():
    """开启分段抓帧所需的环境变量（交给调用方合进渲染子进程的 env）。

    CLI 的 `DEFAULT_SEGMENTED_MIN_SECONDS` 是 `Infinity`——分段默认关。显式给
    `HF_SEGMENTED_CAPTURE=true` 才开；段长 240 帧是实测过的档位（5192 帧 → 22 段，
    复用命中时 4.4s 出片）。
    """
    return {"HF_SEGMENTED_CAPTURE": "true", "HF_SEGMENT_FRAMES": "240"}


# 官方门禁（v0.8.185）已登记的 finding 码：预期噪声静默放过、明确错误保留；
# 未登记 warning 仍会点名，避免 CLI 升级后新增检查被默认吞掉。
# ⚠ 升级 CLI 后这张表要跟着 `hyperframes check <项目> --json` 的实际输出复核；
# 给人看的那份复制品在 motion.md（搜 code 那一列），两边由 tests/check_docs.py 对账。
GATE_NOISE_CODES = {
    # lint：本模板结构决定必然出现，不是待修问题
    "composition_file_too_large": "HTML 体量随稿子规模走",
    "nested_structure_needs_subcomposition": "每张卡一条",
    "timeline_track_too_dense": "字幕时钟轨按帧打点",
    "negative_z_index": "各层靠负 z-index 垫底，isolation 是静态扫描看不见的",
    "gsap_callback_dom_measurement": "补间回调里读 DOM 量字宽",
    "gsap_infinite_repeat": "开屏页的常驻循环",
    "gsap_repeated_fromto_without_baseline": "同一 fromTo 先后落在不同元素上",
    "overlapping_gsap_tweens": "入场与运镜在交接处碰同一属性",
    "css_transition_used": "模板兜底 CSS 的过渡，运行时由 GSAP 接管",
    "gsap_timeline_set_initial_hide": "开场前显式藏层，避免首帧闪一下",
}
# 必须当真的码：即使只以 warning 出现也要点名（集合外的新 code 同样当真）。
# 它们**不在**下面的放行集合里——放行的只有 GATE_NOISE_CODES。
GATE_STRICT_CODES = frozenset({
    "clip_media_fit", "missing_asset", "runtime_error", "clipped_text",
    "content_overlap", "font_family_without_font_face", "non_deterministic_math",
    "external_script", "missing_composition_duration", "missing_locator",
    "low_contrast",
})
# 放行集合（= 预期噪声）。只有这里的 warning 静默；严格码与未登记码都出声。
GATE_NOISE = frozenset(GATE_NOISE_CODES)


def build_check_command(project, command=None):
    """拼一条 `hyperframes check --json`（lint + 浏览器各阶段，一个门禁）。"""
    base = list(command) if command else hyperframes_command()
    return resolve_command(base + ["check", project, "--json"])


def _cli_env(extra=None):
    """CLI 子进程环境：默认放行 npm 12 镜像 http:// tarball（EALLOWREMOTE），可叠加覆盖。"""
    env = dict(os.environ)
    env.setdefault("npm_config_allow_remote", "all")
    if extra:
        env.update(extra)
    return env


def ffmpeg_h264_ok(ffmpeg_path):
    """ffmpeg 是否编进了 libx264（Hyperframes MP4 导出必需的 H.264 编码器）。"""
    if not ffmpeg_path:
        return False
    if ffmpeg_path in _H264_CACHE:
        return _H264_CACHE[ffmpeg_path]
    ok = False
    try:
        r = subprocess.run([ffmpeg_path, "-hide_banner", "-encoders"],
                           capture_output=True, timeout=20)
        out = ((r.stdout or b"") + (r.stderr or b"")).decode("utf-8", "replace")
        ok = r.returncode == 0 and "libx264" in out
    except (OSError, subprocess.SubprocessError):
        ok = False
    _H264_CACHE[ffmpeg_path] = ok
    return ok


_H264_CACHE = {}


def ensure_h264_ffmpeg():
    """确保渲染侧 ffmpeg 带 libx264；缺则自动切到 imageio-ffmpeg 自带二进制。

    返回 (ok, 说明)。自动切换写进 `os.environ["HYPERFRAMES_FFMPEG_PATH"]`，
    CLI 的 findFfBinary 与本模块 `_render_ffmpeg_path()` 都会读到它。
    """
    ff = _render_ffmpeg_path()
    if ffmpeg_h264_ok(ff):
        return True, ""
    try:
        import imageio_ffmpeg
        alt = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        alt = None
    if alt and ffmpeg_h264_ok(alt):
        os.environ["HYPERFRAMES_FFMPEG_PATH"] = alt
        return True, (f"系统 ffmpeg 缺 libx264，已自动切到 imageio-ffmpeg 编码器：{alt}")
    return False, (
        f"渲染 ffmpeg（{ff or '未找到'}）不含 libx264，无法导出 H.264 MP4。"
        "请执行 `pip install imageio-ffmpeg`（其自带含 libx264 的 ffmpeg，技能会自动"
        "识别并设置 HYPERFRAMES_FFMPEG_PATH），或安装带 libx264 的 FFmpeg 并设置 "
        "HYPERFRAMES_FFMPEG_PATH 指向它。")


def check_verdict(report, known_codes=GATE_NOISE):
    """`hyperframes check --json` 的输出 → [(严重度, code, 说明)]，只留该当真的条目。

    判读口径：
    - **阶段按结构认，不按名字认**：凡顶层带 `findings` 列表的块都判读
      （v0.8.185 是 lint/runtime/layout/motion/contrast/craft；hdr、snapshots、
      saved、_meta 不带 findings，自然排除）。按名字认会让 CLI 新增的阶段整段
      失明——那正是本模块承诺要挡的"新增检查被默认吞掉"。
    - **error 一律当真**；`ok: false` 但拿不到 error 也当真（不能报通过）。
    - warning：只有**已登记的噪声**放过。集合外的新 code 当真（CLI 加了新检查）；
      `GATE_STRICT_CODES` 里的码即使登记过也照旧点名——它们以 warning 出现时
      同样是真的（`clip_media_fit` = 音频短于 data-duration、`clipped_text` =
      文本被自己裁掉），混进放行集合就整条静默。
    - **Lint 有 error ⇒ browser 各阶段整个没跑**（CLI 的 shouldBlockRender），
      那些 0 是"没量"不是"通过"。此时显式点一条，别让人误读成全绿。
    """
    if not isinstance(report, dict) or "ok" not in report:
        return [("error", "check_output", "check --json 的输出读不懂（不是 JSON 对象）")]
    findings = []
    for body in report.values():
        if not isinstance(body, dict):
            continue
        stage = body.get("findings")
        if not isinstance(stage, list):
            continue
        for f in stage:
            if not isinstance(f, dict):
                continue
            sev = str(f.get("severity", "")).lower()
            code = f.get("code") or "?"
            msg = f.get("message") or ""
            ctx = []
            if f.get("selector"):
                ctx.append(f"selector={f['selector']}")
            if isinstance(f.get("time"), (int, float)):
                ctx.append(f"t={float(f['time']):.2f}s")
            if f.get("fixHint"):
                ctx.append(f"fixHint={f['fixHint']}")
            if ctx:
                msg = f"{msg} [{' | '.join(ctx)}]"
            if sev == "error":
                findings.append(("error", code, msg))
            elif sev == "warning":
                if code in GATE_STRICT_CODES:
                    # 已登记但必须当真：按原码点名，不加 unregistered: 前缀
                    findings.append(("warning", code, msg))
                elif code not in known_codes:
                    findings.append(("warning", "unregistered:" + code, msg))
    if not report.get("ok") and not any(s == "error" for s, _, _ in findings):
        findings.append(("error", "check_not_ok", "check 返回 ok=false，但没有可定位的 error"))
    if (report.get("lint") or {}).get("errorCount") and report.get("browserSkipped"):
        findings.append(("warning", "browser_stages_skipped",
                         "Lint 有 error，browser 五阶段整个没跑——那些 0 是"
                         "「没量」不是「通过」。先修 Lint 再判后面五阶段"))
    return findings


_EXIT_GRACE_SECONDS = 12.0
_GRACE_PER_MB = 0.15
_GRACE_CAP_SECONDS = 90.0
_POLL_INTERVAL_SECONDS = 2.0
_STABLE_SIZE_CHECKS = 2


def _first_json_object(raw):
    """stdout 里第一个能解析成 dict 的 JSON 对象；没有则 None（判读按 fail-closed）。

    不能只 `json.loads(raw[raw.find("{"):])`：CLI 的进度行可能跟在报告**后面**，
    loads 遇到尾巴整段抛异常，一份完好的报告被判成"输出读不懂"——一次假的
    check_output error 会让人去查根本不存在的渲染问题。raw_decode 在对象收尾
    处即停，尾巴不影响；进度行自己也可能含花括号，所以从每个 { 候选位逐个试。
    """
    dec = json.JSONDecoder()
    idx = raw.find("{")
    while idx >= 0:
        try:
            obj, _end = dec.raw_decode(raw, idx)
        except ValueError:
            idx = raw.find("{", idx + 1)
            continue
        if isinstance(obj, dict):
            return obj
        idx = raw.find("{", idx + 1)
    return None


def run_check(project, command=None, timeout=1800):
    """跑官方门禁 `hyperframes check --json`，返回 (该当真的 findings, 秒数)。

    进程在这里起、不散在 run.py：run.py 只做编排（架构上它不碰 subprocess），
    起 CLI 的地方全在本题。
    """
    args = build_check_command(project, command=command)
    # 量的是**间隔**，所以走 monotonic：墙钟被 NTP 校正或休眠唤醒改动时，
    # 一次十几秒的 check 会报出负数或凭空多几十分钟（与 _render_poll_loop
    # 同一条理由）。注意下面的 snapshot_frames 比的是文件 mtime，那是墙钟，
    # 那里必须用 time.time()。
    t0 = time.monotonic()
    try:
        r = subprocess.run(args, cwd=project, capture_output=True,
                           timeout=timeout, env=_cli_env())
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError(f"官方门禁跑不起来（{type(e).__name__}: {e}）")
    raw = (r.stdout or b"").decode("utf-8", "replace")
    stderr = (r.stderr or b"").decode("utf-8", "replace").strip()
    # hyperframes check 发现 layout/runtime error 时也会以 exit 1 退出，而 stdout
    # 里那份完整 JSON（ok:false + 带 selector/fixHint 的 findings）正是门禁结论本身。
    # 只要 stdout 能完整解析出带 "ok" 的报告，就按判词返回，不要把真实错误丢给 stderr
    # 里的字体下载/npm notice。只有解析不出完整报告（进程崩了/输出半截 JSON）才抛错。
    report = _first_json_object(raw)
    if isinstance(report, dict) and "ok" in report:
        return check_verdict(report), time.monotonic() - t0
    detail = stderr or raw.strip() or "（进程没有输出 stderr）"
    raise RuntimeError(
        f"官方门禁失败（exit {r.returncode}）：{detail[-2000:]}"
        + (f"\nstdout 尾部：{raw.strip()[-1500:]}" if stderr and raw.strip() else ""))


# ── 门禁判词缓存：check 比它检查的产物贵两个数量级 ──────────────────────
# 实测（7 段 / 68 句 / 400s 时间轴，5 核无 GPU）：生成 HTML 0.5s，而
# `hyperframes check` 52.3s——它要起 Chrome 跑 lint/runtime/layout/motion/
# contrast/craft 六个阶段。同一份 HTML 连跑两次是 55.4s / 52.3s，判词逐字段
# 相同（18 条 lint warning、69 条 line_unread、六阶段全 ok）。
#
# 于是迭代期每改一次稿就要先付 52 秒，去检查一份 0.5 秒就能重新生成的 HTML。
# 缓存的判据只有一条：**输入一个字节都没变，判词才复用**。
#
# 指纹必须覆盖什么，取决于 check 实际读什么：整棵项目目录的字节内容（HTML、
# images.json、images/*、audio/*、vendor/* 都在里面）+ 命令行本身（换 CLI
# 版本/换包名就是换判据）。少任何一项都是"检查没跑却报通过"——那是这个仓库
# 反复在防的那类假绿。
#
# 指纹必须**排除**什么，同样要实测而不是猜：check 自己会往项目里写
# `.hyperframes/artifacts/checks/*.json` 与 `.hyperframes/video-state.json`
# （实测两次 check 前后 find 的差异就是这两个）。把它们算进指纹，缓存永远
# 命中不了——每次 check 都改自己的状态，下一次指纹必然不同。
CHECK_CACHE_FILENAME = "check.sha256"
# check 自己写进项目的状态目录：既是它的产物，也**不是**它的输入。
_CHECK_STATE_DIRS = (".hyperframes",)


def _iter_project_inputs(root, excluded):
    """项目目录下参与 check 的输入文件，按相对路径排序产出 (rel, abs)。

    排序是必须的：指纹要稳定，同一批文件换遍历顺序就等于换指纹。
    `excluded` 是绝对路径集合（check 的缓存文件自己）——它由 check 写出，
    算进指纹会让缓存自我失效。
    """
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs
                         if os.path.realpath(os.path.join(current, d))
                         not in excluded
                         and d not in _CHECK_STATE_DIRS)
        for name in sorted(files):
            path = os.path.join(current, name)
            if os.path.realpath(path) in excluded:
                continue
            yield os.path.relpath(path, root), path


def check_cache_key(project, command=None, cache_path=None):
    """本次 check 的输入指纹：项目全部输入字节 + 命令行 + 本模块判读口径版本。

    口径与 `perceptual._frame_cache_key` 同构（整目录内容哈希 + 命令），但多
    排除一样东西：check 自己写的 `.hyperframes/`（见上方常量注释）。

    为什么还要把 `GATE_NOISE_CODES`/`GATE_STRICT_CODES` 算进去：判词是
    **CLI 报告经本模块解读**的结果，解读口径变了（登记了一条新噪声、新增一条
    严格码）而项目没变时，缓存里的旧判词就是按旧口径给的——必须重判。

    读不到项目目录时返回 None：调用方按"没法证明输入没变"处理，也就是不缓存。
    """
    root = os.path.realpath(project) if project else ""
    if not root or not os.path.isdir(root):
        return None
    excluded = set()
    if cache_path:
        excluded.add(os.path.realpath(cache_path))
    digest = hashlib.sha256()
    # 判读口径的版本：集合内容变了，指纹必须跟着变。
    digest.update(repr(sorted(GATE_NOISE_CODES)).encode("utf-8"))
    digest.update(repr(sorted(GATE_STRICT_CODES)).encode("utf-8"))
    try:
        for rel, path in _iter_project_inputs(root, excluded):
            digest.update(rel.encode("utf-8", "surrogateescape"))
            with open(path, "rb") as src:
                while True:
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    digest.update(chunk)
    except OSError:
        # 竞态：遍历中途文件被删/被换。宁可不给指纹（不缓存），也不能给一个
        # 只覆盖了半棵目录的指纹——那正是"假通过"的形状。
        return None
    digest.update(repr(list(command or hyperframes_command())).encode("utf-8"))
    return digest.hexdigest()


def _read_check_cache(cache_path):
    """读缓存的判词 → [(sev, code, msg)]；读不到/读不懂一律 None（不缓存）。"""
    try:
        with open(cache_path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    key = data.get("key")
    findings = data.get("findings")
    if not isinstance(key, str) or not isinstance(findings, list):
        return None
    out = []
    for item in findings:
        if (not isinstance(item, list) or len(item) != 3
                or not all(isinstance(x, str) for x in item)):
            return None
        out.append((item[0], item[1], item[2]))
    return key, out


def _write_check_cache(cache_path, key, findings):
    """写缓存；失败只影响"下次能不能省 52 秒"，绝不影响本次判词。"""
    try:
        os.makedirs(os.path.dirname(cache_path) or ".", exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump({"key": key,
                       "findings": [list(x) for x in findings]},
                      f, ensure_ascii=False)
    except OSError:
        pass


def run_check_cached(project, command=None, timeout=1800,
                     cache_path=None):
    """`run_check` 的缓存版：返回 (findings, 秒数, 是否命中缓存)。

    命中条件是**指纹相同**，不是"上次跑过"。指纹覆盖整棵项目目录字节 + 命令 +
    判读口径，所以"命中"等价于"输入一个字节都没变"。

    缓存只写在**跑成功之后**：失败路径（RuntimeError）什么都不留，否则一次
    渲染环境故障会被记成"这份 HTML 检查过了"。

    `cache_path` 为 None 时不缓存（保持 `run_check` 的原样语义，供不需要缓存
    的调用方与测试用）。
    """
    if not cache_path:
        findings, sec = run_check(project, command=command, timeout=timeout)
        return findings, sec, False
    key = check_cache_key(project, command=command, cache_path=cache_path)
    if key is None:
        findings, sec = run_check(project, command=command, timeout=timeout)
        return findings, sec, False
    cached = _read_check_cache(cache_path)
    if cached and cached[0] == key:
        return cached[1], 0.0, True
    findings, sec = run_check(project, command=command, timeout=timeout)
    _write_check_cache(cache_path, key, findings)
    return findings, sec, False


def _adaptive_grace(size_bytes):
    return max(_EXIT_GRACE_SECONDS, min(_GRACE_CAP_SECONDS,
                              size_bytes / (1024.0 * 1024.0) * _GRACE_PER_MB))


def _print_render_log_tail(log_path):
    if not log_path or not os.path.isfile(log_path):
        return
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return
    print(f"[run] 渲染日志末尾（完整日志: {log_path}）:", file=sys.stderr)
    for line in lines[-25:]:
        print("    " + line.rstrip(), file=sys.stderr)


def _try_kill_process_tree(proc):
    """尽力杀掉渲染进程树。失败必须出声：孤儿 Chrome/Node 在后台继续吃
    CPU/内存，下一次渲染会更快崩，而用户看不到任何线索。"""
    if os.name == "nt":
        try:
            r = subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                               capture_output=True, timeout=10)
            if r.returncode != 0:
                err = (r.stderr or b"").decode("utf-8", "replace").strip()
                print(f"[run][warn] taskkill 清理渲染进程树失败"
                      f"（exit {r.returncode}）：{err[:200]}", file=sys.stderr)
        except Exception as e:
            print(f"[run][warn] taskkill 不可用（{e}），渲染子进程可能残留",
                  file=sys.stderr)
        try:
            proc.wait(timeout=5)  # 回收，避免僵尸句柄
        except Exception:
            pass
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        proc.wait(timeout=5)
    except ProcessLookupError:
        return      # 进程已经没了（超时判定与子进程退出之间的竞态）：无可清理
    except Exception:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            proc.wait(timeout=5)
        except Exception as e:
            print(f"[run][warn] 进程组清理失败（{e}），渲染子进程可能残留",
                  file=sys.stderr)


def _discard_partial_render(out_path):
    """失败/超时路径清掉半截 out.mp4：残片大小 >0，下次有人直接取走
    out.mp4 或只看"文件存在且非空"就会把废片当交付物。"""
    remove_if_exists(out_path)


def _probe_file_size(path):
    """轮询用文件大小：不存在或被并发删改（Windows 上杀毒扫描会短暂
    锁文件，exists→getsize 之间有竞态窗口）时返回 None，绝不让
    OSError 冒进轮询循环——那会跳过 _try_kill_process_tree，留下
    孤儿 Node/Chrome 进程树。"""
    try:
        return os.path.getsize(path)
    except OSError:
        return None


def _verify_killed_render(out_path):
    """抢在渲染进程自然退出前 kill 掉进程树换来的"完成"，必须过一遍
    ffmpeg 全解码探测。MP4 的 moov 箱常在收尾才写，编码器被中途杀掉会留下
    大小可观却放不开的废片——同仓 WAV 有 wav_data_consistent、配图有 ffmpeg
    probe 自证，成片不该是例外。ffmpeg 不可用时退回旧行为（只 warn），
    与 gen_hyperframes 的媒体探测降级口径一致。"""
    try:
        from _audio import get_ffmpeg
        ff = get_ffmpeg()
        r = subprocess.run([ff, "-v", "error", "-i", out_path,
                            "-f", "null", "-"],
                           capture_output=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"[run][warn] 成片完整性无法验证（ffmpeg 不可用：{e}）",
              file=sys.stderr)
        return
    if r.returncode != 0:
        err = (r.stderr or b"").decode("utf-8", "replace").strip()
        _discard_partial_render(out_path)
        raise SystemExit(
            # 取开头而非仓内通用的末尾切片：探测只解码不处理，真正的病因
            # （半截 mp4 是 `moov atom not found`）在第一行，末尾只剩
            # "Error opening input files: ..." 这种通用包装。
            f"[run] 渲染进程被提前结束时成片不完整（容器未正常收尾）：{err[:200]}\n"
            "已丢弃废片，请重跑渲染。")


def probe_video_duration(out_path, ffmpeg_path=None):
    """成片实际时长（秒）；量不出来返回 None（调用方按"没量到"处理）。

    为什么渲染完还要再量一次：成片"能播"不等于"演完了"。抓帧超时重抓、
    worker 崩、Chrome 提前退出都可能产出一支容器完好、全解码也过得去，却
    比时间轴短一大截的片子——后几段整段不在片里，而 run.py 照打"完成"。
    这一条过去没有闸：`_verify_killed_render` 只证明容器没被写坏，证明不了
    长度。量长度复用 `_audio.measure_duration`（WAV 优先那条路对 mp4 直接
    落空，自然走到 `ffmpeg -i` 的 Duration 解析），不新写一份正则。

    ffmpeg 不可用 / 解析失败一律返回 None 而不是抛：ffmpeg 是本技能的可选
    依赖（SKILL.md「环境」），探测降级与既有口径一致——降级只 warn，不阻断。
    """
    try:
        from _audio import get_ffmpeg, measure_duration
    except Exception:  # 模块不可用时也不该让"量时长"变成新的失败点
        return None
    try:
        ff = ffmpeg_path or get_ffmpeg()
        d = measure_duration(ff, out_path)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"[run][warn] 成片时长无法测量（ffmpeg 不可用：{e}）",
              file=sys.stderr)
        return None
    except Exception as e:
        print(f"[run][warn] 成片时长测量失败（{type(e).__name__}: {e}）",
              file=sys.stderr)
        return None
    # measure_duration 以 0.0 表示"没量出来"（WAV 读不出 + ffmpeg 解析不到）
    return float(d) if d and d > 0 else None


# 低于这个峰值（dBFS）视为全静音：aac 编码数字静音实测约 -91 dB，远低于人声。
AUDIO_SILENCE_MAX_DB = -50.0


def probe_audio_integrity(out_path, ffmpeg_path=None):
    """探测成片音轨是否存在且非全静音，返回结构化结果 dict。

    返回 {"check": "ok"|"no_audio"|"silent"|"unmeasured",
          "has_audio": bool|None, "max_volume_db": float|None}。
    只有「容器确实能打开、能明确判定没音轨或全静音」才给 no_audio/silent；
    ffmpeg 不可用、文件打不开、测试替身假进程一律给 unmeasured（调用方只 warn，
    不把「没量到」误判成「没声音」）。
    """
    res = {"check": "unmeasured", "has_audio": None, "max_volume_db": None}
    try:
        from _audio import get_ffmpeg
        ff = ffmpeg_path or get_ffmpeg()
    except Exception as e:
        print(f"[run][warn] 成片音轨探测不可用（{e}）", file=sys.stderr)
        return res
    try:
        r = subprocess.run(
            [ff, "-hide_banner", "-nostats", "-i", out_path,
             "-vn", "-af", "volumedetect", "-f", "null", "-"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=120)
    except Exception as e:
        print(f"[run][warn] 成片音轨探测失败（{type(e).__name__}: {e}）",
              file=sys.stderr)
        return res
    stderr = r.stderr if isinstance(r.stderr, str) else ""
    m = re.search(r"max_volume:\s*(-?\d+(?:\.\d+)?|-inf)\s*dB", stderr)
    if m:
        db = float("-inf") if m.group(1) == "-inf" else float(m.group(1))
        non_silent = db > AUDIO_SILENCE_MAX_DB
        res["has_audio"] = True
        res["max_volume_db"] = None if db == float("-inf") else round(db, 1)
        res["check"] = "ok" if non_silent else "silent"
        return res
    # 容器能被识别（有 Duration 行）但整条输出没有任何 Audio 流 → 真·无音轨。
    if "Duration:" in stderr and "Audio:" not in stderr:
        res["has_audio"] = False
        res["check"] = "no_audio"
    return res


# 渲染等待的默认硬上限（秒）。`run.py` 拿它当"跟着成片时长走"的地板：改这个值
# 两处必须一起动，否则 run.py 的地板还停在旧数、注释里的"默认 1800s"就成了谎话。
DEFAULT_MAX_WAIT = 1800.0


def render_wait(cmd, out_path, cwd=None, max_wait=DEFAULT_MAX_WAIT, env=None):
    """启动 Hyperframes render；输出文件稳定后不再死等 Node/Chrome 退出。

    `env` 是**追加**到当前环境之上的变量（分段抓帧的 `HF_*` 开关走这里）。
    不整体替换：渲染还要用 PATH 找 ffmpeg/node、还要读 HYPERFRAMES_BROWSER_PATH。
    """
    log_path = os.path.splitext(os.path.abspath(out_path))[0] + ".render.log"
    log_dir = os.path.dirname(log_path)
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)
    if os.path.exists(out_path):
        try:
            os.remove(out_path)
        except OSError as e:
            raise SystemExit(f"[run] 无法删除旧成片 {out_path}：{e}")
    if os.path.exists(log_path):
        try:
            os.remove(log_path)
        except OSError:
            pass

    # cmd 已由 build_render_command 在参数拼齐后 resolve 过，这里不再二次解析
    print(f"\n>>> {fmt_cmd(cmd)}", flush=True)
    print(f"[run] 渲染日志: {log_path}", file=sys.stderr)
    log_fh = None
    proc = None
    try:
        log_fh = open(log_path, "wb")
    except OSError as e:
        raise SystemExit(f"[run] 无法写渲染日志 {log_path}：{e}")
    try:
        # start_new_session 仅 POSIX 可用；Windows 上会裸抛 ValueError。
        # Windows 的进程树清理交给 _try_kill_process_tree 的 taskkill /T /F。
        popen_kwargs = {}
        if os.name == "posix":
            popen_kwargs["start_new_session"] = True
        popen_kwargs["env"] = _cli_env(env)
        proc = subprocess.Popen(cmd, cwd=cwd,
                                stdout=log_fh, stderr=log_fh,
                                **popen_kwargs)
        # resolve_command 找不到可执行文件时 Popen 会裸抛 FileNotFoundError；
        # 与 _run 同一口径报人话并退出。注意这条 SystemExit 必须穿过下面的
        # finally 关掉 log_fh 才能抛——Popen 失败即抛若不关句柄，Windows 上
        # 日志文件会被一直锁住。
        try:
            _render_poll_loop(proc, out_path, log_path, max_wait)
        except BaseException:
            # Ctrl-C（及任何异常退出）也必须先收进程树再抛：POSIX 上渲染进程
            # 在独立会话（start_new_session），SIGINT 不会传导给它，留下就是
            # 孤儿 Node/Chrome 继续吃 CPU；被提前掐断的半截 mp4 更不能当交付物
            # 留在盘上。poll() 已退出（渲染自身失败的路径）就不再 taskkill——
            # 对一个不存在的 PID 报"清理失败"是纯噪音。
            if proc.poll() is None:
                _try_kill_process_tree(proc)
            _discard_partial_render(out_path)
            raise
    except (FileNotFoundError, OSError) as e:
        raise SystemExit(f"[run] 无法启动渲染命令 {fmt_cmd(cmd)}：{e}\n"
                         "请确认 Node.js 已安装且 npx 在 PATH 上。")
    finally:
        if log_fh is not None:
            try:
                log_fh.close()
            except OSError:
                pass


def _render_poll_loop(proc, out_path, log_path, max_wait):
    """轮询成片直到"完成或必须停止等待"；清理与 discard 由调用方兜底。

    计时一律走 `time.monotonic()`：`max_wait` 与 grace 窗口量的是**间隔**，
    墙钟被 NTP 校正、休眠唤醒或人工改过时会跳——向前一跳就把一次跑了半小时
    的正常渲染判成超时并杀掉进程树，向后一跳则永不超时。
    """
    t_start = time.monotonic()
    last_size = -1
    last_mtime = -1.0
    stable_count = 0
    grace_deadline = None
    while True:
        elapsed = time.monotonic() - t_start
        if elapsed > max_wait:
            _print_render_log_tail(log_path)
            raise SystemExit(f"[run] 渲染超过 {max_wait:.0f}s，已停止等待。")

        ret = proc.poll()
        if ret is not None:
            if ret != 0:
                _print_render_log_tail(log_path)
                raise SystemExit(f"[run] Hyperframes 渲染失败，退出码 {ret}")
            size = _probe_file_size(out_path)
            if size is not None and size > 0:
                return
            _print_render_log_tail(log_path)
            raise SystemExit("[run] Hyperframes 退出成功，但未生成有效成片")

        size = _probe_file_size(out_path)
        if size is not None:
            try:
                mtime = os.path.getmtime(out_path)
            except OSError:
                mtime = -1.0
            if size > 0 and size == last_size and mtime == last_mtime:
                stable_count += 1
            else:
                stable_count = 0
                grace_deadline = None
            last_size, last_mtime = size, mtime
            if stable_count >= _STABLE_SIZE_CHECKS:
                if grace_deadline is None:
                    grace_deadline = time.monotonic() + _adaptive_grace(size)
                elif time.monotonic() >= grace_deadline:
                    _try_kill_process_tree(proc)
                    _verify_killed_render(out_path)
                    return
        else:
            stable_count = 0
            last_size, last_mtime = -1, -1.0
        time.sleep(_POLL_INTERVAL_SECONDS)


# ── 取帧：交付前让人眼过一遍成片 ────────────────────────────────────────
# 取帧不自己抽：官方 `hyperframes snapshot` 与渲染用同一套 Chrome、同一套时间线
# seek，还会顺手拼一张 contact sheet。本模块只决定"看哪几帧"并把命令拼对。
SNAPSHOT_MAX_FRAMES = 8


def sample_snapshot_times(duration, cap=SNAPSHOT_MAX_FRAMES):
    """成片时长 → 取帧时刻表（首帧必取，其余按整片均分），返回 (时刻列表, 是否被上限截断)。

    首帧单独留在表里：成片第一秒最常见的问题（开场擦除盖住整页、字体没等到就抓帧）
    只在 t=0 附近看得见。其余时刻均分到整片，**不踩末帧**（末帧多是转场/空档）。
    """
    dur = float(duration)
    if dur <= 0:
        return [0.0], False
    n = int(cap) - 1
    times, t, truncated = [0.0], 1.0, False
    while t < dur - 1.0 and len(times) < n:
        times.append(round(t, 2))
        t += 1.0
    if t < dur - 1.0:
        # 一秒一帧装不下：改成按整片均分，否则只看得到开头几秒
        truncated = True
        step = dur / cap
        times = [round(i * step, 2) for i in range(cap)]
    return times, truncated


def _newest_mtime(directory):
    newest = None
    for root, _dirs, files in os.walk(directory):
        for name in files:
            try:
                m = os.path.getmtime(os.path.join(root, name))
            except OSError:
                continue
            newest = m if newest is None or m > newest else newest
    return newest


def snapshot_frames(project, video_path, times, out_dir, command=None):
    """在成片上取帧，返回 (产物路径或 None, 说明)。

    产物路径 = 含 contact-sheet 的目录（官方给的那张拼图是"一眼看全片"的入口）。
    失败一律返回 (None, 人话)，由调用方决定只 warn。
    """
    cmd = list(command) if command else hyperframes_command()
    # 先拼全参数、**再** resolve：Windows 上 resolve_command 命中 .cmd 时会把整条
    # 命令包进 `cmd /c "…"` 字符串（_cmdline_for_batch）。先 resolve 再往后面接
    # 子命令参数，那些参数就落在 cmd.exe 自己的 argv 里、进不了 /c 的命令体——
    # 症状是 snapshot 的 --against/--at 整批丢失，取帧按默认值跑。顺序只能是
    # "拼完再解析"（build_check_command 一直是这个顺序，这里原先不是）。
    # 不传 `--no-end`：官方 `--end` 默认 true，会额外补一张"时间线末帧"（且保证
    # 可读——比自己猜 `dur - eps` 稳）。传 --no-end 反而只留 --at 那几张，末帧
    # 永远不在产物里。--at 这份时刻表本身仍不踩末秒（末秒多是转场/空档）。
    args = cmd + ["snapshot", project, "-o", out_dir,
                  "--against", video_path,
                  "--at", ",".join(f"{t:g}" for t in times)]
    args = resolve_command(args)
    os.makedirs(out_dir, exist_ok=True)
    t0 = time.time()
    try:
        r = subprocess.run(args, cwd=project, capture_output=True, timeout=900,
                           env=_cli_env())
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"取帧命令执行失败：{type(e).__name__}: {e}"
    if r.returncode != 0:
        err = (r.stderr or b"").decode("utf-8", "replace").strip()
        return None, f"hyperframes snapshot 退出码 {r.returncode}：{err[-300:]}"
    newest = _newest_mtime(out_dir)
    if newest is None or newest < t0 - 5:
        return None, f"{out_dir} 下没有新产物（命令成功但没写出帧）"
    return os.path.abspath(out_dir), ""
