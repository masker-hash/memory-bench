# -*- coding: utf-8 -*-
# 全量应用「别人归属过滤」会不会伤别的题：看 100 题的金标里有没有落在 21 条上
import sys, json
sys.path.insert(0, r'F:\AI-WORK\记忆库\题库-外挂\bench')
import run_bench as rb

corpus = rb.load_jsonl(rb.CORPUS)
qs = rb.load_jsonl(rb.QUESTIONS)

OTHER = ['爸妈', '父亲', '母亲', '我爸', '我妈', '岳父', '岳母', '婆婆', '公公',
         '公司', '单位', '领导', '同事', '邻居', '楼上', '楼下', '房东',
         '舅舅', '姑姑', '姨妈', '表哥', '表姐', '朋友', '同学']
others = set()
for d in corpus:
    txt = (d.get('title') or '') + ' ' + (d.get('content') or '')
    if any(w in txt for w in OTHER):
        others.add(d['id'])

print('别人条目 %d 条' % len(others))
hit = [(d['id'], d['band'], d['q'], sorted(set(d.get('gold') or []) & others))
       for d in qs if set(d.get('gold') or []) & others]
print('金标里有别人条目的题：%d 道' % len(hit))
for i, b, q, g in hit:
    print('  %-5s %-8s %s -> %s' % (i, b, q, g))

# 顺便：哪些题「问的是本人」但金标是别人条目（真要过滤就会伤）
own = [h for h in hit if any(w in h[2] for w in (u'我家', u'我自己', u'我自己的'))]
print('其中「问的是本人」的：%d 道 %s' % (len(own), [h[0] for h in own]))
