# -*- coding: utf-8 -*-
"""生成「记忆库评测器」单文件网页。

原则写死在页面里：
  - 不排名，三个数并列（正样本准确率 / 负样本硬答率 / 是否受接口粒度影响）
  - 所有数字都来自同一份 82 条语料、同一批 60 题、同一个 k=5
  - 每一格都能点开看注释：这一格是怎么算出来的
目标用户是完全不懂电脑的人：双击打开、只用鼠标、全中文。
"""
import json, os, math, datetime

BENCH = r"F:\AI-WORK\记忆库\repo\bench"
RES = os.path.join(BENCH, "results")
OUT = os.path.join(BENCH, "记忆库评测器.html")


def jl(p):
    with open(p, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


corpus = jl(os.path.join(BENCH, "corpus.jsonl"))
pos = jl(os.path.join(BENCH, "questions.jsonl"))
neg = jl(os.path.join(BENCH, "questions_absent.jsonl"))

bench = json.load(open(os.path.join(RES, "bench.json"), encoding="utf-8"))
国外某库 = {x["id"]: x for x in json.load(open(r"F:\Temp\dsh-root\国外某库\国外某库_result.json", encoding="utf-8"))["rows"]}
ltm = {x["id"]: x for x in json.load(open(r"F:\Temp\dsh-root\dshbench\ltm_result.json", encoding="utf-8"))["rows"]}
eng = {x["id"]: x for x in json.load(open(r"F:\Temp\dsh-root\eng\engine_kw.json", encoding="utf-8"))["C"]}

qpath = os.path.join(RES, "国产嵌入模型_standard.json")
国产嵌入模型 = json.load(open(qpath, encoding="utf-8")) if os.path.exists(qpath) else None
qw = {x["id"]: x for x in 国产嵌入模型["rows"]} if 国产嵌入模型 else {}

ranks = {"lex": {}, "vec": {}, "hybrid": {}, "国外某库": {}, "ltm": {}, "engine": {}, "国产嵌入模型": {}}
for sysname, rows in bench["detail"].items():
    for r in rows:
        ranks[sysname][r["id"]] = r["rank"]
for k, v in 国外某库.items():
    ranks["国外某库"][k] = v["rank"]
for k, v in ltm.items():
    ranks["ltm"][k] = v["rank"]
for k, v in eng.items():
    ranks["engine"][k] = v["rank"]
for k, v in qw.items():
    ranks["国产嵌入模型"][k] = v["rank"]

questions = []
for q in pos:
    questions.append({
        "id": q["id"], "band": q["band"], "q": q["q"], "gold": q["gold"],
        "note": q.get("note", ""),
        "r": {k: ranks[k].get(q["id"], 99) for k in ranks},
    })

BAND_CN = {"fact": "直接事实", "alias": "换个说法", "hard": "要推理", "superseded": "已被更新",
           "pref": "个人偏好", "event": "过往事件"}


def at(k):
    rs = [x["r"][k] for x in questions]
    return sum(1 for r in rs if r == 1), len(rs)


SYSTEMS = [
    {"key": "国产嵌入模型", "name": "标准线 · 国产嵌入模型3-Embedding-0.6B", "hard": "12/12",
     "note": "阿里通义开源的嵌入模型，本机跑，不连服务器。它不拒答（只要问题就返回 5 条），但分数完全可分：假题最高 0.469，真题最低 0.495，加一条阈值就能全拒。它的定位是合格线，不是冠军。", "std": True},
    {"key": "国外某库", "name": "国外某库", "hard": "12/12",
     "note": "国外某库ai 2.2.1，关掉了默认的 LLM 抽取（infer=False），这样一条语料还是一条记忆、标准答案不会错位。代价：测的是它的向量层，不是它开箱的样子。实测把阈值设到 0.51，假题 12 道全拒、真题一道不掉。"},
    {"key": "lex", "name": "内置基线 · 关键词", "hard": "12/12",
     "note": "纯字面匹配（BM25 变体），中文不分词，按字和二元组算。代表「最土但最稳」那一类做法。它对假题也照样返回 5 条，只是分数偏低（假题 5.4，真题 14.3）。"},
    {"key": "vec", "name": "内置基线 · 假向量", "hard": "12/12",
     "note": "把字词哈希成 16384 维再做余弦。故意做得简单，用来看「只靠语义相近」会发生什么。"},
    {"key": "ltm", "name": "抖音插件 · dsh-ltm", "hard": "0/12",
     "note": "@tr1v3r/dsh-ltm 0.3.6，命令行版，纯本地、不调用大模型。抖音上「本地记忆数据库」那一派的做法。它是唯一一个假题上直接回「没有匹配」的：12 道全拒。"},
    {"key": "engine", "name": "抖音插件 · 记忆星云", "hard": "0/12",
     "note": "@wilshi/dsh-memory-engine 0.8.0。它要求传「关键词」而不是整句，这里给的是关键词模式的分（用它的分词切开再问）。直接传整句是 0 分——这一个选择的差值是 56 个百分点，比所有系统之间的差距都大。"},
]

sig = [
    ("国外某库", "关键词基线", 5, 3, 0.727),
    ("国外某库", "dsh-ltm", 8, 2, 0.109),
    ("关键词基线", "dsh-ltm", 4, 0, 0.125),
    ("dsh-ltm", "记忆星云", 10, 3, 0.092),
    ("关键词基线", "记忆星云", 14, 3, 0.013),
    ("国外某库", "记忆星云", 16, 3, 0.004),
]

DATA = {
    "build": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
    "corpus_n": len(corpus),
    "questions": questions,
    "bands": BAND_CN,
    "systems": [],
    "sig": [{"a": a, "b": b, "ba": x, "ab": y, "p": p} for a, b, x, y, p in sig],
    "neg": [{"id": q["id"], "q": q["q"]} for q in neg],
    "corpus": [{"id": c["id"], "title": c.get("title", ""), "content": c["content"]} for c in corpus],
}

for s in SYSTEMS:
    k = s["key"]
    got, n = at(k)
    DATA["systems"].append({
        "key": k, "name": s["name"], "at1": round(100 * got / n, 1), "hit": got, "n": n,
        "hard": s["hard"], "note": s["note"], "std": s.get("std", False),
        "bands": {b: sum(1 for x in questions if x["band"] == b and x["r"][k] == 1)
                  for b in BAND_CN},
        "bandn": {b: sum(1 for x in questions if x["band"] == b) for b in BAND_CN},
    })

with open(os.path.join(RES, "page_data.json"), "w", encoding="utf-8") as f:
    json.dump(DATA, f, ensure_ascii=False)

tpl = open(os.path.join(BENCH, "page_template.html"), encoding="utf-8").read()
html = tpl.replace("__DATA__", json.dumps(DATA, ensure_ascii=False, separators=(",", ":")))
html = html.replace("{build}", DATA["build"]).replace("{corpus_n}", str(DATA["corpus_n"]))
with open(OUT, "w", encoding="utf-8") as f:
    f.write(html)

# 打印一版文本，先看数
print(f"语料 {len(corpus)} 条，正样本 {len(pos)} 题，负样本 {len(neg)} 题")
for s in DATA["systems"]:
    print(f"  {s['name']:<34} @1={s['at1']:>5}%  ({s['hit']}/{s['n']})  假题硬答 {s['hard']}")
print("写好 ->", OUT, f"{os.path.getsize(OUT)/1024:.0f} KB")
