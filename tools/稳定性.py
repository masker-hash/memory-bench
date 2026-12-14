# -*- coding: utf-8 -*-
r"""稳定性体检：同一份库、同一份题，反复问，看哪些题的名次会飘。

为什么单独做这个（2026-12-14）：同一段代码、同一个空库结构，隔一轮重灌 @1 出过 65 和 66。
到底是「整个链路有随机性」，还是「只有个别题坐在临界点上」？这两个结论对题库的处置完全不同——
前者说明这套判分器只能看大数，后者说明只要把那几道 flaky 题标出来，剩下的题可以当硬指标用。

跑分器（run_bench.py）回答不了这个问题：`--repeat` 只重复汇总，不逐题留档；
换个写法又得重灌库，等于把「跨轮漂」和「轮内抖」搅在一起。
所以这里**只问不写**：库里已有的 118 条语料按 tag `bench-<语料id>` 认，一道题问 N 遍，逐题记名次。

用法：
  python tools\稳定性.py --base http://127.0.0.1:7818 --passes 5
  python tools\稳定性.py --base ... --passes 5 --out F:\Temp\flaky.json

输出：
  每遍 @1/@3/@5；名次有变化的题逐条列出（各遍名次 + 金标），最后给一句「几道稳、几道飘」。
"""
import argparse
import json
import os
import sys
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
QFILE = os.path.join(ROOT, 'bench', 'v2', 'questions.jsonl')


def load_q(path=QFILE):
    out = []
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def search(base, q, k=5, token='', timeout=20):
    url = base.rstrip('/') + '/v1/search?q=' + urllib.parse.quote(q) + '&k=%d&scope=bench' % k
    req = urllib.request.Request(url, headers={'Accept': 'application/json'})
    if token:
        req.add_header('Authorization', 'Bearer %s' % token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8', 'replace')) or {}


def ranks_of(res, golds):
    """金标在这一次结果里排第几（1 起，没进前 k 记 0）。认 tags 里的 bench-<语料id>。"""
    items = res.get('results') or res.get('hits') or res.get('items') or []
    tag2rank = {}
    for n, it in enumerate(items, 1):
        if not isinstance(it, dict):
            continue
        for t in (it.get('tags') or []):
            if isinstance(t, str) and t.startswith('bench-'):
                tag2rank.setdefault(t[len('bench-'):], n)
    return [tag2rank.get(g, 0) for g in golds]


def main():
    ap = argparse.ArgumentParser(description='稳定性体检：只问不写，逐题看名次飘不飘')
    ap.add_argument('--base', default='http://127.0.0.1:7818')
    ap.add_argument('--passes', type=int, default=5)
    ap.add_argument('--k', type=int, default=5)
    ap.add_argument('--token', default='')
    ap.add_argument('--out', default='')
    ap.add_argument('--only-flaky', action='store_true', help='只打飘的，稳定的不铺开')
    a = ap.parse_args()

    qs = load_q()
    if not qs:
        raise SystemExit('题库读不出来：%s' % QFILE)
    print('题库 %d 题，问 %d 遍（只问不写）' % (len(qs), a.passes))

    per_pass = []
    per_q = {q['id']: [] for q in qs}
    for p in range(1, a.passes + 1):
        hits1 = hits3 = hits5 = 0
        for q in qs:
            try:
                res = search(a.base, q['q'], a.k, a.token)
            except Exception as e:
                raise SystemExit('第 %d 遍问「%s」时挂了：%s' % (p, q['id'], e))
            rk = ranks_of(res, q['gold'])
            best = min([r for r in rk if r] or [0])
            per_q[q['id']].append(best)
            if best == 1:
                hits1 += 1
            if 0 < best <= 3:
                hits3 += 1
            if 0 < best <= 5:
                hits5 += 1
        per_pass.append((hits1, hits3, hits5))
        print('  第 %d 遍  @1 %d  @3 %d  @5 %d' % (p, hits1, hits3, hits5))

    a1s = [x[0] for x in per_pass]
    flaky = [(qid, rk) for qid, rk in per_q.items() if len(set(rk)) > 1]
    qmap = {q['id']: q for q in qs}
    print('')
    print('@1 各遍：%s（最大差 %d 道）' % (' / '.join(str(x) for x in a1s), max(a1s) - min(a1s)))
    print('名次稳的 %d 道，飘的 %d 道' % (len(qs) - len(flaky), len(flaky)))
    for qid, rk in flaky:
        q = qmap[qid]
        print('  %-6s %-6s 各遍名次 %s   gold=%s  %s' % (
            qid, q.get('band', ''), ' '.join(str(x) for x in rk), ','.join(q['gold']), q['q']))
    if not flaky:
        print('  一道都没飘：这套题在同一个库上是确定性的，飘只来自重灌库。')

    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump({'passes': a.passes, 'per_pass': per_pass,
                       'flaky': {qid: rk for qid, rk in flaky},
                       'stable': len(qs) - len(flaky)}, f, ensure_ascii=False, indent=1)
        print('')
        print('已写 %s' % a.out)


if __name__ == '__main__':
    main()