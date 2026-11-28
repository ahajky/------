#!/usr/bin/env python3
"""按 00_索引.md 的顺序重排最小领域的笔记序号，并重写链接。

默认 dry-run；加 --apply 执行。附件文件名不参与重排（附件不按序号命名）。
重排只改「域根编号笔记 + 00_索引.md」；外部参考、_kb/历史、代码块和
![[…]] 嵌入都不动，避免污染只读资料与备份。
"""

import argparse
import re
import sys
from pathlib import Path

NOTE_RE = re.compile(r"^(\d{2,3})_(.+)\.md$")
LINK_RE = re.compile(r"(!?)\[\[([^\]]+)\]\]")
CODE_RE = re.compile(r"(?s)(?:`{3,}.*?`{3,}|~{3,}.*?~{3,}|(`+)([^\n]*?)\1)")
ROW_RE = re.compile(r"^(\|\s*)(\d{1,3})(\s*\|\s*)(\[\[([^\]]+)\]\].*)$", re.M)
ORDER_RE = re.compile(r"(>\s*\*\*阅读顺序\*\*[：:]\s*)(\d{1,3})\s*→\s*(\d{1,3})")


def note_files(domain):
    out = {}
    for p in domain.glob("*.md"):
        if not p.is_file():
            continue
        m = NOTE_RE.match(p.name)
        if m and p.name != "00_索引.md":
            out[p] = int(m.group(1))
    return out


def strip_code(text):
    """把 fenced/inline code 换成等量换行，供只读扫描用。"""
    return CODE_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)


def map_outside_code(text, fn):
    """只对 fenced/inline code 之外的片段调用 fn。"""
    out, pos = [], 0
    for m in CODE_RE.finditer(text):
        out.append(fn(text[pos:m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(fn(text[pos:]))
    return "".join(out)


def index_order(domain, paths):
    idx = domain / "00_索引.md"
    if not idx.exists():
        return None
    text = strip_code(idx.read_text(encoding="utf-8"))
    order = []
    for m in LINK_RE.finditer(text):
        if m.group(1):  # ![[…]] 是嵌入，不参与顺序
            continue
        target = m.group(2).split("|", 1)[0].split("#", 1)[0].strip()
        for p in paths:
            if p.stem == target or p.name == target:
                if p not in order:
                    order.append(p)
                break
    return order


def rewrite_links(text, stem_map):
    def one_segment(segment):
        def repl(m):
            if m.group(1):  # 嵌入不动
                return m.group(0)
            raw = m.group(2)
            target, sep, rest = raw.partition("|")
            target2, sep2, anchor = target.partition("#")
            key = target2.strip()
            if key in stem_map:
                return f"[[{stem_map[key]}{sep2}{anchor}{sep}{rest}]]"
            return m.group(0)

        return LINK_RE.sub(repl, segment)

    return map_outside_code(text, one_segment)


def rewrite_index(text, stem_map, new_num_by_stem, count):
    """改写索引链接；同步表格序号与「阅读顺序」。"""

    def one_segment(segment):
        segment = rewrite_links(segment, stem_map)

        def row(m):
            prefix, _old, sep, rest, raw_target = m.groups()
            target = raw_target.split("|", 1)[0].split("#", 1)[0].strip()
            if target.endswith(".md"):
                target = target[:-3]
            num = new_num_by_stem.get(target)
            if num is None:
                return m.group(0)
            return f"{prefix}{num:02d}{sep}{rest}"

        segment = ROW_RE.sub(row, segment)

        def order(m):
            return f"{m.group(1)}01 → {count:02d}"

        return ORDER_RE.sub(order, segment)

    return map_outside_code(text, one_segment)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("domain")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    domain = Path(args.domain).expanduser().resolve()
    notes = note_files(domain)
    if not notes:
        print("没有找到编号笔记")
        return 1

    order = index_order(domain, list(notes))
    if order is None:
        print("WARN: 没有 00_索引.md，按当前序号重排")
        order = sorted(notes, key=lambda p: notes[p])
    else:
        missing = [p for p in notes if p not in order]
        if missing:
            names = "、".join(p.name for p in missing)
            print(f"WARN: 索引未覆盖 {names}，这些笔记排在末尾（按当前序号）")
            order += sorted(missing, key=lambda p: notes[p])

    mapping = {}
    for i, p in enumerate(order, 1):
        old_num, short = NOTE_RE.match(p.name).groups()
        new_stem = f"{i:02d}_{short}"
        mapping[p] = new_stem
        print(f"  {p.name}  ->  {new_stem}.md")
        # 检查目标冲突
        if (domain / f"{new_stem}.md").exists() and (domain / f"{new_stem}.md") != p:
            print(f"FAIL: 目标已存在：{new_stem}.md")
            return 1

    if not args.apply:
        print("\ndry-run；加 --apply 执行。")
        return 0

    # 两阶段改名，避免互换时冲突
    tmp = {}
    for p in order:
        t = p.with_name(f".__kb_tmp__{p.name}")
        p.rename(t)
        tmp[p] = t
    for p, t in tmp.items():
        t.rename(domain / f"{mapping[p]}.md")

    # 只改域根笔记与索引：外部参考/、_kb/历史/、产出/ 一律不动
    stem_map = {p.stem: mapping[p] for p in order}
    new_num_by_stem = {mapping[p]: i for i, p in enumerate(order, 1)}
    changed = 0
    for p in order:
        new_path = domain / f"{mapping[p]}.md"
        text = new_path.read_text(encoding="utf-8")
        new = rewrite_links(text, stem_map)
        if new != text:
            new_path.write_text(new, encoding="utf-8")
            changed += 1

    idx = domain / "00_索引.md"
    if idx.exists():
        text = idx.read_text(encoding="utf-8")
        new = rewrite_index(text, stem_map, new_num_by_stem, len(order))
        if new != text:
            idx.write_text(new, encoding="utf-8")
            changed += 1

    print(f"\n完成：{len(order)} 篇改名，{changed} 个文件重写链接")
    return 0


if __name__ == "__main__":
    sys.exit(main())
