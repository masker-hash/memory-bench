# -*- coding: utf-8 -*-
"""抓每题的最高分，看有没有一条阈值能把「硬答」压掉而不伤真题。"""
import json, os, statistics, time, requests

BENCH = r"F:\AI-WORK\记忆库\repo\bench"
BASE, TOKEN = "http://192.168.1.5:7788", "5ebfef22e08576ad36302ab4f3c8a866"


def load(n):
    with open(os.path.join(BENCH, n), encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


qs, neg = load("questions.jsonl"), load("questions_absent.jsonl")
s = requests.Session()
H = {"Authorization": "Bearer " + TOKEN}
rows = []
for q in qs + neg:
    u = f"{BASE}/v1/search?q={requests.utils.quote(q['q'])}&k=5&scope=bench"
    js = s.get(u, headers=H, timeout=60).json()
    res = js.get("results") or []
    top = []
    for r in res[:5]:
        t = next((x[6:] for x in (r.get("tags") or []) if x.startswith("bench-")), None)
        top.append((t, r.get("score"), r.get("sim")))
    rows.append({"id": q["id"], "gold": q.get("gold", []), "res": top,
                 "s1": top[0][1] if top else None})

real = [r for r in rows if not r["id"].startswith("N")]
neg_ = [r for r in rows if r["id"].startswith("N")]
print("真题最高分：", "中位 %.3f  最低 %.3f" % (
    statistics.median([r["s1"] for r in real]), min(r["s1"] for r in real)))
print("假题最高分：", "中位 %.3f  最低 %.3f  最高 %.3f" % (
    statistics.median([r["s1"] for r in neg_]), min(r["s1"] for r in neg_),
    max(r["s1"] for r in neg_)))

print("\n假题逐条最高分：")
for r in neg_:
    print("  %s  %.3f  (第二名 %.3f)" % (r["id"], r["s1"], r["res"][1][1] if len(r["res"]) > 1 else -1))

print("\n扫阈值：")
best = None
for th in [x / 100 for x in range(30, 101, 2)]:
    hit1 = sum(1 for r in real if r["res"] and r["res"][0][1] >= th and
               r["res"][0][0] in r["gold"])
    hard = sum(1 for r in neg_ if r["res"] and r["res"][0][1] >= th)
    if hard == 0 and (best is None or hit1 > best[1]):
        best = (th, hit1)
    if th in (0.40, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75):
        print("  阈值 %.2f -> 真题@1 %d/48，假题硬答 %d/12" % (th, hit1, hard))
print("零硬答前提下最好的阈值：", best)
json.dump(rows, open(os.path.join(BENCH, "results", "mnemo_scores.json"), "w",
                     encoding="utf-8"), ensure_ascii=False, indent=1)
