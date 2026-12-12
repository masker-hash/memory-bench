#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把题库内联进 bench.html（单文件、双击即用、不联网）。

为什么要有这一步：`file://` 页面读不了同目录的 .jsonl（浏览器不让 fetch 本地文件），
所以网页版必须把 82 条语料和 48 道题**编译进 HTML 本身**。改完题库重跑一次这个脚本就行：

    python build_page.py            # 生成/更新 bench.html
"""
from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def load(path):
    out = []
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#'):
                out.append(json.loads(line))
    return out


TPL = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>记忆检索评测尺子 · 48 题六档</title>
<style>
  :root{
    --bg:#f6f7f9; --card:#fff; --ink:#1b1f24; --sub:#5c6672; --line:#e3e7ec;
    --accent:#2b6cb0; --good:#2f855a; --bad:#c53030; --warn:#b7791f;
  }
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--ink);
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
    font-size:15px;line-height:1.65}
  header{padding:26px 20px 18px;background:#fff;border-bottom:1px solid var(--line)}
  .wrap{max-width:980px;margin:0 auto}
  h1{font-size:21px;margin:0 0 6px;letter-spacing:.2px}
  .lede{color:var(--sub);font-size:14px;margin:0}
  nav{position:sticky;top:0;z-index:5;background:rgba(255,255,255,.94);
    backdrop-filter:blur(6px);border-bottom:1px solid var(--line)}
  nav .wrap{display:flex;gap:4px;padding:8px 20px;flex-wrap:wrap}
  nav button{border:1px solid transparent;background:transparent;color:var(--sub);
    padding:6px 12px;border-radius:8px;cursor:pointer;font-size:14px}
  nav button:hover{background:#eef2f7}
  nav button.on{background:#e8f0fa;color:var(--accent);border-color:#cddff5;font-weight:600}
  main{padding:22px 20px 60px}
  .card{background:var(--card);border:1px solid var(--line);border-radius:12px;
    padding:18px 18px 16px;margin:0 0 16px}
  h2{font-size:16px;margin:0 0 10px}
  h3{font-size:14px;margin:16px 0 8px;color:var(--sub);font-weight:600}
  p{margin:8px 0}
  .muted{color:var(--sub);font-size:13px}
  .row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
  button.primary{background:var(--accent);color:#fff;border:none;padding:9px 18px;
    border-radius:9px;cursor:pointer;font-size:14px}
  button.primary:hover{background:#245b96}
  button.ghost{background:#fff;border:1px solid var(--line);padding:8px 14px;
    border-radius:9px;cursor:pointer;font-size:13px;color:var(--sub)}
  button.ghost:hover{border-color:#c7d2de;color:var(--ink)}
  table{width:100%;border-collapse:collapse;margin:10px 0 4px;font-size:13.5px}
  th,td{text-align:right;padding:7px 8px;border-bottom:1px solid var(--line)}
  th:first-child,td:first-child{text-align:left}
  th{color:var(--sub);font-weight:600;font-size:12.5px;background:#fbfcfd}
  td.num,th.num{font-variant-numeric:tabular-nums;font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
  .pill{display:inline-block;padding:1px 7px;border-radius:20px;font-size:12px;border:1px solid}
  .pill.g{color:var(--good);border-color:#c6e3d3;background:#f0f9f4}
  .pill.b{color:var(--bad);border-color:#f0c9c9;background:#fdf2f2}
  .pill.w{color:var(--warn);border-color:#eddcb5;background:#fdf8ec}
  textarea{width:100%;min-height:130px;border:1px solid var(--line);border-radius:9px;
    padding:10px;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px;
    line-height:1.5;resize:vertical}
  code,kbd{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px;
    background:#f1f4f8;padding:1px 5px;border-radius:4px}
  pre{background:#0f1720;color:#dbe4ee;padding:12px 14px;border-radius:10px;overflow:auto;
    font-size:12.5px;line-height:1.6}
  ul{margin:8px 0 8px 20px;padding:0}
  li{margin:5px 0}
  .miss{border-left:3px solid #f0c9c9;padding:6px 10px;margin:8px 0;background:#fdf7f7;border-radius:6px;font-size:13px}
  .hint{background:#f4f8fd;border:1px solid #d8e6f6;border-radius:9px;padding:10px 12px;font-size:13px;color:#2c4a6b}
  .view{display:none}
  .view.on{display:block}
  footer{color:var(--sub);font-size:12.5px;padding:0 20px 40px}
  @media (max-width:640px){
    th,td{padding:6px 4px;font-size:12.5px}
    .hide-sm{display:none}
  }
</style>
</head>
<body>
<header>
  <div class="wrap">
    <h1>记忆检索评测尺子 · 48 题六档</h1>
    <p class="lede">82 条通用生活记忆，48 道大白话问句。页面里就能跑完，不用装环境、不联网。<br>
      它量的是同一件事：<strong>用户这么问的时候，答对的那条能不能排到前面。</strong></p>
  </div>
</header>

<nav><div class="wrap">
  <button data-v="run" class="on">① 一键跑分</button>
  <button data-v="mine">② 量我的系统</button>
  <button data-v="how">③ 怎么加题</button>
  <button data-v="why">④ 为什么这么设计</button>
</div></nav>

<main class="wrap">

<!-- ===== 视图：一键跑分 ===== -->
<section class="view on" id="v-run">
  <div class="card">
    <h2>三个基线，一次跑完</h2>
    <p class="muted">词面（BM25）／纯向量（字符 n-gram 的 tf-idf 余弦）／两者融合。都不含任何模型，所以谁都能复现。</p>
    <div class="row">
      <button class="primary" id="btn-run">开始跑（约 1 秒）</button>
      <button class="ghost" id="btn-dl" style="display:none">下载这次的结果 JSON</button>
      <span class="muted" id="run-status"></span>
    </div>
  </div>
  <div id="run-out"></div>
</section>

<!-- ===== 视图：量我的系统 ===== -->
<section class="view" id="v-mine">
  <div class="card">
    <h2>你只要给出「每道题你排的前几条」</h2>
    <p>不用写服务、不用改代码。把你的系统在这 82 条语料上的检索结果导出来，按题号贴进来就行：
      每行 <code>题号,第1条id,第2条id,…</code>，或者一段 JSON <code>{"F01":["m003"],…}</code>。</p>
    <p class="muted">id 用题库里的 <code>m001</code> 这种；你系统自己的 id 也行——只要建库时把语料 id 记下来对得上。</p>
    <div class="row">
      <button class="ghost" id="btn-sample">填入示例（= 词面基线的答案）</button>
      <button class="ghost" id="btn-tpl">下载空模板</button>
      <input type="file" id="file" accept=".json,.csv,.txt" class="muted">
    </div>
    <textarea id="mine-in" placeholder="F01,m003&#10;F02,m002&#10;A01,m001&#10;…&#10;&#10;或：{&quot;F01&quot;:[&quot;m003&quot;],&quot;A01&quot;:[&quot;m001&quot;]}"></textarea>
    <div class="row" style="margin-top:10px">
      <button class="primary" id="btn-score">给我的系统打分</button>
      <span class="muted" id="mine-status"></span>
    </div>
  </div>
  <div id="mine-out"></div>
</section>

<!-- ===== 视图：怎么加题 ===== -->
<section class="view" id="v-how">
  <div class="card">
    <h2>加一道题，就三行</h2>
    <pre>{"id":"F09","band":"fact","q":"宽带能跑多少","gold":["m077"],
 "note":"答案含下载/上传两个数，容易被只提一个数的条抢走"}</pre>
    <ul>
      <li><code>q</code> 用<strong>你自己会怎么说</strong>，别写成关键词。写成「NAS 内存」就测不出任何真问题。</li>
      <li><code>gold</code> 必须指向<strong>真能回答这句话</strong>的那条。指向「讲这件事的条」是最常见的错。</li>
      <li><code>note</code> 写清这题难在哪。半年后回来看，只有这句话能救你。</li>
    </ul>
    <h3>六档是按「失败原因」分的，不是按题材</h3>
    <table>
      <thead><tr><th>档</th><th>考什么</th><th>典型翻车</th></tr></thead>
      <tbody>
        <tr><td>事实 <code>fact</code></td><td>直接问一个值</td><td>同属性的另一台设备被抬上来</td></tr>
        <tr><td>口语指代 <code>alias</code></td><td>问句里没有库里的那个词</td><td>「存文件那台机器」找不到 NAS</td></tr>
        <tr><td>长文挤压 <code>hard</code></td><td>库里有一篇同主题长文</td><td>讲这件事的长文压过答这件事的短话</td></tr>
        <tr><td>新旧值冲突 <code>superseded</code></td><td>旧值已被新值替换</td><td>新旧两条都在库，旧的排前面</td></tr>
        <tr><td>偏好 <code>pref</code></td><td>习惯、规矩</td><td>问法模糊，答案散在叙述里</td></tr>
        <tr><td>事件 <code>event</code></td><td>时间、地点、金额</td><td>问句太短（「车呢」），或答案埋在中段</td></tr>
      </tbody>
    </table>
    <p class="muted">加完题跑 <code>python run_bench.py --check</code>：它会告诉你 id 重没重、金标指没指空、哪一档漏了。</p>
  </div>
</section>

<!-- ===== 视图：为什么这么设计 ===== -->
<section class="view" id="v-why">
  <div class="card">
    <h2>为什么不是「随便出 100 道题跑个准确率」</h2>
    <p><strong>因为一个总分什么都说明不了。</strong>70% 可能是「事实题全对、口语指代全错」，也可能是反过来的——这两种情况的改法完全相反：一个要加改写层，一个要加时序裁决。</p>
    <p>所以这套题按失败原因分六档，每档 8 题，报分档表而不是总分。跑到第三档你就会发现：<strong>换排序算法几乎没用，卡住的是「问句和库里的词对不上」和「新旧值没人裁决」这两件事。</strong></p>
    <h3>三条会让数字骗人的规矩</h3>
    <ul>
      <li><strong>同一把尺子前后比。</strong>换过题库、换过金标，就别跟历史数字放一起。</li>
      <li><strong>改完等一会儿再跑。</strong>刚启动、刚跑过批量任务时缓存是冷的，延迟会假高 20%。</li>
      <li><strong>金标也会错。</strong>换金标要写清旧 id、新 id、理由，别静默改分——静默改分等于自己给自己放水。</li>
    </ul>
    <h3>这个页面和仓库里那支脚本的关系</h3>
    <p class="muted">页面是「零安装试玩版」，算法和脚本逐行对应（同样的分词、同样的 BM25 参数、同样的 FNV 哈希）。要接自己的服务、要进 CI、要跑全量，用仓库里的 <code>run_bench.py</code>，那个才是口径基准。</p>
  </div>
</section>

</main>
<footer class="wrap">
  语料与题目均为虚构设定，不含任何真实个人信息。题库：MNEMO-BENCH v1 · 82 条 / 48 题。
</footer>

<script id="data">window.__BENCH__ = __DATA__;</script>
<script id="core">
/* ================= 核心逻辑（纯函数，和 run_bench.py 一一对应） ================= */
const BANDS = ['fact','alias','hard','superseded','pref','event'];
const BAND_CN = {fact:'事实', alias:'口语指代', hard:'长文挤压',
                 superseded:'新旧值冲突', pref:'偏好', event:'事件'};
const PUNCT = /[\s，。、；：？！“”‘’（）()《》【】…—·,.;:?!"'\-]+/g;
const CJK = /[\u4e00-\u9fff]/;
const PART = /[了吗呢吧啊呀哦嘛哈]/g;
const STOP = new Set(['什么','怎么','哪个','哪些','多少','多大','多久','多长','几号','几点',
                      '时候','现在','一个','这个','那个','我们','你们','他们','可以','需要']);
const UNI_W = 0.35;

function terms(text){
  const out = [];
  const norm = String(text).toLowerCase().replace(PUNCT, ' ');
  for (const chunk of norm.split(/\s+/)){
    if (!chunk) continue;
    if (CJK.test(chunk)){
      const chars = Array.from(chunk.replace(PART, ''));
      for (const c of chars) out.push(c);
      for (let i = 0; i < chars.length - 1; i++) out.push(chars[i] + chars[i+1]);
    } else {
      out.push(chunk);
    }
  }
  return out.filter(t => t && !STOP.has(t));
}

function tw(t){ return (t.length === 1 && CJK.test(t)) ? UNI_W : 1.0; }

function tfOf(ts){
  const m = new Map();
  for (const t of ts) m.set(t, (m.get(t) || 0) + 1);
  return m;
}

/* ---- BM25 ---- */
function buildLex(docs){
  const K1 = 1.2, B = 0.75;
  const tfs = docs.map(d => tfOf(terms(d.title + ' ' + d.content)));
  const lens = tfs.map(m => { let s = 0; for (const v of m.values()) s += v; return s; });
  const avg = lens.reduce((a,b)=>a+b,0) / Math.max(1, lens.length);
  const df = new Map();
  for (const m of tfs) for (const t of m.keys()) df.set(t, (df.get(t) || 0) + 1);
  const N = docs.length;
  const idf = new Map();
  for (const [t, v] of df) idf.set(t, Math.log(1 + (N - v + 0.5) / (v + 0.5)));
  return function rank(query){
    const qt = terms(query);
    return tfs.map((tf, i) => {
      let s = 0;
      for (const t of qt){
        const f = tf.get(t);
        if (!f) continue;
        s += tw(t) * (idf.get(t) || 0) * f * (K1 + 1) /
             (f + K1 * (1 - B + B * lens[i] / (avg || 1)));
      }
      return s;
    });
  };
}

/* ---- 哈希向量（tf-idf 余弦） ---- */
const VEC_DIM = 16384;
function fnv(s){
  let h = 2166136261;
  const bytes = new TextEncoder().encode(s);
  for (const b of bytes){ h ^= b; h = Math.imul(h, 16777619) >>> 0; }
  return h >>> 0;
}
function buildVec(docs){
  const tfs = docs.map(d => tfOf(terms(d.title + ' ' + d.content)));
  const df = new Map();
  for (const m of tfs) for (const t of m.keys()) df.set(t, (df.get(t) || 0) + 1);
  const N = docs.length;
  const idf = new Map();
  for (const [t, v] of df) idf.set(t, Math.log(1 + N / (1 + v)));
  function vec(m){
    const acc = new Map();
    for (const [t, f] of m){
      const i = fnv(t) % VEC_DIM;
      acc.set(i, (acc.get(i) || 0) + tw(t) * (1 + Math.log(f)) * (idf.get(t) || 1));
    }
    let n2 = 0;
    for (const v of acc.values()) n2 += v * v;
    const n = Math.sqrt(n2) || 1;
    for (const [k, v] of acc) acc.set(k, v / n);
    return acc;
  }
  const vs = tfs.map(vec);
  return function rank(query){
    const q = vec(tfOf(terms(query)));
    const out = new Array(vs.length).fill(0);
    for (let i = 0; i < vs.length; i++){
      let s = 0;
      for (const [k, v] of q){ const w = vs[i].get(k); if (w) s += v * w; }
      out[i] = s;
    }
    return out;
  };
}

/* ---- 融合与标题加成 ---- */
function rrf(...lists){
  const out = new Array(lists[0].length).fill(0);
  for (const sc of lists){
    const order = sc.map((_, i) => i).sort((a, b) => sc[b] - sc[a]);
    order.forEach((idx, r) => { out[idx] += 1 / (60 + r + 1); });
  }
  return out;
}

function titleBoost(query, docs, scores){
  const qt = new Set(terms(query));
  return scores.map((s, i) => {
    const tt = new Set(terms(docs[i].title));
    let hit = 0;
    for (const t of qt) if (tt.has(t)) hit++;
    return s * (1 + 0.6 * hit / Math.max(1, qt.size));
  });
}

/* ---- 打分 ---- */
function evaluate(rankFn, docs, qs, k){
  const rows = [];
  for (const q of qs){
    const t0 = performance.now();
    const sc = rankFn(q.q);
    const ms = performance.now() - t0;
    const order = sc.map((_, i) => i).sort((a, b) => sc[b] - sc[a]).slice(0, k || 8);
    const ids = order.map(i => docs[i].id);
    let rank = 99;
    for (const g of q.gold){
      const p = ids.indexOf(g);
      if (p >= 0) rank = Math.min(rank, p + 1);
    }
    rows.push({id:q.id, band:q.band, q:q.q, gold:q.gold, rank:rank, top:ids.slice(0,3), ms:ms});
  }
  return rows;
}

function summarize(rows){
  const n = rows.length;
  const cnt = k => rows.filter(r => r.rank <= k).length;
  const mrr = rows.reduce((a, r) => a + (r.rank <= 5 ? 1 / r.rank : 0), 0) / Math.max(1, n);
  const bands = {};
  for (const b of BANDS){
    const sub = rows.filter(r => r.band === b);
    if (!sub.length) continue;
    bands[b] = {n: sub.length,
                hit1: sub.filter(r => r.rank === 1).length,
                hit3: sub.filter(r => r.rank <= 3).length,
                rate1: sub.filter(r => r.rank === 1).length / sub.length};
  }
  const ms = rows.map(r => r.ms).sort((a, b) => a - b);
  return {n:n, hit1:cnt(1), hit3:cnt(3), hit5:cnt(5),
          rate1:cnt(1)/n, rate3:cnt(3)/n, rate5:cnt(5)/n,
          mrr:mrr, p50: ms[Math.floor(ms.length/2)] || 0,
          bands:bands};
}
</script>

<script>
/* ================= 界面 ================= */
const DATA = window.__BENCH__;
const DOCS = DATA.corpus, QS = DATA.questions;
const lex = buildLex(DOCS), vec = buildVec(DOCS);
const hybrid = q => rrf(titleBoost(q, DOCS, lex(q)), titleBoost(q, DOCS, vec(q)));

document.querySelectorAll('nav button').forEach(b => {
  b.onclick = () => {
    document.querySelectorAll('nav button').forEach(x => x.classList.toggle('on', x === b));
    document.querySelectorAll('.view').forEach(v => v.classList.toggle('on', v.id === 'v-' + b.dataset.v));
  };
});

const pct = x => (x * 100).toFixed(1) + '%';
const pill = x => x >= 0.85 ? '<span class="pill g">' + pct(x) + '</span>'
              : x >= 0.6  ? '<span class="pill w">' + pct(x) + '</span>'
                          : '<span class="pill b">' + pct(x) + '</span>';

function summaryTable(res){
  let h = '<div class="card"><h2>总表</h2><table><thead><tr>' +
    '<th>做法</th><th class="num">@1</th><th class="num">@3</th><th class="num">@5</th>' +
    '<th class="num">MRR</th><th class="num hide-sm">每题耗时</th></tr></thead><tbody>';
  for (const [name, r] of Object.entries(res)){
    h += '<tr><td><span>' + name + '</span></td><td class="num">' + pill(r.rate1) + '</td>' +
         '<td class="num">' + pill(r.rate3) + '</td><td class="num">' + pill(r.rate5) + '</td>' +
         '<td class="num">' + r.mrr.toFixed(3) + '</td>' +
         '<td class="num hide-sm">' + r.p50.toFixed(1) + ' ms</td></tr>';
  }
  return h + '</tbody></table><p class="muted">@k = 金标落进前 k 名的题占比。@1 最有用，其余是「差不多能用」。</p></div>';
}

function bandTable(res){
  let h = '<div class="card"><h2>分档 pass@1</h2><div style="overflow:auto"><table><thead><tr><th>做法</th>' +
    BANDS.map(b => '<th class="num">' + BAND_CN[b] + '</th>').join('') + '</tr></thead><tbody>';
  for (const [name, r] of Object.entries(res)){
    h += '<tr><td><span>' + name + '</span></td>' +
      BANDS.map(b => '<td class="num">' + (r.bands[b] ? pill(r.bands[b].rate1) : '-') + '</td>').join('') +
      '</tr>';
  }
  return h + '</tbody></table></div><p class="muted">每档 8 题。看哪一列发红，就知道你的系统该改什么。</p></div>';
}

function missList(rows, limit){
  const miss = rows.filter(r => r.rank > 1).slice(0, limit || 5);
  if (!miss.length) return '';
  let h = '<div class="card"><h2>错在哪（前 ' + miss.length + ' 道）</h2>';
  for (const r of miss){
    h += '<div class="miss"><span><strong>' + r.id + '</strong> · ' + BAND_CN[r.band] + ' · ' + r.q + '</span><br>' +
         '<span class="muted">金标 <code>' + r.gold.join(' / ') + '</code>，实际前 3：<code>' + r.top.join(', ') + '</code></span></div>';
  }
  return h + '</div>';
}

function verdict(res){
  const worst = BANDS.map(b => {
    const vals = Object.values(res).map(r => r.bands[b] ? r.bands[b].rate1 : 1);
    return {b, v: Math.min(...vals)};
  }).sort((a, b) => a.v - b.v)[0];
  return '<div class="card"><h2>这张表在说什么</h2>' +
    '<p>三种做法都在 <strong>' + BAND_CN[worst.b] + '</strong> 这一档被打到 ' + pct(worst.v) +
    '。<strong>换排序算法救不回来</strong>——这一档要的是别的东西：' +
    (worst.b === 'alias' ? '把「存文件那台机器」映射到 NAS 的改写层，或者一张「主体·属性=值」的事实表。'
     : worst.b === 'superseded' ? '新旧值必须有人裁决：写入时标 supersede，检索时给当前值加权重。'
     : '先看错题本身，别急着调参。') + '</p>' +
    '<p class="muted">另外注意：融合在 @1 上并没有赢过纯词面，只在 @3/@5 上有收益——这类「零收益」的结论，比一个好看的权重更值得记下来。</p></div>';
}

/* ---- 一键跑分 ---- */
document.getElementById('btn-run').onclick = () => {
  const btn = document.getElementById('btn-run');
  btn.disabled = true;
  document.getElementById('run-status').textContent = '跑着呢…';
  setTimeout(() => {
    const res = {}, rowsBy = {};
    const t0 = performance.now();
    rowsBy['词面 BM25'] = evaluate(lex, DOCS, QS, 8);
    rowsBy['纯向量'] = evaluate(vec, DOCS, QS, 8);
    rowsBy['融合'] = evaluate(hybrid, DOCS, QS, 8);
    for (const [k, v] of Object.entries(rowsBy)) res[k] = summarize(v);
    document.getElementById('run-out').innerHTML =
      summaryTable(res) + bandTable(res) + verdict(res) + missList(rowsBy['词面 BM25'], 5);
    document.getElementById('run-status').textContent =
      '跑完 144 次检索，用了 ' + ((performance.now() - t0) / 1000).toFixed(1) + ' 秒';
    btn.disabled = false;
    btn.textContent = '再跑一次';
    window.__LAST__ = {res, rowsBy};
    document.getElementById('btn-dl').style.display = '';
  }, 30);
};

document.getElementById('btn-dl').onclick = () => {
  download('bench-web.json', JSON.stringify({at:new Date().toISOString(),
    corpus:DOCS.length, questions:QS.length, summary:window.__LAST__.res}, null, 1));
};

function download(name, text){
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([text], {type:'application/json;charset=utf-8'}));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 3000);
}

/* 打开就带 #auto 时直接跑一遍（截图、嵌入、发链接时用） */
if (location.hash.indexOf('auto') >= 0){
  document.getElementById('btn-run').click();
}

/* ---- 量我的系统 ---- */
function parseMine(text){
  text = (text || '').trim();
  if (!text) return null;
  const out = {};
  if (text[0] === '{' || text[0] === '['){
    const data = JSON.parse(text);
    if (Array.isArray(data)){
      for (const row of data) out[row.id] = (row.top || row.ids || []).map(String);
    } else {
      for (const [k, v] of Object.entries(data)){
        out[k] = (Array.isArray(v) ? v : (v && (v.top || v.ids)) || []).map(String);
      }
    }
    return out;
  }
  for (const line of text.split(/\r?\n/)){
    const parts = line.split(',').map(s => s.trim().replace(/^"|"$/g, '')).filter(Boolean);
    if (parts.length >= 2) out[parts[0]] = parts.slice(1);
  }
  return out;
}

function scoreMine(answers){
  const rows = QS.map(q => {
    const ids = (answers[q.id] || []).slice(0, 8);
    let rank = 99;
    for (const g of q.gold){
      const p = ids.indexOf(g);
      if (p >= 0) rank = Math.min(rank, p + 1);
    }
    return {id:q.id, band:q.band, q:q.q, gold:q.gold, rank:rank, top:ids.slice(0,3), ms:0};
  });
  return rows;
}

document.getElementById('btn-tpl').onclick = () => {
  const lines = QS.map(q => q.id + ',' + q.gold[0] + ',,,');
  download('bench-template.csv', lines.join('\n'));
};

document.getElementById('btn-sample').onclick = () => {
  const answers = {};
  for (const q of QS){
    const sc = lex(q.q);
    answers[q.id] = sc.map((_, i) => i).sort((a, b) => sc[b] - sc[a]).slice(0, 8).map(i => DOCS[i].id);
  }
  document.getElementById('mine-in').value = JSON.stringify(answers, null, 0);
  document.getElementById('mine-status').textContent = '已填入词面基线的答案（应当复现 79.2%）';
};

document.getElementById('file').onchange = e => {
  const f = e.target.files[0];
  if (!f) return;
  const r = new FileReader();
  r.onload = () => { document.getElementById('mine-in').value = r.result; };
  r.readAsText(f, 'utf-8');
};

document.getElementById('btn-score').onclick = () => {
  const txt = document.getElementById('mine-in').value;
  let answers;
  try { answers = parseMine(txt); }
  catch (err){ document.getElementById('mine-status').textContent = '解析失败：' + err.message; return; }
  if (!answers || !Object.keys(answers).length){
    document.getElementById('mine-status').textContent = '先贴点东西进来，或点「填入示例」。';
    return;
  }
  const missing = QS.filter(q => !answers[q.id]).length;
  const rows = scoreMine(answers);
  const res = {'我的系统': summarize(rows)};
  document.getElementById('mine-out').innerHTML =
    summaryTable(res) + bandTable(res) + missList(rows, 6) +
    '<div class="card"><p class="muted">没答的题按未命中算' + (missing ? '（这次有 ' + missing + ' 道没给）' : '') +
    '。想跟基线放一起比，就回①跑一次，两边分档表对着看。</p></div>';
  document.getElementById('mine-status').textContent = '算完了。';
};
</script>
</body>
</html>
"""


def main():
    corpus = load(os.path.join(HERE, 'corpus.jsonl'))
    questions = load(os.path.join(HERE, 'questions.jsonl'))
    data = json.dumps({'corpus': corpus, 'questions': questions},
                      ensure_ascii=False, separators=(',', ':'))
    html = TPL.replace('__DATA__', data)
    out = os.path.join(HERE, 'bench.html')
    with open(out, 'w', encoding='utf-8') as f:
        f.write(html)
    print('已生成 %s（%d 条语料 / %d 题，%.1f KB）' % (
        out, len(corpus), len(questions), len(html.encode('utf-8')) / 1024))


if __name__ == '__main__':
    main()
