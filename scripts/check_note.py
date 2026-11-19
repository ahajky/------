#!/usr/bin/env python3
"""按产物契约检查一个单元目录是否合格。

产物只有 note.md：正文独立成文，人的思考以 `[!mine]` 就地批注，
agent 的核对以 `[!check]` 紧随其后。

用法：python3 check_note.py <单元目录>
退出码：0 全过；1 有 FAIL（应修到全过再交付）
"""
import json
import re
import sys
from pathlib import Path

REQUIRED_FM = ["course", "unit", "topic", "source", "pages", "coverage", "status"]
REQUIRED_SECTIONS = {
    "动机/问题": r"##\s*\d*\.?\s*[^\n]*(动机|问题|为什么需要)",
    "跳跃点": r"##\s*\d*\.?\s*[^\n]*跳跃点",
    "补充/来源": r"##\s*\d*\.?\s*[^\n]*(补充|外部来源|参考文献)",
}
MARK_RE = re.compile(r"\[(P\d+|补充|推断|存疑)\]|冲突提示")
WORDING_RE = re.compile(r"课件|PPT|幻灯片|原页|本页", re.I)
ANNOTATION_RE = re.compile(r"^> \[!(mine|check)\][ \t]*(.*)$")

results = []


def check(ok, name, detail=""):
    results.append((ok, name, detail))


def read_fm(text):
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}
    fm = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.strip().startswith("#"):
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip()
    return fm


def strip_fenced_and_comments(text):
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    return re.sub(r"```.*?```", "", text, flags=re.S)


def annotation_blocks(lines):
    """返回 [(kind, start, end, title)]，end 为块后第一行。"""
    blocks = []
    i = 0
    while i < len(lines):
        m = ANNOTATION_RE.match(lines[i])
        if not m:
            i += 1
            continue
        start, kind, title = i, m.group(1), m.group(2)
        i += 1
        while i < len(lines) and lines[i].startswith(">"):
            if ANNOTATION_RE.match(lines[i]):
                break
            i += 1
        blocks.append((kind, start, i, title))
    return blocks


def body_without_annotations(lines):
    out, skip_until = [], 0
    for i, line in enumerate(lines):
        if i < skip_until:
            out.append("")
            continue
        m = ANNOTATION_RE.match(line)
        if m:
            j = i + 1
            while j < len(lines) and lines[j].startswith(">"):
                if ANNOTATION_RE.match(lines[j]):
                    break
                j += 1
            skip_until = j
            out.append("")
            continue
        out.append(line)
    return "\n".join(out)


def main():
    if len(sys.argv) < 2:
        sys.exit("用法：python3 check_note.py <单元目录>")
    d = Path(sys.argv[1]).expanduser().resolve()
    note = d / "note.md"

    check(d.is_dir(), "单元目录存在", str(d))
    if not note.exists():
        check(False, "note.md 存在", "缺 note.md，无法继续")
        report()
        return
    text = note.read_text(encoding="utf-8")
    clean = strip_fenced_and_comments(text)

    fm = read_fm(text)
    missing = [k for k in REQUIRED_FM if not fm.get(k)]
    check(not missing, "front-matter 字段齐全", f"缺：{', '.join(missing)}" if missing else "")

    cov = fm.get("coverage", "")
    check(("未覆盖" in cov or "不覆盖" in cov or "不含" in cov),
          "coverage 写明了未覆盖范围", cov[:60] or "空")

    fm_match = re.match(r"^---\n.*?\n---\n", clean, re.S)
    body = clean[fm_match.end():] if fm_match else clean
    lines = body.splitlines()

    for label, pat in REQUIRED_SECTIONS.items():
        check(re.search(pat, body) is not None, f"必备小节：{label}")

    marks = MARK_RE.findall(body)
    check(len(marks) >= 8, "来源标记 ≥ 8 处", f"实际 {len(marks)} 处")

    gaps = len(re.findall(r"^\|\s*J\d+", body, re.M))
    check(gaps >= 3, "跳跃点 ≥ 3 条", f"实际 {gaps} 条（按 | J1 表格行统计）")

    prose = body_without_annotations(lines)
    hits = [(i + 1, line.strip()) for i, line in enumerate(prose.splitlines())
            if WORDING_RE.search(line)]
    check(not hits, "正文无课件口吻",
          "；".join(f"L{n}: {s[:40]}" for n, s in hits[:3]) if hits else "")

    legacy = re.findall(r"\]\((?:\./)?(?:quiz|mine)\.md\)", body)
    check(not legacy, "不引用旧的 quiz.md / mine.md", f"仍有 {len(legacy)} 处链接" if legacy else "")

    blocks = annotation_blocks(lines)
    checks = [b for b in blocks if b[0] == "check"]
    orphan = []
    for kind, start, _, _ in checks:
        prev = [b for b in blocks if b[2] <= start]
        if not prev or prev[-1][0] != "mine":
            orphan.append(start + 1)
            continue
        between = lines[prev[-1][2]:start]
        if any(line.strip() for line in between):
            orphan.append(start + 1)
    check(not orphan, "[!check] 紧跟对应的 [!mine]",
          f"孤立核对块行号：{orphan}" if orphan else "")

    hist = d / ".history"
    if hist.exists():
        check(True, "有 .history 备份目录（重生成前已备份）")

    # 附带：源文件是否漂移（有 manifest 才查）
    manifest = d.parent / "_manifest.json"
    if manifest.exists():
        try:
            mf = json.loads(manifest.read_text(encoding="utf-8"))
            unit = fm.get("unit")
            drift = check_drift(mf, d.parent, unit)
            if drift is not None:
                check(not drift, "源文件未漂移", "源文件 hash 变了 → 该重生成" if drift else "")
        except Exception as e:  # noqa: BLE001
            check(False, "_manifest.json 可解析", str(e))

    report()


def check_drift(mf, vault, unit_id):
    import hashlib

    for u in mf.get("units", []):
        if u.get("id") != unit_id:
            continue
        src = u.get("source")
        if not src:
            return None
        p = Path(src)
        if not p.is_absolute():
            p = vault / p
        if not p.exists():
            return None
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        return h != u.get("source_hash")
    return None


def report():
    fails = [r for r in results if not r[0]]
    for ok, name, detail in results:
        line = ("✓ " if ok else "✗ ") + name
        if detail:
            line += f" — {detail}"
        print(line)
    print()
    if fails:
        print(f"FAIL：{len(fails)} 项需要修")
        sys.exit(1)
    print(f"PASS：{len(results)} 项全过")


if __name__ == "__main__":
    main()
