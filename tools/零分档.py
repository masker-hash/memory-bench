# -*- coding: utf-8 -*-
r"""零分档：那些 @1 一道没中的档，到底是「找不到」还是「压不到第一」。

为什么要单独看（2026-12-15）：
  13 档里 scope 5 道、count 3 道 @1 全灭，报分时只能写「0%」。可这两档
  在 @3 上其实是 8/8 —— 金标全在前三条里。也就是说它们不是坏题、不是库里
  没有，是**第一名被别的东西占了**。把「谁占了第一名」摊开，才知道该改问句、
  改金标、还是该去修排序。

它读两份成绩单（系统 + 基线）和语料，不连库。对每道零分题打印：
  金标名次、前三条、占位条目的身份线索（旧版本 / 别人的同类 / 长文话题）。

线索是机器按字面给的，**判不了对错**——处置结论得人看完再写。
用法：
  python tools\零分档.py --bands scope,count --k 1
  --system / --base 换成绩单，--out 写 json，--selftest 造小表自测
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

OTHER = ('爸妈', '公司', '弟弟', '爱人', '同事', '表妹', '邻居', '老人')
STALE = ('原来', '旧的', '以前', '换成了', '换成了', '退役', '旧的那台', '中间还换', '原计划', '改到')
LONG = 200


def load_jsonl(path):
    out = []
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def bigrams(s):
    s = re.sub(r'[^\u4e00-\u9fa5A-Za-z0-9]', '', s or '')
    return {s[i:i + 2] for i in range(len(s) - 1)}


def hint(gold_doc, rival_doc):
    """占位条目像什么：旧版本 / 别人的同类 / 长文话题。纯字面线索，不下结论。

    相对较短那一方算重合率——金标正文常常只有一句话，用长文当分母会把
    「同一件东西的旧版本」也算成没关系。
    """
    g = bigrams(gold_doc.get('content', ''))
    r = bigrams(rival_doc.get('content', ''))
    inter = g & r
    share = len(inter) / max(1, min(len(g), len(r))) if g and r else 0
    tags = []
    txt = (rival_doc.get('title', '') + rival_doc.get('content', ''))
    if any(w in txt for w in STALE) and len(inter) >= 2:
        tags.append('像旧版本')
    if any(w in txt for w in OTHER):
        tags.append('像别人的同类')
    if len(rival_doc.get('content', '')) >= LONG:
        tags.append('长文/话题')
    if not tags:
        tags.append('看不出同类')
    return tags, round(share, 2)


def collect(qs, corpus, sysm, basem, bands, k):
    rows = []
    for q in qs:
        if q.get('band') not in bands:
            continue
        s = sysm.get(q['id'])
        if not s:
            continue
        rank = int(s.get('rank') or 99)
        if rank <= k:
            continue
        golds = [g for g in q['gold'] if g in corpus]
        rivals = []
        for r in (s.get('top') or [])[:3]:
            if r in q['gold'] or r not in corpus:
                continue
            # 金标常常有好几条：拿「跟占位条目最像的那条金标」来比，别只拿第一条。
            best, best_share = None, -1.0
            for g in golds:
                tags, share = hint(corpus[g], corpus[r])
                if share > best_share:
                    best, best_share = tags, share
            rivals.append({'id': r, 'title': corpus[r].get('title'),
                           'tags': best or ['看不出同类'], 'share': round(best_share, 2)})
        rows.append({
            'id': q['id'], 'band': q['band'], 'q': q['q'],
            'gold': q['gold'], 'gold_titles': [corpus[g].get('title') for g in golds],
            'rank': rank, 'top': (s.get('top') or [])[:3],
            'base_rank': (basem.get(q['id']) or {}).get('rank'),
            'rivals': rivals,
            'in_top3': rank <= 3,
            'in_top5': rank <= 5,
        })
    return rows


def report(rows, k, n_all):
    out = []
    out.append('## 零分档逐题（判定线前 %d 名）' % k)
    out.append('')
    out.append('| 题 | 档 | 问句 | 金标名次 | 金标 | 占住第一的是谁 | 机器线索 | 基线名次 |')
    out.append('|---|---|---|---|---|---|---|---|')
    for r in rows:
        first = r['rivals'][0] if r['rivals'] else None
        out.append('| %s | %s | %s | %d | %s | %s | %s | %s |'
                   % (r['id'], r['band'], r['q'], r['rank'], '、'.join(r['gold']),
                      ('%s「%s」' % (first['id'], first['title'])) if first else '—',
                      '/'.join(first['tags']) if first else '—',
                      r['base_rank'] if r['base_rank'] is not None else '—'))
    out.append('')
    n = len(rows)
    t3 = sum(1 for r in rows if r['in_top3'])
    t5 = sum(1 for r in rows if r['in_top5'])
    out.append('**%d 道零分题里，%d 道金标在前三名、%d 道在前五名**（这套题一共 %d 道）。'
               % (n, t3, t5, n_all))
    out.append('')
    kind = {}
    for r in rows:
        f = r['rivals'][0]['tags'][0] if r['rivals'] else '无占位'
        kind[f] = kind.get(f, 0) + 1
    out.append('占住第一名的类型：' + '、'.join('%s %d 道' % (k2, v) for k2, v in sorted(kind.items(), key=lambda x: -x[1])))
    return '\n'.join(out)


def selftest():
    ok = 0
    g = {'id': 'g', 'title': '路由器型号', 'content': '路由器换成了 BE6500，2026 年 10 月换的，穿墙比原来好一些。'}
    r1 = {'id': 'r1', 'title': '路由器中间那代', 'content': '路由器中间还换过一次，是一台 AX6000，用了半年，最后又换了。'}
    r2 = {'id': 'r2', 'title': '爸妈家的路由器', 'content': '爸妈家还是那台老路由器，一直没换，信号只够客厅用。'}
    tags, share = hint(g, r1)
    assert '像旧版本' in tags, (tags, share)
    ok += 1
    tags2, _ = hint(g, r2)
    assert '像别人的同类' in tags2, tags2
    ok += 1
    long_doc = {'id': 'x', 'title': '账号安全', 'content': '很长的正文' * 60}
    tags3, _ = hint(g, long_doc)
    assert '长文/话题' in tags3, tags3
    ok += 1
    qs = [{'id': 'Q1', 'band': 'scope', 'q': '问句', 'gold': ['g']},
          {'id': 'Q2', 'band': 'scope', 'q': '问句2', 'gold': ['g']},
          {'id': 'Q3', 'band': 'fact', 'q': '问句3', 'gold': ['g']}]
    corpus = {'g': g, 'r1': r1, 'r2': r2}
    sysm = {'Q1': {'rank': 2, 'top': ['r1', 'g']}, 'Q2': {'rank': 1, 'top': ['g']},
            'Q3': {'rank': 2, 'top': ['r1']}}
    rows = collect(qs, corpus, sysm, {'Q1': {'rank': 1}}, ['scope'], 1)
    assert len(rows) == 1 and rows[0]['id'] == 'Q1', rows
    assert rows[0]['rivals'][0]['id'] == 'r1'
    assert rows[0]['in_top3'] is True and rows[0]['in_top5'] is True
    assert rows[0]['base_rank'] == 1
    ok += 4
    txt = report(rows, 1, 100)
    assert '金标在前三名' in txt and '1 道' in txt
    ok += 1
    print('自测通过：%d 项' % ok)


def main():
    ap = argparse.ArgumentParser(description='零分档：找不到，还是压不到第一')
    ap.add_argument('--system', default=os.path.join(ROOT, 'bench', 'results', 'rebuild_orig.json'))
    ap.add_argument('--base', default=os.path.join(ROOT, 'bench', 'results', 'baselines_100.json'))
    ap.add_argument('--baseline', default='hybrid', choices=['hybrid', 'lex', 'vec'])
    ap.add_argument('--bands', default='scope,count')
    ap.add_argument('--k', type=int, default=1)
    ap.add_argument('--out', default='')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        selftest()
        return 0
    qs = load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'questions.jsonl'))
    corpus = {d['id']: d for d in load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'corpus.jsonl'))}
    with open(a.system, encoding='utf-8') as f:
        sysm = {r['id']: r for r in (json.load(f).get('detail') or {}).get('http') or []}
    with open(a.base, encoding='utf-8') as f:
        basem = {r['id']: r for r in (json.load(f).get('detail') or {}).get(a.baseline) or []}
    bands = [b.strip() for b in a.bands.split(',') if b.strip()]
    rows = collect(qs, corpus, sysm, basem, bands, a.k)
    print(report(rows, a.k, len(qs)))
    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump({'bands': bands, 'k': a.k, 'rows': rows}, f, ensure_ascii=False, indent=1)
        print('\n已写 %s' % a.out)
    return 0


if __name__ == '__main__':
    sys.exit(main())