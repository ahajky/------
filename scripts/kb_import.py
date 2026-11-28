#!/usr/bin/env python3
"""把 Txx 式课程笔记目录迁移成知识库最小领域结构。

输入目录应包含：课程笔记/T*/note.md、课程笔记/T*/assets/、课件/、project/（后两者可选）。
输出：笔记提升到域根并按 01… 命名，assets 进 附件/，课件进 外部参考/课件/，
project 进 产出/，旧 课程笔记/ 归档到 _kb/历史/。

默认 dry-run；加 --apply 才动文件。
"""

import argparse
import datetime
import re
import shutil
import sys
from pathlib import Path

FRONT_RE = re.compile(r"^---\n(.*?)\n---\n", re.S)
IMG_RE = re.compile(r"\]\(assets/([^)]+)\)")
UNIT_RE = re.compile(r"^T(\d+)_(.+)$")
STATUS_MAP = {"draft": "草稿", "draft-v2": "草稿", "todo": "草稿", "stable": "稳定"}


def parse_front(text):
    m = FRONT_RE.match(text)
    if not m:
        return {}, text
    fm = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip()
    return fm, text[m.end():]


def yaml_str(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def first_h1(body):
    m = re.search(r"^# (.+)$", body, re.M)
    return m.group(1).strip() if m else ""


def one_liner(body):
    m = re.search(r"^> \*\*一句话\*\*[：:]\s*(.+)$", body, re.M)
    if m:
        return m.group(1).strip()
    return first_h1(body)


def collect_units(note_root):
    units = []
    if not note_root.exists():
        return units
    for d in sorted(note_root.iterdir()):
        if not d.is_dir():
            continue
        m = UNIT_RE.match(d.name)
        if not m:
            continue
        note = d / "note.md"
        if not note.exists():
            continue
        units.append((int(m.group(1)), m.group(2), d, note))
    units.sort(key=lambda x: x[0])
    return units


def build_asset_map(unit_dir, new_num, used):
    """返回 {相对 assets 的路径: 附件 下的新文件名}，并登记 used。"""
    assets = unit_dir / "assets"
    amap = {}
    if not assets.exists():
        return amap
    for f in sorted(assets.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(assets).as_posix()
        candidate = rel.replace("/", "-")
        if candidate in used:
            candidate = f"{new_num}-{candidate}"
        used.add(candidate)
        amap[rel] = candidate
    return amap


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", help="课程目录（含 课程笔记/、课件/）")
    ap.add_argument("dest", help="最小领域目录（可以是 source 本身，迁移后原地重构）")
    ap.add_argument("--history-dir", default=None, help="旧 课程笔记/ 归档位置")
    ap.add_argument("--today", default=datetime.date.today().isoformat())
    ap.add_argument("--apply", action="store_true", help="真正执行；默认只预览")
    args = ap.parse_args()

    src = Path(args.source).expanduser().resolve()
    dst = Path(args.dest).expanduser().resolve()
    note_root = src / "课程笔记"
    units = collect_units(note_root)
    if not units:
        print(f"FAIL: 没找到 {note_root}/T*/note.md")
        return 1

    print(f"源   : {src}")
    print(f"目标 : {dst}")
    print(f"单元 : {len(units)}")
    for i, (num, short, d, note) in enumerate(units, 1):
        print(f"  T{num:02d}_{short}  ->  {i:02d}_{short}.md")
    if not args.apply:
        print("\ndry-run；确认后加 --apply。")
        return 0

    for sub in ("外部参考/课件", "外部参考/论文", "外部参考/网页", "附件", "产出"):
        (dst / sub).mkdir(parents=True, exist_ok=True)

    used = set()
    planned = []
    for i, (num, short, d, note) in enumerate(units, 1):
        new_num = f"{i:02d}"
        stem = f"{new_num}_{short}"
        text = note.read_text(encoding="utf-8")
        fm, body = parse_front(text)
        amap = build_asset_map(d, new_num, used)

        def repl(m, amap=amap):
            rel = m.group(1)
            return f"](附件/{amap.get(rel, rel)})"

        body = IMG_RE.sub(repl, body)
        status = STATUS_MAP.get(fm.get("status", "").strip(), "草稿")
        lines = [
            "---",
            f"aliases: [{yaml_str(short)}]",
            f"status: {status}",
            "understanding: 未对话",
            f"updated: {args.today}",
        ]
        if fm.get("coverage"):
            lines.append(f"coverage: {yaml_str(fm['coverage'])}")
        lines.append("---")
        (dst / f"{stem}.md").write_text("\n".join(lines) + "\n" + body, encoding="utf-8")

        assets = d / "assets"
        if assets.exists():
            for f in sorted(assets.rglob("*")):
                if f.is_file():
                    rel = f.relative_to(assets).as_posix()
                    shutil.move(str(f), str(dst / "附件" / amap[rel]))

        planned.append((new_num, short, stem, fm.get("topic") or one_liner(body)))

    # 课件
    if (src / "课件").exists():
        for item in sorted((src / "课件").iterdir()):
            target = dst / "外部参考/课件" / item.name
            if not target.exists():
                shutil.move(str(item), str(target))

    # project -> 产出/课程项目
    if (src / "project").exists():
        target = dst / "产出/课程项目"
        if target.exists():
            target = dst / f"产出/课程项目-{args.today}"
        shutil.move(str(src / "project"), str(target))

    # 旧 manifest 留一份到 外部参考/
    old_manifest = note_root / "_manifest.json"
    if old_manifest.exists():
        shutil.copy2(old_manifest, dst / "外部参考" / "_manifest.json")

    # 归档旧 课程笔记/
    hist = Path(args.history_dir).expanduser().resolve() if args.history_dir else dst.parent / "_kb/历史" / f"{args.today}-{src.name}-迁移前"
    hist.mkdir(parents=True, exist_ok=True)
    shutil.move(str(note_root), str(hist / "课程笔记"))

    # 00_索引.md
    index = [
        f"# {dst.name} · 索引",
        "",
        "> **域定位**：待补（一句话：这个域在回答什么问题）。",
        f"> **阅读顺序**：01 → {len(planned):02d}；数字只表示先后，不表示难度。",
        "",
        "| # | 笔记 | 一句话 | 状态 |",
        "|---|---|---|---|",
    ]
    for new_num, short, stem, topic in planned:
        text = (dst / f"{stem}.md").read_text(encoding="utf-8")
        _, body = parse_front(text)
        summary = (topic or one_liner(body)).replace("|", "\\|")
        fm2, _ = parse_front(text)
        status2 = STATUS_MAP.get(fm2.get("status", "").strip(), fm2.get("status", "草稿"))
        index.append(f"| {new_num} | [[{stem}]] | {summary} | {status2} |")
    index += [
        "",
        "## 外部参考",
        "",
        "- `外部参考/课件/`：课程课件原件（只读）。",
        "",
        "## 开放问题",
        "",
        "- [ ] 待补。",
        "",
        "## 本域「讲清楚了」的标准",
        "",
        "- 待补：读到最后一篇时，能不看资料复述这条主线。",
        "",
    ]
    (dst / "00_索引.md").write_text("\n".join(index), encoding="utf-8")

    print(f"\n完成：{dst}")
    print(f"归档：{hist / '课程笔记'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
