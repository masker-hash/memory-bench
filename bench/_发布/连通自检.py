# -*- coding: utf-8 -*-
"""连通自检：给一个记忆库地址，十秒钟判断它能不能跑这套题。

为什么要它：跑分之前最容易卡在四件事上——地址写错、没给令牌、写不进去、检索接口的问法不认。
这四件事任何一件错，`run_bench.py` 都要等到写语料或跑第 1 道题才报，人已经白等一轮。

用法：
    python 连通自检.py --base-url http://127.0.0.1:7788
    python 连通自检.py --base-url http://127.0.0.1:7788 --token 你的令牌
    python 连通自检.py --base-url http://127.0.0.1:7788 --no-write     # 只查读，不写测试记忆

检查五项，逐项打勾或写清差在哪：
    1 健康   /health 通不通
    2 嵌入   embed_quality 是不是真向量（degraded 档分数会掉到 40% 上下）
    3 写入   POST /v1/memories 写得进去、拿得到 id
    4 检索   能把刚写那条按问句捞回来（四种问法轮流试）
    5 注入   /v1/inject 能不能判「库里没有」（缺了不算失败，只说明假题那一维测不了）

写进去的那条带 tags `bench-QC`，跑完记得按这个标签删掉；不删也不影响跑分，只是多一条。
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


def call(url, payload=None, token='', method='GET', timeout=12):
    """发一次请求，返回 (状态码, 解析后的 JSON 或原始文本)。不抛异常，交给调用方判断。"""
    data = None
    headers = {'Accept': 'application/json'}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    if token:
        headers['Authorization'] = 'Bearer %s' % token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode('utf-8', 'replace')
            try:
                return r.status, json.loads(body)
            except Exception:
                return r.status, body
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8', 'replace')[:200]
    except Exception as e:
        return 0, str(e)


def pick_id(obj):
    """各家写入返回的 id 字段名不一样，挨个试。"""
    if not isinstance(obj, dict):
        return ''
    for k in ('id', 'memory_id', 'uid', '_id'):
        if obj.get(k):
            return str(obj[k])
    for k in ('data', 'memory', 'item', 'result'):
        v = obj.get(k)
        if isinstance(v, dict):
            got = pick_id(v)
            if got:
                return got
    return ''


def pick_list(obj):
    """检索返回的条目列表，同样各家不同。"""
    if isinstance(obj, list):
        return obj
    if not isinstance(obj, dict):
        return []
    for k in ('results', 'items', 'data', 'memories', 'hits'):
        v = obj.get(k)
        if isinstance(v, list):
            return v
        if isinstance(v, dict):
            for kk in ('results', 'items', 'list'):
                if isinstance(v.get(kk), list):
                    return v[kk]
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base-url', required=True)
    ap.add_argument('--token', default='')
    ap.add_argument('--no-write', action='store_true')
    a = ap.parse_args()
    base = a.base_url.rstrip('/')

    ok, fail = [], []

    def mark(good, name, detail):
        print(('  [OK]   ' if good else '  [差]   ') + name + '：' + detail)
        (ok if good else fail).append(name)

    print('\n查 %s\n' % base)

    # 1 健康
    st, h = call(base + '/health', token=a.token)
    if not (st == 200 and isinstance(h, dict)):
        st, h = call(base + '/v1/health', token=a.token)
    if st != 200 or not isinstance(h, dict):
        mark(False, '健康', '连不上 /health（返回 %s）。先确认地址和端口，再确认库在跑' % st)
        h = {}
    else:
        mark(True, '健康', '通，版本 %s' % (h.get('version') or '未报'))

    # 2 嵌入
    q = str((h or {}).get('embed_quality') or '').lower()
    if not h:
        mark(False, '嵌入', '健康没查通，这项跳过')
    elif 'degraded' in q:
        mark(False, '嵌入', '退化档（%s）。能跑，但分数会掉到 40%% 上下，只够证明连通'
             % h.get('embed_quality'))
    elif not q:
        mark(False, '嵌入', '/health 里没有 embed_quality，确认是真向量再来比')
    else:
        mark(True, '嵌入', '%s（%s）' % (h.get('embed_quality'), h.get('vector_backend') or '后端未报'))

    # 3 写入
    mid, content = '', '连通自检用的一条测试记忆，可删。'
    stamp = time.strftime('%H%M%S')
    if a.no_write:
        mark(True, '写入', '按你的要求跳过（--no-write）')
    elif not h:
        mark(False, '写入', '健康没查通，这项跳过')
    else:
        body = {'title': '连通自检 %s' % stamp, 'content': content,
                'kind': 'fact', 'scope': 'bench', 'tags': ['bench-QC']}
        st, r = call(base + '/v1/memories', body, a.token, 'POST')
        mid = pick_id(r)
        if st in (200, 201) and mid:
            mark(True, '写入', '写进去了，id %s' % mid)
        elif st in (200, 201):
            mark(False, '写入', '写通了但没拿到 id，返回是：%s' % json.dumps(r, ensure_ascii=False)[:120])
        else:
            mark(False, '写入', '写不进去（%s）：%s' % (st, str(r)[:140]))

    # 4 检索
    if not mid:
        mark(False, '检索', '没写进去，这项跳过')
    else:
        qt = urllib.parse.quote('连通自检')
        tries = [
            ('GET', base + '/v1/search?q=' + qt + '&k=5&scope=bench', None),
            ('GET', base + '/v1/search?q=' + qt + '&k=5', None),
            ('POST', base + '/v1/search', {'query': '连通自检', 'k': 5, 'scope': 'bench'}),
            ('POST', base + '/v1/search', {'query': '连通自检', 'k': 5}),
        ]
        hit = False
        last = ''
        for method, url, payload in tries:
            st, r = call(url, payload, a.token, method)
            if st != 200:
                last = '返回 %s' % st
                continue
            ids = []
            for it in pick_list(r):
                ids.append(pick_id(it) if isinstance(it, dict) else str(it))
            if mid in ids:
                hit = True
                break
            if ids:
                last = '回了 %d 条，但没有刚写那条' % len(ids)
            else:
                last = '回了空列表'
        if hit:
            mark(True, '检索', '刚写那条排在前五里')
        else:
            mark(False, '检索', '四种问法都没捞回刚写那条（最后一次：%s）。检查检索是不是按 scope/tags 过滤' % last)

    # 5 注入（可选，不算失败也不算通过：这一项决定 14 道假题怎么判）
    url = (base + '/v1/inject?q=' + urllib.parse.quote('这库里绝对没有的一件事')
           + '&n=3&floor=0.12&chars=300&scope=bench')
    st, j = call(url, token=a.token)
    if st == 0:
        print('  [-]    注入：地址没通，这项跳过')
    elif st == 200 and isinstance(j, dict) and ('count' in j or 'items' in j):
        mark(True, '注入', '有 /v1/inject，count=%s——假题那一维能测' % j.get('count'))
    elif st in (404, 405):
        print('  [-]    注入：这个库没有 /v1/inject（%s）。不影响跑分，只是 14 道假题只能按 search 档记' % st)
    else:
        print('  [-]    注入：/v1/inject 用不上（返回 %s）。假题那一维按 search 档记就好' % st)

    print('\n结果：%d 项通过，%d 项要处理' % (len(ok), len(fail)))
    if fail:
        print('要处理的：' + '、'.join(fail))
    if mid:
        print('\n清干净：库里有分区就按 tags `bench-QC` 删，没有分区就按标题「连通自检」删。不做自动删，免得删错东西。')
    if fail and '健康' in fail:
        print('从地址开始查：`curl %s/health` 能不能看到 JSON。' % base)
    print('')
    return 0 if not fail else 2


if __name__ == '__main__':
    sys.exit(main())
