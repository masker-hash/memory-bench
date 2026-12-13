# scope 档离线验证：客户端按归属过滤，能不能把第一名抬成金标
# 用法：python exp_owner.py <端口>   （服务是刚灌完 118 条语料的空库）
import sys, json, io, urllib.parse, collections
sys.path.insert(0, r'F:\AI-WORK\记忆库\题库-外挂\bench')
import run_bench as rb

port = sys.argv[1]
BASE = 'http://127.0.0.1:%s' % port
TOK = 'bench-local-2026'

corpus = rb.load_jsonl(rb.CORPUS)
qs = {d['id']: d for d in rb.load_jsonl(rb.QUESTIONS)}

t2i = {}
dup = collections.Counter()
for d in corpus:
    dup[d['title']] += 1
    t2i[d['title']] = d['id']
print('语料标题重复 %d 个：%s' % (sum(1 for v in dup.values() if v > 1),
                                 [k for k, v in dup.items() if v > 1]))

OTHER = ['爸妈', '父亲', '母亲', '我爸', '我妈', '岳父', '岳母', '婆婆', '公公',
         '公司', '单位', '领导', '同事', '邻居', '楼上', '楼下', '房东',
         '舅舅', '姑姑', '姨妈', '表哥', '表姐', '朋友', '同学']
others = set()
for d in corpus:
    txt = (d.get('title') or '') + ' ' + (d.get('content') or '')
    if any(w in txt for w in OTHER):
        others.add(d['id'])
print('别人归属条目 %d 条' % len(others))


def asks_own(q):
    return any(w in q for w in (u'我家', u'我自己', u'我不在家', u'我自己的', u'我自己会'))


SCOPE = ['S01', 'S02', 'S04', 'S16', 'S17']
ok_raw = ok_f = 0
rows_out = []
first_done = False
for qid in SCOPE:
    d = qs[qid]
    q = d['q']
    gold = set(d.get('gold') or [])
    url = BASE + '/v1/search?q=' + urllib.parse.quote(q) + '&k=10&scope=bench'
    r = rb.http_json(url, None, TOK, method='GET')
    items = rb._pick_results(r) or []
    if not first_done and items:
        print('\n返回条目字段：%s' % list(items[0].keys()))
        print('头一条：%s' % json.dumps(items[0], ensure_ascii=False)[:300])
        first_done = True
    ids = [t2i.get(it.get('title')) for it in items]
    ids = [i for i in ids if i]
    filt = [i for i in ids if i not in others] if asks_own(q) else ids
    first_raw = ids[0] if ids else None
    first_f = filt[0] if filt else None
    ok_raw += 1 if first_raw in gold else 0
    ok_f += 1 if first_f in gold else 0
    rows_out.append({'id': qid, 'q': q, 'gold': sorted(gold),
                       'raw': ids, 'filtered': filt,
                       'first_raw': first_raw, 'first_filtered': first_f,
                       'filtered_applied': bool(asks_own(q))})
    print('\n%s  %s' % (qid, q))
    print('  原始前十：%s' % ' '.join(ids))
    print('  过滤后  ：%s' % ' '.join(filt))
    print('  金标 %s | 原始第一 %s %s | 过滤后第一 %s %s' % (
        sorted(gold), first_raw, 'OK' if first_raw in gold else 'X',
        first_f, 'OK' if first_f in gold else 'X'))

print('\n@1：原始 %d/5，客户端按归属过滤后 %d/5' % (ok_raw, ok_f))
out = {'note': 'scope 档离线验证：客户端按「别人的条目」过滤，检索侧未改',
       'others_count': len(others), 'hit1_raw': ok_raw, 'hit1_filtered': ok_f,
       'rows': rows_out}
p = r'F:\AI-WORK\记忆库\题库-外挂\bench\results\v51_scope_owner.json'
io.open(p, 'w', encoding='utf-8').write(json.dumps(out, ensure_ascii=False, indent=1) + '\n')
print('落盘 %s' % p)
