# -*- coding: utf-8 -*-
"""配对显著性：同一份 48 题上，两个系统到底有没有真差别。

对每一对系统统计「A 对 B 错」b 与「A 错 B 对」c，
用 McNemar 精确检验（48 题样本小，卡方近似不适用），并给 @1 的 Wilson 95% 区间。
"""
import json, itertools, math

BENCH = r"F:\AI-WORK\记忆库\repo\bench\results\bench.json"

b = json.load(open(BENCH, encoding="utf-8"))
detail = b["detail"]

correct = {}
for name, rows in detail.items():
    correct[name] = {r["id"]: r["rank"] == 1 for r in rows}

r = json.load(open(r"F:\Temp\dsh-root\sys2\sys2_result.json", encoding="utf-8"))
correct["Sys2"] = {x["id"]: x["rank"] == 1 for x in r["rows"]}

r = json.load(open(r"F:\Temp\dsh-root\dshbench\ltm_result.json", encoding="utf-8"))
correct["dsh-ltm"] = {x["id"]: x["rank"] == 1 for x in r["rows"]}

e = json.load(open(r"F:\Temp\dsh-root\eng\engine_kw.json", encoding="utf-8"))
correct["engine-kw"] = {x["id"]: x["rank"] == 1 for x in e["C"]}

ids = [x["id"] for x in detail["lex"]]
n = len(ids)


def wilson(k, n, z=1.96):
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - h) / d, (c + h) / d)


def mcnemar_exact(b_, c_):
    m = b_ + c_
    if m == 0:
        return 1.0
    k = min(b_, c_)
    tail = sum(math.comb(m, i) for i in range(k + 1)) / (2 ** m)
    return min(1.0, 2 * tail)


print(f"题数 {n}\n")
print(f"{'系统':<12}{'@1':>5}{'  95% CI':<16}{'MRR@5':>7}")
print("-" * 44)
mrr_src = {}
for name in correct:
    k = sum(correct[name].values())
    lo, hi = wilson(k, n)
    print(f"{name:<12}{k:>3}/{n}{f'  {100*lo:.0f}%–{100*hi:.0f}%':<16}")

print("\n配对 McNemar（精确二项，双侧）")
print(f"{'A vs B':<28}{'A对B错':>8}{'A错B对':>8}{'差':>5}{'p':>9}  结论")
print("-" * 78)
pairs = [
    ("Sys2", "lex"),
    ("Sys2", "dsh-ltm"),
    ("Sys2", "engine-kw"),
    ("lex", "dsh-ltm"),
    ("lex", "engine-kw"),
    ("dsh-ltm", "engine-kw"),
]
for a, c in pairs:
    b_ = sum(1 for i in ids if correct[a][i] and not correct[c][i])
    c_ = sum(1 for i in ids if correct[c][i] and not correct[a][i])
    p = mcnemar_exact(b_, c_)
    verdict = "显著" if p < 0.05 else "不可区分"
    print(f"{a+' vs '+c:<28}{b_:>8}{c_:>8}{(b_-c_):>+5}{p:>9.3f}  {verdict}")
