# -*- coding: utf-8 -*-
"""量一遍「题目能不能靠字面撞上答案」。

做法：中文按二元字组切（不用分词器，避免分词差异影响结论），
统计每个二元组在 82 条语料里出现在几条记忆里（df）。
再看每道题的问句和它的标准答案那条，共享了哪些二元组、其中有多少是「罕见」的（df≤3）。

df 越小的共享词，越说明「照着题干就能在字面上定位到那条记忆」——
这正是「关键词 = 国产嵌入模型 = 假向量，三个 79.2%」的成因。

用法：python lex_leak.py [questions.jsonl]
"""
import json, os, sys, unicodedata

BENCH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def norm(s):
    s = unicodedata.normalize("NFKC", s or "")
    return "".join(ch for ch in s if "\u4e00" <= ch <= "\u9fff" or ch.isalnum())


def grams(s, n=2):
    t = norm(s)
    return {t[i:i + n] for i in range(len(t) - n + 1)}


def load(p):
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]


def main():
    qpath = sys.argv[1] if len(sys.argv) > 1 else os.path.join(BENCH, "questions.jsonl")
    corpus = load(os.path.join(BENCH, "corpus.jsonl"))
    qs = load(qpath)

    df = {}
    doc_grams = {}
    for d in corpus:
        g = grams(d["title"] + d["content"])
        doc_grams[d["id"]] = g
        for x in g:
            df[x] = df.get(x, 0) + 1

    rows = []
    for q in qs:
        qg = grams(q["q"])
        shared_all, shared_rare = set(), set()
        for gid in q["gold"]:
            for x in qg & doc_grams.get(gid, set()):
                shared_all.add(x)
                if df.get(x, 0) <= 3:
                    shared_rare.add(x)
        rows.append({
            "id": q["id"], "band": q["band"], "q": q["q"], "gold": q["gold"],
            "shared": sorted(shared_all),
            "rare": sorted(shared_rare),
            "min_df": min([df[x] for x in shared_all], default=99),
            "cover": round(len(shared_all) / max(1, len(qg)), 2),
        })

    leaky = [r for r in rows if r["rare"]]
    print(f"题库 {len(rows)} 题，金标与被选记忆共享罕见二元组（df≤3）的有 {len(leaky)} 题\n")
    print(f'{"题号":6}{"档":12}{"共享":<26}{"最小 df":>7}{"覆盖":>7}  问句')
    for r in sorted(rows, key=lambda x: (x["band"], -len(x["rare"]), x["min_df"])):
        mark = "".join(r["rare"][:3])
        print(f'{r["id"]:6}{r["band"]:12}{mark:<26}{r["min_df"]:>7}{r["cover"]:>7}  {r["q"]}')

    print("\n按档统计（含罕见共享词的题数 / 该档题数）：")
    for b in ["fact", "alias", "hard", "superseded", "pref", "event"]:
        n = sum(1 for r in rows if r["band"] == b)
        k = sum(1 for r in leaky if r["band"] == b)
        print(f"  {b:11}{k}/{n}")

    out = os.path.join(BENCH, "results", "lex_leak.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump(rows, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\n明细 ->", out)


if __name__ == "__main__":
    main()
