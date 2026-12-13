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
# 默认拿仓库里的 tools/基准数字.json 当标准：bench/results/ 是本地草稿、不进仓库，
# 换台机器就没有那份文件，拿它当默认基准会「本机过、别人红」。要核某个具体结果文件用 --results。
RESULTS = None

# 现役五个 + 历史三个（历史指纹允许出现，但只能用来讲「别拿它比」）
ALLOWED_FP = {
    "8c08203e993abf29": "现役题面（100 真 + 14 假，不含档位；0.51 起）",
    "08848daf322c07a6": "现役 100 题（0.51 起）",
    "f432fa08196fdd3e": "现役 114 题（100 真 + 14 假，0.51 起）",
    "819071c92cf38232": "现役 92 老口径（100 摘掉 0.45 那 8 道，0.51 起）",
    "cb5df8a890534926": "现役 106 老口径（92 + 14 假，0.51 起）",
    "458459dff9cf0e50": "现役 62 内部复测集（0.51 起；C02 换档进了指纹）",
    "cdd083fe191bca7f": "历史：0.46–0.50 的题面指纹",
    "f408025d51db95a3": "历史：0.50 的 90 题",
    "9fd8c72cb542dd2b": "历史：0.50 的 104 题",
    "c3ab0eb736e9d709": "历史：0.50 的 82 老口径",
    "fa32bb1c8a2cd3a3": "历史：0.50 的 96 老口径",
    "89fe45917be28247": "历史：0.50 的 62 内部复测集",
    "4a99dcde35991b42": "历史：0.45–0.48 的 90 题",
    "1a1074834a8b87e2": "历史：0.45–0.48 的 104 题（90 真 + 14 假）",
    "6d0223bcbb976c93": "历史：0.30–0.48 的 96 题（0.50 起换指纹）",
    "1e396f9ed8b4aa7c": "历史：0.30–0.48 的 82 题（90 里摘掉 0.45 补的 8 道）",
    "3013026d453ff212": "历史：0.45–0.48 的 62 内部复测集",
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
       2026-12-13 复核时发现 `tools\0.30-开工记录.md` 里 7 处 `\\b` `\\v` `\\f` 被吃成
       退格／竖表／转义符（"bench" 开头那个 b 变成退格符），肉眼完全看不出来，
       所以把 `交接.md` 和 `tools\\*.md` 也一起扫。
    2. LICENSE 里的版本行：0.26 出包时漏过一次，0.30 扩题后又漏一次；
    3. 包版本：README 首行 / 发布说明 / LICENSE 三处必须和 zip 名字里的版本对上。
    """
    # 1. 控制字符
    ctl = []
    docs = (sorted(list(SRC.glob("*.md")) + list((SRC / "web").glob("*.html")))
            + sorted((ROOT / "tools").glob("*.md"))
            + [ROOT / "交接.md"]
            + [SRC / "LICENSE", SRC / "判分.py", SRC / "run_bench.py", SRC / "发布自检.py"])
    for p in docs:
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
    lic = read(SRC / "LICENSE-CONTENT")   # 0.48 起题库版本写在 LICENSE-CONTENT（代码那份是 MIT，不写题库版本）
    bad_ver = re.findall(r"评测题(?:库)?\s*0\.\d\d", lic)
    qver = re.search(r"题库版本\s*(0\.\d\d)", lic)
    if not qver:
        bad.append("LICENSE 里没有「题库版本 0.xx」这一行（它必须写清题库版本）")
    if any(not v.startswith("评测题") or (qver and qver.group(1) not in v) for v in bad_ver):
        bad.append("LICENSE 版本行里有对不上的版本：%s" % bad_ver)
    if pkg:
        heads = {"README.md": read(SRC / "README.md").splitlines()[0],
                 "发布说明.md": read(SRC / "发布说明.md")}
        for name, txt in heads.items():
            body = txt if isinstance(txt, str) else "\n".join(txt[:6])
            if pkg not in body:
                bad.append("%s 里没写包版本 %s" % (name, pkg))
        if pkg not in lic:
            bad.append("LICENSE-CONTENT 里没写包版本 %s" % pkg)
    if not [b for b in bad if ("LICENSE" in b or "包版本" in b)]:
        print("  [OK]   版本行：LICENSE-CONTENT 写题库 %s%s" % (qver.group(1) if qver else "?", "，包 %s 三处一致" % pkg if pkg else ""))
        ok.append("版本行")


STALE_RE = re.compile(r"(78\s*道|78\s*题|92\s*道|92\s*题|64\.6%|64\.1%|55\.1%)")
OLD_HINT = ("旧", "历史", "那时", "早先", "当年", "老尺", "另一版", "原写", "改成", "0.25", "0.23", "复测修正", "老口径")


def check_stale_phrases():
    """旧口径残留：允许提旧数，但必须同句带「旧／历史／原写」这类交代。

    审核报告里最难靠人眼找的就是这一类——比如横评页页脚还写「题库 0.26｜78 题」，
    读者不会知道那是两版前的数；而 CHANGELOG 里写「0.25 时 78 道」是历史记录，必须留。
    所以规则不是删干净，而是：**说旧数，就得当场说明它是旧的**。
    """
    stale = []
    targets = [SRC / "README.md", SRC / "README.en.md", SRC / "发布说明.md",
               SRC / "AGENT.md", SRC / "LICENSE", SRC / "提交成绩.md"]
    targets += sorted((SRC / "web").glob("*.html"))
    for p in targets:
        if not p.exists():
            continue
        lines = read(p).splitlines()
        for no, line in enumerate(lines, 1):
            for m in STALE_RE.finditer(line):
                # 允许「上一两行刚交代过」这种写法（小标题里写「0.25 那批 78 道旧数」，下面逐条列数）
                ctx = "\n".join(lines[max(0, no - 10):no])  # 含本行 + 往前 9 行（表格里的小标题在上方）
                if any(h in ctx for h in OLD_HINT):
                    continue
                stale.append("%s 第 %d 行提到旧口径 %s 却没交代它是旧的：%s" % (p.name, no, m.group(0), line.strip()[:60]))
    if stale:
        for s in stale[:4]:
            bad.append(s)
        print("  [差] 旧口径残留：%d 处没交代" % len(stale))
    else:
        print("  [OK]   旧口径：提到旧数的地方都当场交代了是旧的")
        ok.append("旧口径")


def grab(text, label):
    """从「| 第一名命中（@1） | **73.8%**（中位；……） |」这类行里取百分数。"""
    m = re.search(re.escape(label) + r".*?(\d+\.\d+)%", text)
    return float(m.group(1)) if m else None


def grab_ms(text, label):
    """取毫秒数。中位延迟不是百分数，得单独抓，别让正则跑到下一行的百分比上去。"""
    m = re.search(re.escape(label) + r"\s*\|\s*\**(\d+\.\d+)\s*毫秒", text)
    return float(m.group(1)) if m else None


def check_scores(path):
    """优先拿原始结果文件的 summary.http；文件不在（换台机器、没跑过）就用仓库里的基准数字。
    基准数字是那一次跑完固化下来的，`tools\\基准数字.json` 里写明了条件和出处。
    0.43 起对外口径是「六次中位」：基准数字里 `basis=median6` 时直接用它比，
    不再拿单次原始结果（那是最优那一次，会跟中位对不上）。"""
    base_p = ROOT / "tools" / "基准数字.json"
    base = {}
    if base_p.is_file():
        base = json.loads(base_p.read_text(encoding="utf-8"))
    if base.get("basis") == "median6":
        real = {"@1": float(base["at1"]), "@3": float(base["at3"]), "@5": float(base["at5"])}
        p50 = float(base.get("p50_ms")) if base.get("p50_ms") is not None else None
        src = "六次中位（基准数字.json）"
    elif path.is_file():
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
    print("")
    print("四、旧口径残留")
    check_stale_phrases()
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

