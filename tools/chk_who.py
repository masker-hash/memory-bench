# -*- coding: utf-8 -*-
# 核验：被判定 own 的 18 道里，有没有金标本身是「别人的条目」（有就说明零误伤是侥幸）
import io, json
p = r'F:\AI-WORK\记忆库\题库-外挂\bench\results\v51_who_rule.json'
d = json.load(io.open(p, encoding='utf-8'))
rows = d['rows']

corpus_p = r'F:\AI-WORK\记忆库\题库-外挂\bench\_发布\v2\corpus.jsonl'
OTHER_BODY = ['爸妈', '父亲', '母亲', '我爸', '我妈', '岳父', '岳母', '婆婆', '公公',
              '公司', '单位', '领导', '同事', '邻居', '楼上', '楼下', '房东',
              '舅舅', '姑姑', '姨妈', '表哥', '表姐', '朋友', '同学']
others = set()
for l in io.open(corpus_p, encoding='utf-8'):
    l = l.strip()
    if not l:
        continue
    x = json.loads(l)
    txt = (x.get('title') or '') + ' ' + (x.get('content') or '')
    if any(w in txt for w in OTHER_BODY):
        others.add(x['id'])

own = [r for r in rows if r['kind'] == 'own']
print('own 类 %d 道：' % len(own))
bad = []
for r in own:
    g = set(r['gold'])
    hit = sorted(g & others)
    if hit:
        bad.append(r)
    print('  %-5s %-8s 金标 %-14s 含别人 %-8s  %s' % (
        r['id'], r['band'], ','.join(sorted(g)) or '-', ','.join(hit) or '-', r['q']))
print('\nown 类里金标落在别人条目上的：%d 道 %s' % (len(bad), [r['id'] for r in bad]))

# compare / other 类里，被错判成「不过滤」的有多少（应该都是该对比/问别人的）
print('\ncompare %d 道、other %d 道：' % (sum(1 for r in rows if r['kind'] == 'compare'),
                                        sum(1 for r in rows if r['kind'] == 'other')))
for r in rows:
    if r['kind'] in ('compare', 'other'):
        print('  %-5s %-8s %-8s %s' % (r['id'], r['band'], r['kind'], r['q']))
