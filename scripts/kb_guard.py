#!/usr/bin/env python3
"""保护原有 💭。默认只读。--add-after 从标准输入预览单条批注，确认后带 --expect 和 --apply 写入。"""

import argparse
import hashlib
import os
import re
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

from kb_check import EXCLUDED, domain_note_number, parse_front

QUOTE = re.compile(r"^([ \t]*(?:>[ \t]*)+)(.*)")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
HEADING = re.compile(r"^(#{1,6})\s+(.+)")


def thoughts(text):
    """返回块原文、标题路径、紧邻上文及位置。按行扫描，不把批注内部的代码当分隔。"""
    lines = text.splitlines(keepends=True)
    headings, blocks, paragraph = [], [], []
    fence = None
    i = 0
    while i < len(lines):
        line = lines[i]
        clean = line.rstrip("\r\n")
        i += 1
        if fence:
            if re.fullmatch(r"\s*" + re.escape(fence[0]) + "{%d,}" % len(fence) + r"\s*", clean):
                fence = None
            continue
        opening = FENCE.match(clean)
        if opening:
            fence = opening[1]
            continue
        h = HEADING.match(clean)
        if h:
            level = len(h[1])
            headings = [(n, t) for n, t in headings if n < level] + [(level, clean)]
        q = QUOTE.match(clean)
        if q and q[2].startswith("💭"):
            start = i - 1
            depth = q[1].count(">")
            while i < len(lines):
                nxt = QUOTE.match(lines[i])
                if not nxt:
                    # Markdown 允许普通段落在引用中省略续行的 >。
                    if not lines[i].strip() or HEADING.match(lines[i]) or FENCE.match(lines[i]):
                        break
                    i += 1
                    continue
                if nxt[1].count(">") < depth:
                    break
                if nxt[1].count(">") == depth and nxt[2].startswith(("💭", "🔍", "🧩")):
                    break
                i += 1
            blocks.append(("".join(lines[start:i]), tuple(headings), tuple(paragraph), start))
            continue
        if clean.strip() and not (q and q[2].startswith(("🔍", "🧩"))):
            if i < 2 or not lines[i - 2].strip() or h:
                paragraph = []
            paragraph.append(clean)
    return blocks


def check_thoughts(before, after, name):
    old, new = thoughts(before), thoughts(after)
    if [b[:3] for b in old] != [b[:3] for b in new]:
        raise ValueError(f"{name} 的 💭 内容、数量、顺序或上下文变化")
    if not old:
        return
    # 允许前文增删引起行号变化，但不能把批注移过保留下来的正文。
    a, b = before.splitlines(), after.splitlines()
    for left, right in zip(old, new):
        i, j = left[-1], right[-1]
        crossed = (Counter(a[:i]) - Counter(b[:j])) & (Counter(b[j:]) - Counter(a[i:]))
        crossed |= (Counter(b[:j]) - Counter(a[:i])) & (Counter(a[i:]) - Counter(b[j:]))
        if any(s.strip() for s in crossed):
            raise ValueError(f"{name} 的 💭 位置变化（原第 {i + 1} 行）")


def compare(original, candidate, apply=False):
    if original.is_symlink() or candidate.is_symlink():
        raise ValueError("拒绝符号链接")
    if original.is_dir() and candidate.is_dir() and not apply:
        if original.samefile(candidate):
            raise ValueError("需要独立的候选目录")
        names = {p.name for d in (original, candidate) for p in d.glob("*.md")}
        for name in sorted(names):
            paths = (original / name, candidate / name)
            if any(p.is_symlink() for p in paths):
                raise ValueError(f"拒绝符号链接 {name}")
            check_thoughts(*(p.read_bytes().decode() if p.exists() else "" for p in paths), name)
        return
    if not original.is_file() or not candidate.is_file() or original.name != candidate.name:
        raise ValueError("请给出两个域目录（只读）或两个同名文件")
    if original.samefile(candidate) or original.suffix != ".md":
        raise ValueError("需要独立的 Markdown 候选稿")
    before, after = original.read_bytes(), candidate.read_bytes()
    check_thoughts(before.decode(), after.decode(), original.name)
    if apply and before != after:
        replace_checked(original, before, after)


def replace_checked(original, before, after):
    with tempfile.NamedTemporaryFile(dir=original.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(after)
            f.close()
            shutil.copymode(original, tmp)
            if original.is_symlink() or original.read_bytes() != before:
                raise ValueError("原件已变更，请重新核对")
            os.replace(tmp, original)
        finally:
            tmp.unlink(missing_ok=True)


def add_thought(path, line, raw, apply, expect):
    """从原件构造一次插入，不接受同时改动其他内容的候选稿。"""
    if (
        path.is_symlink()
        or not domain_note_number(path)
        or not (path.parent / "00_索引.md").is_file()
        or EXCLUDED.intersection(path.resolve().parts)
    ):
        raise ValueError("只能在已有索引的域根编号笔记中新增 💭")
    before = path.read_bytes()
    text = before.decode()
    lines = text.splitlines(keepends=True)
    _, body = parse_front(text)
    header = len(lines) - len(body.splitlines())
    if not header < line <= len(lines) or not lines[line - 1].strip():
        raise ValueError("请选择正文段落的末行")
    if line < len(lines) and lines[line].strip():
        raise ValueError("不能插入段落或批注内部")
    following = next((s.strip() for s in lines[line:] if s.strip()), "")
    if re.match(r"^>\s*[💭🔍🧩]", following):
        raise ValueError("不能隔开已有批注和被评论的段落，请选在整组批注之后")

    content = raw.strip("\r\n").splitlines()
    if not raw.strip() or any(s.lstrip().startswith((">", "💭", "🔍", "🧩")) for s in content):
        raise ValueError("请只提供一条非空个人理解的纯文本，不含引用或批注标记")
    newline = "\r\n" if lines[line - 1].endswith("\r\n") else "\n"
    block = newline.join(["> 💭 " + content[0], *["> " + s if s else ">" for s in content[1:]]]) + newline
    prefix = "".join(lines[:line])
    if not prefix.endswith("\n"):
        prefix += newline
    prefix += newline
    after = prefix + block + "".join(lines[line:])
    old, new = thoughts(text), thoughts(after)
    position = len(prefix.splitlines())
    inserted = [b for b in new if b[3] == position]
    if len(inserted) != 1 or inserted[0][0] != block:
        raise ValueError("此位置无法形成独立 💭，请检查代码块或引用范围")
    if [b[:3] for b in new if b[3] != position] != [b[:3] for b in old]:
        raise ValueError("新增会影响原有 💭，请另选位置")
    if any(b[0].rstrip() == block.rstrip() for b in old):
        raise ValueError("本篇已记录相同 💭")

    data = after.encode()
    fingerprint = hashlib.sha256()
    for part in (bytes(path.resolve()), before, data):
        fingerprint.update(len(part).to_bytes(8, "big") + part)
    key = fingerprint.hexdigest()[:16]
    if (apply or expect is not None) and expect != key:
        raise ValueError("缺少 --expect 或预览已变化，请重新预览并确认")
    if apply:
        replace_checked(path, before, data)
        print("PASS: 已新增一条 💭")
    else:
        print(f"{path.resolve()} 第 {line} 行后，原文末行为 {lines[line - 1].rstrip()}")
        print(block)
        print(f"只读预览，确认后用相同输入追加 --expect {key} --apply")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("original", type=Path)
    ap.add_argument("candidate", type=Path, nargs="?")
    ap.add_argument("--add-after", type=int, metavar="LINE", help="在正文段末行后插入一条已确认的个人理解")
    ap.add_argument("--expect", help="新增批注预览编号")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    try:
        if args.add_after is not None:
            if args.candidate is not None:
                raise ValueError("新增批注不接受候选文件")
            add_thought(args.original, args.add_after, sys.stdin.read(), args.apply, args.expect)
            return 0
        if args.candidate is None or args.expect is not None:
            raise ValueError("常规比对需要提供候选稿，不能使用 --expect")
        compare(args.original, args.candidate, args.apply)
    except (ValueError, OSError) as exc:
        print("FAIL:", exc)
        return 1
    print("PASS: 💭 保护检查通过" + ("，已应用" if args.apply else "（只读）"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
