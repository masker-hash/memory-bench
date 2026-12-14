# -*- coding: utf-8 -*-
r"""写入压测：后台在写的时候，家里人问一句要多等多少。

为什么要有它（2026-12-16 凌晨二）：
  `docs\并发-20261215.md` 只量了读：并发不改名次，但检索是串行的，八个人一起问就排队。
  可库里真正会「动」的还有一侧——**写**：夜里提炼、导入旧记录、家人随手记一条，
  这些都在往库里塞东西，而塞一条要算向量、判重、建边。
  所以真问题不是「写多快」，而是：**写的时候，读会不会被拖住。**

  这一节量三段：
    A 纯读：W 路并发只问不写，作为基线。
    B 纯写：顺着灌 N 条，看写入 p50 / 吞吐 / 被去重拦掉多少。
    C 混合：一边 W 路并发在读、一边往里写，看读的 p50 抬多少、写自己慢多少。

  读的那套口径不自己抄：借 `tools\并发压测.py` 的 ask / pct / one_tier，
  与上一节完全同源，两个节的数可以直接比。

用法：
  python tools\写入压测.py --base http://192.168.1.5:7828 --token X --writes 200 --readers 8 --out bench\results\write_load.json
  python tools\写入压测.py --selftest
"""
import argparse
import importlib.util
import json
import os
import sys
import threading
import time
import urllib.error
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


def load_noise():
    return _load('nz', os.path.join(HERE, '规模压力.py'))


def post_memory(base, token, title, content, kind='fact', scope='bench-load', timeout=60):
    """写一条，返回 (毫秒, created, reason)。created=False + reason 是库自己判的重复。"""
    body = json.dumps({'title': title, 'content': content, 'kind': kind,
                       'scope': scope, 'tags': ['load']}).encode('utf-8')
    req = urllib.request.Request(base.rstrip('/') + '/v1/memories', data=body,
                                 headers={'Content-Type': 'application/json', 'Accept': 'application/json'})
    if token:
        req.add_header('Authorization', 'Bearer ' + token)
    t = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            j = json.loads(r.read().decode('utf-8', 'replace')) or {}
        ms = (time.perf_counter() - t) * 1000
    except Exception as e:
        return (time.perf_counter() - t) * 1000, None, '%s' % e.__class__.__name__
    return ms, bool(j.get('created')), j.get('reason') or ''


def write_phase(base, token, rows, tag=''):
    """顺着写一批，返回统计。"""
    lat, created, dup, fail = [], 0, {}, 0
    for r in rows:
        # 语料里每条都带发生日期；不把日期写进正文的话，同一组「谁+做了什么」会被判成完全重复，
        # 量出来的是「库拒绝一模一样的字」，不是「近似去重有多凶」。所以正文带上日期，让每条真的不同。
        content = r['content'] + ('（%s）' % r['t'] if r.get('t') else '')
        ms, ok, reason = post_memory(base, token, r['title'], content, r.get('kind', 'fact'))
        lat.append(ms)
        if ok is None:
            fail += 1
        elif ok:
            created += 1
        else:
            dup[reason or 'no-id'] = dup.get(reason or 'no-id', 0) + 1
    cc = load_cc()
    n = len(rows)
    return {'writes': n, 'created': created, 'deduped': sum(dup.values()), 'dedup_detail': dup,
            'fail': fail,
            'p50': round(cc.pct(lat, 0.5), 1), 'p90': round(cc.pct(lat, 0.9), 1),
            'p99': round(cc.pct(lat, 0.99), 1), 'max': round(max(lat), 1) if lat else 0.0,
            'per_s': round(n / (sum(lat) / 1000.0), 1) if lat and sum(lat) > 0 else 0.0}


def main():
    ap = argparse.ArgumentParser(description='写入压测：纯读基线 / 纯写 / 读写混合三段，看写会不会拖住读')
    ap.add_argument('--base', default='http://192.168.1.5:7828')
    ap.add_argument('--token', default='')
    ap.add_argument('--writes', type=int, default=200, help='每段写多少条（默认 200）')
    ap.add_argument('--readers', type=int, default=8, help='读侧并发（默认 8）')
    ap.add_argument('--rounds', type=int, default=1)
    ap.add_argument('--set', type=int, default=100)
    ap.add_argument('--k', type=int, default=5)
    ap.add_argument('--seed', type=int, default=31)
    ap.add_argument('--out', default='')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    cc, nz = load_cc(), load_noise()
    rb = cc.load_run_bench()
    fp = cc.load_fupao()
    corpus = rb.load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'corpus.jsonl'))
    questions = rb.load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'questions.jsonl'))
    picked = rb.pick_qset(questions, a.set)
    mapping = fp.build_mapping(a.base, corpus, a.token)
    back = {mapping[c]: c for c in mapping}
    print('库里 %d 条语料齐，题 %d 道；读侧 %d 并发，写侧 %d 条' % (len(mapping), len(picked), a.readers, a.writes))

    # A 纯读基线（先跑一遍热身，丢掉；再跑一遍记数）
    cc.one_tier(a.base, a.token, picked, back, a.k, a.readers, 1)
    base_t = cc.one_tier(a.base, a.token, picked, back, a.k, a.readers, a.rounds)
    print('  A 纯读：@1 %d/%d  p50 %.1f  p99 %.1f ms  %.0f qps'
          % (base_t['hit@1'], base_t['requests'], base_t['p50'], base_t['p99'], base_t['qps']))

    # B 纯写
    rows_b = nz.gen(a.writes, a.seed)
    wb = write_phase(a.base, a.token, rows_b)
    print('  B 纯写：%d 条，成 %d / 去重 %d / 失败 %d  p50 %.1f  p99 %.1f ms  %.1f 条/秒'
          % (wb['writes'], wb['created'], wb['deduped'], wb['fail'], wb['p50'], wb['p99'], wb['per_s']))

    # C 混合：写线程先起，读同时跑；读完等写收尾
    rows_c = nz.gen(a.writes, a.seed + 1)
    box = {}

    def _write():
        box['w'] = write_phase(a.base, a.token, rows_c)

    th = threading.Thread(target=_write)
    t0 = time.perf_counter()
    th.start()
    mixed = cc.one_tier(a.base, a.token, picked, back, a.k, a.readers, a.rounds)
    th.join()
    wall = time.perf_counter() - t0
    wc = box.get('w', {})
    print('  C 混合：读 p50 %.1f（纯读 %.1f）  p99 %.1f（纯读 %.1f）  写 p50 %.1f  整段 %.1fs'
          % (mixed['p50'], base_t['p50'], mixed['p99'], base_t['p99'], wc.get('p50', 0), wall))
    up50 = round(mixed['p50'] / base_t['p50'], 2) if base_t['p50'] else 0
    up99 = round(mixed['p99'] / base_t['p99'], 2) if base_t['p99'] else 0
    print('    读 p50 抬 %s 倍、p99 抬 %s 倍；写 p50 从 %.1f 到 %.1f ms'
          % (up50, up99, wb['p50'], wc.get('p50', 0)))

    if a.out:
        out = {'at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'base': a.base, 'k': a.k,
               'corpus_n': len(corpus), 'questions': len(picked), 'corpus_fp': rb.corpus_fp(corpus),
               'read_baseline': base_t, 'write_pure': wb, 'mixed_read': mixed, 'mixed_write': wc,
               'read_p50_ratio': up50, 'read_p99_ratio': up99, 'mixed_wall_s': round(wall, 1)}
        op = a.out if os.path.isabs(a.out) else os.path.join(ROOT, a.out)
        os.makedirs(os.path.dirname(op), exist_ok=True)
        with open(op, 'w', encoding='utf-8') as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print('已写 %s' % os.path.relpath(op, ROOT))
    return 0


def selftest():
    """假服务：读 5ms 返回两条、写 20ms 建成功；带「重复」的写返回 created=false。
    守四件事：写入耗时/去重计数/失败计数/混合段两侧都记到数。"""
    import http.server
    import socketserver
    import urllib.parse

    ok = True
    cc = load_cc()

    # 分位复用并发压测的，这里只验它没接错
    if abs(cc.pct([1, 2, 3, 4, 5], 0.5) - 3.0) > 1e-9:
        print('  [错] 分位接错了：%s' % cc.pct([1, 2, 3, 4, 5], 0.5))
        ok = False

    class H(http.server.BaseHTTPRequestHandler):
        def _send(self, obj, code=200, delay=0.0):
            body = json.dumps(obj).encode()
            time.sleep(delay)
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._send({'results': [{'id': 'mid-1'}, {'id': 'mid-2'}]}, delay=0.005)

        def do_POST(self):
            n = int(self.headers.get('Content-Length') or 0)
            body = json.loads(self.rfile.read(n).decode('utf-8', 'replace') or '{}')
            if '炸' in (body.get('title') or ''):
                self._send({'error': 'x'}, code=500)
                return
            if '重复' in (body.get('title') or ''):
                self._send({'created': False, 'reason': 'exact-duplicate'}, delay=0.02)
                return
            self._send({'id': 'mem_x', 'created': True}, delay=0.02)

        def log_message(self, *a):
            pass

    srv = socketserver.ThreadingTCPServer(('127.0.0.1', 0), H)
    base = 'http://127.0.0.1:%d' % srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    rows = [{'title': '正常一', 'content': 'c', 'kind': 'fact'},
            {'title': '重复一', 'content': 'c', 'kind': 'fact'},
            {'title': '炸一', 'content': 'c', 'kind': 'fact'}]
    w = write_phase(base, '', rows)
    if w['created'] != 1 or w['deduped'] != 1 or w['fail'] != 1:
        print('  [错] 该是 成1/去重1/失败1，实际 %s' % w)
        ok = False
    if not (15 <= w['p50'] <= 40):
        print('  [错] 写 p50 该在 20ms 附近，实际 %s' % w['p50'])
        ok = False

    picked = [{'id': 'Q1', 'band': 'fact', 'q': '问一', 'gold': ['m1']},
              {'id': 'Q2', 'band': 'fact', 'q': '问二', 'gold': ['m2']}]
    back = {'mid-1': 'm1', 'mid-2': 'm2'}
    t = cc.one_tier(base, '', picked, back, 2, workers=2, rounds=1)
    if t['requests'] != 2 or t['hit@1'] != 1:
        print('  [错] 读侧该 2 请求、只中 1（Q2 的金标排第二），实际 %s' % t)
        ok = False

    # 混合：起写线程 + 同时读，两侧都要有数
    box = {}

    def _w():
        box['w'] = write_phase(base, '', [{'title': '正常%d' % i, 'content': 'c'} for i in range(5)])

    th = threading.Thread(target=_w)
    th.start()
    m = cc.one_tier(base, '', picked, back, 2, workers=2, rounds=1)
    th.join()
    if m['requests'] != 2 or not box.get('w') or box['w']['created'] != 5:
        print('  [错] 混合段两侧都要有数：读 %s 写 %s' % (m, box.get('w')))
        ok = False

    srv.shutdown()
    print('  自测%s' % ('通过' if ok else '不通过'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main() or 0)