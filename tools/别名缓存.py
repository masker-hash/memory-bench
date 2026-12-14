# -*- coding: utf-8 -*-
r"""别名缓存：灌完库立刻测，为什么 @1 会少 1 道；等一会儿为什么又回来了。

为什么要有这个（2026-12-16）：
  前面把「71 与 72」解释成「别名索引迟到 15 秒」。查源码才发现不是索引在长，
  是 **mem_alias 表被整表缓存 60 秒，而且写入路径不清这个缓存**
  （mnemo/search_chan.py:_chan_alias 里 `alias.ttl_s`，policy 默认 60；
   `_alias_cache` 全仓只有「读」和「写」两处，没有任何一处 clear——注释里写的
  「write_ops 会顺手刷表」在代码里不存在）。

  所以灌库期间随便哪次搜索把缓存建起来，之后 60 秒内 alias 通道看到的都是那一刻
  （甚至空的）表。灌完立刻跑全卷正好落在这个窗口里，@1 就少 1 道（S01 靠 alias_soft 才翻的）。

它干三件事：
  1) `--fill`  往空库灌 118 条语料，只灌不问，打出写完的时刻；
  2) `--ask`   灌完立刻连问同一句，看名次在多少秒内怎么动（证明不是"慢慢建好"）；
  3) `--compare` 两份成绩单逐题对齐，指出到底哪几道动了（借 重建一致.load/compare，
                 不另造一套名次算法）。

用法：
  python tools\别名缓存.py --fill --base http://<空库> --token <t>
  python tools\别名缓存.py --ask --base http://<空库> --token <t> --qid S01 --times 14 --gap 1.5
  python tools\别名缓存.py --compare bench\results\ix_a.json bench\results\ix_b.json
  --selftest 造两份假成绩单自测，不连库
"""
import argparse
import importlib.util
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def rb_mod():
    return _load('rb', os.path.join(ROOT, 'bench', 'run_bench.py'))


def rc_mod():
    return _load('rc', os.path.join(HERE, '重建一致.py'))


def load_questions():
    qs = {}
    with open(os.path.join(ROOT, 'bench', 'v2', 'questions.jsonl'), encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                d = json.loads(line)
                qs[d['id']] = d
    return qs


def do_fill(base, token, out):
    rb = rb_mod()
    corpus = rb.load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'corpus.jsonl'))
    print('灌 %d 条到 %s' % (len(corpus), base))
    t0 = time.time()
    mapping = {}
    for i, d in enumerate(corpus, 1):
        body = {'title': d['title'], 'content': d['content'], 'kind': d.get('kind', 'fact'),
                'scope': 'bench', 'tags': ['bench-%s' % d['id']]}
        r = rb.http_json(base.rstrip('/') + '/v1/memories', body, token)
        mapping[d['id']] = rb._pick_id(r)
        if i % 40 == 0:
            print('  %d/%d  %.1fs' % (i, len(corpus), time.time() - t0))
    t1 = time.time()
    print('写完 %d 条，用时 %.1fs' % (len(corpus), t1 - t0))
    with open(out, 'w', encoding='utf-8') as f:
        json.dump({'write_done_at': t1, 'write_secs': round(t1 - t0, 1),
                   'n': len(corpus), 'mapping': mapping}, f, ensure_ascii=False)
    print('已写 %s' % out)
    return 0


def do_ask(base, token, qid, times, gap, out):
    rb = rb_mod()
    qs = load_questions()
    if qid not in qs:
        raise SystemExit('没有这道题：%s' % qid)
    q = qs[qid]
    gold = set(q.get('gold') or [])
    base = base.rstrip('/')
    seq = []
    for n in range(times):
        t = time.time()
        r = rb.http_json(base + '/v1/search', {'query': q['q'], 'k': 3, 'scope': 'bench'}, token)
        rows = []
        for it in rb._pick_results(r):
            mid = rb._pick_id(it) if isinstance(it, dict) else it
            tr = (it.get('trace') or {}) if isinstance(it, dict) else {}
            rows.append({'score': round(float(it.get('score') or 0), 4) if isinstance(it, dict) else 0,
                         'chan': sorted([k for k, v in tr.items() if v])})
        seq.append({'t': round(t, 2), 'rows': rows})
        print('  第 %2d 次  %s' % (n + 1, json.dumps(rows[:2], ensure_ascii=False)))
        if n + 1 < times:
            time.sleep(gap)
    same = all(s['rows'] == seq[0]['rows'] for s in seq)
    print('题 %s（金标 %d 条，本次只比名次与通道，不猜金标是哪条）' % (qid, len(gold)))
    print('首尾一致：%s' % ('是，名次与分数一次没动' if same else '否，中间有变化'))
    if out:
        with open(out, 'w', encoding='utf-8') as f:
            json.dump({'qid': qid, 'q': q['q'], 'gold': sorted(gold), 'same': same, 'seq': seq},
                      f, ensure_ascii=False, indent=1)
        print('已写 %s' % out)
    return 0 if same else 1


def do_compare(a_path, b_path, out):
    rc = rc_mod()
    a, b = rc.load(a_path), rc.load(b_path)
    c = rc.compare(a, b)
    print('%s  @1 %s  →  %s  @1 %s' % (a['name'], a['hit1'], b['name'], b['hit1']))
    print('逐题：%d 道里 %d 道一样，%d 道动了；@1 净变 %+d' % (c['n'], c['same'], len(c['diff']), c['d1']))
    for d in c['diff']:
        print('  %-5s [%s] 第 %s → 第 %s' % (d['id'], d['band'], d['a'], d['b']))
    if out:
        with open(out, 'w', encoding='utf-8') as f:
            json.dump({'a': a['name'], 'b': b['name'], 'a_at1': a['hit1'], 'b_at1': b['hit1'],
                       'result': c}, f, ensure_ascii=False, indent=1)
        print('已写 %s' % out)
    return 0


def fake_sheet(ranks, hit1):
    return {'summary': {'http': {'hit@1': hit1, 'hit@3': 0, 'hit@5': 0, 'mrr@5': 0, 'n': len(ranks)}},
            'env': {}, 'detail': {'http': [{'id': k, 'rank': v, 'band': 'x'} for k, v in ranks.items()]}}


def selftest():
    import tempfile
    ok = 0
    d = tempfile.mkdtemp()
    p1 = os.path.join(d, 'a.json')
    p2 = os.path.join(d, 'b.json')
    with open(p1, 'w', encoding='utf-8') as f:
        json.dump(fake_sheet({'S01': 2, 'A01': 1, 'C06': 3}, 1), f)
    with open(p2, 'w', encoding='utf-8') as f:
        json.dump(fake_sheet({'S01': 1, 'A01': 1, 'C06': 3}, 2), f)
    rc = rc_mod()
    c = rc.compare(rc.load(p1), rc.load(p2))
    assert c['n'] == 3 and c['same'] == 2 and len(c['diff']) == 1, c
    ok += 1
    assert c['diff'][0]['id'] == 'S01' and c['d1'] == 1, c
    ok += 1
    with open(p2, 'w', encoding='utf-8') as f:
        json.dump(fake_sheet({'S01': 1, 'A01': 1, 'C06': 1}, 3), f)
    c2 = rc.compare(rc.load(p1), rc.load(p2))
    assert len(c2['diff']) == 2 and c2['d1'] == 2, c2
    ok += 1
    # 题集不全时只比交集，不能把缺的题当翻转
    with open(p2, 'w', encoding='utf-8') as f:
        json.dump(fake_sheet({'S01': 1, 'C06': 3}, 1), f)
    c3 = rc.compare(rc.load(p1), rc.load(p2))
    assert c3['n'] == 2 and c3['same'] == 1 and len(c3['diff']) == 1 and c3['d1'] == 0, c3
    ok += 1
    # 名次缺失按 99 算（与 重建一致.load 一致）
    with open(p2, 'w', encoding='utf-8') as f:
        json.dump({'summary': {'http': {'hit@1': 0}}, 'env': {},
                   'detail': {'http': [{'id': 'S01', 'rank': None}, {'id': 'A01', 'rank': 1},
                                       {'id': 'C06', 'rank': 3}]}}, f)
    c4 = rc.compare(rc.load(p1), rc.load(p2))
    assert c4['diff'][0]['id'] == 'S01' and c4['diff'][0]['b'] == 99, c4
    ok += 1
    qs = load_questions()
    assert 'S01' in qs and qs['S01'].get('q'), '题集读不到 S01'
    ok += 1
    print('自测 %d 项全过' % ok)
    return 0


def main():
    ap = argparse.ArgumentParser(description='别名缓存：灌完即测少 1 道，等 60 秒回来')
    ap.add_argument('--fill', action='store_true', help='只灌库不问')
    ap.add_argument('--ask', action='store_true', help='连问同一句，看名次怎么动')
    ap.add_argument('--compare', nargs=2, metavar=('A', 'B'), help='两份成绩单逐题比对')
    ap.add_argument('--base', default='')
    ap.add_argument('--token', default='')
    ap.add_argument('--qid', default='S01')
    ap.add_argument('--times', type=int, default=14)
    ap.add_argument('--gap', type=float, default=1.5)
    ap.add_argument('--out', default='')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.compare:
        return do_compare(a.compare[0], a.compare[1], a.out)
    if not a.base:
        ap.error('要给 --base（空库地址）')
    if a.fill:
        return do_fill(a.base, a.token, a.out or os.path.join(ROOT, 'bench', 'results', '_ix_map.json'))
    if a.ask:
        return do_ask(a.base, a.token, a.qid, a.times, a.gap, a.out)
    ap.error('要选一个：--fill / --ask / --compare / --selftest')
    return 2


if __name__ == '__main__':
    sys.exit(main())