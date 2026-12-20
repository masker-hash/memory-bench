# -*- coding: utf-8 -*-
"""0.55 试点报告生成器：把多遍独立空库的 summary.json 与离线基线合成一份 Markdown。

为什么要脚本：之前报告里的数字是手抄的，多遍复跑、补题、加基线后每次都要人肉改，
容易抄漏。这个脚本直接读原始结果，自动出「最小/中位/最大 + 基线差 + 飘题 + 未中题」。

用法：
  python tools/0.55-报告.py bench\\results\\055-矛盾扩充
  python tools/0.55-报告.py bench\\results\\055-矛盾扩充 --baseline bench\\results\\055-离线基线.json
  python tools/0.55-报告.py bench\\results\\055-矛盾扩充 --baseline bench\\results\\055-离线基线.json --out tools\\某报告.md
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FU_FILE = ROOT / "tools" / "0.55-候选-追问.jsonl"
SRC_FILE = ROOT / "tools" / "0.55-候选-溯源.jsonl"

# (组, 字段, 显示名, 百分比还是小数)
METRICS = [
    ("fu_raw", "rate@1", "追问 raw@1", True),
    ("fu_raw", "rate@3", "追问 raw@3", True),
    ("fu_raw", "rate@5", "追问 raw@5", True),
    ("fu_raw", "mrr@5", "追问 raw MRR@5", False),
    ("fu_ctx", "rate@1", "追问 ctx@1", True),
    ("fu_ctx", "rate@3", "追问 ctx@3", True),
    ("fu_ctx", "rate@5", "追问 ctx@5", True),
    ("fu_ctx", "mrr@5", "追问 ctx MRR@5", False),
    ("src", "cite_rate@1", "溯源支持 cite@1", True),
    ("src", "evidence_rate@1", "溯源支持 evidence@1", True),
    ("src", "refute_rate@1", "溯源矛盾 refute@1", True),
    ("src", "refute_evidence_rate@1", "溯源矛盾 refute_evidence@1", True),
    ("src", "refuse_rate", "溯源矛盾 refuse", True),
]


def load_jsonl(p: Path):
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def pick(vs):
    s = sorted(vs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def fmt(v, pct):
    return ("%.1f%%" % (100 * v)) if pct else ("%.3f" % v)


def find_runs(root: Path):
    files = sorted(root.glob("run*/summary.json")) or sorted(root.glob("*/summary.json")) or [root / "summary.json"]
    return [f for f in files if f.is_file()]


def collect_flaky(runs, fu, src):
    fu_rank = {"raw": {}, "ctx": {}}
    for what in ("raw", "ctx"):
        for c in fu:
            fu_rank[what][c["id"]] = [r["fu_" + what]["ranks"].get(c["id"], 99) for r in runs]
    src_rank = {}
    for c in src:
        rk = []
        for r in runs:
            row = next((x for x in r.get("ans_src", []) if x.get("id") == c["id"]), None)
            top = (row or {}).get("top") or []
            gold = set(c.get("gold") or [])
            rk.append(next((i for i, x in enumerate(top, 1) if x in gold), 99))
        src_rank[c["id"]] = rk
    flaky = lambda d: [k for k, v in d.items() if len(set(v)) > 1]
    return {
        "fu_raw": (flaky(fu_rank["raw"]), fu_rank["raw"]),
        "fu_ctx": (flaky(fu_rank["ctx"]), fu_rank["ctx"]),
        "src": (flaky(src_rank), src_rank),
    }


def make_report(root: Path, baseline_path: Path | None):
    files = find_runs(root)
    if not files:
        raise SystemExit("没找到 summary.json：%s" % root)
    runs = [json.loads(f.read_text(encoding="utf-8")) for f in files]
    n = len(runs)
    fu = load_jsonl(FU_FILE)
    src = load_jsonl(SRC_FILE)
    flaky = collect_flaky(runs, fu, src)

    base = None
    if baseline_path:
        base = json.loads(baseline_path.read_text(encoding="utf-8"))

    lines = []
    lines.append("# 0.55 试点机器汇总报告")
    lines.append("")
    lines.append("- 数据目录：`%s`" % root)
    lines.append("- 复跑遍数：%d（%s）" % (n, "、".join(f.parent.name for f in files)))
    lines.append("- 候选规模：追问 %d 道；溯源 %d 道（支持 %d / 矛盾 %d）" % (
        len(fu), len(src),
        sum(1 for r in src if r.get("src_type") == "supported"),
        sum(1 for r in src if r.get("src_type") == "contradicted")))
    if base:
        lines.append("- 离线基线：%s" % "、".join(base.keys()))
    lines.append("")
    lines.append("## 指标（最小 / 中位 / 最大）")
    lines.append("")
    if base:
        names = list(base.keys())
        lines.append("| 指标 | 真库 最小 | 真库 中位 | 真库 最大 | " + " | ".join("%s（中位−基线）" % x for x in names) + " |")
        lines.append("|---|---:|---:|---:|" + "---:|" * len(names))
    else:
        lines.append("| 指标 | 最小 | 中位 | 最大 |")
        lines.append("|---|---:|---:|---:|")
    for grp, key, label, pct in METRICS:
        vals = [r[grp][key] for r in runs]
        lo, med, hi = min(vals), pick(vals), max(vals)
        row = "| %s | %s | %s | %s |" % (label, fmt(lo, pct), fmt(med, pct), fmt(hi, pct))
        if base:
            for bn in names:
                bv = base[bn][grp][key]
                d = med - bv
                if pct:
                    cell = "%s（%+.1f 点）" % (fmt(bv, pct), 100 * d)
                else:
                    cell = "%s（%+.3f）" % (fmt(bv, pct), d)
                row += " " + cell + " |"
        lines.append(row)
    lines.append("")
    lines.append("差值 = 真库中位 − 离线基线；正数才是真库领先。基线不调 `/v1/inject`，`refuse` 一栏只作占位。")
    lines.append("")

    # 支持题按说法风格分组（取各遍中位）
    styles = sorted({st for r in runs for st in (r["src"].get("by_style") or {})})
    if styles:
        lines.append("## 溯源支持按说法风格")
        lines.append("")
        lines.append("| 风格 | 题数 | cite@1 中位 | evidence@1 中位 |")
        lines.append("|---|---:|---:|---:|")
        for st in styles:
            ns = [r["src"]["by_style"].get(st, {}).get("n", 0) for r in runs]
            cs = [r["src"]["by_style"].get(st, {}).get("cite_rate@1", 0.0) for r in runs]
            es = [r["src"]["by_style"].get(st, {}).get("evidence_rate@1", 0.0) for r in runs]
            lines.append("| %s | %d | %s | %s |" % (
                st, int(pick(ns)), fmt(pick(cs), True), fmt(pick(es), True)))
        lines.append("")

    lines.append("## 稳定性（逐题名次会变的题）")
    lines.append("")
    lines.append("- 追问 raw 飘题：%d 道" % len(flaky["fu_raw"][0]))
    lines.append("- 追问 ctx 飘题：%d 道" % len(flaky["fu_ctx"][0]))
    lines.append("- 溯源第一反证/cite 飘题：%d 道" % len(flaky["src"][0]))
    for what, title in (("fu_raw", "追问 raw"), ("fu_ctx", "追问 ctx"), ("src", "溯源")):
        ids = flaky[what][0]
        if ids:
            detail = "；".join("%s: %s" % (k, "/".join(map(str, flaky[what][1][k]))) for k in ids)
            lines.append("- %s 飘题名次：%s" % (title, detail))
    lines.append("")

    # 未中的题（任意一遍没中第一就算）
    def misses(grp, key):
        ids = []
        for c in (fu if grp.startswith("fu_") else src):
            ranks = flaky[grp][1][c["id"]]
            if any(x != 1 for x in ranks):
                ids.append("%s(名次 %s)" % (c["id"], "/".join(map(str, ranks))))
        return ids

    lines.append("## 未中第一的题（任一遍）")
    lines.append("")
    for grp, label in (("fu_raw", "追问 raw"), ("fu_ctx", "追问 ctx"), ("src", "溯源")):
        ids = misses(grp, "")
        lines.append("- %s：%d 道%s" % (label, len(ids), "（" + "；".join(ids) + "）" if ids else ""))
    lines.append("")

    lines.append("## 复跑")
    lines.append("")
    lines.append("```")
    lines.append("python tools\\0.55-报告.py %s --baseline %s" % (
        root, baseline_path or "bench\\results\\055-离线基线.json"))
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="把 0.55 多遍试跑 summary.json 与离线基线合成 Markdown 报告")
    ap.add_argument("root", help="放着 run1/run2/... 或直接 summary.json 的目录")
    ap.add_argument("--baseline", help="0.55-词面基线.py --out 产出的 JSON")
    ap.add_argument("--out", help="写到这个 Markdown 文件；不给就打到屏幕")
    a = ap.parse_args()
    txt = make_report(Path(a.root), Path(a.baseline) if a.baseline else None)
    if a.out:
        Path(a.out).write_bytes(txt.encode("utf-8"))
        print("报告已写：%s" % a.out)
    else:
        print(txt)
    return 0


if __name__ == "__main__":
    sys.exit(main())