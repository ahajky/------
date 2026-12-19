#!/usr/bin/env python3
"""按索引顺序重编号。只预览，--apply 才执行。跨域反链和含批注的文件改名须单独确认。"""

import argparse
import difflib
import hashlib
import re
import shutil
import sys
import uuid
from pathlib import Path
from urllib.parse import unquote

from kb_check import (
    CODE_RE,
    INDEX_ORDER_RE,
    INDEX_ROW_RE,
    MDLINK_RE,
    NOTE_RE,
    WIKILINK_RE,
    build_vault_index,
    check_md_link,
    find_vault,
    link_target,
    managed_markdown,
    resolve,
    strip_code,
)
from kb_guard import check_thoughts, thoughts
from kb_io import Changes, ensure_free


def index_order(text, notes, index, vault):
    text = strip_code(text)
    rows = list(INDEX_ROW_RE.finditer(text))
    links = rows or [m for m in WIKILINK_RE.finditer(text) if not m[1]]
    order = []
    for m in links:
        paths, _ = resolve(link_target(m[2]), index, vault)
        if len(paths) != 1 or paths[0] not in notes:
            if rows:
                raise ValueError(f"索引行目标失效、歧义或非本域：{m[2]}")
            continue
        if paths[0] in order:
            raise ValueError(f"索引重复：{m[2]}")
        order.append(paths[0])
    missing = sorted(notes - set(order))
    if missing:
        print("WARN: 索引未覆盖", "、".join(p.name for p in missing))
    return order + missing, bool(missing)


def rewrite(text, path, mapping, index, vault, is_index):
    def wiki(m):
        target = link_target(m[2]).split("#", 1)[0].strip()
        paths, _ = resolve(target, index, vault)
        if not paths or not any(p in mapping for p in paths):
            return m[0]
        if len(paths) != 1:
            raise ValueError(f"{path} 链接歧义：{target}")
        old = paths[0]
        if target.split("/")[-1] not in (old.stem, old.name):
            return m[0]  # 保持稳定别名
        folder, sep, filename = target.rpartition("/")
        new_name = mapping[old].name if filename == old.name else mapping[old].stem
        return m[0].replace(target, folder + sep + new_name, 1)

    def markdown(m):
        old, skip = check_md_link(m[1], path, vault)
        if skip or old not in mapping or old == mapping[old]:
            return m[0]
        # 保留相对路径、URL 转义、标题和锚点，只替换末段序号。
        raw = m[1]
        url = raw.split("#", 1)[0]
        url = re.sub(r'\s+["\'].*$', "", url)
        filename = url.rsplit("/", 1)[-1].lstrip("< ")
        prefix = re.match(r"(?:\d|%3\d){2,3}", filename)
        if not prefix or not unquote(filename).startswith(old.name):
            raise ValueError(f"无法安全改写 Markdown 链接：{path} {raw}")
        pos = m.start(1) - m.start() + url.rindex(filename)
        return m[0][:pos] + mapping[old].name.split("_", 1)[0] + m[0][pos + prefix.end() :]

    def row(m):
        paths, _ = resolve(link_target(m[2]), index, vault)
        if len(paths) != 1 or paths[0] not in mapping:
            raise ValueError(f"无法确定索引行：{m[2]}")
        return m[0].replace(m[1], mapping[paths[0]].name.split("_", 1)[0], 1)

    def segment(value):
        if is_index:
            value = INDEX_ROW_RE.sub(row, value)
            value = INDEX_ORDER_RE.sub(
                lambda m: m[0][: m.start(1) - m.start()] + f"01 → {len(mapping):02d}", value
            )
        return MDLINK_RE.sub(markdown, WIKILINK_RE.sub(wiki, value))

    parts, start = [], 0
    for code in CODE_RE.finditer(text):
        parts.extend((segment(text[start : code.start()]), code[0]))
        start = code.end()
    parts.append(segment(text[start:]))
    return "".join(parts)


def plan(domain, vault, args):
    if not domain.is_relative_to(vault):
        raise ValueError("领域必须位于库内")
    idx = domain / "00_索引.md"
    notes = {p for p in domain.glob("*.md") if p != idx and NOTE_RE.match(p.name) and p.is_file()}
    if not notes or not idx.is_file() or len(notes) > 999:
        raise ValueError("需要 00_索引.md 和 1–999 篇编号笔记")
    if any(p.is_symlink() for p in notes | {idx}):
        raise ValueError("拒绝处理符号链接")
    nums = [int(NOTE_RE.match(p.name)[1]) for p in notes]
    if len(nums) != len(set(nums)):
        raise ValueError("原序号重复，请先核对冲突")
    index = build_vault_index(vault)
    original = idx.read_bytes().decode()
    candidate = args.index.read_bytes().decode() if args.index else original
    order, missing = index_order(candidate, notes, index, vault)
    mapping = {p: p.with_name(f"{n:02d}_{NOTE_RE.match(p.name)[2]}.md") for n, p in enumerate(order, 1)}
    moved = {p for p in mapping if mapping[p] != p}
    if missing and (moved or candidate != original):
        raise ValueError("请先补齐索引，再重排")
    for p, dest in mapping.items():
        if dest not in notes:
            ensure_free(dest)
        if any(
            other != p and (other not in moved or other.stem != dest.stem)
            for other in index.get(dest.stem, [])
        ):
            raise ValueError(f"目标与库中笔记或别名冲突：{dest.name}")
        if len(index.get(p.stem, [])) > 1:
            raise ValueError(f"原名歧义：{p.name}")
        print(f"  {p.name} -> {dest.name}")

    sources = notes | {idx}
    if moved:
        sources.update(p for p in managed_markdown(vault) if NOTE_RE.match(p.name))
        for name in ("状态", "路径", "待学习"):
            path = vault / "_kb" / f"{name}.md"
            if path.is_file() and not path.is_symlink() and not path.parent.is_symlink():
                sources.add(path)
    changes, conflicts = {}, []
    for path in sorted(sources):
        before = original if path == idx else path.read_bytes().decode()
        after = rewrite(candidate if path == idx else before, path, mapping, index, vault, path == idx)
        dest = mapping.get(path, path)
        if path == dest and before == after:
            continue
        label = path.relative_to(vault).as_posix()
        if path not in notes and path != idx and not args.update_backlinks:
            conflicts.append(f"跨域或 _kb 引用 {label}，需 --update-backlinks")
        if dest != path and thoughts(before) and not args.allow_thought_rename:
            conflicts.append(f"{label} 含 💭，整篇改名需 --allow-thought-rename")
        check_thoughts(before, after, label)
        changes[path] = dest, before.encode(), after.encode()
        if before != after:
            print(
                "\n".join(
                    difflib.unified_diff(
                        before.splitlines(),
                        after.splitlines(),
                        label,
                        dest.relative_to(vault).as_posix(),
                        n=1,
                        lineterm="",
                    )
                )
            )
    if conflicts:
        raise ValueError("\n".join(conflicts))
    return changes


def apply_changes(changes):
    backups = []
    with Changes() as tx:
        for path, (_, before, _) in changes.items():
            if path.is_symlink() or path.read_bytes() != before:
                raise ValueError(f"文件已变更：{path}")
            backup = path.with_name(f".kb-{uuid.uuid4().hex}.bak")
            tx.move(path, backup)
            backups.append(backup)
        for backup, (dest, _, data) in zip(backups, changes.values()):
            tx.create(dest, data)
            shutil.copymode(backup, dest)
        for dest, _, data in changes.values():
            if dest.read_bytes() != data:
                raise OSError(f"写后校验失败：{dest}")
    for backup in backups:
        try:
            backup.unlink()
        except OSError:
            print(f"WARN: 已完成，临时备份未清理：{backup}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("domain", type=Path)
    ap.add_argument("--vault", type=Path)
    ap.add_argument("--index", type=Path, help="库外的候选索引，不必预先修改原件")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument(
        "--update-backlinks", action="store_true", help="同步其他域及当前状态、路径、待学习中的引用"
    )
    ap.add_argument(
        "--allow-thought-rename", action="store_true", help="允许含 💭 的文件整体改序号，仍保护块与位置"
    )
    ap.add_argument("--expect", help="校验预览编号，防止确认后计划变化")
    args = ap.parse_args()
    domain = args.domain.expanduser().resolve()
    vault = args.vault.expanduser().resolve() if args.vault else find_vault(domain)
    try:
        changes = plan(domain, vault, args)
        digest = hashlib.sha256()
        for p, (dest, before, after) in changes.items():
            for value in (str(p).encode(), str(dest).encode(), before, after):
                digest.update(len(value).to_bytes(8, "big") + value)
        key = digest.hexdigest()[:16]
        print(f"变更 {len(changes)} 个文件，预览编号 {key}")
        if args.expect and args.expect != key:
            raise ValueError("与确认的预览不一致，请重新预览")
        if args.apply:
            apply_changes(changes)
            print("完成")
        else:
            print(f"dry-run；确认后加 --expect {key} --apply")
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"FAIL: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
