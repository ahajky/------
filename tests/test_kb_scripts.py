"""P0 回归用例：脚本在真实结构边界上的行为。

运行：python3 -m unittest discover -s tests -v
"""

import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "scripts" / "kb_check.py"
RENUM = ROOT / "scripts" / "kb_renumber.py"
IMPORT = ROOT / "scripts" / "kb_import.py"


def run(script, *args):
    return subprocess.run(
        [sys.executable, str(script), *[str(a) for a in args]],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")


def note(path, body, *, aliases=None, status="草稿", understanding="未对话", updated="2026-11-28"):
    lines = ["---"]
    if aliases is not None:
        lines.append("aliases: [" + ", ".join(f'"{a}"' for a in aliases) + "]")
    lines += [f"status: {status}", f"understanding: {understanding}", f"updated: {updated}", "---", ""]
    write(path, "\n".join(lines) + textwrap.dedent(body).lstrip("\n"))


def indexed_domain(root, name="域"):
    d = root / "vault" / name
    for sub in ("附件", "外部参考", "产出"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    return d


class RenumberTests(unittest.TestCase):
    def test_only_notes_and_index_are_rewritten(self):
        with tempfile.TemporaryDirectory() as td:
            d = indexed_domain(Path(td))
            write(
                d / "00_索引.md",
                """
                # 域 · 索引

                > **阅读顺序**：01 → 02。

                | # | 笔记 | 一句话 | 状态 |
                |---|---|---|---|
                | 03 | [[03_C]] | C | 草稿 |
                | 01 | [[01_A]] | A | 草稿 |
                | 02 | [[02_B]] | B | 草稿 |
                """,
            )
            note(
                d / "01_A.md",
                """
                # A

                ```
                [[01_A]]
                ```

                行内 `[[01_A]]` 示例。

                ![[01_A]]

                [A](01_A.md)

                正常链接 [[02_B]]。
                """,
            )
            note(d / "02_B.md", "# B\n\n见 [[01_A]]。\n")
            note(d / "03_C.md", "# C\n")
            write(d / "外部参考/网页/ref.md", "# 参考\n\n见 [[01_A]]。\n")
            write(d / "_kb/历史/old.md", "# 旧备份\n\n见 [[01_A]]。\n")
            write(d / "产出/out.md", "# 产出\n\n见 [[01_A]]。\n")
            write(d / "附件/01_A.png", "x")

            before_ext = (d / "外部参考/网页/ref.md").read_text(encoding="utf-8")
            before_hist = (d / "_kb/历史/old.md").read_text(encoding="utf-8")
            before_out = (d / "产出/out.md").read_text(encoding="utf-8")

            res = run(RENUM, d, "--apply")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertNotIn("Traceback", res.stderr)

            # 只改了域根笔记与索引：外部参考/历史/产出原样
            self.assertEqual((d / "外部参考/网页/ref.md").read_text(encoding="utf-8"), before_ext)
            self.assertEqual((d / "_kb/历史/old.md").read_text(encoding="utf-8"), before_hist)
            self.assertEqual((d / "产出/out.md").read_text(encoding="utf-8"), before_out)

            # 新序号：C=01, A=02, B=03
            a = (d / "02_A.md").read_text(encoding="utf-8")
            self.assertIn("![[02_A]]", a)  # 确认指向笔记的嵌入跟随改名
            self.assertEqual(a.count("[[01_A]]"), 2)  # 代码块/行内代码里的旧链接不动
            self.assertIn("[A](02_A.md)", a)
            self.assertIn("[[03_B]]", a)  # 正常笔记链接被改写

            idx = (d / "00_索引.md").read_text(encoding="utf-8")
            self.assertIn("> **阅读顺序**：01 → 03。", idx)
            self.assertIn("| 01 | [[01_C]] |", idx)
            self.assertIn("| 02 | [[02_A]] |", idx)
            self.assertIn("| 03 | [[03_B]] |", idx)
            self.assertNotIn("| 03 | [[03_C]] |", idx)

            b = (d / "03_B.md").read_text(encoding="utf-8")
            self.assertIn("[[02_A]]", b)

    def test_missing_index_row_does_not_crash(self):
        with tempfile.TemporaryDirectory() as td:
            d = indexed_domain(Path(td))
            write(
                d / "00_索引.md",
                """
                # 域

                | # | 笔记 | 一句话 | 状态 |
                |---|---|---|---|
                | 01 | [[01_A]] | A | 草稿 |
                """,
            )
            note(d / "01_A.md", "# A\n")
            note(d / "02_B.md", "# B\n")

            res = run(RENUM, d, "--apply")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertNotIn("Traceback", res.stderr)
            self.assertIn("索引未覆盖", res.stdout)
            self.assertTrue((d / "01_A.md").exists())
            self.assertTrue((d / "02_B.md").exists())


class CheckTests(unittest.TestCase):
    def test_attachment_embeds_are_not_dead_links(self):
        with tempfile.TemporaryDirectory() as td:
            d = indexed_domain(Path(td))
            write(
                d / "00_索引.md",
                """
                # 域

                | # | 笔记 | 一句话 | 状态 |
                |---|---|---|---|
                | 01 | [[01_A]] | A | 草稿 |
                """,
            )
            note(d / "01_A.md", "# A\n\n![[img.png]]\n\n![[img.png|300]]\n")
            write(d / "附件/img.png", "x")

            res = run(CHECK, d, "--vault", d.parent)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertNotIn("死链", res.stdout)
            self.assertNotIn("未被引用的附件", res.stdout)

    def test_frontmatter_comments_are_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            d = indexed_domain(Path(td))
            write(
                d / "00_索引.md",
                """
                # 域

                | # | 笔记 | 一句话 | 状态 |
                |---|---|---|---|
                | 01 | [[01_A]] | A | 草稿 |
                """,
            )
            write(
                d / "01_A.md",
                """
                ---
                aliases: [示例]        # 可选，短标题
                status: 草稿              # 草稿 | 稳定 | 待重写
                understanding: 未对话      # 未对话 | 已提问 | 能复述 | 能迁移
                updated: 2026-11-29
                ---
                # A
                """,
            )

            res = run(CHECK, d, "--vault", d.parent)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertNotIn("status 非法", res.stdout)
            self.assertNotIn("understanding 非法", res.stdout)

    def test_index_dead_link_is_reported(self):
        with tempfile.TemporaryDirectory() as td:
            d = indexed_domain(Path(td))
            write(
                d / "00_索引.md",
                """
                # 域

                | # | 笔记 | 一句话 | 状态 |
                |---|---|---|---|
                | 01 | [[01_A]] | A | 草稿 |
                | 99 | [[99_不存在]] | 笔误 | 草稿 |
                """,
            )
            note(d / "01_A.md", "# A\n")

            res = run(CHECK, d, "--vault", d.parent)
            self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("索引死链", res.stdout)

    def test_grouped_domain_finds_vault_root(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            d = indexed_domain(root, "分组/域")
            (root / "vault" / ".obsidian").mkdir(parents=True)
            note(root / "vault" / "顶层.md", "# 顶层\n")
            write(
                d / "00_索引.md",
                """
                # 域

                | # | 笔记 | 一句话 | 状态 |
                |---|---|---|---|
                | 01 | [[01_A]] | A | 草稿 |
                """,
            )
            note(d / "01_A.md", "# A\n\n见 [[顶层]]。\n")

            res = run(CHECK, d)  # 故意不传 --vault
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertNotIn("死链", res.stdout)

    def test_three_digit_note_count(self):
        with tempfile.TemporaryDirectory() as td:
            d = indexed_domain(Path(td))
            write(
                d / "00_索引.md",
                """
                # 域

                | # | 笔记 | 一句话 | 状态 |
                |---|---|---|---|
                | 01 | [[01_A]] | A | 草稿 |
                | 100 | [[100_Z]] | Z | 草稿 |
                """,
            )
            note(d / "01_A.md", "# A\n")
            note(d / "100_Z.md", "# Z\n")

            res = run(CHECK, d, "--vault", d.parent)
            self.assertIn("笔记: 2", res.stdout)

    def test_output_folder_is_not_checked(self):
        with tempfile.TemporaryDirectory() as td:
            d = indexed_domain(Path(td))
            write(
                d / "00_索引.md",
                """
                # 域

                | # | 笔记 | 一句话 | 状态 |
                |---|---|---|---|
                | 01 | [[01_A]] | A | 草稿 |
                """,
            )
            note(d / "01_A.md", "# A\n")
            # 产出里的编号、缺 front-matter、死链都不应影响笔记检查
            write(d / "产出/课程项目/00_报告.md", "# 报告\n\n[[不存在的链接]]\n")

            res = run(CHECK, d, "--vault", d.parent)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertNotIn("死链", res.stdout)

    def test_index_table_numbers_must_match_files(self):
        with tempfile.TemporaryDirectory() as td:
            d = indexed_domain(Path(td))
            write(
                d / "00_索引.md",
                """
                # 域

                | # | 笔记 | 一句话 | 状态 |
                |---|---|---|---|
                | 02 | [[01_A]] | A | 草稿 |
                | 01 | [[02_B]] | B | 草稿 |
                """,
            )
            note(d / "01_A.md", "# A\n\n见 [[02_B]]。\n")
            note(d / "02_B.md", "# B\n\n见 [[01_A]]。\n")

            res = run(CHECK, d, "--vault", d.parent)
            self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("索引表序号不一致", res.stdout)

    def test_anchors_markdown_titles_and_inline_code(self):
        with tempfile.TemporaryDirectory() as td:
            d = indexed_domain(Path(td))
            write(
                d / "00_索引.md",
                """
                # 域

                | # | 笔记 | 一句话 | 状态 |
                |---|---|---|---|
                | 01 | [[01_A]] | A | 草稿 |
                | 02 | [[02_B]] | B | 草稿 |
                """,
            )
            note(
                d / "01_A.md",
                """
                # A

                ## 小节

                回到 [[#小节]]。

                去 B：[带锚点](02_B.md#sec)、[带标题](02_B.md "B 篇")。

                行内 `` `[[不存在的示例]]` `` 不算链接。
                """,
            )
            note(d / "02_B.md", "# B\n\n## sec\n\n见 [[01_A]]。\n")

            res = run(CHECK, d, "--vault", d.parent)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertNotIn("死链", res.stdout)
            self.assertNotIn("本地链接失效", res.stdout)


class ImportTests(unittest.TestCase):
    def _course(self, root):
        src = root / "课程"
        write(
            src / "课程笔记/T01_Intro/note.md",
            """
            ---
            status: draft
            ---
            # 第一讲

            > **一句话**：第一讲。

            ![](assets/foo.png)
            """,
        )
        write(src / "课程笔记/T01_Intro/assets/foo.png", "new")
        write(src / "课件/lec1.pptx", "ppt")
        return src

    def test_import_reads_frontmatter_comments(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "课程"
            write(
                src / "课程笔记/T01_Intro/note.md",
                """
                ---
                status: stable      # 已定稿
                ---
                # 一

                > **一句话**：一。
                """,
            )
            res = run(IMPORT, src, root / "Learning/域", "--today", "2026-11-29", "--apply")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            text = (root / "Learning/域/01_Intro.md").read_text(encoding="utf-8")
            self.assertIn("status: 稳定", text)

    def test_successful_import_creates_domain(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = self._course(root)
            dst = root / "Learning/图像域"

            res = run(IMPORT, src, dst, "--today", "2026-11-28", "--apply")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertTrue((dst / "01_Intro.md").exists())
            self.assertTrue((dst / "00_索引.md").exists())
            self.assertTrue((dst / "附件/foo.png").exists())
            self.assertFalse((root / "Learning/_kb/历史/2026-11-28-课程-迁移前/课程笔记/课程笔记").exists())

            chk = run(CHECK, dst, "--vault", root / "Learning")
            self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)

    def test_refuses_to_overwrite_existing_note(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = self._course(root)
            dst = root / "Learning/图像域"
            write(dst / "01_Intro.md", "KEEP\n")

            res = run(IMPORT, src, dst, "--today", "2026-11-28", "--apply")
            self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("已存在", res.stdout + res.stderr)
            self.assertEqual((dst / "01_Intro.md").read_text(encoding="utf-8"), "KEEP\n")
            self.assertTrue((src / "课程笔记/T01_Intro/note.md").exists())

    def test_refuses_to_overwrite_existing_attachment(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = self._course(root)
            dst = root / "Learning/图像域"
            write(dst / "附件/foo.png", "OLD\n")

            res = run(IMPORT, src, dst, "--today", "2026-11-28", "--apply")
            self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("已存在", res.stdout + res.stderr)
            self.assertEqual((dst / "附件/foo.png").read_text(encoding="utf-8"), "OLD\n")
            self.assertFalse((dst / "01_Intro.md").exists())

    def test_history_collision_uses_unique_suffix(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = self._course(root)
            dst = root / "Learning/图像域"
            hist = root / "Learning/_kb/历史/迁移前"
            write(hist / "课程笔记/old.md", "OLD\n")

            res = run(IMPORT, src, dst, "--history-dir", hist, "--today", "2026-11-28", "--apply")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertTrue((hist / "课程笔记/old.md").exists())
            self.assertTrue((hist / "课程笔记-2/T01_Intro/note.md").exists())
            self.assertFalse((hist / "课程笔记/课程笔记").exists())


if __name__ == "__main__":
    unittest.main()
