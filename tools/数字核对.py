# -*- coding: utf-8 -*-
"""数字核对：文档里写的数字，和实测结果是不是一回事。

为什么要它：这套题已经出过两次「文档里的数和实测不一致」——
一次是 README 里假题中位还写着 0.25 的 0.36／0.41（实测 0.474／0.602），
一次是包体积常量停在 247,930（改完页面变 247,928）。
两个都是靠人眼发现的，说明该有个机械检查。

查两类：

  1. 指纹：文档、网页里出现的 16 位十六进制串，必须在「现役五个 + 历史三个」里面。
     出现别的串，多半是旧版本的指纹漏在了正文里，读者会拿它去对分。
  2. 成绩：README 顶部那张成绩表里的 @1 / @3 / @5 / 中位延迟，必须和
     `bench\\results\\v30_k5_fresh_82.json`（0.30 干净库那次）对得上。

用法：
    python tools/数字核对.py
    python tools/数字核对.py --results 别的结果文件.json
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "bench" / "_发布"
RESULTS = ROOT / "bench" / "results" / "v30_k5_fresh_82.json"

# 现役五个 + 历史三个（历史指纹允许出现，但只能用来讲「别拿它比」）
ALLOWED_FP = {
    "6d0223bcbb976c93": "现役 96 题",
    "1e396f9ed8b4aa7c": "现役 82 题",
    "3013026d453ff212": "现役 62 内部复测集",
    "1480203349817748": "现役语料 118 条",
    "638611d6": "现役写入顺序",
    "06577d22d916335a": "历史：0.25／0.26 的 92 题",
    "9283479580288d26": "历史：0.25 的 78 题",
    "188e519c1c2f2a31": "历史：0.25／0.26 的 62 内部集",
    "a51331be105089a6": "历史：0.24 的 92 题",
    "80a16ddce7aa4b3a": "历史：0.23 的 74 题（作废）",
}

FP_RE = re.compile(r"\b[0-9a-f]{16}\b")
DOCS = sorted([p for p in SRC.glob("*.md")] + [p for p in (SRC / "web").glob("*.html")])

ok, bad = [], []


def read(p):
    return p.read_text(encoding="utf-8", errors="replace")


def check_fp():
    unknown = []
    for p in DOCS:
        for m in FP_RE.finditer(read(p)):
            v = m.group(0)
            if v not in ALLOWED_FP:
                unknown.append((p.name, v))
    if unknown:
        for name, v in unknown:
            bad.append("%s 里有个不在册的指纹 %s" % (name, v))
        print("  [差] 指纹：%d 处不在册" % len(unknown))
    else:
        print("  [OK]   指纹：%d 份文档里的十六进制串全在册" % len(DOCS))
        ok.append("指纹")


def check_text_hygiene():
    """三类靠人眼记不住、必须机械抓的错（2026-12-13 加，审核报告 P0-1/P0-6 的教训）。

    1. 控制字符：PowerShell 写中文时会把 \\u001b / \\u000b 塞进来，肉眼看不见；
    2. LICENSE 里的版本行：0.26 出包时漏过一次，0.30 扩题后又漏一次；
    3. 包版本：README 首行 / 发布说明 / LICENSE 三处必须和 zip 名字里的版本对上。
    """
    # 1. 控制字符
    ctl = []
    for p in sorted(list(SRC.glob("*.md")) + list((SRC / "web").glob("*.html"))
                    + [SRC / "LICENSE", SRC / "判分.py", SRC / "run_bench.py", SRC / "发布自检.py"]):
        if not p.exists():
            continue
        for i, ch in enumerate(read(p)):
            if ord(ch) < 32 and ch not in "\n\r\t":
                ctl.append((p.name, i, repr(ch)))
    if ctl:
        for name, i, c in ctl[:5]:
            bad.append("%s 第 %d 个字符是控制字符 %s" % (name, i, c))
        print("  [差] 控制字符：%d 处（%s）" % (len(ctl), ctl[0][0]))
    else:
        print("  [OK]   控制字符：文本里没有不可见的控制字符")
        ok.append("控制字符")

    # 2 & 3. 版本行
    pkg = None
    zips = sorted(SRC.parent.parent.joinpath("发布").glob("*.zip"))
    if zips:
        m = re.search(r"(\d+\.\d+)\.zip$", zips[-1].name)
        pkg = m.group(1) if m else None
    lic = read(SRC / "LICENSE")
    bad_ver = re.findall(r"评测题(?:库)?\s*0\.\d\d", lic)
    if "题库版本 0.30" not in lic:
        bad.append("LICENSE 里没有「题库版本 0.30」这一行（它必须写清题库版本）")
    if any(not v.startswith("评测题") or "0.30" not in v for v in bad_ver):
        bad.append("LICENSE 版本行里有对不上的版本：%s" % bad_ver)
    if pkg:
        heads = {"README.md": read(SRC / "README.md").splitlines()[0],
                 "发布说明.md": read(SRC / "发布说明.md")}
        for name, txt in heads.items():
            body = txt if isinstance(txt, str) else "\n".join(txt[:6])
            if pkg not in body:
                bad.append("%s 里没写包版本 %s" % (name, pkg))
        if pkg not in lic:
            bad.append("LICENSE 里没写包版本 %s" % pkg)
    if not [b for b in bad if ("LICENSE" in b or "包版本" in b)]:
        print("  [OK]   版本行：LICENSE 写题库 0.30%s" % ("，包 %s 三处一致" % pkg if pkg else ""))
        ok.append("版本行")


def grab(text, label):
    """从「| 第一名命中（@1） | **74.4%**（61 / 82） |」这类行里取百分数。"""
    m = re.search(re.escape(label) + r".*?(\d+\.\d+)%", text)
    return float(m.group(1)) if m else None


def grab_ms(text, label):
    """取毫秒数。中位延迟不是百分数，得单独抓，别让正则跑到下一行的百分比上去。"""
    m = re.search(re.escape(label) + r"\s*\|\s*\**(\d+\.\d+)\s*毫秒", text)
    return float(m.group(1)) if m else None


def check_scores(path):
    """优先拿原始结果文件的 summary.http；文件不在（换台机器、没跑过）就用仓库里的基准数字。
    基准数字是那一次跑完固化下来的，`tools\\基准数字.json` 里写明了条件和出处。"""
    if path.is_file():
        s = json.loads(path.read_text(encoding="utf-8"))
        try:
            h = s["summary"]["http"]
            real = {
                "@1": round(h["rate@1"] * 100, 1),
                "@3": round(h["rate@3"] * 100, 1),
                "@5": round(h["rate@5"] * 100, 1),
            }
            p50 = None
            for k in ("p50_ms", "p50", "median_ms"):
                if k in h:
                    p50 = round(float(h[k]), 1)
                    break
            src = "原始结果 %s" % path.name
        except Exception:
            print("  [跳过] 成绩：%s 里没有 summary.http" % path.name)
            return
    else:
        base_p = ROOT / "tools" / "基准数字.json"
        if not base_p.is_file():
            print("  [跳过] 成绩：既没有结果文件，也没有 tools\\基准数字.json")
            return
        b = json.loads(base_p.read_text(encoding="utf-8"))
        real = {"@1": float(b["at1"]), "@3": float(b["at3"]), "@5": float(b["at5"])}
        p50 = float(b.get("p50_ms")) if b.get("p50_ms") is not None else None
        src = "仓库基准数字（%s，%s）" % (b.get("bench"), b.get("date"))
    txt = read(SRC / "README.md")
    said = {"@1": grab(txt, "第一名命中（@1）"), "@3": grab(txt, "前三条（@3）"),
            "@5": grab(txt, "前五条（@5）")}
    drift = []
    for k, v in said.items():
        if v is None:
            drift.append("%s 在 README 里没找到" % k)
        elif abs(v - real[k]) > 0.05:
            drift.append("%s 写 %s%%，实测 %.1f%%" % (k, v, real[k]))
    if p50 is not None:
        said_p50 = grab_ms(txt, "单题检索中位数")
        # 中位延迟每次跑都有 ±0.6 毫秒的抖动，一次的值不能要求分毫不差；给 1.5 毫秒的容忍
        if said_p50 is None:
            drift.append("README 里没找到中位延迟那一格")
        elif abs(said_p50 - p50) > 1.5:
            drift.append("中位延迟写 %.1f 毫秒，这次实测 %.1f，差超过 1.5 毫秒" % (said_p50, p50))
    if drift:
        for d in drift:
            bad.append("README 成绩块漂移：" + d)
        print("  [差] 成绩：%d 处对不上" % len(drift))
    else:
        print("  [OK]   成绩：@1 %.1f%% / @3 %.1f%% / @5 %.1f%%%s 与%s一致"
              % (real["@1"], real["@3"], real["@5"],
                 ("，中位 %.1f 毫秒" % p50) if p50 is not None else "", src))
        ok.append("成绩")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default=str(RESULTS))
    a = ap.parse_args()
    print("\n一、指纹")
    check_fp()
    print("\n二、成绩")
    check_scores(Path(a.results))
    print("\n三、文本卫生（控制字符 / LICENSE 版本行 / 包版本）")
    check_text_hygiene()
    print("\n结果：%d 类通过，%d 处要处理" % (len(ok), len(bad)))
    if bad:
        print("要处理的：")
        for b in bad:
            print("  · " + b)
        return 2
    print("")
    return 0


if __name__ == "__main__":
    sys.exit(main())
