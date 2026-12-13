# -*- coding: utf-8 -*-
"""收拾横评页：把「池子变大」这一节从折叠区里搬出来、放成正文 h2，并删掉重复的旧块。"""
import io
import os
import re

P = r"F:\AI-WORK\记忆库\题库-外挂\bench\别人跑出来多少.html"
TITLE = "池子变大，分数会掉多少"
H2 = '<h2 style="margin-top:44px">' + TITLE + "</h2>"
ANCHOR = '<h2 style="margin-top:44px">题目体检：62 道里哪几道真在考人</h2>'

s = io.open(P, encoding="utf-8").read()

# 1. 先把折叠区里的 h3 版本摘出来
m = re.search(r"<h3>%s</h3>\n(.*?)\n\n(?=<h3>公平性)" % re.escape(TITLE), s, re.S)
assert m, "找不到折叠区里的那一节"
body = m.group(1)
s = s[:m.start()] + s[m.end():]

# 2. 删掉正文里那份旧的 h2 版本（数字过期）
i = s.index(H2)
j = s.index(ANCHOR)
assert i < j
s = s[:i] + s[j:]

# 3. 按新的正文位置写回去
wording_fix = ("Z.mnemo 掉 0.0", "Z.mnemo 在第一档就一分没掉")
body = body.replace(*wording_fix)
s = s.replace(ANCHOR, H2 + "\n" + body + "\n\n" + ANCHOR, 1)

io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("搬好了；h2 出现次数 =", s.count(H2))
