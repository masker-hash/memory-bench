# -*- coding: utf-8 -*-
import json, io, re, collections

CORP = r'F:\AI-WORK\记忆库\题库-外挂\bench\_发布\v2\corpus.jsonl'
docs = []
for l in io.open(CORP, encoding='utf-8'):
    l = l.strip()
    if l:
        docs.append(json.loads(l))

# 归属词：明确不是「本人/我家」的
OTHER = ['爸妈', '父亲', '母亲', '我爸', '我妈', '岳父', '岳母', '婆婆', '公公',
         '公司', '单位', '领导', '同事', '邻居', '楼上', '楼下', '房东',
         '舅舅', '姑姑', '姨妈', '表哥', '表姐', '朋友', '同学']
MINE = ['我', '我家', '我自己', '本人']

hit = collections.defaultdict(list)
for d in docs:
    txt = (d.get('title') or '') + ' ' + (d.get('content') or '')
    for w in OTHER:
        if w in txt:
            hit[w].append(d['id'])
            break

print('语料 %d 条' % len(docs))
tot = sorted({i for v in hit.values() for i in v})
print('带「别人的」归属词的条目：%d 条 %s' % (len(tot), tot))
for w, ids in sorted(hit.items(), key=lambda x: -len(x[1])):
    print('  %s: %s' % (w, ids))
