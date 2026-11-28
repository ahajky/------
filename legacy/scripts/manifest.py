#!/usr/bin/env python3
"""检查 _manifest.json 与真实源文件是否一致 —— 决定"要不要重生成"。

用法：python3 manifest.py <vault> [--check]
退出码：0 全部一致；2 有源文件漂移（该重生成）；3 manifest 缺失或损坏
"""
import hashlib
import json
import sys
from pathlib import Path


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve(p: str, vault: Path) -> Path:
    path = Path(p).expanduser()
    return path if path.is_absolute() else (vault / path)


def main():
    if len(sys.argv) < 2:
        sys.exit("用法：python3 manifest.py <vault>")
    vault = Path(sys.argv[1]).expanduser().resolve()
    mf_path = vault / "_manifest.json"
    if not mf_path.exists():
        print(f"✗ 找不到 {mf_path}")
        sys.exit(3)
    try:
        mf = json.loads(mf_path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        print(f"✗ _manifest.json 解析失败：{e}")
        sys.exit(3)

    drift = 0
    print(f"vault: {vault}\n")

    print("源文件：")
    live = {}
    for name, info in (mf.get("sources") or {}).items():
        p = resolve(info.get("path", name), vault)
        if not p.exists():
            print(f"  ✗ {name} — 文件不存在：{p}")
            drift += 1
            continue
        h = sha256(p)
        live[name] = h
        if h == info.get("sha256"):
            print(f"  ✓ {name} — 未变化")
        else:
            print(f"  ! {name} — 内容已变化（源文件更新过 → 相关单元该重生成）")
            drift += 1

    print("\n单元：")
    for u in mf.get("units") or []:
        uid = u.get("id", "?")
        src = u.get("source")
        if not src:
            print(f"  · {uid} — 无源文件（手写或外部输入），跳过")
            continue
        current = live.get(src)
        if current is None:
            print(f"  ? {uid} — 源 {src} 未在 sources 中登记")
            continue
        if current == u.get("source_hash"):
            print(f"  ✓ {uid} — 与源一致（{u.get('status', '?')}）")
        else:
            print(f"  ! {uid} — 与源不一致 → 需要重生成")
            drift += 1

    print()
    if drift:
        print(f"结论：{drift} 处漂移，可考虑重生成（重生成前先备份到 .history/）")
        sys.exit(2)
    print("结论：无漂移，不需要重生成")


if __name__ == "__main__":
    main()
