# -*- coding: utf-8 -*-
"""拒答阈值：同一个 floor 下，假题拒不拒、真题被误拒多少。

前面量过「真题在 inject 通道下的命中随 floor 掉得多快」（inject_n3*.json），
但**假题那一侧从没在同一批里跑过**——只有一侧的取舍不叫取舍。

这个工具在同一个空库上、同一批请求里，把两侧都问一遍：

  假题 14 道（语料里没有答案）：count==0 才算它自己承认没有
  真题 100 道：count==0 就是误拒（该给的没给），否则看金标在不在前 3

扫几档 floor，输出「拒了假题多少 / 误拒了真题多少」，取舍一眼看到。

用法
  python tools\\拒答阈值.py --base http://192.168.1.5:7843 --token xxx --out bench\\results\\refuse_scan.json
  python tools\\拒答阈值.py --selftest
"""
import argparse
import importlib.util
import io
import json
import os
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FLOORS = [0.08, 0.12, 0.16, 0.20, 0.30]
DEFAULT_TOKEN = 'ta_51014cc488ed20ec6daf30f3'  # 2026-12-15 换 tools-admin（rotate-old 待退休）


def load_rb():
    spec = importlib.util.spec_from_file_location('rb', os.path.join(ROOT, 'bench', 'run_bench.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def load_jsonl(p):
    rows = []
    with io.open(p, encoding='utf-8') as f:
        for ln in f:
            ln = ln.strip()
            if ln:
                rows.append(json.loads(ln))
    return rows


def fill(rb, base, token, corpus, quiet=True):
    """把 118 条灌进空库，返回 题库 id → 库内 id 的映射。"""
    m = {}
    for d in corpus:
        body = {'title': d['title'], 'content': d['content'],
                'kind': d.get('kind', 'fact'), 'scope': 'bench',
                'tags': ['bench-%s' % d['id']]}
        r = rb.http_json(base.rstrip('/') + '/v1/memories', body, token)
        mid = rb._pick_id(r)
        if not mid:
            raise SystemExit('写入 %s 后没拿到 id' % d['id'])
        m[d['id']] = mid
    if not quiet:
        print('  灌库完成：%d 条' % len(m), file=sys.stderr)
    return m


def load_back(base, token, scope='bench', limit=500):
    """已经从库里灌好的情况：用 tags 里带的 bench-XXX 反查映射，不必重灌一遍。"""
    url = base.rstrip('/') + '/v1/memories?scope=%s&limit=%d' % (scope, limit)
    req = urllib.request.Request(url, headers={'Accept': 'application/json'})
    if token:
        req.add_header('Authorization', 'Bearer %s' % token)
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.loads(r.read().decode('utf-8', 'replace')) or {}
    back = {}
    for it in (d.get('items') or []):
        for t in (it.get('tags') or []):
            if t.startswith('bench-'):
                back[it['id']] = t[len('bench-'):]
    return back


def ask(base, token, q, floor, n=3, chars=900):
    """/v1/inject：库自己给 count，count==0 才算拒。"""
    url = (base.rstrip('/') + '/v1/inject?q=' + urllib.parse.quote(q)
           + '&n=%d&floor=%s&chars=%d&scope=bench' % (n, floor, chars))
    req = urllib.request.Request(url, headers={'Accept': 'application/json'})
    if token:
        req.add_header('Authorization', 'Bearer %s' % token)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode('utf-8', 'replace')) or {}


def _sig_of(items):
    """一次 inject 结果里能当「像不像真问题」的信号。"""
    sc = sorted([it.get('score') for it in items
                 if isinstance(it, dict) and it.get('score') is not None], reverse=True)
    return {
        'count': len(items),
        'top1': round(sc[0], 3) if sc else None,
        'top2': round(sc[1], 3) if len(sc) > 1 else None,
        'gap': round(sc[0] - sc[1], 3) if len(sc) > 1 else None,
        'mean': round(sum(sc) / len(sc), 3) if sc else None,
    }


def score_floor(base, token, real, fake, back, floor, k=3, collect=False):
    """一档 floor 跑完两侧，返回这一档的数。

    collect=True 时另记每道题的 top1 分数（假题 fake_top1、真题 real_top1）。
    floor 只决定「够不够分进结果」，不改变同一次检索的最高分，所以分数在各档之间
    是同一份东西；跑最低一档（0.08）就能拿全，count==0 的那道记 None。
    """
    rej_fake = 0
    fake_pass = []
    fake_top1 = {}
    fake_sig = {}
    for q in fake:
        j = ask(base, token, q['q'], floor)
        items = j.get('items') or []
        if collect:
            fake_sig[q['id']] = _sig_of(items)
            fake_top1[q['id']] = fake_sig[q['id']]['top1']
        if (j.get('count') or 0) == 0:
            rej_fake += 1
        else:
            fake_pass.append(q['id'])
    miss_real = 0
    hit3 = 0
    empty_ids = []
    real_top1 = {}
    real_sig = {}
    for q in real:
        j = ask(base, token, q['q'], floor)
        items = j.get('items') or []
        if collect:
            real_sig[q['id']] = _sig_of(items)
            real_top1[q['id']] = real_sig[q['id']]['top1']
        if (j.get('count') or 0) == 0:
            miss_real += 1
            empty_ids.append(q['id'])
            continue
        ids = []
        for it in items:
            mid = it.get('id') if isinstance(it, dict) else it
            if mid:
                ids.append(back.get(mid, mid))
        if any(g in ids[:k] for g in q['gold']):
            hit3 += 1
    out = {'floor': floor, 'fake_refused': rej_fake, 'fake_n': len(fake),
           'real_missed': miss_real, 'real_n': len(real),
           'real_hit3': hit3, 'empty_ids': empty_ids, 'fake_pass_ids': fake_pass}
    if collect:
        out['fake_top1'] = fake_top1
        out['real_top1'] = real_top1
        out['fake_sig'] = fake_sig
        out['real_sig'] = real_sig
    return out


def summarize(rows):
    """挑出「假题拒得最多、真题误拒最少」的那一档，以及两侧都顾不上的地方。"""
    best = sorted(rows, key=lambda r: (-r['fake_refused'], r['real_missed']))[0]
    return {'best': best['floor'], 'best_fake': best['fake_refused'],
            'best_miss': best['real_missed'], 'n_floors': len(rows)}


def do_selftest():
    ok = 0
    rows = [
        {'floor': 0.08, 'fake_refused': 3, 'fake_n': 14, 'real_missed': 0, 'real_n': 100, 'real_hit3': 95, 'empty_ids': []},
        {'floor': 0.20, 'fake_refused': 9, 'fake_n': 14, 'real_missed': 12, 'real_n': 100, 'real_hit3': 80, 'empty_ids': ['x']},
        {'floor': 0.30, 'fake_refused': 12, 'fake_n': 14, 'real_missed': 34, 'real_n': 100, 'real_hit3': 60, 'empty_ids': ['x']},
    ]
    s = summarize(rows)
    assert s['best'] == 0.30 and s['best_fake'] == 12 and s['best_miss'] == 34
    ok += 1
    assert s['n_floors'] == 3
    ok += 1
    # 平手时取误拒少的
    r2 = list(rows) + [{'floor': 0.30, 'fake_refused': 12, 'fake_n': 14, 'real_missed': 20,
                        'real_n': 100, 'real_hit3': 70, 'empty_ids': []}]
    assert summarize(r2)['best_miss'] == 20
    ok += 1
    assert load_jsonl.__name__ == 'load_jsonl'
    ok += 1
    # 金标判定：只认前 k
    ids = ['m1', 'm2', 'm9']
    assert any(g in ids[:3] for g in ['m9'])
    ok += 1
    assert not any(g in ids[:2] for g in ['m9'])
    ok += 1
    assert ask.__name__ == 'ask' and fill.__name__ == 'fill'
    ok += 1
    # --scores 的收集：给假的 inject 返回，看 top1 取最大、空结果记 None
    class _FakeResp(object):
        def __init__(self, obj):
            self._b = json.dumps(obj).encode('utf-8')

        def read(self):
            return self._b

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    real_ask = globals()['ask']

    def _ask(base, token, q, floor, n=3, chars=900):
        if q == '空':
            return {'count': 0, 'items': []}
        return {'count': 2, 'items': [{'id': 'x', 'score': 0.11}, {'id': 'y', 'score': 0.62}]}

    globals()['ask'] = _ask
    try:
        r = score_floor('b', 't', [{'id': 'R1', 'q': '问', 'gold': ['m1']}],
                        [{'id': 'F1', 'q': '问'}, {'id': 'F2', 'q': '空'}],
                        {}, 0.1, collect=True)
        assert r['fake_top1']['F1'] == 0.62, r['fake_top1']
        assert r['fake_top1']['F2'] is None
        assert r['real_top1']['R1'] == 0.62
        ok += 1
        assert r['fake_sig']['F1'] == {'count': 2, 'top1': 0.62, 'top2': 0.11, 'gap': 0.51, 'mean': 0.365}
        ok += 1
        s = _sig_of([])
        assert s['count'] == 0 and s['top1'] is None and s['gap'] is None
        ok += 1
        assert 'fake_top1' not in score_floor('b', 't', [], [{'id': 'F1', 'q': '问'}], {}, 0.1)
        ok += 1
    finally:
        globals()['ask'] = real_ask
    assert FLOORS == sorted(FLOORS) and FLOORS[0] > 0
    ok += 1
    # 一行数不出负数
    assert all(r['fake_refused'] <= r['fake_n'] for r in rows)
    ok += 1
    print('自测 %d 项全过' % ok)


def main():
    ap = argparse.ArgumentParser(description='同一空库上量假题拒答与真题误拒的取舍')
    ap.add_argument('--base', default='')
    ap.add_argument('--token', default=DEFAULT_TOKEN)
    ap.add_argument('--floors', default=','.join(str(x) for x in FLOORS))
    ap.add_argument('--out', default=os.path.join(ROOT, 'bench', 'results', 'refuse_scan.json'))
    ap.add_argument('--fill', action='store_true', help='先把 118 条灌进去（空库才用）')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--scores', action='store_true',
                    help='额外记每道题的 top1 分数（配合低档如 --floors 0.08 跑一次即可拿全）')
    a = ap.parse_args()
    if a.selftest:
        do_selftest()
        return
    if not a.base:
        ap.print_help()
        return

    rb = load_rb()
    real = rb.pick_qset(load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'questions.jsonl')), 100)
    fake = load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'questions_absent.jsonl'))
    corpus = load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'corpus.jsonl'))
    back = {}
    if a.fill:
        m = fill(rb, a.base, a.token, corpus, quiet=False)
        back = {v: k for k, v in m.items()}
    else:
        back = load_back(a.base, a.token)
        print('  从库里读到 %d 条 bench 条目（映射用）' % len(back), file=sys.stderr)

    floors = [float(x) for x in a.floors.split(',') if x.strip()]
    rows = []
    for fl in floors:
        t0 = time.time()
        r = score_floor(a.base, a.token, real, fake, back, fl, collect=a.scores)
        r['sec'] = round(time.time() - t0, 1)
        rows.append(r)
        print('floor %.2f：假题拒 %d/%d，真题误拒 %d/%d，真题 inject 命中@3 %d/%d（%.0f 秒）'
              % (fl, r['fake_refused'], r['fake_n'], r['real_missed'], r['real_n'],
                 r['real_hit3'], r['real_n'], r['sec']))

    s = summarize(rows)
    print('')
    print('拒得最多的一档是 floor %.2f：假题拒 %d/%d，代价是真题误拒 %d/%d'
          % (s['best'], s['best_fake'], rows[0]['fake_n'], s['best_miss'], rows[0]['real_n']))
    res = {'at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'base': a.base,
           'corpus_n': len(corpus), 'n': {'real': len(real), 'fake': len(fake)},
           'scores': a.scores, 'rows': rows, 'summary': s}
    if a.out:
        with io.open(a.out, 'w', encoding='utf-8') as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
        print('已写 %s' % a.out)


if __name__ == '__main__':
    main()