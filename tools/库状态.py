# -*- coding: utf-8 -*-
"""给一份跑分结果补上「当时那个库是什么状态」。

为什么要有这个脚本：同一套 100 题、同一份语料、policy 逐项相同，2026-12-14 在另一份库上
复跑得 61.0% 而不是仓里记的 65.0%，24 道题名次变了。检索代码没改，变的是库自己的派生
状态（联想图 edge、recency 衰减、expand 扩展）。结果文件里没有这些，事后只能靠人翻库。

为什么不做进 run_bench.py：它和 bench/_发布/run_bench.py 必须逐字节一致，改了发布包
就不是 0.51 那 274712 字节了。所以状态采集先落在仓外的这个脚本上，等 0.52 再进包。

用法：
    python tools/库状态.py http://127.0.0.1:7813
    python tools/库状态.py http://127.0.0.1:7813 --into bench/results/某个结果.json
    python tools/库状态.py http://127.0.0.1:7813 --bin F:\\Temp\\mb_svc\\runtime\\python.exe

不带 --into 只打印；带 --into 把指纹写进结果文件的 env.state（原样保留其余字段）。
拿不到就报错退出，绝不悄悄写半份进去。
"""

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import urllib.request

# 只比会真的改写名次的那几项；policy_fp 兜底其余 109 个键
KEYS = ('expand.enabled', 'recency_enabled', 'query.rewrite')


def get(base, path, token='', timeout=3):
    req = urllib.request.Request(base + path, headers={'Accept': 'application/json'})
    if token:
        req.add_header('Authorization', 'Bearer %s' % token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))


def lib_state(base, token='', fetch=None):
    fetch = fetch or get
    base = (base or '').rstrip('/')
    if not base:
        raise SystemExit('得给一个库地址，比如 http://127.0.0.1:7813')
    out = {}

    pol = fetch(base, '/v1/policy', token)
    if isinstance(pol, dict) and pol:
        raw = json.dumps(pol, ensure_ascii=False, sort_keys=True).encode('utf-8')
        out['policy_fp'] = hashlib.sha256(raw).hexdigest()[:16]
        for k in KEYS:
            if k in pol:
                out[k] = pol[k]

    # 版本比库状态更主导：2026-12-14 实测同一份语料、同样全新的库，
    # 0.6.71 出 61.0%、0.6.72 出 66.0%、0.6.86 出 65.0%。不记版本，光记库状态照样解释不了分数。
    try:
        h = fetch(base, '/health', token)
    except Exception:
        h = None
    if isinstance(h, dict) and h.get('version'):
        out['version'] = str(h['version'])

    st = fetch(base, '/v1/stats', token)
    if isinstance(st, dict):
        counts = st.get('counts')
        if isinstance(counts, dict) and counts.get('active') is not None:
            out['active'] = counts['active']
        edges = st.get('edges')
        if isinstance(edges, dict) and edges:
            out['edges'] = sum(v for v in edges.values() if isinstance(v, int))
        if st.get('schema_version'):
            out['schema'] = str(st['schema_version'])

    if not out:
        raise SystemExit('%s 既没给 /v1/policy 也没给 /v1/stats，没法记状态' % base)
    return out


def write_into(path, st):
    """把指纹写进结果文件的 env.state。先写临时文件再换名，写一半断电也不会毁掉原文件。"""
    if not os.path.exists(path):
        raise SystemExit('没有这个结果文件：%s' % path)
    with open(path, encoding='utf-8') as f:
        d = json.load(f)
    env = d.setdefault('env', {})
    if env.get('state') and env['state'] != st:
        print('[注意] 文件里原有指纹，将被覆盖：%s' % json.dumps(env['state'], ensure_ascii=False))
    env['state'] = st
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    print('[写入] %s 的 env.state' % path)


def selftest():
    """不联网的自测：喂假的 /v1/policy、/v1/stats，看算出来的指纹对不对。

    为什么要有：这个脚本平时只对着真库跑一次，算错了没人看得出来——
    而它算出来的东西是「以后解释分数差异」的唯一凭据。
    """
    bad = []
    n = [0]

    def ck(name, good, note=''):
        n[0] += 1
        print('  [%s] %s %s' % ('OK' if good else 'FAIL', name, note))
        if not good:
            bad.append(name)

    POL = {'expand.enabled': True, 'recency_enabled': False, 'query.rewrite': True,
           'decay.half_life_days': 30, 'window.n': 5}
    ST = {'counts': {'active': 118}, 'edges': {'causal': 4, 'semantic': 253, 'temporal': 117},
          'schema_version': '15'}

    HEALTH = {'version': '0.6.86', 'vector_backend': 'sqlite-vec'}

    def fake(base, path, token=''):
        if path == '/v1/policy':
            return POL
        if path == '/health':
            return HEALTH
        return ST

    st = lib_state('http://x', fetch=fake)
    want_fp = hashlib.sha256(
        json.dumps(POL, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()[:16]
    ck('policy_fp 是 policy 全量的 sha256 前 16 位', st.get('policy_fp') == want_fp, st.get('policy_fp', ''))
    ck('三个开关原样带出来', st.get('expand.enabled') is True and st.get('recency_enabled') is False)
    ck('edge 四类求和', st.get('edges') == 374, str(st.get('edges')))
    ck('active 与 schema 带出来', st.get('active') == 118 and st.get('schema') == '15')
    ck('服务版本带出来（比库状态更主导）', st.get('version') == '0.6.86', str(st.get('version')))

    # 键序变了，指纹必须不变（sort_keys 的意义）
    POL2 = dict(reversed(list(POL.items())))
    st2 = lib_state('http://x', fetch=lambda b, p, t='': (POL2 if p == '/v1/policy' else (HEALTH if p == '/health' else ST)))
    ck('policy 键序变了指纹不变', st2.get('policy_fp') == want_fp)

    # 反证：只动一个跟三个开关无关的键（衰减半衰期），指纹必须变。
    # 不变的话说明这指纹只盖了三个开关，那么「policy 全量不同」这件事就漏掉了。
    POL3 = dict(POL)
    POL3['decay.half_life_days'] = 31
    st3b = lib_state('http://x', fetch=lambda b, p, t='': (POL3 if p == '/v1/policy' else (HEALTH if p == '/health' else ST)))
    ck('改一个无关的 policy 键，指纹必须变', st3b.get('policy_fp') != want_fp, st3b.get('policy_fp', ''))

    # 写进结果文件：别的字段一个都不许动
    tmpdir = tempfile.mkdtemp()
    path = os.path.join(tmpdir, 'r.json')
    orig = {'summary': {'http': {'hit@1': 61}}, 'detail': {'http': [{'id': 'A01', 'rank': 1}]},
            'env': {'corpus_fp': '638611d6', 'state': {'policy_fp': 'old'}}}
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(orig, f, ensure_ascii=False)
    write_into(path, st)
    with open(path, encoding='utf-8') as f:
        got = json.load(f)
    ck('env.state 写进去了', got['env']['state'] == st)
    ck('summary 一个字没动', got['summary'] == orig['summary'])
    ck('detail 一个字没动', got['detail'] == orig['detail'])
    ck('语料指纹还在', got['env']['corpus_fp'] == '638611d6')
    ck('没留临时文件', not os.path.exists(path + '.tmp'))

    # 空库：/v1/stats 什么都没有时，只出 policy 那一半，不许崩
    st3 = lib_state('http://x', fetch=lambda b, p, t='': (POL if p == '/v1/policy' else (HEALTH if p == '/health' else {})))
    ck('stats 为空也能出指纹', st3.get('policy_fp') == want_fp and 'edges' not in st3)

    shutil.rmtree(tmpdir, ignore_errors=True)
    print()
    if bad:
        print('自测有 %d 项不对：%s' % (len(bad), '、'.join(bad)))
        return 1
    print('自测全过（%d 项）' % n[0])
    return 0


def main():
    ap = argparse.ArgumentParser(description='给跑分结果补库状态指纹')
    ap.add_argument('base', nargs='?', default='', help='库地址，如 http://127.0.0.1:7813')
    ap.add_argument('--token', default='')
    ap.add_argument('--into', default='', help='把指纹写进这份结果文件的 env.state')
    ap.add_argument('--selftest', action='store_true', help='不联网跑自测（喂假数据）')
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    st = lib_state(a.base, a.token)
    print(json.dumps(st, ensure_ascii=False))

    if not a.into:
        return 0
    write_into(a.into, st)
    return 0


if __name__ == '__main__':
    sys.exit(main())