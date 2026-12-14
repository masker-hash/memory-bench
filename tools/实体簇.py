# -*- coding: utf-8 -*-
r"""实体簇：分是按「同一件东西」成块丢的，还是零散丢的？

为什么要有它（2026-12-15）：
  前面按 band 看（alias / time / count …），也逐题看过失手。但**同一件东西会被好几道题问**：
  路由器就有 6 道（型号、穿墙、两边换没换、旧的还用不用、搬家到换路由隔多久……）。
  如果某条记忆写得含混、或者同类条目互相挤，丢分会**整簇一起丢**，而不是一道一道丢。
  按 band 看不出这件事——band 是「问什么类型的问题」，簇是「关于哪件东西」。

做法：
  把每道题的证据集（gold ∪ needs）当顶点，共享任一条目的题连成一簇（并查集）。
  每簇报：题数、@1、失手几道、失手时抢第一的是**簇内条目还是簇外条目**。
    - 内抢多 → 这件东西的几条记忆互相挤，重写条目、拉开区分度能救；
    - 外抢多 → 是别的条目闯进来，改这件东西没用。

用法：
  python tools\实体簇.py --run bench\results\v52_114.json
  python tools\实体簇.py --md
  python tools\实体簇.py --selftest
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def load_jsonl(p):
    with open(p, encoding='utf-8') as f:
        return [json.loads(l) for l in f if l.strip()]


def load(p):
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def entries(q):
    return list(q.get('gold') or []) + list(q.get('needs') or [])


def clusters(qs):
    """并查集：共享任一条目（含 needs）的题归为一簇。纯函数。"""
    par = {}

    def find(x):
        par.setdefault(x, x)
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    def uni(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            par[ra] = rb

    for q in qs:
        es = entries(q)
        if not es:
            find('q:' + q['id'])
            continue
        for e in es:
            find('e:' + e)
        for e in es[1:]:
            uni('e:' + es[0], 'e:' + e)
        find('q:' + q['id'])
        uni('q:' + q['id'], 'e:' + es[0])

    groups = {}
    for q in qs:
        groups.setdefault(find('q:' + q['id']), []).append(q)
    return list(groups.values())


def stats(qs, rank, top1, title):
    """每簇统计。纯函数：rank/top1/title 都是外部给好的字典。"""
    out = []
    for grp in clusters(qs):
        es = sorted({e for q in grp for e in entries(q)})
        esset = set(es)
        hit = [q['id'] for q in grp if rank.get(q['id']) == 1]
        miss = [q['id'] for q in grp if rank.get(q['id']) != 1]
        inside, outside = [], []
        for qid in miss:
            w = top1.get(qid)
            if w is None:
                continue
            (inside if w in esset else outside).append((qid, w))
        out.append({
            'n': len(grp),
            'hit': len(hit),
            'ids': [q['id'] for q in grp],
            'miss': miss,
            'entries': es,
            'inside': inside,
            'outside': outside,
        })
    out.sort(key=lambda c: (-c['n'], c['hit'] / c['n']))
    return out


def main():
    ap = argparse.ArgumentParser(description='实体簇：按「同一件东西」聚合看丢分')
    ap.add_argument('--run', default=os.path.join(ROOT, 'bench', 'results', 'v52_114.json'))
    ap.add_argument('--md', action='store_true')
    ap.add_argument('--out', default='', help='把簇统计写成 json，给台账当复算源')
    ap.add_argument('--split-out', default='', help='把「大簇 vs 零散小簇」两组另写一份，给台账当第二个复算源')
    ap.add_argument('--min', type=int, default=2, help='只列题数 ≥ 这个数的簇（默认 2）')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()

    qs = load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'questions.jsonl'))
    corpus = load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'corpus.jsonl'))
    title = {c['id']: c.get('title', '') for c in corpus}
    run = load(a.run)
    rows = [r for r in run['detail']['http'] if r.get('band') != 'absent']
    rank = {r['id']: int(r.get('rank') or 99) for r in rows}
    top1 = {r['id']: (r.get('top') or [None])[0] for r in rows}

    cs = stats(qs, rank, top1, title)
    tot_miss = sum(len(c['miss']) for c in cs)
    tot_in = sum(len(c['inside']) for c in cs)
    tot_out = sum(len(c['outside']) for c in cs)
    print('=== %d 道题分成 %d 簇 ===' % (len(qs), len(cs)))
    print('失手 %d 道：被**同簇条目**抢第一的 %d 道，被簇外条目抢的 %d 道'
          % (tot_miss, tot_in, tot_out))
    print('')
    print('%-4s %-6s %-6s %-6s %s' % ('题数', '@1', '内抢', '外抢', '簇内条目'))
    for c in cs:
        if c['n'] < a.min:
            continue
        print('%-4d %-6s %-6d %-6d %s'
              % (c['n'], '%d/%d' % (c['hit'], c['n']), len(c['inside']), len(c['outside']),
                 '、'.join('%s %s' % (e, title.get(e, '')) for e in c['entries'][:8])))
        for qid, w in c['inside']:
            print('        %s 被同簇的 %s %s 抢走' % (qid, w, title.get(w, '')))
        for qid, w in c['outside']:
            print('        %s 被簇外的 %s %s 抢走' % (qid, w, title.get(w, '')))

    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump({'run': os.path.basename(a.run),
                       'totals': {'questions': len(qs), 'clusters': len(cs),
                                  'miss': tot_miss, 'inside': tot_in, 'outside': tot_out},
                       'clusters': [{'n': c['n'], 'hit': c['hit'], 'ids': c['ids'],
                                     'entries': c['entries'],
                                     'inside': [[q, w] for q, w in c['inside']],
                                     'outside': [[q, w] for q, w in c['outside']]}
                                    for c in cs]},
                      f, ensure_ascii=False, indent=1)
        print('')
        print('已写 %s' % a.out)

    if a.split_out:
        big = [c for c in cs if c['n'] >= 4]
        small = [c for c in cs if c['n'] < 4]
        with open(a.split_out, 'w', encoding='utf-8') as f:
            json.dump({'run': os.path.basename(a.run), 'threshold': 4,
                       'big': {'clusters': len(big), 'questions': sum(c['n'] for c in big),
                               'hit': sum(c['hit'] for c in big)},
                       'small': {'clusters': len(small), 'questions': sum(c['n'] for c in small),
                                 'hit': sum(c['hit'] for c in small)}},
                      f, ensure_ascii=False, indent=1)
        print('已写 %s' % a.split_out)

    if a.md:
        print('')
        print('| 题数 | @1 | 失手 | 内抢 | 外抢 | 簇内条目 |')
        print('|---|---|---|---|---|---|')
        for c in cs:
            if c['n'] < a.min:
                continue
            print('| %d | %d/%d | %s | %d | %d | %s |'
                  % (c['n'], c['hit'], c['n'], '、'.join(c['miss']) or '—',
                     len(c['inside']), len(c['outside']),
                     '、'.join(c['entries'])))
    return 0


def selftest():
    ok = True
    qs = [
        {'id': 'Q1', 'gold': ['m1']},
        {'id': 'Q2', 'gold': ['m1']},
        {'id': 'Q3', 'gold': ['m2'], 'needs': ['m1', 'm2']},   # 与 Q1/Q2 同簇（共享 m1）
        {'id': 'Q4', 'gold': ['m9']},                          # 自己一簇
    ]
    cs = clusters(qs)
    sizes = sorted(len(g) for g in cs)
    if sizes != [1, 3]:
        print('  [错] 该分两簇、大小 1 与 3：%s' % sizes)
        ok = False
    rank = {'Q1': 1, 'Q2': 3, 'Q3': 1, 'Q4': 1}
    top1 = {'Q1': 'm1', 'Q2': 'm2', 'Q3': 'm1', 'Q4': 'm9'}
    st = stats(qs, rank, top1, {})
    big = [c for c in st if c['n'] == 3][0]
    if big['hit'] != 2 or big['miss'] != ['Q2']:
        print('  [错] 大簇该 2 中、失 Q2：%s' % big)
        ok = False
    if len(big['outside']) != 0 or len(big['inside']) != 1:
        print('  [错] Q2 被同簇 m2 抢，该记内抢 1：%s / %s' % (big['inside'], big['outside']))
        ok = False
    rank2 = {'Q1': 1, 'Q2': 3, 'Q3': 1, 'Q4': 1}
    top12 = {'Q1': 'm1', 'Q2': 'm9', 'Q3': 'm1', 'Q4': 'm9'}
    st2 = stats(qs, rank2, top12, {})
    big2 = [c for c in st2 if c['n'] == 3][0]
    if len(big2['outside']) != 1:
        print('  [错] Q2 被簇外 m9 抢，该记外抢 1：%s' % big2['outside'])
        ok = False
    print('  自测%s' % ('通过' if ok else '不通过'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main() or 0)