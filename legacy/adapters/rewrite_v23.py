# -*- coding: utf-8 -*-
"""0.23：把 13 道「题面字面泄漏」的问句改成人话，gold 和语料一条不动。

为什么改：`audit_bench.py` 量出来这 13 道题的问句里，含有只有金标那条才有的 4 字片段，
关键词基线光靠「长得像」就能做对——这正是 v2 以来一直想压掉的那个毛病。
改完只影响指题的问法，不影响答案，所以金标不需要动。

跑完必须重算指纹并重跑五系统，否则旧分不认。
用法：python rewrite_v23.py [--apply]
"""
import hashlib
import io
import json
import os
import re
import sys

V2 = r"F:\AI-WORK\记忆库\题库-外挂\bench\v2"

NEW = {
    "F02": "我那台拼起来的机器，配的什么显卡",
    "F04": "我桌上那块屏是几寸的",
    "A08": "我主要负责的那个项目，甲方是什么来头",
    "H04": "我隔多久去看一趟我爸妈",
    "H08": "甲方对汇报材料有什么讲究",
    "S09": "我家无线网那台东西，中间那一台是什么型号",
    "E03": "同学办事那顿酒，我包了多少",
    "T04": "我表妹那场和我同学那场，中间隔了多久",
    "T05": "我烧得最厉害那回是哪个月",
    "T08": "青岛和威海这两趟，哪趟是今年的事",
    "M02": "我自己那块屏比单位那块大几寸",
    "M03": "被褥那套和身上穿的，哪个洗得勤",
    "M04": "现在这台手机比原来那台的内存大多少",
}


def load(p):
    with io.open(p, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def grams(t, n=4):
    t = re.sub(r"\s+", "", t)
    return {t[i:i + n] for i in range(len(t) - n + 1)}


def main():
    corpus = load(os.path.join(V2, "corpus.jsonl"))
    qs = load(os.path.join(V2, "questions.jsonl"))
    doc = {c["id"]: c["title"] + "。" + c["content"] for c in corpus}

    def leaks(q):
        qg = grams(q["q"])
        own = set().union(*[grams(doc[g]) for g in q["gold"]]) if q["gold"] else set()
        other = set().union(*[grams(d) for k, d in doc.items() if k not in q["gold"]])
        return qg & (own - other)

    print("改后逐题复查（还剩下的泄漏片段）：")
    left = []
    for q in qs:
        if q["id"] in NEW:
            cand = dict(q, q=NEW[q["id"]])
            lk = leaks(cand)
            print("  %-4s %s" % (q["id"], "、".join(sorted(lk)) or "干净"))
            if lk:
                left.append(q["id"])
    print("还有泄漏的：", left or "无")

    if "--apply" not in sys.argv:
        print("\n[dry] 没写入。加 --apply 才改。")
        return

    for q in qs:
        if q["id"] in NEW:
            q["note"] = (q.get("note", "") + "｜0.23 改问句去字面泄漏").strip("｜")
            q["q"] = NEW[q["id"]]
    with io.open(os.path.join(V2, "questions.jsonl"), "w", encoding="utf-8", newline="\n") as f:
        for q in qs:
            f.write(json.dumps({k: q[k] for k in ("id", "band", "q", "gold", "note")},
                               ensure_ascii=False) + "\n")
    neg = load(os.path.join(V2, "questions_absent.jsonl"))
    lines = ["|".join([o["id"], o["band"], ",".join(o.get("gold") or []), o["q"]]) for o in qs + neg]
    fp = hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]
    print("\n已写入，新指纹 %s（%d 道题）" % (fp, len(qs) + len(neg)))


if __name__ == "__main__":
    main()
