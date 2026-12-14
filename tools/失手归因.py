# -*- coding: utf-8 -*-
r"""失手归因：29 道没中第一名的题，按「第一名是什么东西」分桶，并把账守住。

为什么要有它（2026-12-15）：
  README 写过「坑几乎全是第一条被更像的东西抢走，要改的是排序」——这是判断，不是数据。
  分桶之后能回答一个更硬的问题：**抢位的是「同一件东西的旧版本/他范围」，还是「同一话题的别的东西」？**
  前者靠时效与范围排序就能救，后者只能补题或改问句。两条路的成本差十倍。

  分类是人工判读（我一条条看的），所以这个脚本不做判断，只守账：
  每道失手必须且只能在一个桶里，桶之间的 id 不许重复，也不许出现「成绩单里本来没失手」的题。

用法：
  python tools\失手归因.py --buckets bench\results\miss_buckets.json --run bench\results\v52_114.json
  python tools\失手归因.py --selftest
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def load(p):
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def misses(run_path):
    d = load(run_path)
    rows = [r for r in (d.get('detail') or {}).get('http') or [] if r.get('band') != 'absent']
    return [r['id'] for r in rows if (r.get('rank') or 99) > 1]


def check(bk, miss_ids):
    """返回 (ok, 错误列表, 顺序排好的 [(桶名, ids)])"""
    bad = []
    seen = {}
    order = []
    for name, b in (bk.get('buckets') or {}).items():
        ids = b.get('ids') or []
        order.append((name, ids))
        for i in ids:
            if i in seen:
                bad.append('%s 同时在「%s」与「%s」里' % (i, seen[i], name))
            seen[i] = name
    ms = set(miss_ids)
    for i in miss_ids:
        if i not in seen:
            bad.append('%s 失手了，但没归桶' % i)
    for i in seen:
        if i not in ms:
            bad.append('%s 归了桶，但它没失手（成绩单里它是第一名）' % i)
    return (not bad), bad, order


def main():
    ap = argparse.ArgumentParser(description='失手归因：把没中第一名的题按「谁抢的位」分桶，并守住账')
    ap.add_argument('--buckets', default=os.path.join(ROOT, 'bench', 'results', 'miss_buckets.json'))
    ap.add_argument('--run', default=os.path.join(ROOT, 'bench', 'results', 'v52_114.json'))
    ap.add_argument('--md', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()

    bk = load(a.buckets)
    ms = misses(a.run)
    ok, bad, order = check(bk, ms)
    if not ok:
        for b in bad:
            print('  [错] %s' % b)
        return 1
    total = len(ms)
    if a.md:
        print('| 谁抢的位 | 道数 | 占比 | 该怎么救 |')
        print('|---|---|---|---|')
    else:
        print('失手 %d 道，按「第一名是什么东西」分桶：' % total)
    fix = {'同实体·旧版本': '时效/退役降权（排序能救）',
           '同实体·他范围': '实体范围（我家/爸妈/公司）排序（排序能救）',
           '同话题·过程抢事实': '结论型条目的排序权重（产品侧）',
           '多跳·计数没聚合': '跨条聚合（要新能力，不是调权重）',
           '同话题·别的条目': '补题或改问句（题库侧）'}
    for name, ids in order:
        n = len(ids)
        if a.md:
            print('| %s | %d | %.1f%% | %s |' % (name, n, 100.0 * n / total, fix.get(name, '—')))
        else:
            print('  %-12s %2d 道（%4.1f%%）  %s' % (name, n, 100.0 * n / total, fix.get(name, '')))
    # 排序能救的（旧版本 + 他范围）单独加起来，这是「要不要先动排序」的依据
    rescue = sum(len(ids) for name, ids in order if name.startswith('同实体'))
    print('')
    print('「同一件东西的旧版本或他范围」抢位：%d / %d（%.1f%%）——这一类靠排序能救'
          % (rescue, total, 100.0 * rescue / total))
    if a.md:
        return 0
    print('')
    rs = bk.get('reasons') or {}
    for name, ids in order:
        print('%s：' % name)
        for i in ids[:3]:
            print('  %-5s %s' % (i, rs.get(i, '')))
    return 0


def selftest():
    """守账的三条反证：重复、漏一道、多一道（没失手却归了桶）。"""
    ok = True
    ms = ['Q1', 'Q2', 'Q3']

    def sample(**kw):
        b = {'buckets': {'A': {'ids': kw.get('a', ['Q1', 'Q2'])}, 'B': {'ids': kw.get('b', ['Q3'])}}}
        return check(b, ms)

    good = sample()
    if not good[0]:
        print('  [错] 正常账不该报错：%s' % good[1])
        ok = False
    dup = sample(b=['Q2', 'Q3'])
    if dup[0] or not any('同时在' in x for x in dup[1]):
        print('  [错] 同一道进两个桶必须报错：%s' % dup[1])
        ok = False
    miss = sample(a=['Q1'], b=['Q3'])
    if miss[0] or not any('没归桶' in x for x in miss[1]):
        print('  [错] 漏一道必须报错：%s' % miss[1])
        ok = False
    extra = sample(b=['Q3', 'Q9'])
    if extra[0] or not any('没失手' in x for x in extra[1]):
        print('  [错] 没失手却归桶必须报错：%s' % extra[1])
        ok = False
    print('  自测%s（重复 / 漏 / 多，三条都红）' % ('通过' if ok else '不通过'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main() or 0)