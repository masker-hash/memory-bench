# hold-out 检验：同一套「谁 vs 谁」规则，用在没参与调规则的 19 道留出题上
# 用法：python exp_hold.py <端口>   （服务是刚灌完 118 条语料的空库）
import sys, json, io, urllib.parse
sys.path.insert(0, r'F:\AI-WORK\记忆库\题库-外挂\bench')
import run_bench as rb

port = sys.argv[1]
BASE = 'http://127.0.0.1:%s' % port
TOK = 'bench-local-2026'
ROOT = r'F:\AI-WORK\记忆库\题库-外挂'

corpus = rb.load_jsonl(rb.CORPUS)
t2i = {d['title']: d['id'] for d in corpus}
qs = [json.loads(l) for l in io.open(ROOT + r'\bench\results\holdout_used.jsonl', encoding='utf-8') if l.strip()]

OTHER_BODY = ['爸妈', '父亲', '母亲', '我爸', '我妈', '岳父', '岳母', '婆婆', '公公',
              '公司', '单位', '领导', '同事', '邻居', '楼上', '楼下', '房东',
              '舅舅', '姑姑', '姨妈', '表哥', '表姐', '朋友', '同学']
others = set()
for d in corpus:
    txt = (d.get('title') or '') + ' ' + (d.get('content') or '')
    if any(w in txt for w in OTHER_BODY):
        others.add(d['id'])

# 与 exp_who.py 完全同一套词表（没为 hold-out 改一个字）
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


rows = []
for d in qs:
    q, gold = d['q'], set(d.get('gold') or [])
    url = BASE + '/v1/search?q=' + urllib.parse.quote(q) + '&k=10&scope=bench'
    r = rb.http_json(url, None, TOK, method='GET')
    items = rb._pick_results(r) or []
    ids = [t2i[it.get('title')] for it in items if it.get('title') in t2i]
    kind = classify(q)
    filt = [i for i in ids if i not in others] if kind == 'own' else ids
    rows.append({'id': d['id'], 'band': d.get('band'), 'q': q, 'kind': kind,
                 'gold': sorted(gold), 'raw': ids, 'filtered': filt})

hav = [r for r in rows if r['gold'] or r['band'] != 'absent']


def score(rs, key):
    h1 = h3 = h5 = 0
    for r in rs:
        if r['band'] == 'absent':
            continue
        pos = next((n for n, x in enumerate(r[key], 1) if x in r['gold']), None)
        h1 += 1 if pos == 1 else 0
        h3 += 1 if pos and pos <= 3 else 0
        h5 += 1 if pos and pos <= 5 else 0
    return h1, h3, h5


n_real = sum(1 for r in rows if r['band'] != 'absent')
a = score(rows, 'raw')
b = score(rows, 'filtered')
from collections import Counter
print('hold-out %d 道（真题 %d + 假题 %d），分类 %s' % (
    len(rows), n_real, len(rows) - n_real, dict(Counter(r['kind'] for r in rows))))
print('真题 @1/@3/@5：基线 %d/%d/%d  →  过滤后 %d/%d/%d  （共 %d 道）' % (
    a[0], a[1], a[2], b[0], b[1], b[2], n_real))
touched = [r for r in rows if r['kind'] == 'own']
print('规则真正触发（own）的：%d 道 %s' % (len(touched), [r['id'] for r in touched]))
for r in rows:
    pr = next((n for n, x in enumerate(r['raw'], 1) if x in r['gold']), None)
    pf = next((n for n, x in enumerate(r['filtered'], 1) if x in r['gold']), None)
    mark = '  ' if pr == pf else '**'
    print('%s%-5s %-8s %-8s 金标 %-10s 名次 %s → %s   %s' % (
        mark, r['id'], r['band'], r['kind'], ','.join(r['gold']) or '-', pr, pf, r['q']))

out = {'note': 'hold-out 检验：与 exp_who.py 同一套词表，未为留出题改动；19 道中 11 道真题',
       'dist': dict(Counter(r['kind'] for r in rows)),
       'base': list(a), 'filtered': list(b), 'rows': rows}
p = ROOT + r'\bench\results\v51_who_holdout.json'
io.open(p, 'w', encoding='utf-8').write(json.dumps(out, ensure_ascii=False, indent=1) + '\n')
print('\n落盘 %s' % p)
