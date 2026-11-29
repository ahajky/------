# 迁移

## 一、从 Txx 课程笔记到最小领域

适用：`课程笔记/T*/note.md` + `assets/`、`课件/`、`project/` 的旧结构。

1. **退出 Obsidian**；备份 `.obsidian` 到 `_kb/历史/<日期>-vault-config/`。旧 `课程笔记/` 不要预先复制进 `--history-dir`——脚本会移动归档；重复放会撞名，虽然脚本会自动加后缀，但没必要。
2. 整目录 `mv` 到 `Learning/` 根（同盘 rename，不复制）。
3. `python3 scripts/kb_import.py <域> <域>` 先 dry-run，确认映射无误后加 `--apply`。要自定义归档位置，用 `--history-dir <父目录>`；脚本在其下放 `课程笔记`，已存在时自动用 `课程笔记-2`、`课程笔记-3`。
4. `--apply` 前脚本会预检：目标已有同名笔记、附件、`00_索引.md` 或 `_manifest.json` 就拒绝执行并列出冲突，不会覆盖。先清理目标或换目标目录。
5. 检查 `00_索引.md`、front-matter、图片路径（`附件/…`）。
6. 跑 `kb_check.py <域> --vault Learning`。
7. 补 `00_索引.md` 的域定位、开放问题、"讲清楚了"的标准。
8. 选一篇做第一轮 `💭 → 🧩` 对话。

`kb_import.py` 会：笔记移到域根并改成 `01_…`；`assets/` 归并到 `附件/` 并改图片路径；
`课件/` 进 `外部参考/课件/`；`project/` 原样进 `产出/课程项目/`；旧 `课程笔记/` 归档；
生成 `00_索引.md`；复制旧 manifest 到 `外部参考/`。

`project/` 搬进 `产出/` 时**不重命名文件、不加序号**；`产出/` 不参与笔记契约检查与重排。

## 二、vault 根上移

1. 退出 Obsidian（`pgrep -x Obsidian` 确认）。
2. `cp -a <旧根>/.obsidian/. _kb/历史/<日期>-vault-config/` 备份。
3. `mv <旧根>/.obsidian <新根>/.obsidian`。
4. 改 `app.json`：

```json
{
  "attachmentFolderPath": "./附件",
  "useMarkdownLinks": false,
  "newLinkFormat": "shortest",
  "alwaysUpdateLinks": true
}
```

5. 删/备份 `workspace.json`，让 Obsidian 重建（旧窗格路径已失效）。
6. 旧笔记里的 `![[图片]]` 按文件名全库解析，移动根不影响；相对 Markdown 图片（`![](assets/…)`）会断，迁移时改成 `附件/…` 或 `![[…]]`。

## 三、旧笔记（无 Txx）

- 不整篇搬、不整篇改写；按主题重写进新笔记，旧文件留原处。
- 用户手写笔记/旧资料保持原样，不参与引用；需要时让用户自己决定是否"提拔"。
- 一次只迁一个主题；不做全库批量迁移。

## 四、最小示例

以 `课程名/课程笔记/T01_…/note.md` 为例：

- 把整个域搬到库根；
- `T01_…` → `01_…`；
- `assets/` → `附件/`，图片路径改为 `附件/…`；
- `课件/` → `外部参考/课件/`；
- `project/` → `产出/课程项目/`；
- 旧 `课程笔记/` 归档到 `_kb/历史/<日期>-<域>-迁移前/`。

真实迁移记录写在用户自己的 `_kb/日志/`，不写进本仓库。
