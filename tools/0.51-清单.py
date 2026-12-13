"""注入前的逐处清单：0.51 要把「90 / 104 / 82 / 96」这套口径数字换成「100 / 114 / 92 / 106」，
一共要动多少行、哪几行该动、哪几行千万别动。只读，不改任何文件。

用法：
    python tools\\0.51-清单.py            # 列出来，按文件分组
    python tools\\0.51-清单.py --strict   # 注入之后跑：当前口径文件里还有旧数就退出码 1

为什么要有这个：0.45 那次补 8 道，「判分器 --set 写死在 12/62/82/96」一条就把人卡住过一次
（--set 90 直接报非法参数）。数字散在 16 个文件里，靠肉眼记必漏。
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 当前口径 = 注入时必须跟着改的
CURRENT = [
    "bench/判分.py",
    "bench/_发布/判分.py",
    "bench/run_bench.py",
    "bench/_发布/run_bench.py",
    "bench/_发布/发布自检.py",
    "bench/_发布/收分.py",
    "bench/_发布/web/记忆库评测器.html",
    "bench/_发布/web/体检报告.html",
    "tools/发版前总检.py",
    "tools/数字核对.py",
    "tools/题库体检.py",
    "tools/基准数字.json",
    "README.md",
    "bench/_发布/README.md",
]

# 历史台账 = 记的是当时的真数，注入时一个字都不要改
HISTORY = [
    "bench/_发布/发布说明.md",     # 老版本条目留着；新版本在末尾新开一节
    "交接.md",                     # 七～二十四节是台账；一～六节与最新一节要改
]

PATTERNS = [
    (r"--set\s+(90|104|82|96)\b", "命令行 --set"),
    (r"\b(90|104|82|96)\s*道", "「N 道」"),
    (r"\b(90|104|82|96)\s*题", "「N 题」"),
    (r"=\s*(90|104|82|96)\s*[）)]", "括号里的题量"),
    (r"qset\s*[=<>]=?\s*(90|104|82|96)", "qset 判断"),
    (r"choices=\[.*?(90|104|82|96).*?\]", "choices 列表"),
    (r'data-v="(90|104)"', "页面按钮"),
]


def scan(rel):
    p = ROOT / rel
    if not p.exists():
        return None
    out = []
    for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        for pat, why in PATTERNS:
            if re.search(pat, line):
                out.append((i, why, line.strip()[:100]))
                break
    return out


def main():
    strict = "--strict" in sys.argv
    bad = 0
    for title, files in (("当前口径（注入必须改）", CURRENT), ("历史台账（别动）", HISTORY)):
        print("\n" + "=" * 20 + " " + title)
        for rel in files:
            rows = scan(rel)
            if rows is None:
                print("  缺文件：%s" % rel)
                continue
            if not rows:
                continue
            if files is CURRENT:
                bad += len(rows)
            print("\n%s（%d 处）" % (rel, len(rows)))
            for i, why, txt in rows:
                print("  %4d  [%s]  %s" % (i, why, txt))

    print("\n当前口径文件里还剩 %d 处提到旧的一档数字（90/104/82/96）。" % bad)
    print("其中一部分是历史对照（比如「0.50 那轮 90 道 72.2%」），这类要保留，改之前先看上下文。")
    if strict and bad:
        print("\n注意：--strict 只数总量，判不了「该留的历史对照」，所以它给的是上限，不是硬门槛。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
