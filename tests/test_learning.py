"""用隔离副本验证定位、保护、重排和迁移的写入边界。"""

import contextlib
import io
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_kb_scripts import CHECK, IMPORT, RENUM, ROOT, indexed_domain, note, run, write

sys.path.insert(0, str(ROOT / "scripts"))
import kb_import
import kb_renumber
from kb_guard import check_thoughts
from kb_io import Changes

GUARD = ROOT / "scripts/kb_guard.py"
SEARCH = ROOT / "scripts/kb_search.py"


def snapshot(root):
    return {p.relative_to(root): p.read_bytes() if p.is_file() else None for p in root.rglob("*")}


class VaultTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.d = indexed_domain(self.root)
        self.vault = self.d.parent
        self.a = self.d / "01_A.md"
        self.b = self.d / "02_B.md"
        self.idx = self.d / "00_索引.md"
        self.candidate = self.root / "candidate" / self.idx.name
        note(self.a, "# A\n\n## 条件\n\n例子\n", aliases=["主题甲"])
        note(self.b, "# B\n\n[[主题甲]]\n")
        write(self.idx, "| 01 | [[01_A]] |\n| 02 | [[02_B]] |\n")
        write(self.candidate, "| 02 | [[02_B]] |\n| 01 | [[主题甲]] |\n\n相关 [[02_B]]\n")
        self.reorder = (RENUM, self.d, "--vault", self.vault, "--index", self.candidate)

    def blocked(self, *cmd):
        before = snapshot(self.root)
        res = run(*cmd)
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("FAIL", res.stdout)
        self.assertNotIn("Traceback", res.stderr)
        self.assertEqual(snapshot(self.root), before)
        return res.stdout

    def record(self, path, line, text, *args, blocked=False):
        before = snapshot(self.root)
        res = subprocess.run(
            [sys.executable, GUARD, path, "--add-after", str(line), *args],
            input=text,
            text=True,
            capture_output=True,
        )
        self.assertEqual(res.returncode, int(blocked), res.stdout + res.stderr)
        if blocked:
            self.assertIn("FAIL", res.stdout)
        if blocked or "--apply" not in args:
            self.assertEqual(snapshot(self.root), before)
        return res.stdout

    def test_confirm_one_thought_and_protect_it_afterwards(self):
        original = "# 例\n\n输入\n\n> 💭 之前的想法\n> 🔍 已核对\n\n验收\n\n结尾\n"
        write(self.a, original)
        raw = "我会先检查输入。\n\n它可能没有结论。"
        preview = self.record(self.a, 8, raw)
        block = "> 💭 我会先检查输入。\n>\n> 它可能没有结论。\n"
        self.assertIn(block, preview)
        self.assertIn("验收", preview)
        key = re.search(r"--expect (\w+)", preview)[1]
        self.record(self.a, 8, raw, "--apply", blocked=True)
        self.record(self.a, 8, raw, "--expect", key, "--apply")
        self.assertEqual(self.a.read_text(), original.replace("验收\n", "验收\n\n" + block))
        self.record(self.a, 14, raw, blocked=True)
        draft = self.root / self.a.name
        write(draft, original)
        self.blocked(GUARD, self.a, draft, "--apply")
        write(draft, self.a.read_text().replace("可能", "肯定"))
        self.blocked(GUARD, self.a, draft, "--apply")

    def test_preview_binds_note_line_text_and_original(self):
        write(self.a, "第一段\n\n第二段\n")
        write(self.b, self.a.read_text())
        key = re.search(r"--expect (\w+)", self.record(self.a, 1, "判断"))[1]
        for path, line, text in ((self.b, 1, "判断"), (self.a, 3, "判断"), (self.a, 1, "新判断")):
            self.record(path, line, text, "--expect", key, "--apply", blocked=True)
        write(self.a, self.a.read_text() + "编辑器的新内容\n")
        self.record(self.a, 1, "判断", "--expect", key, "--apply", blocked=True)

    def test_block_unsafe_insertions(self):
        self.record(self.a, 2, "属性里", blocked=True)
        self.record(self.idx, 2, "索引里", blocked=True)
        write(self.a, "正文\n\n> 💭 旧想法\n> 续行\n\n~~~\n代码\n\n~~~\n\n结尾\n")
        for line in (0, 1, 3, 7, 12):
            self.record(self.a, line, "经验", blocked=True)
        for raw in (" ", "新想法\n> 💭 第二条", "新想法\n🔍 核对", "旧想法\n续行"):
            self.record(self.a, 11, raw, blocked=True)

    def test_existing_guard_still_rejects_unapproved_addition(self):
        candidate = self.root / self.a.name
        write(candidate, self.a.read_text() + "\n> 💭 未确认\n")
        self.blocked(GUARD, self.a, candidate, "--apply")
        self.blocked(GUARD, self.a, candidate, "--add-after", "1", "--apply")

    def test_guard_content_order_and_location(self):
        first = "> 💭 疑问\n>\n> 还有一行\n"
        second = " >💭 另一个\n"
        before = "# A\n\n段落\n" + first + second + "\n## B\n"
        for edited in (
            before.replace("还有一行", "修改"),
            before.replace(">\n", ""),
            before.replace(first, ""),
            before + first,
            before.replace(first + second, second + first),
            before.replace(first, "") + first,
            before.replace("段落", "段落变了"),
            before.replace("# A", "# X"),
            before.replace("\n", "\r\n"),
            before.replace(first, "正文\n" + first),
        ):
            with self.subTest(edited=edited), self.assertRaises(ValueError):
                check_thoughts(before, edited, "例")
        check_thoughts(before, "开头增加一段\n\n" + before, "例")

    def test_guard_compares_files_and_allows_agent_reply(self):
        body = "# A\n\n> 💭 我的判断\n> 🔍 待核实\n> 🧩 原稿\n"
        write(self.a, body)
        draft = self.root / self.a.name
        write(draft, body.replace("我的", "他的"))
        self.blocked(GUARD, self.a, draft, "--apply")
        write(draft, body.replace("待核实", "已核实").replace("原稿", "新稿") + "\n~~~\n> 💭 示例\n~~~\n")
        self.assertEqual(run(GUARD, self.a, draft).returncode, 0)
        self.assertEqual(self.a.read_text(), body)
        self.assertEqual(run(GUARD, self.a, draft, "--apply").returncode, 0)
        self.assertEqual(self.a.read_bytes(), draft.read_bytes())

    def test_guard_directory_catches_deleted_or_moved_notes(self):
        write(self.a, "> 💭 原文\n")
        self.blocked(GUARD, self.d, self.candidate.parent)
        write(self.candidate.parent / self.b.name, self.a.read_text())
        self.blocked(GUARD, self.d, self.candidate.parent)

    def test_search_alias_heading_content_and_exclusions(self):
        write(self.b, "---\naliases:\n  - 另称\n---\n# B\n\n例子和 `行内示例`\n")
        for folder in ("产出", "外部参考", "附件", "_kb/历史", ".trash"):
            write(self.d / folder / "03_例子.md", "例子")
        before = snapshot(self.root)
        for query in ("主题甲", "另称", "条件", "例子"):
            out = run(SEARCH, self.vault, query)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("域/", out.stdout)
            self.assertNotIn("03_例子", out.stdout)
        self.assertIn("未命中", run(SEARCH, self.vault, "行内示例").stdout)
        self.assertEqual(before, snapshot(self.root))

    def test_alias_conflict_and_excluded_areas(self):
        note(self.d / "产出/03_C.md", "# C", aliases=["主题甲"])
        self.assertEqual(run(CHECK, self.d).returncode, 0)
        note(self.vault / "另域/03_C.md", "# C", aliases=["主题甲"])
        self.assertIn("重名", self.blocked(CHECK, self.d))
        self.blocked(*self.reorder, "--apply")

    def test_cross_domain_preview_and_apply(self):
        other = indexed_domain(self.root, "上级/乙")
        write(other / self.idx.name, "| 01 | [[01_C]] |\n\n另见 [[域/01_A]]\n")
        c = other / "01_C.md"
        note(c, "# C\n![[域/01_A.md#条件|显示]] [[主题甲]] [甲](../../域/01_A.md#条件)\n")
        queue = self.vault / "_kb/待学习.md"
        write(queue, "- [ ] [[01_A]]\n")
        self.assertIn("--update-backlinks", self.blocked(*self.reorder, "--apply"))
        before = snapshot(self.root)
        cmd = (*self.reorder, "--update-backlinks")
        preview = run(*cmd)
        self.assertEqual(preview.returncode, 0, preview.stdout + preview.stderr)
        self.assertIn("+![[域/02_A.md#条件|显示]]", preview.stdout)
        self.assertEqual(snapshot(self.root), before)
        key = re.search(r"--expect (\w+)", preview.stdout)[1]
        self.blocked(*cmd, "--apply", "--expect", "wrong")
        res = run(*cmd, "--apply", "--expect", key)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("![[域/02_A.md#条件|显示]] [[主题甲]] [甲](../../域/02_A.md#条件)", c.read_text())
        self.assertIn("[[02_A]]", queue.read_text())
        self.assertIn("| 02 | [[主题甲]]", self.idx.read_text())
        for d in (self.d, other):
            result = run(CHECK, d, "--vault", self.vault)
            self.assertIn("结果: PASS", result.stdout, result.stderr)
        self.assertIn("变更 0 个文件", run(RENUM, self.d, "--vault", self.vault).stdout)

    def test_renumber_blocks_thought_link_even_with_rename_permission(self):
        note(self.a, "# A\n> 💭 见 [[02_B]]\n", aliases=["主题甲"])
        self.assertIn("💭", self.blocked(*self.reorder, "--apply", "--allow-thought-rename"))

    def test_whole_note_rename_needs_specific_permission(self):
        note(self.b, "# B\n> 💭 我写的\n")
        original = self.b.read_bytes()
        self.assertIn("--allow-thought-rename", self.blocked(*self.reorder, "--apply"))
        self.assertEqual(run(*self.reorder, "--allow-thought-rename", "--apply").returncode, 0)
        self.assertEqual((self.d / "01_B.md").read_bytes(), original)

    def test_renumber_rejects_duplicate_and_missing_rows(self):
        for rows in ("| 01 | [[02_B]] |\n" * 2, "| 01 | [[02_B]] |\n", "| 01 | [[99_无]] |"):
            write(self.candidate, rows)
            self.blocked(*self.reorder, "--apply")

    def test_target_alias_conflict(self):
        note(self.vault / "另域/01_C.md", "# C", aliases=["02_A"])
        self.assertIn("冲突", self.blocked(*self.reorder, "--apply"))

    def inject_failure(self, script, args):
        create = Changes.create
        before = snapshot(self.root)

        def fail_on_index(tx, path, data):
            create(tx, path, data)
            if path.name == self.idx.name:
                raise OSError("模拟写入失败")

        with (
            patch.object(sys, "argv", [str(a) for a in args]),
            patch.object(Changes, "create", fail_on_index),
        ):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(script.main(), 1)
        self.assertIn("模拟写入失败", out.getvalue())
        self.assertEqual(snapshot(self.root), before)

    def test_failed_renumber_restores_files(self):
        self.inject_failure(kb_renumber, (*self.reorder, "--apply"))

    def test_failed_import_restores_history_assets_and_project(self):
        src = self.root / "课程"
        write(src / "课程笔记/T01_甲/note.md", "# 甲\n")
        write(src / "课程笔记/T01_甲/assets/a.png", "asset")
        write(src / "project/readme.md", "project")
        write(src / "课件/1.pdf", "slides")
        self.inject_failure(kb_import, (IMPORT, src, self.vault / "新域", "--apply"))

    def test_import_rejects_protected_source(self):
        src = self.root / "课程"
        write(src / "课程笔记/T01_甲/note.md", "# 甲\n> 💭 一句话\n")
        self.assertIn("💭", self.blocked(IMPORT, src, self.vault / "新域", "--apply"))

    def test_pilot_fusion_revises_one_reply_in_place(self):
        pilot = ROOT / "pilot/示例领域"
        copy = self.vault / "示例领域"
        shutil.copytree(pilot, copy)
        path = copy / "01_示例概念.md"
        draft = self.root / path.name
        before = path.read_text(encoding="utf-8")
        revised = re.sub(
            r"^> 🧩 .+$", "> 🧩 你说的是算法内部选句。输入为全文时，选句属于变换。", before, flags=re.M
        )
        write(draft, revised)
        self.assertEqual(run(GUARD, path, draft, "--apply").returncode, 0)
        self.assertEqual(path.read_text(), revised)
        self.assertEqual(revised.count("> 🧩"), 1)
        self.assertEqual(run(GUARD, pilot, copy).returncode, 0)
        self.assertIn("结果: PASS", run(CHECK, copy, "--vault", self.vault).stdout)

    def test_lazy_continuation_and_nested_quote_are_protected(self):
        for original in ("> 💭 想法\n我的续行\n", "> > 💭 想法\n> > 我的续行\n"):
            with self.assertRaises(ValueError):
                check_thoughts(original, original.replace("续行", "改动"), "例")

    def test_duplicate_numbers_and_conflicting_destination(self):
        note(self.d / "02_C.md", "# 冲突")
        self.assertIn("序号重复", self.blocked(*self.reorder, "--apply"))
        (self.d / "02_C.md").unlink()
        (self.d / "02_A.md").mkdir()
        self.assertIn("目标已存在", self.blocked(*self.reorder, "--apply"))

    def test_duplicate_foreign_alias_requires_explicit_path(self):
        for name in ("甲", "乙"):
            note(self.vault / name / f"01_{name}.md", "# 目标", aliases=["同名"])
        note(self.b, "[[同名]]\n")
        self.assertIn("歧义", self.blocked(CHECK, self.d))
        note(self.b, "[[甲/01_甲#目标|同名]]\n")
        self.assertIn("结果: PASS", run(CHECK, self.d).stdout)

    def test_stale_preview_is_rejected_after_edit(self):
        preview = run(*self.reorder)
        key = re.search(r"--expect (\w+)", preview.stdout)[1]
        write(self.b, self.b.read_text() + "\n编辑器的新内容\n")
        self.assertIn("预览不一致", self.blocked(*self.reorder, "--apply", "--expect", key))

    def test_attachments_and_code_stay_unchanged(self):
        body = "![[01_A.png|300]]\n\n~~~md\n![[01_A]]\n~~~\n\n[[01_A#条件|甲]]\n"
        note(self.b, body)
        write(self.d / "附件/01_A.png", "png")
        self.assertEqual(run(*self.reorder, "--apply").returncode, 0)
        self.assertIn(body.replace("01_A#条件", "02_A#条件"), (self.d / "01_B.md").read_text())
