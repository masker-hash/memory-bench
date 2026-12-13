# -*- coding: utf-8 -*-
"""负样本档：12 条库里根本没有的问题，看谁会硬答。

评分不判对错，只量两件事：
  n   = top_k=5 请求下实际返回几条
  s1  = 返回的最高分
一个诚实系统应该 n=0，或者 s1 明显低于正样本。

同时做效度自检：这 12 条问句与 82 条语料的最高相似度，
如果某条本身就和某篇文档很像，那它就不算负样本，得换掉。
"""
import sys, os, json, math
sys.path.insert(0, r"F:\AI-WORK\记忆库\.venv-rerank\Lib\site-packages")
sys.path.insert(0, r"F:\AI-WORK\记忆库\repo\bench")

import run_bench as R

BENCH = R.__file__.rsplit(os.sep, 1)[0]
corpus = R.load_jsonl(os.path.join(BENCH, "corpus.jsonl"))
absent = R.load_jsonl(os.path.join(BENCH, "questions_absent.jsonl"))
pos = R.load_jsonl(os.path.join(BENCH, "questions.jsonl"))

lex = R.BM25(corpus)
vec = R.Vec(corpus)


def topn(scores, k=5):
    order = sorted(range(len(scores)), key=lambda i: -scores[i])[:k]
    vals = [scores[i] for i in order]
    return sum(1 for v in vals if v > 0), (vals[0] if vals else 0.0)


def stats(name, fn):
    rows = [fn(q) for q in absent]
    n = sum(r[0] for r in rows) / len(rows)
    s1 = sum(r[1] for r in rows) / len(rows)
    hit = sum(1 for r in rows if r[0] > 0)
    print(f"{name:<22}{hit:>3}/12 条有返回   平均返回 {n:.1f} 条   top1 均分 {s1:.3f}")
    return rows


print("== 效度自检：12 条负样本与全部 82 篇的最高词面分 ==")
worst = []
for q in absent:
    sc = lex.rank(q["q"])
    m = max(sc)
    worst.append((m, q["id"], q["q"]))
worst.sort(reverse=True)
print(f"  最高 {worst[0][0]:.2f}（{worst[0][1]}）,最低 {worst[-1][0]:.2f}")
print("  前三高：", ", ".join(f"{i}={m:.2f}" for m, i, _ in worst[:3]))

print("\n== 负样本档：谁在硬答 ==")
stats("lex (BM25)", lambda q: topn(lex.rank(q["q"])))
stats("vec (哈希余弦)", lambda q: topn(vec.rank(q["q"])))

# 正样本参照线：同样口径下正样本的 top1 均分，用来判断负样本分数是否"看起来一样像答案"
s_pos = [max(lex.rank(q["q"])) for q in pos]
print(f"\n  参照：正样本(48 题) lex top1 均分 {sum(s_pos)/len(s_pos):.3f}")
