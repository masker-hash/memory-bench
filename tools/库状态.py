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
import sys
import urllib.request

# 只比会真的改写名次的那几项；policy_fp 兜底其余 109 个键
KEYS = ('expand.enabled', 'recency_enabled', 'query.rewrite')


def get(base, path, token='', timeout=3):
    req = urllib.request.Request(base + path, headers={'Accept': 'application/json'})
    if token:
        req.add_header('Authorization', 'Bearer %s' % token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))


def lib_state(base, token=''):
    base = (base or '').rstrip('/')
    if not base:
        raise SystemExit('得给一个库地址，比如 http://127.0.0.1:7813')
    out = {}

    pol = get(base, '/v1/policy', token)
    if isinstance(pol, dict) and pol:
        raw = json.dumps(pol, ensure_ascii=False, sort_keys=True).encode('utf-8')
        out['policy_fp'] = hashlib.sha256(raw).hexdigest()[:16]
        for k in KEYS:
            if k in pol:
                out[k] = pol[k]

    st = get(base, '/v1/stats', token)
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


def main():
    ap = argparse.ArgumentParser(description='给跑分结果补库状态指纹')
    ap.add_argument('base', help='库地址，如 http://127.0.0.1:7813')
    ap.add_argument('--token', default='')
    ap.add_argument('--into', default='', help='把指纹写进这份结果文件的 env.state')
    a = ap.parse_args()

    st = lib_state(a.base, a.token)
    print(json.dumps(st, ensure_ascii=False))

    if not a.into:
        return 0
    if not os.path.exists(a.into):
        raise SystemExit('没有这个结果文件：%s' % a.into)
    with open(a.into, encoding='utf-8') as f:
        d = json.load(f)
    env = d.setdefault('env', {})
    if env.get('state') and env['state'] != st:
        print('[注意] 文件里原有指纹，将被覆盖：%s' % json.dumps(env['state'], ensure_ascii=False))
    env['state'] = st
    # 先写临时文件再换名，避免写一半把结果文件毁了
    tmp = a.into + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, a.into)
    print('[写入] %s 的 env.state' % a.into)
    return 0


if __name__ == '__main__':
    sys.exit(main())