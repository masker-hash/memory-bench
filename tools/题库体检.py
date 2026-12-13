"""题库体检：只读，不改题。检查 90 真题 + 14 假题 + 118 条语料的内部一致性。

用法：python tools\\题库体检.py
"""
import json
import math
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
V2 = ROOT / "bench" / "v2"
BANDS = {"fact": 8, "alias": 8, "hard": 8, "superseded": 7, "scope": 3, "pref": 8, "event": 8,
         "time": 14, "multi": 12, "longdoc": 6, "count": 2, "expire": 2, "conflict": 4}

ok, bad = [], []


def ck(cond, label, detail=""):
    (ok if cond else bad).append(label)
    print(("[OK]  " if cond else "[!!]  ") + label + (("  " + detail) if detail else ""))


def load(p):
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def main():
    qs = load(V2 / "questions.jsonl")
    ng = load(V2 / "questions_absent.jsonl")
    cor = load(V2 / "corpus.jsonl")

    print("=== 规模 ===")
    ck(len(qs) == 90, "真题 90 道", "实际 %d" % len(qs))
    ck(len(ng) == 14, "假题 14 道", "实际 %d" % len(ng))
    ck(len(cor) == 118, "语料 118 条", "实际 %d" % len(cor))

    print("=== 编号 ===")
    qid = Counter(q["id"] for q in qs)
    nid = Counter(q["id"] for q in ng)
    ck(all(v == 1 for v in qid.values()), "真题题号不重复",
       "重复：%s" % [k for k, v in qid.items() if v > 1])
    ck(all(v == 1 for v in nid.values()), "假题题号不重复")
    ck(not (set(qid) & set(nid)), "真题与假题编号不交叉")
    ck(sorted(nid) == ["N%02d" % i for i in range(1, 15)], "假题正好 N01–N14",
       "实际 %s" % sorted(nid)[:3])
    cid = Counter(c["id"] for c in cor)
    ck(all(v == 1 for v in cid.values()), "语料编号不重复",
       "重复：%s" % [k for k, v in cid.items() if v > 1])

    print("=== 答案与语料对得上 ===")
    corp = set(cid)
    miss = [(q["id"], g) for q in qs for g in q["gold"] if g not in corp]
    ck(not miss, "每道真题的答案 id 都在语料里", "缺 %s" % miss[:5] if miss else "")
    ck(all(q["gold"] for q in qs), "没有空答案的真题",
       "空的：%s" % [q["id"] for q in qs if not q["gold"]])
    # needs 是「多答案题：这几条都要在前五里」，可以是 gold 之外的佐证条目；
    # 判分器（判分.py 第 230 行）用它算「都在前五 / 都在前三」，不参与 @1 与指纹。
    n_missing = [(q["id"], n) for q in qs for n in (q.get("needs") or []) if n not in corp]
    ck(not n_missing, "needs 里的 id 都在语料里", "缺 %s" % n_missing[:5] if n_missing else "")
    n_nogold = [q["id"] for q in qs if q.get("needs") and not set(q["gold"]) <= set(q["needs"])]
    ck(not n_nogold, "有 needs 的题，gold 必须在 needs 里（否则两套口径打架）",
       "打架：%s" % n_nogold[:5] if n_nogold else "")
    print("     多答案题（needs 多于一条）：%d 道" % sum(1 for q in qs if len(q.get("needs") or []) > 1))

    print("=== 分档 ===")
    bands = Counter(q["band"] for q in qs)
    for b, n in BANDS.items():
        ck(bands.get(b, 0) == n, "档 %-10s %d 道" % (b, n), "实际 %d" % bands.get(b, 0))
    extra = [b for b in bands if b not in BANDS]
    ck(not extra, "没有未登记的新档位", "多出：%s" % extra)
    ck(sum(bands.values()) == 90, "各档加起来 = 90", "实际 %d" % sum(bands.values()))

    print("=== 问句本身 ===")
    dup = [t for t, n in Counter(q["q"].strip() for q in qs).items() if n > 1]
    ck(not dup, "没有两句一模一样的问句", "重复：%s" % dup[:3] if dup else "")
    short = [(q["id"], len(q["q"])) for q in qs if len(q["q"]) < 4]
    ck(not short, "没有过短的问句（<4 字）", "%s" % short[:5] if short else "")
    long_ = [(q["id"], len(q["q"])) for q in qs if len(q["q"]) > 60]
    ck(not long_, "没有超长问句（>60 字）", "%s" % long_[:5] if long_ else "")
    # 问句里直接写出答案 id 或答案原文，等于送分
    leak = [(q["id"], g) for q in qs for g in q["gold"] if g in q["q"]]
    ck(not leak, "问句里没有直接写出答案编号", "%s" % leak[:5] if leak else "")

    print("=== 语料质量 ===")
    empty = [c["id"] for c in cor if not (c.get("content") or "").strip()]
    ck(not empty, "没有空正文的语料", "%s" % empty[:5] if empty else "")
    notitle = [c["id"] for c in cor if not (c.get("title") or "").strip()]
    ck(not notitle, "每条语料都有标题", "%s" % notitle[:5] if notitle else "")
    lens = [len(c["content"]) for c in cor]
    ck(min(lens) >= 10, "最短正文 ≥10 字", "最短 %d" % min(lens))
    ck(max(lens) <= 4000, "最长正文 ≤4000 字（免得一段吃掉整个上下文）", "最长 %d" % max(lens))
    print("     正文长度：中位 %d 字，均值 %d 字" % (sorted(lens)[len(lens) // 2], sum(lens) // len(lens)))

    print("=== 假题不该在库里 ===")
    cor_text = "\n".join((c.get("title") or "") + (c.get("content") or "") for c in cor)
    hit = [q["id"] for q in ng if any(w and w in cor_text for w in q.get("must_absent") or [])]
    ck(not hit, "假题标记的「不该出现词」语料里确实没有", "命中：%s" % hit[:5] if hit else "")

    print("\n=== 结论 ===")
    print("通过 %d 项，不通过 %d 项" % (len(ok), len(bad)))
    for b in bad:
        print("  要处理：" + b)
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
