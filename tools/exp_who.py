# 问句侧「谁 vs 谁」最小原型：关键词规则给 100 题分类，只在「只问本人、非对比」时过滤别人条目
# 用法：python exp_who.py <端口>   （服务是刚灌完 118 条语料的空库）
import sys, json, io, urllib.parse
from collections import Counter
sys.path.insert(0, r'F:\AI-WORK\记忆库\题库-外挂\bench')
import run_bench as rb

port = sys.argv[1]
BASE = 'http://127.0.0.1:%s' % port
TOK = 'bench-local-2026'

corpus = rb.load_jsonl(rb.CORPUS)
qs = {d['id']: d for d in rb.pick_qset(rb.load_jsonl(rb.QUESTIONS), 100)}
t2i = {d['title']: d['id'] for d in corpus}

# 21 条「别人的」条目：看语料正文里的归属词（与 tools/cnt_owner.py 同一套）
OTHER_BODY = ['爸妈', '父亲', '母亲', '我爸', '我妈', '岳父', '岳母', '婆婆', '公公',
              '公司', '单位', '领导', '同事', '邻居', '楼上', '楼下', '房东',
              '舅舅', '姑姑', '姨妈', '表哥', '表姐', '朋友', '同学']
others = set()
for d in corpus:
    txt = (d.get('title') or '') + ' ' + (d.get('content') or '')
    if any(w in txt for w in OTHER_BODY):
        others.add(d['id'])

# 问句侧的三个词表（这就是「解析器」的全部，故意做得很土，看它够不够）
OWN_Q = [u'我家', u'我自己', u'我自己的', u'我不在家', u'我手上', u'我这边',
         u'我这', u'我每月', u'我发烧', u'我的']
OTHER_Q = [u'爸妈', u'公司', u'单位', u'同事', u'同学', u'邻居', u'楼下',
           u'弟弟', u'朋友', u'别人', u'他们']
CMP_Q = [u'和', u'与', u'比', u'两边', u'一样', u'谁', u'哪', u'都', u'分别',
         u'同一天', u'同一个', u'跟']


def classify(q):
    own = any(w in q for w in OWN_Q)
    other = any(w in q for w in OTHER_Q)
    cmp_ = any(w in q for w in CMP_Q)
    if own and (other or cmp_):
        return 'compare'
    if own:
        return 'own'
    if other:
        return 'other'
    return 'unknown'


def ask(q, k=10):
    url = BASE + '/v1/search?q=' + urllib.parse.quote(q) + '&k=%d&scope=bench' % k
    r = rb.http_json(url, None, TOK, method='GET')
    items = rb._pick_results(r) or []
    return [t2i[it.get('title')] for it in items if it.get('title') in t2i]


rows = []
for qid, d in qs.items():
    q = d['q']
    gold = set(d.get('gold') or [])
    ids = ask(q)
    kind = classify(q)
    filt = [i for i in ids if i not in others] if kind == 'own' else ids
    rows.append({'id': qid, 'band': d.get('band'), 'q': q, 'kind': kind,
                 'gold': sorted(gold), 'raw': ids, 'filtered': filt})


def score(key):
    h1 = h3 = h5 = 0
    for r in rows:
        pos = next((n for n, x in enumerate(r[key], 1) if x in r['gold']), None)
        if pos == 1:
            h1 += 1
        if pos and pos <= 3:
            h3 += 1
        if pos and pos <= 5:
            h5 += 1
    return h1, h3, h5


a1, a3, a5 = score('raw')
b1, b3, b5 = score('filtered')
dist = Counter(r['kind'] for r in rows)
print('分类分布：%s' % dict(dist))
print('@1/@3/@5：基线 %d/%d/%d  →  过滤后 %d/%d/%d' % (a1, a3, a5, b1, b3, b5))

changed = []
for r in rows:
    pr = next((n for n, x in enumerate(r['raw'], 1) if x in r['gold']), None)
    pf = next((n for n, x in enumerate(r['filtered'], 1) if x in r['gold']), None)
    if pr != pf:
        changed.append((r['id'], r['band'], r['kind'], pr, pf, r['q']))
print('\n名次变了的 %d 道：' % len(changed))
for i, b, k, pr, pf, q in changed:
    print('  %-5s %-9s %-8s %s → %s   %s' % (i, b, k, pr, pf, q))

out = {'note': '问句侧「谁 vs 谁」关键词原型：只在只问本人、非对比时过滤 21 条别人条目',
       'rules': {'own': OWN_Q, 'other': OTHER_Q, 'cmp': CMP_Q},
       'dist': dict(dist), 'base': [a1, a3, a5], 'filtered': [b1, b3, b5],
       'rows': rows}
p = r'F:\AI-WORK\记忆库\题库-外挂\bench\results\v51_who_rule.json'
io.open(p, 'w', encoding='utf-8').write(json.dumps(out, ensure_ascii=False, indent=1) + '\n')
print('\n落盘 %s' % p)
