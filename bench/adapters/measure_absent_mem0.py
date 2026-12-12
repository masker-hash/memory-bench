# -*- coding: utf-8 -*-
"""国外某库 在 12 条负样本上的表现（threshold 0.0 与默认 0.1 各一遍）。"""
import sys, os, json
sys.path.insert(0, r"F:\AI-WORK\记忆库\repo\bench\adapters")
import run_国外某库 as R

corpus = R.load_jsonl(os.path.join(R.BENCH, "corpus.jsonl"))
absent = R.load_jsonl(os.path.join(R.BENCH, "questions_absent.jsonl"))

m = R.build_memory()
for d in corpus:
    m.add(d["title"] + "。" + d["content"], user_id="bench", infer=False, metadata={"mid": d["id"]})

for thr in (0.0, 0.1):
    rows = []
    for q in absent:
        res = m.search(q["q"], top_k=5, filters={"user_id": "bench"}, threshold=thr)
        hits = res.get("results", res) if isinstance(res, dict) else res
        sc = [h.get("score", 0.0) for h in hits]
        rows.append((len(hits), max(sc) if sc else 0.0))
    hit = sum(1 for n, _ in rows if n > 0)
    print(f"国外某库 threshold={thr}: {hit}/12 条有返回  平均返回 {sum(n for n,_ in rows)/12:.1f} 条  "
          f"top1 均分 {sum(s for _,s in rows)/12:.3f}  范围 {min(s for _,s in rows):.3f}–{max(s for _,s in rows):.3f}")

# 正样本参照
pos = R.load_jsonl(os.path.join(R.BENCH, "questions.jsonl"))
sc_pos = []
for q in pos:
    res = m.search(q["q"], top_k=5, filters={"user_id": "bench"}, threshold=0.0)
    hits = res.get("results", res) if isinstance(res, dict) else res
    if hits:
        sc_pos.append(hits[0].get("score", 0.0))
print(f"\n参照：正样本 48 题 国外某库 top1 均分 {sum(sc_pos)/len(sc_pos):.3f}（{min(sc_pos):.3f}–{max(sc_pos):.3f}）")
