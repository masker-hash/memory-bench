# -*- coding: utf-8 -*-
"""公平性体检：每道题有多少条「疑似候选」，金标是不是唯一候选。

判据：把问句和每一条语料都切成字符二元组，去掉全库常见的（df>3），
剩下的罕见二元组只要有一条同时出现在问句和某条记忆里，这条记忆就算「疑似候选」。

v1 里 48 道题的候选数几乎都是 1——只有金标，所以「谁包含那几个字」就等于「谁对」，
这叫题目自己把答案说漏了。v2 加同话题干扰之后，候选数应该明显变大，
金标变回「候选里最该选的那一条」，才轮到语义发挥作用。
"""
import json, os, sys
from collections import Counter

B = r"F:\AI-WORK\记忆库\题库-外挂\bench"


def grams(s):
    s = "".join(s.split())
    return {s[i:i + 2] for i in range(len(s) - 1)}


def audit(setname):
    d = B if setname == "v1" else os.path.join(B, "v2")
    corpus = [json.loads(l) for l in open(os.path.join(d, "corpus.jsonl"), encoding="utf-8")]
    qs = [json.loads(l) for l in open(os.path.join(d, "questions.jsonl"), encoding="utf-8")]
    df = Counter()
    dg = {}
    for doc in corpus:
        g = grams(doc["title"] + doc["content"])
        dg[doc["id"]] = g
        df.update(g)
    rare = {g for g, n in df.items() if n <= 3}

    uniq = multi = 0
    rows = []
    for q in qs:
        qg = grams(q["q"]) & rare
        cand = [doc["id"] for doc in corpus if qg & dg[doc["id"]]]
        gold_in = [g for g in q["gold"] if g in cand]
        others = [c for c in cand if c not in q["gold"]]
        unique = bool(gold_in) and not others
        uniq += unique
        multi += (not unique)
        rows.append({"id": q["id"], "band": q["band"], "q": q["q"],
                     "cand": len(cand), "gold_hit": bool(gold_in),
                     "others": others[:6], "unique": unique})
    print(f"\n[{setname}] 语料 {len(corpus)} 条")
    print(f"  金标是唯一候选：{uniq}/{len(qs)} 题（{uniq/len(qs)*100:.0f}%）")
    print(f"  候选 >1 或金标未命中：{len(qs)-uniq} 题")
    amb = [r for r in rows if r["others"] and r["cand"] >= 2]
    print(f"  其中「有同话题干扰项」的：{len(amb)} 题")
    return rows


if __name__ == "__main__":
    out = {}
    for s in ("v1", "v2"):
        out[s] = audit(s)
    print("\nv2 里不再是唯一候选的题：")
    for r in out["v2"]:
        if not r["unique"]:
            print(f"  {r['id']} {r['band']:10s} 候选{r['cand']:2d} 干扰{','.join(r['others']) or '—'}「{r['q']}」")
    json.dump(out, open(os.path.join(B, "results", "leak_v2.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("\n-> results/leak_v2.json")
