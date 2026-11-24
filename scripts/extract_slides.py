#!/usr/bin/env python3
"""抽取课件/PDF 的结构化内容，供笔记生成使用。

输出 <out>/slides.json：
  slides[n] = {n, texts[], notes, images[], chars}
另附：
  stats            抽取质量指标（够不够写，见 references/adaptive-inputs.md）
  breakpoint_hints 演讲者备注里"这里没讲透"的线索，可直接作为补推导的线索

用法：
  python3 extract_slides.py 课件.pptx --out 单元目录/.extract [--no-images]
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

# 老师在备注里留下的"课堂没讲透"的痕迹 —— 命中即候选补推导点
HINT_RE = re.compile(
    r"(没学过|没讲|没听懂|再展开|展开说说|再仔细|再查一下|再查查|仔细体会|补充一下|这里注意|重点看)"
)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def iter_shapes(shapes):
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    for sh in shapes:
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from iter_shapes(sh.shapes)
        else:
            yield sh


def read_pptx(path: Path, out_dir: Path, want_images: bool):
    from pptx import Presentation

    prs = Presentation(str(path))
    img_dir = out_dir / "img"
    if want_images:
        img_dir.mkdir(parents=True, exist_ok=True)

    slides, hints = [], []
    for i, s in enumerate(prs.slides, 1):
        texts, images = [], []
        for sh in iter_shapes(s.shapes):
            try:
                if sh.has_text_frame:
                    t = sh.text_frame.text.strip()
                    if t:
                        texts.append(t)
            except Exception:
                pass
            try:
                if getattr(sh, "shape_type", None) is not None and sh.shape_type == 13:  # PICTURE
                    if want_images:
                        ext = sh.image.ext
                        fn = img_dir / f"p{i:02d}_{len(images) + 1}.{ext}"
                        fn.write_bytes(sh.image.blob)
                        images.append(str(fn.relative_to(out_dir)))
            except Exception:
                pass
        notes = ""
        if s.has_notes_slide:
            try:
                notes = s.notes_slide.notes_text_frame.text.strip()
            except Exception:
                notes = ""
        if notes and HINT_RE.search(notes):
            hints.append({"page": i, "note": notes[:200]})
        slides.append(
            {
                "n": i,
                "texts": texts,
                "notes": notes,
                "images": images,
                "chars": sum(len(t) for t in texts),
            }
        )
    return slides, hints


def read_pdf(path: Path, out_dir: Path, want_images: bool):
    try:
        from pypdf import PdfReader
    except ImportError:
        sys.exit(
            "读取 PDF 需要 pypdf（pip install pypdf）。\n"
            "扫描件请改为逐页读图，见 references/adaptive-inputs.md。"
        )
    reader = PdfReader(str(path))
    slides, hints = [], []
    for i, page in enumerate(reader.pages, 1):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        text = text.strip()
        if text and HINT_RE.search(text):
            hints.append({"page": i, "note": text[:200]})
        slides.append(
            {
                "n": i,
                "texts": [text] if text else [],
                "notes": "",
                "images": [],
                "chars": len(text),
            }
        )
    return slides, hints


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-images", action="store_true")
    args = ap.parse_args()

    src = Path(args.source).expanduser().resolve()
    if not src.exists():
        sys.exit(f"找不到文件：{src}")
    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    suffix = src.suffix.lower()
    if suffix == ".pptx":
        slides, hints = read_pptx(src, out_dir, not args.no_images)
    elif suffix == ".pdf":
        slides, hints = read_pdf(src, out_dir, not args.no_images)
    else:
        sys.exit(f"暂不支持 {suffix}；pptx / pdf 之外请先转成文本或转写。")

    n = len(slides)
    with_text = sum(1 for s in slides if s["texts"])
    with_notes = sum(1 for s in slides if s["notes"])
    avg_chars = sum(s["chars"] for s in slides) / max(n, 1)

    stats = {
        "pages": n,
        "pages_with_text_ratio": round(with_text / max(n, 1), 2),
        "pages_with_notes_ratio": round(with_notes / max(n, 1), 2),
        "avg_chars_per_page": round(avg_chars, 1),
    }
    warnings = []
    if stats["pages_with_text_ratio"] < 0.5:
        warnings.append("文字覆盖不足 50%：多半是图版课件，必须逐页读图，不要靠文字层。")
    if stats["pages_with_notes_ratio"] < 0.1:
        warnings.append("备注覆盖不足 10%：补推导的线索只能靠读图判断，不要硬编。")
    if stats["avg_chars_per_page"] < 20:
        warnings.append("平均字数偏低：警惕把标题页当内容。")

    payload = {
        "source": {
            "path": str(src),
            "name": src.name,
            "suffix": suffix,
            "sha256": sha256(src),
            "size": src.stat().st_size,
        },
        "stats": stats,
        "warnings": warnings,
        "breakpoint_hints": hints,
        "slides": slides,
    }
    out_file = out_dir / "slides.json"
    out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"✓ {src.name} → {out_file}")
    print(f"  页数 {n} | 有文字 {stats['pages_with_text_ratio']:.0%} | "
          f"有备注 {stats['pages_with_notes_ratio']:.0%} | 平均 {avg_chars:.0f} 字/页")
    print(f"  断点线索 {len(hints)} 条")
    for w in warnings:
        print(f"  ⚠ {w}")


if __name__ == "__main__":
    main()
