# -*- coding: utf-8 -*-
"""假题「可拒性」与「问句字面重合度」的关系。

上一轮（`docs\\假题分层-20261216.md`）发现两件事：
  1. 语料里根本没这个实体那一类（none）0.35 起全拒，实体在、属性不在那一类（attr）到 0.50 还放过 3 道；
  2. N10（南极那趟跟的哪个旅行社）是 none 里唯一在 0.30 没被拒的，猜是「那趟」这个问法与青岛/威海两趟出行同构。

第 2 条当时是轶事。这个脚本把它变成可算的量：给每道假题算「问句二字词落在某条语料上的最大覆盖率」，
再看覆盖率与「第一次被拒的档位」是不是同向——覆盖率越高，越难拒。

用法：
  python tools\\假题难度.py
  python tools\\假题难度.py --scan bench\\results\\refuse_scan2.json --out bench\\results\\fake_diff.json
  python tools\\假题难度.py --selftest
"""
import argparse
import io
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEF_ABSENT = os.path.join(ROOT, 'bench', 'v2', 'questions_absent.jsonl')
DEF_CORPUS = os.path.join(ROOT, 'bench', 'v2', 'corpus.jsonl')
DEF_SCAN = os.path.join(ROOT, 'bench', 'results', 'refuse_scan.json')
DEF_KIND = os.path.join(ROOT, 'bench', 'results', 'fake_kind.json')

HAN = re.compile(r'[\u4e00-\u9fff]+')
WORD = re.compile(r'[a-zA-Z0-9]+')


def grams(text):
    """中文连续段取二字词，英文数字整词小写。"""
    out = set()
    for seg in HAN.findall(text):
        if len(seg) == 1:
            out.add(seg)
        for i in range(len(seg) - 1):
            out.add(seg[i:i + 2])
    for w in WORD.findall(text):
        out.add(w.lower())
    return out


def cover(qtext, ctext):
    """问句二字词被这条语料覆盖了多少。"""
    q = grams(qtext)
    if not q:
        return 0.0
    return len(q & grams(ctext)) / float(len(q))


def lcsub(a, b):
    """最长公共子串长度（按字）。"""
    if not a or not b:
        return 0
    best = 0
    prev = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        ai = a[i - 1]
        for j in range(1, len(b) + 1):
            if ai == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def first_refused(scan_rows, qid):
    """第一次不在「放过名单」里的档位；全放过返回 None。"""
    for r in scan_rows:
        if qid not in set(r['fake_pass_ids']):
            return r['floor']
    return None


def spearman(xs, ys):
    """秩相关（并列取平均秩），不依赖 scipy。"""
    n = len(xs)
    if n < 3:
        return 0.0

    def ranks(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(v):
            j = i
            while j + 1 < len(v) and v[order[j + 1]] == v[order[i]]:
                j += 1
            avg = (i + j) / 2.0 + 1
            for k in range(i, j + 1):
                r[order[k]] = avg
            i = j + 1
        return r

    rx, ry = ranks(xs), ranks(ys)
    mx = sum(rx) / n
    my = sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    dx = sum((a - mx) ** 2 for a in rx) ** 0.5
    dy = sum((b - my) ** 2 for b in ry) ** 0.5
    if dx == 0 or dy == 0:
        return 0.0
    return num / (dx * dy)


def build(absent, corpus, scan_rows, kinds):
    kind_of = {}
    for it in kinds.get('items', []):
        kind_of[it['id']] = it['kind']
    top_floor = max(r['floor'] for r in scan_rows)
    rows = []
    for q in absent:
        qtext = q['q']
        best = (-1.0, '', '', 0)
        for c in corpus:
            ctext = c.get('title', '') + '。' + c.get('content', '')
            cv = cover(qtext, ctext)
            if cv > best[0]:
                best = (cv, c['id'], c.get('title', ''), lcsub(qtext, ctext))
        fr = first_refused(scan_rows, q['id'])
        rows.append({
            'id': q['id'],
            'q': qtext,
            'kind': kind_of.get(q['id'], '?'),
            'cover': round(best[0], 3),
            'near_id': best[1],
            'near_title': best[2],
            'lcsub': best[3],
            'first_refused': fr,
            # 全放过就当它在「比最高档还高」的位置，便于算相关
            'rank_floor': fr if fr is not None else top_floor + 0.05,
        })
    return rows


def show(rows):
    rows = sorted(rows, key=lambda r: (-r['rank_floor'], r['id']))
    print('%-4s %-5s %-9s %-7s %-5s %s' % ('id', '类', '首次被拒', '覆盖率', '子串', '最贴的语料'))
    for r in rows:
        fr = r['first_refused'] if r['first_refused'] is not None else '全放过'
        print('%-4s %-5s %-11s %-9s %-7s %s %s' % (
            r['id'], r['kind'], fr, '%.3f' % r['cover'], r['lcsub'],
            r['near_id'], r['near_title']))
    xs = [r['cover'] for r in rows]
    ys = [r['rank_floor'] for r in rows]
    rho = spearman(xs, ys)
    print('')
    print('覆盖率与「第一次被拒的档位」秩相关 rho = %.3f（%d 道）' % (rho, len(rows)))
    hi = [r for r in rows if r['cover'] >= 0.5]
    lo = [r for r in rows if r['cover'] < 0.5]
    def avg(g):
        return (sum(r['rank_floor'] for r in g) / len(g)) if g else float('nan')
    if hi:
        print('覆盖率 ≥0.50 的 %d 道，平均第一次被拒在 %.2f；<0.50 的 %d 道，在 %.2f' % (
            len(hi), avg(hi), len(lo), avg(lo)))
    else:
        print('14 道的字面覆盖率全在 0.50 以下（最高 %.3f），按 0.50 切不出两组——'
              '这本身就说明「字面重合」在这批题上量级很小。' % max(r['cover'] for r in rows))
        mid = sorted(r['cover'] for r in rows)[len(rows) // 2]
        above = [r for r in rows if r['cover'] >= mid]
        below = [r for r in rows if r['cover'] < mid]
        print('按中位数 %.3f 切：偏高组 %d 道平均 %.2f，偏低组 %d 道平均 %.2f' % (
            mid, len(above), avg(above), len(below), avg(below)))
    print('')
    print('读法：rho 为正说明「问句越长在语料里找到字面重叠，越晚才拒得掉」。')
    print('14 道太少，rho 只当方向看，不当显著性。')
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

    case('二字词：「路由器」→ 路由/由器', grams('路由器') == {'路由', '由器'})
    case('单字段也留', '猫' in grams('猫'))
    case('英文数字整词小写', 'be6500' in grams('BE6500 怎么样'))
    case('标点不产词', not any(',' in g or '。' in g for g in grams('甲,乙。丙')))
    case('完全重合覆盖率为 1', cover('路由器型号', '路由器型号') == 1.0)
    case('完全不相干为 0', cover('南极旅行社', '咖啡口味') == 0.0)
    case('部分重合在 0 和 1 之间',
         0 < cover('南极那趟旅行社', '青岛那趟住的是民宿') < 1)
    case('最长公共子串「那趟」=2', lcsub('南极那趟', '青岛那趟') == 2)
    case('最长公共子串 0', lcsub('abc', 'xyz') == 0)
    case('秩相关完全同向 = 1', abs(spearman([1, 2, 3, 4], [1, 2, 3, 4]) - 1.0) < 1e-9)
    case('秩相关完全反向 = -1', abs(spearman([1, 2, 3, 4], [4, 3, 2, 1]) + 1.0) < 1e-9)
    case('秩相关并列不死锁', abs(spearman([1, 1, 2], [1, 2, 3])) < 1.0)

    # first_refused
    rows = [{'floor': 0.1, 'fake_pass_ids': ['A', 'B']},
            {'floor': 0.5, 'fake_pass_ids': ['A']}]
    case('first_refused：B 在 0.5 被拒', first_refused(rows, 'B') == 0.5)
    case('first_refused：A 全放过为 None', first_refused(rows, 'A') is None)

    # build 端到端
    absent = [{'id': 'A', 'q': '南极那趟旅行社'}, {'id': 'B', 'q': '钢琴老师姓什么'}]
    corpus = [{'id': 'm1', 'title': '青岛那趟', 'content': '住的是民宿'},
              {'id': 'm2', 'title': '咖啡口味', 'content': '只喝美式'}]
    kinds = {'items': [{'id': 'A', 'kind': 'none'}, {'id': 'B', 'kind': 'none'}]}
    built = build(absent, corpus, rows, kinds)
    a = [r for r in built if r['id'] == 'A'][0]
    b = [r for r in built if r['id'] == 'B'][0]
    case('build：A 的最近邻是青岛那趟', a['near_id'] == 'm1')
    case('build：A 覆盖率高于 B', a['cover'] > b['cover'])
    case('build：A（那趟类问法）全放过、B 在 0.5 被拒',
         a['first_refused'] is None and b['first_refused'] == 0.5)
    case('build：全放过的那道 rank_floor 超过最高档', a['rank_floor'] > 0.5)
    case('build：类从 kind 表带过来', a['kind'] == 'none')

    print('')
    if ok == total:
        print('假题难度.py 自测 %d 项通过' % total)
        return 0
    print('假题难度.py 自测 %d 项里 %d 项通过' % (total, ok))
    return 1


def main():
    ap = argparse.ArgumentParser(description='假题可拒性与问句字面重合度的关系')
    ap.add_argument('--absent', default=DEF_ABSENT)
    ap.add_argument('--corpus', default=DEF_CORPUS)
    ap.add_argument('--scan', default=DEF_SCAN)
    ap.add_argument('--kind', default=DEF_KIND)
    ap.add_argument('--out', default='')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    for p in (a.absent, a.corpus, a.scan):
        if not os.path.exists(p):
            print('找不到：%s' % p)
            return 1
    absent = [json.loads(l) for l in io.open(a.absent, encoding='utf-8') if l.strip()]
    corpus = [json.loads(l) for l in io.open(a.corpus, encoding='utf-8') if l.strip()]
    scan = json.load(io.open(a.scan, encoding='utf-8'))
    kinds = json.load(io.open(a.kind, encoding='utf-8')) if os.path.exists(a.kind) else {'items': []}
    rows = build(absent, corpus, scan['rows'], kinds)
    if a.out:
        out = {'at': '2026-12-16', 'scan': os.path.basename(a.scan), 'rows': rows,
               'rho': round(spearman([r['cover'] for r in rows], [r['rank_floor'] for r in rows]), 3)}
        json.dump(out, io.open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('已写 %s' % a.out)
    return show(rows)


if __name__ == '__main__':
    raise SystemExit(main())