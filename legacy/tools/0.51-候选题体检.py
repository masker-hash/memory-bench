# -*- coding: utf-8 -*-
"""0.51 候选题体检：只读，不动现役题库。

查七件事（现役 90 道先过一遍同样的规则，再拿候选 8 道过一遍，两边都过才算能用）：
  1. 题号不撞现役真题、也不撞假题
  2. band 只在 13 档里
  3. gold 里的每条 id 都在语料里
  4. gold 不是空的（假题才有空 gold）
  5. 问句不和现役任何一道重复
  6. 每道至少写出一条干扰条，且干扰条也在语料里、且不是自己的 gold
  7. 若注入，算出 98 / 104 / 90 的新指纹与题面新指纹，供 0.51 作业单直接引用

用法：
  python tools\\0.51-候选题体检.py
  python tools\\0.51-候选题体检.py --inject-dry-run   # 只算指纹差异，不写文件
"""
import argparse
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
BENCH = ROOT / "bench"
V2 = BENCH / "v2"
CAND = ROOT / "tools" / "0.51-候选题.jsonl"

BANDS = {"fact", "alias", "hard", "superseded", "scope", "pref", "event", "time",
         "multi", "longdoc", "count", "expire", "conflict"}

ok, bad = [], []


def ck(cond, label, detail=""):
    (ok if cond else bad).append(label)
    print("  [%s] %-46s %s" % ("OK" if cond else "!!", label, detail))


def rd(p):
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def fp(qs, ng, with_band=True):
    lines = []
    for q in qs:
        if with_band:
            lines.append("%s|%s|%s|%s" % (q["id"], q["band"], ",".join(q.get("gold") or []), q["q"]))
        else:
            lines.append("%s|%s|%s" % (q["id"], ",".join(q.get("gold") or []), q["q"]))
    for q in ng:
        if with_band:
            lines.append("%s|%s|%s|%s" % (q["id"], q.get("band") or "absent", ",".join(q.get("gold") or []), q["q"]))
        else:
            lines.append("%s|%s|%s" % (q["id"], ",".join(q.get("gold") or []), q["q"]))
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inject-dry-run", action="store_true")
    a = ap.parse_args()

    qs, ng, corpus = rd(V2 / "questions.jsonl"), rd(V2 / "questions_absent.jsonl"), rd(V2 / "corpus.jsonl")
    cand = rd(CAND) if CAND.exists() else []
    cid = {c["id"] for c in corpus}
    qid = {q["id"] for q in qs} | {q["id"] for q in ng}
    qtext = {q["q"].strip() for q in qs}

    print("=== 一、候选自身 ===")
    ck(len(cand) == 9, "候选 9 道", "实际 %d 道" % len(cand))
    ck(len({c["id"] for c in cand}) == len(cand), "候选题号互不重复")
    ck(not ({c["id"] for c in cand} & qid), "题号不撞现役 104 道",
       "撞了：%s" % sorted({c["id"] for c in cand} & qid) if {c["id"] for c in cand} & qid else "")
    ck(all(c["band"] in BANDS for c in cand), "band 都在 13 档里",
       "越界：%s" % [c["id"] for c in cand if c["band"] not in BANDS] or "")
    ck(all(c.get("gold") for c in cand), "每道都有 gold（假题才会有空 gold）")
    ck(all(set(c["gold"]) <= cid for c in cand), "gold 全部能在语料里找到",
       "找不到：%s" % [c["id"] for c in cand if not set(c["gold"]) <= cid] or "")
    ck(all(c["q"].strip() not in qtext for c in cand), "问句不和现役 90 道重复",
       "重复：%s" % [c["id"] for c in cand if c["q"].strip() in qtext] or "")
    miss = [c["id"] for c in cand if not c.get("distractors")]
    ck(not miss, "每道都写了干扰条（没干扰条等于送分）", "缺：%s" % miss if miss else "")
    ck(all(set(c.get("distractors") or []) <= cid for c in cand), "干扰条都在语料里")
    ck(all(not (set(c["gold"]) & set(c.get("distractors") or [])) for c in cand),
       "干扰条不混进自己的 gold")

    print("=== 二、分档数量（补完以后） ===")
    import collections
    now = collections.Counter(q["band"] for q in qs)
    add = collections.Counter(c["band"] for c in cand)
    thin = []
    for b in ["fact", "alias", "hard", "superseded", "scope", "pref", "event", "time",
              "multi", "longdoc", "conflict", "count", "expire"]:
        after = now[b] + add.get(b, 0)
        flag = "" if after >= 5 else "  <- 仍不足 5"
        if after < 5:
            thin.append("%s %d" % (b, after))
        print("    %-11s %2d -> %2d%s" % (b, now[b], after, flag))
    ck(not thin, "13 档每档都到 5 道以上", "仍不足：%s" % thin if thin else "")

    print("=== 三、注入后指纹（只算，不写） ===")
    merged = qs + [{"id": c["id"], "band": c["band"], "q": c["q"], "gold": c["gold"]} for c in cand]
    print("    104 全量指纹  %s  （现役 9fd8c72cb542dd2b）" % fp(qs, ng))
    print("    99  全量指纹  %s  （新增，0.51 才有）" % fp(merged, ng))
    print("    题面指纹      %s  （现役 cdd083fe191bca7f；变了就必须重跑）" % fp(merged, ng, with_band=False))
    ck(fp(merged, ng, with_band=False) != fp(qs, ng, with_band=False),
       "题面指纹确实变了（所以分数不能沿用，必须重跑）")

    print("=== 结论 ===")
    print("通过 %d 项，不通过 %d 项" % (len(ok), len(bad)))
    if bad:
        for b in bad:
            print("  没通过：" + b)
        return 1
    print("纸面检查通过（还没注入，注入要另开一次 --apply）。")
    print("注意：这只是纸面。真跑一轮才知道挡不挡得住——")
    print("      python tools\\0.51-候选题试跑.py --base-url ... --token ...")
    print("      第一批 9 道就是纸面全过、真跑 9/9 全中，被判成送分题的。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
