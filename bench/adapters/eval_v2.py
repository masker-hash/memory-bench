# -*- coding: utf-8 -*-
"""同一套打分逻辑，跑 v1 和 v2，看「关键词」和「语义」的差距有没有拉开。

用法：
  python eval_v2.py            # 跑词面两个基线 + 混合
  python eval_v2.py --国产嵌入模型     # 再加载 国产嵌入模型3-Embedding-0.6B 当标准线（慢，约 2 分钟）
"""
import argparse, json, os, sys, time

B = r"F:\AI-WORK\记忆库\题库-外挂\bench"
TASK = "Given a user question about their personal life, retrieve the memory passage that answers it"
sys.path.insert(0, B)
import run_bench as R  # noqa: E402


def load_set(name):
    d = B if name == "v1" else os.path.join(B, "v2")
    return (R.load_jsonl(os.path.join(d, "corpus.jsonl")),
            R.load_jsonl(os.path.join(d, "questions.jsonl")))


def table(rows, lat, tag):
    n = len(rows)
    at1 = sum(1 for r in rows if r["rank"] == 1) / n
    at3 = sum(1 for r in rows if r["rank"] <= 3) / n
    at5 = sum(1 for r in rows if r["rank"] <= 5) / n
    lat = sorted(lat)
    print(f"{tag:22}{at1*100:6.1f}%{at3*100:7.1f}%{at5*100:7.1f}%   p50 {lat[len(lat)//2]:.1f}ms")
    return at1, rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--国产嵌入模型", action="store_true")
    a = ap.parse_args()

    print(f"{'':22}{'@1':>7}{'@3':>7}{'@5':>7}")
    print("-" * 60)
    out = {}
    for name in ("v1", "v2"):
        corpus, qs = load_set(name)
        bm = R.BM25(corpus)
        ve = R.Vec(corpus)
        hy = lambda q: R.title_boost(q, corpus, R.rrf(bm.rank(q), ve.rank(q)))
        for tag, fn in (("lex", bm.rank), ("vec", ve.rank), ("hybrid", hy)):
            rows, lat = R.evaluate(lambda q, f=fn: f(q), corpus, qs, k=5)
            at1, _ = table(rows, lat, f"{name}/{tag}")
            out[f"{name}_{tag}"] = at1
        print()

    if a.国产嵌入模型:
        os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
        import torch
        import torch.nn.functional as F
        from transformers import AutoTokenizer, AutoModel

        model_dir = r"F:\AI-WORK\记忆库\models\国产嵌入模型3-emb-0.6b"
        tok = AutoTokenizer.from_pretrained(model_dir, padding_side="left")
        model = AutoModel.from_pretrained(model_dir, dtype=torch.float32).eval()
        torch.set_num_threads(os.cpu_count() or 4)

        @torch.no_grad()
        def enc(texts, batch=8):
            outs = []
            for i in range(0, len(texts), batch):
                inp = tok(texts[i:i + batch], padding=True, truncation=True,
                          max_length=256, return_tensors="pt")
                h = model(**inp).last_hidden_state[:, -1]
                outs.append(F.normalize(h, p=2, dim=1))
            return torch.cat(outs)

        for name in ("v1", "v2"):
            corpus, qs = load_set(name)
            docs = enc([d["title"] + "。" + d["content"] for d in corpus])
            qv = enc([f"Instruct: {TASK}\nQuery: {q['q']}" for q in qs])
            sim = qv @ docs.T
            rows, lat = [], []
            for i, q in enumerate(qs):
                t0 = time.perf_counter()
                order = sim[i].argsort(descending=True)[:5].tolist()
                ids = [corpus[j]["id"] for j in order]
                rank = min([ids.index(g) + 1 for g in q["gold"] if g in ids], default=99)
                rows.append({"id": q["id"], "rank": rank, "band": q.get("band", "")})
                lat.append((time.perf_counter() - t0) * 1000)
            at1, _ = table(rows, lat, f"{name}/国产嵌入模型")
            out[f"{name}_国产嵌入模型"] = at1
            if name == "v2":
                for b in ("fact", "alias", "hard", "superseded", "pref", "event"):
                    s = [x for x in rows if x["band"] == b]
                    print(f"    {b:11s}{sum(1 for x in s if x['rank']==1)}/{len(s)}")
                print("    没进第一的题：", ", ".join(f"{x['id']}(#{x['rank']})"
                      for x in rows if x["rank"] > 1))
            json.dump({r["id"]: r["rank"] for r in rows},
                      open(os.path.join(B, "results", f"国产嵌入模型_{name}.json"), "w"), indent=0)

    print()
    for k in ("lex", "vec", "hybrid", "国产嵌入模型"):
        if f"v1_{k}" in out and f"v2_{k}" in out:
            print(f"{k:8}v1 {out['v1_'+k]*100:5.1f}%  ->  v2 {out['v2_'+k]*100:5.1f}%"
                  f"   变化 {(out['v2_'+k]-out['v1_'+k])*100:+.1f} 个百分点")


if __name__ == "__main__":
    main()
