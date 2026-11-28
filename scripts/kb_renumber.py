#!/usr/bin/env python3
"""按 00_索引.md 的顺序重排最小领域的笔记序号，并重写所有 wikilink。

默认 dry-run；加 --apply 执行。附件文件名不参与重排（附件不按序号命名）。
"""

import argparse
import re
import sys
from pathlib import Path

NOTE_RE = re.compile(r"^(\d{2,3})_(.+)\.md$")
WIKILINK_RE = re.compile(r"\[\[([^\]]+)\]\]")


def note_files(domain):
    out = {}
    for p in domain.glob("*.md"):
        m = NOTE_RE.match(p.name)
        if m and p.name != "00_索引.md":
            out[p] = int(m.group(1))
    return out


def index_order(domain, paths):
    idx = domain / "00_索引.md"
    if not idx.exists():
        return None
    text = idx.read_text(encoding="utf-8")
    order = []
    for m in WIKILINK_RE.finditer(text):
        target = m.group(1).split("|", 1)[0].split("#", 1)[0].strip()
        for p in paths:
            if p.stem == target or target == p.name:
                if p not in order:
                    order.append(p)
                break
    return order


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
        missing = [p.name for p in notes if p not in order]
        if missing:
            print(f"WARN: 索引未覆盖 {missing}，这些笔记排在末尾（按当前序号）")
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

    # 重写所有 md 里的 wikilink
    stem_map = {p.stem: Path(mapping[p]).stem for p in order}
    changed = 0
    for md in domain.rglob("*.md"):
        text = md.read_text(encoding="utf-8")
        def repl(m):
            raw = m.group(1)
            target, sep, rest = raw.partition("|")
            target2, sep2, anchor = target.partition("#")
            key = target2.strip()
            if key in stem_map:
                target2 = stem_map[key]
                return f"[[{target2}{sep2}{anchor}{sep}{rest}]]"
            return m.group(0)
        new = WIKILINK_RE.sub(repl, text)
        if new != text:
            md.write_text(new, encoding="utf-8")
            changed += 1
    print(f"\n完成：{len(order)} 篇改名，{changed} 个文件重写链接")
    return 0


if __name__ == "__main__":
    sys.exit(main())
