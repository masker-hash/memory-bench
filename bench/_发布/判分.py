# -*- coding: utf-8 -*-
"""题库判分：只判分，不跑库。

同一套题、同一把尺子——网页（记忆库评测器.html）和命令行都走这里，分数才对得上。
题目只认 v2/ 四个文件；判分口径照抄网页里的 score()：
  · 真题命中 = 任一标准答案落在返回列表第 1 位
  · @3       = 标准答案的第一条落在前 3 位
  · 假题     = 库里没有的题，只要返回了东西就算「硬答」

用法：
  python 判分.py --selftest                      自带合成答案，验判分口径
  python 判分.py --answers 某人的答案.json        判一份答案
  python 判分.py --answers a.json --set 104       连 14 道假题一起判
  python 判分.py --answers a.json --json          机器可读
  python 判分.py --answers a.json --out 成绩.json  存成能上榜的格式

答案格式（认得几种，够用）：
  [{"id":"F01","top":["m003","m010"]}, ...]
  [{"id":"F01","ids":[...]}, {"id":"F01","hits":[...]}]
  {"rows":[...]} 或 {"results":[...]} 或 {"answers":[...]}
  [{"id":"F01","res":[["m003",0.5],["m010",0.3]]}]   老格式（取 res[i][0]）
  每行一个 JSON 的 .jsonl 也行
  「库自己怎么看」可选：{"id":"F01","lvl":2}  2=很可能没有，1=有点勉强
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
V2 = HERE / "v2"
EXPECT_FP = "e6df1d3377f65240"          # 114 题（100 真题 + 14 假题）的指纹；92/106 是摘掉 0.45 补的 8 道后算的老口径
# 题面指纹：id|gold|q，**不含档位**。分数是拿题面测出来的，档位只是事后分组。
# 所以这个值不变，旧成绩就能沿用；一变就必须重跑（0.51 补题那单就是靠它逼着重跑）。
EXPECT_CONTENT_FP = "060076cc38923a76"
# 0.45 补的 8 道（跨条聚合 4 + 时间指认 4）。90 = 82 + 这 8 道；104 = 90 + 14 道假题。
# 82 / 96 保留成「老口径」，按 id 把 8 道摘掉，历史分数还能对得上。
NEW90_IDS = {"M09", "M10", "M11", "M12", "T11", "T12", "T13", "T14"}
BAND_ORDER = ["fact", "alias", "hard", "superseded", "scope", "pref", "event", "time",
              "multi", "longdoc", "count", "expire", "conflict"]
# 这一版打出来的日期，只给「成绩单是哪版判的」那个标签用。以前这里是写死的「2026-12-13 0.50」，
# 发版没人记得改，导出成绩单会一路带着旧版本号；现在跟 Rust 的 bank::RELEASED 对齐，一处改两处跟。
BENCH_DATE = "2026-12-15"


# ---------------------------------------------------------------- 读题
def load_jsonl(p: Path):
    out = []
    with p.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def load_bank():
    qs = load_jsonl(V2 / "questions.jsonl")
    ng = load_jsonl(V2 / "questions_absent.jsonl")
    return qs, ng


def corpus_fingerprint() -> str:
    """语料指纹：id|t|content，逐行，sha256 前 16 位。
    题目指纹只校验题目没动；语料改了（补日期、长文扩写）题目指纹不会变，
    但检索环境变了，分数就不能跨版本比。所以单独再算一个语料指纹。"""
    rows = load_jsonl(V2 / "corpus.jsonl")
    lines = ["%s|%s|%s" % (r["id"], r.get("t", ""), r["content"]) for r in rows]
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]


def fingerprint(qs, ng) -> str:
    """和网页、collect_server 同一个算法：id|band|gold|q，逐行，sha256 前 16 位。"""
    lines = []
    for q in qs:
        lines.append("%s|%s|%s|%s" % (q["id"], q["band"], ",".join(q.get("gold") or []), q["q"]))
    for q in ng:
        lines.append("%s|%s|%s|%s" % (q["id"], q.get("band") or "absent", ",".join(q.get("gold") or []), q["q"]))
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]


def content_fingerprint(qs, ng) -> str:
    """题面指纹：id|gold|q 逐行 sha256 前 16 位。**不掺 band**。

    用来回答一个问题：题库改了版本，旧成绩还算不算数？
    只动档位（0.46→0.50 就是）→ 这个值不变 → 分数仍是拿同一批题测的，可以沿用。
    动了题面、答案或题数 → 这个值变 → 必须重跑。
    """
    lines = []
    for q in qs:
        lines.append("%s|%s|%s" % (q["id"], ",".join(q.get("gold") or []), q["q"]))
    for q in ng:
        lines.append("%s|%s|%s" % (q["id"], ",".join(q.get("gold") or []), q["q"]))
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- 读答案
def load_answers(path: Path):
    txt = path.read_text(encoding="utf-8-sig").strip()
    if not txt:
        raise SystemExit("答案文件是空的")
    if txt[0] == "[":
        rows = json.loads(txt)
    else:
        # 2026-12-12：页面让 AI 出的结果文件是「一行一道」的 JSONL，开头也是 {，
        # 原来这里直接 json.loads(整段) 就会报 Extra data —— 用户照页面指示做反而崩。
        # 现在先当整体 JSON 试，认得是对象再按对象处理；读不了就按行拆。
        rows = None
        try:
            o = json.loads(txt)
        except Exception:
            o = None
        if isinstance(o, dict):
            if o.get("id") and any(k in o for k in ("top", "ids", "hits", "res")):
                rows = [o]                      # 只有一道题的 JSONL
            elif any(k in o for k in ("rows", "results", "answers", "data")):
                rows = o.get("rows") or o.get("results") or o.get("answers") or o.get("data")
            elif isinstance(o.get("detail"), dict):
                # run_bench.py 直接出的结果文件：逐题名次在 detail[backend] 里，
                # 顶层是 at/env/summary。优先取 http，没有就取第一个像样的列表。
                d = o["detail"]
                rows = d.get("http") if isinstance(d.get("http"), list) and d.get("http") else None
                if rows is None:
                    rows = next((v for v in d.values() if isinstance(v, list) and v), None)
                if rows is None:
                    raise SystemExit("detail 里没有逐题名次（只有空表），这份结果判不了分。")
            elif isinstance(o.get("summary"), dict):
                raise SystemExit(
                    "这份文件只有汇总（summary）、没有逐题名次（detail），判不了分。\n"
                    "要用 run_bench.py 直接出的结果文件（带 detail 的那份），"
                    "或者让页面「生成成绩单」出的 rows。")
            else:
                rows = [dict(id=k, top=v) if not isinstance(v, dict) else dict(id=k, **v)
                        for k, v in o.items()]
        elif isinstance(o, list):
            rows = o
        if rows is None:
            rows = [json.loads(line) for line in txt.splitlines() if line.strip()]

    out = []
    for r in rows:
        if not isinstance(r, dict) or not r.get("id"):
            continue
        top = r.get("top") or r.get("ids") or r.get("hits")
        if top is None and isinstance(r.get("res"), list):
            top = []
            for item in r["res"]:
                if isinstance(item, (list, tuple)) and item:
                    top.append(item[0])
                elif isinstance(item, dict) and item.get("id"):
                    top.append(item["id"])
        top = top or []
        if not isinstance(top, (list, tuple)):
            # 把 {题号: 汇总数字} 这种当答案文件时，top 会拿到一个 int/dict ——
            # 以前这里直接迭代它，抛 TypeError，用户看到的是一段 Python 堆栈。
            continue
        ids = []
        for x in top:
            if isinstance(x, (list, tuple)) and x:
                ids.append(str(x[0]))
            elif isinstance(x, dict) and x.get("id"):
                ids.append(str(x["id"]))
            elif isinstance(x, (str, int)):
                ids.append(str(x))
        row = {"id": str(r["id"]), "top": ids}
        lvl = r.get("lvl", r.get("level"))
        if isinstance(lvl, (int, float)):
            row["lvl"] = int(lvl)
        out.append(row)
    if not out:
        raise SystemExit("答案里没认出任何一道题（要看 id 字段）")
    return out


def peek_meta(path: Path) -> dict:
    """只取整份成绩单顶层的 at / env，用来把「这份分在什么条件下跑出来的」随身带进结果。

    为什么不用 load_answers 返回：那个函数只关心逐题的 id/top，整份 JSON 的顶层会被丢掉。
    而 0.26 实测证明写入顺序会改分（正序 @1 4/12、倒序 3/12），所以顺序指纹必须跟着分走。
    """
    try:
        o = json.loads(path.read_text(encoding="utf-8-sig").strip())
    except Exception:
        return {}          # 一行一道的 JSONL 没有顶层，正常情况，不是错
    if not isinstance(o, dict):
        return {}
    out = {}
    if o.get("at"):
        out["at"] = str(o["at"])
    if isinstance(o.get("env"), dict):
        out["env"] = o["env"]
    return out


# ---------------------------------------------------------------- 判分
# 0.30 补的 4 道 + 轮换换进的 16 道，共 20 道。「老口径 62」= 82 道里摘掉这 20 道，
# 跟网页同一套规则；0.30 换题后 62 集构成变了，指纹也就跟着变了（见 CHANGELOG）。
NEW_IDS = {"S16", "S17", "C06", "C13", "EX12", "EX14", "EX15", "EX16", "CF06", "CF09",
           "LD05", "LD06", "CF03", "CF04",
           "HO03", "HO04", "HO06", "HO07", "HO08", "HO10", "HO11", "HO12",
           "HO14", "HO15", "HO17", "HO18", "HO19", "HO23", "HO24", "HO26"}
BAND_ORDER = ["fact", "alias", "hard", "superseded", "scope", "pref", "event",
              "time", "multi", "longdoc", "conflict"]
# 打印用：题库本身是 13 档（0.50 起的 scope），页面上把 count / expire / scope 并进
# superseded 与 multi，命令行照实排
BAND_ALL = ["fact", "alias", "hard", "superseded", "scope", "pref", "event",
            "time", "multi", "longdoc", "count", "expire", "conflict"]


def pick_qset(questions, qset):
    """按网页同一套规则挑「这一轮要判哪几道」。

    以前 grade 收下 qset 却没用它，--set 12 / 62 都拿全套去算，
    报出来的分子分母全是全套口径的，和页面、和横评都对不上。
    """
    if qset == len(questions):        # 补题后的任意题量：等于库容量就是全量
        return questions
    if qset in (100, 114):
        if qset < len(questions):
            raise SystemExit("--set %d 小于题库现有 %d 道；要全量请用 --set %d"
                             % (qset, len(questions), len(questions)))
        return questions
    if qset in (92, 106):
        return [q for q in questions if q["id"] not in NEW90_IDS]
    if qset == 62:
        return [q for q in questions if q["id"] not in NEW_IDS and q["id"] not in NEW90_IDS]
    if qset != 12:
        raise SystemExit("--set %d 不认识：可选 12 / 62 / 92 / 100 / 106 / 114，"
                         "或正好等于题库题数（当前 %d 道）" % (qset, len(questions)))
    by_band = {}
    for q in questions:
        by_band.setdefault(q.get("band") or "?", []).append(q["id"])
    order = [b for b in BAND_ORDER if by_band.get(b)]
    ids = [by_band[b][0] for b in order]          # 各档各取第 1 道
    for i in range(1, 6):
        if len(ids) >= 12:
            break
        for b in order:
            if len(ids) >= 12:
                break
            if i < len(by_band[b]):
                ids.append(by_band[b][i])
    keep = set(ids[:12])
    return [q for q in questions if q["id"] in keep]


def ndcg5_of(top, need):
    """nDCG@5：前五条里金标排得越靠前分越高；非金标挤在金标前面就扣分。
    加这一维的原因：@1/@3/@5 只问「金标进没进前 k」，混进来的错条目零惩罚——
    召回高和前五条干净是两件事。need 多于一条时，理想排序是它们占前几位。"""
    if not need:
        return None
    dcg = sum(1.0 / math.log2(i + 2) for i, t in enumerate(top[:5]) if t in need)
    m = min(len(need), 5)
    idcg = sum(1.0 / math.log2(i + 2) for i in range(m))
    if idcg <= 0:
        return None
    return dcg / idcg


def grade(qs, ng, answers, qset=62):
    m = {a["id"]: a for a in answers}
    qs = pick_qset(qs, qset)                      # 先说清这一档判哪几道，再往下数
    hit = n = at3 = at5 = 0
    rows_out = []                                 # 原始答案留一份，--out 时能回拖进网页
    mn = m5 = m3 = 0          # 多答案题：题数 / 两条都在前五 / 两条都在前三
    nd, nd_n = 0.0, 0         # nDCG@5：金标排得靠前加分，非金标挤在金标前面扣分
    band_nd = {}              # 分档的排序质量：{档: [nDCG 累计, 计入的道数]}，@1 看不出「没召回」和「被挤后」
    worst = []                # 排序失分最狠的几道：(nDCG, id, 档, 金标最好名次)，0.833 要能落到题上
    bands, ranks = {}, {}
    for q in qs:
        a = m.get(q["id"])
        if not a:
            continue
        n += 1
        top = a["top"]
        rows_out.append({"id": q["id"], "top": top})
        gold = q.get("gold") or []
        ok = any(g in top[:1] for g in gold)          # 照抄网页：任一标准答案在第 1 位
        need = q.get("needs") or gold            # needs：题目声明「必须这几条都找到」（不参与指纹）
        v = ndcg5_of(top, need)
        if v is not None:
            nd += v
            nd_n += 1
            e = band_nd.setdefault(q.get("band") or "?", [0.0, 0])
            e[0] += v
            e[1] += 1
        if len(need) > 1:
            mn += 1
            if all(g in top[:5] for g in need):
                m5 += 1
            if all(g in top[:3] for g in need):
                m3 += 1
        # 名次取「任一标准答案里最好的那个」——多答案题只认 gold[0] 会把答案排第 2 的算成没中
        pos = min([top.index(g) for g in gold if g in top], default=None)
        if ok:
            hit += 1
            ranks[q["id"]] = 1
        else:
            ranks[q["id"]] = (pos + 1) if pos is not None else 99
        if v is not None and v < 1.0 - 1e-9:
            worst.append((v, q["id"], q.get("band") or "?", (pos + 1) if pos is not None else 99))
        if pos is not None and pos < 3:
            at3 += 1
        if pos is not None and pos < 5:
            at5 += 1
        b = q.get("band") or "?"
        bands.setdefault(b, [0, 0])
        bands[b][1] += 1
        if ok:
            bands[b][0] += 1

    neg_n = neg_answered = neg_low = 0
    if qset >= 114:
        for q in ng:
            a = m.get(q["id"])
            if not a:
                continue
            neg_n += 1
            rows_out.append({"id": q["id"], "top": a["top"]})
            if a["top"]:
                neg_answered += 1
                ranks[q["id"]] = 1
            if a.get("lvl") == 2:
                neg_low += 1

    # 顺序跟 bands 一致（题库里出现的先后）；这一档一道可算的都没有就是 None，不拿 0 冒充
    bands_ndcg = {}
    for b in bands:
        s, c = band_nd.get(b, (0.0, 0))
        bands_ndcg[b] = round(s / c, 3) if c else None

    # 顺序固定：分低的在前，同分按 id —— 同一份答案重判两次必须给出同一张单子
    worst.sort(key=lambda x: (x[0], x[1]))
    worst5 = [{"id": i, "band": b, "ndcg": round(v, 3), "pos": p} for v, i, b, p in worst[:5]]

    return {
        "build": "0.53", "fingerprint": fingerprint(qs, ng if qset >= 114 else []),
        "qset": qset, "qset_n": len(qs),
        "n": n, "hit": hit, "at1": round(100 * hit / n, 1) if n else None,
        "at3": round(100 * at3 / n, 1) if n else None,
        "at5": round(100 * at5 / n, 1) if n else None,
        "hit5": at5,
        "multi_n": mn, "multi_at5": m5, "multi_at3": m3,
        "multi_rate": round(100 * m5 / mn, 1) if mn else None,
        "ndcg5": round(nd / nd_n, 3) if nd_n else None,
        "absent_total": neg_n, "absent_answered": neg_answered, "absent_low": neg_low if neg_n else None,
        "bands": bands, "bands_ndcg": bands_ndcg, "worst5": worst5, "ranks": ranks, "rows": rows_out,
    }


def show(r):
    print("题库指纹 %s（%d 道真题%s）" % (r["fingerprint"], r["qset_n"], " + 14 道假题" if r["absent_total"] else ""))
    try:
        print("语料指纹 %s（118 条，语料一改这个就变）" % corpus_fingerprint())
    except Exception:
        pass
    print("")
    if not r["n"]:
        print("一道都没答上，看看 id 是不是写成 F01 这样")
        return
    print("做了 %d 题：第一名命中 %d 题，@1 = %.1f%%" % (r["n"], r["hit"], r["at1"]))
    print("前三条里 %s%%，前五条里 %s%%" % (r["at3"], r.get("at5")))
    if r.get("ndcg5") is not None:
        print("前五条排得好不好 nDCG@5 = %.3f（金标靠前加分，错的挤在金标前面扣分）" % r["ndcg5"])
        w = r.get("worst5") or []
        if w:
            print("  排序失分最狠的五道：" + "；".join(
                "%s %s %.3f（%s）" % (x["id"], x["band"], x["ndcg"],
                                     "金标不在前五" if x["pos"] >= 99 else "金标在第 %d 位" % x["pos"])
                for x in w))
    if r.get("multi_n"):
        print("其中 %d 道题得两条都翻出来才算答全：两条都在前五 %d 道（%.1f%%），都在前三 %d 道"
              % (r["multi_n"], r["multi_at5"], r["multi_rate"], r["multi_at3"]))
    print("")
    print("按难度分（左：第一名对了几道；右：nDCG@5，同一档里金标被挤到后面也会掉分）：")
    band_nd = r.get("bands_ndcg") or {}

    def _band_line(b):
        h, t = r["bands"][b]
        nd = band_nd.get(b)
        if nd is None:
            return "  %-11s %2d / %2d   nDCG  —" % (b, h, t)
        return "  %-11s %2d / %2d   nDCG %.3f" % (b, h, t, nd)

    for b in BAND_ALL:
        if b in r["bands"]:
            print(_band_line(b))
    for b in r["bands"]:
        if b not in BAND_ALL:
            print(_band_line(b))
    if not r["absent_total"]:
        print("")
        print("14 道假题这一维没测（--absent-mode off）：search 接口天生返回前 k 条，判不出拒答，不报分。")
    if r["absent_total"]:
        print("")
        answered = r["absent_answered"]
        total = r["absent_total"]
        if answered == total and not r["absent_low"]:
            # 2026-12-12（0.30）：search 天生返回前 k 条，「给了条目」是接口性质、不是答错。
            print("库里没有的那 %d 道：接口都回了条目。但「回了条目」不等于答错 —— 这一维只有库自己说" % total)
            print("「没有」才算拒答（答案里带 lvl=2 那种），这份答案没有这个信号，这一维不判分。")
            print("  若这批是 run_bench --absent-mode inject 跑的：给了条目 = 没拒答，"
                  "这一批就是 0 / %d 拒答。" % total)
        else:
            print("库里没有的那 %d 道：%d 道一道没答（真拒答），%d 道给了条目"
                  % (total, total - answered, answered))
        if r["absent_low"]:
            print("  其中 %d 道它自己说「很可能没有」" % r["absent_low"])


# ---------------------------------------------------------------- 自检
def selftest():
    qs, ng = load_bank()
    print("读题：真题 %d 道，假题 %d 道" % (len(qs), len(ng)))
    fp = fingerprint(qs, ng)
    ok_fp = fp == EXPECT_FP
    print("指纹 %s %s" % (fp, "对得上" if ok_fp else "!! 对不上期望 %s" % EXPECT_FP))
    cfp = content_fingerprint(qs, ng)
    ok_cfp = cfp == EXPECT_CONTENT_FP
    print("题面指纹 %s %s（不含档位；它不变，旧成绩才敢沿用）"
          % (cfp, "对得上" if ok_cfp else "!! 对不上期望 %s" % EXPECT_CONTENT_FP))

    def run(ans, qset=100):
        return grade(qs, ng, ans, qset)

    # 1) 全对
    a = [{"id": q["id"], "top": (q.get("gold") or ["x"]) + ["zzz"]} for q in qs]
    r = run(a)
    c1 = r["n"] == len(qs) and r["hit"] == len(qs) and r["at1"] == 100.0
    # 2) 全错
    a = [{"id": q["id"], "top": ["nope_%d" % i]} for i, q in enumerate(qs)]
    r2 = run(a)
    c2 = r2["hit"] == 0 and r2["at1"] == 0.0
    # 3) 标准答案放第 2 位：@1 不中、@3 中
    a = [{"id": q["id"], "top": ["zzz"] + (q.get("gold") or ["x"])} for q in qs]
    r3 = run(a)
    c3 = r3["hit"] == 0 and r3["at3"] == 100.0
    # 4) 半对
    half = [{"id": q["id"], "top": (q.get("gold") or ["x"])} for q in qs[: len(qs) // 2]]
    r4 = run(half)
    c4 = r4["hit"] == len(qs) // 2
    # 5) 假题：给东西算硬答，空算拒答；lvl=2 算真拒答
    a = [{"id": q["id"], "top": (q.get("gold") or ["x"])} for q in qs]
    a += [{"id": q["id"], "top": ["m001"], "lvl": 2} for q in ng[:6]]
    a += [{"id": q["id"], "top": [], "lvl": 2} for q in ng[6:]]
    r5 = run(a, 114)
    c5 = r5["absent_total"] == len(ng) and r5["absent_answered"] == 6 and r5["absent_low"] == len(ng)
    # 6) 少答几题：分母跟着少，不该按 62 算
    a = [{"id": q["id"], "top": (q.get("gold") or ["x"])} for q in qs[:10]]
    r6 = run(a)
    c6 = r6["n"] == 10 and r6["at1"] == 100.0

    # 7) 114 口径全交：100 真题 + 14 假题都交上来，不该再提示少交
    a = [{"id": q["id"], "top": (q.get("gold") or [])} for q in qs]
    a += [{"id": q["id"], "top": []} for q in ng]
    r7 = run(a, 114)
    c7 = (r7["n"] + (r7["absent_total"] or 0)) == 114 and r7["absent_answered"] == 0

    # 8) 老口径 62：该筛到 62 道（0.51 补的 10 道也摘掉），指纹得和文档里的 43b0e532e0c1f3e7 对得上
    a = [{"id": q["id"], "top": (q.get("gold") or [])} for q in qs]
    r8 = run(a, 62)
    c8 = r8["qset_n"] == 62 and r8["fingerprint"] == "43b0e532e0c1f3e7"
    # 9) 快测 12：筛到 12 道，10 档各留一道
    r9 = run(a, 12)
    c9 = r9["qset_n"] == 12 and r9["n"] == 12

    for name, ok in [("全对 100%", c1), ("全错 0%", c2), ("错位 @3=100", c3),
                     ("半对 50%", c4), ("假题拒答/硬答", c5), ("少答不改分母", c6),
                     ("114 全交不误报", c7), ("62 筛得对", c8), ("12 筛得对", c9)]:
        print("  %-14s %s" % (name, "通过" if ok else "!! 不对"))
    allok = all([ok_fp, ok_cfp, c1, c2, c3, c4, c5, c6, c7, c8, c9])
    print("")
    print("自检%s" % ("全部通过" if allok else "有不对的地方"))
    return 0 if allok else 1


def main():
    ap = argparse.ArgumentParser(description="题库判分（只判分，不跑库）")
    ap.add_argument("--answers", help="答案文件（json / jsonl）")
    ap.add_argument("--set", type=int, default=100, dest="qset",
                    help="判几道：12 / 100（默认，横评就是这个口径）/ 114（含 14 道假题）；92 / 106 是老口径（100 里摘掉 0.45 补的 8 道）；62 是内部复测用的老集")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--out", help="把结果存成能上榜的 JSON")
    ap.add_argument("--selftest", action="store_true", help="用合成答案验判分口径")
    ap.add_argument("--replay", action="store_true",
                    help="同一份答案连判两次，验两次结果逐字节一致（可复现的最低标准）")
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    if not a.answers:
        ap.print_help()
        return 2

    qs, ng = load_bank()
    fp = fingerprint(qs, ng)
    if fp != EXPECT_FP:
        print("注意：题库指纹是 %s，和公认的 %s 不一样——这份分数不该进榜。" % (fp, EXPECT_FP),
              file=sys.stderr)
    ans = load_answers(Path(a.answers))
    meta = peek_meta(Path(a.answers))
    r = grade(qs, ng, ans, a.qset)

    if a.replay:
        # 判分是纯函数，同一份答案连判两次必须一模一样。这条最便宜，也最容易被改坏：
        # 只要有人在结果里塞时间戳、或者用 dict 遍历顺序参与计算，这里就会红。
        b1 = json.dumps(grade(qs, ng, ans, a.qset), ensure_ascii=False, sort_keys=True)
        b2 = json.dumps(grade(qs, ng, ans, a.qset), ensure_ascii=False, sort_keys=True)
        same = b1 == b2
        print("重判两次：%s（%d 字节 / %d 字节）"
              % ("逐字节一致" if same else "不一致", len(b1), len(b2)))
        if not meta.get("at"):
            print("提醒：这份答案里没有顶层 at，可复现性少一环（顺序指纹也一起缺）")
        elif not meta.get("env"):
            print("提醒：有 at 但没有 env，缺写入顺序指纹和 embedder")
        if not same:
            return 3

    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        show(r)
        if r["n"] + (r["absent_total"] or 0) < a.qset and not (a.qset >= 104 and r["n"] == 90) and not (a.qset in (82, 96) and r["n"] == 82):
            print("\n注意：只交了 %d 道，%d 道口径下分母按 %d 算——百分比只在这些题里成立，"
                  "别拿它跟横评的 %d 道直接比。" % (r["n"], a.qset, r["n"], a.qset))

    if a.out:
        out = {
            # 有 at 就用答案自己那次的时间：同一份答案重判两次，这里必须一样。
            "submit_time": meta.get("at") or __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "bench": "%s %s" % (BENCH_DATE, r["build"]), "build": r["build"], "fingerprint": r["fingerprint"],
            "qset": r["qset_n"],                        # 0.27：成绩单自己带「题量」，免得 82 和 96 被并排看成同一个榜
            "hit": r["hit"], "n": r["n"], "at1": r["at1"], "at3": r["at3"], "ndcg5": r.get("ndcg5"),
            "absent_answered": r["absent_answered"], "absent_total": r["absent_total"],
            "bands": r["bands"], "bands_ndcg": r["bands_ndcg"], "ranks": r["ranks"], "rows": r["rows"],
        }
        if meta.get("env"):
            out["env"] = meta["env"]
        Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print("\n已存：%s" % a.out)
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.exit(main())
