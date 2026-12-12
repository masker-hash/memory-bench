# -*- coding: utf-8 -*-
"""把 v2 数据和新交互灌进两个页面。

改了什么：
  1. 内嵌 DATA 换成 results/page_data_v2.json（116 条语料 / 48 题 / 5 个系统）
  2. 首页加「横评 · 你和谁比」：默认只勾 标准线，可自行添加，最多 5 个，
     也能粘一个 GitHub 地址去读别人的成绩单（仓库根目录 memory-bench.json）
  3. 正文里所有 82 条 / 七个系统 / 79.2% 的旧口径改成 v2
"""
import json, os, re

B = r"F:\AI-WORK\记忆库\题库-外挂\bench"
HOME = os.path.join(B, "记忆库评测器.html")
CMP = os.path.join(B, "别人跑出来多少.html")
DATA = json.load(open(os.path.join(B, "results", "page_data_v2.json"), encoding="utf-8"))
DJ = json.dumps(DATA, ensure_ascii=False, separators=(", ", ": "))


def patch(txt, pairs, name):
    for old, new in pairs:
        if old not in txt:
            raise SystemExit(f"[{name}] 找不到这段：{old[:60]}")
        txt = txt.replace(old, new)
    return txt


# ---------------------------------------------------------------- 首页
CSS = """<style id="tgtcss">
.tgtbar{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0 4px}
.tchip{display:inline-flex;align-items:center;gap:7px;border:1px solid var(--line);background:#fff;border-radius:999px;padding:7px 14px;font-size:14px;cursor:pointer;line-height:1.2}
.tchip.on{border-color:#9db6ef;background:#eef3ff;color:#1b3f9e;font-weight:600}
.tchip i{font-style:normal;color:#aab;font-size:13px}
.tchip.on i:hover{color:#c33}
.ghrow{display:flex;gap:8px;margin:12px 0 2px;flex-wrap:wrap}
.ghrow input{flex:1;min-width:260px;padding:11px 13px;border:1px solid var(--line);border-radius:9px;font-size:14px;font-family:inherit}
.ghrow button{padding:11px 16px;border:1px solid var(--line);background:#fff;border-radius:9px;cursor:pointer;font-size:14px;font-family:inherit}
.ghrow button:hover{background:#f6f6f2}
table.cmp{width:100%;border-collapse:collapse;margin-top:14px;font-size:14px}
table.cmp th,table.cmp td{padding:10px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
table.cmp th{font-size:12.5px;color:var(--sub);font-weight:600}
table.cmp td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
table.cmp tr.me td{background:#f6f9ff}
table.cmp tr.me td:first-child{font-weight:600}
</style>"""

JS = r"""<script id="tgtjs">
/* ===== 横评：默认只跟 标准线 比；可加内置系统，也可粘 GitHub 地址读别人的成绩单；最多 5 个 ===== */
const MAXT = 5, LSKEY = 'memorybench_targets_v1';
const CUSTOM = {};
let TARGETS = ['国产嵌入模型'];
try {
  const s = JSON.parse(localStorage.getItem(LSKEY) || '[]');
  if (Array.isArray(s)) {
    const ok = s.filter(k => DATA.systems.some(x => x.key === k) || typeof k === 'string');
    if (ok.length) TARGETS = ok.slice(0, MAXT);
  }
} catch (e) {}
function tgtSave(){ try { localStorage.setItem(LSKEY, JSON.stringify(TARGETS)); } catch (e) {} }
function tgtSys(k){ return DATA.systems.find(s => s.key === k) || CUSTOM[k] || null; }
function tgtShort(s){ return (s.name || '').replace(/（.*?）/g, '').replace(/^标准线 · /, ''); }
function tgtMsg(t){ const el = document.getElementById('ghmsg'); if (el) el.innerHTML = t; }

function renderTgt(){
  const bar = document.getElementById('tgtbar');
  if (!bar) return;
  bar.innerHTML = '';
  TARGETS.forEach(k => {
    const s = tgtSys(k);
    if (!s) return;
    const b = document.createElement('span');
    b.className = 'tchip on';
    b.innerHTML = tgtShort(s) + ' <i>×</i>';
    b.title = '点 × 去掉';
    b.querySelector('i').onclick = () => {
      if (TARGETS.length <= 1) { tgtMsg('至少留一个对比对象，不然没有横评了。'); return; }
      TARGETS = TARGETS.filter(x => x !== k); tgtSave(); renderTgt(); tgtMsg('');
    };
    bar.appendChild(b);
  });
  if (TARGETS.length < MAXT) {
    DATA.systems.forEach(s => {
      if (TARGETS.includes(s.key)) return;
      const b = document.createElement('span');
      b.className = 'tchip';
      b.textContent = '＋ ' + tgtShort(s);
      b.onclick = () => { TARGETS.push(s.key); tgtSave(); renderTgt(); tgtMsg(''); };
      bar.appendChild(b);
    });
  }

  const host = document.getElementById('cmptable');
  if (!host) return;
  const me = (typeof lastResult !== 'undefined' && lastResult) ? lastResult : null;
  let rows = '';
  if (me) {
    rows += '<tr class="me"><td>你（刚跑的那次）<div class="note" style="margin:2px 0 0">' + me.n +
            ' 道真题' + (me.negN ? ' · 假题拒答 ' + (me.negN - me.negAnswered) + '/' + me.negN : '') +
            '</div></td><td class="num">' + me.rate + '%</td><td class="num">—</td><td class="num">' +
            (me.negN ? (me.negAnswered === 0 ? '满分' : (me.negN - me.negAnswered) + '/' + me.negN) : '未测') + '</td></tr>';
  } else {
    rows += '<tr class="me"><td>你<div class="note" style="margin:2px 0 0">还没跑。上面选一条路跑完，这一行会自动出现。</div></td>' +
            '<td class="num">—</td><td class="num">—</td><td class="num">—</td></tr>';
  }
  TARGETS.forEach(k => {
    const s = tgtSys(k);
    if (!s) return;
    const d = me ? (me.rate - s.at1) : null;
    const dTxt = d === null ? '—' : (d >= 0 ? '+' : '') + Number(d).toFixed(1) + ' 个百分点';
    rows += '<tr><td>' + s.name + (k === '国产嵌入模型' ? '<div class="note" style="margin:2px 0 0">标准线</div>' : '') +
            (s.gh ? '<div class="note" style="margin:2px 0 0">' + s.gh + '</div>' : '') +
            '</td><td class="num">' + s.at1 + '%</td><td class="num">' + dTxt + '</td><td class="num">' +
            (s.hard || '—') + '</td></tr>';
  });
  host.innerHTML = '<table class="cmp"><thead><tr><th>对比对象</th><th style="text-align:right">第一名命中</th>' +
                   '<th style="text-align:right">和你差</th><th style="text-align:right">12 道假题仍给答案</th></tr></thead><tbody>' +
                   rows + '</tbody></table>' +
                   (TARGETS.length > 1 ? '' : '<div class="note">现在只跟标准线 <b>' + (tgtSys(TARGETS[0]) ? tgtSys(TARGETS[0]).name : '') +
                    '</b> 比。想加别的，点上面的「＋」，或粘一个 GitHub 地址。</div>');
}

async function addByGithub(){
  const el = document.getElementById('ghurl');
  const raw = (el && el.value || '').trim();
  if (!raw) { tgtMsg('先粘一个地址进来，比如 <code>github.com/用户名/仓库名</code>。'); return; }
  const m = raw.match(/(?:github\.com\/)?([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+)/);
  if (!m) { tgtMsg('这个不像 GitHub 地址。形如 <code>github.com/用户名/仓库名</code>。'); return; }
  const owner = m[1], repo = m[2].replace(/\.git$/, '');
  if (TARGETS.length >= MAXT) { tgtMsg('已经 5 个了，先去掉一个再加。'); return; }
  tgtMsg('正在去 ' + owner + '/' + repo + ' 找成绩单…');
  const urls = [
    'https://raw.githubusercontent.com/' + owner + '/' + repo + '/HEAD/memory-bench.json',
    'https://raw.githubusercontent.com/' + owner + '/' + repo + '/main/memory-bench.json',
    'https://cdn.jsdelivr.net/gh/' + owner + '/' + repo + '@main/memory-bench.json'
  ];
  for (const u of urls) {
    try {
      const r = await fetch(u, { cache: 'no-store' });
      if (!r.ok) continue;
      const j = await r.json();
      if (typeof j.at1 !== 'number') throw new Error('not a result');
      const key = 'gh:' + owner + '/' + repo;
      CUSTOM[key] = { key: key, name: j.name || (owner + '/' + repo), at1: j.at1, at3: j.at3, at5: j.at5,
                      hard: j.hard || '—', note: j.note || '', gh: 'github.com/' + owner + '/' + repo };
      if (!TARGETS.includes(key)) TARGETS.push(key);
      tgtSave(); renderTgt();
      tgtMsg('已加入 <b>' + CUSTOM[key].name + '</b>（' + j.at1 + '%）。');
      return;
    } catch (e) {}
  }
  tgtMsg('这个仓库里没找到成绩单 <code>memory-bench.json</code>。让它先跑一遍题库——首页「交给 AI 的包」能让它跑完并生成这个文件，把文件提交到仓库根目录，再回来加。');
}
</script>"""

html = open(HOME, encoding="utf-8").read()

html = re.sub(r'const DATA = \{.*?\};\n', 'const DATA = ' + DJ + ';\n', html, count=1)

html = patch(html, [
    ("这 82 条语料灌进你的库", "这 116 条语料灌进你的库"),
    ("下载 82 条语料（要先灌进你的库）", "下载 116 条语料（要先灌进你的库）"),
    ("<b>79.2%</b>（48 道真题里第一名命中 38 道，国产嵌入模型3-Embedding-0.6B 本机跑）",
     "<b>83.3%</b>（48 道真题里第一名命中 40 道，国产嵌入模型3-Embedding-0.6B 本机跑）"),
    ("说明 + 82 条语料 + 60 道题", "说明 + 116 条语料 + 60 道题"),
    ("AGENT.md + 82 条语料 + 60 道题", "AGENT.md + 116 条语料 + 60 道题"),
    ("七个系统跑同一套题：<b>56.2% 到 83.3%</b>，标准线 79.2%。其中有四对互相<b>分不出高下</b>。",
     "五个系统跑同一套题：<b>54.2% 到 83.3%</b>，标准线 83.3%。中间几名互相<b>分不出高下</b>。"),
    ("生成时间 2026-12-10 14:11 ｜ 语料 82 条", "生成时间 2026-12-10 15:40 ｜ 语料 116 条"),
], "首页")

html = html.replace("</style>", CSS + "\n</style>", 1)

ANCHOR = '<div id="myres"></div>'
CMDCARD = '''<div id="myres"></div>
<div class="card" id="cmpcard" style="margin-top:18px">
  <div class="lab">横评 · 你和谁比</div>
  <div style="font-size:16px;margin:6px 0 2px"><b>默认只跟 标准线（标准线）比。</b>想加别的，点一下加进来，最多 5 个。</div>
  <div class="tgtbar" id="tgtbar"></div>
  <div class="ghrow">
    <input id="ghurl" placeholder="粘一个 GitHub 地址，比如 github.com/用户名/仓库名" spellcheck="false">
    <button onclick="addByGithub()">加这个库的成绩</button>
  </div>
  <div class="note" id="ghmsg">它会去那个仓库根目录找成绩单 <code>memory-bench.json</code>；找不到就说明它还没跑过这套题。</div>
  <div id="cmptable"></div>
</div>'''
assert ANCHOR in html
html = html.replace(ANCHOR, CMDCARD, 1)

# 注入脚本：接在最后一个 <script> 之后（前面还有一个 type="text/plain" 的 AGENT.md 块）
i = html.rindex("</script>")
html = html[:i + 9] + "\n" + JS + "\n<script>\nconst _score0 = score;\nscore = function(t){ _score0(t); renderTgt(); };\nrenderTgt();\n</script>" + html[i + 9:]

open(HOME, "w", encoding="utf-8").write(html)
print("首页 OK", len(html))

# ---------------------------------------------------------------- 横评页
c = open(CMP, encoding="utf-8").read()
c = re.sub(r'const DATA = \{.*?\};\n', 'const DATA = ' + DJ + ';\n', c, count=1)
c = patch(c, [
    ("同一套 82 条语料、60 道题，七个系统各跑一遍。",
     "同一套 116 条语料、60 道题，五个系统各跑一遍。想看其中某几个，回首页在「横评 · 你和谁比」里挑。"),
    ("82 条虚构的日常记忆", "116 条虚构的日常记忆"),
    ("概率小于 0.05 才算「真的有差别」。六对里只有两对达到，而且都是拿最高的系统去比最低的那个。中间几名之间，谁也说服不了谁。48 道题的分辨力只有 ±11 个百分点，前几名差 2–6 道题，硬排会排出不存在的次序。",
     "概率小于 0.05 才算「真的有差别」。这里每一对里，只有 标准线 去打别人那几对够得上；其余中间几名互相之间，谁也说服不了谁。48 道题的分辨力只有 ±11 个百分点，前几名差 2–6 道题，硬排会排出不存在的次序。"),
    ("只比标准线高 ' + (bestSys.at1-std.at1).toFixed(1) + ' 个百分点 = ' + (bestSys.hit-std.hit) + ' 道题，统计上看不出差别。",
     "比标准线' + (bestSys.at1>=std.at1?'高 ':'低 ') + Math.abs(bestSys.at1-std.at1).toFixed(1) + ' 个百分点 = ' + Math.abs(bestSys.hit-std.hit) + ' 道题。"),
], "横评页")
open(CMP, "w", encoding="utf-8").write(c)
print("横评页 OK", len(c))
