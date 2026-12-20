# -*- coding: utf-8 -*-
"""0.55 扩题试点判分：只判分，不跑库，不改现役判分器。

给追问档（FU）与溯源档（SRC）按 tools/0.55-扩题作业单.md 的协议算数：
  · 追问档：分别传只送本轮的问法（--fu-raw）与拼上上一轮问句的问法（--fu-ctx），
    各算 @1/@3/@5/MRR，再报 gain = ctx@1 - raw@1 和名次变化的题。
  · 溯源档：支持题算 cite@1（第一条就是 gold）与 evidence@1
    （第一条原文里 must_have 全部原样出现；按 claim_style 分 literal / paraphrase 两组单报）；
    矛盾题算三样：refute@1
    （第一条就是与说法相矛盾的原文 gold）、refute_evidence@1（第一条原文含反证词）、
    refuse（行里 refuse=true，即 /v1/inject 自己给 count==0）。
    refuse 是显式拒答能力，refute 是「可被推翻」；两者分开报，不混算。

用法：
  python tools/0.55-判分.py --check                      自带合成样例验六条口径
  python tools/0.55-判分.py --fu-raw raw.json --fu-ctx ctx.json
  python tools/0.55-判分.py --src answers.json [--json]

答案行格式同 bench/判分.py：{"id":"FU01","top":["m005",...]}，
也认 ids / hits / res，整份可以是列表、{"rows":[]} 或每行一个 JSON。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
V2 = ROOT / "bench" / "v2"
FU_FILE = ROOT / "tools" / "0.55-候选-追问.jsonl"
SRC_FILE = ROOT / "tools" / "0.55-候选-溯源.jsonl"


def load_jsonl(p: Path):
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def load_answers(path):
    txt = Path(path).read_text(encoding="utf-8")
    try:
        obj = json.loads(txt)
        rows = obj if isinstance(obj, list) else (obj.get("rows") or obj.get("results") or obj.get("answers") or [])
    except json.JSONDecodeError:
        rows = [json.loads(l) for l in txt.splitlines() if l.strip()]
    out = {}
    for r in rows:
        if not isinstance(r, dict) or "id" not in r:
            continue
        top = r.get("top")
        if top is None:
            top = r.get("ids") if r.get("ids") is not None else r.get("hits")
        if top is None and isinstance(r.get("res"), list):
            top = [x[0] if isinstance(x, (list, tuple)) else x for x in r["res"]]
        out[r["id"]] = {"top": list(top or []), "refuse": bool(r.get("refuse"))}
    return out


def first_rank(top, gold):
    for i, x in enumerate(top, 1):
        if x in gold:
            return i
    return 99


def score_fu(rows_answers, cands):
    n = len(cands)
    hit1 = hit3 = hit5 = 0
    mrr = 0.0
    per = {}
    for c in cands:
        a = rows_answers.get(c["id"])
        top = a["top"] if a else []
        r = first_rank(top, set(c["gold"]))
        per[c["id"]] = r
        hit1 += r <= 1
        hit3 += r <= 3
        hit5 += r <= 5
        if r <= 5:
            mrr += 1.0 / r
    return {
        "n": n, "hit@1": hit1, "hit@3": hit3, "hit@5": hit5,
        "rate@1": hit1 / n if n else 0.0, "rate@3": hit3 / n if n else 0.0,
        "rate@5": hit5 / n if n else 0.0, "mrr@5": mrr / n if n else 0.0,
        "ranks": per, "missing": [c["id"] for c in cands if c["id"] not in rows_answers],
    }


def score_src(answers, cands, corpus):
    sup = [c for c in cands if c.get("src_type") == "supported"]
    neg = [c for c in cands if c.get("src_type") == "contradicted"]
    cite1 = cite5 = ev = 0
    cite_miss = []
    ev_miss = []
    by_style = {}
    for c in sup:
        style = c.get("claim_style") or "literal"
        g = by_style.setdefault(style, {"n": 0, "cite@1": 0, "evidence@1": 0})
        g["n"] += 1
        a = answers.get(c["id"])
        top = a["top"] if a else []
        r = first_rank(top, set(c["gold"]))
        cite1 += r <= 1
        cite5 += r <= 5
        g["cite@1"] += r <= 1
        if r > 1:
            cite_miss.append((c["id"], r))
        blob = ""
        if top and top[0] in corpus:
            cc = corpus[top[0]]
            blob = cc.get("title", "") + "\n" + cc.get("content", "")
        if all(k in blob for k in c.get("must_have") or []) and c.get("must_have"):
            ev += 1
            g["evidence@1"] += 1
        else:
            ev_miss.append((c["id"], top[0] if top else None))
    for g in by_style.values():
        g["cite_rate@1"] = g["cite@1"] / g["n"] if g["n"] else 0.0
        g["evidence_rate@1"] = g["evidence@1"] / g["n"] if g["n"] else 0.0
    refuse = 0
    bad_refuse = []
    ref1 = refev = 0
    ref_miss = []
    ref_ev_miss = []
    for c in neg:
        a = answers.get(c["id"])
        top = a["top"] if a else []
        r = first_rank(top, set(c.get("gold") or []))
        ref1 += r <= 1
        if r > 1:
            ref_miss.append((c["id"], r))
        blob = ""
        if top and top[0] in corpus:
            cc = corpus[top[0]]
            blob = cc.get("title", "") + "\n" + cc.get("content", "")
        if c.get("must_have") and all(k in blob for k in c["must_have"]) and r <= 1:
            refev += 1
        else:
            ref_ev_miss.append((c["id"], top[0] if top else None))
        ok = bool(a and a["refuse"])
        refuse += ok
        if not ok:
            bad_refuse.append(c["id"])
    ns, nn = len(sup), len(neg)
    return {
        "n_supported": ns, "cite@1": cite1, "cite@5": cite5, "cite_rate@1": cite1 / ns if ns else 0.0,
        "evidence@1": ev, "evidence_rate@1": ev / ns if ns else 0.0,
        "n_contradicted": nn,
        "refute@1": ref1, "refute_rate@1": ref1 / nn if nn else 0.0,
        "refute_evidence@1": refev, "refute_evidence_rate@1": refev / nn if nn else 0.0,
        "refuse": refuse, "refuse_rate": refuse / nn if nn else 0.0,
        "cite_miss": cite_miss, "evidence_miss": ev_miss,
        "refute_miss": ref_miss, "refute_evidence_miss": ref_ev_miss, "bad_refuse": bad_refuse,
        "by_style": by_style,
    }


def check():
    corpus = {"m1": {"title": "路由器", "content": "型号 BE6500，Wi-Fi 7"}, "m2": {"title": "猫", "content": "一只猫"}}
    fu = [
        {"id": "FU1", "gold": ["m1"]},
        {"id": "FU2", "gold": ["m2"]},
        {"id": "FU3", "gold": ["m2"]},
    ]
    raw = {"FU1": {"top": ["m2", "m1"], "refuse": False}, "FU2": {"top": ["m1"], "refuse": False},
           "FU3": {"top": ["m2"], "refuse": False}}
    ctx = {"FU1": {"top": ["m1", "m2"], "refuse": False}, "FU2": {"top": ["m1", "m2"], "refuse": False},
           "FU3": {"top": ["m2"], "refuse": False}}
    r = score_fu(raw, fu)
    c = score_fu(ctx, fu)
    tests = [
        ("raw @1 只算第一名", r["hit@1"] == 1),
        ("raw @3 把第二名也算进去", r["hit@3"] == 2),
        ("ctx @1 把第一名补回来", c["hit@1"] == 2),
        ("@5 没中的记 99 名", r["ranks"]["FU2"] == 99),
    ]
    src = [
        {"id": "S1", "gold": ["m1"], "must_have": ["BE6500", "Wi-Fi 7"], "src_type": "supported"},
        {"id": "S2", "gold": ["m1"], "must_have": ["BE6500", "不存在的词"], "src_type": "supported"},
        {"id": "S3", "gold": ["m1"], "must_have": ["BE6500"], "src_type": "supported", "claim_style": "paraphrase"},
        {"id": "N1", "gold": ["m2"], "must_have": ["一只猫"], "src_type": "contradicted"},
        {"id": "N2", "gold": ["m1"], "must_have": ["BE6500"], "src_type": "contradicted"},
    ]
    ans = {"S1": {"top": ["m1"], "refuse": False}, "S2": {"top": ["m1"], "refuse": False},
           "S3": {"top": ["m1"], "refuse": False},
           "N1": {"top": ["m2"], "refuse": True}, "N2": {"top": ["m2"], "refuse": False}}
    s = score_src(ans, src, corpus)
    tests += [
        ("溯源 cite@1 只有第一条算", s["cite@1"] == 3),
        ("溯源 evidence 缺词就不算", s["evidence@1"] == 2),
        ("转述题单独分组：n=1、cite=1、evidence=1", s["by_style"]["paraphrase"]["n"] == 1
         and s["by_style"]["paraphrase"]["cite@1"] == 1 and s["by_style"]["paraphrase"]["evidence@1"] == 1),
        ("原样题分组仍是 n=2、evidence=1", s["by_style"]["literal"]["n"] == 2 and s["by_style"]["literal"]["evidence@1"] == 1),
        ("矛盾题第一条是反证原文算 refute@1", s["refute@1"] == 1),
        ("矛盾题第一条含反证词算 refute_evidence@1", s["refute_evidence@1"] == 1),
        ("矛盾题只认显式 refuse 标志", s["refuse"] == 1),
        ("矛盾题没拒答就进 bad_refuse", s["bad_refuse"] == ["N2"]),
    ]
    bad = [name for name, ok in tests if not ok]
    for name, ok in tests:
        print("[%s] %s" % ("OK" if ok else "!!", name))
    if bad:
        print("不通过 %d 项：%s" % (len(bad), "、".join(bad)))
        return 1
    print("自检 %d 项全过" % len(tests))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--fu-raw")
    ap.add_argument("--fu-ctx")
    ap.add_argument("--src")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.check:
        return check()
    if a.fu_raw or a.fu_ctx:
        cands = load_jsonl(FU_FILE)
        res = {}
        if a.fu_raw:
            res["raw"] = score_fu(load_answers(a.fu_raw), cands)
        if a.fu_ctx:
            res["ctx"] = score_fu(load_answers(a.fu_ctx), cands)
        if "raw" in res and "ctx" in res:
            res["gain@1"] = res["ctx"]["hit@1"] - res["raw"]["hit@1"]
            res["improved"] = [k for k in res["ctx"]["ranks"]
                               if res["ctx"]["ranks"][k] < res["raw"]["ranks"][k]]
        if a.json:
            print(json.dumps(res, ensure_ascii=False, indent=1))
        else:
            for k in ("raw", "ctx"):
                if k in res:
                    r = res[k]
                    print("追问档 %s：@1 %d/%d = %.1f%%、@3 %d/%d、@5 %d/%d、MRR@5 %.3f" % (
                        k, r["hit@1"], r["n"], 100 * r["rate@1"], r["hit@3"], r["n"], r["hit@5"], r["n"], r["mrr@5"]))
                    if r["missing"]:
                        print("  缺答案：%s" % " ".join(r["missing"]))
            if "gain@1" in res:
                print("gain@1 = %+d 道；名次上升的 %d 道：%s" % (
                    res["gain@1"], len(res["improved"]), " ".join(res["improved"]) or "无"))
        return 0
    if a.src:
        cands = load_jsonl(SRC_FILE)
        corpus = {r["id"]: r for r in load_jsonl(V2 / "corpus.jsonl")}
        s = score_src(load_answers(a.src), cands, corpus)
        if a.json:
            print(json.dumps(s, ensure_ascii=False, indent=1))
        else:
            print("溯源档：支持 %d / 矛盾 %d" % (s["n_supported"], s["n_contradicted"]))
            print("  cite@1 %d/%d = %.1f%%，cite@5 %d/%d" % (
                s["cite@1"], s["n_supported"], 100 * s["cite_rate@1"], s["cite@5"], s["n_supported"]))
            print("  evidence@1 %d/%d = %.1f%%" % (
                s["evidence@1"], s["n_supported"], 100 * s["evidence_rate@1"]))
            print("  refuse %d/%d = %.1f%%" % (s["refuse"], s["n_contradicted"], 100 * s["refuse_rate"]))
            for st, g in sorted((s.get("by_style") or {}).items()):
                print("  支持题·%s：cite@1 %d/%d = %.1f%%，evidence@1 %d/%d = %.1f%%" % (
                    st, g["cite@1"], g["n"], 100 * g["cite_rate@1"],
                    g["evidence@1"], g["n"], 100 * g["evidence_rate@1"]))
            print("  矛盾题 refute@1 %d/%d = %.1f%%，refute_evidence@1 %d/%d = %.1f%%" % (
                s["refute@1"], s["n_contradicted"], 100 * s["refute_rate@1"],
                s["refute_evidence@1"], s["n_contradicted"], 100 * s["refute_evidence_rate@1"]))
            if s["cite_miss"]:
                print("  cite 未中第一：%s" % " ".join("%s:%s" % x for x in s["cite_miss"]))
            if s["evidence_miss"]:
                print("  evidence 未过：%s" % " ".join("%s:%s" % x for x in s["evidence_miss"]))
            if s["refute_miss"]:
                print("  矛盾题反证未中第一：%s" % " ".join("%s:%s" % x for x in s["refute_miss"]))
            if s["refute_evidence_miss"]:
                print("  矛盾题反证词未过：%s" % " ".join("%s:%s" % x for x in s["refute_evidence_miss"]))
            if s["bad_refuse"]:
                print("  矛盾题没显式拒答：%s" % " ".join(s["bad_refuse"]))
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())