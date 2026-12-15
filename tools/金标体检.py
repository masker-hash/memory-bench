# -*- coding: utf-8 -*-
"""金标体检：时间词与金标是否自相矛盾。

题库里有一类容易错的金标：问句带「早先 / 原来 / 以前」这类指向旧版本的词，金标却给了
「当前那一条」；反过来问「现在」的题给了旧条目。单看一道题很难发现，把同一批题放在一起
看就明显了——**同一件东西，一道问旧、一道问新，金标却是同一条**，这不可能两边都对。

这个脚本只做一件事：把「一旧一新、金标有交集」的题对挑出来，交给人判。
它不判对错、不改题——改题要换指纹，那是另一件事。

词表刻意收窄：「之前」在「抽血之前」「买贵东西之前」里是动作的时间，不是版本；「旧」在
「旧单反」里是名字的一部分。这两类会造出大量假警报，所以不算时间词。同时含新旧两边的题
（「现在几点扫，原来定的是几点」）本身就是对比题，也不报。

用法：
  python tools\\金标体检.py
  python tools\\金标体检.py --out bench\\results\\gold_audit.json
  python tools\\金标体检.py --selftest
"""
import argparse
import io
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEF_Q = os.path.join(ROOT, 'bench', 'v2', 'questions.jsonl')
DEF_C = os.path.join(ROOT, 'bench', 'v2', 'corpus.jsonl')

OLD = ['早先', '原来', '原先', '以前', '当初', '最早']
NEW = ['现在', '目前', '如今', '最新']


def load_jsonl(p):
    return [json.loads(l) for l in io.open(p, encoding='utf-8') if l.strip()]


def marks(q):
    """(旧词, 新词)。两边都有 = 对比题，不参与配对。"""
    o = [w for w in OLD if w in q]
    n = [w for w in NEW if w in q]
    return o, n


def build(qs, corpus):
    """分三堆：
    对比题（同时含新旧、且金标不止一条）跳过——它本来就要两条才能答；
    问旧物（含旧词、金标只有一条）与纯问现状（只含新词）配对，金标相交就报。
    「早先那台现在还挂着用吗」这种句子两边都有词，但它只问一件事，属于问旧物。
    """
    title = dict((c['id'], c.get('title', '')) for c in corpus)
    olds, news = [], []
    skipped = []
    for q in qs:
        o, n = marks(q['q'])
        if o and n and len(q['gold']) > 1:
            skipped.append({'id': q['id'], 'why': '同时含新旧且金标多条，是对比题'})
            continue
        if o:
            olds.append(q)
        elif n:
            news.append(q)
    pairs = []
    for a in olds:
        for b in news:
            both = sorted(set(a['gold']) & set(b['gold']))
            if both:
                pairs.append({
                    'old': a['id'], 'old_q': a['q'], 'old_gold': a['gold'],
                    'new': b['id'], 'new_q': b['q'], 'new_gold': b['gold'],
                    'share': both,
                    'share_titles': [title.get(x, '') for x in both],
                })
    return {'pairs': pairs, 'skipped': skipped,
            'n_old': len(olds), 'n_new': len(news), 'n_total': len(qs)}


def show(res):
    print('题 %d 道：旧类 %d、新类 %d；对比题（同时含新旧）跳过 %d 道'
          % (res['n_total'], res['n_old'], res['n_new'], len(res['skipped'])))
    print('')
    if not res['pairs']:
        print('没有「一旧一新共用同一金标」的题对。')
        return 0
    print('可疑 %d 对：' % len(res['pairs']))
    for p in res['pairs']:
        print('')
        print('  %s 旧：%s' % (p['old'], p['old_q']))
        print('  %s 新：%s' % (p['new'], p['new_q']))
        print('  共用金标：%s（%s）' % ('、'.join(p['share']), '；'.join(p['share_titles'])))
        print('  → 同一件东西不可能「早先那台」和「现在这台」是同一条，两边至少有一边的金标口径过宽。')
    print('')
    print('这是清单不是判决：要人判。判完把结论写进 bench\\results\\gold_audit.json。')
    return 0


def selftest():
    ok = 0
    total = 0

    def case(name, cond):
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
            print('  [OK] %s' % name)
        else:
            print('  [错] %s' % name)

    case('「早先」算旧', marks('早先那台路由器现在还挂着用吗')[0] == ['早先'])
    case('「之前」不算旧（动作时间）', marks('抽血之前能不能喝水')[0] == [])
    case('「旧单反」不算旧（名字的一部分）', marks('旧单反和驾照哪样先办的')[0] == [])
    case('「现在」算新', marks('我家现在的路由器是什么型号')[1] == ['现在'])
    case('同时含新旧两边都非空', marks('扫地机现在几点扫，原来定的是几点')[0] != []
         and marks('扫地机现在几点扫，原来定的是几点')[1] != [])

    corpus = [{'id': 'm1', 'title': '路由器型号'}, {'id': 'm2', 'title': '旧路由器退役'}]
    qs = [
        {'id': 'S1', 'q': '我家现在的路由器是什么型号', 'gold': ['m1']},
        {'id': 'X1', 'q': '早先那台路由器现在还挂着用吗', 'gold': ['m1']},
        {'id': 'S2', 'q': '我现在用的手机内存多大', 'gold': ['m3']},
        {'id': 'C1', 'q': '扫地机现在几点扫，原来定的是几点', 'gold': ['m1', 'm2']},
    ]
    res = build(qs, corpus)
    case('抓到 S1×X1 一对', len(res['pairs']) == 1)
    case('共用金标是 m1', res['pairs'][0]['share'] == ['m1'])
    case('金标标题带过来', res['pairs'][0]['share_titles'] == ['路由器型号'])
    case('同时含新旧但金标多条 = 对比题，跳过',
         any(s['id'] == 'C1' for s in build(qs, corpus)['skipped']))
    case('无交集不报', all(p['share'] for p in res['pairs']))

    res2 = build([{'id': 'A', 'q': '早先那个', 'gold': ['m9']},
                  {'id': 'B', 'q': '现在那个', 'gold': ['m8']}], corpus)
    case('金标不同不乱报', res2['pairs'] == [])

    print('')
    if ok == total:
        print('金标体检.py 自测 %d 项通过' % total)
        return 0
    print('金标体检.py 自测 %d 项里 %d 项通过' % (total, ok))
    return 1


def main():
    ap = argparse.ArgumentParser(description='挑出「一旧一新共用同一金标」的题对，交给人判')
    ap.add_argument('--questions', default=DEF_Q)
    ap.add_argument('--corpus', default=DEF_C)
    ap.add_argument('--out', default='')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    for p in (a.questions, a.corpus):
        if not os.path.exists(p):
            print('找不到：%s' % p)
            return 1
    res = build(load_jsonl(a.questions), load_jsonl(a.corpus))
    if a.out:
        res['at'] = '2026-12-16'
        json.dump(res, io.open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('已写 %s' % a.out)
    return show(res)


if __name__ == '__main__':
    raise SystemExit(main())