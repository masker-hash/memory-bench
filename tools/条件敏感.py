# -*- coding: utf-8 -*-
r"""条件敏感：同一个库、同一批题，只翻一个 policy 开关，看分数挪几道。

为什么要有它（2026-12-14 深夜）：
  上一轮证明「同条件（三库同 policy）逐题可复现」，就把 70 与 71 的差指向了「库外条件」。
  可「条件」到底有多大劲、是哪个开关在使劲，一直是句空话。这里把它拆开：
  库不动、语料不动、题不动，只改 policy 里一个键，再问一遍 100 题。

用法（只读题，不写库；跑完自动把 policy 还原）：
  python tools\条件敏感.py --base http://127.0.0.1:7818 --token <token> \
      --set recency_enabled=false --ref bench\results\v52_114.json
  python tools\条件敏感.py --base ... --set "expand.enabled=false;query.rewrite=false"

注意：必须在已经灌好 118 条语料的库上跑（`假题重测.py` 跑完那个库就是）。它**不写库**，
所以不会污染语料；policy 会先备份，跑完写回，中途挂了也能 `--restore-only` 手动还原。
"""
import argparse
import json
import os
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def api(base, path, token='', method='GET', body=None, timeout=15):
    data = None if body is None else json.dumps(body).encode('utf-8')
    req = urllib.request.Request(base.rstrip('/') + path, data=data, method=method,
                                 headers={'Accept': 'application/json'})
    if body is not None:
        req.add_header('Content-Type', 'application/json')
    if token:
        req.add_header('Authorization', 'Bearer %s' % token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode('utf-8', 'replace')
    return json.loads(raw) if raw.strip() else {}


def load_q():
    out = []
    with open(os.path.join(ROOT, 'bench', 'v2', 'questions.jsonl'), encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def ranks_of(res, golds, k):
    items = res.get('results') or res.get('hits') or res.get('items') or []
    tag2rank = {}
    for n, it in enumerate(items, 1):
        if isinstance(it, dict):
            for t in (it.get('tags') or []):
                if isinstance(t, str) and t.startswith('bench-'):
                    tag2rank.setdefault(t[len('bench-'):], n)
    return [tag2rank.get(g, 0) for g in golds]


def ask_all(base, token, qs, k):
    rows = []
    for q in qs:
        url = '/v1/search?q=%s&k=%d&scope=bench' % (urllib.parse.quote(q['q']), k)
        res = api(base, url, token)
        rk = [r for r in ranks_of(res, q['gold'], k) if r]
        best = min(rk) if rk else 0
        rows.append({'id': q['id'], 'q': q['q'], 'rank': best or 99})
    n = len(rows)
    hit = lambda kk: sum(1 for r in rows if r['rank'] <= kk)
    mrr = sum(1.0 / r['rank'] if r['rank'] <= 5 else 0.0 for r in rows) / n
    return rows, {'n': n, 'at1': hit(1), 'at3': hit(3), 'at5': hit(5), 'mrr': round(mrr, 3)}


def main():
    ap = argparse.ArgumentParser(description='条件敏感：只翻一个 policy 开关，看分数挪几道')
    ap.add_argument('--base', default='http://127.0.0.1:7818')
    ap.add_argument('--token', default='')
    ap.add_argument('--set', default='', help='k=v;k=v，值写 true/false/数字')
    ap.add_argument('--k', type=int, default=5)
    ap.add_argument('--ref', default='', help='对比的成绩单（要带 detail.http 的逐题名次）')
    ap.add_argument('--out', default='')
    ap.add_argument('--backup', default='', help='policy 备份路径，默认 tools\\state\\policy_backup.json')
    ap.add_argument('--restore-only', action='store_true', help='只把备份写回，不跑题')
    a = ap.parse_args()

    bakp = a.backup or os.path.join(HERE, 'state', 'policy_backup.json')
    os.makedirs(os.path.dirname(bakp), exist_ok=True)
    orig = api(a.base, '/v1/policy', a.token)

    def put_keys(pairs):
        """按服务的口径改键：PUT /v1/policy/{key}?value=...（整份 PUT 会 405）。"""
        for kx, vx in pairs.items():
            v = ('true' if vx is True else 'false') if isinstance(vx, bool) else str(vx)
            api(a.base, '/v1/policy/%s?value=%s' % (kx, urllib.parse.quote(v)), a.token, 'PUT')

    if a.restore_only:
        with open(bakp, encoding='utf-8') as f:
            put_keys(json.load(f))
        print('已按 %s 还原 policy' % bakp)
        return
    if not os.path.exists(bakp):
        with open(bakp, 'w', encoding='utf-8') as f:
            json.dump(orig, f, ensure_ascii=False, indent=1)
        print('policy 备份到 %s（%d 个键）' % (bakp, len(orig)))

    want = {}
    for pair in [p for p in a.set.split(';') if p.strip()]:
        kx, vx = pair.split('=', 1)
        vx = vx.strip()
        if vx.lower() in ('true', 'false'):
            want[kx.strip()] = vx.lower() == 'true'
        else:
            try:
                want[kx.strip()] = int(vx)
            except ValueError:
                want[kx.strip()] = vx
    print('要翻的开关：%s' % json.dumps(want, ensure_ascii=False))

    patched = dict(orig)
    patched.update(want)
    put_keys(want)
    now = api(a.base, '/v1/policy', a.token)
    bad = [kx for kx in want if now.get(kx) != want[kx]]
    if bad:
        raise SystemExit('这几个键没写进去：%s（先 GET /v1/policy 看键名拼得对不对）' % ','.join(bad))
    print('已生效：%s' % json.dumps({kx: now.get(kx) for kx in want}, ensure_ascii=False))

    qs = load_q()
    try:
        rows, s = ask_all(a.base, a.token, qs, a.k)
    finally:
        put_keys({kx: orig.get(kx) for kx in want if kx in orig})
        print('policy 已还原')

    print('本条件：@1 %d  @3 %d  @5 %d  MRR %.3f' % (s['at1'], s['at3'], s['at5'], s['mrr']))

    if a.ref:
        with open(a.ref, encoding='utf-8') as f:
            ref = json.load(f)
        rref = {r['id']: int(r.get('rank') or 99) for r in (ref.get('detail') or {}).get('http') or []
                if r.get('band') != 'absent'}
        moved = [(r['id'], rref.get(r['id']), r['rank']) for r in rows
                 if rref.get(r['id']) is not None and rref[r['id']] != r['rank']]
        print('与 %s 比：挪过 %d 道' % (os.path.basename(a.ref), len(moved)))
        for i, x, y in moved:
            print('  %-6s %s -> %s' % (i, x, y))

    if a.out:
        payload = {'env': {'set': 100, 'k': a.k, 'policy_overrides': want},
                   'summary': {'http': s},
                   'detail': {'http': rows}}
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        print('已写 %s' % a.out)


if __name__ == '__main__':
    main()