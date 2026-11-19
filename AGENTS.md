# AGENTS.md

> 本文件是进入本仓库的入口。做任何改动前先读完。

## 项目定位

维护「课程知识笔记」技能：一套让 agent 把课件/讲座/教材整理成可自学、可溯源、可增量维护笔记的流程、契约、模板与脚本。目标形态对标 `coding-agent-workflow`：人提需求，agent 按流程产出稳定格式的东西。

## 目录

| 路径 | 职责 | 改不改 |
|---|---|---|
| `SKILL.md` | 技能入口：目标、流程、红线 | 谨慎，保持短 |
| `references/` | 细则：契约、目录、输入适配、质检 | 主要演进区 |
| `templates/` | 可直接拷贝的空骨架 | 与 references 同步 |
| `scripts/` | 固定重复的活：抽取、校验、hash 漂移 | 改完必须跑通 |
| `pilot/` | 真实样例，用于回归对照 | 只增不随意改 |

## 改动规矩

1. **先改 references，再改 SKILL.md。** SKILL.md 每次都要进上下文，只放"做什么、不许做什么"。
2. **契约变了，三处同步**：`references/output-contract.md`、`templates/`、`scripts/check_note.py`。三者不一致 = 系统坏了。
3. **改脚本必须用一个真实课件跑一遍**：`extract_slides.py` → `check_note.py` → `manifest.py --check`，三步都通才算改完。
4. **`pilot/` 里的样例是回归基线**，改动契约后要确认它仍能通过 `check_note.py`。
5. **不要把某一门课的特例写进 SKILL.md。** 特例属于 references 或 pilot。

## 测试

```bash
python3 scripts/extract_slides.py <某个.pptx> --out /tmp/t1
python3 scripts/check_note.py pilot/图像处理与内容分析/L08b_双边滤波复杂度与四种实现
python3 scripts/manifest.py pilot/图像处理与内容分析 --check
```

## 演进方向

见 `README.md` 的路线表。
