# -*- coding: utf-8 -*-
r"""判别力：这份卷子是在量「系统强」，还是在量「题目简单」。

为什么要有这个（2026-12-15）：
  71/100 这个数单独放着没有意义——词面基线（BM25）、向量基线（本地哈希向量）、
  两者融合三份都在同一套题上跑，要是它们也能拿 65，那 71 里有 6 道才是系统的。
  反向更要紧：**系统答错、基线答对**的题，说明系统在那一档还不如不做。
  这就是「这份卷子能不能区分系统与基线」，不改题、不改语料，只把已有的两组
  逐题名次摆在一起看。

它读两份成绩单，不连库：
  A = 被测系统（tools\跑分.py 出的，detail.http）
  B = 基线（bench\run_bench.py --backend all 出的，detail.hybrid / lex / vec）

四格：
  都会（系统对·基线对）  送分题，不区分
  只有系统对               真增益，这才叫本事
  只有基线对               退步，系统在这一档不如词面/向量
  都不会                   太难或者坏题，谁也没戏

用法：
  python tools\判别力.py --system bench\results\rebuild_orig.json --base bench\results\baselines_100.json
  加 --baseline hybrid|lex|vec 选比哪一份（默认 hybrid，最强的那个）
  加 --k 5 看前五名；--out 写 json；--selftest 造小表自测
"""
import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def load_detail(path, key):
    with open(path, encoding='utf-8') as f:
        d = json.load(f)
    rows = (d.get('detail') or {}).get(key) or []
    if not rows:
        raise SystemExit('%s 里没有 detail.%s 的逐题明细。' % (os.path.basename(path), key))
    return {r['id']: r for r in rows}, (d.get('summary') or {}).get(key) or {}


def cell(sys_row, base_row, k):
    s = int(sys_row.get('rank') or 99) <= k
    b = int(base_row.get('rank') or 99) <= k
    if s and b:
        return 'both'      # 送分
    if s and not b:
        return 'only_sys'  # 真增益
    if b and not s:
        return 'only_base' # 退步
    return 'neither'


def mcnemar_exact(b, c):
    """只数不一致的两格（b=只有系统对、c=只有基线对），精确二项双尾。"""
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(0, min(b, c) + 1)) / (2 ** n)
    return min(1.0, 2 * tail)


def analyze(sys_rows, base_rows, k=1, baseline_name='hybrid'):
    ids = [q for q in sys_rows if q in base_rows]
    grid = {'both': [], 'only_sys': [], 'only_base': [], 'neither': []}
    band = {}
    for q in ids:
        c = cell(sys_rows[q], base_rows[q], k)
        grid[c].append(q)
        b = sys_rows[q].get('band') or '?'
        band.setdefault(b, {'n': 0, 'both': 0, 'only_sys': 0, 'only_base': 0, 'neither': 0})
        band[b]['n'] += 1
        band[b][c] += 1
    b, c = len(grid['only_sys']), len(grid['only_base'])
    return {
        'k': k,
        'baseline': baseline_name,
        'n': len(ids),
        'grid': grid,
        'band': band,
        'sys_hit': len(grid['both']) + len(grid['only_sys']),
        'base_hit': len(grid['both']) + len(grid['only_base']),
        'mcnemar': {'b': b, 'c': c, 'p': round(mcnemar_exact(b, c), 4)},
    }


def report(res, sys_rows, base_rows):
    g, k = res['grid'], res['k']
    out = []
    out.append('## 系统 vs 基线（%s，判定线前 %d 名）' % (res['baseline'], k))
    out.append('')
    out.append('| | 基线答对 | 基线答错 |')
    out.append('|---|---|---|')
    out.append('| **系统答对** | 都会（送分） %d | 只有系统对（真增益） %d |'
               % (len(g['both']), len(g['only_sys'])))
    out.append('| **系统答错** | 只有基线对（退步） %d | 都不会 %d |'
               % (len(g['only_base']), len(g['neither'])))
    out.append('')
    out.append('系统 %d/%d、基线 %d/%d；两边不一致 %d 道（只有系统对 %d、只有基线对 %d），'
               'McNemar 精确 p = %.4f。'
               % (res['sys_hit'], res['n'], res['base_hit'], res['n'],
                  res['mcnemar']['b'] + res['mcnemar']['c'],
                  res['mcnemar']['b'], res['mcnemar']['c'], res['mcnemar']['p']))
    out.append('')
    out.append('## 按档看：哪一档是系统真在赢')
    out.append('')
    out.append('| 档 | 题数 | 送分 | 真增益 | 退步 | 都不会 | 系统命中 | 基线命中 |')
    out.append('|---|---|---|---|---|---|---|---|')
    for b in sorted(res['band'], key=lambda x: -res['band'][x]['n']):
        r = res['band'][b]
        out.append('| %s | %d | %d | %d | %d | %d | %d | %d |'
                   % (b, r['n'], r['both'], r['only_sys'], r['only_base'], r['neither'],
                      r['both'] + r['only_sys'], r['both'] + r['only_base']))
    out.append('')
    if g['only_sys']:
        out.append('真增益名单（只有系统答对）：' + '、'.join(g['only_sys']))
    if g['only_base']:
        out.append('')
        out.append('退步名单（系统答错、基线答对）：' + '、'.join(g['only_base']))
    return '\n'.join(out)


def selftest():
    ok = 0
    mk = lambda r: {'rank': r}
    sys_rows = {'Q1': dict(mk(1), band='fact'), 'Q2': dict(mk(1), band='alias'),
                'Q3': dict(mk(9), band='time'), 'Q4': dict(mk(9), band='count')}
    base_rows = {'Q1': mk(1), 'Q2': mk(9), 'Q3': mk(1), 'Q4': mk(9)}
    r = analyze(sys_rows, base_rows, 1, 'hybrid')
    assert r['grid']['both'] == ['Q1'] and r['grid']['only_sys'] == ['Q2']
    assert r['grid']['only_base'] == ['Q3'] and r['grid']['neither'] == ['Q4']
    assert r['sys_hit'] == 2 and r['base_hit'] == 2
    assert r['mcnemar']['b'] == 1 and r['mcnemar']['c'] == 1
    assert abs(r['mcnemar']['p'] - 1.0) < 1e-9
    ok += 6
    # 10 胜 0 负：p 应该很小
    assert mcnemar_exact(10, 0) < 0.01
    assert mcnemar_exact(0, 0) == 1.0
    ok += 2
    # k=5 时名次 4 也算命中
    r2 = analyze({'Q': dict(mk(4), band='x')}, {'Q': mk(6)}, 5)
    assert r2['grid']['only_sys'] == ['Q']
    ok += 1
    txt = report(r, sys_rows, base_rows)
    assert '真增益名单' in txt and '退步名单' in txt and 'McNemar' in txt
    ok += 1
    print('自测通过：%d 项' % ok)


def main():
    ap = argparse.ArgumentParser(description='系统 vs 基线：这份卷子到底在量谁')
    ap.add_argument('--system', default=os.path.join(ROOT, 'bench', 'results', 'rebuild_orig.json'))
    ap.add_argument('--base', default=os.path.join(ROOT, 'bench', 'results', 'baselines_100.json'))
    ap.add_argument('--baseline', default='hybrid', choices=['hybrid', 'lex', 'vec'])
    ap.add_argument('--k', type=int, default=1)
    ap.add_argument('--out', default='')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        selftest()
        return 0
    sys_rows, _ = load_detail(a.system, 'http')
    base_rows, _ = load_detail(a.base, a.baseline)
    res = analyze(sys_rows, base_rows, a.k, a.baseline)
    print(report(res, sys_rows, base_rows))
    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
        print('\n已写 %s' % a.out)
    return 0


if __name__ == '__main__':
    sys.exit(main())