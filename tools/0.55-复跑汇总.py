# -*- coding: utf-8 -*-
"""0.55 试跑复跑汇总：把多遍独立空库试跑的 summary.json 合成「中位 + 区间」。

为什么：0.54 吃过亏——同一配置连跑六次，第一名命中在 72.0–74.4 之间晃 2.4 点，
只报一遍等于挑数。0.55 两档的试点数字也必须跨多遍独立空库看中位与波动，
并揪出逐题名次会飘的题（复跑不稳的题不能当正式题）。

用法：
  python tools/0.55-复跑汇总.py bench\\results\\055-复跑
  python tools/0.55-复跑汇总.py bench\\results\\055-复跑 --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FU_FILE = ROOT / "tools" / "0.55-候选-追问.jsonl"
SRC_FILE = ROOT / "tools" / "0.55-候选-溯源.jsonl"

METRICS = [
    ("fu_raw", "rate@1", "@1"),
    ("fu_raw", "rate@3", "@3"),
    ("fu_raw", "rate@5", "@5"),
    ("fu_raw", "mrr@5", "MRR@5"),
    ("fu_ctx", "rate@1", "@1"),
    ("fu_ctx", "rate@3", "@3"),
    ("fu_ctx", "rate@5", "@5"),
    ("fu_ctx", "mrr@5", "MRR@5"),
    ("src", "cite_rate@1", "cite@1"),
    ("src", "evidence_rate@1", "evidence@1"),
    ("src", "refute_rate@1", "refute@1"),
    ("src", "refute_evidence_rate@1", "refute_evidence@1"),
    ("src", "refuse_rate", "refuse"),
]


def load_jsonl(p: Path):
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def pick(vs):
    s = sorted(vs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", help="放着 run1/run2/... 或直接 summary.json 的目录")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    root = Path(a.root)
    files = sorted(root.glob("run*/summary.json")) or sorted(root.glob("*/summary.json")) or [root / "summary.json"]
    files = [f for f in files if f.is_file()]
    if len(files) < 1:
        raise SystemExit("没找到 summary.json：%s" % root)
    runs = [json.loads(f.read_text(encoding="utf-8")) for f in files]
    n = len(runs)

    agg = {}
    for grp, key, label in METRICS:
        vals = [r[grp][key] for r in runs]
        agg["%s.%s" % (grp, label)] = {
            "min": min(vals), "med": pick(vals), "max": max(vals),
            "distinct": sorted(set(vals)),
        }

    fu = load_jsonl(FU_FILE)
    src = load_jsonl(SRC_FILE)
    fu_rank = {"raw": {}, "ctx": {}}
    for what in ("raw", "ctx"):
        for c in fu:
            ranks = [r["fu_" + what]["ranks"].get(c["id"], 99) for r in runs]
            fu_rank[what][c["id"]] = ranks

    src_hit = {}
    for c in src:
        rk = []
        for r in runs:
            row = None
            for x in r.get("ans_src", []):
                if x.get("id") == c["id"]:
                    row = x
                    break
            top = (row or {}).get("top") or []
            gold = set(c.get("gold") or [])
            rk.append(next((i for i, x in enumerate(top, 1) if x in gold), 99))
        src_hit[c["id"]] = rk

    def flaky(d):
        return [k for k, v in d.items() if len(set(v)) > 1]

    out = {
        "runs": [str(f.parent.relative_to(root)) if f.parent != root else "summary.json" for f in files],
        "n_runs": n,
        "metrics": agg,
        "fu_raw_flaky": flaky(fu_rank["raw"]),
        "fu_ctx_flaky": flaky(fu_rank["ctx"]),
        "src_flaky": flaky(src_hit),
        "fu_raw_ranks": fu_rank["raw"],
        "fu_ctx_ranks": fu_rank["ctx"],
        "src_ranks": src_hit,
    }
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0

    print("复跑 %d 遍：%s" % (n, " ".join(out["runs"])))
    print("\n指标（min / 中位 / max）：")
    for grp, label in (("fu_raw", "追问 raw"), ("fu_ctx", "追问 ctx"), ("src", "溯源")):
        print("  [%s]" % label)
        for g, key, lab in METRICS:
            if g != grp:
                continue
            v = agg["%s.%s" % (g, lab)]
            print("    %-20s %.3f / %.3f / %.3f  （取到的值：%s）" % (
                lab, v["min"], v["med"], v["max"], ", ".join("%.3f" % x for x in v["distinct"])))
    for what, lab in (("fu_raw", "追问 raw"), ("fu_ctx", "追问 ctx")):
        fl = out["%s_flaky" % what]
        print("\n%s 名次会变的题（%d 道）：%s" % (
            lab, len(fl), " ".join("%s:%s" % (k, "/".join(map(str, fu_rank[what][k]))) for k in fl) or "无"))
    fl = out["src_flaky"]
    print("溯源题第一条反证/cite 会变的题（%d 道）：%s" % (
        len(fl), " ".join("%s:%s" % (k, "/".join(map(str, src_hit[k]))) for k in fl) or "无"))
    return 0


if __name__ == "__main__":
    sys.exit(main())