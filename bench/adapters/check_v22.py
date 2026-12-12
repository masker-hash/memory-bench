# -*- coding: utf-8 -*-
"""v2.2 快检：三个免费基线（关键词 / 假向量 / 两者融合）跑一遍新题，按档看分并列出没进第一的题。

不加载任何模型，几秒出结果。用来在重跑 国产嵌入模型 / 国外某库 / Z.mnemo 之前先确认题库本身没写坏。
用法：python check_v22.py
"""
import json
import os
import sys

B = r"F:\AI-WORK\记忆库\题库-外挂\bench"
V2 = os.path.join(B, "v2")
sys.path.insert(0, B)
import run_bench as R  # noqa: E402

BAND = ["fact", "alias", "hard", "superseded", "pref", "event", "time", "multi"]


def load(p):
    with open(p, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


corpus = load(os.path.join(V2, "corpus.jsonl"))
qs = load(os.path.join(V2, "questions.jsonl"))
neg = load(os.path.join(V2, "questions_absent.jsonl"))

ids = {c["id"] for c in corpus}
bad = [q["id"] for q in qs for g in q["gold"] if g not in ids]
print("语料 %d｜真题 %d｜假题 %d｜金标缺失 %s" % (len(corpus), len(qs), len(neg), bad or "无"))

bm, ve = R.BM25(corpus), R.Vec(corpus)
hy = lambda q: R.title_boost(q, corpus, R.rrf(bm.rank(q), ve.rank(q)))

for tag, fn in (("关键词", bm.rank), ("假向量", ve.rank), ("融合", hy)):
    rows, _ = R.evaluate(lambda q, f=fn: f(q), corpus, qs, k=5)
    at1 = sum(1 for r in rows if r["rank"] == 1)
    print("\n%s  @1 %d/%d = %.1f%%" % (tag, at1, len(rows), 100.0 * at1 / len(rows)))
    for b in BAND:
        s = [r for r in rows if r["band"] == b]
        if s:
            print("   %-11s %d/%d" % (b, sum(1 for r in s if r["rank"] == 1), len(s)))
    miss = [r for r in rows if r["rank"] > 1]
    print("   没进第一：" + ", ".join("%s(#%d)" % (r["id"], r["rank"]) for r in miss))
