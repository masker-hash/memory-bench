# -*- coding: utf-8 -*-
"""发布前自检：题库 / 语料 / 四页 / 判分器，一次跑完。

用法：python 发布自检.py
放在 _发布 目录里。全绿就可以发。
"""
import io, os, sys, json, subprocess, re

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

BASE  = os.path.dirname(os.path.abspath(__file__))   # bench\_发布
ROOT  = os.path.dirname(BASE)                        # bench
PUB   = os.path.join(BASE, "v2")                     # 发布包副本
# 在仓库里跑：源库在 bench/v2，另有一份 bench_site 副本可比
# 解压后的包内跑：v2 就在旁边，没有 bench/ 这一层，源与副本是同一份
IN_PACK = (not os.path.isdir(os.path.join(ROOT, "v2"))) and os.path.isdir(PUB)
if IN_PACK:
    SRC  = PUB
    SITE = PUB
else:
    SRC  = os.path.join(ROOT, "v2")
    SITE = os.path.join(ROOT, "..", "..", "repo", "mnemo", "bench_site", "v2")
WEB   = os.path.join(BASE, "web")
FP_EXPECT = "f432fa08196fdd3e"
BAND10 = [("fact",9),("alias",8),("hard",8),("superseded",18),("pref",8),
          ("event",8),("time",14),("multi",15),("longdoc",6),("conflict",6)]

ok_n = 0
bad = []

def line(tag, good, note=""):
    global ok_n
    if good:
        ok_n += 1
        print("  [OK]   %s %s" % (tag, note))
    else:
        bad.append(tag)
        print("  [FAIL] %s %s" % (tag, note))

def rd(p):
    return io.open(p, encoding='utf-8').read()

def jl(p):
    out = []
    for ln in rd(p).split("\n"):
        ln = ln.strip()
        if ln:
            out.append(json.loads(ln))
    return out

print("=" * 62)
print("题库发布自检")
print("=" * 62)

# ---------- 1. 题库 ----------
print("\n[1] 题库 questions.jsonl")
qs = jl(os.path.join(SRC, "questions.jsonl"))
line("行数 100", len(qs) == 100, "实际 %d" % len(qs))

def band10(b):
    return {"count":"multi", "expire":"superseded", "scope":"superseded"}.get(b, b)

cnt = {}
for q in qs:
    b = band10(q.get("band",""))
    cnt[b] = cnt.get(b,0) + 1
# multi 这一档在页面上把 count 两道并进去，所以这里按并档后的数核（12 + 2）
for name, want in BAND10:
    line("档 %s = %d 题" % (name, want), cnt.get(name,0) == want, "实际 %d" % cnt.get(name,0))

multi_gold = sum(1 for q in qs if len(q.get("gold") or []) >= 2)
has_needs  = sum(1 for q in qs if q.get("needs"))
line("多答案题 26 道", multi_gold == 26, "实际 %d" % multi_gold)
line("带 needs 的题 7 道", has_needs == 7, "实际 %d" % has_needs)
line("多跳合计 33 道", multi_gold + has_needs == 33, "实际 %d" % (multi_gold + has_needs))
ids = [q["id"] for q in qs]
line("id 不重复", len(ids) == len(set(ids)), "共 %d 个" % len(ids))

# ---------- 2. 语料 ----------
print("\n[2] 语料 corpus.jsonl")
cs = jl(os.path.join(SRC, "corpus.jsonl"))
line("行数 118", len(cs) == 118, "实际 %d" % len(cs))
no_t = [c["id"] for c in cs if not (c.get("t") or "").strip()]
line("每条都有发生时间 t", not no_t, ("缺: " + ",".join(no_t[:5])) if no_t else "")
longdoc = [c["id"] for c in cs if len(c.get("content","")) >= 400]
line("长文 ≥400 字 至少 6 条", len(longdoc) >= 6, "实际 %d 条" % len(longdoc))

# ---------- 3. 假题 ----------
print("\n[3] 假题 questions_absent.jsonl")
ns = jl(os.path.join(SRC, "questions_absent.jsonl"))
line("行数 14", len(ns) == 14, "实际 %d" % len(ns))
n3 = [q for q in ns if q["id"] == "N03"]
line("N03 问的是窗帘", bool(n3) and "窗帘" in n3[0]["q"], n3[0]["q"] if n3 else "缺 N03")
line("假题 gold 都为空", all(not (q.get("gold") or []) for q in ns), "")

# ---------- 4. 三处题库副本一致 ----------
print("\n[4] 三处题库副本一致")
def sig(p):
    if not os.path.exists(p): return None
    return [(q["id"], q.get("band"), tuple(q.get("gold") or []), q.get("needs") or None)
            for q in jl(p)]
base_sig = sig(os.path.join(SRC, "questions.jsonl"))
for label, p in [("发布包 v2", os.path.join(PUB, "questions.jsonl")),
                 ("bench_site/v2", os.path.join(SITE, "questions.jsonl"))]:
    s = sig(p)
    line(label, s == base_sig, "不存在" if s is None else ("和源不一致" if s != base_sig else ""))

# ---------- 5. 五个页面 ----------
print("\n[5] 五个页面")
for fn in ["记忆库评测器.html", "体检报告.html", "别人跑出来多少.html", "接入你的库.html", "怎么挑.html"]:
    p = os.path.join(WEB, fn)
    if not os.path.exists(p):
        line(fn, False, "文件不存在"); continue
    t = rd(p)
    issues = []
    # 内网段拆开拼，免得扫描时把自己算成残留
    if ("100." + "64.") in t: issues.append("残留内网穿透地址")
    if "十二档" in t: issues.append("还写「十二档」")
    if "0.24" in t: issues.append("还写 0.24")
    if fn == "别人跑出来多少.html" and "10 档" not in t and "十档" not in t:
        issues.append("没写十档")
    line(fn, not issues, "；".join(issues) if issues else "干净")

# ---------- 5.2 跑分页内嵌数据与题库一致 ----------
def _jl(pth):
    return [json.loads(x) for x in io.open(pth, encoding="utf-8") if x.strip()]

t = rd(os.path.join(WEB, "记忆库评测器.html"))
i = t.find("const DATA = ")
if i < 0:
    line("跑分页内嵌题库", False, "找不到 const DATA")
else:
    obj, _ = json.JSONDecoder().raw_decode(t[i + len("const DATA = "):])
    qs_src = _jl(os.path.join(PUB, "questions.jsonl"))
    cs_src = _jl(os.path.join(PUB, "corpus.jsonl"))
    ng_src = _jl(os.path.join(PUB, "questions_absent.jsonl"))
    emb_q = {q["id"]: q for q in (obj.get("questions") or [])}
    emb_c = {c["id"]: c for c in (obj.get("corpus") or [])}
    emb_n = [n["id"] for n in (obj.get("neg") or [])]
    diff = []
    if len(emb_q) != len(qs_src):
        diff.append("题数 %d≠%d" % (len(emb_q), len(qs_src)))
    for q in qs_src:
        e = emb_q.get(q["id"])
        if not e:
            diff.append("缺题 " + q["id"]); continue
        if e.get("band") != q.get("band"):
            diff.append(q["id"] + " 档位")
        if (e.get("gold") or []) != (q.get("gold") or []):
            diff.append(q["id"] + " gold")
    if len(emb_c) != len(cs_src):
        diff.append("语料 %d≠%d" % (len(emb_c), len(cs_src)))
    for c in cs_src:
        e = emb_c.get(c["id"])
        if not e:
            diff.append("缺语料 " + c["id"]); continue
        if e.get("content") != c.get("content"):
            diff.append(c["id"] + " 正文")
    if emb_n != [n["id"] for n in ng_src]:
        diff.append("假题列表对不上")
    line("跑分页内嵌题库", not diff,
         "；".join(sorted(set(diff))[:3]) if diff
         else "%d 题 / %d 条语料 / %d 假题，与 v2 一致" % (len(emb_q), len(emb_c), len(emb_n)))

# ---------- 5.1 横评页逐题名次与汇总自洽 ----------
p = os.path.join(BASE, "web", "别人跑出来多少.html")
t = rd(p)
i = t.find("const DATA = ")
if i > 0:
    i += len("const DATA = ")
    obj, _ = json.JSONDecoder().raw_decode(t[i:])
    qs = obj.get("questions") or []
    n1 = sum(1 for q in qs if (q.get("r") or {}).get("mnemo") == 1)
    n3 = sum(1 for q in qs if (q.get("r") or {}).get("mnemo", 99) <= 3)
    line("横评逐题名次", n1 == 43, "第一名 %d 道，应为 43" % n1)
    line("横评前三", n3 == 66, "前三名 %d 道，应为 66" % n3)
else:
    # 0.38 起横评页只留最新一轮、改成静态表。没有逐题数据可核，就核两件更该管的事：
    # 旧口径不许再混进这页；我们那一行的数必须是最新那一组。
    line("横评页不含旧口径数据", not re.search(r"/\s*78\s*[）)]", t) and "78 道真题" not in t and "92 道真题" not in t,
         "页里还留着 /78 的旧成绩或「78 道真题」字样")
    line("横评页我们这行 72.2%（65/90）", ("72.2%" in t) and ("65 / 90" in t),
         "我们那一行不是 72.2%（65/90）")
    line("横评页有「贴 GitHub 地址」的选库入口", ("贴个 GitHub 地址" in t) and ("看能不能跑" in t),
         "横评页缺少让用户自己添库的入口")
    line("横评页写了「让 AI 帮搭库再接进来」", "让 AI 帮你把记忆库搭好" in t,
         "横评页三条硬条件下面缺「让 AI 搭库再接入」这条出路")


# ---------- 5.3 两个页面的分档叫法必须一样 ----------
print("\n[5.3] 两页分档叫法")
import json as _json


def _data_of(fn):
    t = rd(os.path.join(BASE, "web", fn))
    i = t.find("const DATA = ")
    if i < 0:
        return None
    return _json.JSONDecoder().raw_decode(t[i + len("const DATA = "):])[0]


dE = _data_of("记忆库评测器.html")
dX = _data_of("别人跑出来多少.html")
if dE and dX:
    bE, bX = dE.get("bands"), dX.get("bands")
    diff = [k for k in set(bE or {}) | set(bX or {}) if (bE or {}).get(k) != (bX or {}).get(k)]
    line("两页 bands 叫法一致", not diff, ("叫法不一样: " + "，".join(diff)) if diff else "")
elif dE and not dX:
    # 0.38 起横评页只留最新一轮：整页改成静态表，不再内嵌 DATA。没有 DATA 就没有「叫法不一致」这回事。
    line("两页 bands 叫法一致", True, "横评页已改成静态表（0.38 起），分档叫法只由跑分页一处定义")
else:
    line("两页 bands 叫法一致", False, "至少有一页抽不到 DATA")

# ---------- 6. 文档里的指纹 ----------
print("\n[6] 文档里的指纹")
import re
ALLOWED = {"06577d22d916335a", "9283479580288d26", "188e519c1c2f2a31", "1480203349817748",
           "8c08203e993abf29", "08848daf322c07a6", "f432fa08196fdd3e",
           "819071c92cf38232", "cb5df8a890534926", "458459dff9cf0e50",
           "cdd083fe191bca7f",
           "f408025d51db95a3", "9fd8c72cb542dd2b", "c3ab0eb736e9d709",
           "fa32bb1c8a2cd3a3", "89fe45917be28247",
           "1a1074834a8b87e2", "4a99dcde35991b42",
                         "6d0223bcbb976c93", "1e396f9ed8b4aa7c", "3013026d453ff212"}
for fn in ["AGENT.md", "README.md", "收分.py", "提交.py", "LICENSE", "LICENSE-CONTENT", "NOTICE", "CITATION.cff", "发布说明.md"]:
    p = os.path.join(BASE, fn)
    if not os.path.exists(p):
        continue
    f16 = set(re.findall(r"\b[0-9a-f]{16}\b", rd(p)))
    bad16 = f16 - ALLOWED
    line(fn, not bad16, ("出现旧指纹: " + ",".join(sorted(bad16))) if bad16 else "")

# ---------- 6.2 两份许可分界 ----------
print("\n[6.2] 许可分界")
lic = rd(os.path.join(BASE, "LICENSE")) if os.path.exists(os.path.join(BASE, "LICENSE")) else ""
licc = rd(os.path.join(BASE, "LICENSE-CONTENT")) if os.path.exists(os.path.join(BASE, "LICENSE-CONTENT")) else ""
ntc = rd(os.path.join(BASE, "NOTICE")) if os.path.exists(os.path.join(BASE, "NOTICE")) else ""
line("LICENSE 是 MIT", ("MIT License" in lic) and ("Permission is hereby granted" in lic), "代码那份不是 MIT")
line("LICENSE-CONTENT 是 CC BY 4.0", ("CC BY 4.0" in licc or "Attribution 4.0" in licc), "内容那份不是 CC BY 4.0")
line("NOTICE 把两块讲清", ("MIT" in ntc) and ("CC BY 4.0" in ntc) and ("分数" in ntc), "NOTICE 没讲清代码/内容/分数三块")

# ---------- 7. 判分器自检 ----------
print("\n[7] 判分.py --selftest")
gp = os.path.join(BASE, "判分.py")
if os.path.exists(gp):
    r = subprocess.run([sys.executable, gp, "--selftest"],
                       cwd=BASE, capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = (r.stdout or "").strip().split("\n")[-1][:70]
    line("判分器九项自检", r.returncode == 0, tail)

# 跑分脚本也得能跑：--check 只做题库自检，不连库、不写库
rb = os.path.join(BASE, "run_bench.py")
if os.path.exists(rb):
    r2 = subprocess.run([sys.executable, rb, "--check"],
                        cwd=BASE, capture_output=True, text=True, encoding="utf-8", errors="replace")
    t2 = (r2.stdout or r2.stderr or "").strip().split("\n")[-1][:70]
    line("run_bench.py 题库自检", r2.returncode == 0, t2)
else:
    line("run_bench.py 在包里", False, "缺这个文件")

# ---------- 8.1 横评页 0.51 的 100 道那一块 ----------
# 三条离线基线按 100 道重跑过：我们 65.0%，基线 55.0 / 52.0 / 48.0。
# 这几个数只在页面上出现一次，改了页面没跟着改，这里必须红。
print("\n[8.1] 横评页 100 道块")
tx = rd(os.path.join(BASE, "web", "别人跑出来多少.html"))
line("横评页有 100 道那一块（我们 65.0% + 三条离线基线）",
     ("65 / 100" in tx) and ("55.0%" in tx) and ("52.0%" in tx) and ("48.0%" in tx),
     "100 道那一块缺数：应为 65 / 100、55.0%、52.0%、48.0")

# ---------- 8.2 体检页的档位顺序必须覆盖 13 档 ----------
# 0.51 之前这张表只列了十档，scope / count / expire 的条形根本不画，
# 谁的 count 档全错体检页也不显红。跟 Rust 版 `mbench selfcheck` 第 51 项同一条规矩。
print("\n[8.2] 体检页档位顺序")
tj = rd(os.path.join(BASE, "web", "体检报告.html"))
m = re.search(r"var BANDORDER=\[([^\]]*)\]", tj)
listed = [s.strip().strip("'\"") for s in (m.group(1).split(",") if m else []) if s.strip()]
want = ["fact", "alias", "hard", "superseded", "scope", "pref", "event", "time",
        "multi", "longdoc", "count", "expire", "conflict"]
missing = [b for b in want if b not in listed]
line("体检页的档位顺序覆盖 13 档", listed == want,
     ("页面列 %d 档，题库 13 档；%s" % (len(listed),
      ("缺：%s" % "、".join(missing)) if missing else "顺序不同：%s" % " ".join(listed)))
     if listed != want else "13 档，顺序与题库一致")

# ---------- 8.3 横评页的 13 档分档表 ----------
# 表是手写的：某档题数改了表里没改、四行合计跟汇总表的 65/55/52/48 打架、少写一档，
# 这三种都能机器判。跟 Rust 版 `mbench selfcheck` 同一套规矩。
print("\n[8.3] 横评页 13 档分档表")
_tx = rd(os.path.join(BASE, "web", "别人跑出来多少.html"))
_i = _tx.find("var B13=")
_rows = []
if _i >= 0:
    try:
        _rows, _ = _json.JSONDecoder().raw_decode(_tx[_i + len("var B13="):])
    except Exception:
        _rows = []
BANDS13 = ["fact", "alias", "hard", "superseded", "scope", "pref", "event", "time",
           "multi", "longdoc", "count", "expire", "conflict"]
_ns = {}
for ln in open(os.path.join(BASE, "v2", "questions.jsonl"), encoding="utf-8"):
    if ln.strip():
        _q = _json.loads(ln)
        _ns[_q.get("band")] = _ns.get(_q.get("band"), 0) + 1
_problems = []
if len(_rows) != 13:
    _problems.append("表里 %d 档，题库 13 档" % len(_rows))
_sums = [0, 0, 0, 0]
for i, r in enumerate(_rows[:13]):
    band = r[0]
    if band != BANDS13[i]:
        _problems.append("第 %d 行是 %s，应为 %s" % (i + 1, band, BANDS13[i]))
    if r[2] != _ns.get(band):
        _problems.append("%s 档题数写 %s，题库是 %s" % (band, r[2], _ns.get(band)))
    for c in range(4):
        if r[3 + c] < 0 or r[3 + c] > r[2]:
            _problems.append("%s 档第 %d 列命中 %s 道，题数才 %s" % (band, c + 1, r[3 + c], r[2]))
        _sums[c] += max(r[3 + c], 0)
if not _problems and _sums != [65, 55, 52, 48]:
    _problems.append("四行合计 %s，汇总表是 [65, 55, 52, 48]" % _sums)
line("横评页的 13 档分档表与题库一致", not _problems,
     "；".join(_problems) if _problems else "13 档、题数一致、四行合计 %d / %d / %d / %d" % tuple(_sums))

# ---------- 8.4 横评页「差在哪儿」那张表 ----------
# 这张表是回库重查 100 道原始结果算出来的，手抄容易三处一起漂：档位顺序、每档题数、中位数。
# 题数合计还必须等于 33（34 道近失里 1 道取不到分数）。跟 Rust 版同一套判定。
print("\n[8.4] 横评页「差在哪儿」表")
_tx = rd(os.path.join(BASE, "web", "别人跑出来多少.html"))
_i = _tx.find('id="tgap"')
_body = ""
if _i >= 0:
    _j = _tx.find("<tbody>", _i)
    _k = _tx.find("</tbody>", _j if _j >= 0 else 0)
    if _j >= 0 and _k > _j:
        _body = _tx[_j + len("<tbody>"):_k]
_want_names = ["要认准归属", "已被更新", "过往事件", "直接事实", "换个说法", "过期与时效",
               "要推理", "冲突并存", "长文取细节", "跨条聚合", "时间指认", "计数与排除"]
_want_band = ["scope", "superseded", "event", "fact", "alias", "expire",
              "hard", "conflict", "longdoc", "multi", "time", "count"]
_want_n = [5, 3, 1, 1, 3, 4, 4, 2, 1, 2, 4, 3]
_want_med = [11.2, 12.5, 15.7, 19.3, 21.7, 27.8, 28.5, 32.0, 33.8, 38.0, 40.2, 40.4]
_rows = []
for _tr in _body.split("</tr>"):
    _cells = [c.split("</td>")[0].strip() for c in _tr.split("<td>")[1:]]
    if len(_cells) == 3:
        _rows.append(_cells)
_problems = []
if len(_rows) != 12:
    _problems.append("表里 %d 行，应为 12 行" % len(_rows))
_tot = 0
for _i2, _r in enumerate(_rows[:12]):
    _head, _medtxt = _r[0], _r[1]
    _name = _head.split("（")[0]
    try:
        _n = int(_head.split("（")[1].split("）")[0])
    except Exception:
        _n = -1
    try:
        _med = float(_medtxt.rstrip("%"))
    except Exception:
        _med = -1.0
    if _name != _want_names[_i2]:
        _problems.append("第 %d 行是「%s」，应为「%s」" % (_i2 + 1, _name, _want_names[_i2]))
    if _n != _want_n[_i2]:
        _problems.append("%s 档题数写 %s，实测 %s" % (_name, _n, _want_n[_i2]))
    if _n > _ns.get(_want_band[_i2], 0):
        _problems.append("%s 档说失手 %s 道，这档一共才 %s 道"
                         % (_name, _n, _ns.get(_want_band[_i2], 0)))
    if abs(_med - _want_med[_i2]) > 0.05:
        _problems.append("%s 档中位差距写 %s%%，实测 %s%%" % (_name, _med, _want_med[_i2]))
    _tot += max(_n, 0)
if not _problems and _tot != 33:
    _problems.append("12 档题数合计 %s，应为 33" % _tot)
line("横评页的「差在哪儿」表与实测一致", not _problems,
     "；".join(_problems) if _problems else "12 档、题数合计 33、12 个中位数逐个吻合")

# ---------- 8.5 横评页「换个灌库顺序，分数会变吗」那张表 ----------
# 三种灌库顺序（原序/倒序/洗牌）的第一名命中必须全是 65.0%，这是「与顺序无关」的唯一证据；
# 前三条、前五条允许 ±1，MRR 只准在第三位小数动。跟 Rust 版第 54 项同一套判定。
print("\n[8.5] 横评页「灌库顺序」表")
_tx2 = rd(os.path.join(BASE, "web", "别人跑出来多少.html"))
_i = _tx2.find('id="torder"')
_body2 = ""
if _i >= 0:
    _j = _tx2.find("<tbody>", _i)
    _k = _tx2.find("</tbody>", _j if _j >= 0 else 0)
    if _j >= 0 and _k > _j:
        _body2 = _tx2[_j + len("<tbody>"):_k]
_rows2 = []
for _tr in _body2.split("</tr>"):
    _cells = [re.sub(r"<[^>]*>", "", c.split("</td>")[0]).strip() for c in _tr.split("<td>")[1:]]
    if len(_cells) == 6:
        _rows2.append(_cells)
_want_order = ["原序", "倒序", "洗牌"]
_want_pct = [[65.0, 92.0, 99.0], [65.0, 93.0, 98.0], [65.0, 92.0, 99.0]]
_want_mrr2 = [0.791, 0.790, 0.791]
_problems2 = []
if len(_rows2) != 3:
    _problems2.append("表里 %d 行，应为 3 行" % len(_rows2))
for _i3, _r in enumerate(_rows2[:3]):
    if not _r[0].startswith(_want_order[_i3]):
        _problems2.append("第 %d 行是「%s」，应为「%s」开头" % (_i3 + 1, _r[0], _want_order[_i3]))
    for _c in range(3):
        try:
            _v = float(_r[_c + 1].rstrip("%"))
        except Exception:
            _v = -1.0
        if abs(_v - _want_pct[_i3][_c]) > 0.05:
            _problems2.append("%s 那行第 %d 列写 %s%%，实测 %s%%"
                              % (_want_order[_i3], _c + 1, _v, _want_pct[_i3][_c]))
    try:
        _m = float(_r[4])
    except Exception:
        _m = -1.0
    if abs(_m - _want_mrr2[_i3]) > 0.0005:
        _problems2.append("%s 那行 MRR 写 %s，实测 %s" % (_want_order[_i3], _m, _want_mrr2[_i3]))
line("横评页的「灌库顺序」表与实测一致", not _problems2,
     "；".join(_problems2) if _problems2
     else "三行、顺序对、第一名命中同为 65.0%、前三条前五条 MRR 逐个吻合")

# ---------- 8.6 横评页「假题：门限能挡住多少」那张表 ----------
# 这一维最容易被顺手改（「多拦一道」听着总是好事），所以四档的数必须钉死：
# 拦假题 6/7/8/10、伤到命中 0/0/2/13。改任何一格都说明曲线动了，得重测。跟 Rust 版第 55 项同一套判定。
print("\n[8.6] 横评页「假题门限」表")
_tx3 = rd(os.path.join(BASE, "web", "别人跑出来多少.html"))
_i = _tx3.find('id="tabs"')
_body3 = ""
if _i >= 0:
    _j = _tx3.find("<tbody>", _i)
    _k = _tx3.find("</tbody>", _j if _j >= 0 else 0)
    if _j >= 0 and _k > _j:
        _body3 = _tx3[_j + len("<tbody>"):_k]
_rows3 = []
for _tr in _body3.split("</tr>"):
    _cells = [re.sub(r"<[^>]*>", "", c.split("</td>")[0]).strip() for c in _tr.split("<td>")[1:]]
    if len(_cells) == 4:
        _rows3.append(_cells)
_want_t3 = ["0.46", "0.495", "0.515", "0.55"]
_want_fake3 = [6, 7, 8, 10]
_want_hit3 = [0, 0, 2, 13]
_problems3 = []
if len(_rows3) != 4:
    _problems3.append("表里 %d 行，应为 4 行" % len(_rows3))


def _num(s):
    _m = re.search(r"\d+", s)
    return int(_m.group(0)) if _m else -1


for _i4, _r in enumerate(_rows3[:4]):
    if not _r[0].startswith(_want_t3[_i4]):
        _problems3.append("第 %d 行门限是「%s」，应为「%s」开头" % (_i4 + 1, _r[0], _want_t3[_i4]))
    if _num(_r[1]) != _want_fake3[_i4]:
        _problems3.append("%s 那档拦假题写 %s，实测 %s"
                          % (_want_t3[_i4], _num(_r[1]), _want_fake3[_i4]))
    if _num(_r[2]) != _want_hit3[_i4]:
        _problems3.append("%s 那档伤命中写 %s，实测 %s"
                          % (_want_t3[_i4], _num(_r[2]), _want_hit3[_i4]))
line("横评页的「假题门限」表与实测一致", not _problems3,
     "；".join(_problems3) if _problems3
     else "4 档、拦假 6/7/8/10、伤命中 0/0/2/13 逐个吻合")

# ---------- 8.7 横评页「假题加测：提过、就是没给细节」那一段 ----------
# 这一段的全部意义就是「26% 而不是 50%」和「近邻型 28 道只拦 1 道」；
# 数字被抹平（比如又写成「一半」）就等于把这轮的结论撤了。跟 Rust 版第 56 项同一套判定。
print("\n[8.7] 横评页「假题加测」段")
_tx4 = rd(os.path.join(BASE, "web", "别人跑出来多少.html"))
_need = ["28", "10 / 38", "0.587", "0.5093", "1 / 28"]
_miss4 = [_s for _s in _need if _s not in _tx4]
if "能白拿一半假题" in _tx4:
    _miss4.append("还留着「能白拿一半假题」这句（14 道口径的旧话，跟 26% 打架）")
line("横评页的「假题加测」段与实测一致", not _miss4,
     "；".join(_miss4) if _miss4
     else "38 道假题 0.495 拦 10、近邻 28 道只拦 1、中位 0.587、最低 0.5093 都在")

# ---------- 8.7b 加测的 24 道探针题目随包发 ----------
# 原来这 24 道题只活在临时目录，仓里只有 id 和 sim1；别人看到「P01 0.5691」
# 不知道它问什么，这一维就等于不可复现。跟 Rust 版第 57 项同一套判定。
print("\n[8.7b] 加测探针题目（v2/absent_probes.jsonl）")
_pp = os.path.join(BASE, "v2", "absent_probes.jsonl")
_pt = rd(_pp) if os.path.exists(_pp) else ""
_cp = os.path.join(BASE, "v2", "corpus.jsonl")
_ct = rd(_cp) if os.path.exists(_cp) else ""
_cids = set()
for _l in _ct.splitlines():
    _l = _l.strip()
    if not _l:
        continue
    try:
        _cids.add(json.loads(_l).get("id"))
    except Exception:
        pass
_pbad = []
_pids = []
_pn = 0
for _l in _pt.splitlines():
    _l = _l.strip()
    if not _l:
        continue
    _pn += 1
    try:
        _v = json.loads(_l)
    except Exception as _e:
        _pbad.append("第 %d 行不是合法 JSON：%s" % (_pn, _e))
        continue
    _id = str(_v.get("id") or "")
    _q = str(_v.get("q") or "")
    _note = str(_v.get("note") or "")
    if not (len(_id) == 3 and _id.startswith("P") and _id[1:].isdigit()):
        _pbad.append("第 %d 行 id 是「%s」，应为 Pnn" % (_pn, _id))
    if not _q.strip():
        _pbad.append("%s 没有题面 q" % _id)
    _pids.append(_id)
    _refs = re.findall(r"m\d{3}", _note)
    if _note.startswith("探针·近邻"):
        if not _refs:
            _pbad.append("%s 是近邻型，note 却没引任何条目 id" % _id)
    elif _note.startswith("探针·送分"):
        if _refs:
            _pbad.append("%s 是送分型，note 不该引条目（引了 %s）" % (_id, "/".join(_refs)))
    else:
        _pbad.append("%s 的 note 既不是「探针·近邻」也不是「探针·送分」" % _id)
    if _cids:
        for _r in _refs:
            if _r not in _cids:
                _pbad.append("%s 引了 %s，语料里没有这个 id" % (_id, _r))
if _pn != 24:
    _pbad.append("探针文件 %d 行，应为 24 行" % _pn)
if len(set(_pids)) != len(_pids):
    _pbad.append("id 有重复：%d 行、%d 个不同" % (len(_pids), len(set(_pids))))
line("加测探针题目随包发且引用语料里真有的条目", not _pbad,
     "；".join(_pbad) if _pbad
     else "%d 行、id 唯一，近邻型都引到语料里真有的条目，送分型一条不引" % _pn)

# ---------- 8.8 README 写的自检项数（含这一项） ----------
print("\n[8.8] README 里的自检项数")
_rmp = os.path.join(BASE, "README.md")
rm = rd(_rmp) if os.path.exists(_rmp) else ""
claimed = ok_n + 1
line("包内 README 的自检项数对得上",
     ("包内 %d 项" % claimed) in rm,
     ("写的是 包内 %d 项" % claimed) if ("包内 %d 项" % claimed) in rm
     else "README 里找不到「包内 %d 项」——项数变了就得跟着改" % claimed)

# ---------- 汇总 ----------
print("\n" + "=" * 62)
if bad:
    print("没过 %d 项：%s" % (len(bad), "，".join(bad)))
    print("这些改完再发，别带着旧数据出门。")
else:
    print("全部 %d 项通过，可以发。" % ok_n)
    print("（114 题口径的指纹应该是 %s，判分器自检会打出来，顺手对一下）" % FP_EXPECT)
print("=" * 62)

