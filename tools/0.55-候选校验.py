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

用法：
  python tools/0.55-候选校验.py
  python tools/0.55-候选校验.py --merge-preflight
      # 在原有校验之外再做合版预检：重复题面、同金标同反证词近重复（相似度≥0.90）、
      # 与现役重题、金标覆盖度、金标复用、同题 gold 重复、反证词全抄进说法、
      # 合版题量统计；有未过项时返回非零。
      # 编号连续性（FU01…、SRC01…、SRC-N01…）在默认校验里也检查。
"""
from __future__ import annotations

import argparse
import difflib
import json
import sys
from collections import Counter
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


def preflight(corpus, active, absent, fu, src, bad):
    """合版前只读预检：重复题面、与现役重题、金标覆盖与复用、合版题量。"""
    issues = list(bad)
    lines = []
    active_q = {r.get("q", "").strip() for r in active}
    fu_q = {}
    for r in fu:
        key = r.get("q", "").strip()
        fu_q.setdefault(key, []).append(r.get("prev_q", "").strip())
    for q, prevs in sorted(fu_q.items()):
        if len(prevs) > 1 and len(set(prevs)) == 1:
            issues.append("追问档题面重复且前文也相同：%s" % q)
    fu_pair = Counter((r.get("prev_q", "").strip(), r.get("q", "").strip()) for r in fu)
    for pair, n in fu_pair.items():
        if n > 1:
            issues.append("追问档 (prev_q, q) 重复 %d 次：%s -> %s" % (n, pair[0], pair[1]))
    src_claim = Counter(r.get("claim", "").strip() for r in src)
    for claim, n in src_claim.items():
        if n > 1:
            issues.append("溯源档 claim 重复 %d 次：%s" % (n, claim))
    for i in range(len(src)):
        a = src[i]
        for j in range(i + 1, len(src)):
            b = src[j]
            if set(a.get("gold", [])) & set(b.get("gold", [])) and set(a.get("must_have", [])) & set(b.get("must_have", [])):
                ratio = difflib.SequenceMatcher(None, a.get("claim", ""), b.get("claim", "")).ratio()
                if ratio >= 0.90:
                    issues.append("溯源档 %s 与 %s 同金标同反证词且说法相似度 %.2f（近重复）" % (a.get("id"), b.get("id"), ratio))
    for f in fu:
        if f.get("q", "").strip() in active_q:
            issues.append("追问档 %s 与现役题面重题" % f.get("id"))
    for s in src:
        if s.get("claim", "").strip() in active_q:
            issues.append("溯源档 %s 与现役题面重题" % s.get("id"))
    for name, rows in (("现役题", active), ("缺答对照题", absent)):
        for r in rows:
            for g in r.get("gold", []):
                if g not in corpus:
                    issues.append("%s %s 的 gold %s 不在语料里" % (name, r.get("id"), g))
    for rows in (active, absent, fu, src):
        for r in rows:
            gs = r.get("gold", [])
            if len(gs) != len(set(gs)):
                issues.append("%s 的 gold 列表含重复项：%s" % (r.get("id"), gs))
    for r in src:
        if r.get("src_type") == "contradicted":
            mh = r.get("must_have") or []
            if mh and all(k in r.get("claim", "") for k in mh):
                issues.append("溯源档 %s 的反证词全部原样出现在说法里：%s" % (r.get("id"), mh))
    covered = set()
    for rows in (active, fu, src):
        for r in rows:
            covered.update(r.get("gold", []))
    uncovered = sorted(set(corpus) - covered)
    freq = Counter()
    for rows in (active, fu, src):
        for r in rows:
            freq.update(r.get("gold", []))
    reused = [(g, n) for g, n in freq.most_common() if n > 1]
    bands = Counter(r.get("band", "") for r in active)
    for r in fu + src:
        bands[r.get("band", "")] += 1
    merged_total = len(active) + len(fu) + len(src)
    lines.append("合版预检：现役 %d + 追问 %d + 溯源 %d = %d 道" % (
        len(active), len(fu), len(src), merged_total))
    lines.append("金标覆盖：%d/%d 条语料，未覆盖 %d 条%s" % (
        len(covered & set(corpus)), len(corpus), len(uncovered),
        "：" + "、".join(uncovered) if uncovered else ""))
    lines.append("金标复用：去重 %d 条，被复用 %d 条，最高 %d 次%s" % (
        len(freq), len(reused), max(freq.values()) if freq else 0,
        "（" + "、".join("%s×%d" % x for x in reused[:8]) + (" 等" if len(reused) > 8 else "") + "）" if reused else ""))
    lines.append("合版后各档：%s" % "、".join("%s %d" % (k, bands[k]) for k in sorted(bands)))
    same_q = {q: len(v) for q, v in fu_q.items() if len(v) > 1}
    if same_q:
        lines.append("追问同问不同前文（正常）：%s" % "、".join("%s（%d 道）" % (q, n) for q, n in sorted(same_q.items())))
    lines.append("合版预检结果：%s" % ("通过" if not issues else "不通过 %d 处" % len(issues)))
    for x in issues:
        lines.append("[!!] " + x)
    return issues, lines


def preflight_selfcheck() -> int:
    """用合成数据验证合版预检的拦截逻辑，不读真实题库。"""
    def base():
        corpus = {
            "m1": {"title": "甲", "content": "甲内容"},
            "m2": {"title": "办公室键盘", "content": "办公室配的是薄膜键盘，敲起来几乎没声音，手感一般。"},
        }
        active = [{"id": "A01", "band": "fact", "q": "现役题", "gold": ["m1"]}]
        fu = [{"id": "FU01", "band": "followup", "prev_q": "前问一", "q": "后问一", "gold": ["m1"], "why": "测试"}]
        src = [{"id": "SRC01", "band": "provenance", "claim": "甲内容", "gold": ["m1"], "must_have": ["甲内容"], "src_type": "supported"}]
        return corpus, active, [], fu, src

    cases = []
    corpus, active, absent, fu, src = base()
    issues, lines = preflight(corpus, active, absent, fu, src, [])
    cases.append(("干净样例不报错", not issues))
    cases.append(("覆盖明细列出未覆盖 m2", any("m2" in ln for ln in lines)))

    corpus, active, absent, fu, src = base()
    fu2 = fu + [dict(fu[0])]
    issues, _ = preflight(corpus, active, absent, fu2, src, [])
    cases.append(("抓到同前文同题面重复", any("(prev_q, q) 重复" in x for x in issues)))

    corpus, active, absent, fu, src = base()
    fu2 = [fu[0], dict(fu[0], id="FU02", prev_q="前问二")]
    issues, _ = preflight(corpus, active, absent, fu2, src, [])
    cases.append(("同问不同前文放行", not issues))

    corpus, active, absent, fu, src = base()
    src2 = [
        {"id": "SRC02", "band": "provenance", "claim": "办公室配的键盘是静电容的，打字手不累。", "gold": ["m2"], "must_have": ["薄膜键盘", "几乎没声音"], "src_type": "contradicted"},
        {"id": "SRC03", "band": "provenance", "claim": "办公室配的键盘是静电容的，打字多的时候手不累。", "gold": ["m2"], "must_have": ["薄膜键盘", "几乎没声音"], "src_type": "contradicted"},
    ]
    issues, _ = preflight(corpus, active, absent, fu, src2, [])
    cases.append(("抓到同金标同反证词近重复", any("近重复" in x for x in issues)))

    corpus, active, absent, fu, src = base()
    fu2 = [dict(fu[0], q="现役题")]
    issues, _ = preflight(corpus, active, absent, fu2, src, [])
    cases.append(("抓到与现役重题", any("与现役题面重题" in x for x in issues)))

    corpus, active, absent, fu, src = base()
    active2 = [dict(active[0], gold=["mX"])]
    issues, _ = preflight(corpus, active2, absent, fu, src, [])
    cases.append(("抓到现役金标缺失", any("不在语料里" in x for x in issues)))

    corpus, active, absent, fu, src = base()
    active2 = [dict(active[0], gold=["m1", "m1"])]
    issues, _ = preflight(corpus, active2, absent, fu, src, [])
    cases.append(("抓到同一题 gold 重复", any("gold 列表含重复项" in x for x in issues)))

    corpus, active, absent, fu, src = base()
    src2 = [dict(src[0], id="SRC02", claim="甲内容", must_have=["甲内容"], src_type="contradicted")]
    issues, _ = preflight(corpus, active, absent, fu, src2, [])
    cases.append(("抓到反证词全抄进说法", any("反证词全部原样出现在说法里" in x for x in issues)))

    corpus, active, absent, fu, src = base()
    issues, lines = preflight(corpus, active, absent, fu, src, ["默认校验错误"])
    cases.append(("透传默认校验错误并判预检不通过", any("默认校验错误" in x for x in issues)
                  and any("合版预检结果：不通过" in ln for ln in lines)))

    bad = [name for name, ok in cases if not ok]
    for name, ok in cases:
        print("  %s %s" % ("[OK]" if ok else "[!!]", name))
    if bad:
        print("合版预检自检不通过：%s" % "、".join(bad))
        return 1
    print("合版预检自检通过：%d 项" % len(cases))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--merge-preflight", action="store_true", help="附带输出合版预检统计")
    ap.add_argument("--preflight-selfcheck", action="store_true", help="用合成数据自检合版预检的拦截逻辑")
    args = ap.parse_args()
    if args.preflight_selfcheck:
        return preflight_selfcheck()
    corpus = {r["id"]: r for r in load_jsonl(V2 / "corpus.jsonl")}
    existing = set()
    active = load_jsonl(V2 / "questions.jsonl")
    absent = load_jsonl(V2 / "questions_absent.jsonl")
    for r in active + absent:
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
    ck(set(r["id"] for r in fu) == set("FU%02d" % i for i in range(1, len(fu) + 1)),
       "追问档编号不连续（应为 FU01 起连续）")
    sup_ids = [r["id"] for r in src if r.get("src_type") == "supported"]
    con_ids = [r["id"] for r in src if r.get("src_type") == "contradicted"]
    ck(set(sup_ids) == set("SRC%02d" % i for i in range(1, len(sup_ids) + 1)),
       "溯源支持题编号不连续（应为 SRC01 起连续）")
    ck(set(con_ids) == set("SRC-N%02d" % i for i in range(1, len(con_ids) + 1)),
       "溯源矛盾题编号不连续（应为 SRC-N01 起连续）")
    print("追问档 %d 道，溯源档 %d 道（支持 %d / 矛盾 %d），语料 %d 条" % (
        len(fu), len(src),
        sum(1 for r in src if r.get("src_type") == "supported"),
        sum(1 for r in src if r.get("src_type") == "contradicted"),
        len(corpus)))
    issues = []
    if args.merge_preflight:
        issues, lines = preflight(corpus, active, absent, fu, src, bad)
        for ln in lines:
            print(ln)
    if bad:
        if not args.merge_preflight:
            for b in bad:
                print("[!!]", b)
            print("不通过 %d 处" % len(bad))
        return 1
    if args.merge_preflight:
        if issues:
            return 1
        print("全过：候选题 id、gold、关键词都对得上，合版预检通过")
    else:
        print("全过：候选题 id、gold、关键词都与现役语料对得上")
    return 0


if __name__ == "__main__":
    sys.exit(main())