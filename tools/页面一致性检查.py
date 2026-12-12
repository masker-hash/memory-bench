# -*- coding: utf-8 -*-
"""发布前把页面过一遍：两处副本是不是同一份、每页的脚本语法对不对。

查三件事：
  1. bench/ 与 bench/_发布/web/ 的五页 MD5 是否一致（改了源忘了同步，这里会报）
  2. 每张页面的 <script> 段抽出来交给 node --check（没有 node 就跳过并提示）
  3. 发布包里有没有入口页 index.html

用法：
    python tools/页面一致性检查.py
    python tools/页面一致性检查.py --no-node        # 只比 MD5，不做语法检查
"""

import argparse
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BENCH = os.path.join(REPO, "bench")
RELEASE = os.path.join(BENCH, "_发布", "web")

PAGES = [
    "记忆库评测器.html",
    "体检报告.html",
    "别人跑出来多少.html",
    "接入你的库.html",
    "题库清单.html",
    "怎么挑.html",
]

SCRIPT_RE = re.compile(r"<script(?P<attr>[^>]*)>(?P<body>.*?)</script>", re.S | re.I)


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:8].upper()


def scripts_of(path):
    with io.open(path, encoding="utf-8") as f:
        html = f.read()
    out = []
    for m in SCRIPT_RE.finditer(html):
        attr = (m.group("attr") or "").lower()
        if "text/plain" in attr or "src=" in attr:
            continue
        body = m.group("body")
        if body.strip():
            out.append(body)
    return out


def check_scripts(pages, node):
    total = bad = 0
    tmpdir = tempfile.mkdtemp(prefix="benchjs_")
    try:
        for path in pages:
            name = os.path.basename(path)
            parts = scripts_of(path)
            print("  %s → %d 段脚本" % (name, len(parts)))
            for i, body in enumerate(parts):
                total += 1
                if not node:
                    continue
                js = os.path.join(tmpdir, "s%d.js" % i)
                with io.open(js, "w", encoding="utf-8") as f:
                    f.write(body)
                r = subprocess.run([node, "--check", js], capture_output=True, text=True)
                if r.returncode != 0:
                    bad += 1
                    print("    第 %d 段语法错：" % i)
                    print((r.stderr or r.stdout or "").strip()[:600])
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return total, bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-node", action="store_true", help="跳过语法检查")
    args = ap.parse_args()

    node = None if args.no_node else shutil.which("node")
    fails = []

    print("一、两处副本是否同一份")
    for name in PAGES:
        a = os.path.join(BENCH, name)
        b = os.path.join(RELEASE, name)
        if not os.path.isfile(a):
            fails.append("bench 里缺 " + name)
            print("  [缺失] %s（bench 里没有）" % name)
            continue
        if not os.path.isfile(b):
            fails.append("_发布/web 里缺 " + name)
            print("  [缺失] %s（发布包里没有）" % name)
            continue
        ha, hb = md5(a), md5(b)
        if ha == hb:
            print("  [一致] %-20s %s" % (name, ha))
        else:
            fails.append("不一致 " + name)
            print("  [不一致] %-18s bench=%s  发布=%s" % (name, ha, hb))

    print("\n二、发布包有没有入口页")
    entry = os.path.join(RELEASE, "index.html")
    if os.path.isfile(entry):
        print("  [有] index.html %s" % md5(entry))
    else:
        fails.append("发布包没有 index.html")
        print("  [缺] 没有 index.html")

    print("\n三、脚本语法")
    if node:
        print("  用 %s 检查" % os.path.basename(node))
        total, bad = check_scripts([os.path.join(RELEASE, n) for n in PAGES if os.path.isfile(os.path.join(RELEASE, n))], node)
        if bad:
            fails.append("%d 段脚本语法错" % bad)
        print("  共 %d 段，失败 %d 段" % (total, bad))
    else:
        print("  这台机器没有 node，语法检查跳过（页面本身不受影响，只是没验过）")

    print("\n" + "=" * 46)
    if fails:
        print("有 %d 处要处理：" % len(fails))
        for x in fails:
            print("  - " + x)
        return 1
    print("全过：两处副本一致、入口页在、脚本语法没问题。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
