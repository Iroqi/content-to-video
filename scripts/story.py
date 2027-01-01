#!/usr/bin/env python3
"""Story IR 编译入口：语义分镜 JSON → segments_source.json（+ images.json 与素材复制）。

示例：
    python scripts/story.py --story story.json --out out/segments_source.json \
        --project hf-project --reference ref.txt --strict-facts

退出码：0 成功；2 参数/Story IR/契约/素材文件错误；5 指定 --strict-facts 且存在
参考资料中查不到的带量纲/具体数字（此时不写任何产物，也不复制图片）。
"""
import argparse
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _images_schema import classify_media_path, validate_images_json  # noqa: E402
from _story import compile_story  # noqa: E402
import audit  # noqa: E402


def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _write_json(path, data):
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _materialize_images(images_plan, story_dir, project_dir):
    """把源图片复制到 <project>/images/<sid><ext>，返回过校验的 images.json dict。

    先检查全部源文件存在并算好目标路径，再统一复制——避免复制到一半才发现
    后一张图不存在、留下半套素材。
    """
    planned = []
    for sid, raw in images_plan.items():
        src_abs = os.path.normpath(os.path.join(story_dir, raw)) if not os.path.isabs(raw) else os.path.normpath(raw)
        if not os.path.isfile(src_abs):
            raise ValueError("场景 %s 的配图文件不存在：%s（解析自 %s）" % (sid, src_abs, raw))
        ext = os.path.splitext(src_abs)[1].lower()
        rel = "images/%s%s" % (sid, ext)
        entry = {"src": rel}
        if classify_media_path(rel) == "video":
            entry["type"] = "video"
        planned.append((src_abs, os.path.join(project_dir, rel), entry))

    images_map = {sid: entry for (_src, _dst, entry), sid in zip(planned, images_plan)}
    validate_images_json(images_map)
    for _src, dst, _entry in planned:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(_src, dst)
    return images_map


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Story IR 语义分镜编译：把高层语义场景编译成过契约的 segments_source.json 与 images.json")
    ap.add_argument("--story", required=True, help="Story IR JSON 路径（scenes/segments 数组）")
    ap.add_argument("--out", required=True, help="输出 segments_source.json 路径")
    ap.add_argument("--project", default=None,
                    help="项目目录：给定时把场景 image 复制到 <project>/images/ 并写 images.json")
    ap.add_argument("--images-out", default=None,
                    help="images.json 输出路径（默认 <project>/images.json；仅在给了 --project 或 --images-out 时写）")
    ap.add_argument("--reference", default=None,
                    help="原始资料文本路径：回查稿中带量纲/具体数字是否在资料里出现过")
    ap.add_argument("--strict-facts", action="store_true",
                    help="配合 --reference：发现资料中不存在的数字时退出码 5 且不写任何产物")
    ap.add_argument("--json", action="store_true", help="输出机器可读编译摘要")
    args = ap.parse_args(argv)

    if args.strict_facts and not args.reference:
        print("[story] --strict-facts 需要同时提供 --reference", file=sys.stderr)
        return 2

    try:
        story_abs = os.path.abspath(args.story)
        ir = _load_json(story_abs)
        source, images_plan, warnings = compile_story(ir)
    except (OSError, ValueError, json.JSONDecodeError) as e:
        print("[story] Story IR 编译失败：%s" % e, file=sys.stderr)
        return 2

    ungrounded = []
    if args.reference:
        try:
            with open(args.reference, encoding="utf-8") as f:
                ref_text = f.read()
        except OSError as e:
            print("[story] 读不到 --reference 文件：%s" % e, file=sys.stderr)
            return 2
        rep = audit.analyze(source, reference_text=ref_text)
        ungrounded = [v for v in rep.get("verdicts", []) if v.get("kind") == "ungrounded_number"]

    for w in warnings:
        print("[story][warn] %s" % w, file=sys.stderr)
    for v in ungrounded:
        print("[story][fact] [%s] %s" % (v.get("seg") or "-", v.get("msg")), file=sys.stderr)

    if args.strict_facts and ungrounded:
        print("[story] --strict-facts 拦下 %d 处无出处数字，未写入任何产物。" % len(ungrounded),
              file=sys.stderr)
        return 5

    images_out = args.images_out or (os.path.join(args.project, "images.json") if args.project else None)
    try:
        images_map = {}
        if images_plan:
            if not args.project:
                raise ValueError("场景带有 image 字段，必须给 --project 才能把素材复制进项目目录")
            project_dir = os.path.abspath(args.project)
            images_map = _materialize_images(images_plan, os.path.dirname(story_abs), project_dir)
        elif images_out and args.project:
            validate_images_json({})
        if images_out:
            _write_json(images_out, images_map)
        _write_json(args.out, source)
    except (OSError, ValueError) as e:
        print("[story] 写入产物失败：%s" % e, file=sys.stderr)
        return 2

    summary = {
        "source": os.path.abspath(args.out),
        "images_json": os.path.abspath(images_out) if images_out else None,
        "segments": len(source["segments"]),
        "images": len(images_map),
        "warnings": warnings,
        "ungrounded_numbers": ungrounded,
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print("[story] 已编译 %d 个场景 → %s（配图 %d 张，告警 %d 条）"
              % (len(source["segments"]), summary["source"], len(images_map), len(warnings)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
