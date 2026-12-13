# -*- coding: utf-8 -*-
"""收尾：把最新的 page_data 注入两页，并修掉几处残留的旧数字（116 条 / 12-48-60 / 60 道题）。

可重复执行：已经改过的句子会跳过，不会报错。
用法：python inject_data_v22.py
"""
import io
import json
import os
import re

B = r"F:\AI-WORK\记忆库\题库-外挂\bench"
FILES = [os.path.join(B, "记忆库评测器.html"), os.path.join(B, "别人跑出来多少.html")]
DATA_JSON = os.path.join(B, "results", "page_data_v2.json")

TEXT = [
    # 首页首屏
    ("用 116 条虚构生活记忆当题库，拿 12 / 48 / 60 个问题去问你的库",
     "用 118 条虚构生活记忆当题库，拿 12 / 62 / 74 个问题去问你的库"),
    ("测试会往你的记忆库写入 116 条虚构的测试记忆", "测试会往你的记忆库写入 118 条虚构的测试记忆"),
    ("测试之前得先让这 116 条进到你的记忆库里", "测试之前得先让这 118 条进到你的记忆库里"),
    ("把这 116 条灌进去", "把这 118 条灌进去"),
    # 横评页标题
    ("检验过程，和 60 道题的逐题账", "检验过程，和 74 道题的逐题账"),
    ("检验过程，和 62 道题的逐题账", "检验过程，和 74 道题的逐题账"),
    ("60 道题的逐题账", "74 道题的逐题账"),
]


def main():
    one = json.dumps(json.load(io.open(DATA_JSON, encoding="utf-8")), ensure_ascii=False)
    for p in FILES:
        s = io.open(p, encoding="utf-8").read()
        s, k = re.subn(r"^const DATA = .*?;\s*$", "const DATA = " + one + ";", s, count=1, flags=re.M)
        assert k == 1, p + " DATA 没换成"
        for a, b in TEXT:
            s = s.replace(a, b)
        io.open(p, "w", encoding="utf-8", newline="\n").write(s)
        print("改好", os.path.basename(p))


if __name__ == "__main__":
    main()
