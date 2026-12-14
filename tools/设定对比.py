# -*- coding: utf-8 -*-
r"""设定对比：这套分有多依赖某一个假设（半衰期、recent 通道权重……）？

为什么要有它（2026-12-15）：
  报分时列了一堆条件——语料多少条、k 取几、哪个版本。但真正决定分数的是一组 policy 设定：
  半衰期多久、时间衰减那一路通给多少权重。这些数从没被单独拧过。
  做法很土：同一批语料、同一批题，只改一个设定，各跑一遍，按档对账。

  已用它量过两组：
    --dim 半衰期      7 / 21 / 60 天 → 71 / 71 / 72（只差脆弱题 S01）
    --dim "recent 权重" 0 / 0.1 / 0.3 / 0.6 → 见 docs\通道权重-20261215.md

用法：
  python tools\设定对比.py --dim 半衰期 --runs 7=a.json,21=b.json,60=c.json
  python tools\设定对比.py --dim "recent 权重" --runs 0=a.json,0.3=b.json
  python tools\设定对比.py --selftest
"""
import argparse
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def _stats():
    spec = importlib.util.spec_from_file_location('st', os.path.join(HERE, '统计.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def load(p):
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def parse_runs(s):
    out = []
    for part in s.split(','):
        if not part.strip():
            continue
        k, v = part.split('=', 1)
        out.append((k.strip(), v.strip()))
    return out


def by_band(datas, names):
    """datas: {name: 成绩单}，返回 {band: {name: [hit, total]}}。纯函数，自测喂假数据。"""
    table = {}
    for name in names:
        for r in datas[name]['detail']['http']:
            if r.get('band') == 'absent':
                continue
            b = r.get('band') or '?'
            cell = table.setdefault(b, {}).setdefault(name, [0, 0])
            cell[1] += 1
            if int(r.get('rank') or 99) == 1:
                cell[0] += 1
    return table


def overall(datas, names):
    out = {}
    for name in names:
        rows = [r for r in datas[name]['detail']['http'] if r.get('band') != 'absent']
        out[name] = (sum(1 for r in rows if int(r.get('rank') or 99) == 1), len(rows))
    return out


def shift(datas, names):
    """逐题看 @1 是否变过。返回 [(id, {name: rank})]，只含变过的。"""
    ranks = {}
    for name in names:
        for r in datas[name]['detail']['http']:
            if r.get('band') == 'absent':
                continue
            ranks.setdefault(r['id'], {})[name] = int(r.get('rank') or 99)
    out = []
    for qid, m in ranks.items():
        vals = [m.get(n, 99) == 1 for n in names]
        if len(set(vals)) > 1:
            out.append((qid, m))
    return out


def main():
    ap = argparse.ArgumentParser(description='设定对比：换一个 policy 设定，按档看 @1 变多少')
    ap.add_argument('--dim', default='半衰期', help='这次比的是哪个设定，只影响报头文字')
    ap.add_argument('--runs', default='', help='形如 0=base.json,0.3=a.json,0.6=b.json')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.runs:
        ap.error('要么给 --runs，要么 --selftest')

    runs = parse_runs(a.runs)
    names = [k for k, _ in runs]
    datas = {k: load(v) for k, v in runs}
    st = _stats()

    ov = overall(datas, names)
    print('=== 整卷 @1（同语料同题，只改%s）===' % a.dim)
    for n in names:
        h, t = ov[n]
        lo, hi = st.wilson(h, t)
        print('  %-8s @1 %2d/%d = %5.1f%%　区间 %4.1f–%4.1f'
              % (n, h, t, 100.0 * h / t, lo, hi))
    print('')

    tb = by_band(datas, names)
    print('=== 按档（只列有变化的档）===')
    print('  %-12s %s' % ('档', '  '.join(names)))
    changed = 0
    for b in sorted(tb):
        cells = [tb[b].get(n, [0, 0]) for n in names]
        hs = [c[0] for c in cells]
        if len(set(hs)) == 1:
            continue
        changed += 1
        print('  %-12s %s　（共 %d 道）'
              % (b, '  '.join('%d/%d' % (c[0], c[1]) for c in cells), cells[0][1]))
    if not changed:
        print('  （一档都没变）')
    print('')

    sh = shift(datas, names)
    print('=== 逐题：@1 结果不一样的（%d 道）===' % len(sh))
    for qid, m in sorted(sh):
        print('  %-6s %s' % (qid, '　'.join('%s→第 %s 名' % (n, m.get(n, '?')) for n in names)))
    if not sh:
        print('  （一道都没有）')
    print('')

    base = '21' if '21' in names else names[0]
    if len(names) >= 2:
        b_hit = ov[base][0]
        for n in names:
            if n == base:
                continue
            h = ov[n][0]
            up = max(0, h - b_hit)
            down = max(0, b_hit - h)
            p = st.mcnemar(up, down)
            print('%s %s 对 %s：多中 %d、少中 %d，McNemar p = %.3f → %s'
                  % (a.dim, n, base, up, down, p, '可区分' if p < 0.05 else '不可区分'))
    return 0


def selftest():
    ok = True

    def fake(ranks):
        return {'detail': {'http': [{'id': q, 'band': b, 'rank': r} for (q, b, r) in ranks]}}

    d0 = fake([('A', 'alias', 1), ('B', 'time', 2), ('C', 'time', 1)])
    d3 = fake([('A', 'alias', 1), ('B', 'time', 1), ('C', 'time', 1)])
    datas = {'0': d0, '0.3': d3}
    names = ['0', '0.3']
    ov = overall(datas, names)
    if ov['0'] != (2, 3) or ov['0.3'] != (3, 3):
        print('  [错] 整卷 @1 该是 2/3 与 3/3：%s' % ov)
        ok = False
    tb = by_band(datas, names)
    if tb['time']['0'] != [1, 2] or tb['time']['0.3'] != [2, 2]:
        print('  [错] time 档该是 1/2 与 2/2：%s' % tb['time'])
        ok = False
    if tb['alias']['0'] != [1, 1]:
        print('  [错] alias 档该是 1/1：%s' % tb['alias'])
        ok = False
    sh = shift(datas, names)
    if [x[0] for x in sh] != ['B']:
        print('  [错] 只有 B 变了：%s' % sh)
        ok = False
    print('  自测%s' % ('通过' if ok else '不通过'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main() or 0)