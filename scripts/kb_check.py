#!/usr/bin/env python3
"""检查一个最小领域是否符合知识库契约。

用法：
    python3 scripts/kb_check.py <领域目录> [--vault <库根>]

检查：四段结构、序号唯一/连续、front-matter、索引覆盖与顺序、
wikilink 死链/歧义/锚点、本地图片路径、重名、孤立笔记（只提示）。
退出码：0 = 无 FAIL；1 = 有 FAIL。
"""

import argparse
import csv
import re
import sys
from pathlib import Path
from urllib.parse import unquote

NOTE_RE = re.compile(r"^(\d{2,3})_(.+)\.md$")
FRONT_RE = re.compile(r"^---\n(.*?)\n---\n", re.S)
WIKILINK_RE = re.compile(r"(!?)\[\[([^\]]+)\]\]")
MDLINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.M)
INDEX_ROW_RE = re.compile(r"^\|\s*(\d{1,3})\s*\|\s*\[\[([^\]]+)\]\]", re.M)
INDEX_ORDER_RE = re.compile(r">\s*\*\*阅读顺序\*\*[：:]\s*(\d{1,3})\s*→\s*(\d{1,3})")
CODE_RE = re.compile(r"(?s)(?:`{3,}.*?`{3,}|~{3,}.*?~{3,}|(`+)([^\n]*?)\1)")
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


def strip_yaml_comment(value):
    """去掉 YAML 值末尾的注释，但保留引号内的 # 与 URL 片段。"""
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
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end == -1:
        return {}, text
    fm = {}
    in_aliases = False
    for line in text[4:end].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if in_aliases and line.lstrip().startswith("- "):
            value = strip_yaml_comment(line.lstrip()[2:]).strip("\"'")
            fm["aliases"].append(value)
            continue
        in_aliases = False
        if ":" in line:
            k, v = line.split(":", 1)
            v = strip_yaml_comment(v)
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            in_aliases = k.strip() == "aliases" and not v
            fm[k.strip()] = [] if in_aliases else v
    return fm, text[end + 5:]


def parse_aliases(value):
    if not value:
        return []
    if isinstance(value, list):
        return value
    v = value.strip()
    if v.startswith("[") and v.endswith("]"):
        v = v[1:-1]
    parts = [p.strip().strip('"').strip("'") for p in next(csv.reader([v], skipinitialspace=True), [])]
    return [p for p in parts if p]


def strip_code(text):
    """去掉 fenced/inline code；保留换行，避免行号/锚点错位。"""
    return CODE_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)


def headings(text):
    return {m.group(2).strip() for m in HEADING_RE.finditer(strip_code(text))}


def find_vault(domain):
    """从领域目录向上找 Obsidian vault 根；找不到再退回父目录。"""
    for p in (domain, *domain.parents):
        if (p / ".obsidian").is_dir() or (p / "_kb").is_dir():
            return p
    return domain.parent


EXCLUDED = {"外部参考", "附件", "产出", "_kb", "node_modules"}


def domain_note_number(path):
    """域根的编号笔记可承载个人批注，索引除外。"""
    match = NOTE_RE.match(path.name)
    if path.name != "00_索引.md" and match and path.is_file():
        return int(match[1])
    return None


def managed_markdown(vault):
    for path in vault.rglob("*.md"):
        parts = path.relative_to(vault).parts
        if any(x in EXCLUDED or x.startswith(".") for x in parts):
            continue
        if not path.is_symlink() and path.is_file():
            yield path


def build_vault_index(vault):
    index = {}
    for path in managed_markdown(vault):
        fm, _ = parse_front(path.read_text(encoding="utf-8", errors="ignore"))
        for name in {path.stem, *parse_aliases(fm.get("aliases"))}:
            index.setdefault(name, []).append(path)
    return index


def link_target(raw):
    # Obsidian 表格中显示名分隔符可能转义。
    return raw.split("|", 1)[0].rstrip("\\").strip()


def build_attachment_index(vault):
    """附件及外部参考按文件名与 stem 建索引，供 ![[img.png]] 解析。"""
    index = {}

    def add(name, path):
        bucket = index.setdefault(name, [])
        if path not in bucket:
            bucket.append(path)

    for p in vault.rglob("*"):
        if not p.is_file() or (p.suffix.lower() == ".md" and "外部参考" not in p.relative_to(vault).parts):
            continue
        if p.name.startswith("."):
            continue
        parts = set(p.parts)
        if any(x in parts for x in (".obsidian", ".git", ".trash", "node_modules")):
            continue
        if "_kb" in parts and "历史" in parts:
            continue
        add(p.name, p)
        add(p.stem, p)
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
            if cand.suffix == ".md" and cand.is_file() and cand.resolve().is_relative_to(vault):
                return [cand.resolve()], anchor
        return [], anchor
    if target.endswith(".md"):
        target = target[:-3]
    return list(dict.fromkeys(vault_index.get(target, []))), anchor


def resolve_attachment(target, att_index, vault):
    if "/" in target:
        cand = vault / target
        if cand.is_file() and cand.resolve().is_relative_to(vault):
            return [cand]
        return []
    return list(dict.fromkeys(att_index.get(target, [])))


def check_md_link(raw, note_path, vault):
    """校验普通 Markdown 链接；返回 (目标路径或 None, 是否跳过)。"""
    raw = raw.strip()
    if raw.startswith("<") and ">" in raw:
        end = raw.index(">")
        raw = raw[1:end]
    else:
        raw = re.sub(r'\s+["\'][^"\']*["\']\s*$', "", raw)
    if not raw or raw.startswith(("#", "data:")):
        return None, True
    if raw.startswith(("http://", "https://", "mailto:")):
        return None, True
    raw = unquote(raw)
    raw = raw.split("#", 1)[0]
    if not raw:
        return None, True
    return (note_path.parent / raw).resolve(), False


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("domain")
    ap.add_argument("--vault", default=None, help="库根；默认向上查找 .obsidian/ 或 _kb/")
    args = ap.parse_args()

    domain = Path(args.domain).expanduser().resolve()
    vault = Path(args.vault).expanduser().resolve() if args.vault else find_vault(domain)
    if not domain.is_relative_to(vault):
        print("FAIL: 领域必须位于库内")
        return 1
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
        number = domain_note_number(p)
        if number is None:
            warn(f"域根有未编号的 md：{p.name}")
            continue
        notes.append((number, p))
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
    attachment_index = build_attachment_index(vault)
    domain_paths = {p for _, p in notes}

    # 检查本域涉及的全库名称冲突
    seen = {}
    for _, p in notes:
        text = p.read_text(encoding="utf-8", errors="ignore")
        fm, _ = parse_front(text)
        names = [p.stem] + parse_aliases(fm.get("aliases", ""))
        for name in names:
            if name in seen and seen[name] != p:
                fail(f"重名：{name} 同时出现在 {seen[name].name} 与 {p.name}")
            elif len(vault_index.get(name, [])) > 1:
                others = [str(x.relative_to(vault)) for x in vault_index[name] if x != p]
                fail(f"全库重名：{name} 与 {others} 冲突")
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
            bang, raw = m.group(1), m.group(2)
            target = link_target(raw)
            anchor = ""
            if "#" in target:
                target, anchor = target.split("#", 1)
                target = target.strip()
                anchor = anchor.strip()

            # 同篇锚点：[[#小节]]
            if not target:
                if anchor and anchor not in headings(text):
                    warn(f"{p.name} 锚点可能不存在：[[#{anchor}]]")
                continue

            paths, _ = resolve(target, vault_index, vault)

            if not paths:
                atts = resolve_attachment(target, attachment_index, vault)
                if not bang:
                    atts = [a for a in atts if a.name == Path(target).name or "外部参考" in a.parts]
                if not atts:
                    reason = "附件不存在" if bang else "死链"
                    fail(f"{p.name} {reason}：{bang}[[{raw}]]")
                elif len(atts) > 1:
                    warn(f"{p.name} 附件名歧义：{bang}[[{raw}]]")
                else:
                    referenced_attachments.add(atts[0])
                continue
            if len(paths) > 1:
                fail(f"{p.name} 链接歧义：[[{raw}]] -> {[str(x.relative_to(vault)) for x in paths]}")
            if anchor and paths[0].suffix == ".md":
                target_path = next((x for x in paths if x in domain_paths), paths[0])
                if anchor not in headings(target_path.read_text(encoding="utf-8", errors="ignore")):
                    warn(f"{p.name} 锚点可能不存在：[[{raw}]]")
            if len(paths) == 1 and paths[0] in domain_paths:
                graph_out[p].add(paths[0])

        for m in MDLINK_RE.finditer(clean):
            target, skip = check_md_link(m.group(1), p, vault)
            if skip:
                continue
            if not target.exists():
                fail(f"{p.name} 本地链接失效：{m.group(1).strip()}")
            elif "附件" in target.parts:
                referenced_attachments.add(target)

    # 索引
    idx = domain / "00_索引.md"
    if idx.exists():
        text = strip_code(idx.read_text(encoding="utf-8"))
        order = []
        rows = list(INDEX_ROW_RE.finditer(text))
        for m in WIKILINK_RE.finditer(text):
            if m.group(1):
                continue
            target = link_target(m.group(2))
            if not target or target.startswith("#"):
                continue
            paths, _ = resolve(target, vault_index, vault)
            if len(paths) > 1:
                fail(f"索引链接歧义：[[{m.group(2)}]]")
                continue
            if not paths and resolve_attachment(target, attachment_index, vault):
                continue
            if not paths:
                fail(f"索引死链：[[{m.group(2)}]]")
                continue
            hit = next((x for x in paths if x in domain_paths), None)
            if hit and not rows:
                order.append(hit)
        num_by_path = {p: n for n, p in notes}
        for row in rows:
            paths, _ = resolve(link_target(row[2]), vault_index, vault)
            if len(paths) != 1 or paths[0] not in domain_paths:
                fail(f"索引行未唯一指向本域笔记：{row[2]}")
            else:
                hit = paths[0]
                order.append(hit)
                if num_by_path[hit] != int(row[1]):
                    fail(f"索引表序号不一致：{hit.name} 标为 {row[1]}，文件是 {num_by_path[hit]:02d}")
        missing = [p.name for _, p in notes if p not in order]
        if missing:
            fail(f"索引未覆盖：{missing}")
        elif order != [p for _, p in notes]:
            fail("索引顺序与文件名序号不一致")

        # 「阅读顺序」末号应等于当前最大序号（允许删笔记留空号）
        m = INDEX_ORDER_RE.search(text)
        if m:
            last = int(m.group(2))
            expected_last = max(nums)
            if last != expected_last:
                warn(f"索引「阅读顺序」末号是 {last:02d}，当前最大序号是 {expected_last:02d}")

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
    note_count = len([x for x in domain.glob("*.md") if x.name != "00_索引.md" and NOTE_RE.match(x.name)])
    print(f"笔记: {note_count}")
    for label, items in (("FAIL", fails), ("WARN", warns), ("INFO", infos)):
        print(f"{label}: {len(items)}")
        for msg in items:
            print(f"  - {msg}")
    print("\n结果:", "FAIL" if fails else ("WARN" if warns else "PASS"))


if __name__ == "__main__":
    sys.exit(main())
