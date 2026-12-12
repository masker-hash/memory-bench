# -*- coding: utf-8 -*-
"""把「池子变大，分数会掉多少」这一节写进横评页（数字全部从结果文件现算，可反复跑）。"""
import io
import json
import os

B = r"F:\AI-WORK\记忆库\题库-外挂\bench"
P = os.path.join(B, "别人跑出来多少.html")
RES = os.path.join(B, "results")
EXT = r"F:\Temp\dsh-root\国外某库"
COLS = ["v2", "v2_noise200", "v2_noise1000"]
HEADS = ["118 条", "318 条", "1118 条"]
T = json.load(io.open(os.path.join(RES, "tiers.json"), encoding="utf-8"))
QS = [json.loads(l) for l in io.open(os.path.join(B, "v2", "questions.jsonl"), encoding="utf-8") if l.strip()]


def gold_hit(top, gold):
    return bool(set(top[:1]) & set(gold))


def mnemo_at1(tier):
    p = os.path.join(RES, "mnemo_v2_result.jsonl" if tier == "v2" else "mnemo_%s.jsonl" % tier)
    rows = {json.loads(l)["id"]: json.loads(l)["top"] for l in io.open(p, encoding="utf-8") if l.strip()}
    hit = sum(1 for q in QS if gold_hit(rows.get(q["id"], []), q["gold"]))
    return 100.0 * hit / len(QS)


def 国外某库_at1(tier):
    p = os.path.join(EXT, "国外某库_result_v2.json" if tier == "v2" else "国外某库_result_%s.json" % tier)
    rows = {r["id"]: r["top"] for r in json.load(io.open(p, encoding="utf-8"))["rows"]}
    hit = sum(1 for q in QS if gold_hit(rows.get(q["id"], []), q["gold"]))
    return 100.0 * hit / len(QS)


def cell(v):
    return '<td class="num">%.1f%%</td>' % v


def row(name, vals):
    return "<tr><td>" + name + "</td>" + "".join(cell(v) for v in vals) + "</tr>"


def main():
    s = io.open(P, encoding="utf-8").read()
    head = "<h3>池子变大，分数会掉多少</h3>"
    anchor = "<h3>公平性：这套尺子哪里不公正</h3>"
    assert s.count(anchor) == 1, "找不到插入位置"
    if head in s:                                    # 有旧节：剪掉再按新数字重写
        s = s[:s.index(head)] + s[s.index(anchor):]
        print("旧的一节已剪掉")

    国产嵌入模型 = [T[c]["国产嵌入模型"]["at1"] for c in COLS]
    lex = [T[c]["lex"]["at1"] for c in COLS]
    vec = [T[c]["vec"]["at1"] for c in COLS]
    国外某库 = [国外某库_at1(c) for c in COLS]
    mnemo = [mnemo_at1(c) for c in COLS]
    sec = [T[c]["国产嵌入模型"]["ms"] / 1000.0 for c in COLS]

    table = ('<table class="cmp" style="margin:10px 0 6px"><thead><tr><th>系统</th>'
             + "".join('<th style="text-align:right">%s</th>' % h for h in HEADS)
             + "</tr></thead><tbody>"
             + row("标准线（及格线）", 国产嵌入模型)
             + row("国外某库（国外开源）", 国外某库)
             + row("Z.mnemo（我做的）", mnemo)
             + row("笨办法一 · 只查字", lex)
             + row("笨办法二 · 乱编号", vec)
             + "</tbody></table>")

    block = """<h3>池子变大，分数会掉多少</h3>
<p>上面所有的分数都是在 <b>118 条</b>语料里跑的。有人会说：118 条太小了，真实记忆库几千上万条，这个分数不作数。所以另外造了两档更挤的池子，<b>题目一条不改，只往里加记录</b>：</p>
<div class="kv">
<div>318 条</div><div>原来 118 条 + 200 条「别人家的事」</div>
<div>1118 条</div><div>原来 118 条 + 1000 条「别人家的事」</div>
</div>
<p>加的噪声不是乱码，是<b>同话题的近邻记录</b>：老周家的路由器、小许家换洗床单的频率、陈姐家的物业费、阿亮换的手机……主语全是别人，数值和真题的真值故意都不一样，不会凭空造出第二个正确答案。这正是真实记忆库的样子——你说的每件事，周围都堆着一堆长得像的。</p>
""" + table + """
<p><b>① 受伤最大的是语义检索。</b>国产嵌入模型 从 %.1f%% 掉到 %.1f%%，一口气掉 %.1f 个百分点；国外某库 掉 %.1f，Z.mnemo 掉 %.1f。而<b>笨办法一（只查字）反而更抗</b>（%.1f → %.1f）——因为噪声里没有真正的答案句，字面命中不怕旁边挤。</p>
<p><b>② 伤害来自「邻居密度」，不是「总量」。</b>318 到 1118 又多塞了 800 条，国产嵌入模型 一分没掉（%.1f → %.1f），Z.mnemo 掉 %.1f。第一档那 200 条是把每个话题都围了 8 个邻居，后面 800 条只是把同样的事再来一遍。</p>
<p><b>③ 代价是变慢。</b>国产嵌入模型 每题 %.2f 秒 → %.2f 秒 → %.2f 秒（同一台机器，纯 CPU）。国外某库 和 Z.mnemo 把索引建在本地，到 1118 条还都是几十毫秒级，慢得没那么明显。</p>
<p class="note">所以「118 条太小」这个质疑是对的，但它削的是<b>语义那一层</b>，不是字面；而且削得最狠的一刀发生在「同类记录变密」的时候，不是「记录变多」的时候。想让分好看，光扩容没用，得让库分得清「我」和「老周」。</p>

""" % (国产嵌入模型[0], 国产嵌入模型[1], 国产嵌入模型[0] - 国产嵌入模型[1], 国外某库[0] - 国外某库[1], mnemo[0] - mnemo[1],
       lex[0], lex[2], 国产嵌入模型[1], 国产嵌入模型[2], mnemo[1] - mnemo[2],
       sec[0], sec[1], sec[2])

    s = s.replace(anchor, block + anchor)

    old4 = "<p><b>④ 速度不可比。</b>各家库的大小差几十倍，延迟放一起没有意义，所以这张表干脆不列速度。</p>"
    new4 = ("<p><b>④ 速度不可比。</b>各家库的大小差几十倍，延迟放一起没有意义，所以这张表不列速度。"
            "但「同一套系统、同一个库、只改池子大小」的速度是能比的，那组数在「池子变大，分数会掉多少」那一节。</p>")
    if old4 in s:
        s = s.replace(old4, new4)
    io.open(P, "w", encoding="utf-8", newline="\n").write(s)
    print("写好：国产嵌入模型 %s 国外某库 %s mnemo %s" % (
        [round(v, 1) for v in 国产嵌入模型], [round(v, 1) for v in 国外某库], [round(v, 1) for v in mnemo]))


if __name__ == "__main__":
    main()
