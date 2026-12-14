# -*- coding: utf-8 -*-
r"""可答性：@1 命中的那道题，金标正文里到底有没有答案？

为什么要有它（2026-12-15 晚）：
  前面所有分数都在数「金标排第几」。可**排名第一不等于答得出**：
    - 「我两台电脑的内存加起来是多少」——两条各写 32G / 16G，谁都没写 48G，得当场加；
    - 「体检和搬家哪件在前」——两条各写一个日期，得比；
    - 还有几道，金标里压根没写问的那件事。
  前两类是「聚合」，第三类是「缺」。缺的那几道，检索再准也只能复述零件，答不出结论。
  所以给 100 道真题逐条标一次，量出「71 分里有多少题本来就不可能答对」。

标签口径（每道必须且只能一个）：
  直接 = 金标（含 needs）里**有单条正文就写着答案**，读了能直接答；
  聚合 = 没有单条含答案，但**多条拼起来能答**（加总、对比、数个数、比先后）；
  缺   = 金标（含 needs）里**没有答出问句所需的信息**，得靠库外推断。

证据集一律取 `needs`（若存在）并上 `gold`——`needs` 是「答这道题至少要看到的条目」，
只拿 gold 判会把多跳题误判成「缺」。

用法：
  python tools\可答性.py                       # 守账 + 统计 + 与成绩单交叉
  python tools\可答性.py --md                  # 出 markdown 表
  python tools\可答性.py --selftest
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LABELS = ['直接', '聚合', '缺']


def load_jsonl(p):
    with open(p, encoding='utf-8') as f:
        return [json.loads(l) for l in f if l.strip()]


def load(p):
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def check(qs, marks):
    """守账：每题必须有且只有一个合法标签；不能给不存在的题标；「缺」必须写清缺什么。
    返回 (错误列表, 按标签分组的题 id 字典)。"""
    errs = []
    ids = [q['id'] for q in qs]
    for i in ids:
        if i not in marks:
            errs.append('%s 没标' % i)
            continue
        m = marks[i]
        lab = m.get('label')
        if lab not in LABELS:
            errs.append('%s 标签不合法：%r' % (i, lab))
        elif lab == '缺' and not (m.get('note') or '').strip():
            errs.append('%s 标了「缺」但没写缺什么' % i)
    for i in marks:
        if i not in ids:
            errs.append('%s 不在题库里（多余条目）' % i)
    groups = {lab: [q['id'] for q in qs if marks.get(q['id'], {}).get('label') == lab]
              for lab in LABELS}
    return errs, groups


def cross(qs, marks, run):
    """与成绩单交叉：@1 命中的题里，各标签各有几道。"""
    rank = {r['id']: int(r.get('rank') or 99) for r in run['detail']['http']
            if r.get('band') != 'absent'}
    out = {lab: {'hit': 0, 'total': 0} for lab in LABELS}
    for q in qs:
        lab = marks.get(q['id'], {}).get('label')
        if lab not in out:
            continue
        out[lab]['total'] += 1
        if rank.get(q['id']) == 1:
            out[lab]['hit'] += 1
    return out


def main():
    ap = argparse.ArgumentParser(description='可答性：逐题标「直接/聚合/缺」，并与成绩单交叉')
    ap.add_argument('--marks', default=os.path.join(ROOT, 'bench', 'results', 'answerability.json'))
    ap.add_argument('--run', default=os.path.join(ROOT, 'bench', 'results', 'v52_114.json'))
    ap.add_argument('--md', action='store_true')
    ap.add_argument('--out', default='')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()

    qs = load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'questions.jsonl'))
    marks = load(a.marks)
    errs, groups = check(qs, marks)
    if errs:
        print('守账不过：')
        for e in errs:
            print('  - %s' % e)
        return 1

    run = load(a.run)
    c = cross(qs, marks, run)
    print('=== 100 道真题的可答性 ===')
    for lab in LABELS:
        print('  %-4s %3d 道　@1 命中 %2d 道' % (lab, c[lab]['total'], c[lab]['hit']))
    print('')
    hit = sum(c[l]['hit'] for l in LABELS)
    print('@1 命中合计 %d 道；其中「聚合」%d 道、「缺」%d 道'
          % (hit, c['聚合']['hit'], c['缺']['hit']))
    print('也就是说：命中的 %d 道里，最多 %d 道是「金标单条正文就含着答案」，当场答得出'
          % (hit, c['直接']['hit']))
    print('')
    print('「缺」的 %d 道（金标含 needs 里没有答出问句所需的信息）：' % len(groups['缺']))
    for i in groups['缺']:
        q = next(x for x in qs if x['id'] == i)
        print('  %-6s %s' % (i, q['q']))
        print('        缺：%s' % marks[i]['note'])

    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump({'run': os.path.basename(a.run), 'cross': c,
                       'hit_total': hit,
                       'hit_single': c['直接']['hit']}, f, ensure_ascii=False, indent=1)
        print('')
        print('已写 %s' % a.out)

    if a.md:
        print('')
        print('| 编 | 问句 | 标签 | @1 | 说明 |')
        print('|---|---|---|---|---|')
        rank = {r['id']: int(r.get('rank') or 99) for r in run['detail']['http']
                if r.get('band') != 'absent'}
        for q in qs:
            m = marks[q['id']]
            print('| %s | %s | %s | %s | %s |'
                  % (q['id'], q['q'], m['label'], '中' if rank.get(q['id']) == 1 else '—',
                     m.get('note', '')))
    return 0


def selftest():
    ok = True
    qs = [{'id': 'A01', 'q': 'x'}, {'id': 'B01', 'q': 'y'}, {'id': 'C01', 'q': 'z'}]
    good = {'A01': {'label': '直接'}, 'B01': {'label': '聚合'}, 'C01': {'label': '缺', 'note': '金标没写日期'}}
    errs, groups = check(qs, good)
    if errs:
        print('  [错] 合规输入却被判错：%s' % errs)
        ok = False
    if [g for g in groups if groups[g]] != ['直接', '聚合', '缺']:
        print('  [错] 三组该各一道：%s' % groups)
        ok = False
    errs, _ = check(qs, {'A01': {'label': '直接'}, 'B01': {'label': '聚合'}})
    if not any('C01 没标' in e for e in errs):
        print('  [错] 漏标该被抓：%s' % errs)
        ok = False
    errs, _ = check(qs, dict(good, **{'A01': {'label': '缺'}}))
    if not any('A01 标了「缺」但没写缺什么' in e for e in errs):
        print('  [错] 「缺」不写理由该被抓：%s' % errs)
        ok = False
    errs, _ = check(qs, dict(good, **{'D99': {'label': '直接'}}))
    if not any('D99' in e for e in errs):
        print('  [错] 多余条目该被抓：%s' % errs)
        ok = False
    errs, _ = check(qs, dict(good, **{'B01': {'label': '差不多'}}))
    if not any('不合法' in e for e in errs):
        print('  [错] 非法标签该被抓：%s' % errs)
        ok = False
    run = {'detail': {'http': [
        {'id': 'A01', 'band': 'alias', 'rank': 1},
        {'id': 'B01', 'band': 'multi', 'rank': 1},
        {'id': 'C01', 'band': 'time', 'rank': 2}]}}
    c = cross(qs, good, run)
    if (c['直接']['hit'], c['聚合']['hit'], c['缺']['hit']) != (1, 1, 0):
        print('  [错] 交叉统计该是 1/1/0：%s' % c)
        ok = False
    print('  自测%s' % ('通过' if ok else '不通过'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main() or 0)