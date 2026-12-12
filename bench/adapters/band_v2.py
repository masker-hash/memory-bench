# -*- coding: utf-8 -*-
"""分档对比 + v2 负样本体检。

用法：
  python band_v2.py            # 只有词面两个基线的分档
  python band_v2.py --国产嵌入模型     # 再加 国产嵌入模型 的分档与假题打分
"""
import argparse, json, os, sys, time

B = r"F:\AI-WORK\记忆库\题库-外挂\bench"
TASK = "Given a user question about their personal life, retrieve the memory passage that answers it"
sys.path.insert(0, B)
import run_bench as R  # noqa: E402

BANDS = ("fact", "alias", "hard", "superseded", "pref", "event")


def load(name):
    d = B if name == "v1" else os.path.join(B, "v2")
    return (R.load_jsonl(os.path.join(d, "corpus.jsonl")),
            R.load_jsonl(os.path.join(d, "questions.jsonl")),
            R.load_jsonl(os.path.join(d, "questions_absent.jsonl")))


def bands(rows, tag):
    s = []
    for b in BANDS:
        x = [r for r in rows if r["band"] == b]
        s.append(f"{b[:4]} {sum(1 for r in x if r['rank']==1)}/{len(x)}")
    print(f"  {tag:10s}" + "  ".join(s))


ap = argparse.ArgumentParser()
ap.add_argument("--国产嵌入模型", action="store_true")
a = ap.parse_args()

data = {n: load(n) for n in ("v1", "v2")}
for n in ("v1", "v2"):
    corpus, qs, neg = data[n]
    bm, ve = R.BM25(corpus), R.Vec(corpus)
    hy = lambda q: R.title_boost(q, corpus, R.rrf(bm.rank(q), ve.rank(q)))
    print(f"[{n}] 语料 {len(corpus)}｜题 {len(qs)}｜假题 {len(neg)}")
    for tag, fn in (("lex", bm.rank), ("vec", ve.rank), ("hybrid", hy)):
        rows, _ = R.evaluate(lambda q, f=fn: f(q), corpus, qs, k=5)
        bands(rows, tag)

if a.国产嵌入模型:
    import torch, torch.nn.functional as F
    from transformers import AutoTokenizer, AutoModel
    M = r"F:\AI-WORK\记忆库\models\国产嵌入模型3-emb-0.6b"
    tok = AutoTokenizer.from_pretrained(M, padding_side="left")
    model = AutoModel.from_pretrained(M, dtype=torch.float32).eval()
    torch.set_num_threads(os.cpu_count() or 4)

    @torch.no_grad()
    def enc(ts, bs=8):
        o = []
        for i in range(0, len(ts), bs):
            inp = tok(ts[i:i + bs], padding=True, truncation=True, max_length=256, return_tensors="pt")
            o.append(F.normalize(model(**inp).last_hidden_state[:, -1], p=2, dim=1))
        return torch.cat(o)

    summary = {}
    for n in ("v1", "v2"):
        corpus, qs, neg = data[n]
        D = enc([d["title"] + "。" + d["content"] for d in corpus])
        Q = enc([f"Instruct: {TASK}\nQuery: {q['q']}" for q in qs])
        N = enc([f"Instruct: {TASK}\nQuery: {q['q']}" for q in neg])
        sim, sneg = Q @ D.T, N @ D.T
        rows = []
        for i, q in enumerate(qs):
            ids = [corpus[j]["id"] for j in sim[i].argsort(descending=True)[:5].tolist()]
            rows.append({"id": q["id"], "band": q["band"],
                         "rank": min([ids.index(g) + 1 for g in q["gold"] if g in ids], default=99)})
        print(f"\n[{n}] 国产嵌入模型3-Embedding-0.6B")
        bands(rows, "国产嵌入模型")
        pos = sorted(float(sim[i].max()) for i in range(len(qs)))
        ng = sorted(float(sneg[k].max()) for k in range(len(neg)))
        print(f"  真题最高分 {pos[0]:.3f}–{pos[-1]:.3f}（中位 {pos[len(pos)//2]:.3f}）")
        print(f"  假题最高分 {ng[0]:.3f}–{ng[-1]:.3f}（中位 {ng[len(ng)//2]:.3f}）")
        for t in (0.35, 0.40, 0.45, 0.50):
            ok = sum(1 for p in pos if p >= t)
            fake = sum(1 for s in ng if s >= t)
            print(f"  阈值 {t:.2f} → 真题答出 {ok}/{len(pos)}，假题硬答 {fake}/{len(ng)}")
        summary[n] = {"pos": pos, "neg": ng}

    print("\n判据复核：假题最高分是否有超过最低真题的")
    for n in ("v1", "v2"):
        s = summary[n]
        print(f"  {n}: 假题最高 {s['neg'][-1]:.3f} vs 真题最低 {s['pos'][0]:.3f}")

print("\n-> results/band_v2.json")
json.dump({}, open(os.path.join(B, "results", "band_v2.json"), "w"), indent=0)
