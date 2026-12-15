// 评测器页「排序质量」那一块的守卫。
//
// 用法：node page_ndcg.js <评测器页路径>
// 通过打印 ok 并退 0；任何一条不对就打印 NO_*/BAD_* 并退 1，让 cargo test 当场红。
//
// 为什么要这一层：那块逻辑是页面 JS 里的第三份判分实现，Rust 判分器与包内 判分.py 各有一份、
// 都能互相对拍，页面这份没有。它的职责只有「照抄文件里的值、缺了就说缺」，所以这里也只测这两件事，
// 顺便测「这块有没有真的接到卡片上」——写好了却没接，等于白写。
const fs = require('fs');

const pagePath = process.argv[2];
if (!pagePath) {
  console.log('BAD_USAGE');
  process.exit(1);
}
const html = fs.readFileSync(pagePath, 'utf8');

const HEAD = '  // 2026-12-15（0.53）：排序质量这一栏只显示、不计算。';
const CARD = "  document.getElementById('myres').innerHTML =";
const a = html.indexOf(HEAD);
const b = html.indexOf(CARD);
if (a < 0) {
  console.log('NO_BLOCK：找不到排序质量那一段（注释头被改了？）');
  process.exit(1);
}
if (b < 0 || b < a) {
  console.log('NO_CARD：找不到卡片渲染那一行');
  process.exit(1);
}
if (html.indexOf('    ndcgLine+') < 0) {
  console.log('NOT_WIRED：块写好了，但没拼进卡片 HTML');
  process.exit(1);
}
// 导入处得把三个字段接下来，否则块永远是「没带」
['ndcg5:', 'bands_ndcg:', 'worst5:'].forEach((k) => {
  if (html.indexOf(k) < 0) {
    console.log('NO_META：导入结果文件时没接 ' + k);
    process.exit(1);
  }
});

const block = html.slice(a, b);
const DATA = {
  bands: {pref: '个人偏好', count: '计数与排除', scope: '实体范围', expire: '过期与时效', multi: '跨条聚合'},
};
const esc = (s) => String(s);

function render(meta) {
  const win = {RUNMETA: meta};
  const fn = new Function('DATA', 'esc', 'window', block + '\nreturn ndcgLine;');
  return fn(DATA, esc, win);
}

function fail(why, out) {
  console.log('BAD_' + why + '：' + out);
  process.exit(1);
}

// ① 文件什么都没带：必须直说没带，且不许出现任何 nDCG 数值
let out = render({});
if (!out.includes('没带「排序质量」')) fail('SAY_MISSING', out);
if (!out.includes('判分.py --out')) fail('NO_HINT', out);
if (out.includes('nDCG@5 <b>')) fail('FAKE_NUMBER', out);

// ② 三项齐全：数要照抄、分档按低到高取三档、最差五道的位次要说得对
out = render({
  ndcg5: 0.833,
  bands_ndcg: {pref: 0.9, count: 0.442, scope: 0.665, expire: 0.699},
  worst5: [
    {id: 'P08', band: 'pref', ndcg: 0.0, pos: 99},
    {id: 'HO26', band: 'count', ndcg: 0.296, pos: 2},
  ],
});
if (!out.includes('0.833')) fail('NO_VALUE', out);
if (!out.includes('不重算')) fail('NO_DISCLAIMER', out);
const order = ['计数与排除</b> 0.442', '实体范围</b> 0.665', '过期与时效</b> 0.699'];
order.forEach((s, i) => {
  if (out.indexOf(s) < 0) fail('BAND_MISSING', s);
  if (i && out.indexOf(order[i - 1]) > out.indexOf(s)) fail('BAND_ORDER', s);
});
if (out.includes('个人偏好</b> 0.900')) fail('BAND_BEST_LISTED', out);
if (!out.includes('P08') || !out.includes('前五都没进')) fail('WORST_POS99', out);
if (!out.includes('HO26') || !out.includes('金标在第 2 位')) fail('WORST_POS2', out);

// ③ 只带 ndcg5：另外两块不许凭空出现
out = render({ndcg5: 0.9});
if (!out.includes('0.900')) fail('ONLY_NDCG', out);
if (out.includes('排得最靠后的三档')) fail('BAND_INVENTED', out);
if (out.includes('排序最吃亏的五道')) fail('WORST_INVENTED', out);

console.log('ok');