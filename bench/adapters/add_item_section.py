# -*- coding: utf-8 -*-
"""把「题目体检」一节插进横评页（放「池子变大」之后）。可重复执行。"""
import io
import json
import os

B = r"F:\AI-WORK\记忆库\题库-外挂\bench"
P = os.path.join(B, "别人跑出来多少.html")
S = json.load(io.open(os.path.join(B, "results", "item_stats.json"), encoding="utf-8"))
BAND_CN = {"fact": "直接事实", "alias": "换个说法", "hard": "要推理", "superseded": "已被更新",
           "pref": "个人偏好", "event": "过往事件", "time": "时间指认", "multi": "跨条聚合"}


def main():
    s = io.open(P, encoding="utf-8").read()
    title = "题目体检：62 道里哪几道真在考人"
    head = '<h2 style="margin-top:44px">' + title + '</h2>'
    anchor = ('<h2 style="margin-top:44px">检验过程，和 74 道题的逐题账</h2>')
    assert s.count(anchor) == 1, "插入点找不到"
    if head in s:                       # 已经有一节：先剪掉，按最新数字重写
        s = s[:s.index(head)] + s[s.index(anchor):]
        print("旧的一节已剪掉，准备按新数字重写")

    kinds = S["kinds"]
    rows = S["rows"]
    hard = [r for r in rows if r["kind"] == "太难"]
    give = [r for r in rows if r["kind"] == "送分"]

    trs = []
    for b, cn in BAND_CN.items():
        v = S["bands"].get(b)
        if not v:
            continue
        n = v["n"]
        trs.append('<tr><td>%s</td><td class="num">%d</td><td class="num">%d / %d</td>'
                   '<td class="num">%d / %d</td><td class="num">%.2f</td></tr>'
                   % (cn, n, v["hit_sum"], n * 5, v["top5_sum"], n * 5, v["hit_sum"] / n))
    table = ('<table class="cmp" style="margin:10px 0 6px"><thead><tr><th>档</th>'
             '<th style="text-align:right">题数</th><th style="text-align:right">五家合计命中</th>'
             '<th style="text-align:right">五家合计进前五</th>'
             '<th style="text-align:right">平均几家对</th></tr></thead><tbody>'
             + "".join(trs) + "</tbody></table>")

    hard_txt = "、".join("%s（%s）" % (r["id"], r["q"]) for r in hard)
    give_txt = "、".join("%s（%s）" % (r["id"], r["q"]) for r in give)

    sup = S["bands"].get("superseded") or {"n": 0, "hit_sum": 0, "top5_sum": 0}
    tm = S["bands"].get("time") or {"n": 0, "hit_sum": 0}

    block = """<h2 style="margin-top:44px">题目体检：62 道里哪几道真在考人</h2>
<p>把五家的成绩摊在一张表上，每道题在干什么就看得出来了。<b>不是每道题都有用</b>——有的谁都能对，有的谁都不对，写出来才不心虚。</p>
<div class="kv">
<div>送分题 %d 道</div><div>五家全对。它只能证明「库是活的」，分不出高低</div>
<div>关键题 %d 道</div><div>有人对有人错，真正的区分力全在这里</div>
<div>太难 %d 道</div><div>五家都没排第一，但都摸到了前五——题可解，只是这问法目前没人扛住</div>
<div>废题 %d 道</div><div>五家连前五都进不去。这一项是 0，说明没有哪道题是「谁都答不出」的</div>
</div>
<p>按档看，谁在丢分：</p>
%s
<p><b>更新题最容易「摸到但排错」</b>：%d 次里 %d 次都进了前五，只排第一 %d 次——新旧两条都在，模型知道去哪一片找，就是分不清哪条新。这一类最值得各家去修。</p>
<p><b>时间指认是最弱的一档</b>：%d 次里只有 %d 次排第一。问句里写的是「今年国庆」「哪个在前」，答案那条只写了月份，得先换算再对。</p>
<details class="fold"><summary><span class="pbtn">太难的那 %d 道，具体是哪几道</span></summary>
<p>%s</p>
<p class="note">这几道值得回头看题面：如果一家都排不进第一，要么问法太绕，要么答案本身就不唯一。下一版优先改这里。</p>
</details>
<details class="fold"><summary><span class="pbtn">送分的那 %d 道，具体是哪几道</span></summary>
<p>%s</p>
<p class="note">这些不是「坏题」，它们是下限检查——连这些都答不出，说明库根本没接上。但分数差距不会来自它们，下一版会换掉一部分。</p>
</details>

""" % (kinds.get("送分", 0), kinds.get("关键", 0), kinds.get("太难", 0), kinds.get("废题", 0),
       table, sup["n"] * 5, sup["top5_sum"], sup["hit_sum"],
       tm["n"] * 5, tm["hit_sum"], kinds.get("太难", 0), hard_txt, kinds.get("送分", 0), give_txt)

    s = s.replace(anchor, block + anchor)
    io.open(P, "w", encoding="utf-8", newline="\n").write(s)
    print("题目体检一节已插入")


if __name__ == "__main__":
    main()
