# -*- coding: utf-8 -*-
"""生成「人类答题纸.html」的三选一版：12 道题，每题 3 个候选答案（36 个），点一下就行。"""
import json, io, os

B = r"F:\AI-WORK\记忆库\题库-外挂\bench"
V2 = os.path.join(B, "v2")
OUT = os.path.join(B, "人类答题纸.html")

def load(p):
    return [json.loads(l) for l in io.open(p, encoding="utf-8") if l.strip()]

corpus = {c["id"]: c for c in load(os.path.join(V2, "corpus.jsonl"))}

# 每题：题面、3 个候选（第一个是正确答案）、每个候选对应的记忆编号、一句话说明为什么这么设
QS = [
 ("F01", "我自己那台笔记本内存多大", 0,
  [("16G", "m003"),
   ("32G", "m002"),
   ("8G", "m001")],
  "三个都是库里真实存在的内存值，分别属于笔记本 / 台式机 / NAS；选项不写设备名，只看你记不记得哪台是哪台"),

 ("A01", "存文件那台机器内存多大", 0,
  [("8G", "m001"),
   ("16G", "m003"),
   ("32G", "m002")],
  "同上，问句里没有「NAS」，只有「存文件那台」"),

 ("H01", "我自己家里一共几台电脑", 0,
  [("两台", None),
   ("一台", None),
   ("三台", "m113")],
  "要把台式机 + 笔记本合起来数；公司会议室那台不算家里的"),

 ("S01", "我家现在的路由器是什么型号", 0,
  [("BE6500", "m005"),
   ("AX3000", "m006"),
   ("老的那台一直没换，没记型号", "m114")],
  "新旧两个型号都在库里，第三个是爸妈家那台没换过的"),

 ("P01", "我那些文件在电脑里怎么分的类", 0,
  [("项目名 / 年份-月份，两层", "m013"),
   ("年份 / 地点，两层，不按月份", "m118"),
   ("一年一个文件，放云盘", "m041")],
  "三条都是「怎么归类」，但归的是文件 / 照片 / 账"),

 ("E01", "上个月家里来过谁，还过了夜", 0,
  [("住了两晚那位", "m066"),
   ("只坐了半小时那位", "m106"),
   ("每周六都来的那几位", "m103")],
  "三条都写了「来过」，只有一条是「来过 + 过夜」；选项不写姓名身份"),

 ("F05", "我家那只猫现在多大了", 0,
  [("三岁", "m021"),
   ("两只，常年在电梯里碰到", "m125"),
   ("一台 2015 年买的，一直没卖", "m124")],
  "年龄只写在一条综合信息里；后两个是明显不同的事，这题本身没法做得更混"),

 ("A05", "我每月对账那个东西，存在什么地方", 0,
  [("云盘「财务」文件夹", "m041"),
   ("公司共享盘", "m110"),
   ("密码管理器", "m033")],
  "三个都是「某个东西放哪」，分别是记账表 / 工时表 / 密码"),

 ("H05", "我自己的文件备份是怎么做的", 0,
  [("存三份：NAS、移动硬盘、加密云盘", "m032"),
   ("装了三套服务：下载、相册、自动备份", "m009"),
   ("走版本库，本地不留", "m123")],
  "三条都跟备份沾边：一条是做法、一条是折腾史、一条是公司代码"),

 ("S05", "青禾这个项目什么时候上线", 0,
  [("11 月底", "m052"),
   ("10 月底", "m024"),
   ("明年一月", "m131")],
  "三个都是真时间：改期后 / 原计划 / 另一个项目；不写「推迟」字样"),

 ("P05", "我的衣服一般多久洗一次", 0,
  [("一周两次", "m061"),
   ("两周一次", "m116"),
   ("两月一次", "m039")],
  "三条都是真实频率，分别是衣服 / 床单 / 电费"),

 ("E05", "我那台车现在还在吗", 0,
  [("去年卖了，现在没车", "m069"),
   ("驾照考了八年，基本没开过", "m070"),
   ("那台旧单反一直没卖", "m124")],
  "极短问句，问的是「还有没有」；三个选项都跟「有没有」有关，只有一条在说车"),
]

items = []
for qid, q, ci, opts, why in QS:
    items.append({
        "id": qid, "q": q, "correct": ci, "why": why,
        "opts": [{"t": t, "m": m} for t, m in opts],
    })

# 打乱每个选项的位置，否则永远选 A 就满分（固定种子，打印版每次都一样）
import random
rnd = random.Random(20261210)
for it in items:
    order = [0, 1, 2]
    rnd.shuffle(order)
    it["correct"] = order.index(it["correct"])
    it["opts"] = [it["opts"][i] for i in order]

# 候选答案里出现的记忆原文（判分页参照用）
refs = {}
for it in items:
    for o in it["opts"]:
        if o["m"] and o["m"] in corpus and o["m"] not in refs:
            refs[o["m"]] = {"title": corpus[o["m"]]["title"], "content": corpus[o["m"]]["content"]}

DATA = json.dumps({"items": items, "refs": refs,
                   "mem": [{"id": c["id"], "title": c["title"], "content": c["content"]}
                           for c in load(os.path.join(V2, "corpus.jsonl"))]}, ensure_ascii=False)
n = sum(len(i["opts"]) for i in items)

HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>十二道题 · 每题三个答案</title>
<style>
  *{box-sizing:border-box}
  body{margin:0;background:#f7f6f1;color:#1d1d1f;font-size:16px;line-height:1.75;
       font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei","Hiragino Sans GB",sans-serif;
       -webkit-font-smoothing:antialiased}
  .wrap{max-width:820px;margin:0 auto;padding:26px 22px 90px}
  h1{font-size:29px;line-height:1.35;margin:0 0 10px;letter-spacing:-.3px}
  h2{font-size:20px;margin:34px 0 12px}
  p{margin:0 0 12px}
  .sub{color:#6b6b70;font-size:15px}
  .tabs{display:flex;gap:10px;margin:22px 0 6px;flex-wrap:wrap}
  .tab{flex:1 1 250px;border:1px solid #d9d7cf;background:#fff;border-radius:14px;padding:13px 16px;
       cursor:pointer;font-size:16px;text-align:left;font-family:inherit;color:#1d1d1f}
  .tab b{display:block;font-size:16.5px}
  .tab span{color:#6b6b70;font-size:13.5px}
  .tab.on{background:#2f5fd0;border-color:#2f5fd0;color:#fff;box-shadow:0 8px 20px rgba(47,95,208,.22)}
  .tab.on span{color:#dbe4ff}
  .card{background:#fff;border:1px solid #e6e3da;border-radius:16px;padding:20px 22px;margin:16px 0}
  .card.hint{background:#fffdf4;border-color:#efe3bd}
  .qbox{background:#fff;border:1px solid #e6e3da;border-radius:16px;padding:18px 20px;margin:14px 0}
  .qhead{font-size:17.5px;font-weight:600;margin-bottom:12px}
  .qnum{color:#2f5fd0;font-weight:700;margin-right:6px;font-variant-numeric:tabular-nums}
  .opt{display:flex;gap:12px;align-items:flex-start;width:100%;text-align:left;background:#fbfaf6;
       border:1px solid #e2dfd4;border-radius:12px;padding:12px 14px;margin:8px 0;cursor:pointer;
       font-family:inherit;font-size:15.5px;line-height:1.65;color:#26262b}
  .opt:hover{border-color:#b9c6e6;background:#f6f8fd}
  .opt .k{flex:0 0 26px;height:26px;border-radius:8px;background:#eceade;color:#55555c;font-size:14px;
          font-weight:700;display:flex;align-items:center;justify-content:center;margin-top:1px}
  .opt.on{border-color:#2f5fd0;background:#eef3ff;box-shadow:inset 0 0 0 1px #2f5fd0}
  .opt.on .k{background:#2f5fd0;color:#fff}
  .opt.right{border-color:#48a06a;background:#eef8f1}
  .opt.right .k{background:#48a06a;color:#fff}
  .opt.wrong{border-color:#d98b8b;background:#fdf0f0}
  .opt.wrong .k{background:#d98b8b;color:#fff}
  .opt .from{display:block;font-size:12.5px;color:#8a8a90;margin-top:3px}
  .opt .from.hide{display:none}
  .bar{position:sticky;top:0;z-index:5;background:rgba(247,246,241,.94);backdrop-filter:blur(6px);
       border-bottom:1px solid #e6e3da;padding:10px 0;margin:18px 0 6px;display:flex;gap:12px;align-items:center}
  .big{border:0;border-radius:12px;background:#2f5fd0;color:#fff;font-size:16px;padding:12px 22px;
       cursor:pointer;font-family:inherit;font-weight:600}
  .big.ghost{background:#fff;color:#2f5fd0;border:1px solid #c9d6f7}
  .big:disabled{background:#cfcfe0;color:#fff;cursor:default}
  .prog{font-size:14.5px;color:#6b6b70}
  .res{background:#fff;border:1px solid #e6e3da;border-radius:16px;padding:20px 22px;margin:16px 0}
  .score{display:flex;gap:12px;flex-wrap:wrap;margin:4px 0 14px}
  .box{flex:1 1 140px;background:#f9f8f3;border:1px solid #eae6da;border-radius:12px;padding:12px 14px}
  .box .n{font-size:26px;font-weight:700;line-height:1.2}
  .box .t{font-size:13px;color:#6b6b70}
  .verdict{padding:14px 16px;border-radius:12px;font-size:15px;line-height:1.7}
  .verdict.ok{background:#eaf6ee;border:1px solid #b9e0c6}
  .verdict.mid{background:#fff7e2;border:1px solid #f0dda6}
  .verdict.bad{background:#fdeeee;border:1px solid #f2c0c0}
  .hide{display:none}
  .memrow{padding:9px 0;border-bottom:1px dashed #e8e5dc;font-size:14.5px}
  .memrow:last-child{border-bottom:0}
  .memrow b{color:#55555c;font-weight:600;margin-right:6px}
  .memrow .mid{color:#8a8a90;font-size:12.5px;margin-right:6px}
  dt{font-weight:600;margin-top:12px}
  dd{margin:2px 0 0;color:#55555c;font-size:14.5px}
  @media print{
    body{background:#fff;font-size:12pt}
    .tabs,.bar,.noprint{display:none!important}
    .wrap{max-width:none;padding:0}
    .qbox{border:0;page-break-inside:avoid;padding:10pt 0}
    .opt{border:1px dashed #bbb;background:#fff;padding:8pt}
  }
</style>
</head>
<body>
<div class="wrap">

  <h1>十二道题，每题三个答案</h1>
  <p class="sub">不用背、不用打字。每题下面摆着 3 个答案，挑一个你觉得对的，点一下就行。全部点完自动出分。</p>

  <div class="tabs noprint">
    <button class="tab on" id="tabMem" onclick="showTab('mem')"><b>① 记忆原文</b><span>116 条，读一遍再来答</span></button>
    <button class="tab" id="tabQ" onclick="showTab('q')"><b>② 开始答题</b><span>12 道 × 3 个答案，2 分钟</span></button>
    <button class="tab" id="tabA" onclick="showTab('a')"><b>③ 答案与出处</b><span>每题为什么这么设，答完再看</span></button>
  </div>

  <!-- 记忆原文 -->
  <div id="v-mem">
    <div class="card hint">
      <p style="margin:0"><b>这一页不用背。</b>下面 116 条是编的生活记忆（不是真人真事），你只要读一遍，心里有个印象就行。等会儿答题时<b>只让你从 3 个答案里挑一个</b>，不需要把数字背下来，认得出就够了。</p>
    </div>
    <div class="card" id="memList"></div>
    <p style="margin:18px 0 0"><button class="big" onclick="showTab('q')">读完了，去答题 →</button></p>
  </div>

  <!-- 答题 -->
  <div id="v-q" class="hide">
    <div class="card hint">
      <p><b>先说一句实话：</b>每题三个答案<b>都不是编的</b>，全是库里别处真实出现过的话——同一个问题，答的却是别的对象、或者早就改掉的旧值。所以光看句子顺不顺眼不够，得记得哪台是哪台、哪条是新的。</p>
      <p style="margin:0"><b>瞎蒙也能对三分之一（33%）。</b>所以 12 道里对 4 道，等于没读懂。</p>
    </div>

    <div class="bar noprint">
      <span class="prog" id="prog">已选 0 / 12</span>
      <button class="big" id="btnResult" disabled onclick="showResult()">看结果</button>
      <button class="big ghost" onclick="resetAll()">重来</button>
    </div>

    <div id="qlist"></div>

    <div id="result" class="res hide"></div>

    <p class="sub noprint">这一页能直接打印：Ctrl+P，选项会变成一个个方框，用笔圈。</p>
  </div>

  <!-- 答案 -->
  <div id="v-a" class="hide">
    <div class="card hint">
      <p style="margin:0">这一页给评委看：每题的正确选项、它的记忆原文、以及另外两个为什么是坑。</p>
    </div>
    <div id="keylist"></div>
    <h2>候选答案都出自哪一条</h2>
    <div class="card" id="reflist"></div>
  </div>

</div>

<script>
const DATA = __DATA__;
const picks = {};
const K = ['A','B','C','D'];

function esc(s){ return String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }

document.getElementById('memList').innerHTML = DATA.mem.map(m =>
  '<div class="memrow"><span class="mid">' + m.id + '</span><b>' + esc(m.title) + '</b>' + esc(m.content) + '</div>'
).join('');

document.getElementById('qlist').innerHTML = DATA.items.map((it, qi) =>
  '<div class="qbox" id="qb' + qi + '">' +
    '<div class="qhead"><span class="qnum">' + (qi + 1) + '.</span>' + esc(it.q) + '</div>' +
    it.opts.map((o, oi) =>
      '<button class="opt" id="o' + qi + '_' + oi + '" onclick="pick(' + qi + ',' + oi + ')">' +
        '<span class="k">' + K[oi] + '</span>' +
        '<span>' + esc(o.t) +
          '<span class="from hide" id="f' + qi + '_' + oi + '">' + (o.m ? ('出自 ' + o.m) : '由两条记忆合起来得出的') + '</span>' +
        '</span>' +
      '</button>'
    ).join('') +
  '</div>'
).join('');

function pick(qi, oi){
  picks[qi] = oi;
  DATA.items[qi].opts.forEach((_, k) => {
    document.getElementById('o' + qi + '_' + k).classList.remove('on');
  });
  document.getElementById('o' + qi + '_' + oi).classList.add('on');
  const done = Object.keys(picks).length;
  document.getElementById('prog').textContent = '已选 ' + done + ' / 12';
  document.getElementById('btnResult').disabled = done < 12;
}

function showResult(){
  let hit = 0;
  DATA.items.forEach((it, qi) => {
    const pickIdx = picks[qi];
    const right = pickIdx === it.correct;
    if (right) hit++;
    document.getElementById('o' + qi + '_' + pickIdx).classList.add(right ? 'right' : 'wrong');
    if (!right) document.getElementById('o' + qi + '_' + it.correct).classList.add('right');
    document.getElementById('f' + qi + '_' + it.correct).classList.remove('hide');
  });
  const rate = Math.round(hit / 12 * 1000) / 10;
  const box = document.getElementById('result');
  const cls = rate >= 83.3 ? 'ok' : (rate >= 50 ? 'mid' : 'bad');
  let verdict;
  if (rate >= 83.3) verdict = '<b>' + hit + ' / 12（' + rate + '%）：读懂了。</b>说明这套题的答案在记忆里是分得开的，人可以分辨出来；机器找不到，是检索的问题，不是题的问题。';
  else if (rate >= 50) verdict = '<b>' + hit + ' / 12（' + rate + '%）：一半上下。</b>有几种可能：记忆没读全、或者某几道题的坑确实太像。看一眼错的那几道，如果连你都觉得「这两个都说得通」，那就是题要改。';
  else verdict = '<b>' + hit + ' / 12（' + rate + '%）：接近瞎蒙（33%）。</b>先别急着下结论，多半是记忆没读，或者读得太快。';
  box.className = 'res';
  box.innerHTML =
    '<div class="score">' +
      '<div class="box"><div class="n">' + hit + ' / 12</div><div class="t">答对几道</div></div>' +
      '<div class="box"><div class="n">' + rate + '%</div><div class="t">命中率（瞎蒙是 33%）</div></div>' +
      '<div class="box"><div class="n">' + (12 - hit) + '</div><div class="t">答错几道</div></div>' +
    '</div>' +
    '<div class="verdict ' + cls + '">' + verdict + '</div>' +
    '<p class="sub" style="margin:12px 0 0">错的题已经在上面标红，正确答案标绿，下面小字写着它出自哪一条记忆。</p>';
  box.scrollIntoView({behavior:'smooth', block:'start'});
}

function resetAll(){
  for (const k in picks) delete picks[k];
  document.querySelectorAll('.opt').forEach(b => b.classList.remove('on','right','wrong'));
  document.querySelectorAll('.from').forEach(s => s.classList.add('hide'));
  document.getElementById('prog').textContent = '已选 0 / 12';
  document.getElementById('btnResult').disabled = true;
  document.getElementById('result').className = 'res hide';
  window.scrollTo(0, 0);
}

/* 答案页 */
document.getElementById('keylist').innerHTML = DATA.items.map((it, qi) =>
  '<div class="card"><p style="margin:0 0 6px"><b>' + (qi + 1) + '. ' + esc(it.q) + '</b></p>' +
  '<p style="margin:0 0 6px">对的：<b style="color:#1c7a3e">' + K[it.correct] + '. ' + esc(it.opts[it.correct].t) + '</b>' +
  (it.opts[it.correct].m ? '（' + it.opts[it.correct].m + '）' : '') + '</p>' +
  '<p class="sub" style="margin:0">为什么：' + esc(it.why) + '</p></div>'
).join('');

document.getElementById('reflist').innerHTML = Object.keys(DATA.refs).map(mid =>
  '<div class="memrow"><span class="mid">' + mid + '</span><b>' + esc(DATA.refs[mid].title) + '</b>' + esc(DATA.refs[mid].content) + '</div>'
).join('');

function showTab(which){
  const map = {mem:'v-mem', q:'v-q', a:'v-a'};
  const btn = {mem:'tabMem', q:'tabQ', a:'tabA'};
  Object.keys(map).forEach(k => {
    document.getElementById(map[k]).classList.toggle('hide', k !== which);
    document.getElementById(btn[k]).classList.toggle('on', k === which);
  });
  window.scrollTo(0, 0);
}
</script>
</body>
</html>
"""

HTML = HTML.replace("__DATA__", DATA)
io.open(OUT, "w", encoding="utf-8", newline="").write(HTML)
print("写好", OUT, len(HTML), "字节；题目", len(items), "道；候选答案", n, "个")
