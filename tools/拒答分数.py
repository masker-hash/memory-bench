# -*- coding: utf-8 -*-
"""拒答曲线能不能由 top1 分数完全预测。

背景：`docs\\拒答阈值-20261215.md` 是扫描出来的曲线；`docs\\假题分层-20261216.md` 分了类；
`docs\\字面重合与可拒性-20261216.md` 否掉了「字面同构」这个解释，并留了个口子——
真正的原因可能在向量层的 top1 分数，而当时的成绩单只存「拒/未拒」，没存分数。

这个脚本用 `拒答阈值.py --scores` 抓来的 top1 分数，做一次预测-验证：

  预测：某道假题第一次被拒的档位 = 最小的那个 floor，使得 top1 < floor
        （floor 的含义是「低于此分不给」，所以分数够不上那一档，整条被滤掉，count 归零）
  实际：refuse_scan.json 里逐档的 fake_pass_ids
  对得上，就说明曲线形状完全由分数分布决定，没有额外机制。

用法：
  python tools\\拒答分数.py
  python tools\\拒答分数.py --scores bench\\results\\refuse_scores.json --scan bench\\results\\refuse_scan.json
  python tools\\拒答分数.py --selftest
"""
import argparse
import io
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEF_SCORES = os.path.join(ROOT, 'bench', 'results', 'refuse_scores.json')
DEF_SCAN = os.path.join(ROOT, 'bench', 'results', 'refuse_scan.json')
DEF_KIND = os.path.join(ROOT, 'bench', 'results', 'fake_kind.json')


def predict(top1, floors):
    """最小那个 floor 使 top1 < floor；都不满足就是「全放过」。"""
    if top1 is None:
        return None
    for f in sorted(floors):
        if top1 < f:
            return f
    return None


def actual(scan_rows, qid, floors):
    """从实际成绩单反查：第一次不在「放过名单」里的档位。"""
    by_floor = dict((r['floor'], set(r['fake_pass_ids'])) for r in scan_rows)
    for f in sorted(floors):
        row = by_floor.get(f)
        if row is None:
            continue
        if qid not in row:
            return f
    return None


def build(scores, scan, kind):
    rows0 = scores['rows'][0]
    top1 = rows0.get('fake_top1') or {}
    floors = [r['floor'] for r in scan['rows']]
    kind_of = dict((it['id'], it['kind']) for it in kind.get('items', []))
    out = []
    for qid, sc in top1.items():
        out.append({
            'id': qid,
            'kind': kind_of.get(qid, '?'),
            'top1': sc,
            'pred': predict(sc, floors),
            'real': actual(scan['rows'], qid, floors),
        })
    return out


def auc(real_vals, fake_vals):
    """P(真题 top1 > 假题 top1)，并列算一半。0.5 = 分数完全分不出真假。"""
    r = [v for v in real_vals if v is not None]
    f = [v for v in fake_vals if v is not None]
    if not r or not f:
        return 0.0
    win = 0.0
    for a in r:
        for b in f:
            if a > b:
                win += 1
            elif a == b:
                win += 0.5
    return win / (len(r) * len(f))


def multi(scores):
    """多个信号各算一次 AUC，看有没有哪个比 top1 更能分真假。"""
    row = scores['rows'][0]
    fs = row.get('fake_sig') or {}
    rs = row.get('real_sig') or {}
    if not fs or not rs:
        print('这份成绩单没有 fake_sig/real_sig，用 --scores 重跑一次才有。')
        return 1
    sigs = ['top1', 'top2', 'mean', 'gap', 'count']
    print('%-6s %-11s %-11s %-9s %s' % ('信号', '真题中位', '假题中位', 'AUC', '怎么读'))
    out = []
    for s in sigs:
        rv = [v.get(s) for v in rs.values() if v.get(s) is not None]
        fv = [v.get(s) for v in fs.values() if v.get(s) is not None]
        if not rv or not fv:
            print('%-6s %-11s %-11s %-9s %s' % (s, '—', '—', '—', '缺数据'))
            continue
        a = auc(rv, fv)
        med = lambda g: sorted(g)[len(g) // 2]
        hint = {
            'top1': '最高分越高越像真问题',
            'top2': '第二条也高，多半是「话题近」不是精确命中',
            'mean': '整体都高才算真命中',
            'gap': '头名甩开第二名，说明一条独中',
            'count': '命中条数多少',
        }[s]
        out.append((s, a))
        print('%-6s %-11s %-11s %-9s %s' % (s, '%.3f' % med(rv), '%.3f' % med(fv), '%.3f' % a, hint))
    print('')
    best = sorted(out, key=lambda x: -abs(x[1] - 0.5))
    print('离 0.5 最远的是 %s（AUC %.3f，%s）。' % (
        best[0][0], best[0][1],
        '越高越像真问题' if best[0][1] > 0.5 else '假题反而更高，方向是反的'))
    print('注意：这是「单个信号」的判别力，不是组合后的。真要提升得做多信号融合，这里没做。')
    return 0


def show(rows, floors, real_top1=None):
    rows = sorted(rows, key=lambda r: -(r['top1'] or 0))
    print('%-4s %-5s %-7s %-9s %-9s %s' % ('id', '类', 'top1', '预测首拒', '实际首拒', '对得上'))
    hit = 0
    for r in rows:
        same = r['pred'] == r['real']
        hit += same
        fmt = lambda v: '全放过' if v is None else '%.2f' % v
        print('%-4s %-5s %-8s %-11s %-11s %s' % (
            r['id'], r['kind'], '%.3f' % r['top1'], fmt(r['pred']), fmt(r['real']),
            '对' if same else '**错**'))
    print('')
    print('预测对 %d / %d 道' % (hit, len(rows)))
    if hit == len(rows):
        print('曲线完全由 top1 分数决定：floor 只是「够不够分」，没有任何额外拒答机制。')
    else:
        print('有对不上的，说明分数之外还有别的因素，别急着下结论。')
    # 分数与真实档位的关系：越高的分越晚被拒
    top = rows[0]
    print('最高分 %s（%s，top1 %.3f）——比最高档 %.2f 还高，所以任何档都拒不掉。'
          % (top['id'], top['kind'], top['top1'], max(floors)))

    # 两类分数的区间有没有交叉
    for k in ('attr', 'none', 'gone'):
        g = [r['top1'] for r in rows if r['kind'] == k and r['top1'] is not None]
        if g:
            print('%-5s %d 道，top1 %.3f–%.3f' % (k, len(g), min(g), max(g)))
    a = [r['top1'] for r in rows if r['kind'] == 'attr']
    n = [r['top1'] for r in rows if r['kind'] == 'none']
    if a and n:
        if min(a) > max(n):
            print('两簇不重叠：attr 最低 %.3f 高于 none 最高 %.3f，间隙 %.3f。'
                  % (min(a), max(n), min(a) - max(n)))
        else:
            print('两簇有交叉（attr 最低 %.3f、none 最高 %.3f）——分类与分数不完全一致。'
                  % (min(a), max(n)))

    # 真假两组的分数交错到什么程度
    if real_top1:
        rv = [v for v in real_top1.values() if v is not None]
        fv = [r['top1'] for r in rows if r['top1'] is not None]
        print('')
        print('真题 %d 道 top1：最低 %.3f、中位 %.3f、最高 %.3f' % (
            len(rv), min(rv), sorted(rv)[len(rv) // 2], max(rv)))
        print('假题 %d 道 top1：最低 %.3f、最高 %.3f' % (len(fv), min(fv), max(fv)))
        print('分数分真假的能力 AUC = %.3f（0.5 等于瞎猜）' % auc(rv, fv))
        print('这条是整条拒答线的天花板：真假分数交错，任何 floor 都只能拿误拒换拒答。')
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

    fl = [0.08, 0.12, 0.30, 0.50]
    case('0.628 预测全放过', predict(0.628, fl) is None)
    case('0.255 → 0.30', predict(0.255, fl) == 0.30)
    case('0.10 → 0.12', predict(0.10, fl) == 0.12)
    case('0.05 → 0.08', predict(0.05, fl) == 0.08)
    case('刚好等于档位不算够（0.30 对 0.30 要下一档）', predict(0.30, fl) == 0.50)
    case('None 预测为 None', predict(None, fl) is None)

    scan_rows = [{'floor': 0.08, 'fake_pass_ids': ['A', 'B']},
                 {'floor': 0.12, 'fake_pass_ids': ['A', 'B']},
                 {'floor': 0.30, 'fake_pass_ids': ['A']},
                 {'floor': 0.50, 'fake_pass_ids': ['A']}]
    case('actual：B 在 0.30', actual(scan_rows, 'B', fl) == 0.30)
    case('actual：A 全放过', actual(scan_rows, 'A', fl) is None)
    case('actual：从没进过任何放过名单 = 最低档就拒', actual(scan_rows, 'Z', fl) == 0.08)

    scores = {'rows': [{'fake_top1': {'A': 0.60, 'B': 0.20}}]}
    scan = {'rows': scan_rows}
    kind = {'items': [{'id': 'A', 'kind': 'attr'}, {'id': 'B', 'kind': 'none'}]}
    built = build(scores, scan, kind)
    a = [r for r in built if r['id'] == 'A'][0]
    b = [r for r in built if r['id'] == 'B'][0]
    case('build：A 预测全放过、实际也全放过', a['pred'] is None and a['real'] is None)
    case('build：B 预测 0.30、实际 0.30', b['pred'] == 0.30 and b['real'] == 0.30)
    case('build：类带过来', a['kind'] == 'attr' and b['kind'] == 'none')

    case('AUC：真假完全分开 = 1', abs(auc([0.9, 0.8], [0.1, 0.2]) - 1.0) < 1e-9)
    case('AUC：完全交错 = 0.5', abs(auc([0.5, 0.5], [0.5, 0.5]) - 0.5) < 1e-9)
    case('AUC：反向 = 0', abs(auc([0.1], [0.9]) - 0.0) < 1e-9)
    case('AUC：空组返回 0', auc([], [0.3]) == 0.0)

    print('')
    if ok == total:
        print('拒答分数.py 自测 %d 项通过' % total)
        return 0
    print('拒答分数.py 自测 %d 项里 %d 项通过' % (total, ok))
    return 1


def main():
    ap = argparse.ArgumentParser(description='用 top1 分数预测第一次被拒的档位，再与实际成绩单比')
    ap.add_argument('--scores', default=DEF_SCORES)
    ap.add_argument('--scan', default=DEF_SCAN)
    ap.add_argument('--kind', default=DEF_KIND)
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--multi', action='store_true', help='多个信号各算一次 AUC')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    for p in (a.scores, a.scan):
        if not os.path.exists(p):
            print('找不到：%s' % p)
            return 1
    scores = json.load(io.open(a.scores, encoding='utf-8'))
    if a.multi:
        return multi(scores)
    scan = json.load(io.open(a.scan, encoding='utf-8'))
    kind = json.load(io.open(a.kind, encoding='utf-8')) if os.path.exists(a.kind) else {'items': []}
    rows = build(scores, scan, kind)
    real_top1 = (scores['rows'][0].get('real_top1') or None)
    return show(rows, [r['floor'] for r in scan['rows']], real_top1)


if __name__ == '__main__':
    raise SystemExit(main())