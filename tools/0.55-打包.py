# -*- coding: utf-8 -*-
"""0.55 附加卷打包与核对：只读候选题与工具，生成固定字节的 zip 与清单。

包是「覆盖层」：zip 内所有文件都在 tools/ 下，解压到题库仓库根目录即新增
tools/0.55-*，不覆盖现役业务文件。zip 用 ZIP_STORED（不压缩）并固定时间戳、
权限位与创建系统，所以同一批源文件在任何机器上重建出的 zip 字节一致，清单里
的 sha256 才能跨平台核对（CI 也跑 --check）。

用法：
  python tools\\0.55-打包.py --write       # 重打 zip 到 发布/，并更新 tools/0.55-附加卷清单.json
  python tools\\0.55-打包.py --check       # 不落盘：按源文件在内存重建 zip，核对清单（CI 用）
  python tools\\0.55-打包.py --verify-zip  # 核对磁盘上的 zip 与清单逐文件一致
  python tools\\0.55-打包.py --smoke-check # 在临时目录解压内存包，按覆盖层跑 5 项工具自检（CI 用）
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
ZIP_PATH = ROOT / "发布" / "记忆库评测题库-0.55-附加卷.zip"
MANIFEST = TOOLS / "0.55-附加卷清单.json"
DATE = "2026-12-22"
ZIP_TIME = (2026, 12, 22, 0, 0, 0)

# 包内文件（都落在 tools/ 下）。历史报告（稳定性/三序，30+30 期）故意不放。
FILES = [
    "0.55-候选-追问.jsonl",
    "0.55-候选-溯源.jsonl",
    "0.55-候选校验.py",
    "0.55-判分.py",
    "0.55-试跑.py",
    "0.55-词面基线.py",
    "0.55-报告.py",
    "0.55-试跑报告.md",
    "0.55-离线基线报告.md",
    "0.55-扩题作业单.md",
    "0.55-附加卷说明.md",
]


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def load_jsonl(name: str):
    p = TOOLS / name
    rows = []
    for i, ln in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        ln = ln.strip()
        if not ln:
            continue
        try:
            rows.append(json.loads(ln))
        except Exception as e:  # noqa: BLE001
            raise SystemExit("[!!] %s 第 %d 行不是合法 JSON：%s" % (name, i, e))
    return rows


def check_counts():
    fu = load_jsonl("0.55-候选-追问.jsonl")
    src = load_jsonl("0.55-候选-溯源.jsonl")
    sup = [r for r in src if r.get("src_type") == "supported"]
    con = [r for r in src if r.get("src_type") == "contradicted"]
    want = {"fu": 30, "src": 110, "src_supported": 32, "src_contradicted": 78}
    got = {"fu": len(fu), "src": len(src), "src_supported": len(sup), "src_contradicted": len(con)}
    if got != want or len(set(r["id"] for r in fu)) != len(fu) or len(set(r["id"] for r in src)) != len(src):
        raise SystemExit("[!!] 候选规模与附加卷口径不一致：期望 %s，实际 %s" % (want, got))
    return got


def build_entries():
    entries = []
    for name in FILES:
        p = TOOLS / name
        if not p.is_file():
            raise SystemExit("[!!] 缺文件：%s" % p)
        data = p.read_bytes()
        entries.append(("tools/" + name, data))
    return entries


def build_zip(entries) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        for arc, data in entries:
            zi = zipfile.ZipInfo(arc, date_time=ZIP_TIME)
            zi.compress_type = zipfile.ZIP_STORED
            zi.create_system = 0
            zi.create_version = 20
            zi.extract_version = 20
            zi.external_attr = 0o100644 << 16
            zf.writestr(zi, data)
    return buf.getvalue()


def make_manifest(counts, entries, zip_bytes):
    return {
        "schema": "memory-bench-addon/1",
        "name": "记忆库评测题库-0.55-附加卷",
        "version": "0.55-addon",
        "date": DATE,
        "base_release": "0.54",
        "counts": counts,
        "zip": {
            "path": ZIP_PATH.relative_to(ROOT).as_posix(),
            "bytes": len(zip_bytes),
            "sha256": sha256_bytes(zip_bytes),
        },
        "files": [
            {"path": arc, "bytes": len(data), "sha256": sha256_bytes(data)}
            for arc, data in entries
        ],
    }


def smoke_check(zip_bytes: bytes) -> int:
    """把内存里的 zip 当覆盖层解压到临时仓库，跑 5 项离线自检。"""
    need = [
        "bench/v2/corpus.jsonl",
        "bench/v2/questions.jsonl",
        "bench/v2/questions_absent.jsonl",
        "bench/run_bench.py",
        "tools/就绪闸.py",
    ]
    cmds = [
        ("tools/0.55-候选校验.py", "--merge-preflight"),
        ("tools/0.55-候选校验.py", "--preflight-selfcheck"),
        ("tools/0.55-判分.py", "--check"),
        ("tools/0.55-词面基线.py", "--gate-entity"),
        ("tools/0.55-报告.py", "--check"),
    ]
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    with tempfile.TemporaryDirectory(prefix="mb055-smoke-") as td:
        root = Path(td)
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            for name in zf.namelist():
                if not name.startswith("tools/") or ".." in name.split("/"):
                    print("[!!] zip 成员路径不合规：%s" % name, file=sys.stderr)
                    return 1
            zf.extractall(root)
        for rel in need:
            src = ROOT / rel
            dst = root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        for script, flag in cmds:
            p = subprocess.run(
                [sys.executable, str(root / script), flag],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
            if p.returncode != 0:
                tail = ((p.stdout or "") + (p.stderr or "")).strip().splitlines()[-3:]
                print("[!!] 解压冒烟失败：%s %s（退出码 %d）\n     %s" % (
                    script, flag, p.returncode, "\n     ".join(tail)), file=sys.stderr)
                return 1
    print("解压冒烟通过：5 项工具在临时覆盖层全部跑通")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true", help="重打 zip 到 发布/ 并写清单")
    g.add_argument("--check", action="store_true", help="内存重建 zip 并核对清单（不落盘）")
    g.add_argument("--verify-zip", action="store_true", help="核对磁盘 zip 与清单逐文件一致")
    g.add_argument("--smoke-check", action="store_true", help="在临时目录解压内存包并跑 5 项工具自检")
    a = ap.parse_args()

    counts = check_counts()
    entries = build_entries()
    fresh = build_zip(entries)
    manifest = make_manifest(counts, entries, fresh)

    if a.write:
        ZIP_PATH.parent.mkdir(parents=True, exist_ok=True)
        ZIP_PATH.write_bytes(fresh)
        MANIFEST.write_bytes((json.dumps(manifest, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
        print("已写包：%s（%d 字节）" % (ZIP_PATH.name, len(fresh)))
        print("sha256：%s" % manifest["zip"]["sha256"])
        print("清单：tools/%s（%d 个文件；追问 %d / 溯源 %d，支持 %d / 矛盾 %d）" % (
            MANIFEST.name, len(entries), counts["fu"], counts["src"],
            counts["src_supported"], counts["src_contradicted"]))
        return 0

    if a.smoke_check:
        return smoke_check(fresh)

    if not MANIFEST.is_file():
        print("[!!] 还没有清单：先跑 python tools\\0.55-打包.py --write", file=sys.stderr)
        return 1
    try:
        old = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        print("[!!] 清单不是合法 JSON：%s" % e, file=sys.stderr)
        return 1

    if a.check:
        if old != manifest:
            diffs = []
            if old.get("counts") != counts:
                diffs.append("题量口径")
            if old.get("zip") != manifest["zip"]:
                diffs.append("zip sha/字节")
            of = {x["path"]: (x["bytes"], x["sha256"]) for x in old.get("files", [])}
            nf = {x["path"]: (x["bytes"], x["sha256"]) for x in manifest["files"]}
            for k in sorted(set(of) | set(nf)):
                if of.get(k) != nf.get(k):
                    diffs.append(k)
            print("[!!] 附加卷与清单不一致：%s" % "、".join(diffs), file=sys.stderr)
            print("     改过包内文件后先跑 python tools\\0.55-打包.py --write 重打并提交清单。", file=sys.stderr)
            return 1
        print("附加卷核对通过：%d 个文件，zip %d 字节，sha256 %s" % (
            len(entries), len(fresh), manifest["zip"]["sha256"]))
        return 0

    # --verify-zip
    if not ZIP_PATH.is_file():
        print("[!!] 磁盘上没有包：%s" % ZIP_PATH, file=sys.stderr)
        return 1
    disk = ZIP_PATH.read_bytes()
    if len(disk) != old["zip"]["bytes"] or sha256_bytes(disk) != old["zip"]["sha256"]:
        print("[!!] 磁盘 zip 与清单 sha256/字节不一致，请重打", file=sys.stderr)
        return 1
    with zipfile.ZipFile(io.BytesIO(disk)) as zf:
        names = zf.namelist()
        want_names = [x["path"] for x in old["files"]]
        if names != want_names:
            print("[!!] zip 成员顺序/名单与清单不一致", file=sys.stderr)
            return 1
        for x in old["files"]:
            data = zf.read(x["path"])
            if len(data) != x["bytes"] or sha256_bytes(data) != x["sha256"]:
                print("[!!] zip 内文件与清单不一致：%s" % x["path"], file=sys.stderr)
                return 1
    print("磁盘 zip 核对通过：%s，%d 个成员，sha256 %s" % (
        ZIP_PATH.name, len(names), old["zip"]["sha256"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())