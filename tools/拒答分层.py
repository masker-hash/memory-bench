# -*- coding: utf-8 -*-
"""把 14 道假题按构造方式分层，看拒答曲线逐档先拒掉哪一类。

背景：`docs\\拒答阈值-20261215.md` 量出「默认 0.12 一道都拒不了、0.50 仍放过 3 道」。
但那 14 道假题不是一类东西：
  attr  语料里有这个实体，只是没有问的那个属性（路由器有、Mesh 子节点没有）
  none  语料里根本没这个实体（没有狗、没有舅舅）
  gone  实体曾经在、现在不在了（车卖了）
把「未拒名单」按类拆开，就能回答「先拒掉谁、谁最难」。

用法：
  python tools\\拒答分层.py --scan bench\\results\\refuse_scan.json --kind bench\\results\\fake_kind.json
  python tools\\拒答分层.py --scan bench\\results\\refuse_scan2.json   # 第二库复测也走同一条
"""
import argparse
import io
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEF_SCAN = os.path.join(ROOT, 'bench', 'results', 'refuse_scan.json')
DEF_KIND = os.path.join(ROOT, 'bench', 'results', 'fake_kind.json')

ZERO_WIDTH = 3  # 只为了对齐打印


def load(p):
    return json.load(io.open(p, encoding='utf-8'))


def group(kind):
    out = {}
    for it in kind['items']:
        out.setdefault(it['kind'], []).append(it['id'])
    return out


def table(scan, kind):
    g = group(kind)
    order = ['attr', 'none', 'gone']
    total = {k: len(v) for k, v in g.items()}
    rows = []
    for r in scan['rows']:
        passed = set(r['fake_pass_ids'])
        line = {'floor': r['floor'], 'passed': sorted(passed)}
        for k in order:
            ids = g.get(k, [])
            line[k] = (len([x for x in ids if x not in passed]), len(ids))
        rows.append(line)
    return rows, total


def verdict(rows, total):
    """第一次把某一类全部拒掉的档位；以及到最高档还剩下的。"""
    out = {}
    for k in ('attr', 'none', 'gone'):
        first = None
        for r in rows:
            ok, n = r[k]
            if n and ok == n:
                first = r['floor']
                break
        out[k] = first
    last = rows[-1]
    out['left'] = {k: last[k][1] - last[k][0] for k in ('attr', 'none', 'gone')}
    return out


def show(scan, kind):
    rows, total = table(scan, kind)
    print('假题 %d 道：' % len(kind['items']), '　'.join('%s %d 道' % (k, total.get(k, 0)) for k in ('attr', 'none', 'gone')))
    print('')
    print('%-6s %-9s %-9s %-9s %s' % ('floor', 'attr 拒/总', 'none 拒/总', 'gone 拒/总', '还放过的'))
    for r in rows:
        print('%-6s %-11s %-11s %-11s %s' % (
            r['floor'],
            '%d/%d' % (r['attr'][0], r['attr'][1]),
            '%d/%d' % (r['none'][0], r['none'][1]),
            '%d/%d' % (r['gone'][0], r['gone'][1]),
            '、'.join(r['passed']) or '—'))
    print('')
    v = verdict(rows, total)
    def at(k):
        return '一直没全拒' if v[k] is None else ('%s 起全拒' % v[k])
    print('attr（实体在、属性不在）：%s；最高档还放过 %d 道' % (at('attr'), v['left']['attr']))
    print('none（根本没有这个实体）：%s；最高档还放过 %d 道' % (at('none'), v['left']['none']))
    print('gone（曾经在、现在不在）：%s；最高档还放过 %d 道' % (at('gone'), v['left']['gone']))
    print('')
    if v['none'] is not None and v['attr'] is not None and v['none'] < v['attr']:
        print('先被拒掉的是「根本没有这个实体」，最后剩下的是「实体在、只是没这个属性」。')
    print('口径：这是同一批假题在同一次设定下的分布，不是「拒答率」的估计；14 道太少，只当排序看。')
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

    kind = {'items': [
        {'id': 'X1', 'kind': 'attr'}, {'id': 'X2', 'kind': 'attr'},
        {'id': 'Y1', 'kind': 'none'}, {'id': 'Z1', 'kind': 'gone'}]}
    scan = {'rows': [
        {'floor': 0.1, 'fake_pass_ids': ['X1', 'X2', 'Y1', 'Z1']},
        {'floor': 0.5, 'fake_pass_ids': ['X1', 'X2']},
        {'floor': 0.9, 'fake_pass_ids': ['X2']},
    ]}
    rows, tot = table(scan, kind)
    case('总数对：attr 2 / none 1 / gone 1',
         tot == {'attr': 2, 'none': 1, 'gone': 1})
    case('0.1 全放过：attr 0/2',
         rows[0]['attr'] == (0, 2))
    case('0.5 拒掉 none 与 gone：none 1/1、gone 1/1',
         rows[1]['none'] == (1, 1) and rows[1]['gone'] == (1, 1))
    case('0.5 attr 仍是 0/2', rows[1]['attr'] == (0, 2))
    case('0.9 attr 1/2', rows[2]['attr'] == (1, 2))
    v = verdict(rows, tot)
    case('none 在 0.5 起全拒', v['none'] == 0.5)
    case('attr 一直没全拒', v['attr'] is None)
    case('最高档还放过 attr 1 道', v['left']['attr'] == 1)
    case('gone 在 0.5 起全拒', v['gone'] == 0.5)
    case('无假题时 total 为空也不炸',
         table({'rows': [{'floor': 0.1, 'fake_pass_ids': []}]}, {'items': []})[1] == {})
    print('')
    if ok == total:
        print('拒答分层.py 自测 %d 项通过' % total)
        return 0
    print('拒答分层.py 自测 %d 项里 %d 项通过' % (total, ok))
    return 1


def main():
    ap = argparse.ArgumentParser(description='假题按构造方式分层，看拒答曲线先拒掉哪一类')
    ap.add_argument('--scan', default=DEF_SCAN, help='拒答阈值.py 出的成绩单')
    ap.add_argument('--kind', default=DEF_KIND, help='假题分类表')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not os.path.exists(a.scan):
        print('找不到成绩单：%s' % a.scan)
        return 1
    if not os.path.exists(a.kind):
        print('找不到分类表：%s' % a.kind)
        return 1
    return show(load(a.scan), load(a.kind))


if __name__ == '__main__':
    raise SystemExit(main())