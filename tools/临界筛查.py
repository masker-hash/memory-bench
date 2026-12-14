# -*- coding: utf-8 -*-
r"""临界筛查：找出「干扰条比金标更像问句」的题——这类题天生会翻，跟 S01 一个毛病。

为什么要有它（2026-12-15 凌晨）：
  S01「我家现在的路由器是什么型号」在四个库里有三个把「爸妈家的路由器」排第一。
  摊开分数才看清：金标 m005 融合分更高（0.612 vs 0.501），但向量 sim 反而低
  （0.5998 vs 0.6205）——两条的距离只差一点点，融合里任何一项微动就会翻。
  这不是测量噪声，是**题面结构脆弱**：问句的字面更像干扰条。
  这样的题越多，整卷越经不起「换条件」。

做法：每道题问一次 k=5，把每条的 sim 与融合 score 都记下来，算三个量——
  gold_sim    金标里最高的向量 sim
  peer_sim    非金标里最高的向量 sim（最像的干扰条）
  margin      第一名与第二名的融合分差
判据（宁可少报）：peer_sim > gold_sim 的题标「字面反超」；margin < 0.02 的题标「分数贴身」。

用法：
  python tools\临界筛查.py --base http://127.0.0.1:7819 --token <t> --out bench\results\flaky_scan.json
要求：库里已经灌好 118 条语料（`假题重测.py` 跑完那个库就行），本脚本只问不写。
"""
import argparse
import json
import os
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def search(base, q, k, token):
    url = base.rstrip('/') + '/v1/search?q=%s&k=%d&scope=bench' % (urllib.parse.quote(q), k)
    req = urllib.request.Request(url, headers={'Accept': 'application/json'})
    if token:
        req.add_header('Authorization', 'Bearer %s' % token)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode('utf-8', 'replace')) or {}


def load_q():
    out = []
    with open(os.path.join(ROOT, 'bench', 'v2', 'questions.jsonl'), encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def bench_id(it):
    for t in (it.get('tags') or []):
        if isinstance(t, str) and t.startswith('bench-'):
            return t[len('bench-'):]
    return ''


def main():
    ap = argparse.ArgumentParser(description='临界筛查：找干扰条比金标更像问句的题')
    ap.add_argument('--base', default='http://127.0.0.1:7819')
    ap.add_argument('--token', default='')
    ap.add_argument('--k', type=int, default=5)
    ap.add_argument('--margin', type=float, default=0.02, help='融合分差小于这个数算「贴身」')
    ap.add_argument('--out', required=True)
    a = ap.parse_args()

    qs = load_q()
    rows = []
    for q in qs:
        res = search(a.base, q['q'], a.k, a.token)
        items = [it for it in (res.get('results') or res.get('hits') or res.get('items') or [])
                 if isinstance(it, dict)]
        gold = set(q['gold'])
        g_sims, p_sims, scored = [], [], []
        for n, it in enumerate(items, 1):
            bid = bench_id(it)
            sim = it.get('sim')
            if sim is None:
                continue
            (g_sims if bid in gold else p_sims).append(float(sim))
            if it.get('score') is not None:
                scored.append((n, float(it['score']), bid))
        if not g_sims:
            rows.append({'id': q['id'], 'q': q['q'], 'gold': q['gold'], 'miss': '金标没进前 k'})
            continue
        scored.sort()
        margin = (scored[0][1] - scored[1][1]) if len(scored) > 1 else None
        rows.append({'id': q['id'], 'q': q['q'], 'gold': q['gold'],
                     'gold_sim': round(max(g_sims), 4),
                     'peer_sim': round(max(p_sims), 4) if p_sims else None,
                     'margin': None if margin is None else round(margin, 4),
                     'top1': scored[0][2] if scored else '',
                     'gold_first': bool(scored) and scored[0][2] in gold})

    miss = [r for r in rows if r.get('miss')]
    if len(miss) > len(rows) // 5:
        raise SystemExit('有 %d/%d 道题的金标根本没进前 %d ——这个库大概是空的（先灌语料再扫）'
                         % (len(miss), len(rows), a.k))

    literal = [r for r in rows if r.get('peer_sim') is not None and r['peer_sim'] > r['gold_sim']]
    tight = [r for r in rows if r.get('margin') is not None and r['margin'] < a.margin]
    print('扫了 %d 题：字面反超 %d 道、分数贴身（margin < %.2f）%d 道'
          % (len(rows), len(literal), a.margin, len(tight)))
    for tag, group in (('字面反超', literal), ('分数贴身', tight)):
        if not group:
            continue
        print('')
        print('[%s]' % tag)
        for r in sorted(group, key=lambda x: (x['peer_sim'] or 0) - (x['gold_sim'] or 0), reverse=True):
            print('  %-5s gold_sim %.4f  peer_sim %.4f  margin %s  first=%s  %s'
                  % (r['id'], r['gold_sim'], r['peer_sim'] if r['peer_sim'] is not None else -1,
                     r['margin'], '金标' if r['gold_first'] else r['top1'], r['q'][:26]))

    with open(a.out, 'w', encoding='utf-8') as f:
        json.dump({'k': a.k, 'n': len(rows), 'margin_thr': a.margin,
                   'literal': [r['id'] for r in literal],
                   'tight': [r['id'] for r in tight],
                   'rows': rows}, f, ensure_ascii=False, indent=1)
    print('')
    print('已写 %s' % a.out)


if __name__ == '__main__':
    main()