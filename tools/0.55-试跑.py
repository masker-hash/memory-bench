# -*- coding: utf-8 -*-
"""0.55 扩题试跑：对着一套空库灌 118 条语料，问追问档 30 道（raw / ctx 各一遍）
和溯源档 30 道，写下答案并当场算分。

前提：目标库是空库（或只灌过这 118 条），别指向生产库。
用法：
  python tools/0.55-试跑.py --base http://192.168.1.5:7844 --token <t> --arm --write --out-dir bench\\results\\055-试跑

  --arm     灌库前把 alias.ttl_s 设成 1 秒并回读（就绪闸）
  --write   往目标库写 118 条语料（空库才加）
  --map     也可以给一份已有映射 json（corpus id -> 内部 id），就不写库只问
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--token", default="ta_51014cc488ed20ec6daf30f3")
    ap.add_argument("--arm", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--map")
    ap.add_argument("--out-dir", default=str(BENCH / "results" / "055-试跑"))
    a = ap.parse_args()
    base = a.base.rstrip("/")
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    rb = load_mod("mb_run_bench", BENCH / "run_bench.py")
    gate = load_mod("mb_gate", TOOLS / "就绪闸.py")
    scorer = load_mod("mb_055_score", TOOLS / "0.55-判分.py")

    corpus = load_jsonl(BENCH / "v2" / "corpus.jsonl")
    fu = load_jsonl(TOOLS / "0.55-候选-追问.jsonl")
    src = load_jsonl(TOOLS / "0.55-候选-溯源.jsonl")

    if a.arm:
        gate.do_arm(base, a.token)

    if a.map:
        mapping = json.loads(Path(a.map).read_text(encoding="utf-8"))
        if a.write:
            raise SystemExit("--map 与 --write 只能选一个")
    elif a.write:
        _, _, mapping = rb.http_backend(base, a.token, corpus, [], 5)
        (out / "map.json").write_text(json.dumps(mapping, ensure_ascii=False, indent=1), encoding="utf-8")
        print("语料写入完成：%d 条，映射写到 %s" % (len(mapping), out / "map.json"))
    else:
        raise SystemExit("空库要加 --write；已有库请给 --map")

    def ask(batch):
        rows, lat, _ = rb.http_backend(base, a.token, corpus, batch, 5, quiet=True, mapping=mapping)
        return rows, lat

    # 追问档 raw / ctx
    raw_qs = [{"id": r["id"], "band": "followup", "q": r["q"], "gold": r["gold"]} for r in fu]
    ctx_qs = [{"id": r["id"], "band": "followup", "q": r["prev_q"] + "\n" + r["q"], "gold": r["gold"]} for r in fu]
    rows_raw, lat_raw = ask(raw_qs)
    rows_ctx, lat_ctx = ask(ctx_qs)
    ans_raw = [{"id": r["id"], "top": r.get("top") or []} for r in rows_raw]
    ans_ctx = [{"id": r["id"], "top": r.get("top") or []} for r in rows_ctx]
    (out / "fu_raw.answers.json").write_text(json.dumps(ans_raw, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "fu_ctx.answers.json").write_text(json.dumps(ans_ctx, ensure_ascii=False, indent=1), encoding="utf-8")
    s_raw = scorer.score_fu({r["id"]: {"top": r["top"], "refuse": False} for r in ans_raw}, fu)
    s_ctx = scorer.score_fu({r["id"]: {"top": r["top"], "refuse": False} for r in ans_ctx}, fu)
    print("追问档 raw：@1 %d/%d = %.1f%%，@3 %d/%d，@5 %d/%d，MRR@5 %.3f" % (
        s_raw["hit@1"], s_raw["n"], 100 * s_raw["rate@1"], s_raw["hit@3"], s_raw["n"],
        s_raw["hit@5"], s_raw["n"], s_raw["mrr@5"]))
    print("追问档 ctx：@1 %d/%d = %.1f%%，@3 %d/%d，@5 %d/%d，MRR@5 %.3f" % (
        s_ctx["hit@1"], s_ctx["n"], 100 * s_ctx["rate@1"], s_ctx["hit@3"], s_ctx["n"],
        s_ctx["hit@5"], s_ctx["n"], s_ctx["mrr@5"]))
    print("gain@1 = %+d 道" % (s_ctx["hit@1"] - s_raw["hit@1"]))

    # 溯源档：支持 + 矛盾一起问，矛盾题看库自己的 lvl 或空返回算不算拒答
    src_qs = [{"id": r["id"], "band": "provenance", "q": r["claim"], "gold": r["gold"]} for r in src]
    rows_src, lat_src = ask(src_qs)
    by_id = {c["id"]: c for c in src}
    ans_src = []
    for r in rows_src:
        top = r.get("top") or []
        c = by_id.get(r["id"], {})
        refuse = bool(int(r.get("lvl") or 0) >= 2 or not top)
        row = {"id": r["id"], "top": top}
        if c.get("src_type") == "contradicted":
            row["refuse"] = refuse
            row["lvl"] = r.get("lvl", 0)
        ans_src.append(row)
    (out / "src.answers.json").write_text(json.dumps(ans_src, ensure_ascii=False, indent=1), encoding="utf-8")
    corpus_map = {r["id"]: r for r in corpus}
    s_src = scorer.score_src({r["id"]: {"top": r["top"], "refuse": r.get("refuse", False)} for r in ans_src}, src, corpus_map)
    print("溯源档：支持 %d / 矛盾 %d" % (s_src["n_supported"], s_src["n_contradicted"]))
    print("  cite@1 %d/%d = %.1f%%，cite@5 %d/%d" % (
        s_src["cite@1"], s_src["n_supported"], 100 * s_src["cite_rate@1"], s_src["cite@5"], s_src["n_supported"]))
    print("  evidence@1 %d/%d = %.1f%%" % (
        s_src["evidence@1"], s_src["n_supported"], 100 * s_src["evidence_rate@1"]))
    print("  refuse %d/%d = %.1f%%" % (s_src["refuse"], s_src["n_contradicted"], 100 * s_src["refuse_rate"]))
    if s_src["cite_miss"]:
        print("  cite 未中第一：%s" % " ".join("%s:%s" % x for x in s_src["cite_miss"]))
    if s_src["evidence_miss"]:
        print("  evidence 未过：%s" % " ".join("%s:%s" % x for x in s_src["evidence_miss"]))
    if s_src["bad_refuse"]:
        print("  矛盾题硬给了来源：%s" % " ".join(s_src["bad_refuse"]))

    detail = {
        "base": base,
        "fu_raw": s_raw, "fu_ctx": s_ctx,
        "src": s_src,
        "rows_raw": rows_raw, "rows_ctx": rows_ctx, "rows_src": rows_src,
        "lat_ms": {"fu_raw": lat_raw, "fu_ctx": lat_ctx, "src": lat_src},
    }
    (out / "summary.json").write_text(json.dumps(detail, ensure_ascii=False, indent=1), encoding="utf-8")
    print("明细已写：%s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())