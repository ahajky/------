#!/usr/bin/env python3
"""按产物契约检查一个单元目录是否合格。

用法：python3 check_note.py <单元目录>
退出码：0 全过；1 有 FAIL（应修到全过再交付）
"""
import json
import re
import sys
from pathlib import Path

REQUIRED_FM = ["course", "unit", "topic", "source", "pages", "coverage", "status"]
REQUIRED_SECTIONS = {
    "动机/问题": r"##\s*\d*\.?\s*[^\n]*(动机|解决的问题|为什么需要)",
    "跳跃点": r"##\s*\d*\.?\s*[^\n]*跳跃点",
    "补充/来源": r"##\s*\d*\.?\s*[^\n]*(补充|外部来源|参考文献)",
    "自测": r"##\s*\d*\.?\s*[^\n]*自测",
    "我的思考": r"##\s*\d*\.?\s*[^\n]*我的思考",
}
MARK_RE = re.compile(r"\[(P\d+|补充|推断|存疑)\]|冲突提示")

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


def main():
    if len(sys.argv) < 2:
        sys.exit("用法：python3 check_note.py <单元目录>")
    d = Path(sys.argv[1]).expanduser().resolve()
    note, quiz, mine = d / "note.md", d / "quiz.md", d / "mine.md"

    check(d.is_dir(), "单元目录存在", str(d))
    if not note.exists():
        check(False, "note.md 存在", "缺 note.md，无法继续")
        report()
        return
    text = note.read_text(encoding="utf-8")

    fm = read_fm(text)
    missing = [k for k in REQUIRED_FM if not fm.get(k)]
    check(not missing, "front-matter 字段齐全", f"缺：{', '.join(missing)}" if missing else "")

    cov = fm.get("coverage", "")
    check(("未覆盖" in cov or "不覆盖" in cov or "不含" in cov),
          "coverage 写明了未覆盖范围", cov[:60] or "空")

    for label, pat in REQUIRED_SECTIONS.items():
        check(re.search(pat, text) is not None, f"必备小节：{label}")

    marks = MARK_RE.findall(text)
    check(len(marks) >= 8, "来源标记 ≥ 8 处", f"实际 {len(marks)} 处")

    gaps = len(re.findall(r"^\|\s*J\d+", text, re.M))
    check(gaps >= 3, "跳跃点 ≥ 3 条", f"实际 {gaps} 条（按 | J1 表格行统计）")

    check(quiz.exists(), "quiz.md 存在")
    if quiz.exists():
        qtext = quiz.read_text(encoding="utf-8")
        nq = qtext.count("<details>")
        check(nq >= 5, "quiz 题数 ≥ 5", f"实际 {nq} 题")
        check("错题记录" in qtext, "quiz 含错题记录表")

    check(mine.exists(), "mine.md 存在")
    if mine.exists():
        mtext = mine.read_text(encoding="utf-8")
        check("agent 只读" in mtext, "mine.md 声明 agent 只读")
        check("owner: 人" in mtext, "mine.md owner 为「人」")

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
