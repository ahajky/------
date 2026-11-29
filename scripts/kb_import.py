#!/usr/bin/env python3
"""把 Txx 式课程笔记目录迁移成知识库最小领域结构。

输入目录应包含：课程笔记/T*/note.md、课程笔记/T*/assets/、课件/、project/（后两者可选）。
输出：笔记提升到域根并按 01… 命名，assets 进 附件/，课件进 外部参考/课件/，
project 进 产出/，旧 课程笔记/ 归档到 _kb/历史/。

默认 dry-run；加 --apply 才动文件。--apply 前会预检目标冲突，绝不覆盖已有笔记/附件。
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


def strip_yaml_comment(value):
    out, quote, escaped = [], None, False
    for ch in value:
        if escaped:
            out.append(ch)
            escaped = False
            continue
        if quote:
            out.append(ch)
            if ch == "\\":
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
            out.append(ch)
            continue
        if ch == "#" and (not out or out[-1].isspace()):
            break
        out.append(ch)
    return "".join(out).strip()


def parse_front(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    m = FRONT_RE.match(text)
    if not m:
        return {}, text
    fm = {}
    for line in m.group(1).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" in line:
            k, v = line.split(":", 1)
            v = strip_yaml_comment(v)
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            fm[k.strip()] = v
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


def unique_path(path):
    if not path.exists():
        return path
    i = 2
    while True:
        cand = path.with_name(f"{path.name}-{i}")
        if not cand.exists():
            return cand
        i += 1


def build_plan(units):
    used = set()
    plan = []
    for i, (num, short, d, note) in enumerate(units, 1):
        new_num = f"{i:02d}"
        plan.append(
            {
                "num": new_num,
                "short": short,
                "dir": d,
                "note": note,
                "stem": f"{new_num}_{short}",
                "amap": build_asset_map(d, new_num, used),
            }
        )
    return plan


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
    if not src.is_dir():
        print(f"FAIL: 源目录不存在：{src}")
        return 1
    if note_root.exists() and not note_root.is_dir():
        print(f"FAIL: 课程笔记不是目录：{note_root}")
        return 1
    if (src / "课件").exists() and not (src / "课件").is_dir():
        print(f"FAIL: 课件不是目录：{src / '课件'}")
        return 1
    if (src / "project").exists() and not (src / "project").is_dir():
        print(f"FAIL: project 不是目录：{src / 'project'}")
        return 1

    units = collect_units(note_root)
    if not units:
        print(f"FAIL: 没找到 {note_root}/T*/note.md")
        return 1

    plan = build_plan(units)
    hist = (
        Path(args.history_dir).expanduser().resolve()
        if args.history_dir
        else dst.parent / "_kb/历史" / f"{args.today}-{src.name}-迁移前"
    )
    hist_target = unique_path(hist / "课程笔记")

    project_target = None
    if (src / "project").exists():
        base = dst / "产出/课程项目"
        project_target = base if not base.exists() else unique_path(dst / f"产出/课程项目-{args.today}")

    courseware_moves, courseware_skipped = [], []
    if (src / "课件").exists():
        for item in sorted((src / "课件").iterdir()):
            target = dst / "外部参考/课件" / item.name
            if target.exists():
                courseware_skipped.append(target)
            else:
                courseware_moves.append((item, target))

    # 预检：任何已有目标都不覆盖
    conflicts = []
    if dst.exists() and not dst.is_dir():
        conflicts.append(f"目标是文件而不是目录：{dst}")
    for p in (dst / "附件", dst / "产出", dst / "外部参考"):
        if p.exists() and not p.is_dir():
            conflicts.append(f"目标路径是文件而不是目录：{p}")
    if hist.exists() and not hist.is_dir():
        conflicts.append(f"历史归档父路径是文件而不是目录：{hist}")
    if dst == note_root or note_root in dst.parents:
        conflicts.append(f"目标位于 课程笔记/ 内，会与归档冲突：{dst}")
    if note_root == hist_target or note_root in hist_target.parents:
        conflicts.append(f"历史归档位于 课程笔记/ 内：{hist_target}")
    for item in plan:
        target = dst / f"{item['stem']}.md"
        if target.exists():
            conflicts.append(f"笔记已存在：{target}")
        for rel, new_name in item["amap"].items():
            target = dst / "附件" / new_name
            if target.exists():
                conflicts.append(f"附件已存在：{target}")
    for p in (dst / "00_索引.md", dst / "外部参考/_manifest.json"):
        if p.exists():
            conflicts.append(f"目标已存在：{p}")
    if project_target and project_target.exists():
        conflicts.append(f"产出目录已存在：{project_target}")
    if hist_target.exists():
        conflicts.append(f"历史归档已存在：{hist_target}")

    print(f"源   : {src}")
    print(f"目标 : {dst}")
    print(f"单元 : {len(units)}")
    for item in plan:
        print(f"  {item['dir'].name}  ->  {item['stem']}.md")
        if item["amap"]:
            print(f"      附件 {len(item['amap'])} 个 -> 附件/")
    print(f"归档 : {hist_target}")
    if project_target:
        print(f"产出 : {project_target}")
    for target in courseware_skipped:
        print(f"课件 : 已存在，跳过 {target}")

    if conflicts:
        print("\nFAIL: 目标已存在，拒绝覆盖：")
        for c in conflicts:
            print(f"  - {c}")
        print("未修改任何文件；请清理目标或换一个目标目录。")
        return 1

    if not args.apply:
        print("\ndry-run；确认后加 --apply。")
        return 0

    for sub in ("外部参考/课件", "外部参考/论文", "外部参考/网页", "附件", "产出"):
        (dst / sub).mkdir(parents=True, exist_ok=True)

    planned = []
    for item in plan:
        text = item["note"].read_text(encoding="utf-8")
        fm, body = parse_front(text)
        amap = item["amap"]

        def repl(m, amap=amap):
            rel = m.group(1)
            return f"](附件/{amap.get(rel, rel)})"

        body = IMG_RE.sub(repl, body)
        status = STATUS_MAP.get(fm.get("status", "").strip(), "草稿")
        lines = [
            "---",
            f"aliases: [{yaml_str(item['short'])}]",
            f"status: {status}",
            "understanding: 未对话",
            f"updated: {args.today}",
        ]
        if fm.get("coverage"):
            lines.append(f"coverage: {yaml_str(fm['coverage'])}")
        lines.append("---")
        target = dst / f"{item['stem']}.md"
        if target.exists():
            print(f"FAIL: 目标在预检后出现，停止：{target}")
            return 1
        target.write_text("\n".join(lines) + "\n" + body, encoding="utf-8")

        assets = item["dir"] / "assets"
        if assets.exists():
            for f in sorted(assets.rglob("*")):
                if f.is_file():
                    rel = f.relative_to(assets).as_posix()
                    target = dst / "附件" / amap[rel]
                    if target.exists():
                        print(f"FAIL: 附件目标在预检后出现，停止：{target}")
                        return 1
                    shutil.move(str(f), str(target))

        planned.append((item["num"], item["short"], item["stem"], fm.get("topic") or one_liner(body)))

    # 课件
    for item, target in courseware_moves:
        shutil.move(str(item), str(target))

    # project -> 产出/课程项目
    if project_target:
        shutil.move(str(src / "project"), str(project_target))

    # 旧 manifest 留一份到 外部参考/
    old_manifest = note_root / "_manifest.json"
    if old_manifest.exists():
        shutil.copy2(old_manifest, dst / "外部参考" / "_manifest.json")

    # 归档旧 课程笔记/：hist_target 在预检时已保证不存在，直接 rename 成它
    hist_target.parent.mkdir(parents=True, exist_ok=True)
    if hist_target.exists():
        print(f"FAIL: 历史归档目标在预检后出现，停止：{hist_target}")
        return 1
    shutil.move(str(note_root), str(hist_target))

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
    print(f"归档：{hist_target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
