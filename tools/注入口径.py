# -*- coding: utf-8 -*-
r"""注入口径：产品真正走的是 /v1/inject，我们一直报的是 /v1/search 的分。

为什么要量（2026-12-16 凌晨四）：
  题库所有分数（@1 71、MRR 0.831）都是 `/v1/search?k=5` 量出来的。
  可产品里每一轮自动注入走的是 `/v1/inject`：带意图门（gate）、带分数门槛（floor）、
  按字符预算裁剪、条数还能 refill——**这是另一条链**。
  两条链排序一样吗？inject 下 @1 还是 71 吗？它会不会干脆不给条目（count=0）？
  不量清楚，「71」就只是尺子上的数，不是用户看到的那条。

  这一节量三件事：
    1. 同一批题，inject 下的 @1 / @3 / @5 / MRR，与 search 逐题比。
    2. inject 返回几条（n 是提示不是硬上限，会 refill）、有没有返回 0 条。
    3. floor / n 改了，分数怎么动（这两个是产品侧真能调的旋钮）。

用法：
  python tools\注入口径.py --base http://192.168.1.5:7830 --token X --n 3 --floor 0.12 --out bench\results\inject_3.json
  python tools\注入口径.py --selftest
"""
import argparse
import importlib.util
import json
import os
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def load_cc():
    return _load('cc', os.path.join(HERE, '并发压测.py'))


def inject(base, token, q, n=3, floor=0.12, chars=900, scope='bench', timeout=30):
    """问一次 /v1/inject，返回 (ids, 原始响应, 客户端毫秒)。ids 是库自己的记忆 id。"""
    url = (base.rstrip('/') + '/v1/inject?q=' + urllib.parse.quote(q)
           + '&n=%d&floor=%s&chars=%d' % (n, floor, chars))
    if scope:
        url += '&scope=' + urllib.parse.quote(scope)
    req = urllib.request.Request(url, headers={'Accept': 'application/json'})
    if token:
        req.add_header('Authorization', 'Bearer ' + token)
    t = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        j = json.loads(r.read().decode('utf-8', 'replace')) or {}
    ms = (time.perf_counter() - t) * 1000
    ids = [it.get('id') for it in (j.get('items') or []) if isinstance(it, dict) and it.get('id')]
    return ids, j, ms


def ranks_of(picked, back, ids_of):
    """把每道题的金标名次算出来。ids_of(q) 返回该题库内 id 序列。"""
    rows = []
    for q in picked:
        got = [back.get(x, x) for x in ids_of(q)]
        rank = 99
        for g in q['gold']:
            if g in got:
                rank = min(rank, got.index(g) + 1)
        rows.append({'id': q['id'], 'band': q['band'], 'rank': rank, 'n': len(got)})
    return rows


def score(rows):
    n = len(rows)
    hit = lambda k: sum(1 for r in rows if r['rank'] <= k)
    mrr = sum(1.0 / r['rank'] if r['rank'] <= 5 else 0.0 for r in rows) / n if n else 0.0
    return {'n': n, 'hit@1': hit(1), 'hit@3': hit(3), 'hit@5': hit(5),
            'mrr': round(mrr, 3), 'empty': sum(1 for r in rows if r['n'] == 0)}


def main():
    ap = argparse.ArgumentParser(description='注入口径：产品走的 /v1/inject 下，@1 还是不是那个数')
    ap.add_argument('--base', default='http://192.168.1.5:7830')
    ap.add_argument('--token', default='')
    ap.add_argument('--n', type=int, default=3, help='注入条数提示（默认 3，产品默认）')
    ap.add_argument('--floor', default='0.12', help='分数门槛（默认 0.12，产品默认）')
    ap.add_argument('--chars', type=int, default=900, help='字符预算（默认 900）')
    ap.add_argument('--set', type=int, default=100)
    ap.add_argument('--base-run', default='bench/results/v52_114.json', help='search 口径的成绩单，用来逐题比')
    ap.add_argument('--out', default='')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    cc = load_cc()
    rb, fp = cc.load_run_bench(), cc.load_fupao()
    corpus = rb.load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'corpus.jsonl'))
    questions = rb.load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'questions.jsonl'))
    picked = rb.pick_qset(questions, a.set)
    mapping = fp.build_mapping(a.base, corpus, a.token)
    back = {mapping[c]: c for c in mapping}

    client_ms, server_ms, counts = [], [], []
    rows = []

    def ids_of(q):
        ids, j, ms = inject(a.base, a.token, q['q'], a.n, a.floor, a.chars)
        client_ms.append(ms)
        if j.get('took_ms') is not None:
            server_ms.append(float(j['took_ms']))
        counts.append(len(ids))
        return ids

    for q in picked:
        got = [back.get(x, x) for x in ids_of(q)]
        rank = 99
        for g in q['gold']:
            if g in got:
                rank = min(rank, got.index(g) + 1)
        rows.append({'id': q['id'], 'band': q['band'], 'rank': rank, 'n': len(got)})

    s = score(rows)
    print('inject n=%d floor=%s chars=%d：@1 %d / @3 %d / @5 %d  MRR %.3f  返回 0 条 %d 道'
          % (a.n, a.floor, a.chars, s['hit@1'], s['hit@3'], s['hit@5'], s['mrr'], s['empty']))
    print('  返回条数：最多 %d、最少 %d、中位 %d（n 是提示，会 refill）'
          % (max(counts), min(counts), sorted(counts)[len(counts) // 2]))
    print('  延迟：客户端 p50 %.1f ms，服务端 took_ms p50 %.1f ms'
          % (cc.pct(client_ms, 0.5), cc.pct(server_ms, 0.5) if server_ms else 0))

    # 与 search 口径逐题比
    bp = a.base_run if os.path.isabs(a.base_run) else os.path.join(ROOT, a.base_run)
    cmp = {}
    if os.path.exists(bp):
        with open(bp, encoding='utf-8') as f:
            d = json.load(f)
        srows = [r for r in (d.get('detail') or {}).get('http') or [] if r.get('band') != 'absent']
        by = {r['id']: r['rank'] for r in srows}
        ss = {'hit@1': sum(1 for r in srows if r['rank'] == 1),
              'hit@3': sum(1 for r in srows if r['rank'] <= 3),
              'hit@5': sum(1 for r in srows if r['rank'] <= 5),
              'n': len(srows)}
        diffs = [(r['id'], by.get(r['id']), r['rank']) for r in rows if by.get(r['id']) != r['rank']]
        cmp = {'search': ss, 'diff': diffs}
        print('')
        print('  search 口径（同库同题）：@1 %d / @3 %d / @5 %d（%d 道）'
              % (ss['hit@1'], ss['hit@3'], ss['hit@5'], ss['n']))
        print('  逐题名次变过的 %d 道：%s' % (len(diffs), ' '.join('%s %s→%s' % d for d in diffs[:12])))
    print('')

    if a.out:
        out = {'at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'base': a.base,
               'n': a.n, 'floor': a.floor, 'chars': a.chars, 'set': a.set,
               'corpus_n': len(corpus), 'corpus_fp': rb.corpus_fp(corpus),
               'summary': s, 'rows': rows, 'compare': cmp,
               'latency': {'client_p50': round(cc.pct(client_ms, 0.5), 1),
                           'client_p99': round(cc.pct(client_ms, 0.99), 1),
                           'server_p50': round(cc.pct(server_ms, 0.5), 1) if server_ms else 0.0}}
        op = a.out if os.path.isabs(a.out) else os.path.join(ROOT, a.out)
        os.makedirs(os.path.dirname(op), exist_ok=True)
        with open(op, 'w', encoding='utf-8') as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print('已写 %s' % os.path.relpath(op, ROOT))
    return 0


def selftest():
    """假服务：按 query 里带的字返回不同条数与顺序，验名次、MRR、0 条计数。
    守三件事：金标不在前五就该 99、count=0 能被数出来、MRR 算法对。"""
    import http.server
    import socketserver

    ok = True
    cc = load_cc()

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get('q', [''])[0]
            if q == '空':
                items = []
            elif q == '第二':
                items = [{'id': 'mid-2'}, {'id': 'mid-1'}]
            else:
                items = [{'id': 'mid-1'}, {'id': 'mid-2'}, {'id': 'mid-3'}]
            body = json.dumps({'items': items, 'took_ms': 7}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = socketserver.ThreadingTCPServer(('127.0.0.1', 0), H)
    base = 'http://127.0.0.1:%d' % srv.server_address[1]
    import threading
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    ids, j, ms = inject(base, '', '第一', 3, 0.12, 900, scope='')
    if ids != ['mid-1', 'mid-2', 'mid-3'] or ms <= 0 or j.get('took_ms') != 7:
        print('  [错] 基本调用不对：ids=%s ms=%s' % (ids, ms))
        ok = False

    picked = [{'id': 'Q1', 'band': 'fact', 'q': '第一', 'gold': ['m1']},
              {'id': 'Q2', 'band': 'fact', 'q': '第二', 'gold': ['m1']},
              {'id': 'Q3', 'band': 'fact', 'q': '空', 'gold': ['m1']}]
    back = {'mid-1': 'm1', 'mid-2': 'm2', 'mid-3': 'm3'}
    rows = ranks_of(picked, back, lambda q: inject(base, '', q['q'], 3, 0.12, 900, scope='')[0])
    if [r['rank'] for r in rows] != [1, 2, 99]:
        print('  [错] 名次该是 1 / 2 / 99，实际 %s' % [r['rank'] for r in rows])
        ok = False
    s = score(rows)
    if s['hit@1'] != 1 or s['hit@3'] != 2 or s['hit@5'] != 2:
        print('  [错] 命中数不对：%s' % s)
        ok = False
    if s['empty'] != 1:
        print('  [错] 0 条的那道要数出来：%s' % s)
        ok = False
    want_mrr = round((1 / 1 + 1 / 2 + 0) / 3, 3)
    if abs(s['mrr'] - want_mrr) > 1e-9:
        print('  [错] MRR 该是 %s，算成 %s' % (want_mrr, s['mrr']))
        ok = False

    srv.shutdown()
    print('  自测%s' % ('通过' if ok else '不通过'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main() or 0)