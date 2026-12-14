# -*- coding: utf-8 -*-
"""总览：把 67 条结论按九个维度摊成一页，谁没被归类就红。

为什么要有这个：文档已经四十多份、台账六十多条，新来的人（包括被压缩过的自己）
没法一眼看出「这套卷子现在是什么状态」。更重要的是 —— 加了一条结论却没人把它
放进任何一个维度，那这条结论以后就是死的。

  python tools\\总览.py --write     生成 docs\\总览.md
  python tools\\总览.py --check     只查覆盖，不改文件（CI 跑这个）
  python tools\\总览.py --selftest
"""
import argparse
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DIMS = os.path.join(ROOT, 'bench', 'dims.json')
CLAIMS = os.path.join(ROOT, 'bench', 'claims.json')
OUT = os.path.join(ROOT, 'docs', '总览.md')
BEGIN = '<!-- overview:begin -->'
END = '<!-- overview:end -->'


def load(p):
    with io.open(p, encoding='utf-8') as f:
        return json.load(f)


def check(dims, claims):
    """返回 (错误清单, 每个维度的条数, 未归类 id)。"""
    errs = []
    by_id = dict((c['id'], c) for c in claims['claims'])
    seen = {}
    for d in dims['dims']:
        for cid in d['claims']:
            if cid not in by_id:
                errs.append('%s 引用了不存在的结论 %s' % (d['id'], cid))
            seen.setdefault(cid, []).append(d['id'])
    active = [c['id'] for c in claims['claims'] if c.get('status') == 'active']
    orphan = [x for x in active if x not in seen]
    for x in orphan:
        errs.append('结论 %s 没被任何维度引用（新加的结论要归位）' % x)
    cnt = dict((d['id'], len(d['claims'])) for d in dims['dims'])
    return errs, cnt, orphan


def render(dims, claims, cnt):
    by_id = dict((c['id'], c) for c in claims['claims'])
    act = sum(1 for c in claims['claims'] if c.get('status') == 'active')
    wd = sum(1 for c in claims['claims'] if c.get('status') == 'withdrawn')
    L = [BEGIN, '']
    L.append('结论台账 %d 条（在册 %d / 已撤回 %d），分九个维度。每条结论都至少归在一个维度里，'
             '`tools\\总览.py --check` 在 CI 里守着这件事。' % (len(claims['claims']), act, wd))
    L.append('')
    L.append('| 维度 | 条数 | 现在是什么状况 | 文档 |')
    L.append('|---|---|---|---|')
    for d in dims['dims']:
        L.append('| %s | %d | %s | `%s` |' % (d['name'], cnt[d['id']], d['now'], d['doc']))
    L.append('')
    L.append('看数之前先读这一句：**这套卷子报 @1 / @3 / @5，不报总分；单看百分比不下结论，'
             '要看区间与配对检验；71 与 72 是两个口径。**')
    L.append(END)
    return '\n'.join(L)


def do_write(block):
    if not os.path.exists(OUT):
        head = ('# 总览\n\n'
                '这是这套评测现在的样子。想让读者先看什么，就写在机器块上面；\n'
                '机器块（`overview:begin` 到 `overview:end`）由 `tools\\总览.py --write` 生成，别手改。\n\n')
        with io.open(OUT, 'w', encoding='utf-8') as f:
            f.write(head + block + '\n')
        return '新建'
    with io.open(OUT, encoding='utf-8') as f:
        txt = f.read()
    if BEGIN not in txt or END not in txt:
        with io.open(OUT, 'a', encoding='utf-8') as f:
            f.write('\n' + block + '\n')
        return '追加'
    i = txt.index(BEGIN)
    j = txt.index(END) + len(END)
    with io.open(OUT, 'w', encoding='utf-8') as f:
        f.write(txt[:i] + block + txt[j:])
    return '替换'


def do_selftest():
    ok = 0
    dims = {'dims': [{'id': 'a', 'name': 'A', 'now': 'n', 'doc': 'd', 'claims': ['C-1', 'C-2']},
                     {'id': 'b', 'name': 'B', 'now': 'n', 'doc': 'd', 'claims': ['C-2']}]}
    claims = {'claims': [{'id': 'C-1', 'status': 'active', 'say': 'x'},
                         {'id': 'C-2', 'status': 'active', 'say': 'y'}]}
    errs, cnt, orphan = check(dims, claims)
    assert not errs and not orphan
    ok += 1
    assert cnt == {'a': 2, 'b': 1}
    ok += 1
    claims2 = {'claims': claims['claims'] + [{'id': 'C-3', 'status': 'active', 'say': 'z'}]}
    errs2, _, orphan2 = check(dims, claims2)
    assert orphan2 == ['C-3'] and len(errs2) == 1
    ok += 1
    claims3 = {'claims': claims['claims'] + [{'id': 'C-9', 'status': 'withdrawn', 'say': 'w'}]}
    _, _, orphan3 = check(dims, claims3)
    assert orphan3 == []  # 撤回的不强制归类
    ok += 1
    dims_bad = {'dims': [{'id': 'a', 'name': 'A', 'now': 'n', 'doc': 'd', 'claims': ['C-404']}]}
    errs4, _, orphan4 = check(dims_bad, {'claims': []})
    assert any('C-404' in e for e in errs4)
    ok += 1
    blk = render(dims, claims, {'a': 2, 'b': 1})
    assert blk.startswith(BEGIN) and blk.endswith(END)
    ok += 1
    assert '| A | 2 |' in blk and '| B | 1 |' in blk
    ok += 1
    print('自测 %d 项全过' % ok)


def main():
    ap = argparse.ArgumentParser(description='结论总览：九个维度一页，查漏归位')
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        do_selftest()
        return
    dims, claims = load(DIMS), load(CLAIMS)
    errs, cnt, orphan = check(dims, claims)
    if errs:
        print('有 %d 处要处理：' % len(errs))
        for e in errs:
            print('  · ' + e)
    else:
        print('九个维度全覆盖：%d 条在册结论都归了位' % (len(claims['claims']) - sum(
            1 for c in claims['claims'] if c.get('status') != 'active')))
    if a.write:
        how = do_write(render(dims, claims, cnt))
        print('%s %s' % (how, os.path.relpath(OUT, ROOT)))
    if errs:
        sys.exit(1)


if __name__ == '__main__':
    main()