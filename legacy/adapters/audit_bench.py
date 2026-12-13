# -*- coding: utf-8 -*-
"""题库自检：结构对不对、题面有没有「字面泄漏」、有没有「一个问句能对上好几条」的歧义。

不改题库、不跑模型，几秒钟出报告。写在这里是因为「绝对公平公正」这句要求，
只能靠一条条量出来，不能靠感觉。

输出：results/audit.md
用法：python audit_bench.py
"""
import hashlib
import io
import itertools
import json
import os
import re

B = r"F:\AI-WORK\记忆库\题库-外挂\bench"
V2 = os.path.join(B, "v2")
BANDS = {"fact", "alias", "hard", "superseded", "pref", "event", "time", "multi", "absent"}


def load(p):
    with io.open(p, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def grams(text, n=4):
    t = re.sub(r"\s+", "", text)
    return {t[i:i + n] for i in range(len(t) - n + 1)}


def main():
    corpus = load(os.path.join(V2, "corpus.jsonl"))
    qs = load(os.path.join(V2, "questions.jsonl"))
    neg = load(os.path.join(V2, "questions_absent.jsonl"))
    ids = {c["id"] for c in corpus}
    doc = {c["id"]: (c["title"] + "。" + c["content"]) for c in corpus}

    bad = []
    # 1) 结构
    if len(ids) != len(corpus):
        bad.append("语料 id 重复")
    for q in qs + neg:
        if q["band"] not in BANDS:
            bad.append("%s 档位不认识：%s" % (q["id"], q["band"]))
        for g in q.get("gold") or []:
            if g not in ids:
                bad.append("%s 的金标 %s 不在语料里" % (q["id"], g))
        if q["band"] != "absent" and not (q.get("gold") or []):
            bad.append("%s 是真题却没有金标" % q["id"])
    if len({q["id"] for q in qs + neg}) != len(qs) + len(neg):
        bad.append("题号重复")
    if not all(c.get("t") for c in corpus):
        bad.append("有语料缺 t（记录日期）")

    # 2) 字面泄漏：问句里出现了 gold 那条独有的 4 字片段
    leak = []
    for q in qs:
        qg = grams(q["q"])
        own = set().union(*[grams(doc[g]) for g in q["gold"]]) if q["gold"] else set()
        other = set().union(*[grams(d) for k, d in doc.items() if k not in q["gold"]])
        shared = qg & (own - other)
        if shared:
            leak.append((q["id"], "、".join(sorted(shared)[:4])))

    # 3) 歧义：问句的 4 字片段同时命中两条以上语料，其中一条是金标
    amb = []
    for q in qs:
        qg = grams(q["q"])
        hits = [k for k, d in doc.items() if len(qg & grams(d)) >= 3]
        if q["gold"] and len(hits) > 1:
            others = [h for h in hits if h not in q["gold"]]
            if others:
                amb.append((q["id"], q["gold"], others[:4], q["q"]))

    # 4) 指纹
    lines = []
    for o in qs + neg:
        lines.append("|".join([o["id"], o["band"], ",".join(o.get("gold") or []), o["q"]]))
    fp = hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]

    md = ["# 题库自检报告（0.23）", "",
          "- 语料 %d 条，真题 %d 道，假题 %d 道" % (len(corpus), len(qs), len(neg)),
          "- 题库指纹 `%s`（%d 道题）" % (fp, len(qs) + len(neg)),
          "- 结构问题：%s" % ("无" if not bad else "；".join(bad)), "",
          "## 一、题面字面泄漏（%d / %d 道）" % (len(leak), len(qs)), "",
          "问句里出现了只有金标那条才有的 4 字片段，靠「长得像」就能对上的题。数字越小越好，0 做不到。", ""]
    md += ["| 题 | 泄漏片段 |", "|---|---|"] + ["| %s | %s |" % x for x in leak] if leak else ["一条都没有。"]
    md += ["", "> 旧题库是 43/48，v2.1 之后大幅下降；这一版继续压。", "",
           "## 二、一个问句能对上好几条（%d 道，需人工看一眼）" % len(amb), ""]
    if amb:
        md += ["| 题 | 金标 | 同时命中的别的条 | 问句 |", "|---|---|---|---|"]
        md += ["| %s | %s | %s | %s |" % (a[0], "、".join(a[1]), "、".join(a[2]), a[3]) for a in amb]
    else:
        md.append("没有。")
    md += ["", "命中 3 个以上 4 字片段的才算「像」，所以这张表是筛查，不是判罪："
               "有些题本来就该有邻居（同话题干扰是故意的），要人看的是「被邻居顶上来之后，答案还唯不唯一」。", "",
           "## 三、结论", ""]
    md.append("- 结构：%s" % ("全部通过" if not bad else "有 %d 处问题，见上" % len(bad)))
    md.append("- 字面泄漏：%d 道（%.0f%%），意味着这些题关键词基线也能做对，是「送分」的一大来源" % (
        len(leak), 100.0 * len(leak) / len(qs)))
    md.append("- 歧义待看：%d 道" % len(amb))

    io.open(os.path.join(B, "results", "audit.md"), "w", encoding="utf-8", newline="\n").write("\n".join(md))
    print("\n".join(md[:8]))
    print("\n字面泄漏 %d 道：%s" % (len(leak), "、".join(x[0] for x in leak)))
    print("歧义待看 %d 道：%s" % (len(amb), "、".join(x[0] for x in amb)))
    print("-> results\\audit.md")


if __name__ == "__main__":
    main()
