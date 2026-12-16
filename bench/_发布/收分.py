# -*- coding: utf-8 -*-
"""收分：把别人交上来的一份成绩核完，再排成一张能比的表。

用法：
    python tools/收分.py 验 提交目录/            # 逐份核，打印「上表 / 退回 + 原因」
    python tools/收分.py 表 提交目录/            # 打印 markdown 表
    python tools/收分.py 表 提交目录/ --写        # 直接写进 README 里的标记块

提交目录里一份成绩要包含：
    我的成绩.json      # 判分.py --out 生成，不许手改
    result.jsonl       # 必需；没有就只剩字段可核，退回

核这些（和 提交成绩.md 第四节一一对应）：
    0. 判分器自检九项全过（证明判分器没被改）
    1. 版本对：bench 是 0.50 这一批
    2. 指纹对：成绩单写的、判分器现算的，都必须是当前两个之一（90 的 4a99… / 104 的 1a10…）
    3. 口径清：qset=100；absent_total=14 → 114 表，=0 → 100 表；62 / 12 / 92 / 106 一律退回
    4. 环境清：嵌入不是退化档；写入顺序指纹是 638611d6
    5. 重判一致：拿 result.jsonl 重判，at1 / at3 / hit / absent / 十档 / 逐题排名一模一样
    6. 抽 5 道：逐题排名与重判对得上，且第一名那条确实是标准答案里的一条
"""

import argparse
import contextlib
import importlib.util
import io as _io
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent


def _find_src():
    # 两种放法都对：仓里在 tools/（旁边没有判分器），包里和判分器同级
    for c in (HERE, REPO / "bench" / "_发布"):
        if (c / "判分.py").exists():
            return c
    return REPO / "bench" / "_发布"


SRC = _find_src()
README = SRC / "README.md"

FP_114 = "e6df1d3377f65240"
FP_100 = "0320ce1e5755fe4f"
ORDER_FP = "638611d6"
BENCH_TAG = "0.54"

MARK_S = "<!-- 榜单:开始 -->"
MARK_E = "<!-- 榜单:结束 -->"
NOTE = ("第一名／前三条／前五条的分母都是 100 道真题（0.54 起）；92 / 106 / 62 / 12 是老口径，"
        "只在命令行复测，不上表；「假题给了条目」只有 114 行才有数。标着「离线基线」的三行是包内自带的参照尺"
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

    # 0) 判分器自检：先证明尺子没被改，再谈分数
    try:
        buf = _io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = g.selftest()
    except Exception as e:
        return False, None, ["判分器自检跑不起来：%s" % e], []
    if rc != 0:
        print("判分器自检没全过：\n" + buf.getvalue())
    if rc != 0:
        return False, None, ["判分器自检没全过，这份分先不核"], []

    try:
        d = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as e:
        return False, None, ["读不了这份 JSON：%s" % e], []

    for k in ("bench", "fingerprint", "qset", "at1", "at3", "hit", "n", "bands", "ranks", "rows"):
        if k not in d:
            bad.append("缺字段 %s" % k)
    if bad:
        return False, None, bad, warn

    if BENCH_TAG not in str(d["bench"]):
        bad.append("版本是 %s，只收 %s 这一批" % (d["bench"], BENCH_TAG))

    qs, ng = g.load_bank()
    fp = d["fingerprint"]
    fp_now = g.fingerprint(qs, ng if fp == FP_114 else [])
    if fp not in (FP_100, FP_114):
        bad.append("指纹 %s 不是现役两个之一（100 的 %s、114 的 %s），八成是旧口径" % (fp, FP_100, FP_114))
    elif fp != fp_now:
        bad.append("指纹 %s 与判分器现算的 %s 对不上——要么题被改过，要么成绩单被手改" % (fp, fp_now))

    absent_total = d.get("absent_total") or 0
    if d["qset"] != 100:
        bad.append("qset 是 %s，只收 100（114 口径也是 100 道真题）" % d["qset"])
    if absent_total not in (0, 14):
        bad.append("absent_total 是 %s，既不是 0 也不是 14，口径不明" % absent_total)
    band_name = "114 道（真题 100 + 假题 14）" if absent_total == 14 else "100 道（只真题）"
    if d["n"] != 100:
        bad.append("n 是 %s，100 道口径必须是 100" % d["n"])

    env = d.get("env") or {}
    q = str(env.get("embed_quality") or "").lower()
    if "degraded" in q:
        bad.append("嵌入是退化档（%s），这份分数不成立" % env.get("embed_quality"))
    elif not q:
        warn.append("结果里没有 embed_quality，核不了是真向量还是退化哈希")
    if env.get("corpus_fp") and env.get("corpus_fp") != ORDER_FP:
        bad.append("写入顺序指纹是 %s，不是本批的 %s" % (env.get("corpus_fp"), ORDER_FP))
    elif not env.get("corpus_fp"):
        warn.append("没带写入顺序指纹（env.corpus_fp），查不了顺序对分数的影响")

    if not d.get("policy"):
        warn.append("没写策略口径（默认策略／调过策略），表里会显示「未写」")
    if not d.get("backend"):
        warn.append("没写 backend 代号，表里会用文件名顶上")

    # 5) 重判：拿 result.jsonl 逐题再算一遍
    rj = path.with_name("result.jsonl")
    if not rj.is_file():
        bad.append("没有 result.jsonl —— 字段核得再对，也没有逐题证据，退回")
        return (not bad), band_name, bad, warn

    try:
        ans = g.load_answers(rj)
    except Exception as e:
        bad.append("result.jsonl 读不了：%s" % e)
        return (not bad), band_name, bad, warn

    r = g.grade(qs, ng, ans, 114 if absent_total == 14 else 100)
    for key in ("at1", "at3", "hit", "n", "absent_answered", "absent_total"):
        if round(float(d.get(key) or 0), 1) != round(float(r.get(key) or 0), 1):
            bad.append("重判不一致：%s 报 %s，重判 %s" % (key, d.get(key), r.get(key)))
    if d.get("bands") != r.get("bands"):
        bad.append("十三档成绩与重判不一致（可能只报了总分，或分档被手改）")
    if d.get("ranks") != r.get("ranks"):
        bad.append("逐题排名与重判不一致（ranks 对不上）")
    # 成绩单带了 nDCG@5 就顺手核一遍；老成绩单没这个字段不算错
    if d.get("ndcg5") is not None and r.get("ndcg5") is not None:
        if abs(float(d["ndcg5"]) - float(r["ndcg5"])) > 0.002:
            bad.append("重判不一致：ndcg5 报 %s，重判 %s" % (d["ndcg5"], r["ndcg5"]))

    # 6) 抽 5 道：排名对得上，且第一名确实是标准答案里的一条
    rows_sub = d.get("rows") or []
    rows_now = r.get("rows") or []
    by_id = {x.get("id"): x for x in rows_now if isinstance(x, dict)}
    real_rows = [x for x in rows_sub if isinstance(x, dict) and x.get("id") in by_id]
    random.seed(0)
    picks = random.sample(real_rows, min(5, len(real_rows)))
    for x in picks:
        i = x.get("id")
        mine = by_id.get(i, {})
        if x.get("rank") != mine.get("rank"):
            bad.append("抽题 %s：报第 %s 名，重判第 %s 名" % (i, x.get("rank"), mine.get("rank")))
            continue
        if x.get("rank") == 1:
            gold = mine.get("gold") or []
            top = mine.get("top") or []
            if gold and (not top or top[0] not in gold):
                bad.append("抽题 %s：排第 1 的那条不在标准答案里" % i)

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
            d = json.loads(p.read_text(encoding="utf-8-sig"))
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
            "at1": d["at1"], "at3": d["at3"], "ndcg5": d.get("ndcg5"),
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
    newest = {}
    for r in out:
        k = (r["库"], r["口径"], r["策略"])
        if k not in newest or r["日期"] >= newest[k]["日期"]:
            newest[k] = r
    return list(newest.values()), rejected


def table(rows):
    head = ("| 库 | 口径 | 策略 | 第一名 @1 | 前三条 @3 | 前五条 @5 | 前五条排序 nDCG@5 | 假题给了条目 | 交的日期 |\n"
            "|---|---|---|---|---|---|---|---|---|\n")
    body = ""
    for r in sorted(rows, key=lambda x: (-x["at1"], x["库"])):
        body += "| %s | %s | %s | %.1f%% | %.1f%% | %s | %s | %s | %s |\n" % (
            r["库"], r["口径"], r["策略"], r["at1"], r["at3"],
            "-" if r["at5"] is None else "%.1f%%" % r["at5"],
            "-" if r.get("ndcg5") is None else "%.3f" % float(r["ndcg5"]),
            r["absent"], r["日期"])
    return head + body


def bands_table(rows, order):
    """十三档并排。分档才是「能比」的地方：总分接近的两家，短板常常完全不同。"""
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
                    order.append(b)
        bt, weak = bands_table(rows, order)
        print("\n十三档（分子=第一名命中，分母=该档题数）：\n")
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
