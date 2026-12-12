# -*- coding: utf-8 -*-
"""把 v2 上各家结果合成一张表（数据结构与 page_data.json 一致，页面直接换）。

数据来源：
  lex / vec / hybrid —— 现场按 v2 语料重算（run_bench.py）
  国产嵌入模型              —— results/国产嵌入模型_v2.json（国产嵌入模型3-Embedding-0.6B 检索）
  国外某库              —— F:\Temp\dsh-root\国外某库\国外某库_result_v2.json
  mnemo             —— results/mnemo_v2_result.jsonl（本机隔离实例，scope=bench）
"""
import json, os, sys
from math import comb

B = r"F:\AI-WORK\记忆库\题库-外挂\bench"
V2 = os.path.join(B, "v2")
RES = os.path.join(B, "results")
sys.path.insert(0, B)
import run_bench as R  # noqa: E402

META = {
    "国产嵌入模型": ("标准线", "阿里通义 国产嵌入模型3-Embedding-0.6B 做检索，本机 CPU 跑，不连服务器。"
                       "它不拒答（有问就还 5 条），所以「答不出来」那一栏必然是 12/12——"
                       "五家在这一栏一模一样，别当分数看，它只说明没有系统会主动闭嘴。"),
    "国外某库": ("国外某库", "国外某库ai 2.2.1，关掉 LLM 抽取（infer=False），嵌入换成本地 bge-small-zh-v1.5，"
                     "所以一条语料仍是一条记忆、金标不会错位。测的是它的向量层，不是它开箱的样子。"),
    "mnemo": ("Z.mnemo（本机隔离实例）", "Z.mnemo 就是我们自己做的这套记忆库。同一份代码、同一套 bge-small int8 + sqlite-vec，"
                                      "本机另起一个实例、独立数据库、只放这 118 条测试记忆，没碰 NAS 那 9779 条。"
                                      "**注意：这个实例关了大模型**（没配 key），所以查询扩展、重排这些模块没生效，"
                                      "拿到的是它的纯向量下限。NAS 上开着大模型那套在旧题库上是 75.0%，两套口径不能直接比。"),
    "lex": ("内置基线 · 关键词", "纯字面匹配（BM25 变体），中文不分词，按字和二元组算。代表「最土但最稳」那一类做法。"),
    "vec": ("内置基线 · 假向量", "把字词哈希成 16384 维再做余弦，故意不含任何语义。用来看「只靠字面相似」能走多远。"),
}


def load(p):
    with open(p, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


corpus = load(os.path.join(V2, "corpus.jsonl"))
qs = load(os.path.join(V2, "questions.jsonl"))
neg = load(os.path.join(V2, "questions_absent.jsonl"))
doc_ids = [d["id"] for d in corpus]
BANDS = ("fact", "alias", "hard", "superseded", "pref", "event", "time", "multi")

# ---- 现场算三条基线 ----
bm, ve = R.BM25(corpus), R.Vec(corpus)
hy = lambda q: R.title_boost(q, corpus, R.rrf(bm.rank(q), ve.rank(q)))
ranks = {}
for key, fn in (("lex", bm.rank), ("vec", ve.rank), ("hybrid", hy)):
    rows, _ = R.evaluate(lambda q, f=fn: f(q), corpus, qs, k=5)
    ranks[key] = {r["id"]: r["rank"] for r in rows}

# ---- 国产嵌入模型 ----
qj = json.load(open(os.path.join(RES, "国产嵌入模型_v2.json"), encoding="utf-8"))
ranks["国产嵌入模型"] = {k: int(v) for k, v in qj.items()}

# ---- 国外某库 ----
m0 = json.load(open(r"F:\Temp\dsh-root\国外某库\国外某库_result_v2.json", encoding="utf-8"))
ranks["国外某库"] = {r["id"]: int(r["rank"]) for r in m0["rows"]}

# ---- mnemo ----
mn = load(os.path.join(RES, "mnemo_v2_result.jsonl"))
gold = {q["id"]: q["gold"] for q in qs}
mnemo_rank, mnemo_hard = {}, 0
for r in mn:
    if r["id"] in gold:
        hit = [i + 1 for i, mid in enumerate(r["top"][:5]) if mid in gold[r["id"]]]
        mnemo_rank[r["id"]] = min(hit) if hit else 99
    else:
        mnemo_hard += 1 if r["top"] else 0
ranks["mnemo"] = mnemo_rank

order = ["国产嵌入模型", "国外某库", "mnemo", "lex", "vec"]
systems = []
for k in order:
    r = ranks[k]
    hit1 = sum(1 for q in qs if r.get(q["id"], 99) == 1)
    bands = {b: sum(1 for q in qs if q["band"] == b and r.get(q["id"], 99) == 1)
             for b in BANDS}
    name, note = META[k]
    systems.append({
        "key": k, "name": name, "at1": round(100 * hit1 / len(qs), 1),
        "hit": hit1, "n": len(qs),
        "hard": f"{mnemo_hard if k == 'mnemo' else 12}/12",
        "note": note, "std": k == "国产嵌入模型", "bands": bands,
        "bandn": {b: sum(1 for q in qs if q["band"] == b)
                  for b in BANDS},
        "at3": round(100 * sum(1 for q in qs if r.get(q["id"], 99) <= 3) / len(qs), 1),
        "at5": round(100 * sum(1 for q in qs if r.get(q["id"], 99) <= 5) / len(qs), 1),
    })

# ---- 两两配对检验（@1，McNemar 精确二项）----
def mcnemar(a, b):
    ba = sum(1 for q in qs if ranks[a].get(q["id"], 99) == 1 and ranks[b].get(q["id"], 99) != 1)
    ab = sum(1 for q in qs if ranks[b].get(q["id"], 99) == 1 and ranks[a].get(q["id"], 99) != 1)
    n = ba + ab
    if n == 0:
        return ba, ab, 1.0
    k = min(ba, ab)
    p = sum(comb(n, i) for i in range(k + 1)) / (2 ** n) * 2
    return ba, ab, round(min(1.0, p), 3)


sig = []
for i in range(len(order)):
    for j in range(i + 1, len(order)):
        a, b = order[i], order[j]
        ba, ab, p = mcnemar(a, b)
        sig.append({"a": META[a][0], "b": META[b][0], "ba": ba, "ab": ab, "p": p})

page = {
    "build": "2026-12-10 v2.2",
    "corpus_n": len(corpus),
    "questions": [{"id": q["id"], "band": q["band"], "q": q["q"], "gold": q["gold"],
                   "note": q.get("note", ""),
                   "r": {k: ranks[k].get(q["id"], 99) for k in order}} for q in qs],
    "bands": {"fact": "直接事实", "alias": "换个说法", "hard": "要推理",
              "superseded": "已被更新", "pref": "个人偏好", "event": "过往事件",
              "time": "时间指认", "multi": "跨条聚合"},
    "systems": systems,
    "sig": sig,
    "neg": [{"id": n["id"], "band": n.get("band", "absent"), "gold": n.get("gold") or [],
            "q": n["q"]} for n in neg],
    "corpus": [{"id": d["id"], "title": d["title"], "content": d["content"]} for d in corpus],
}

out = os.path.join(RES, "page_data_v2.json")
json.dump(page, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

print(f"语料 {len(corpus)}｜题 {len(qs)}｜假题 {len(neg)}")
print(f"{'系统':26}{'@1':>8}{'@3':>8}{'@5':>8}   会编")
for s in systems:
    print(f"{s['name']:26}{s['at1']:7.1f}%{s['at3']:7.1f}%{s['at5']:7.1f}%   {s['hard']}")
print("\n两两配对（@1）：")
for x in sig:
    print(f"  {x['a']} 胜 {x['b']}：{x['ba']} : {x['ab']}  p={x['p']}")
print("\n-> ", out)
