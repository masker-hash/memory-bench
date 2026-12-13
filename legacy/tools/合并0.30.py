# -*- coding: utf-8 -*-
"""0.30 合并预演：把 4 道补题并进题库、16 对轮换换进换出，先算一遍结果，不写盘。

用法：
    python tools\\合并0.30.py --dry-run            只算，不写
    python tools\\合并0.30.py --apply --root bench_v3   真写（只允许 bench_v3 这种沙箱）

--apply 会先做 .bak 备份，然后重写 questions.jsonl / questions_holdout.jsonl。
生产目录 bench\\ 被硬拦住，改指纹这件事必须发生在沙箱里、验完再整体搬过去。
"""
import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

# 换出 → 换入（成对：指向同一份语料，换完分档不变）
SWAP = [
    ("P02", "HO06"), ("P04", "HO07"), ("P06", "HO14"), ("P07", "HO19"),
    ("E08", "HO08"), ("E05", "HO17"), ("E02", "HO15"),
    ("F01", "HO03"), ("F03", "HO04"), ("F06", "HO10"), ("F08", "HO18"),
    ("H06", "HO12"), ("H05", "HO11"),
    ("M07", "HO24"), ("M04", "HO23"),
    ("C01", "HO26"),
]

DRAFT_IDS = ["LD05", "LD06", "CF03", "CF04"]


def load_jsonl(p):
    with Path(p).open(encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def dump_jsonl(p, rows):
    with Path(p).open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def fp(qs, ng=None):
    lines = ["%s|%s|%s|%s" % (q["id"], q["band"], ",".join(q.get("gold") or []), q["q"]) for q in qs]
    for q in (ng or []):
        lines.append("%s|%s|%s|%s" % (q["id"], q.get("band") or "absent",
                                      ",".join(q.get("gold") or []), q["q"]))
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--root", default="bench_v3", help="题库目录，默认 bench_v3")
    a = ap.parse_args()

    root = Path(a.root)
    if "bench_v3" not in root.as_posix() and not root.as_posix().endswith("_v3"):
        sys.exit("拒绝：--root 必须是 bench_v3 这类沙箱目录，生产 bench\\ 不许直接改")

    v2 = root / "v2"
    qs = load_jsonl(v2 / "questions.jsonl")
    hs = load_jsonl(v2 / "questions_holdout.jsonl")
    ng = load_jsonl(v2 / "questions_absent.jsonl")
    corpus = load_jsonl(v2 / "corpus.jsonl")
    draft = load_jsonl(v2 / "_draft_0.30.jsonl")

    cids = {c["id"] for c in corpus}
    qmap = {q["id"]: q for q in qs}
    hmap = {h["id"]: h for h in hs}

    problems = []
    for out_id, in_id in SWAP:
        if out_id not in qmap:
            problems.append("换出题不在题库：%s" % out_id)
        if in_id not in hmap:
            problems.append("换入题不在留出池：%s" % in_id)
    for d in draft:
        if d["id"] in qmap:
            problems.append("补题 id 撞现题：%s" % d["id"])
        if d["id"] not in DRAFT_IDS:
            problems.append("草案里有计划外的题：%s" % d["id"])

    # 合并
    out_ids = {o for o, _ in SWAP}
    in_ids = {i for _, i in SWAP}
    kept = [q for q in qs if q["id"] not in out_ids]
    merged = kept + draft + [hmap[i] for i in sorted(in_ids)]
    merged.sort(key=lambda q: q["id"])
    retired = [qmap[o] for o in sorted(out_ids)]
    holdout_new = [h for h in hs if h["id"] not in in_ids] + retired
    holdout_new.sort(key=lambda h: h["id"])

    # 金标都在语料里
    for q in merged:
        for g in (q.get("gold") or []):
            if g not in cids:
                problems.append("金标不在语料：%s→%s" % (q["id"], g))

    # 重复角度的提醒：换入题与留下来的题共用金标时列出来（不阻断，只是提醒）
    share = {}
    for q in kept:
        for g in (q.get("gold") or []):
            share.setdefault(g, []).append(q["id"])
    dup_hint = []
    for i in sorted(in_ids):
        h = hmap[i]
        hit = sorted({x for g in (h.get("gold") or []) for x in share.get(g, [])})
        if hit:
            dup_hint.append("%s(%s) 与留下来的 %s 同金标" % (i, ",".join(h.get("gold") or []), ",".join(hit)))

    bands = {}
    for q in merged:
        bands[q["band"]] = bands.get(q["band"], 0) + 1

    # 62 新集：82 减去「新补 4 + 换入 16」
    new_ids = set(DRAFT_IDS) | in_ids
    sixty_two = [q for q in merged if q["id"] not in new_ids]

    print("合并后 %d 道 / 假题 %d 道 / 全量 %d" % (len(merged), len(ng), len(merged) + len(ng)))
    print("分档：", "，".join("%s %d" % (k, v) for k, v in sorted(bands.items())))
    print("每档最少：%d 道" % min(bands.values()))
    print()
    print("指纹（预演值，未写盘）：")
    print("  82 题口径      %s" % fp(merged))
    print("  96 全量口径    %s" % fp(merged, ng))
    print("  62 新集（%d 道） %s" % (len(sixty_two), fp(sixty_two)))
    print("  语料 %d 条      %s（没动语料就该和现在一样）" % (
        len(corpus),
        hashlib.sha256("\n".join("%s|%s|%s" % (c["id"], c.get("t", ""), c["content"])
                                 for c in corpus).encode("utf-8")).hexdigest()[:16]))
    print()
    print("换出 %d 道 / 换入 %d 道 / 补 %d 道；留出池 %d → %d" % (
        len(retired), len(in_ids), len(draft), len(hs), len(holdout_new)))
    if dup_hint:
        print("提醒（换入题与留下来的题共用金标，属设计内的同一语料另一角度）：")
        for x in dup_hint:
            print("  -", x)
    if problems:
        print("!! 有 %d 处要处理：" % len(problems))
        for p in problems:
            print("  -", p)
    else:
        print("检查全过：id 不撞、换入换出都在位、金标全在语料。")

    if a.apply and not problems:
        for f in ("questions.jsonl", "questions_holdout.jsonl"):
            shutil.copyfile(v2 / f, v2 / (f + ".bak030"))
        dump_jsonl(v2 / "questions.jsonl", merged)
        dump_jsonl(v2 / "questions_holdout.jsonl", holdout_new)
        print("已写盘（备份 *.bak030）：%s" % v2)
    elif a.apply:
        print("有检查没过，拒绝写盘。")
    else:
        print("（dry-run：没有写盘）")


if __name__ == "__main__":
    main()
