#!/usr/bin/env python3
"""检查一个最小领域是否符合知识库契约。

用法：
    python3 scripts/kb_check.py <领域目录> [--vault <库根>]

检查：四段结构、序号唯一/连续、front-matter、索引覆盖与顺序、
wikilink 死链/歧义/锚点、本地图片路径、重名、孤立笔记（只提示）。
退出码：0 = 无 FAIL；1 = 有 FAIL。
"""

import argparse
import re
import sys
from pathlib import Path

NOTE_RE = re.compile(r"^(\d{2,3})_(.+)\.md$")
FRONT_RE = re.compile(r"^---\n(.*?)\n---\n", re.S)
WIKILINK_RE = re.compile(r"!?\[\[([^\]]+)\]\]")
MDLINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.M)
STATUS = {"草稿", "稳定", "待重写"}
UNDERSTANDING = {"未对话", "已提问", "能复述", "能迁移"}

fails = []
warns = []
infos = []


def fail(msg):
    fails.append(msg)


def warn(msg):
    warns.append(msg)


def info(msg):
    infos.append(msg)


def parse_front(text):
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end == -1:
        return {}, text
    fm = {}
    for line in text[4:end].splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip()
    return fm, text[end + 5:]


def parse_aliases(value):
    if not value:
        return []
    v = value.strip()
    if v.startswith("[") and v.endswith("]"):
        v = v[1:-1]
    parts = [p.strip().strip('"').strip("'") for p in v.split(",")]
    return [p for p in parts if p]


def strip_code(text):
    return re.sub(r"```.*?```", "", text, flags=re.S)


def headings(text):
    return {m.group(2).strip() for m in HEADING_RE.finditer(text)}


def build_vault_index(vault):
    index = {}

    def add(name, path):
        index.setdefault(name, []).append(path)

    for p in vault.rglob("*.md"):
        parts = set(p.parts)
        if ".obsidian" in parts or "node_modules" in parts:
            continue
        if "_kb" in parts and "历史" in parts:
            continue
        add(p.stem, p)
        try:
            fm, _ = parse_front(p.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            continue
        for a in parse_aliases(fm.get("aliases", "")):
            add(a, p)
    return index


def resolve(target, vault_index, vault):
    """返回 (路径列表, 锚点)。target 已去掉 | 显示名。"""
    anchor = ""
    if "#" in target:
        target, anchor = target.split("#", 1)
        target = target.strip()
        anchor = anchor.strip()
    if not target:
        return [], anchor
    if "/" in target:
        for cand in (vault / (target + ".md"), vault / target):
            if cand.exists():
                return [cand], anchor
        return [], anchor
    return list(vault_index.get(target, [])), anchor


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("domain")
    ap.add_argument("--vault", default=None, help="库根，默认领域目录的父目录")
    args = ap.parse_args()

    domain = Path(args.domain).expanduser().resolve()
    vault = Path(args.vault).expanduser().resolve() if args.vault else domain.parent
    if not domain.is_dir():
        print(f"FAIL: 领域目录不存在：{domain}")
        return 1

    for sub in ("外部参考", "附件", "产出"):
        if not (domain / sub).is_dir():
            warn(f"缺少标准子目录：{sub}/")
    if not (domain / "00_索引.md").exists():
        fail("缺少 00_索引.md")

    notes = []
    for p in sorted(domain.glob("*.md")):
        if p.name == "00_索引.md":
            continue
        m = NOTE_RE.match(p.name)
        if not m:
            warn(f"域根有未编号的 md：{p.name}")
            continue
        notes.append((int(m.group(1)), p))
    notes.sort(key=lambda x: x[0])

    if not notes:
        fail("域根没有 01_… 编号笔记")
        print_report(domain)
        return 1

    nums = [n for n, _ in notes]
    if len(nums) != len(set(nums)):
        fail("序号重复")
    expected = list(range(1, len(nums) + 1))
    if nums != expected:
        gaps = sorted(set(expected) - set(nums))
        warn(f"序号不连续，缺：{gaps}")

    vault_index = build_vault_index(vault)
    domain_paths = {p for _, p in notes}

    # 重名：域内 stem / aliases
    seen = {}
    for _, p in notes:
        text = p.read_text(encoding="utf-8", errors="ignore")
        fm, _ = parse_front(text)
        names = [p.stem] + parse_aliases(fm.get("aliases", ""))
        for name in names:
            if name in seen and seen[name] != p:
                fail(f"重名：{name} 同时出现在 {seen[name].name} 与 {p.name}")
            seen[name] = p

    # front-matter / 链接 / 图片
    graph_out = {p: set() for _, p in notes}
    referenced_attachments = set()
    for _, p in notes:
        text = p.read_text(encoding="utf-8", errors="ignore")
        fm, body = parse_front(text)
        if not fm:
            warn(f"{p.name} 缺 front-matter")
        if fm.get("status") not in STATUS:
            fail(f"{p.name} status 非法或缺失：{fm.get('status')!r}")
        if fm.get("understanding") not in UNDERSTANDING:
            fail(f"{p.name} understanding 非法或缺失：{fm.get('understanding')!r}")
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", fm.get("updated", "")):
            fail(f"{p.name} updated 非法或缺失：{fm.get('updated')!r}")

        clean = strip_code(body)
        for m in WIKILINK_RE.finditer(clean):
            raw = m.group(1)
            target = raw.split("|", 1)[0].strip()
            paths, anchor = resolve(target, vault_index, vault)
            if not paths:
                fail(f"{p.name} 死链：[[{raw}]]")
                continue
            if len(paths) > 1 and not any(x in domain_paths for x in paths):
                warn(f"{p.name} 链接歧义：[[{raw}]] -> {[str(x.relative_to(vault)) for x in paths]}")
            if anchor:
                target_path = next((x for x in paths if x in domain_paths), paths[0])
                if anchor not in headings(target_path.read_text(encoding="utf-8", errors="ignore")):
                    warn(f"{p.name} 锚点可能不存在：[[{raw}]]")
            if len(paths) == 1 and paths[0] in domain_paths:
                graph_out[p].add(paths[0])

        for m in MDLINK_RE.finditer(clean):
            raw = m.group(1).strip()
            if raw.startswith(("http://", "https://", "mailto:", "#")):
                continue
            if raw.startswith("<") and raw.endswith(">"):
                raw = raw[1:-1]
            target = (p.parent / raw).resolve()
            if not target.exists():
                fail(f"{p.name} 本地链接失效：{raw}")
            elif "附件" in target.parts:
                referenced_attachments.add(target)

    # 索引
    idx = domain / "00_索引.md"
    if idx.exists():
        text = strip_code(idx.read_text(encoding="utf-8"))
        order = []
        for m in WIKILINK_RE.finditer(text):
            target = m.group(1).split("|", 1)[0].strip()
            paths, _ = resolve(target, vault_index, vault)
            hit = next((x for x in paths if x in domain_paths), None)
            if hit:
                order.append(hit)
        missing = [p.name for _, p in notes if p not in order]
        extra = [p.name for p in order if p not in domain_paths]
        if missing:
            fail(f"索引未覆盖：{missing}")
        if extra:
            fail(f"索引含非本域笔记：{extra}")
        if not missing and not extra and order != [p for _, p in notes]:
            fail("索引顺序与文件名序号不一致")

    # 孤立笔记（不计索引链接）
    graph_in = {p: set() for _, p in notes}
    for a, outs in graph_out.items():
        for b in outs:
            if b in graph_in:
                graph_in[b].add(a)
    orphans = [p for _, p in notes if not graph_out[p] and not graph_in[p]]
    if orphans:
        names = "、".join(p.name for p in orphans[:5])
        more = "" if len(orphans) <= 5 else f" 等 {len(orphans)} 篇"
        info(f"孤立笔记（无入链/出链，可接受）：{names}{more}")

    # 未引用的附件
    att_dir = domain / "附件"
    if att_dir.is_dir():
        all_att = {p for p in att_dir.rglob("*") if p.is_file() and not p.name.startswith(".")}
        unused = sorted(all_att - referenced_attachments)
        if unused:
            info(f"未被引用的附件 {len(unused)} 个（可能是历史文件）")

    print_report(domain)
    return 1 if fails else 0


def print_report(domain):
    print(f"== kb_check: {domain.name} ==")
    note_count = len([x for x in domain.glob('[0-9][0-9]_*.md') if x.name != '00_索引.md'])
    print(f"笔记: {note_count}")
    for label, items in (("FAIL", fails), ("WARN", warns), ("INFO", infos)):
        print(f"{label}: {len(items)}")
        for msg in items:
            print(f"  - {msg}")
    print("\n结果:", "FAIL" if fails else ("WARN" if warns else "PASS"))


if __name__ == "__main__":
    sys.exit(main())
