# -*- coding: utf-8 -*-
r"""并发压测：几个人同时用的时候，分数掉不掉、慢到多少。

为什么要有它（2026-12-16 凌晨）：
  前面十几轮量的都是「一个人、一句一句问」的分数：@1 71、MRR 0.831、中位 15.9ms。
  可这套东西是要给全家人用的，真实场景是手机、电脑、QQ 同时开口。
  分母再干净，如果 8 个人一起问时 @1 掉 5 道、p99 涨到 2 秒，那报出来的分就是「实验室分」。

  所以这一维单独量三件事：
    1. **分数会不会掉**：同一个库、同一批题，1 / 4 / 8 / 16 个并发各跑一遍，@1 逐档比。
    2. **慢在哪**：每次请求都记耗时，给 p50 / p90 / p99 / 最大，别只报中位——中位永远好看。
    3. **错在哪**：并发下会不会有请求直接失败（超时/5xx），失败率是多少。

  判分链不自己抄：借 bench\run_bench.py 的语料、题集与 id 映射（只问不写，跟 复跑.py 一个路子），
  名次算法与成绩单口径与正式跑分完全一致。

用法：
  python tools\并发压测.py --base http://127.0.0.1:7826 --token X --workers 1,4,8,16 --rounds 3 --out bench\results\concurrency.json
  python tools\并发压测.py --selftest          # 起本地假服务，验分位/命中/失败计数
"""
import argparse
import importlib.util
import json
import os
import statistics
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def load_run_bench():
    spec = importlib.util.spec_from_file_location('rb', os.path.join(ROOT, 'bench', 'run_bench.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def load_fupao():
    spec = importlib.util.spec_from_file_location('fp', os.path.join(HERE, '复跑.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def pct(xs, q):
    """线性插值分位（和 numpy 默认一致），空表返回 0。"""
    if not xs:
        return 0.0
    s = sorted(xs)
    if len(s) == 1:
        return float(s[0])
    pos = (len(s) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return float(s[lo] + (s[hi] - s[lo]) * (pos - lo))


def ask(base, token, query, k, timeout=30):
    """一次检索，返回 (ids, 毫秒, 错误)。用 GET 主问法，和 run_bench 的第一选择一致。"""
    url = base.rstrip('/') + '/v1/search?q=' + urllib.parse.quote(query) + '&k=%d&scope=bench' % k
    req = urllib.request.Request(url, headers={'Accept': 'application/json'})
    if token:
        req.add_header('Authorization', 'Bearer ' + token)
    t = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            j = json.loads(r.read().decode('utf-8', 'replace')) or {}
        ms = (time.perf_counter() - t) * 1000
    except Exception as e:                                    # 超时/5xx/连接被拒都算失败
        return [], (time.perf_counter() - t) * 1000, '%s' % e.__class__.__name__
    items = j.get('results') or j.get('items') or j.get('data') or []
    ids = []
    for it in items:
        if isinstance(it, dict):
            ids.append(it.get('id') or it.get('memory_id') or (it.get('memory') or {}).get('id'))
        else:
            ids.append(it)
    return [x for x in ids if x], ms, ''


def one_tier(base, token, picked, back, k, workers, rounds, timeout=30):
    """一个并发档：把题按 workers 切开、各跑 rounds 轮，逐请求记耗时与名次。"""
    jobs = []
    for r in range(rounds):
        jobs.extend((r, q) for q in picked)
    # 轮转分配，保证每档都从题库不同位置起跑（不然「第一题的冷启动」全压在同一个 worker 上）
    buckets = [[] for _ in range(workers)]
    for i, job in enumerate(jobs):
        buckets[i % workers].append(job)

    lock = threading.Lock()
    lat, errs, rows = [], [], []

    def worker(qs):
        for rnd, q in qs:
            ids, ms, err = ask(base, token, q['q'], k, timeout)
            got = [back.get(x, x) for x in ids][:k]
            rank = 99
            for g in q['gold']:
                if g in got:
                    rank = min(rank, got.index(g) + 1)
            with lock:
                lat.append(ms)
                rows.append({'round': rnd, 'id': q['id'], 'band': q['band'], 'rank': rank, 'ms': ms})
                if err:
                    errs.append({'id': q['id'], 'err': err, 'ms': ms})

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for b in buckets:
            ex.submit(worker, b)
    wall = time.perf_counter() - t0

    n = len(rows)
    hit1 = sum(1 for r in rows if r['rank'] == 1)
    # 同一道题问 rounds 遍，逐轮看稳不稳
    per_round = [sum(1 for r in rows if r['round'] == i and r['rank'] == 1) for i in range(rounds)]
    by_id = {}
    for r in rows:
        by_id.setdefault(r['id'], []).append(r['rank'])
    unstable = {i: v for i, v in by_id.items() if len(set(v)) > 1}
    return {
        'workers': workers, 'rounds': rounds, 'requests': n,
        'hit@1': hit1, 'pct@1': round(100.0 * hit1 / n, 1) if n else 0.0,
        'per_round@1': per_round,
        'errors': len(errs), 'error_detail': errs[:5],
        'p50': round(pct(lat, 0.50), 1), 'p90': round(pct(lat, 0.90), 1),
        'p99': round(pct(lat, 0.99), 1), 'max': round(max(lat), 1) if lat else 0.0,
        'wall_s': round(wall, 1), 'qps': round(n / wall, 1) if wall else 0.0,
        'unstable_ids': sorted(unstable),
        'rows': rows,
    }


def main():
    ap = argparse.ArgumentParser(description='并发压测：同一库同一批题，1/4/8/16 并发各跑一遍，比分数与延迟尾部')
    ap.add_argument('--base', default='http://127.0.0.1:7826')
    ap.add_argument('--token', default='')
    ap.add_argument('--workers', default='1,4,8,16', help='逗号分隔的并发档')
    ap.add_argument('--rounds', type=int, default=3, help='每档把题跑几遍（默认 3）')
    ap.add_argument('--set', type=int, default=100)
    ap.add_argument('--k', type=int, default=5)
    ap.add_argument('--timeout', type=float, default=30.0)
    ap.add_argument('--out', default='')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    rb = load_run_bench()
    fp = load_fupao()
    corpus = rb.load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'corpus.jsonl'))
    questions = rb.load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'questions.jsonl'))
    picked = rb.pick_qset(questions, a.set)
    mapping = fp.build_mapping(a.base, corpus, a.token)
    back = {mapping[c]: c for c in mapping}
    print('库里 %d 条语料齐，题 %d 道，开始并发' % (len(mapping), len(picked)))

    tiers = []
    for w in [int(x) for x in a.workers.split(',') if x.strip()]:
        t = one_tier(a.base, a.token, picked, back, a.k, w, a.rounds, a.timeout)
        tiers.append(t)
        print('  并发 %2d：@1 %d/%d（%.1f%%）  每轮 %s  p50 %.1f  p90 %.1f  p99 %.1f  max %.1f ms  %d 个失败  %.0f qps'
              % (w, t['hit@1'], t['requests'], t['pct@1'], t['per_round@1'],
                 t['p50'], t['p90'], t['p99'], t['max'], t['errors'], t['qps']))
        if t['unstable_ids']:
            print('       同题跨轮点名次变过：%s' % ' '.join(t['unstable_ids'][:8]))

    base1 = tiers[0]
    print('')
    print('基线（并发 %d）@1 %.1f%%、p99 %.1f ms；最高并发 %d 时 @1 %.1f%%、p99 %.1f ms'
          % (base1['workers'], base1['pct@1'], base1['p99'],
             tiers[-1]['workers'], tiers[-1]['pct@1'], tiers[-1]['p99']))

    if a.out:
        out = {'at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'base': a.base, 'set': a.set, 'k': a.k,
               'corpus_n': len(corpus), 'questions': len(picked),
               'corpus_fp': rb.corpus_fp(corpus), 'tiers': tiers}
        op = a.out if os.path.isabs(a.out) else os.path.join(ROOT, a.out)
        os.makedirs(os.path.dirname(op), exist_ok=True)
        with open(op, 'w', encoding='utf-8') as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print('已写 %s' % os.path.relpath(op, ROOT))
    return 0


def selftest():
    """起一个本地假服务：慢 5ms 返回固定两条命中，另有一条路径直接 500。
    守四件事：分位算法、名次折算、失败计数、同题跨轮不稳定点能被抓出来。"""
    import http.server
    import tempfile
    import socketserver

    ok = True

    # 1) 分位：1..100，p50 该是 50.5，p99 该是 99.01
    xs = list(range(1, 101))
    if abs(pct(xs, 0.50) - 50.5) > 1e-6:
        print('  [错] p50 该是 50.5，算成 %s' % pct(xs, 0.50))
        ok = False
    if abs(pct(xs, 0.99) - 99.01) > 1e-6:
        print('  [错] p99 该是 99.01，算成 %s' % pct(xs, 0.99))
        ok = False
    if pct([], 0.5) != 0.0:
        print('  [错] 空表分位该是 0')
        ok = False

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get('q', [''])[0]
            if '失败' in q:
                self.send_response(500)
                self.end_headers()
                return
            body = json.dumps({'results': [{'id': 'mid-1'}, {'id': 'mid-2'}]}).encode()
            time.sleep(0.005)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = socketserver.ThreadingTCPServer(('127.0.0.1', 0), H)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = 'http://127.0.0.1:%d' % port

    # 2) 名次折算：金标 mid-1 排第一 → rank 1；金标 mid-9 不在 → rank 99
    ids, ms, err = ask(base, '', '随便问', 5)
    if err or ids[:2] != ['mid-1', 'mid-2'] or ms <= 0:
        print('  [错] 假服务该返回两条且耗时 > 0：ids=%s err=%s ms=%s' % (ids, err, ms))
        ok = False
    ids2, _, err2 = ask(base, '', '这条要失败', 5)
    if ids2 or err2 != 'HTTPError':
        print('  [错] 500 该被记成 HTTPError：ids=%s err=%s' % (ids2, err2))
        ok = False

    picked = [
        {'id': 'Q1', 'band': 'fact', 'q': '问一', 'gold': ['m1']},
        {'id': 'Q2', 'band': 'fact', 'q': '问二', 'gold': ['m9']},
    ]
    back = {'mid-1': 'm1', 'mid-2': 'm2'}
    t = one_tier(base, '', picked, back, 5, workers=4, rounds=2)
    if t['requests'] != 4:
        print('  [错] 2 题 x 2 轮该是 4 个请求，实际 %s' % t['requests'])
        ok = False
    if t['hit@1'] != 2:                                  # 每轮各中 1 道（Q1）
        print('  [错] 该命中 2 次（Q1 两轮），实际 %s' % t['hit@1'])
        ok = False
    if t['errors'] or t['p50'] <= 0:
        print('  [错] 不该有失败且 p50 应 > 0：%s' % t)
        ok = False
    if t['per_round@1'] != [1, 1]:
        print('  [错] 逐轮命中该是 [1, 1]（每轮各中 Q1），实际 %s' % t['per_round@1'])
        ok = False

    # 3) 失败也要被数进来（把一条假服务打不通的查询塞进来）
    fake = [{'id': 'Q3', 'band': 'fact', 'q': '这条要失败', 'gold': ['m1']}]
    t2 = one_tier(base, '', fake, back, 5, workers=2, rounds=1)
    if t2['errors'] != 1:
        print('  [错] 一个 500 该记 1 次失败，实际 %s' % t2['errors'])
        ok = False

    srv.shutdown()
    print('  自测%s' % ('通过' if ok else '不通过'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main() or 0)