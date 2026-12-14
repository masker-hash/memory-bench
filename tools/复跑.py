# -*- coding: utf-8 -*-
r"""复跑：只问不写，拿同一份库再量一次，出的是 mbench 能吃的成绩单。

为什么需要它（2026-12-14 的教训）：
  run_bench.py 每跑一次都重灌 118 条语料。想「改一刀再量一次」就得再灌一遍库，
  而重灌会换掉别名表、边和写入时刻——于是两次比的不是改动，是两副牌（实测差 1 道，
  且轮内连问五遍一个字都不飘，见 tools\稳定性.py）。
  真正干净的 A/B 是：第一次跑把库建好 → 改检索/改配置 → 重启服务（同一 data 目录）
  → 用本脚本**只问不写**再量一次 → mbench diff 两份成绩单。

写法：直接借 bench\run_bench.py 的 http_backend（传 mapping 就不写入），
所以判分口径、名次算法、成绩单结构跟正式跑分是同一份代码，不存在两套尺子。

id 映射怎么来：库里每条语料的 tags 里有 `bench-<语料id>`，用
`GET /v1/memories?scope=bench&limit=N` 拉回来建，不用再写一遍。

用法：
  python tools\复跑.py --base http://127.0.0.1:7819 --out F:\Temp\b.json --code "repo@e6603ea"

前提：库里已经有这套语料（先跑一次 run_bench 或 tools\跑分.py）。缺一条会当场报出来。
"""
import argparse
import datetime
import importlib.util
import json
import os
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def load_run_bench():
    spec = importlib.util.spec_from_file_location('rb', os.path.join(ROOT, 'bench', 'run_bench.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def load_lib_state():
    p = os.path.join(HERE, '库状态.py')
    spec = importlib.util.spec_from_file_location('libzt', p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def load_gate():
    p = os.path.join(HERE, '就绪闸.py')
    spec = importlib.util.spec_from_file_location('gate', p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def get_json(url, token='', timeout=20):
    req = urllib.request.Request(url, headers={'Accept': 'application/json'})
    if token:
        req.add_header('Authorization', 'Bearer %s' % token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8', 'replace')) or {}


def build_mapping(base, corpus, token='', page=500):
    """语料 id → 库里的 memory id。只认 tags 里的 bench-<id>，和跑分器写入时约定的一致。"""
    base = base.rstrip('/')
    mapping, offset = {}, 0
    while True:
        j = get_json(base + '/v1/memories?scope=bench&limit=%d&offset=%d' % (page, offset), token)
        items = j.get('items') or []
        for it in items:
            for t in (it.get('tags') or []):
                if isinstance(t, str) and t.startswith('bench-'):
                    mapping[t[len('bench-'):]] = it.get('id')
        offset += len(items)
        total = int(j.get('total') or 0)
        if not items or offset >= total:
            break
    want = [c['id'] for c in corpus]
    miss = [i for i in want if i not in mapping]
    if miss:
        raise SystemExit(
            '库里缺 %d 条语料（%s…）。这份库不是这套题灌出来的，先用 run_bench 或 tools\\跑分.py 建库。'
            % (len(miss), ' '.join(miss[:5])))
    return {i: mapping[i] for i in want}


def main():
    ap = argparse.ArgumentParser(description='复跑：只问不写，出 mbench 能吃的那份成绩单')
    ap.add_argument('--base', default='http://127.0.0.1:7819')
    ap.add_argument('--out', required=True)
    ap.add_argument('--code', default='')
    ap.add_argument('--set', type=int, default=100)
    ap.add_argument('--k', type=int, default=5)
    ap.add_argument('--token', default='')
    a = ap.parse_args()

    rb = load_run_bench()
    corpus = rb.load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'corpus.jsonl'))
    questions = rb.load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'questions.jsonl'))
    picked = rb.pick_qset(questions, a.set)

    mapping = build_mapping(a.base, corpus, a.token)
    print('库里 118 条语料全在，开始只问不写（%d 题）' % len(picked))

    # 2026-12-16：跑前过一道就绪闸。别名表缓存 60 秒不清，灌完立刻测会少 1 道
    # （见 docs\别名缓存-20261215.md）。这里只提示不改 policy——复跑常指向别人的库，
    # 擅自动人家的配置比多报 1 道更糟。
    gate = load_gate()
    alias_pol = gate.read_alias_policy(a.base, a.token)
    alias_state, alias_why = gate.judge(alias_pol)
    print('别名缓存：%s —— %s' % (alias_state, alias_why))

    t0 = time.time()
    rows, lat, _ = rb.http_backend(a.base, a.token, corpus, picked, a.k,
                                   quiet=True, absent=None, absent_mode='off', mapping=mapping)
    summ = rb.summarize(rows, lat, 'off')

    env = {'set': a.set, 'k': a.k, 'corpus_fp': rb.corpus_fp(corpus),
           'write_scope': 'bench', 'corpus_n': len(corpus), 'reused_lib': True}
    env.update(rb.lib_env(a.base, a.token))
    env['base'] = a.base
    st = load_lib_state().lib_state(a.base, a.token)
    st['ran_at'] = datetime.datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S%z')
    st['mode'] = '复跑（只问不写）'
    st['alias_gate'] = alias_state
    st['alias_ttl_s'] = alias_pol.get('alias.ttl_s')
    if a.code:
        st['code'] = a.code
    env['state'] = st

    out = {'at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'env': env,
           'corpus': len(corpus), 'questions': len(picked),
           'summary': {'http': summ}, 'absent_mode': 'off',
           'detail': {'http': rows}}
    tmp = a.out + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    os.replace(tmp, a.out)

    print('@1 %d / @3 %d / @5 %d  MRR %.3f  version %s  用时 %.1fs' % (
        summ.get('hit@1', 0), summ.get('hit@3', 0), summ.get('hit@5', 0),
        summ.get('mrr@5', 0.0), st.get('version', '?'), time.time() - t0))
    print('已写 %s（env.state 带 version / 代码来源 / 指纹 / 灌库时刻）' % a.out)


if __name__ == '__main__':
    main()