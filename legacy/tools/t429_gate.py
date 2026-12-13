#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T-429 闸门执行器（容器内跑，只做测量与一次受控清理）。

四道闸门：
  title  40 题标题回查（R@1/R@10）
  ruler  80 题尺子（pass@1 / pass@3 / 逐题名次退步）
  burst  回放 191 次写 + 30 次并发检索（超时/丢条/spill）
  c6     三视角探针（裸主令牌 / raw+维护密钥 / 桌面钥匙）

用法：
  python /data/tools/t429_gate.py --gate all            # 跑全部，与基线比对
  python /data/tools/t429_gate.py --gate all --freeze   # 冻结基线（第一次用）
  python /data/tools/t429_gate.py --gate title --target-quality 0.95

输出：一行 JSON，字段 gate/value/threshold/pass/detail/at；退出码 0=过，2=不过。
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

DB = '/data/mnemo.db'
BASE_FILE = '/data/tools/_t429_gates_base.json'
SPILL = '/data/short_spill.jsonl'
BANK = '/data/tools/ruler_80_v5_fp.json'
URL = 'http://127.0.0.1:7788/v1/search'
WRITE = 'http://127.0.0.1:7788/v1/short/write'
TOK = os.environ.get('MNEMO_TOKEN') or ''
DESK = 'desk_ebd2fc8eae98c7f675c40dd66c0c003f'


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%S')


def ro():
    c = sqlite3.connect('file:%s?mode=ro' % DB, uri=True)
    c.row_factory = sqlite3.Row
    return c


def search(q, k=10, tok=None, extra=None, timeout=30, owner_hdr=True):
    h = {'Authorization': 'Bearer ' + (tok or TOK), 'Content-Type': 'application/json'}
    # 2026-12-10（S1-5）：ruler/title/burst 三条闸门量的是"系统答不答得出"，
    # 不带这个头 vis_filter 会把 owner 档条目整条剔掉（实测 Q49/Q78 被判 99，
    # pass1 从 57 掉到 52）。c6 量的是"只拿令牌、不声明客户端时能不能看到 owner 档"，
    # 它必须不带这个头——否则三个探针全变 true，c6 永远红（实测 ok=false）。
    if owner_hdr:
        h['x-mnemo-client'] = 'doubao-workbench'
    h.update(extra or {})
    body = json.dumps({'query': q, 'k': k}, ensure_ascii=False).encode()
    req = urllib.request.Request(URL, data=body, headers=h, method='POST')
    st = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read().decode('utf-8', 'replace'))
    return d, (time.time() - st) * 1000


def gate_title(n=40):
    con = ro()
    rows = con.execute(
        "SELECT id,title FROM memory WHERE state='active' AND kind!='doc_chunk' "
        "AND length(title)>=8 AND title NOT LIKE '%日记%'").fetchall()
    random.seed(7)
    samp = random.sample(rows, min(n, len(rows)))
    r1 = r3 = r10 = 0
    lat = []
    for r in samp:
        try:
            d, ms = search(r['title'], 10)
        except Exception:
            continue
        lat.append(ms)
        ids = [x.get('id') for x in (d.get('results') or [])]
        if r['id'] in ids:
            rank = ids.index(r['id']) + 1
            if rank == 1:
                r1 += 1
            if rank <= 3:
                r3 += 1
            r10 += 1
    lat.sort()
    return {'r1': r1, 'r3': r3, 'r10': r10, 'n': len(samp),
            'p50_ms': round(lat[len(lat) // 2]) if lat else None,
            'p90_ms': round(lat[int(len(lat) * 0.9)]) if lat else None}


def gate_ruler():
    bank = json.load(open(BANK, encoding='utf-8'))
    hits = {}
    lat = []
    for it in bank['items']:
        if it.get('label') != 'score':
            continue
        qid = it['id']
        expect = it.get('expect') or []
        try:
            d, ms = search(it['q'], 8)
        except Exception:
            hits[qid] = 99
            continue
        lat.append(ms)
        ids = [x.get('id') for x in (d.get('results') or [])]
        rank = 99
        for e in expect:
            if e in ids:
                rank = min(rank, ids.index(e) + 1)
        hits[qid] = rank
    p1 = sum(1 for v in hits.values() if v == 1)
    p3 = sum(1 for v in hits.values() if v <= 3)
    p8 = sum(1 for v in hits.values() if v <= 8)
    lat.sort()
    return {'pass1': p1, 'pass3': p3, 'pass8': p8, 'n': len(hits),
            'p50_ms': round(lat[len(lat) // 2]) if lat else None,
            'ranks': hits}


def _w(i, timeout=12):
    body = json.dumps({'client': 't429gate', 'items': [{
        'role': 'user', 'content': 'T429Gate-%d-%d' % (int(time.time()), i),
        'session_id': 't429burst', 'talker': 'gate'}]}, ensure_ascii=False).encode()
    req = urllib.request.Request(WRITE, data=body, headers={
        'Authorization': 'Bearer ' + TOK, 'Content-Type': 'application/json'})
    st = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read()
        return None, (time.time() - st) * 1000
    except Exception as exc:  # noqa: BLE001
        return type(exc).__name__, (time.time() - st) * 1000


def gate_burst(writes=191, searchers=30):
    con = sqlite3.connect(DB)
    con.execute("DELETE FROM short_talk WHERE client='t429gate'")
    con.commit()
    spill0 = os.path.getsize(SPILL) if os.path.exists(SPILL) else 0
    fails = []
    lats = []
    lock = threading.Lock()

    def worker(chunk):
        for i in chunk:
            err, ms = _w(i)
            with lock:
                lats.append(ms)
                if err:
                    fails.append(err)

    def searcher():
        for _ in range(6):
            try:
                search('她今天心情怎么样', 8)
            except Exception as exc:  # noqa: BLE001
                with lock:
                    fails.append('search:' + type(exc).__name__)

    idx = list(range(writes))
    chunks = [idx[i::12] for i in range(12)]
    st = time.time()
    with ThreadPoolExecutor(max_workers=12) as ex:
        fu = [ex.submit(worker, c) for c in chunks]
        fu += [ex.submit(searcher) for _ in range(searchers)]
        for f in fu:
            f.result()
    wall = time.time() - st
    rows = con.execute("SELECT count(*) FROM short_talk WHERE client='t429gate'").fetchone()[0]
    con.execute("DELETE FROM short_talk WHERE client='t429gate'")
    con.commit()
    con.close()
    spill1 = os.path.getsize(SPILL) if os.path.exists(SPILL) else 0
    lats.sort()
    return {'writes': writes, 'rows_landed': rows, 'searches': searchers,
            'fails': len(fails), 'fail_kinds': fails[:5],
            'p50_ms': round(lats[len(lats) // 2]) if lats else None,
            'p95_ms': round(lats[int(len(lats) * 0.95)]) if lats else None,
            'wall_s': round(wall, 1),
            'spill_before': spill0, 'spill_after': spill1}


def _get_memory(mid, tok=None, extra=None, timeout=10):
    """直读单条：GET /v1/memories/{id}。返回 (是否可见, 响应摘要)。"""
    h = {'Authorization': 'Bearer ' + (tok or TOK)}
    h.update(extra or {})
    req = urllib.request.Request('http://127.0.0.1:7788/v1/memories/%s' % mid,
                                 headers=h, method='GET')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read().decode('utf-8', 'replace'))
    except urllib.error.HTTPError as exc:
        return False, 'HTTP%d' % exc.code
    except Exception as exc:  # noqa: BLE001
        return None, 'ERR:%s' % type(exc).__name__
    if not isinstance(d, dict):
        return None, 'not-dict'
    err = str(d.get('error') or '')
    if err in ('owner-only', 'sealed', 'family-only'):
        return False, err
    if d.get('id') and (d.get('title') or d.get('content')):
        return True, 'ok'
    return None, 'shape:%s' % ','.join(sorted(list(d.keys()))[:4])


def gate_c6():
    """2026-12-10（S4-5）：c6 改成按 id 直读，不再靠检索排名。

    旧做法是"拿最长 owner 标题去检索 k=15、看它出不出现"——标题一长，检索名次
    会随库变动漂，闸门红绿也跟着漂（实测有过一次假红）。判的是**脱敏层**，
    跟排序毫无关系，就该用不受排序影响的口径：GET /v1/memories/{id}。
    """
    try:
        mk = open('/data/maint_key').read().strip()
    except Exception:
        return {'ok': None, 'why': 'no maint_key'}
    con = ro()
    row = con.execute(
        "SELECT id,title FROM memory WHERE state='active' AND tags LIKE '%vis:owner%' "
        "ORDER BY length(title) DESC LIMIT 1").fetchone()
    if not row:
        return {'ok': None, 'why': 'no owner sample'}
    tid, q = row['id'], str(row['title'])[:20]

    p_vis, p_why = _get_memory(tid, TOK, {})
    r_vis, r_why = _get_memory(tid, TOK, {'X-Mnemo-Vis': 'raw', 'X-Mnemo-Maint': mk})
    d_vis, d_why = _get_memory(tid, DESK, {})
    plain, raw, desk = p_vis, r_vis, d_vis
    ok = (plain is False and raw is True and desk is False)
    return {'ok': ok, 'sample': tid, 'plain': plain, 'raw': raw, 'desk': desk,
            'why': 'id-read', 'detail': {'plain': p_why, 'raw': r_why, 'desk': d_why}, 'q': q}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--gate', default='all', choices=['all', 'title', 'ruler', 'burst', 'c6'])
    ap.add_argument('--freeze', action='store_true')
    ap.add_argument('--target-quality', type=float, default=None)
    a = ap.parse_args()

    base = {}
    if os.path.exists(BASE_FILE):
        try:
            base = json.load(open(BASE_FILE, encoding='utf-8'))
        except Exception:
            base = {}

    out = []
    if a.gate in ('all', 'title'):
        t = gate_title()
        b = (base.get('title') or {}).get('r10')
        thr = b if b is not None else t['r10']
        if a.target_quality is not None:
            thr = max(thr, a.target_quality * t['n'])
        out.append({'gate': 'title', 'value': t['r10'], 'threshold': thr,
                    'pass': t['r10'] >= thr, 'detail': t})
    if a.gate in ('all', 'ruler'):
        r = gate_ruler()
        b = (base.get('ruler') or {}).get('ranks') or {}
        reg = 0
        if b:
            for qid, rank in r['ranks'].items():
                old = b.get(qid)
                if old is None:
                    continue
                if rank > old:
                    reg += 1
        out.append({'gate': 'ruler', 'value': reg, 'threshold': 0,
                    'pass': reg == 0, 'detail': {**r, 'baseline_present': bool(b)}})
    if a.gate in ('all', 'burst'):
        z = gate_burst()
        bad = z['fails'] + (0 if z['rows_landed'] >= z['writes'] else 1) \
            + (0 if z['spill_after'] <= z['spill_before'] else 1)
        out.append({'gate': 'burst', 'value': bad, 'threshold': 0,
                    'pass': bad == 0, 'detail': z})
    if a.gate in ('all', 'c6'):
        c = gate_c6()
        b = base.get('c6')
        val = 0 if c.get('ok') is True else 1
        if b and c.get('ok') is True:
            val = 0 if (b.get('plain'), b.get('raw'), b.get('desk')) == \
                (c.get('plain'), c.get('raw'), c.get('desk')) else 1
        out.append({'gate': 'c6', 'value': val, 'threshold': 0,
                    'pass': val == 0, 'detail': c})

    if a.freeze:
        snap = {'at': now()}
        for o in out:
            if o['gate'] == 'title':
                snap['title'] = {'r1': o['detail']['r1'], 'r10': o['detail']['r10'],
                                 'n': o['detail']['n']}
            if o['gate'] == 'ruler':
                snap['ruler'] = {'pass1': o['detail']['pass1'], 'pass3': o['detail']['pass3'],
                                 'ranks': o['detail']['ranks']}
            if o['gate'] == 'burst':
                snap['burst'] = {k: o['detail'][k] for k in ('fails', 'rows_landed', 'p95_ms')}
            if o['gate'] == 'c6':
                snap['c6'] = {k: o['detail'].get(k) for k in ('plain', 'raw', 'desk', 'sample')}
        json.dump(snap, open(BASE_FILE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print(json.dumps({'frozen': True, 'file': BASE_FILE, 'snapshot': snap}, ensure_ascii=False))
        return 0

    res = {'at': now(), 'gates': out,
           'pass': all(o['pass'] for o in out)}
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res['pass'] else 2


if __name__ == '__main__':
    sys.exit(main())
