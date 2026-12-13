# -*- coding: utf-8 -*-
"""收分：把别人交上来的一份成绩核对完，再排成一张能比的表。

用法：
    python tools/收分.py 验 提交目录/            # 逐个核，打印「上表 / 退回 + 原因」
    python tools/收分.py 表 提交目录/            # 打印 markdown 表
    python tools/收分.py 表 提交目录/ --写        # 直接写进 README 里的标记块

提交目录里一份成绩要包含：
    我的成绩.json      # 判分.py --out 生成，不许手改
    result.jsonl       # 可选；有就重判一遍比对
    result_corpus_fp.txt 可省；语料指纹直接写在 json 的 corpus_fingerprint 里更好

核四件事（和 提交成绩.md 第四节一一对应）：
    1. 版本对：bench 是 0.30
    2. 指纹对：题库指纹必须是 96 的 6d0223bcbb976c93 或 82 的 1e396f9ed8b4aa7c
    3. 口径清：qset=82 且 absent_total=14 → 96 表；absent_total=0 → 82 表；62/12 一律退回
    4. 重判一致：有 result.jsonl 就拿判分器重判，at1/at3/absent 必须一模一样
"""

import argparse
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SRC = REPO / "bench" / "_发布"
README = SRC / "README.md"

FP_104 = "1a1074834a8b87e2"
FP_96 = "6d0223bcbb976c93"
FP_90 = "4a99dcde35991b42"
FP_82 = "1e396f9ed8b4aa7c"
BENCH_TAG = "0.30"

MARK_S = "<!-- 榜单:开始 -->"
MARK_E = "<!-- 榜单:结束 -->"
NOTE = ("第一名／前三条／前五条的分母都是 90 道真题（0.45 起）；82 / 96 是摘掉新补的 8 道后的老口径，"
        "交数时写清自己跑的是哪一档，别把 90 和 82 并排当一张榜看；"
        "「假题给了条目」只有 104 行才有数。标着「离线基线」的三行是包内自带的参照尺"
        "（关键词／纯向量／两路融合，不调模型、不联网），用来看分数的下限，不是别人的提交。")


def load_scorer():
    """把包里的判分器当模块装进来，核分不另写一套规则。"""
    spec = importlib.util.spec_from_file_location("grader", SRC / "判分.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def pct(a, b):
    return 0.0 if not b else 100.0 * a / b


def at5_of(d, real_ids):
    """@5 从逐题排名现算。

    ranks 里连 14 道假题一起排了名（假题多数也能排到第 1），
    分母只能取真题 id，否则会把假题算成「答对了」。
    """
    ranks = d.get("ranks") or {}
    if not ranks or not real_ids:
        return None, 0
    hit = sum(1 for i in real_ids if ranks.get(i, 99) <= 5)
    return hit, len(real_ids)


def verdict(path, g):
    """核一份。返回 (ok, 口径, 原因列表, 警告列表)。"""
    bad, warn = [], []
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        return False, None, ["读不了这份 JSON：%s" % e], []

    for k in ("bench", "fingerprint", "qset", "at1", "at3", "n", "bands", "ranks"):
        if k not in d:
            bad.append("缺字段 %s" % k)
    if bad:
        return False, None, bad, warn

    if BENCH_TAG not in str(d["bench"]):
        bad.append("版本是 %s，只收 %s 这一批" % (d["bench"], BENCH_TAG))

    fp = d["fingerprint"]
    if fp not in (FP_104, FP_90, FP_96, FP_82):
        bad.append("题库指纹 %s 对不上（要 90 的 %s、104 的 %s；老口径 96 / 82 也认）" % (fp, FP_90, FP_104))

    absent_total = d.get("absent_total") or 0
    if d["qset"] != 82:
        bad.append("qset 是 %s，只收 82（96 那道口径也是 82 道真题 + 14 假题）" % d["qset"])
    band_name = "96 道（真题 82 + 假题 14）" if absent_total == 14 else "82 道（只真题）"
    if absent_total not in (0, 14):
        bad.append("absent_total 是 %s，既不是 0 也不是 14，口径不明" % absent_total)

    # 62 / 12 这两套在提交里根本不该出现：指纹和题量都拦得住，这里再明说一次
    if d["n"] not in (82, 62, 12):
        warn.append("n 是 %s，看着不像 82 道口径" % d["n"])

    if not d.get("policy"):
        warn.append("没写策略口径（默认策略／调过策略），表里会显示「未写」")
    if not d.get("backend"):
        warn.append("没写 backend 代号，表里会用文件名顶上")

    # 退化嵌入的成绩一律不收：这一步在提交端最容易翻车，且分数会掉到 40% 上下
    env = d.get("env") or {}
    q = str(env.get("embed_quality") or "").lower()
    if "degraded" in q:
        bad.append("嵌入是退化档（%s），这份分数不成立" % env.get("embed_quality"))
    elif not q:
        warn.append("结果里没有 embed_quality，核不了是真向量还是退化哈希")

    # 有 result.jsonl 就重判，核「你说的」和「判出来的」是不是一回事
    rj = path.with_name("result.jsonl")
    if rj.is_file():
        qs, ng = g.load_bank()
        ans = g.load_answers(rj)
        r = g.grade(qs, ng, ans, 96 if absent_total == 14 else 82)
        for key, mine in (("at1", r["at1"]), ("at3", r["at3"]),
                          ("absent_answered", r["absent_answered"]),
                          ("absent_total", r["absent_total"])):
            if round(float(d.get(key) or 0), 1) != round(float(mine or 0), 1):
                bad.append("重判不一致：%s 报 %s，重判 %s" % (key, d.get(key), mine))
    else:
        warn.append("没找到同目录的 result.jsonl，这一份只能核字段，核不了逐题")

    return (not bad), band_name, bad, warn


def rows_of(dirpath, g):
    qs, _ = g.load_bank()
    real_ids = {q["id"] for q in qs}
    out, rejected = [], 0
    # 支持两种摆法：一堆 json 平铺，或者每家一个子目录（子目录里放自己的 result.jsonl）
    cands = sorted(Path(dirpath).glob("*.json")) + sorted(Path(dirpath).glob("*/*.json"))
    for p in cands:
        if p.name.startswith("result"):
            continue
        ok, band, bad, warn = verdict(p, g)
        name = Path(str(p)).stem
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            d = {}
        label = d.get("backend") or name
        if not ok:
            rejected += 1
            print("\n[X] %s —— 退回" % name)
            for b in bad:
                print("    · " + b)
            for w in warn:
                print("    ! " + w)
            continue
        a5, n5 = at5_of(d, real_ids)

        # 语料与顺序指纹不必手填：语料是包内固定的，顺序指纹 run_bench 已写进 result.jsonl 的 env 里
        filled = []
        if not d.get("corpus_fingerprint"):
            d["corpus_fingerprint"] = g.corpus_fingerprint()
            filled.append("语料指纹用包内算的 %s" % d["corpus_fingerprint"])
        if not d.get("order_fingerprint"):
            rj = p.with_name("result.jsonl")
            env = (g.peek_meta(rj).get("env") or {}) if rj.is_file() else {}
            if env.get("corpus_fp"):
                d["order_fingerprint"] = env["corpus_fp"]
                filled.append("顺序指纹取 result.jsonl 的 env（%s）" % env["corpus_fp"])
            else:
                filled.append("顺序指纹没处取，这一项空缺")

        out.append({
            "库": label, "口径": band, "策略": d.get("policy") or "未写",
            "at1": d["at1"], "at3": d["at3"],
            "at5": None if a5 is None else round(pct(a5, n5), 1),
            "absent": "%s / %s" % (d.get("absent_answered", 0), d.get("absent_total") or 0),
            "日期": (d.get("submit_time") or "")[:10], "file": p.name,
            "bands": d.get("bands") or {},
        })
        print("\n[OK] %s —— 上表" % name)
        for f in filled:
            print("    + " + f)
        for w in warn:
            print("    ! " + w)
    # 同一家、同口径、同策略交多次，只留最新一份
    newest = {}
    for r in out:
        k = (r["库"], r["口径"], r["策略"])
        if k not in newest or r["日期"] >= newest[k]["日期"]:
            newest[k] = r
    return list(newest.values()), rejected


def table(rows):
    head = ("| 库 | 口径 | 策略 | 第一名 @1 | 前三条 @3 | 前五条 @5 | 假题给了条目 | 交的日期 |\n"
            "|---|---|---|---|---|---|---|---|\n")
    body = ""
    for r in sorted(rows, key=lambda x: (-x["at1"], x["库"])):
        body += "| %s | %s | %s | %.1f%% | %.1f%% | %s | %s | %s |\n" % (
            r["库"], r["口径"], r["策略"], r["at1"], r["at3"],
            "-" if r["at5"] is None else "%.1f%%" % r["at5"], r["absent"], r["日期"])
    return head + body


def bands_table(rows, order):
    """十二档并排。分档才是「能比」的地方：总分接近的两家，短板常常完全不同。"""
    libs = [r["库"] for r in rows]
    head = "| 档 | " + " | ".join(libs) + " |\n|---|" + "|".join(["---"] * len(libs)) + "|\n"
    body = ""
    for b in order:
        cells = []
        for r in rows:
            v = (r["bands"] or {}).get(b)
            cells.append("%d/%d" % (v[0], v[1]) if v else "-")
        body += "| %s | %s |\n" % (b, " | ".join(cells))
    weak = ""
    for r in rows:
        can = [(b, v[0], v[1]) for b, v in (r["bands"] or {}).items() if v and v[1]]
        if not can:
            continue
        can.sort(key=lambda x: (x[1] / x[2], x[0]))
        weak += "- **%s** 最弱三档：%s\n" % (
            r["库"], "、".join("%s %d/%d" % (b, h, n) for b, h, n in can[:3]))
    return head + body, weak


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["验", "表"])
    ap.add_argument("dir")
    ap.add_argument("--写", action="store_true", dest="write")
    a = ap.parse_args()

    g = load_scorer()
    rows, rejected = rows_of(a.dir, g)
    tbl = table(rows)
    print("\n" + tbl)
    print("上了 %d 行（同家同口径只留最新），退回 %d 份。" % (len(rows), rejected))

    if a.cmd == "表" and rows:
        order = list(g.BAND_ORDER)
        for r in rows:
            for b in (r["bands"] or {}):
                if b not in order:
                    order.append(b)          # 0.30 新增的 count / expire 不在老顺序表里
        bt, weak = bands_table(rows, order)
        print("\n十二档（分子=第一名命中，分母=该档题数）：\n")
        print(bt)
        if weak:
            print(weak)

    if rejected:
        sys.exit(1)

    if a.cmd == "表" and a.write:
        txt = README.read_text(encoding="utf-8")
        if MARK_S not in txt or MARK_E not in txt:
            print("README 里没有 %s / %s 标记，先加标记再写。" % (MARK_S, MARK_E))
            sys.exit(2)
        pre, rest = txt.split(MARK_S, 1)
        _, post = rest.split(MARK_E, 1)
        block = "%s\n\n%s\n\n共 %d 行（自家与外部一起算，同家同口径只留最新）。%s\n\n%s" % (
            MARK_S, tbl.rstrip("\n"), len(rows), NOTE, MARK_E)
        new = pre + block + post
        README.write_text(new, encoding="utf-8")
        print("已写进 %s" % README)


if __name__ == "__main__":
    main()
