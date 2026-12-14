# -*- coding: utf-8 -*-
r"""重建一致：同一套题、同一份语料，**重新建一次库**再跑，分还是不是那个分。

为什么要单独量这一维（2026-12-15）：
  在这之前所有报分都在**一个**库里跑出来的。同一个库重问 N 遍（--repeat）只能量
  「查询侧抖不抖」，量不到「换一次灌库、换一个进程、换一个写入次序」会发生什么。
  而对外报的 71/95/99 是要被人拿去当基准的：要是重建一次就变成 68，那 3 道就是
  构建噪声，比 Wilson 区间还宽，文案里就得写明「±N 道」。

它读的是成绩单（tools\跑分.py 出的 json），不连库、不重跑：
  每份成绩单里 detail.http 有逐题名次，直接拿来对齐比。

用法：
  python tools\重建一致.py bench\results\rebuild_orig.json bench\results\rebuild_s1.json
  加 --base-run 同库复跑的几份，把「构建噪声」和「查询噪声」摆在一起
  加 --out 把比对结果写成 json（进 results，好复核）
  --selftest 拿构造出来的名次表自测，不碰真文件
"""
import argparse
import datetime
import importlib.util
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def load_rb():
    """借 run_bench 的写入与判分（同一把尺子：不存在两套名次算法）。"""
    spec = importlib.util.spec_from_file_location('rb', os.path.join(ROOT, 'bench', 'run_bench.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def load_lib_state():
    p = os.path.join(HERE, '库状态.py')
    spec = importlib.util.spec_from_file_location('libzt', p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def load_gate():
    p = os.path.join(HERE, '就绪闸.py')
    spec = importlib.util.spec_from_file_location('gate', p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def build(base, token, order, out, code='', k=5, qset=100):
    """往一个**空库**里按指定顺序灌 118 条语料，然后问 100 道题，出成绩单。

    为什么不去改 run_bench.py 加参数：包内副本要求逐字节一致，一改就等于偷改
    已经发出去的包（0.51 那轮踩过一次）。但 run_bench.http_backend 的写入顺序
    就是传进去的 corpus 列表顺序——所以我在这边把列表打乱再传，用的是同一个函数、
    同一套判分，仓库里那份文件一个字节不动。
    """
    rb = load_rb()
    corpus = rb.load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'corpus.jsonl'))
    questions = rb.pick_qset(
        rb.load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'questions.jsonl')), qset)
    seq = list(corpus)
    if order and order != 'orig':
        kind, _, val = order.partition(':')
        if kind != 'shuffle':
            raise SystemExit('--order 只认 orig 或 shuffle:N，收到 %r' % order)
        random.Random(int(val or 0)).shuffle(seq)

    print('往 %s 灌 %d 条（顺序 %s），然后问 %d 题…' % (base, len(seq), order, len(questions)))
    # 2026-12-16：灌库前把别名表缓存调到 1 秒。别名的整表缓存 60 秒且写入不清，
    # 灌完立刻测会读到旧表、少 1 道（见 docs\别名缓存-20261215.md）。先设再灌，
    # 灌库过程中缓存也一直是新鲜的，跑出来的就是「就绪口径」。
    gate = load_gate()
    gate_ok, gate_pol = gate.do_arm(base, token, quiet=True)
    print('  就绪闸：alias.ttl_s=%s 回读%s' % (gate_pol.get('alias.ttl_s', '读不到'),
                                          '通过' if gate_ok else '没通过（这份成绩单可能仍是灌完即测口径）'))
    rows, lat, _ = rb.http_backend(base, token, seq, questions, k, quiet=False,
                                   absent=None, absent_mode='off', mapping=None)
    summ = rb.summarize(rows, lat, 'off')

    env = {'set': qset, 'k': k, 'corpus_fp': rb.corpus_fp(seq),
           'write_scope': 'bench', 'corpus_n': len(seq), 'write_order': order}
    env.update(rb.lib_env(base, token))
    env['base'] = base
    st = load_lib_state().lib_state(base, token)
    st['ran_at'] = datetime.datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S%z')
    st['write_order'] = order
    st['alias_gate'] = 'ready' if gate_ok else 'stale_possible'
    st['alias_ttl_s'] = gate_pol.get('alias.ttl_s')
    if code:
        st['code'] = code
    env['state'] = st

    res = {'at': datetime.datetime.now().strftime('%Y-%m-%dT%H:%M:%S'), 'env': env,
           'corpus': len(seq), 'questions': len(questions),
           'summary': {'http': summ}, 'absent_mode': 'off', 'detail': {'http': rows}}
    tmp = out + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    os.replace(tmp, out)
    print('@1 %d / @3 %d / @5 %d  MRR %.3f  写入顺序指纹 %s  edges %s  schema %s'
          % (summ.get('hit@1', 0), summ.get('hit@3', 0), summ.get('hit@5', 0),
             summ.get('mrr@5', 0.0), env['corpus_fp'], st.get('edges'), st.get('schema')))
    print('已写 %s' % out)
    return 0


def load(path):
    with open(path, encoding='utf-8') as f:
        d = json.load(f)
    det = (d.get('detail') or {}).get('http') or []
    row = {r['id']: r for r in det}
    s = (d.get('summary') or {}).get('http') or {}
    st = (d.get('env') or {}).get('state') or {}
    env = d.get('env') or {}
    return {
        'path': path,
        'name': os.path.basename(path),
        'rank': {k: int(v.get('rank') or 99) for k, v in row.items()},
        'band': {k: v.get('band') for k, v in row.items()},
        'hit1': s.get('hit@1'), 'hit3': s.get('hit@3'), 'hit@5': s.get('hit@5'),
        'n': s.get('n'),
        'mrr': s.get('mrr@5'),
        'write_order': st.get('write_order') or env.get('write_order') or '?',
        'version': st.get('version') or '?',
        'policy_fp': st.get('policy_fp') or '?',
        'corpus_fp': env.get('corpus_fp') or '?',
    }


def top1(rank):
    """把名次压成一个「@1 命中没有」的布尔，翻转数才好数。"""
    return 1 if rank <= 1 else 0


def compare(a, b):
    """两份成绩单逐题对齐。返回一致数、翻转清单、@1 净变化。"""
    common = [q for q in a['rank'] if q in b['rank']]
    diff = []
    for q in common:
        ra, rb = a['rank'][q], b['rank'][q]
        if ra != rb:
            diff.append({'id': q, 'band': a['band'].get(q), 'a': ra, 'b': rb,
                         'd': ra - rb})
    flip_a, flip_b = 0, 0
    for q in common:
        ta, tb = top1(a['rank'][q]), top1(b['rank'][q])
        if ta and not tb:
            flip_a += 1
        elif tb and not ta:
            flip_b += 1
    return {
        'n': len(common),
        'same': len(common) - len(diff),
        'same_rate': round((len(common) - len(diff)) / max(1, len(common)), 3),
        'diff': diff,
        'flip_a_to_b': flip_a,   # 原来对、重建成错
        'flip_b_to_a': flip_b,   # 原来错、重建成对
        'd1': (b['hit1'] or 0) - (a['hit1'] or 0),
    }


def spread(rows, key):
    vals = [r[key] for r in rows if r[key] is not None]
    if not vals:
        return (None, None, None)
    return (min(vals), max(vals), max(vals) - min(vals))


def report(rows, pairs, base_pairs=None):
    out = []
    out.append('## 各次重建的成绩')
    out.append('')
    out.append('| 成绩单 | 写入顺序 | @1 | @3 | @5 | MRR | policy_fp |')
    out.append('|---|---|---|---|---|---|---|')
    for r in rows:
        out.append('| %s | %s | %s | %s | %s | %.3f | %s |'
                   % (r['name'], r['write_order'], r['hit1'], r['hit3'], r['hit@5'],
                      r['mrr'] or 0, str(r['policy_fp'])[:12]))
    out.append('')
    lo, hi, sp = spread(rows, 'hit1')
    out.append('**@1 跨 %d 次重建：%s / %s，极差 %s 道**（分母 %s 道）'
               % (len(rows), lo, hi, sp, rows[0]['n']))
    out.append('')

    out.append('## 逐题名次：哪几道换了位置')
    out.append('')
    out.append('| 两次之间 | 一致 | 一致率 | 对→错 | 错→对 | @1 净差 |')
    out.append('|---|---|---|---|---|---|')
    for a, b, c in pairs:
        out.append('| %s vs %s | %d/%d | %.1f%% | %d | %d | %+d |'
                   % (a['name'].replace('rebuild_', ''), b['name'].replace('rebuild_', ''),
                      c['same'], c['n'], c['same_rate'] * 100,
                      c['flip_a_to_b'], c['flip_b_to_a'], c['d1']))
    out.append('')
    for a, b, c in pairs:
        if not c['diff']:
            out.append('- %s vs %s：一道都没动。' % (a['name'], b['name']))
            continue
        bits = ['%s（%s，%d→%d）' % (d['id'], d['band'], d['a'], d['b']) for d in c['diff'][:12]]
        more = '' if len(c['diff']) <= 12 else '，还有 %d 道' % (len(c['diff']) - 12)
        out.append('- %s vs %s：动了 %d 道 —— %s%s'
                   % (a['name'], b['name'], len(c['diff']), '、'.join(bits), more))
    out.append('')

    if base_pairs:
        out.append('## 对照：同一个库重问几遍（查询噪声）')
        out.append('')
        worst_same = min(c['same'] for _, _, c in base_pairs)
        worst_spread = max(abs(c['d1']) for _, _, c in base_pairs)
        out.append('- 同库重问，逐题一致最少 %d 道，@1 最大抖动 %d 道。'
                   % (worst_same, worst_spread))
        out.append('')
        out.append('两者一比：「重建一次」带来的 @1 变化 %s 道，'
                   '「同一库重问」带来的 %d 道。前者大多少，报分时就得多写多少余量。'
                   % (sp, worst_spread))
        out.append('')
    return '\n'.join(out)


def summary_json(rows, pairs):
    return {
        'runs': rows,
        'pairs': [{'a': a['name'], 'b': b['name'], **{k: v for k, v in c.items() if k != 'diff'},
                   'diff': c['diff']} for a, b, c in pairs],
        'hit1_spread': spread(rows, 'hit1')[2],
    }


def _mk(name, ranks, order='orig'):
    """自测用：造一份最小成绩单结构。"""
    det = [{'id': k, 'band': 'fact', 'rank': v} for k, v in ranks.items()]
    hit1 = sum(1 for v in ranks.values() if v <= 1)
    return {'name': name, 'path': name, 'rank': dict(ranks),
            'band': {k: 'fact' for k in ranks},
            'hit1': hit1, 'hit3': sum(1 for v in ranks.values() if v <= 3),
            'hit@5': sum(1 for v in ranks.values() if v <= 5), 'n': len(ranks),
            'mrr': 0.5, 'write_order': order, 'version': 'x', 'policy_fp': 'p',
            'corpus_fp': 'c', 'det': det}


def selftest():
    ok = 0
    a = _mk('a.json', {'Q1': 1, 'Q2': 1, 'Q3': 4})
    b = _mk('b.json', {'Q1': 2, 'Q2': 1, 'Q3': 4})       # Q1 从 1 掉到 2
    c = _mk('c.json', {'Q1': 1, 'Q2': 3, 'Q3': 1})       # Q1 回位、Q2 掉、Q3 上升
    p1 = compare(a, b)
    assert p1['same'] == 2 and p1['n'] == 3, p1
    assert p1['flip_a_to_b'] == 1 and p1['flip_b_to_a'] == 0, p1
    assert p1['d1'] == -1, p1
    ok += 3
    p2 = compare(b, c)
    assert p2['flip_a_to_b'] == 1 and p2['flip_b_to_a'] == 2, p2   # Q1 回位 + Q3 升到 1
    assert p2['d1'] == 1, p2
    ok += 2
    lo, hi, sp = spread([a, b, c], 'hit1')
    assert (lo, hi, sp) == (1, 2, 1), (lo, hi, sp)   # a=2 道、b=1 道、c=2 道
    ok += 1
    txt = report([a, b, c], [(a, b, p1), (b, c, p2)])
    assert '极差' in txt and 'Q1' in txt
    ok += 1
    j = summary_json([a, b], [(a, b, p1)])
    assert j['hit1_spread'] == 1 and j['pairs'][0]['same'] == 2
    ok += 1
    # 名次 99（没进前五）也要能比
    d = _mk('d.json', {'Q1': 99, 'Q2': 99, 'Q3': 99})
    p3 = compare(c, d)
    assert p3['flip_a_to_b'] == 2 and p3['d1'] == -2, p3
    ok += 1
    print('自测通过：%d 项' % ok)


def main():
    ap = argparse.ArgumentParser(description='同一套题重新建库后重跑，比对逐题名次与总分')
    ap.add_argument('files', nargs='*', help='几份重建跑出来的成绩单 json')
    ap.add_argument('--base-run', nargs='*', default=None,
                    help='同一个库重问几遍的成绩单，用来看「查询噪声」有多大（做对照）')
    ap.add_argument('--out', default='')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--build', action='store_true',
                    help='不给 --build 就只比对已有成绩单；给了就去 --base 那个空库灌一遍再跑')
    ap.add_argument('--base', default='')
    ap.add_argument('--token', default='')
    ap.add_argument('--order', default='orig', help='orig / shuffle:N（灌库顺序）')
    ap.add_argument('--code', default='')
    ap.add_argument('--set', type=int, default=100)
    ap.add_argument('--k', type=int, default=5)
    a = ap.parse_args()

    if a.selftest:
        selftest()
        return 0
    if a.build:
        if not a.base or not a.out:
            raise SystemExit('--build 要同时给 --base 和 --out。')
        return build(a.base, a.token, a.order, a.out, a.code, a.k, a.set)
    if not a.files or len(a.files) < 2:
        raise SystemExit('至少给两份成绩单（同一套题、不同的库）才比得出来。')

    rows = [load(p) for p in a.files]
    miss = [r['name'] for r in rows if not r['rank']]
    if miss:
        raise SystemExit('这些成绩单里没有逐题明细（detail.http）：%s' % '、'.join(miss))
    pairs = [(rows[i], rows[i + 1], compare(rows[i], rows[i + 1])) for i in range(len(rows) - 1)]
    base_pairs = None
    if a.base_run and len(a.base_run) >= 2:
        brows = [load(p) for p in a.base_run]
        base_pairs = [(brows[i], brows[i + 1], compare(brows[i], brows[i + 1]))
                      for i in range(len(brows) - 1)]

    txt = report(rows, pairs, base_pairs)
    print(txt)
    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump(summary_json(rows, pairs), f, ensure_ascii=False, indent=1)
        print('\n已写 %s' % a.out)
    return 0


if __name__ == '__main__':
    sys.exit(main())