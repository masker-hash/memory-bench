# -*- coding: utf-8 -*-
"""0.55 扩题离线基线：不连库、不联网，用现役 run_bench.py 自带的三套离线基线
（lex = BM25 词面；vec = 哈希向量；hybrid = 两者 + 标题加成融合）把追问 30 道
（raw / ctx）与溯源 110 道全量跑一遍，再交给 0.55-判分.py 算分。

用途：给真库试点数字一个「地板/对照组」——
· 基线已经拿满的项，说明题在考关键词或同义复述，区分度有限；
· 基线明显低、真库明显高，才算题真的量出了记忆检索的差别。

闸门（--gate-entity）：逐题检查所有实体误归属矛盾题（SRC-N19 起），任何一道在
任一套基线上金标排第 1 就报红（退出码 1），防止「claim 掺进金标自身细节」或
「关键词太直白」的题混进候选。可用 --src-file 指向草稿文件，先筛再入档。

用法：
  python tools/0.55-词面基线.py                 # 三套基线都跑
  python tools/0.55-词面基线.py --backend lex   # 只跑词面
  python tools/0.55-词面基线.py --out 结果.json
  python tools/0.55-词面基线.py --gate-entity   # 实体误归属题基线闸门（CI 用）
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
BENCH = ROOT / "bench"


def load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def load_jsonl(p):
    return [json.loads(l) for l in Path(p).read_text(encoding="utf-8").splitlines() if l.strip()]


def top_ids(rank_fn, corpus, query, k=5):
    scores = rank_fn(query)
    order = sorted(range(len(scores)), key=lambda i: -scores[i])[:k]
    return [corpus[i]["id"] for i in order]


def is_entity_misattr(rid):
    m = re.match(r"^SRC-N(\d+)$", rid or "")
    return bool(m) and int(m.group(1)) >= 19


def entity_gate(fns, corpus, src):
    rows = [r for r in src if r.get("src_type") == "contradicted" and is_entity_misattr(r.get("id", ""))]
    print("== 实体误归属基线闸门 ==")
    print("  题数：%d" % len(rows))
    if not rows:
        print("[!!] 没找到实体误归属矛盾题（SRC-N19 起），闸门不能空过")
        return 1
    bad = []
    for n in ("lex", "vec", "hybrid"):
        label, fn = fns[n]
        hits = []
        for r in rows:
            top = top_ids(fn, corpus, r["claim"], 5)
            gold = set(r.get("gold") or [])
            if top and top[0] in gold:
                hits.append(r["id"])
        print("  %s：%d/%d 道金标排第 1%s" % (
            label, len(hits), len(rows), ("（" + "、".join(hits) + "）") if hits else ""))
        bad.extend((label, rid) for rid in hits)
    if bad:
        for label, rid in bad:
            print("[!!] %s 在 %s 基线命中金标第 1，判别力不足，不能进候选" % (rid, label))
        print("不通过 %d 处" % len(bad))
        return 1
    print("全过：%d 道实体误归属题金标在三套基线均未排第 1" % len(rows))
    return 0


def run_one(rank_fn, corpus, corpus_map, fu, src, scorer):
    ans_raw = [{"id": r["id"], "top": top_ids(rank_fn, corpus, r["q"])} for r in fu]
    ans_ctx = [{"id": r["id"], "top": top_ids(rank_fn, corpus, r["prev_q"] + "\n" + r["q"])} for r in fu]
    ans_src = [{"id": r["id"], "top": top_ids(rank_fn, corpus, r["claim"]), "refuse": False} for r in src]
    s_raw = scorer.score_fu({r["id"]: {"top": r["top"], "refuse": False} for r in ans_raw}, fu)
    s_ctx = scorer.score_fu({r["id"]: {"top": r["top"], "refuse": False} for r in ans_ctx}, fu)
    s_src = scorer.score_src({r["id"]: {"top": r["top"], "refuse": False} for r in ans_src}, src, corpus_map)
    return {"fu_raw": s_raw, "fu_ctx": s_ctx, "src": s_src,
            "ans_raw": ans_raw, "ans_ctx": ans_ctx, "ans_src": ans_src}


def print_one(name, d):
    s_raw, s_ctx, s_src = d["fu_raw"], d["fu_ctx"], d["src"]
    print("== %s ==" % name)
    print("  追问 raw：@1 %d/%d = %.1f%%，@3 %d/%d，@5 %d/%d，MRR@5 %.3f" % (
        s_raw["hit@1"], s_raw["n"], 100 * s_raw["rate@1"], s_raw["hit@3"], s_raw["n"],
        s_raw["hit@5"], s_raw["n"], s_raw["mrr@5"]))
    print("  追问 ctx：@1 %d/%d = %.1f%%，@3 %d/%d，@5 %d/%d，MRR@5 %.3f" % (
        s_ctx["hit@1"], s_ctx["n"], 100 * s_ctx["rate@1"], s_ctx["hit@3"], s_ctx["n"],
        s_ctx["hit@5"], s_ctx["n"], s_ctx["mrr@5"]))
    print("  gain@1 = %+d 道" % (s_ctx["hit@1"] - s_raw["hit@1"]))
    print("  溯源支持：cite@1 %d/%d = %.1f%%，evidence@1 %d/%d = %.1f%%" % (
        s_src["cite@1"], s_src["n_supported"], 100 * s_src["cite_rate@1"],
        s_src["evidence@1"], s_src["n_supported"], 100 * s_src["evidence_rate@1"]))
    for st, g in sorted((s_src.get("by_style") or {}).items()):
        print("    %s：cite@1 %d/%d = %.1f%%，evidence@1 %d/%d = %.1f%%" % (
            st, g["cite@1"], g["n"], 100 * g["cite_rate@1"],
            g["evidence@1"], g["n"], 100 * g["evidence_rate@1"]))
    print("  溯源矛盾：refute@1 %d/%d = %.1f%%，refute_evidence@1 %d/%d = %.1f%%" % (
        s_src["refute@1"], s_src["n_contradicted"], 100 * s_src["refute_rate@1"],
        s_src["refute_evidence@1"], s_src["n_contradicted"], 100 * s_src["refute_evidence_rate@1"]))
    if s_src["cite_miss"]:
        print("    cite 未中第一：%s" % " ".join("%s:%s" % x for x in s_src["cite_miss"]))
    if s_src["evidence_miss"]:
        print("    evidence 未过：%s" % " ".join("%s:%s" % x for x in s_src["evidence_miss"]))
    if s_src["refute_miss"]:
        print("    refute 未中第一：%s" % " ".join("%s:%s" % x for x in s_src["refute_miss"]))
    if s_src["refute_evidence_miss"]:
        print("    refute_evidence 未过：%s" % " ".join("%s:%s" % x for x in s_src["refute_evidence_miss"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", default="all", choices=["all", "lex", "vec", "hybrid"])
    ap.add_argument("--out", help="把逐题答案与分数写进这个 JSON")
    ap.add_argument("--gate-entity", action="store_true",
                    help="实体误归属题基线闸门：任一题在任一基线金标排第 1 就失败（CI 用）")
    ap.add_argument("--src-file", help="只给 --gate-entity 用：先筛草稿文件，默认 tools/0.55-候选-溯源.jsonl")
    a = ap.parse_args()

    rb = load_mod("mb_run_bench", BENCH / "run_bench.py")
    scorer = load_mod("mb_055_score", TOOLS / "0.55-判分.py")
    corpus = load_jsonl(BENCH / "v2" / "corpus.jsonl")
    corpus_map = {r["id"]: r for r in corpus}
    fu = load_jsonl(TOOLS / "0.55-候选-追问.jsonl")
    src = load_jsonl(Path(a.src_file) if a.src_file else TOOLS / "0.55-候选-溯源.jsonl")

    lex = rb.BM25(corpus)

    def mk_hybrid(query):
        s1 = rb.title_boost(query, corpus, lex.rank(query))
        s2 = rb.title_boost(query, corpus, vec.rank(query))
        return rb.rrf(s1, s2)

    vec = None
    if a.gate_entity or a.backend in ("all", "vec", "hybrid"):
        vec = rb.Vec(corpus)
    fns = {
        "lex": ("词面 BM25", lambda q: lex.rank(q)),
        "vec": ("哈希向量", lambda q: vec.rank(q)),
        "hybrid": ("词面+向量融合", mk_hybrid),
    }
    if a.gate_entity:
        return entity_gate(fns, corpus, src)
    names = ["lex", "vec", "hybrid"] if a.backend == "all" else [a.backend]
    detail = {}
    for n in names:
        label, fn = fns[n]
        detail[n] = run_one(fn, corpus, corpus_map, fu, src, scorer)
        print_one(label, detail[n])
    if a.out:
        Path(a.out).write_text(json.dumps(detail, ensure_ascii=False, indent=1), encoding="utf-8")
        print("明细已写：%s" % a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())