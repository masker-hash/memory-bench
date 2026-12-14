# -*- coding: utf-8 -*-
r"""改写稳定：同一件事换个问法，答案还对不对？

为什么要有它（2026-12-15）：
  前面量了「换库会飘几道」「差几道算真差」「规模放大掉多少」，全都在**原题面**上。
  可真实用户不会照着我们写的问句问——他会说「家里那个存东西的机器」而不是「存文件那台机器」。
  如果换个说法就掉十道，那这套卷子量的是「措辞匹配」，不是「记忆」。

  28 条改写（覆盖 13 档），每条两道规格：**弱改写**（只换同义词或语序）、**强改写**（换整套说法）。
  两种分开报——弱改写都保不住，说明连词形依赖都过重。

用法：
  python tools\改写稳定.py --base http://127.0.0.1:7822 --token <t> ^
      --probe bench\results\paraphrase.jsonl --base-run bench\results\v52_114.json ^
      --out bench\results\paraphrase_run.json
  python tools\改写稳定.py --selftest
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def load_jsonl(p):
    with open(p, encoding='utf-8') as f:
        return [json.loads(l) for l in f if l.strip()]


def load(p):
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def compare(pairs):
    """pairs: [(id, of, strength, rank_orig, rank_new)]，返回 (汇总 dict, 掉榜清单, 抢回清单)。
    纯函数，不碰网络——自测就是喂假 pairs。"""
    def at1(r):
        return r == 1

    same = [p for p in pairs if at1(p[3]) == at1(p[4])]
    lost = [p for p in pairs if at1(p[3]) and not at1(p[4])]   # 原题中、改写没中
    won = [p for p in pairs if not at1(p[3]) and at1(p[4])]   # 原题没中、改写中了
    s = {
        'n': len(pairs),
        'orig_at1': sum(1 for p in pairs if at1(p[3])),
        'new_at1': sum(1 for p in pairs if at1(p[4])),
        'same': len(same),
        'lost': [p[0] for p in lost],
        'won': [p[0] for p in won],
    }
    for tag in ('weak', 'strong'):
        g = [p for p in pairs if p[2] == tag]
        if g:
            s[tag] = {'n': len(g),
                      'orig_at1': sum(1 for p in g if at1(p[3])),
                      'new_at1': sum(1 for p in g if at1(p[4]))}
    return s, lost, won


def main():
    ap = argparse.ArgumentParser(description='改写稳定：28 条改写问句跑一遍，看原题命中的是否还命中')
    ap.add_argument('--base', default='http://127.0.0.1:7822')
    ap.add_argument('--token', default='')
    ap.add_argument('--k', type=int, default=5)
    ap.add_argument('--probe', default=os.path.join(ROOT, 'bench', 'results', 'paraphrase.jsonl'))
    ap.add_argument('--base-run', default=os.path.join(ROOT, 'bench', 'results', 'v52_114.json'))
    ap.add_argument('--out', default='')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()

    import importlib.util
    spec = importlib.util.spec_from_file_location('rb', os.path.join(ROOT, 'bench', 'run_bench.py'))
    rb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rb)

    corpus = rb.load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'corpus.jsonl'))
    probes = load_jsonl(a.probe)
    base = load(a.base_run)
    orig = {r['id']: int(r.get('rank') or 99) for r in base['detail']['http']
            if r.get('band') != 'absent'}

    qs = [{'id': p['id'], 'band': 'paraphrase', 'q': p['q'], 'gold': p['gold']} for p in probes]
    print('改写 %d 条，灌 %d 条语料进 %s' % (len(qs), len(corpus), a.base))
    t0 = time.time()
    rows, lat, _ = rb.http_backend(a.base, a.token, corpus, qs, a.k,
                                  quiet=True, absent=None, absent_mode='off')
    new = {r['id']: int(r.get('rank') or 99) for r in rows}
    top1 = {r['id']: (r.get('top') or [None])[0] for r in rows}
    title = {c['id']: c.get('title', '') for c in corpus}

    pairs = []
    missing = []
    for p in probes:
        if p['of'] not in orig:
            missing.append(p['of'])
            continue
        pairs.append((p['id'], p['of'], p.get('strength', 'strong'),
                      orig[p['of']], new.get(p['id'], 99)))
    if missing:
        raise SystemExit('这些原题不在成绩单里：%s' % '、'.join(missing))

    s, lost, won = compare(pairs)
    print('')
    print('原题 @1 %d/%d　改写 @1 %d/%d　一致 %d 道'
          % (s['orig_at1'], s['n'], s['new_at1'], s['n'], s['same']))
    for tag, name in (('weak', '弱改写（只换词/语序）'), ('strong', '强改写（换整套说法）')):
        if tag in s:
            g = s[tag]
            print('  %-14s 原题 %d/%d　改写 %d/%d' % (name, g['orig_at1'], g['n'], g['new_at1'], g['n']))
    print('')
    if lost:
        print('原题中、改写掉了（%d 道）：' % len(lost))
        for pid, of, st, ro, rn in lost:
            who = top1.get(pid)
            print('  %-6s → %-6s 第 %d 名变第 %d 名（%s）　抢第一的是 %s %s'
                  % (of, pid, ro, rn, st, who or '?', title.get(who, '') if who else ''))
    if won:
        print('原题没中、改写中了（%d 道）：%s' % (len(won), '、'.join('%s→%s' % (w[1], w[0]) for w in won)))
    if not lost and not won:
        print('一道没变：这批改写与原题逐题一致。')
    print('')
    print('用时 %.1fs' % (time.time() - t0))

    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump({'probe': os.path.basename(a.probe), 'base_run': os.path.basename(a.base_run),
                       'summary': s,
                       'detail': [{'of': p[1], 'id': p[0], 'strength': p[2],
                                   'rank_orig': p[3], 'rank_new': p[4],
                                   'top1': top1.get(p[0]),
                                   'top1_title': title.get(top1.get(p[0]), '')} for p in pairs]},
                      f, ensure_ascii=False, indent=1)
        print('已写 %s' % a.out)
    return 0


def selftest():
    """纯逻辑自测：原题中/改写掉、原题没中/改写中、弱强分开统计，三条。"""
    ok = True
    pairs = [
        ('A01p', 'A01', 'strong', 4, 3),    # 都没中
        ('S01p', 'S01', 'weak', 1, 3),      # 原中、改写掉
        ('S04p', 'S04', 'strong', 1, 1),    # 都中
        ('T01p', 'T01', 'strong', 2, 1),    # 原没中、改写中
    ]
    s, lost, won = compare(pairs)
    if (s['n'], s['orig_at1'], s['new_at1'], s['same']) != (4, 2, 2, 2):
        print('  [错] 汇总该是 4 条 / 原 2 中 / 改写 2 中 / 一致 2：%s' % s)
        ok = False
    if [x[1] for x in lost] != ['S01']:
        print('  [错] 掉榜该只有 S01：%s' % lost)
        ok = False
    if [x[1] for x in won] != ['T01']:
        print('  [错] 抢回该只有 T01：%s' % won)
        ok = False
    if s['weak']['n'] != 1 or s['strong']['n'] != 3:
        print('  [错] 弱/强该是 1 与 3：%s' % s)
        ok = False
    if s['strong']['new_at1'] != 2:
        print('  [错] 强改写里该有 2 道中（S04 本来中、T01 改写后中）：%s' % s['strong'])
        ok = False
    print('  自测%s' % ('通过' if ok else '不通过'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main() or 0)