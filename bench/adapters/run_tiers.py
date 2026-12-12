# -*- coding: utf-8 -*-
"""噪声分档跑分：同一套 62 道题，在 118 / 318 / 1118 条语料的池子里各跑一遍。

跑四个东西：关键词基线、假向量基线、两者融合、国产嵌入模型3-Embedding-0.6B（及格线）。
同时记每题平均检索耗时（池子越大越慢，这个数本身就是结论的一半）。

用法：
    python run_tiers.py          # 只跑三个免费基线（几秒）
    python run_tiers.py --国产嵌入模型   # 加上 国产嵌入模型（慢，约 5 到 10 分钟）
"""
import io
import json
import os
import sys
import time

import numpy as np

B = r"F:\AI-WORK\记忆库\题库-外挂\bench"
sys.path.insert(0, B)
import run_bench as R  # noqa: E402

TIERS = [("v2", "118 条（现在）"), ("v2_noise200", "318 条"), ("v2_noise1000", "1118 条")]


def load(p):
    with io.open(p, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def rank_of(ids_ranked, gold):
    for i, d in enumerate(ids_ranked):
        if d in gold:
            return i + 1
    return 99


def main():
    use_国产嵌入模型 = "--国产嵌入模型" in sys.argv
    model = tok = None
    if use_国产嵌入模型:
        import torch
        from transformers import AutoModel, AutoTokenizer
        md = r"F:\AI-WORK\记忆库\models\国产嵌入模型3-emb-0.6b"
        tok = AutoTokenizer.from_pretrained(md, padding_side="left")
        model = AutoModel.from_pretrained(md, torch_dtype=torch.float32).eval()
        torch.set_num_threads(os.cpu_count() or 4)
        TASK = "Given a user question about their personal life, retrieve the memory passage that answers it"

        def enc(texts, batch=8, prefix=""):
            outs = []
            for i in range(0, len(texts), batch):
                chunk = [prefix + t for t in texts[i:i + batch]]
                b = tok(chunk, padding=True, truncation=True, max_length=256, return_tensors="pt")
                with torch.no_grad():
                    h = model(**b).last_hidden_state[:, -1]
                outs.append(torch.nn.functional.normalize(h, p=2, dim=1))
            return torch.cat(outs).numpy()

    out = {}
    for tier, label in TIERS:
        d = os.path.join(B, tier)
        corpus = load(os.path.join(d, "corpus.jsonl"))
        qs = load(os.path.join(d, "questions.jsonl"))
        ids = [c["id"] for c in corpus]
        docs = [c["title"] + "。" + c["content"] for c in corpus]

        bm, ve = R.BM25(corpus), R.Vec(corpus)

        def order(scores):
            return [ids[i] for i in np.argsort(-np.asarray(scores))]

        res = {}
        for tag, fn in (("lex", lambda q: order(bm.rank(q))),
                        ("vec", lambda q: order(ve.rank(q))),
                        ("hybrid", lambda q: order(R.title_boost(q, corpus, R.rrf(bm.rank(q), ve.rank(q)))))):
            t0 = time.time()
            hits = 0
            per = {}
            for q in qs:
                r = rank_of(fn(q["q"]), q["gold"])
                hits += r == 1
                per[q["band"]] = per.get(q["band"], [0, 0])
                per[q["band"]][1] += 1
                per[q["band"]][0] += r == 1
            ms = 1000 * (time.time() - t0) / len(qs)
            res[tag] = {"at1": 100.0 * hits / len(qs), "hit": hits, "n": len(qs),
                        "ms": round(ms, 1), "bands": {k: v[0] for k, v in per.items()}}

        if use_国产嵌入模型:
            t0 = time.time()
            D = enc(docs, batch=8)
            Q = enc([q["q"] for q in qs], batch=8, prefix="Instruct: " + TASK + "\nQuery: ")
            S = Q @ D.T
            ms_all = 1000 * (time.time() - t0) / len(qs)
            hits = 0
            per = {}
            for k, q in enumerate(qs):
                r = rank_of([ids[i] for i in np.argsort(-S[k])], q["gold"])
                hits += r == 1
                per[q["band"]] = per.get(q["band"], [0, 0])
                per[q["band"]][1] += 1
                per[q["band"]][0] += r == 1
            res["国产嵌入模型"] = {"at1": 100.0 * hits / len(qs), "hit": hits, "n": len(qs),
                           "ms": round(ms_all, 1), "bands": {k2: v2[0] for k2, v2 in per.items()}}

        out[tier] = {"label": label, "corpus": len(corpus), **res}
        print("\n%s（%s，%d 条）" % (tier, label, len(corpus)))
        for tag in ("lex", "vec", "hybrid", "国产嵌入模型"):
            if tag in res:
                print("   %-7s @1 %5.1f%%  (%d/%d)  每题 %5.1f ms  time %d/8 multi %d/4" % (
                    tag, res[tag]["at1"], res[tag]["hit"], res[tag]["n"], res[tag]["ms"],
                    res[tag]["bands"].get("time", 0), res[tag]["bands"].get("multi", 0)))

    with io.open(os.path.join(B, "results", "tiers.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("\n-> results\\tiers.json")


if __name__ == "__main__":
    main()
