# -*- coding: utf-8 -*-
"""标准线：国产嵌入模型3-Embedding-0.6B 在这套 60 题上的表现。

它的作用不是"当选手"，是当**合格线 + 题目体检**：
  - 连 国产嵌入模型 都检索不到的题，多半是题目本身有问题（问法太刁、金标不在语料里、或文字重合太少）
  - 国产嵌入模型 的分数区间，给别人的系统一个"到什么程度算正常"的参照
"""
import os, sys, json, time
os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
sys.path.insert(0, r"F:\AI-WORK\记忆库\题库-外挂\bench")

import torch
import torch.nn.functional as F
from transformers import AutoTokenizer, AutoModel
import run_bench as R

MODEL = r"F:\AI-WORK\记忆库\models\国产嵌入模型3-emb-0.6b"
BENCH = r"F:\AI-WORK\记忆库\题库-外挂\bench"
OUT = r"F:\AI-WORK\记忆库\题库-外挂\bench\results\国产嵌入模型_standard.json"

TASK = "Given a user question about their personal life, retrieve the memory passage that answers it"

corpus = R.load_jsonl(os.path.join(BENCH, "corpus.jsonl"))
pos = R.load_jsonl(os.path.join(BENCH, "questions.jsonl"))
neg = R.load_jsonl(os.path.join(BENCH, "questions_absent.jsonl"))

print("加载模型…", flush=True)
tok = AutoTokenizer.from_pretrained(MODEL, padding_side="left")
model = AutoModel.from_pretrained(MODEL, dtype=torch.float32).eval()
torch.set_num_threads(os.cpu_count() or 4)


@torch.no_grad()
def encode(texts, batch=8):
    out = []
    for i in range(0, len(texts), batch):
        chunk = texts[i:i + batch]
        inp = tok(chunk, padding=True, truncation=True, max_length=256, return_tensors="pt")
        h = model(**inp).last_hidden_state[:, -1]          # 国产嵌入模型3 用最后一个 token 做句向量
        out.append(F.normalize(h, p=2, dim=1))
        print(f"  {i + len(chunk)}/{len(texts)}", end="\r", flush=True)
    print()
    return torch.cat(out)


t0 = time.time()
docs = [d["title"] + "。" + d["content"] for d in corpus]
D = encode(docs)
print(f"语料 {len(docs)} 条，用时 {time.time() - t0:.1f}s")

Q = encode([f"Instruct: {TASK}\nQuery: {q['q']}" for q in pos])
N = encode([f"Instruct: {TASK}\nQuery: {q['q']}" for q in neg])

sim = Q @ D.T
sneg = N @ D.T


def rank_of(row, golds):
    order = torch.argsort(row, descending=True).tolist()
    ids = [corpus[i]["id"] for i in order[:5]]
    for g in golds:
        if g in ids:
            return ids.index(g) + 1, ids[0], float(row[order[0]])
    return 99, ids[0], float(row[order[0]])


rows = []
for k, q in enumerate(pos):
    r, top1, s1 = rank_of(sim[k], q["gold"])
    rows.append({"id": q["id"], "band": q["band"], "q": q["q"], "rank": r, "top1": top1, "score": round(s1, 3)})

n = len(rows)
h = lambda k: sum(1 for x in rows if x["rank"] <= k)
print(f"\n[标准线 国产嵌入模型3-Embedding-0.6B] @1={h(1)}/{n}={100*h(1)/n:.1f}%  @3={100*h(3)/n:.1f}%  @5={100*h(5)/n:.1f}%")
for b in ["fact", "alias", "hard", "superseded", "pref", "event"]:
    s = [x for x in rows if x["band"] == b]
    print(f"  {b:11s} {sum(1 for x in s if x['rank']==1)}/{len(s)}")

miss = [x for x in rows if x["rank"] > 1]
print(f"\n连 国产嵌入模型 都挂的题（{len(miss)} 条，疑似题目本身有问题）：")
for x in miss:
    print(f"  {x['id']} {x['band']:10s} rank={x['rank']:2d} score={x['score']:.3f} 「{x['q']}」")

pos_s = [x["score"] for x in rows]
neg_s = [float(sneg[k].max()) for k in range(len(neg))]
print(f"\n正样本 top1 分：{min(pos_s):.3f}–{max(pos_s):.3f}（均 {sum(pos_s)/len(pos_s):.3f}）")
print(f"负样本 top1 分：{min(neg_s):.3f}–{max(neg_s):.3f}（均 {sum(neg_s)/len(neg_s):.3f}）")
sep = sum(1 for s in neg_s if s < min(pos_s))
print(f"负样本落在正样本最低分以下的：{sep}/{len(neg_s)}")

json.dump({"model": "国产嵌入模型/国产嵌入模型3-Embedding-0.6B", "rows": rows,
           "neg": [{"id": neg[k]["id"], "score": round(neg_s[k], 3)} for k in range(len(neg))],
           "at": time.strftime("%Y-%m-%d %H:%M")},
          open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("\nDONE ->", OUT)
