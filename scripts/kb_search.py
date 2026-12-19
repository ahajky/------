#!/usr/bin/env python3
"""在域根编号笔记中查找一个字面短语，优先文件名、别名和标题。"""

import argparse
from pathlib import Path

from kb_check import HEADING_RE, NOTE_RE, managed_markdown, parse_aliases, parse_front, strip_code


def search(vault, query):
    query = query.casefold()
    for path in managed_markdown(vault):
        if not NOTE_RE.match(path.name) or path.name == "00_索引.md":
            continue
        text = path.read_text(encoding="utf-8")
        fm, body = parse_front(text)
        offset = text.count("\n") - body.count("\n")
        hits = []
        for name in [path.stem] + parse_aliases(fm.get("aliases")):
            if query in name.casefold():
                hits.append((0, 1, name))
        heading = ""
        for n, line in enumerate(strip_code(body).splitlines(), offset + 1):
            h = HEADING_RE.match(line)
            if h:
                heading = h[2]
            if query in line.casefold():
                start = max(0, line.casefold().find(query) - 35)
                excerpt = ("…" if start else "") + line[start : start + 100].strip()
                snippet = excerpt if h or not heading else f"{heading[:50]} · {excerpt}"
                hits.append((1 if h else 2, n, snippet))
        if hits:
            rank, line, snippet = min(hits)
            yield rank, path.relative_to(vault).as_posix(), line, snippet


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("vault", type=Path)
    ap.add_argument("query")
    args = ap.parse_args()
    if not args.vault.is_dir() or not args.query.strip():
        ap.error("需要存在的库根和非空关键词")
    hits = sorted(search(args.vault, args.query.strip()))
    for _, path, line, snippet in hits:
        print(f"{path}:{line}  {snippet[:160]}")
    if not hits:
        print("未命中，请换同义词或查看域索引。")


if __name__ == "__main__":
    main()
