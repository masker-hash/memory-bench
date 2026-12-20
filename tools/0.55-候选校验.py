# -*- coding: utf-8 -*-
"""0.55 扩题候选校验：只读，不改题库。

校验两份候选（追问档 FU、溯源档 SRC）能不能进下一步试跑：
  1. id 唯一、与现役 100+14 道不重号；
  2. gold 全部能在 bench/v2/corpus.jsonl 里找到；
  3. 追问档：prev_q、q、why 都不能空，且 prev_q 与 q 不能一样；
  4. 溯源档：supported 题 must_have 非空，且每个关键词都能在
     gold 条目的标题+正文里原样找到；claim_style 为 paraphrase 的
     转述题，claim 里不许原样出现任何 must_have 词（否则成了抄题）；
     contradicted 题 gold 指向库中与说法相矛盾的那条原文（用于判「可推翻」），
     must_have 是反证词，同样必须能在 gold 原文里原样找到。

用法：python tools/0.55-候选校验.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
V2 = ROOT / "bench" / "v2"
FU = ROOT / "tools" / "0.55-候选-追问.jsonl"
SRC = ROOT / "tools" / "0.55-候选-溯源.jsonl"


def load_jsonl(p: Path):
    rows = []
    for i, ln in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        ln = ln.strip()
        if not ln:
            continue
        try:
            rows.append(json.loads(ln))
        except Exception as e:
            raise SystemExit("[!!] %s 第 %d 行不是合法 JSON：%s" % (p.name, i, e))
    return rows


def main() -> int:
    corpus = {r["id"]: r for r in load_jsonl(V2 / "corpus.jsonl")}
    existing = set()
    for name in ("questions.jsonl", "questions_absent.jsonl"):
        for r in load_jsonl(V2 / name):
            existing.add(r["id"])

    bad = []

    def ck(cond, msg):
        if not cond:
            bad.append(msg)

    for path, expect_prefix, kind in ((FU, "FU", "followup"), (SRC, "SRC", "provenance")):
        rows = load_jsonl(path)
        seen = set()
        for r in rows:
            rid = r.get("id", "")
            ck(rid.startswith(expect_prefix), "%s: id 前缀不对 %r" % (path.name, rid))
            ck(rid not in seen, "%s: id 重复 %s" % (path.name, rid))
            ck(rid not in existing, "%s: id 与现役题库重号 %s" % (path.name, rid))
            seen.add(rid)
            ck(r.get("band") == kind, "%s: %s band 应为 %s" % (path.name, rid, kind))
            for g in r.get("gold", []):
                ck(g in corpus, "%s: %s 的 gold %s 不在语料里" % (path.name, rid, g))
            if kind == "followup":
                for k in ("prev_q", "q", "why"):
                    ck(isinstance(r.get(k), str) and r[k].strip(), "%s: %s 缺 %s" % (path.name, rid, k))
                ck(r.get("prev_q") != r.get("q"), "%s: %s 的 prev_q 与 q 一样" % (path.name, rid))
                ck(bool(r.get("gold")), "%s: %s 没有 gold" % (path.name, rid))
            else:
                st = r.get("src_type")
                ck(st in ("supported", "contradicted"), "%s: %s src_type 非法 %r" % (path.name, rid, st))
                if st == "supported":
                    mh = r.get("must_have") or []
                    ck(bool(r.get("gold")), "%s: %s supported 但没有 gold" % (path.name, rid))
                    ck(len(mh) > 0, "%s: %s must_have 为空" % (path.name, rid))
                    blob = "\n".join(
                        (corpus[g].get("title", "") + "\n" + corpus[g].get("content", ""))
                        for g in r.get("gold", []) if g in corpus
                    )
                    for kw in mh:
                        ck(kw in blob, "%s: %s 的关键词 %r 在 gold 原文里找不到" % (path.name, rid, kw))
                    style = r.get("claim_style")
                    ck(style in (None, "literal", "paraphrase"), "%s: %s claim_style 非法 %r" % (path.name, rid, style))
                    if style == "paraphrase":
                        for kw in mh:
                            ck(kw not in r.get("claim", ""), "%s: %s 转述题 claim 原样含证据词 %r（成了抄题）" % (path.name, rid, kw))
                else:
                    mh = r.get("must_have") or []
                    ck(bool(r.get("gold")), "%s: %s contradicted 缺反证 gold" % (path.name, rid))
                    ck(len(mh) > 0, "%s: %s contradicted must_have 为空" % (path.name, rid))
                    blob = "\n".join(
                        (corpus[g].get("title", "") + "\n" + corpus[g].get("content", ""))
                        for g in r.get("gold", []) if g in corpus
                    )
                    for kw in mh:
                        ck(kw in blob, "%s: %s 的反证词 %r 在 gold 原文里找不到" % (path.name, rid, kw))

    fu = load_jsonl(FU)
    src = load_jsonl(SRC)
    print("追问档 %d 道，溯源档 %d 道（支持 %d / 矛盾 %d），语料 %d 条" % (
        len(fu), len(src),
        sum(1 for r in src if r.get("src_type") == "supported"),
        sum(1 for r in src if r.get("src_type") == "contradicted"),
        len(corpus)))
    if bad:
        for b in bad:
            print("[!!]", b)
        print("不通过 %d 处" % len(bad))
        return 1
    print("全过：候选题 id、gold、关键词都与现役语料对得上")
    return 0


if __name__ == "__main__":
    sys.exit(main())