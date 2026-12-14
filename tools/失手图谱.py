# -*- coding: utf-8 -*-
"""失手图谱：把 @1 / @3 / @5 三层的失手题摊开，看每道「差多少」和「为什么差」。

用法
  python tools\\失手图谱.py --run bench\\results\\gt_base.json --corpus bench\\v2\\corpus.jsonl --out bench\\results\\missmap.json
  python tools\\失手图谱.py --selftest

判两件事，都是描述性的，不设人为阈值以外的东西：
1. 差多少：名次离及格线几位。rank - 层 <= 2 记 near（一位两位之差），否则记 far。
2. 为什么：问句与金标的字面桥。算问句 2-gram 与金标 2-gram 的 Jaccard，再放到全卷 100 道的分布里取百分位。
   百分位极低说明问句里没有一个词在金标里出现过，词法通道拿不到线索，只能靠向量，
   而向量会被同域条目拉走——这类题对任何检索系统都难，不是排序策略能修的。
"""
import argparse
import io
import json
import math
import os
import sys

PUNCT = set('　 ，。、；：？！「」『』（）()【】《》…—-~·.,;:?!\'"`\n\r\t')


def load_run(path):
    with io.open(path, encoding='utf-8') as f:
        d = json.load(f)
    det = d.get('detail') or {}
    if 'http' in det:
        return d, det['http']
    raise SystemExit('成绩单里没有 detail.http：%s' % path)


def load_corpus(path):
    C = {}
    with io.open(path, encoding='utf-8') as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            o = json.loads(ln)
            C[o['id']] = (o.get('text') or o.get('content') or '')
    return C


def load_questions(path):
    Q = {}
    with io.open(path, encoding='utf-8') as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            o = json.loads(ln)
            Q[o['id']] = o
    return Q


def multihop(Q, rows):
    """带 needs 的题：几条都在前 k 名才算答全。

    needs 是出题时写下的「要答全这道题，语料里这几条都得浮上来」，但判分只认 gold，
    所以这是判分口径之外的另一条线：它量的是「答全」，@1/@3/@5 量的是「金标在不在」。
    """
    out = {'n': 0, 'rows': [], 'all1': 0, 'all3': 0, 'all5': 0}
    R = dict((r['id'], r) for r in rows)
    for qid, o in Q.items():
        nd = o.get('needs') or []
        if not nd or qid not in R:
            continue
        top = R[qid].get('top') or []
        pos = [(top.index(x) + 1) if x in top else 99 for x in nd]
        a1 = all(p <= 1 for p in pos)
        a3 = all(p <= 3 for p in pos)
        a5 = all(p <= 5 for p in pos)
        out['n'] += 1
        out['all1'] += 1 if a1 else 0
        out['all3'] += 1 if a3 else 0
        out['all5'] += 1 if a5 else 0
        out['rows'].append({'id': qid, 'band': o.get('band'), 'needs': nd,
                            'pos': pos, 'gold': o.get('gold'),
                            'gold_rank': R[qid].get('rank'), 'all5': a5, 'q': o.get('q')})
    return out


def grams(s):
    s = ''.join(ch for ch in (s or '') if ch not in PUNCT)
    return set(s[i:i + 2] for i in range(len(s) - 1))


def jac(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def pct_rank(vals, v):
    """v 在 vals 里从小到大排的百分位（0 = 最小）。"""
    if not vals:
        return 0.0
    less = sum(1 for x in vals if x < v)
    eq = sum(1 for x in vals if x == v)
    return (less + 0.5 * eq) / float(len(vals))


def classify(rank, level):
    if rank is None:
        return 'far'
    return 'near' if rank - level <= 2 else 'far'


def cover(q, gold):
    """问句的二字词有多少落在金标里。0 表示问句里没有一个二字词在金标出现过。

    不用 Jaccard：问句短、金标长，Jaccard 的分母被金标长度拖住，永远显得很小；
    cover 只除问句自己的长度，才是「词法通道有没有线索」这件事。
    """
    gq, gg = grams(q), grams(gold)
    if not gq:
        return 0.0
    return len(gq & gg) / float(len(gq))


def build(run, rows, corpus, Q=None):
    """rows: detail list；corpus: id -> 文本。返回图谱 dict。"""
    qg, gt = {}, {}
    for r in rows:
        q = r.get('q') or ''
        gold = (r.get('gold') or [None])[0]
        qg[r['id']] = cover(q, corpus.get(gold, ''))
        top1 = (r.get('top') or [None])[0]
        gt[r['id']] = sorted(grams(corpus.get(gold, '')) & grams(corpus.get(top1, '')))[:3]
    allq = list(qg.values())
    out = {'levels': {}, 'rows': []}
    for lv in (1, 3, 5):
        miss = []
        for r in rows:
            rk = r.get('rank')
            if rk and rk <= lv:
                continue
            gold = (r.get('gold') or [None])[0]
            top1 = (r.get('top') or [None])[0]
            row = {
                'id': r['id'], 'band': r.get('band'), 'level': lv, 'rank': rk,
                'gold': gold, 'top1': top1,
                'gap': (rk - lv) if rk else None,
                'kind': classify(rk, lv),
                'q_gold': round(qg[r['id']], 4),
                'q_gold_pct': round(pct_rank(allq, qg[r['id']]), 3),
                'bridge': gt[r['id']],
                'q': r.get('q'),
            }
            miss.append(row)
            out['rows'].append(row)
        out['levels']['@%d' % lv] = {
            'n': len(miss),
            'near': sum(1 for x in miss if x['kind'] == 'near'),
            'far': sum(1 for x in miss if x['kind'] == 'far'),
            'zero_bridge': sum(1 for x in miss if x['q_gold'] == 0.0),
            'ids': [x['id'] for x in miss],
        }
    if Q:
        out['multihop'] = multihop(Q, rows)
    return out


def do_report(g, run_path):
    lines = []
    lines.append('跑分文件：%s' % os.path.basename(run_path))
    for lv in ('@1', '@3', '@5'):
        s = g['levels'][lv]
        lines.append('%s 失手 %d 道（一位两位之差 %d / 根本没找到 %d，其中问句与金标零共词 %d）'
                     % (lv, s['n'], s['near'], s['far'], s['zero_bridge']))
    lines.append('')
    lines.append('%-6s %-4s %-5s %-5s %-6s %-8s %s' % ('题', '档', '层', '名次', '差', '问句覆盖', '金标与top1共享词'))
    seen = set()
    for r in g['rows']:
        key = (r['id'], r['level'])
        if key in seen:
            continue
        seen.add(key)
        lines.append('%-6s %-4s %-5s %-5s %-6s %-8.3f %s'
                     % (r['id'], r['band'] or '', '@%d' % r['level'], r['rank'],
                        r['gap'], r['q_gold'], ','.join(r['bridge']) or '-'))
    if g.get('multihop'):
        m = g['multihop']
        lines.append('')
        lines.append('带 needs 的多跳题 %d 道：@1 答全 %d / @3 答全 %d / @5 答全 %d'
                     % (m['n'], m['all1'], m['all3'], m['all5']))
        for x in m['rows']:
            lines.append('  %-5s %s → 各条名次 %s，金标名次 %s，@5 答全 %s'
                         % (x['id'], ','.join(x['needs']), ','.join(str(p) for p in x['pos']),
                            x['gold_rank'], '是' if x['all5'] else '否'))
    return '\n'.join(lines)


def do_selftest():
    ok = 0
    bad = []
    g1 = grams('路由器换成 BE6500')
    assert '路由' in g1 and '由器' in g1
    ok += 1
    assert grams('  ') == set()
    ok += 1
    assert abs(jac({'a', 'b'}, {'a', 'b'}) - 1.0) < 1e-9
    ok += 1
    assert abs(jac(set(), {'a'})) < 1e-9
    ok += 1
    assert pct_rank([1, 2, 3, 4], 1) < 0.2
    ok += 1
    assert pct_rank([1, 2, 3, 4], 4) > 0.8
    ok += 1
    assert classify(4, 3) == 'near' and classify(5, 3) == 'near'
    ok += 1
    assert classify(6, 3) == 'far' and classify(99, 5) == 'far'
    ok += 1
    assert classify(None, 5) == 'far'
    ok += 1
    corpus = {'g1': '团队约定提交信息写成类型加一句话', 't1': '公司代码有版本库本地不留备份'}
    rows = [{'id': 'Q1', 'band': 'pref', 'q': '改完代码留说明有什么讲究', 'gold': ['g1'],
             'top': ['t1', 'g1'], 'rank': 99}]
    g = build(None, rows, corpus)
    assert g['levels']['@5']['n'] == 1 and g['levels']['@5']['far'] == 1
    ok += 1
    assert g['rows'][0]['q_gold'] == 0.0
    ok += 1
    Q = {'Q1': {'id': 'Q1', 'band': 'pref', 'q': 'x', 'gold': ['g1'], 'needs': ['g1', 't1']}}
    g2 = build(None, rows, corpus, Q)
    assert g2['multihop']['n'] == 1 and g2['multihop']['all5'] == 1
    ok += 1
    assert g2['multihop']['all1'] == 0
    ok += 1
    assert g2['multihop']['rows'][0]['pos'] == [2, 1]
    ok += 1
    print('自测 %d 项全过' % ok)


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument('--run')
    ap.add_argument('--corpus', default=r'bench\v2\corpus.jsonl')
    ap.add_argument('--questions', default=r'bench\v2\questions.jsonl')
    ap.add_argument('--out')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        do_selftest()
        return
    if not a.run:
        ap.print_help()
        return
    d, rows = load_run(a.run)
    corpus = load_corpus(a.corpus)
    Q = load_questions(a.questions) if a.questions and os.path.exists(a.questions) else None
    g = build(d, rows, corpus, Q)
    g['meta'] = {'run': os.path.basename(a.run), 'corpus': len(corpus),
                 'summary': (d.get('summary') or {}).get('http')}
    txt = do_report(g, a.run)
    print(txt)
    if a.out:
        with io.open(a.out, 'w', encoding='utf-8') as f:
            json.dump(g, f, ensure_ascii=False, indent=1)
        print('\n已写 %s' % a.out)


if __name__ == '__main__':
    main()