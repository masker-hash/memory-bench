# -*- coding: utf-8 -*-
"""Sys2 (sys2ai 2.2.1) 在 82 条语料 / 48 题上的同口径跑分。

关键约束（决定了这个数能不能和 mnemo 放同一张表）：
- infer=False：入库不做 LLM 抽取，一条语料 = 一条记忆，金标 id 不断
- 嵌入用本地 bge-small-zh-v1.5（和 mnemo 同一个模型，512 维）
- 只换检索实现：Sys2 的 qdrant 向量检索 + 它的默认打分
"""
import sys, json, time, os, shutil

RERANK_SP = r"F:\AI-WORK\记忆库\.venv-rerank\Lib\site-packages"
if RERANK_SP not in sys.path:
    sys.path.insert(0, RERANK_SP)

import numpy as np
import torch
from transformers import AutoTokenizer, AutoModel

import sys2.utils.factory as factory
from sys2 import Memory
from sys2.configs.embeddings.base import BaseEmbedderConfig

MODEL_DIR = r"F:\AI-WORK\记忆库\models\bge-small-zh-v1.5"
_BANK = (sys.argv[1] if len(sys.argv) > 1 else "v1")
BENCH = (r"F:\AI-WORK\记忆库\题库-外挂\bench" if _BANK == "v1" else os.path.join(r"F:\AI-WORK\记忆库\题库-外挂\bench", _BANK))
WORK = r"F:\Temp\dsh-root\sys2"
DIM = 512


class BgeLocal:
    """最小可用的 bge 嵌入器，接口对齐 sys2 EmbeddingBase。"""

    def __init__(self, cfg=None):
        self.config = cfg or BaseEmbedderConfig()
        self.tok = AutoTokenizer.from_pretrained(MODEL_DIR)
        self.model = AutoModel.from_pretrained(MODEL_DIR).eval()
        torch.set_num_threads(4)

    @torch.no_grad()
    def _enc(self, texts):
        batch = self.tok(texts, padding=True, truncation=True, max_length=512, return_tensors="pt")
        out = self.model(**batch)
        # bge 用 CLS 池化
        v = out.last_hidden_state[:, 0]
        v = torch.nn.functional.normalize(v, p=2, dim=1)
        return v.cpu().numpy().astype(np.float32)

    def embed(self, text, memory_action=None):
        return self._enc([text])[0].tolist()

    def embed_batch(self, texts, memory_action="add"):
        return [x.tolist() for x in self._enc(list(texts))]


def build_memory():
    emb = BgeLocal()
    factory.EmbedderFactory.create = staticmethod(lambda *a, **k: emb)

    if os.path.isdir(os.path.join(WORK, "qdrant")):
        shutil.rmtree(os.path.join(WORK, "qdrant"), ignore_errors=True)
    os.makedirs(WORK, exist_ok=True)

    cfg = {
        "vector_store": {
            "provider": "qdrant",
            "config": {
                "collection_name": "bench",
                "embedding_model_dims": DIM,
                "path": os.path.join(WORK, "qdrant"),
                "on_disk": True,
            },
        },
        # infer=False 时不会被调用，仅占位
        "llm": {"provider": "openai", "config": {"api_key": "sk-dummy", "model": "gpt-4o-mini"}},
        "embedder": {"provider": "openai", "config": {}},
        "history_db_path": os.path.join(WORK, "history.db"),
        "version": "v1.1",
    }
    return Memory.from_config(cfg)


def load_jsonl(p):
    with open(p, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def main():
    corpus = load_jsonl(os.path.join(BENCH, "corpus.jsonl"))
    qs = load_jsonl(os.path.join(BENCH, "questions.jsonl"))

    m = build_memory()

    # 注：Sys2 OSS 的 add() 不接受 timestamp 参数，无法通过时间戳做对照；
    # 排序层无时间衰减（utils/scoring.py：score = semantic + bm25 + entity）。
    t0 = time.time()
    id2mid = {}
    for idx, d in enumerate(corpus):
        r = m.add(
            d["title"] + "。" + d["content"],
            user_id="bench",
            infer=False,
            metadata={"mid": d["id"]},
        )
        for item in (r.get("results") or []):
            id2mid[item.get("id")] = d["id"]
    add_s = time.time() - t0

    allm = m.get_all(filters={"user_id": "bench"}, top_k=1000)
    rows_all = allm.get("results", allm) if isinstance(allm, dict) else allm
    for it in rows_all:
        mid = (it.get("metadata") or {}).get("mid")
        if mid:
            id2mid[it.get("id")] = mid
    print(f"入库 {len(corpus)} 条，库内 {len(rows_all)} 条，id 映射 {len(id2mid)} 个，用时 {add_s:.1f}s")

    lat, rows = [], []
    for q in qs:
        t = time.time()
        res = m.search(q["q"], top_k=5, filters={"user_id": "bench"}, threshold=0.0)
        lat.append((time.time() - t) * 1000)
        hits = res.get("results", res) if isinstance(res, dict) else res
        got = [(id2mid.get(h.get("id")) or (h.get("metadata") or {}).get("mid")) for h in hits]
        got = [g for g in got if g][:5]
        rank = 99
        for g in q["gold"]:
            if g in got:
                rank = min(rank, got.index(g) + 1)
        rows.append({"id": q["id"], "band": q["band"], "rank": rank, "got": len(got), "top": got[:5]})

    n = len(rows)
    h = lambda k: sum(1 for r in rows if r["rank"] <= k)
    mrr = sum(1 / r["rank"] for r in rows if r["rank"] <= 5) / n
    lat.sort()
    print(f"\n[Sys2 + bge-small infer=False] @1={h(1)}/{n}={100*h(1)/n:.1f}%  @3={100*h(3)/n:.1f}%  @5={100*h(5)/n:.1f}%  MRR={mrr:.3f}")
    print(f"  平均返回 {sum(r['got'] for r in rows)/n:.1f} 条 | p50={lat[n//2]:.1f}ms  p95={lat[int(n*0.95)]:.1f}ms")
    for b in ["fact", "alias", "hard", "superseded", "pref", "event", "time", "multi"]:
        s = [r for r in rows if r["band"] == b]
        print(f"  {b:11s} {sum(1 for r in s if r['rank']==1)}/{len(s)}")

    print("\n失败题（rank>1）：")
    for r in rows:
        if r["rank"] > 1:
            print(f"  {r['id']} {r['band']} rank={r['rank']} top={r['top']}")

    out = os.path.join(WORK, ("sys2_result.json" if _BANK == "v1"
                              else "sys2_result_v2.json" if _BANK == "v2"
                              else "sys2_result_%s.json" % _BANK))
    json.dump({"rows": rows, "add_s": add_s}, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\nDONE ->", out)


if __name__ == "__main__":
    main()
