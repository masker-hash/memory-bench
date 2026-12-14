# -*- coding: utf-8 -*-
r"""就绪闸：灌完库到开跑之间，插一道「别名通道到底看不看得见新数据」的闸。

为什么要有这个（2026-12-16）：
  昨天量出 `71` 与 `72` 的差是 `mem_alias` 整表缓存 60 秒没刷（见 `docs\别名缓存-20261215.md`）。
  靠「跑分前 Sleep 65 秒」不可靠：机器快慢、灌库耗时、跑题耗时都会把窗口推迟或提前，
  而且没人会记得加这一句。**能设就不要等。**

  闸的做法是把 `alias.ttl_s` 设成 1 秒并回读确认：缓存最多滞后 1 秒，之后测到的就是
  「就绪口径」。实测 ttl=1 与「等 90 秒」逐题零差异，没有副作用。

四种用法：
  `--arm`    把 alias.ttl_s 设 1 并回读确认（给临时空库用；会写 policy）
  `--status` 只读：报 alias.ttl_s / alias.on 与 /health 的 alias 通道计数，判断现在测会不会吃亏
  `--probe`  真问一句，看 trace 里有没有 alias 通道、金标排第几（用来验证闸生效）
  `--audit`  扫 bench\results\*.json，列出每份成绩单的 @1 与「口径能不能判定」

用法：
  python tools\就绪闸.py --arm --base http://<空库> --token <t>
  python tools\就绪闸.py --status --base http://<空库> --token <t>
  python tools\就绪闸.py --probe --base http://<空库> --token <t> --qid S01
  python tools\就绪闸.py --audit
  --selftest 造假的 policy 响应自测，不连库
"""
import argparse
import glob
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

READY_TTL = 1
WARN_TTL = 5


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def rb_mod():
    return _load('rb', os.path.join(ROOT, 'bench', 'run_bench.py'))


def get(base, path, token, timeout=20):
    import urllib.request
    req = urllib.request.Request(base.rstrip('/') + path, headers={'Accept': 'application/json'})
    if token:
        req.add_header('Authorization', 'Bearer %s' % token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode('utf-8', 'replace')
    try:
        return json.loads(raw) if raw.strip() else {}
    except Exception:
        return {'_raw': raw[:400]}


def put_policy(base, key, value, token, timeout=20):
    import urllib.request
    import urllib.parse
    url = base.rstrip('/') + '/v1/policy/' + key + '?value=' + urllib.parse.quote(str(value))
    req = urllib.request.Request(url, method='PUT', headers={'Accept': 'application/json'})
    if token:
        req.add_header('Authorization', 'Bearer %s' % token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode('utf-8', 'replace')
    try:
        return json.loads(raw) if raw.strip() else {}
    except Exception:
        return {'_raw': raw[:400]}


def read_alias_policy(base, token):
    """从整份 policy 里挑出别名相关的三个键；读不到就给 None，别猜。"""
    pol = get(base, '/v1/policy', token)
    if not isinstance(pol, dict):
        return {}
    out = {}
    for k in ('alias.on', 'alias.ttl_s', 'alias.cov'):
        if k in pol:
            out[k] = pol[k]
    return out


def judge(alias_pol, warn_ttl=WARN_TTL):
    """给一个「现在测会不会吃亏」的判断，只依据 ttl 与 on 两个键。"""
    on = str(alias_pol.get('alias.on', 1)).strip().lower()
    if on in ('0', 'false', 'off'):
        return 'off', '别名通道被关掉了（alias.on=0），这时的分数不含这条通道'
    try:
        ttl = float(alias_pol.get('alias.ttl_s', 60))
    except Exception:
        ttl = 60.0
    if ttl <= warn_ttl:
        return 'ready', '缓存最多滞后 %.1f 秒，测到的就是就绪口径' % ttl
    return 'stale_risk', ('缓存 %.0f 秒，灌完立刻测会读到旧表（甚至空表）——先 --arm，或等 %.0f 秒'
                          % (ttl, ttl + 5))


def do_arm(base, token, quiet=False):
    put_policy(base, 'alias.ttl_s', READY_TTL, token)
    got = read_alias_policy(base, token)
    ok = str(got.get('alias.ttl_s', '')).strip() in (str(READY_TTL), '%d.0' % READY_TTL)
    if not quiet:
        print('arm：alias.ttl_s 现为 %s（回读校验%s）' % (got.get('alias.ttl_s', '读不到'),
                                                '通过' if ok else '没通过'))
    return ok, got


def do_status(base, token):
    pol = read_alias_policy(base, token)
    state, why = judge(pol)
    print('policy：%s' % json.dumps(pol, ensure_ascii=False))
    print('判断：%s —— %s' % (state, why))
    try:
        h = get(base, '/health', token)
        ac = (h or {}).get('alias_channel')
        if ac:
            print('alias 通道计数：%s' % json.dumps(ac, ensure_ascii=False))
    except Exception as exc:
        print('读 /health 失败：%s' % exc)
    return 0 if state == 'ready' else 1


def do_probe(base, token, qid):
    rb = rb_mod()
    qs = {}
    with open(os.path.join(ROOT, 'bench', 'v2', 'questions.jsonl'), encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                d = json.loads(line)
                qs[d['id']] = d
    if qid not in qs:
        raise SystemExit('没有这道题：%s' % qid)
    q = qs[qid]
    r = rb.http_json(base.rstrip('/') + '/v1/search',
                     {'query': q['q'], 'k': 3, 'scope': 'bench'}, token)
    rows = []
    for it in rb._pick_results(r):
        tr = (it.get('trace') or {}) if isinstance(it, dict) else {}
        rows.append({'mid': rb._pick_id(it) if isinstance(it, dict) else it,
                     'score': round(float(it.get('score') or 0), 4) if isinstance(it, dict) else 0,
                     'chan': sorted([k for k, v in tr.items() if v])})
    alias_seen = any(('alias' in x['chan']) or ('alias_soft' in x['chan']) for x in rows)
    print('题 %s：%s' % (qid, q['q']))
    for n, x in enumerate(rows, 1):
        print('  第%d名 %.4f  %s' % (n, x['score'], ','.join(x['chan']) or '（无通道标记）'))
    print('别名通道：%s' % ('命中（前 3 里有 alias/alias_soft）' if alias_seen else '没命中'))
    return 0 if alias_seen else 1


def do_audit(pattern=None):
    pattern = pattern or os.path.join(ROOT, 'bench', 'results', '*.json')
    rows = []
    for p in sorted(glob.glob(pattern)):
        try:
            with open(p, encoding='utf-8') as f:
                d = json.load(f)
        except Exception:
            continue
        s = (d.get('summary') or {}).get('http') if isinstance(d, dict) else None
        if not s:
            continue
        st = (d.get('env') or {}).get('state') or {}
        rows.append({'file': os.path.basename(p), 'at1': s.get('hit@1'),
                     'ttl': st.get('alias_ttl_s'), 'n': s.get('n')})
    if not rows:
        print('没扫到成绩单')
        return 1
    known = [r for r in rows if r['ttl'] is not None]
    print('成绩单 %d 份，其中记了别名缓存寿命的 %d 份' % (len(rows), len(known)))
    print('| 成绩单 | @1 | 题数 | 记下的 alias.ttl_s |')
    print('|---|---|---|---|')
    for r in rows:
        print('| %s | %s | %s | %s |' % (r['file'], r['at1'], r['n'],
                                        r['ttl'] if r['ttl'] is not None else '未记录'))
    return 0


def selftest():
    ok = 0
    assert judge({'alias.on': 1, 'alias.ttl_s': 60})[0] == 'stale_risk'
    ok += 1
    assert judge({'alias.on': 1, 'alias.ttl_s': '1'})[0] == 'ready'
    ok += 1
    assert judge({'alias.on': 1, 'alias.ttl_s': 1.0})[0] == 'ready'
    ok += 1
    assert judge({'alias.on': '0'})[0] == 'off'
    ok += 1
    assert judge({})[0] == 'stale_risk'   # 读不到 ttl 时按默认 60 算，不许当成就绪
    ok += 1
    assert judge({'alias.ttl_s': 3})[0] == 'ready'
    ok += 1
    assert judge({'alias.ttl_s': 6})[0] == 'stale_risk'
    ok += 1
    print('自测 %d 项全过' % ok)
    return 0


def main():
    ap = argparse.ArgumentParser(description='就绪闸：让别名通道在开跑前一定是新鲜的')
    ap.add_argument('--arm', action='store_true', help='把 alias.ttl_s 设成 1 并回读确认（写 policy）')
    ap.add_argument('--status', action='store_true', help='只读：报别名缓存状态与通道计数')
    ap.add_argument('--probe', action='store_true', help='真问一句，看别名通道是否命中')
    ap.add_argument('--audit', action='store_true', help='扫成绩单，列出 @1 与有没有记缓存寿命')
    ap.add_argument('--base', default='')
    ap.add_argument('--token', default='')
    ap.add_argument('--qid', default='S01')
    ap.add_argument('--pattern', default='')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.audit:
        return do_audit(a.pattern or None)
    if not a.base:
        ap.error('要给 --base')
    if a.arm:
        ok, _ = do_arm(a.base, a.token)
        return 0 if ok else 1
    if a.status:
        return do_status(a.base, a.token)
    if a.probe:
        return do_probe(a.base, a.token, a.qid)
    ap.error('要选一个：--arm / --status / --probe / --audit / --selftest')
    return 2


if __name__ == '__main__':
    sys.exit(main())