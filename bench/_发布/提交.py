# -*- coding: utf-8 -*-
"""交成绩：把提交目录核一遍，打成附件，再把 issue 正文印出来。

用法（在包根目录）：
    python 提交.py 打包 提交目录\ --库名 我的库

步骤：
    1. 先调 收分.py 验 —— 版本、指纹、题数、退化嵌入、重判、抽 5 道，一样不过就停；
    2. 过了就打 zip：我的成绩.json + result.jsonl；
    3. 最后印出开 issue 用的标题和正文，复制粘贴即可。
"""

import argparse
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def find(name):
    for c in (HERE, HERE.parent / "tools", HERE.parent / "bench" / "_发布"):
        if (c / name).exists():
            return c / name
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["打包"])
    ap.add_argument("dir", help="提交目录（里面有 我的成绩.json 和 result.jsonl）")
    ap.add_argument("--库名", default="", help="榜单上显示的名字；不填就用成绩单里的")
    a = ap.parse_args()

    d = Path(a.dir).resolve()
    score = d / "我的成绩.json"
    rj = d / "result.jsonl"
    for f in (score, rj):
        if not f.exists():
            print("缺文件：%s —— 先用 判分.py --out 生成成绩单，再跑 run_bench.py 留下 result.jsonl" % f.name)
            sys.exit(1)

    sf = find("收分.py")
    if sf is None:
        print("没找到 收分.py（应在包根目录，或仓里的 tools/）")
        sys.exit(1)
    print("== 第一步：先核一遍 ==")
    r = subprocess.run([sys.executable, str(sf), "验", str(d)], capture_output=True, text=True)
    out = (r.stdout or "") + (r.stderr or "")
    print(out.strip()[-1500:])
    if r.returncode != 0:
        print("\n核不过，先按上面的原因改；改完再跑一次这条命令。")
        sys.exit(1)

    g = json.load(open(score, encoding="utf-8"))
    name = a.库名 or g.get("system") or g.get("name") or "我的库"
    name = str(name).replace("/", "_").replace("\\", "_")[:40]
    zp = d / ("提交-%s-90.zip" % name)
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(score, "我的成绩.json")
        z.write(rj, "result.jsonl")

    print("\n== 第二步：附件打好了 ==")
    print("%s（%.1f KB）" % (zp.name, zp.stat().st_size / 1024))

    print("\n== 第三步：开 issue 用这段 ==")
    print("标题：成绩：%s · 90 道" % name)
    print("正文：")
    def show(*keys, unit=""):
        for k in keys:
            v = g.get(k)
            if v not in (None, ""):
                return "%s%s" % (v, unit)
        return "—（成绩单里没有这一项，见附件）"

    print("- 库：%s" % name)
    print("- 跑法：默认策略 / 调过策略（调过的话写清改了哪一类，以及有没有把别名表搬进空库）")
    print("- 成绩：@1 %s、@3 %s、@5 %s" % (show("at1", unit="%"), show("at3", unit="%"), show("at5", unit="%")))
    lat = g.get("p50_ms") or g.get("p50")
    print("- 延迟：中位 %s；命中 %s / %s" % (("%s ms" % lat) if lat else "—（见成绩单）", show("hit"), show("n")))
    print("- 口径：qset=%s，指纹 %s" % (show("qset"), show("fingerprint", "fp")))
    print("- 附件：%s（含 我的成绩.json、result.jsonl）" % zp.name)
    print("附件传上去之后，我们会再用 收分.py 核一遍；两边对上就进 README 榜单。")


if __name__ == "__main__":
    main()
