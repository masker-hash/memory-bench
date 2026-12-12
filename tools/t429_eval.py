#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T-429 单一裁决 eval（S4-2）：一条命令算完 A/C/L/E 四因子 + 四闸门，出一份 eval.json。

为什么要有它（2026-12-10 S4）：
  现在每改一处代码都要跑四五个脚本（79 题、个人 40 题、四闸门、延迟、体积），
  各脚本各说各话，判断"这次改动到底算不算进步"要靠人脑合并 —— 这正是
  S0→S3 期间出过两次"只挑对自己有利的那个数看"的地方。这里把口径写死进代码：
  一份文件、一个 pass/fail、退出码 0/2，谁跑都一样。

四因子（照架构史 §7.1 的 S = A×C×L×E）：
  A 准确率  = 79 题 pass@1 / pass@3（owner 口径；题库带 expect_also 的别名口径也一并算）
  C 覆盖    = 个人 40 题 pass@1 × owner 档记忆近 7 天被命中比例
  L 延迟    = 逐题 HTTP 往返 p50（客户端口径）
  E 效率    = 服务进程 CPU 秒 / 每次检索（读 /proc/<pid>/stat 差值，不猜）

用法（容器内）：
  python /data/tools/t429_eval.py                 # 跑全套，写 /data/tools/eval.json
  python /data/tools/t429_eval.py --no-burst      # 跳过 191 次写回放（敏感时段）
  python /data/tools/t429_eval.py --quiet         # 只打一行结论
退出码：0=全过，2=有项不过（详情看 eval.json）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import statistics
import sys
import time

sys.path.insert(0, '/data/tools')
import t429_gate as G  # 复用同一套测量函数，避免两套口径漂移

DB = '/data/mnemo.db'
BANK79 = '/data/tools/ruler_80_v5_fp.json'
BANK40 = '/data/tools/ruler-personal-40.json'
OUT = '/data/tools/eval.json'
OWNER_WINDOW_DAYS = 7


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%S')


def q(sql, params=()):
    con = sqlite3.connect('file:%s?mode=ro' % DB, uri=True)
    con.row_factory = sqlite3.Row
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


def q1(sql, params=()):
    rows = q(sql, params)
    return rows[0] if rows else None


# ------------------------------------------------------------------ E：CPU 账
def _svc_pids():
    """找出 mnemo 服务进程（uvicorn/api），排除 eval 自己这个 python。"""
    me = os.getpid()
    pids = []
    for name in os.listdir('/proc'):
        if not name.isdigit() or int(name) == me:
            continue
        try:
            with open('/proc/%s/cmdline' % name, 'rb') as f:
                cmd = f.read().decode('utf-8', 'replace').replace('\x00', ' ')
        except Exception:
            continue
        # 服务本体是 pid 1 的「python -m mnemo.cli serve --host 0.0.0.0 --port 7788」
        # （2026-12-10 实测），不是 uvicorn 命令行，所以按 cli+serve 认。
        if (('mnemo' in cmd and ('serve' in cmd or 'uvicorn' in cmd)) or 'uvicorn' in cmd) \
                and 'eval.py' not in cmd:
            pids.append(int(name))
    return pids


def _cpu_snap(pids):
    out = {}
    for pid in pids:
        try:
            with open('/proc/%d/stat' % pid) as f:
                parts = f.read().split()
            out[pid] = int(parts[13]) + int(parts[14])  # utime+stime，单位 clock tick
        except Exception:
            pass
    return out


def bank_check():
    """尺子自检（零检索成本）：每道题的 expect/expect_also 里至少要有一条活指针。

    2026-12-10 实测教训：79 题里有 10 道题的 expect 混着 superseded/archived 的死指针
    （Q05/Q43 就是靠 expect_also 才救回来的）。只要整题还有一条活指针就没事，
    全死则这道题永远不可能过——那是题库在骗人，不是检索不行。
    """
    dead, half = [], 0
    for path in (BANK79, BANK40):
        for it in json.load(open(path, encoding='utf-8'))['items']:
            if it.get('label', 'score') != 'score':
                continue
            sts = []
            for key in ('expect', 'expect_also'):
                for e in (it.get(key) or []):
                    r = q1("SELECT state FROM memory WHERE id=?", (e,))
                    sts.append((key, e, r['state'] if r else 'MISSING'))
            alive = [s for s in sts if s[2] in ('active', 'cold')]
            if not alive:
                dead.append({'q': it['id'], 'pointers': sts})
            elif len(alive) < len(sts):
                half += 1
    return {'dead': dead, 'half_dead': half}


# ------------------------------------------------------------------ A：79 题
def run_bank(path, alias=True):
    items = [x for x in json.load(open(path, encoding='utf-8'))['items']
             if x.get('label', 'score') == 'score']
    p1 = p3 = p5 = p1a = p3a = 0
    lat = []
    ranks, ranks_a = {}, {}
    for it in items:
        qid = it['id']
        exp = list(it.get('expect') or [])
        also = list(it.get('expect_also') or []) if alias else []
        try:
            d, ms = G.search(it['q'], 8)
        except Exception:
            ranks[qid] = ranks_a[qid] = 99
            continue
        lat.append(ms)
        ids = [x.get('id') for x in (d.get('results') or [])]
        r = 99
        for e in exp:
            if e in ids:
                r = min(r, ids.index(e) + 1)
        ra = r
        for e in also:
            if e in ids:
                ra = min(ra, ids.index(e) + 1)
        ranks[qid], ranks_a[qid] = r, ra
        p1 += r == 1
        p3 += r <= 3
        p5 += r <= 5
        p1a += ra == 1
        p3a += ra <= 3
    lat.sort()
    n = len(items)

    def pc(x):
        return round(x / n, 3) if n else 0.0

    return {'n': n, 'pass1': p1, 'pass3': p3, 'pass5': p5,
            'pass1_alias': p1a, 'pass3_alias': p3a,
            'rate1': pc(p1), 'rate3': pc(p3), 'rate1_alias': pc(p1a),
            'p50_ms': round(lat[len(lat) // 2]) if lat else None,
            'p90_ms': round(lat[int(len(lat) * 0.9)]) if lat else None,
            'ranks': ranks, 'ranks_alias': ranks_a}


# ------------------------------------------------------------------ C：覆盖
def run_cover(personal):
    con = sqlite3.connect('file:%s?mode=ro' % DB, uri=True)
    con.row_factory = sqlite3.Row
    since = time.strftime('%Y-%m-%dT%H:%M:%S',
                          time.localtime(time.time() - OWNER_WINDOW_DAYS * 86400))
    tot = con.execute("SELECT count(*) AS c FROM memory WHERE scope='owner' "
                      "AND state='active'").fetchone()['c'] or 0
    hit = con.execute("SELECT count(*) AS c FROM memory WHERE scope='owner' "
                      "AND state='active' AND last_access_at >= ?", (since,)).fetchone()['c'] or 0
    # 另一条旁证：inject 轨迹里出现过的 owner 条目（不依赖 last_access_at 的口径）
    seen = 0
    try:
        rows = con.execute("SELECT item_ids FROM recall_trace WHERE ts >= ? "
                           "AND mode='inject'", (since,)).fetchall()
        ids = set()
        for r in rows:
            try:
                for x in json.loads(r['item_ids'] or '[]'):
                    ids.add(str(x))
            except Exception:
                pass
        if ids and tot:
            marks = ','.join('?' * len(ids))
            seen = con.execute("SELECT count(*) AS c FROM memory WHERE scope='owner' "
                               "AND state='active' AND id IN (%s)" % marks,
                               tuple(ids)).fetchone()['c'] or 0
    except Exception:
        seen = 0
    con.close()
    out = {'owner_active': tot, 'hit_7d': hit, 'trace_owner_7d': seen,
           'hit_rate': round(hit / tot, 3) if tot else 0.0,
           'trace_rate': round(seen / tot, 3) if tot else 0.0,
           'window_days': OWNER_WINDOW_DAYS}
    out.update({'personal_' + k: v for k, v in personal.items()})
    return out


def storage():
    size = os.path.getsize(DB) + (os.path.getsize(DB + '-wal') if os.path.exists(DB + '-wal') else 0)
    r = q1("SELECT (SELECT count(*) FROM memory) AS memory, "
           "(SELECT count(*) FROM memory WHERE state='active') AS active, "
           "(SELECT count(*) FROM memory WHERE kind='doc_chunk') AS doc_chunk") or {}
    return {'db_mb': round(size / 1048576.0, 1),
            'memory': r['memory'], 'active': r['active'], 'doc_chunk': r['doc_chunk']}


def cross_program(days: int = 7):
    """X 跨程序共用分（只报数，不做闸门）。

    口径：近 N 天的 recall_trace 里，各 client 检索回来的条目中「作者不是它自己」的比例。
    均值越高 = 多个程序真的在共用一个记忆库，而不是各写各的。
    作者判定：meta.client 优先，退回 source。系统自动产物（edgeever/reflection 等）
    单独记一列，避免"读到 100% 别人的东西"其实是读到了导入语料。
    """
    AUTO = {'edgeever', 'gallery-index', 'mnemon-doc', 'mnemon:meow-memory', 'reflection',
            'short-triage', 'doc_section', 'index-ledger', 'mnemo-maintain', 'imprint'}
    from datetime import datetime, timedelta, timezone
    auth = {}
    for r in q("SELECT id, source, meta FROM memory"):
        cli = None
        try:
            cli = (json.loads(r['meta'] or '{}') or {}).get('client')
        except Exception:
            pass
        auth[r['id']] = str(cli or r['source'] or '?')
    per = {}
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime('%Y-%m-%dT%H:%M:%SZ')
    for r in q("SELECT client, item_ids FROM recall_trace WHERE ts >= ? AND item_ids IS NOT NULL",
               (cutoff,)):
        try:
            ids = json.loads(r['item_ids'] or '[]')
        except Exception:
            continue
        cli = r['client'] or '?'
        acc = per.setdefault(cli, [0, 0, 0])
        for mid in ids:
            a = auth.get(mid, '?')
            acc[0] += 1
            acc[1] += 1 if a != cli else 0
            acc[2] += 1 if a in AUTO else 0
    tot = sum(v[0] for v in per.values())
    other = sum(v[1] for v in per.values())
    return {'window_days': days, 'clients': len(per), 'items': tot,
            'cross_author_rate': round(other / tot, 3) if tot else None,
            'top': sorted(((k, v[0], round(v[1] / v[0], 3) if v[0] else 0, v[2])
                           for k, v in per.items()), key=lambda x: -x[1])[:5]}


def self_growth(days: int = 7):
    """G 自我升级产出体检（只报数，不做闸门）。

    口径：source in (reflection, growth) 的条 = grow 自己生成的记忆。
    ① active 存了多少；② 近 N 天被取回的条次与占比；③ 去重后真被用到的条数。
    实测 130 条、占取回 4.9%、去重 33 条被用到、8 条是尺子里的期望答案。
    """
    from datetime import datetime, timedelta, timezone
    act = q1("SELECT count(*) FROM memory WHERE state='active' AND source IN "
             "('reflection','growth')")[0]
    ids = set(r['id'] for r in q("SELECT id FROM memory WHERE state='active' "
                                 "AND source IN ('reflection','growth')"))
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime('%Y-%m-%dT%H:%M:%SZ')
    got, tot, hit = set(), 0, 0
    for r in q("SELECT item_ids FROM recall_trace WHERE ts >= ? AND item_ids IS NOT NULL",
               (cutoff,)):
        try:
            lst = json.loads(r['item_ids'] or '[]')
        except Exception:
            continue
        tot += len(lst)
        for x in lst:
            if x in ids:
                got.add(x)
                hit += 1
    grows = q1("SELECT count(*) FROM oplog WHERE op='grow' AND ts >= ?", (cutoff,))[0]
    return {'active': act, 'window_days': days, 'retrieved_items': tot, 'hit': hit,
            'share': round(hit / tot, 3) if tot else None,
            'distinct_used': len(got), 'grow_events': grows}


def forget_readiness():
    """F 遗忘体检（只报数，不做闸门）。

    两件事：① 现网 retention 是不是真在衰减（全 1.0 说明"自动遗忘"没发生过）；
    ② 把 now 往前推 365 天，按 forgetting.py 同一套分支算「会清掉多少、会不会伤到 owner/pinned」。
    实测 +365 天：清除 70（fact 66/event 60…）、归档 90、owner/pinned 伤害 0。
    """
    from datetime import datetime, timedelta, timezone
    from mnemo.forgetting import retention_score, is_immune, days_since
    from mnemo.decay import half_life_map
    pol = {r['key']: r['value'] for r in q("SELECT key, value FROM policy")}

    def num(k, d):
        try:
            return float(pol.get(k, d))
        except Exception:
            return float(d)
    hl_base = num('half_life_days', 21)
    hl_map = half_life_map(pol)
    cold_th, arch_th, purge_th = num('cold_threshold', .35), num('archive_threshold', .12), num('purge_threshold', .02)
    rdays = int(num('retention_days', 365))
    imp_bar, acc_bar = num('immunity_importance', .75), int(num('immunity_access', 8))
    avg = q1("SELECT avg(retention) AS a, "
             "sum(CASE WHEN last_access_at IS NULL THEN 1 ELSE 0 END) AS never "
             "FROM memory WHERE state='active'") or {}
    rows = [dict(r) for r in q("SELECT id, kind, scope, importance, access_count, pinned, state, "
                               "retention, created_at, updated_at, last_access_at, meta FROM memory "
                               "WHERE state!='deleted'")]
    now = datetime.now(timezone.utc) + timedelta(days=365)
    purge = arch = 0
    harm = 0
    for d in rows:
        try:
            hl = float(hl_map.get(d['kind'], hl_base))
        except Exception:
            hl = hl_base
        if is_immune(d, importance_bar=imp_bar, access_bar=acc_bar, access_min_imp=0.4):
            continue
        rv = retention_score(d, now, hl, anchor=d.get('last_access_at') or d.get('updated_at'))
        if rv < arch_th:
            if rv < purge_th and days_since(d.get('last_access_at') or d.get('updated_at'), now) > rdays:
                purge += 1
                if d['pinned'] or str(d['scope'] or '').startswith('owner'):
                    harm += 1
            else:
                arch += 1
    return {'retention_avg': round(float(avg['a'] or 0), 3),
            'active_never_access': avg['never'],
            'sim_365': {'purge': purge, 'archive': arch, 'harm_owner_pinned': harm}}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--no-burst', action='store_true')
    ap.add_argument('--quiet', action='store_true')
    a = ap.parse_args()

    base = {}
    if os.path.exists(G.BASE_FILE):
        try:
            base = json.load(open(G.BASE_FILE, encoding='utf-8'))
        except Exception:
            base = {}

    pids = _svc_pids()
    cpu0 = _cpu_snap(pids)
    t0 = time.time()
    searches = 0

    A = run_bank(BANK79)
    searches += A['n']
    P = run_bank(BANK40, alias=False)   # 个人尺子没有 expect_also
    searches += P['n']
    C = run_cover({'pass1': P['pass1'], 'pass3': P['pass3'], 'n': P['n'],
                   'rate1': P['rate1'], 'rate3': P['rate3']})

    T = G.gate_title()
    searches += T['n']
    gate_title_ok = T['r10'] >= ((base.get('title') or {}).get('r10') or T['r10'])
    title = {'value': T['r10'], 'threshold': (base.get('title') or {}).get('r10'),
             'pass': gate_title_ok, 'detail': T}

    # ruler 闸门单独走一遍会和 A 重复花 79 次检索；这里用 A 的名次直接比对基线，一次都不用再跑。
    # 2026-12-10（S11-2）：换过金标的题不参与比对——基线的名次是拿旧金标量的，尺子换了怎么比都不算数。
    # 只登记真正换过的题，写清旧/新 id 与理由，谁看都能复核。
    GOLD_MOVED = {
        'Q18': {'old': 'mem_210329d7128a43e6', 'new': 'mem_99356c662c1e4243',
                'why': '旧金标是画像条，全文无内存数字，答不了「存文件那台机器的内存多大」；新金标是 NAS 硬件规格条（8GB+2GB=10GB）'},
        'Q56': {'old': 'mem_fdd69249c1aa408b', 'new': 'mem_4e24cc3012394231',
                'why': '旧金标是 reflection 聚合条（讲 11-18 那场决策经过，top8 都进不来）；新金标是【铁律·NAS 优先 SSH】规矩条，正文自带这条问法的「问法」行，实测第 1'},
        'Q03': {'old': 'mem_be28e5ede2f743a1', 'new': 'mem_b818f77098784513',
                'why': '旧金标是「原话留档」事件条，正文只有「A 股尾盘选股 是每个工作日的计划任务」，答的是什么时候跑、不是规则；'
                       '新金标是规矩条本体「选股规则不许开口子，执行问题必须交代」，实测第 1（旧条降为 expect_also）'},
        'Q65': {'old': 'mem_42a18684f7a64fd0', 'new': 'mem_f0b4a49ec78540df',
                'why': '整题换掉：主人 2026-12-11 说「妤妤现在不做总管了，是 QQ 上的陪伴型智能助手，能做力所能及的事」。'
                       '旧题问「管理型 AI 提示词做到哪一步」已无现实对象，旧金标（大总管授权）只作历史；'
                       '新题问「妤妤现在是什么定位」，新金标是新写的定位事实，实测第 1（0.90 vs 0.27）'},
    }
    brows = ((base.get('ruler') or {}).get('ranks') or {})
    reg = []
    skipped = []
    if brows:
        for qid, rank in A['ranks'].items():
            if qid in GOLD_MOVED:
                skipped.append(qid)
                continue
            old = brows.get(qid)
            if old is not None and rank > old:
                reg.append({'q': qid, 'was': old, 'now': rank})
    ruler = {'value': len(reg), 'threshold': 0, 'pass': not reg,
             'detail': {'regressed': reg, 'gold_moved': skipped}}

    # E 只算「检索路径」的 CPU：在 burst 之前先结一次账。
    # 2026-12-10 首次实测教训：把 191 次写 + 180 次并发检索的 CPU 摊进 159 次检索，
    # 得出 1.146s/次（假高 60%）—— burst 是压力测试，不是日常检索成本。
    cpu_e = _cpu_snap(pids)
    try:
        tick = float(os.sysconf('SC_CLK_TCK')) or 100.0
    except Exception:
        tick = 100.0
    cpu_s = sum(max(0, cpu_e.get(p, 0) - cpu0.get(p, 0)) for p in set(cpu0) | set(cpu_e)) / tick
    el_wall = time.time() - t0

    burst = None
    if not a.no_burst:
        z = G.gate_burst()
        bad = z['fails'] + (0 if z['rows_landed'] >= z['writes'] else 1) \
            + (0 if z['spill_after'] <= z['spill_before'] else 1)
        burst = {'value': bad, 'threshold': 0, 'pass': bad == 0, 'detail': z}

    c6r = G.gate_c6()
    b6 = base.get('c6')
    ok6 = c6r.get('ok') is True
    if ok6 and b6:
        ok6 = (b6.get('plain'), b6.get('raw'), b6.get('desk')) == \
              (c6r.get('plain'), c6r.get('raw'), c6r.get('desk'))
    c6 = {'value': 0 if ok6 else 1, 'threshold': 0, 'pass': ok6, 'detail': c6r}

    wall = time.time() - t0
    E = {'cpu_s': round(cpu_s, 2), 'wall_s': round(wall, 1), 'el_wall_s': round(el_wall, 1),
         'searches': searches,
         'cpu_s_per_search': round(cpu_s / searches, 3) if searches else None}

    L = {'p50_ms': A['p50_ms'], 'p90_ms': A['p90_ms'], 'title_p50_ms': T.get('p50_ms')}
    bk = bank_check()
    X = cross_program()
    F = forget_readiness()
    SG = self_growth()

    # 门槛写死在这里，不随测量浮动（C 的 0.5 是架构史 §7.2 S4 的验收线）
    gates = {
        'A_pass1>=0.72': A['rate1'] >= 0.72,
        'A_pass3>=0.85': A['rate3'] >= 0.85,
        'C_personal>=0.60': C['personal_rate1'] >= 0.60,
        'C_owner_hit>=0.50': C['hit_rate'] >= 0.50,
        'L_p50<=500ms': (L['p50_ms'] or 9999) <= 500,
        'E_cpu<=1.0s': (E['cpu_s_per_search'] or 99) <= 1.0,
        'gate_ruler': ruler['pass'],
        'gate_title': title['pass'],
        'gate_c6': c6['pass'],
        'gate_bank': not bk['dead'],
    }
    if burst is not None:
        gates['gate_burst'] = burst['pass']
    verdict = all(gates.values())
    failed = [k for k, v in gates.items() if not v]

    res = {'at': now(), 'pass': verdict, 'failed': failed, 'checks': gates,
           'A': {k: v for k, v in A.items() if not k.startswith('ranks')},
           'C': C, 'L': L, 'E': E,
           'X': X, 'F': F, 'G': SG,
           'storage': storage(),
           'gates': {'ruler': ruler, 'title': title, 'c6': c6,
                     'burst': burst, 'bank': bk},
           'miss79': sorted([k for k, v in A['ranks'].items() if v > 1]),
           'miss40': sorted([k for k, v in P['ranks'].items() if v > 1])}
    json.dump(res, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    if a.quiet:
        print(json.dumps({'pass': verdict, 'failed': failed,
                          'A': res['A']['rate1'], 'C': C['hit_rate'],
                          'p50': L['p50_ms'], 'E': E['cpu_s_per_search']},
                         ensure_ascii=False))
    else:
        print(json.dumps({k: res[k] for k in ('at', 'pass', 'failed', 'checks',
                                              'A', 'C', 'L', 'E', 'X', 'F', 'G', 'storage',
                                              'miss79', 'miss40')}, ensure_ascii=False, indent=1))
    return 0 if verdict else 2


if __name__ == '__main__':
    sys.exit(main())


