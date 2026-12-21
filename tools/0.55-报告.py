# -*- coding: utf-8 -*-
"""0.55 试点报告生成器：把多遍独立空库的 summary.json 与离线基线合成一份 Markdown。

为什么要脚本：之前报告里的数字是手抄的，多遍复跑、补题、加基线后每次都要人肉改，
容易抄漏。这个脚本直接读原始结果，自动出「最小/中位/最大 + 基线差 + 飘题 + 未中题」；
给出了 --baseline 时另出「矛盾子集拆分（旧矛盾 / 实体误归属 / 其中各批）」与「配对显著性
（McNemar 精确检验，同题逐题配对，b/c 不一致对与双侧 p）」，不再手算显著不显著。

用法：
  python tools/0.55-报告.py bench\\results\\055-矛盾扩充
  python tools/0.55-报告.py bench\\results\\055-矛盾扩充 --baseline bench\\results\\055-离线基线.json
  python tools/0.55-报告.py bench\\results\\055-矛盾扩充 --baseline bench\\results\\055-离线基线.json --out tools\\某报告.md
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from math import comb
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


def mcnemar_exact(b: int, c: int) -> float:
    """配对二分类的 McNemar 精确检验双侧 p（b/c 为两类不一致对数）。"""
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(comb(n, k) for k in range(0, min(b, c) + 1)) / (2.0 ** n)
    return min(1.0, 2.0 * tail)


def fmt_p(p: float) -> str:
    return "<0.0001" if p < 0.0001 else "%.4f" % p


def is_entity_misattr(rid: str) -> bool:
    m = re.match(r"^SRC-N(\d+)$", rid or "")
    return bool(m) and int(m.group(1)) >= 19


def entity_batch(rid: str) -> int:
    """实体误归属题按 10 道一批编号：N19–N28 第一批，N29–N38 第二批，以此类推。"""
    m = re.match(r"^SRC-N(\d+)$", rid or "")
    if not m:
        return 0
    n = int(m.group(1))
    return (n - 19) // 10 + 1 if n >= 19 else 0


def entity_batches(con_ent):
    """返回 [(批次号, 标签, 该批候选)]，标签里的号段从候选 id 实算，补题后不用手改。"""
    groups = {}
    for c in con_ent:
        groups.setdefault(entity_batch(c["id"]), []).append(c)
    cn = "一二三四五六七八九十"
    out = []
    for num in sorted(groups):
        cs = groups[num]
        nums = sorted(int(re.match(r"^SRC-N(\d+)$", c["id"]).group(1)) for c in cs)
        name = cn[num - 1] if 1 <= num <= len(cn) else str(num)
        out.append((num, "第%s批（SRC-N%02d–N%02d）" % (name, nums[0], nums[-1]), cs))
    return out


def ranks_from_top(cands, top_by):
    out = {}
    for c in cands:
        top = top_by.get(c["id"]) or []
        gold = set(c.get("gold") or [])
        out[c["id"]] = next((i for i, x in enumerate(top, 1) if x in gold), 99)
    return out


def real_rank_by_what(run, what, fu, src):
    if what in ("fu_raw", "fu_ctx"):
        rr = run[what].get("ranks") or {}
        return {c["id"]: rr.get(c["id"], 99) for c in fu}
    return ranks_from_top(src, {x.get("id"): (x.get("top") or []) for x in run.get("ans_src", [])})


def base_rank_by_what(bj, what, fu, src):
    if what == "fu_raw":
        return ranks_from_top(fu, {x.get("id"): (x.get("top") or []) for x in bj.get("ans_raw", [])})
    if what == "fu_ctx":
        return ranks_from_top(fu, {x.get("id"): (x.get("top") or []) for x in bj.get("ans_ctx", [])})
    return ranks_from_top(src, {x.get("id"): (x.get("top") or []) for x in bj.get("ans_src", [])})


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


def engine_version_line(runs):
    vers = []
    intra = []
    for r in runs:
        v = (r.get("engine") or {}).get("version")
        if v and v not in vers:
            vers.append(v)
        ev = (r.get("engine_end") or {}).get("version")
        if v and ev and ev != v:
            pair = "%s→%s" % (v, ev)
            if pair not in intra:
                intra.append(pair)
    if not vers:
        return None
    if len(vers) == 1:
        line = "- 引擎版本：%s" % vers[0]
    else:
        line = "- 引擎版本：%s（本轮跨 %d 个引擎版本，换版前后的名次波动不可归因于题目）" % (
            "、".join(vers), len(vers))
    if intra:
        line += "；注意：单遍内引擎版本变化 %s" % "、".join(intra)
    return line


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
    ev = engine_version_line(runs)
    if ev:
        lines.append(ev)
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

    if base:
        sup = [c for c in src if c.get("src_type") == "supported"]
        con_all = [c for c in src if c.get("src_type") == "contradicted"]
        con_old = [c for c in con_all if not is_entity_misattr(c["id"])]
        con_ent = [c for c in con_all if is_entity_misattr(c["id"])]
        ent_batches = entity_batches(con_ent)
        ent_nums = sorted(int(re.match(r"^SRC-N(\d+)$", c["id"]).group(1)) for c in con_ent)
        rr = {w: [real_rank_by_what(r, w, fu, src) for r in runs] for w in ("fu_raw", "fu_ctx", "src")}
        bhits = {}
        for bn in base:
            bhits[bn] = {}
            for w in ("fu_raw", "fu_ctx", "src"):
                ranks = base_rank_by_what(base[bn], w, fu, src)
                bhits[bn][w] = {rid: rk == 1 for rid, rk in ranks.items()}

        def med_hit(cands, what):
            out = {}
            for c in cands:
                vals = sorted(r[c["id"]] for r in rr[what])
                out[c["id"]] = vals[len(vals) // 2] == 1
            return out

        real_hits = {"fu_raw": med_hit(fu, "fu_raw"), "fu_ctx": med_hit(fu, "fu_ctx"), "src": med_hit(src, "src")}
        names = list(base.keys())
        lines.append("## 矛盾题子集拆分（refute@1）")
        lines.append("")
        lines.append("| 子集 | 题数 | 真库 | " + " | ".join(names) + " |")
        lines.append("|---|---:|---:|" + "---:|" * len(names))
        subset_rows = [("旧矛盾（SRC-N01–N18）", con_old)]
        if con_ent:
            subset_rows.append(("实体误归属（SRC-N%02d–N%02d）" % (ent_nums[0], ent_nums[-1]), con_ent))
        for _, label, cs in ent_batches:
            subset_rows.append(("└ 其中" + label, cs))
        subset_rows.append(("矛盾合计", con_all))
        for label, cands in subset_rows:
            if not cands:
                continue
            rh = sum(real_hits["src"][c["id"]] for c in cands)
            row = "| %s | %d | %d/%d（%.1f%%） |" % (label, len(cands), rh, len(cands), 100.0 * rh / len(cands))
            for bn in names:
                bh = sum(bhits[bn]["src"][c["id"]] for c in cands)
                row += " %d/%d（%.1f%%） |" % (bh, len(cands), 100.0 * bh / len(cands))
            lines.append(row)
        lines.append("")

        pairs = [
            ("追问 raw@1", "fu_raw", fu),
            ("追问 ctx@1", "fu_ctx", fu),
            ("溯源支持 cite@1", "src", sup),
            ("溯源矛盾 refute@1", "src", con_all),
            ("└ 实体误归属 refute@1", "src", con_ent),
        ]
        for _, label, cs in ent_batches:
            pairs.append(("└ 其中" + label + " refute@1", "src", cs))
        lines.append("## 配对显著性（真库 vs 离线基线，同题逐题配对）")
        lines.append("")
        lines.append("| 基线 | 对比 | 题数 | 真库 | 基线 | b 真库独中 | c 基线独中 | p（双侧） |")
        lines.append("|---|---|---:|---:|---:|---:|---:|---:|")
        for bn in names:
            for label, what, cands in pairs:
                if not cands:
                    continue
                rh = bh = b = c_only = 0
                for c in cands:
                    x = bool(real_hits[what][c["id"]])
                    y = bool(bhits[bn][what][c["id"]])
                    rh += x
                    bh += y
                    if x and not y:
                        b += 1
                    if y and not x:
                        c_only += 1
                p = mcnemar_exact(b, c_only)
                lines.append("| %s | %s | %d | %d/%d（%.1f%%） | %d/%d（%.1f%%） | %d | %d | %s |" % (
                    bn, label, len(cands), rh, len(cands), 100.0 * rh / len(cands),
                    bh, len(cands), 100.0 * bh / len(cands), b, c_only, fmt_p(p)))
        lines.append("")
        lines.append("b = 真库第一而基线未中第一的题数，c = 基线第一而真库未中第一的题数；p 为 McNemar 精确检验双侧值"
                     "（二项分布精确尾概率，非卡方近似）。命中按各遍名次的中位数为 1 判定。"
                     "配对检验只看不一致的题：b 与 c 差得越大越显著；支持面双方全对（b=c=0）时 p=1，表示没有差异证据，不是「一样好」。")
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


def batch_self_check() -> int:
    cases = {
        "SRC-N01": 0, "SRC-N18": 0, "SRC-N19": 1, "SRC-N28": 1,
        "SRC-N29": 2, "SRC-N38": 2, "SRC-N39": 3, "SRC-N48": 3,
        "SRC-N49": 4, "SRC-N58": 4, "SRC-N59": 5, "SRC-N68": 5, "SRC-N69": 6, "SRC-N78": 6, "SRC-N79": 7, "SRC-C01": 0,
    }
    for rid, want in cases.items():
        got = entity_batch(rid)
        if got != want:
            print("[!!] 分批映射自检失败：%s 期望第 %d 批 实得 %d" % (rid, want, got), file=sys.stderr)
            return 1
    groups = entity_batches([{"id": x} for x in ("SRC-N19", "SRC-N28", "SRC-N29", "SRC-N49", "SRC-N58", "SRC-N59", "SRC-N68", "SRC-N69", "SRC-N78")])
    got = [(n, lab, len(cs)) for n, lab, cs in groups]
    want = [(1, "第一批（SRC-N19–N28）", 2), (2, "第二批（SRC-N29–N29）", 1), (4, "第四批（SRC-N49–N58）", 2), (5, "第五批（SRC-N59–N68）", 2), (6, "第六批（SRC-N69–N78）", 2)]
    if got != want:
        print("[!!] 分批分组自检失败：期望 %r 实得 %r" % (want, got), file=sys.stderr)
        return 1
    print("分批映射自检通过：%d 个编号样例" % len(cases))
    return 0


def self_check() -> int:
    cases = [
        (0, 0, 1.0),
        (1, 0, 1.0),
        (1, 1, 1.0),
        (9, 0, 0.00390625),
        (1, 7, 0.0703125),
    ]
    for b, c, want in cases:
        got = mcnemar_exact(b, c)
        if abs(got - want) > 1e-12:
            print("[!!] McNemar 自检失败：b=%d c=%d 期望 %.8f 实得 %.8f" % (b, c, want, got), file=sys.stderr)
            return 1
    print("配对检验自检通过：%d 个样例" % len(cases))
    vcases = [
        ([{"engine": {"version": "0.6.523"}}], "- 引擎版本：0.6.523"),
        ([{"engine": {"version": "0.6.521"}}, {"engine": {"version": "0.6.523"}}], "- 引擎版本：0.6.521、0.6.523（本轮跨 2 个引擎版本，换版前后的名次波动不可归因于题目）"),
        ([{"engine": {"version": "0.6.521"}}, {"engine": {"version": "0.6.522"}, "engine_end": {"version": "0.6.523"}}], "- 引擎版本：0.6.521、0.6.522（本轮跨 2 个引擎版本，换版前后的名次波动不可归因于题目）；注意：单遍内引擎版本变化 0.6.522→0.6.523"),
        ([{"engine": {}}], None),
    ]
    for runs, want in vcases:
        got = engine_version_line(runs)
        if got != want:
            print("[!!] 引擎版本展示自检失败：期望 %r 实得 %r" % (want, got), file=sys.stderr)
            return 1
    print("引擎版本展示自检通过：%d 个样例" % len(vcases))
    return batch_self_check()


def main():
    ap = argparse.ArgumentParser(description="把 0.55 多遍试跑 summary.json 与离线基线合成 Markdown 报告")
    ap.add_argument("root", nargs="?", help="放着 run1/run2/... 或直接 summary.json 的目录")
    ap.add_argument("--baseline", help="0.55-词面基线.py --out 产出的 JSON")
    ap.add_argument("--out", help="写到这个 Markdown 文件；不给就打到屏幕")
    ap.add_argument("--check", action="store_true", help="只跑 McNemar 精确检验的自检样例")
    a = ap.parse_args()
    if a.check:
        return self_check()
    if not a.root:
        ap.error("需要结果目录（或改用 --check）")
    txt = make_report(Path(a.root), Path(a.baseline) if a.baseline else None)
    if a.out:
        Path(a.out).write_bytes(txt.encode("utf-8"))
        print("报告已写：%s" % a.out)
    else:
        print(txt)
    return 0


if __name__ == "__main__":
    sys.exit(main())