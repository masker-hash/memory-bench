# -*- coding: utf-8 -*-
"""逐题体检：把 62 道题按「五家系统谁对谁错」分成三类，找出送分题、废题和真正有区分力的题。

输入（都已存在，不重跑模型）：
  results/国产嵌入模型_v2.json                     {题号: 名次}
  F:\\Temp\\dsh-root\\国外某库\\国外某库_result_v2.json   rows[{id,rank}]
  results/mnemo_v2_result.jsonl             {id, top[]}（按 gold 算名次）
  关键词 / 假向量：现场用 run_bench 重算（秒级）

输出：
  results/item_stats.json   逐题矩阵
  results/item_report.md    给人看的报告

用法：python item_stats.py
"""
import io
import json
import os
import sys

import numpy as np

B = r"F:\AI-WORK\记忆库\题库-外挂\bench"
V2 = os.path.join(B, "v2")
EXT = r"F:\Temp\dsh-root\国外某库\国外某库_result_v2.json"
sys.path.insert(0, B)
import run_bench as R  # noqa: E402

SYS = ["标准线", "国外某库", "Z.mnemo", "只查字", "乱编号"]
BAND_CN = {"fact": "直接事实", "alias": "换个说法", "hard": "要推理", "superseded": "已被更新",
           "pref": "个人偏好", "event": "过往事件", "time": "时间指认", "multi": "跨条聚合"}


def load(p):
    with io.open(p, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def rank_in(top, gold):
    for i, d in enumerate(top):
        if d in gold:
            return i + 1
    return 99


def main():
    corpus = load(os.path.join(V2, "corpus.jsonl"))
    qs = load(os.path.join(V2, "questions.jsonl"))
    ids = [c["id"] for c in corpus]

    ranks = {s: {} for s in SYS}

    # 国产嵌入模型
    for k, v in json.load(io.open(os.path.join(B, "results", "国产嵌入模型_v2.json"), encoding="utf-8")).items():
        ranks["标准线"][k] = int(v)

    # 国外某库
    for r in json.load(io.open(EXT, encoding="utf-8"))["rows"]:
        ranks["国外某库"][r["id"]] = int(r["rank"])

    # Z.mnemo
    for r in load(os.path.join(B, "results", "mnemo_v2_result.jsonl")):
        g = [q for q in qs if q["id"] == r["id"]]
        if g:
            ranks["Z.mnemo"][r["id"]] = rank_in(r.get("top") or [], g[0]["gold"])

    # 两个基线
    bm, ve = R.BM25(corpus), R.Vec(corpus)
    for tag, fn in (("只查字", bm.rank), ("乱编号", ve.rank)):
        for q in qs:
            order = [ids[i] for i in np.argsort(-np.asarray(fn(q["q"])))[:5]]
            ranks[tag][q["id"]] = rank_in(order, q["gold"])

    rows = []
    for q in qs:
        rk = {s: ranks[s].get(q["id"], 99) for s in SYS}
        hit = sum(1 for s in SYS if rk[s] == 1)
        top5 = sum(1 for s in SYS if rk[s] <= 5)
        if hit == len(SYS):
            kind = "送分"
        elif top5 == 0:
            kind = "废题"
        elif hit == 0:
            kind = "太难"
        else:
            kind = "关键"
        rows.append({"id": q["id"], "band": q["band"], "q": q["q"], "rank": rk,
                     "hit": hit, "top5": top5, "kind": kind})

    agg = {}
    for r in rows:
        agg.setdefault(r["band"], [0, 0, 0])
        agg[r["band"]][0] += 1
        agg[r["band"]][1] += r["hit"]
        agg[r["band"]][2] += r["top5"]

    kinds = {}
    for r in rows:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1

    out = {"rows": rows, "kinds": kinds,
           "bands": {b: {"n": v[0], "hit_sum": v[1], "top5_sum": v[2]} for b, v in agg.items()},
           "systems": SYS}
    json.dump(out, io.open(os.path.join(B, "results", "item_stats.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    md = ["# 62 道题逐题体检（五家系统一起看）", "",
          "口径：每家只看「金标有没有排第一」。命中算 ✓，第 2–5 名叫「找到但排错」，前五都没有算 ✗。", "",
          "## 一、按档看", "", "| 档 | 题数 | 五家合计命中 | 五家合计进前五 | 平均几家对 |",
          "|---|---|---|---|---|"]
    for b in ("fact", "alias", "hard", "superseded", "pref", "event", "time", "multi"):
        if b in agg:
            n, h, t5 = agg[b]
            md.append("| %s | %d | %d/%d | %d/%d | %.2f |" % (
                BAND_CN[b], n, h, n * 5, t5, n * 5, h / n))
    md += ["", "## 二、按题分三类", "",
           "- **送分题**（五家全对）：%d 道" % kinds.get("送分", 0),
           "- **关键题**（有人对有人错）：%d 道" % kinds.get("关键", 0),
           "- **太难**（五家都没排第一，但有人进前五）：%d 道" % kinds.get("太难", 0),
           "- **废题**（五家连前五都没进）：%d 道" % kinds.get("废题", 0), ""]

    for kind in ("废题", "太难"):
        sel = [r for r in rows if r["kind"] == kind]
        if sel:
            md += ["### %s" % kind, "", "| 题 | 档 | 问的是什么 | 各家名次 |", "|---|---|---|---|"]
            for r in sel:
                md.append("| %s | %s | %s | %s |" % (
                    r["id"], BAND_CN[r["band"]], r["q"],
                    " / ".join("%s %s" % (s, r["rank"][s] if r["rank"][s] < 99 else "—") for s in SYS)))
            md.append("")

    sel = [r for r in rows if r["kind"] == "关键"]
    md += ["### 关键题（真正拉开差距的）", "", "| 题 | 档 | 几家对 | 问的是什么 |", "|---|---|---|---|"]
    for r in sel:
        md.append("| %s | %s | %d/5 | %s |" % (r["id"], BAND_CN[r["band"]], r["hit"], r["q"]))
    md.append("")

    sel = [r for r in rows if r["kind"] == "送分"]
    md += ["### 送分题（五家全对，下版可以考虑换掉）", "",
           "、".join("%s（%s）" % (r["id"], r["q"]) for r in sel), ""]

    io.open(os.path.join(B, "results", "item_report.md"), "w", encoding="utf-8", newline="\n").write(
        "\n".join(md))

    print("分档：", kinds)
    for b in ("fact", "alias", "hard", "superseded", "pref", "event", "time", "multi"):
        if b in agg:
            n, h, t5 = agg[b]
            print("  %-6s %d 题，五家合计命中 %d/%d，进前五 %d/%d" % (BAND_CN[b], n, h, n * 5, t5, n * 5))
    print("\n废题：", [r["id"] for r in rows if r["kind"] == "废题"])
    print("太难：", [r["id"] for r in rows if r["kind"] == "太难"])
    print("-> results\\item_report.md / item_stats.json")


if __name__ == "__main__":
    main()
