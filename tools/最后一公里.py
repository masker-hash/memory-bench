# -*- coding: utf-8 -*-
r"""最后一公里：金标差一口气的那些题，差多少、被谁挡、该谁修。

为什么要有这个（2026-12-15）：
  前面量完，「71 里 51 道是送分、真增益只有 20 道」，失分又全挤在「压不到第一」。
  但「压不到第一」不是一句结论——产品侧要开工，得知道**每道差多少分、挡在前面的是谁、
  是旧版本还是别人的同类**。这三样决定了修法完全不同：
    差 0.002 分且是同实体的旧版本 → 一个作废/时效信号就够；
    差 0.05 分且是别人的同类事实   → 得做归属过滤；
    挡路的是长文话题条目           → 得压长度，不是调相似度。

它干两件事：
  1) `--probe` 去库里把每道题的前五名连**分数**一起捞回来（/v1/search 的 score/sim/trace）；
  2) 读系统成绩单，挑出金标不在第一的题，按「差多少分」排序，标出挡路者的身份线索。

用法：
  python tools\最后一公里.py --probe --base http://<库> --token <t> --out bench\results\lastmile_scores.json
  python tools\最后一公里.py --scores bench\results\lastmile_scores.json --system bench\results\lm_base.json --top 12
  --selftest 造小表自测
"""
import argparse
import json
import os
import re
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

OTHER = ('爸妈', '公司', '弟弟', '爱人', '同事', '表妹', '邻居', '老人')
STALE = ('原来', '旧的', '以前', '退役', '中间还换', '原计划', '改到', '换成')
LONG = 200


def load_jsonl(path):
    out = []
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def post(url, body, token, timeout=20):
    req = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'),
                                 headers={'Content-Type': 'application/json'})
    if token:
        req.add_header('Authorization', 'Bearer %s' % token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8', 'replace')) or {}


def corpus_id(item):
    for t in (item.get('tags') or []):
        if isinstance(t, str) and t.startswith('bench-'):
            return t[len('bench-'):]
    return ''


def probe(base, token, k=5, only=None):
    """每道题问一次，记前 k 名的分数与通道；只记语料 id，不记 memory id。"""
    qs = load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'questions.jsonl'))
    out = {}
    for q in qs:
        if only and q['id'] not in only:
            continue
        r = post(base.rstrip('/') + '/v1/search', {'query': q['q'], 'k': k, 'scope': 'bench'}, token)
        rows = []
        for it in (r.get('results') or [])[:k]:
            rows.append({'cid': corpus_id(it), 'title': it.get('title'),
                         'score': round(float(it.get('score') or 0), 6),
                         'sim': round(float(it.get('sim') or 0), 6),
                         'trace': it.get('trace') or {}})
        out[q['id']] = {'q': q['q'], 'band': q['band'], 'gold': q['gold'], 'rows': rows}
    return out


def bigrams(s):
    s = re.sub(r'[^\u4e00-\u9fa5A-Za-z0-9]', '', s or '')
    return {s[i:i + 2] for i in range(len(s) - 1)}


def rival_kind(gold_doc, rival_doc):
    g = bigrams(gold_doc.get('content', ''))
    r = bigrams(rival_doc.get('content', ''))
    inter = g & r
    txt = (rival_doc.get('title', '') + rival_doc.get('content', ''))
    if any(w in txt for w in STALE) and len(inter) >= 2:
        return '旧版本'
    if any(w in txt for w in OTHER):
        return '别人的同类'
    if len(rival_doc.get('content', '')) >= LONG:
        return '长文/话题'
    return '别的'


def analyze(scores, sysm, corpus, top=12):
    rows = []
    for qid, d in scores.items():
        s = sysm.get(qid) or {}
        if int(s.get('rank') or 99) <= 1:
            continue
        rs = d.get('rows') or []
        if not rs:
            continue
        top1 = rs[0]
        if top1['cid'] in d['gold']:
            continue
        golds = [r for r in rs if r['cid'] in d['gold']]
        gold = golds[0] if golds else None
        gold_docs = [corpus[g] for g in d['gold'] if g in corpus]
        best, best_share = None, -1
        for gd in gold_docs:
            g, rv = bigrams(gd.get('content', '')), bigrams(corpus.get(top1['cid'], {}).get('content', ''))
            sh = len(g & rv) / max(1, min(len(g), len(rv))) if g and rv else 0
            if sh > best_share:
                best, best_share = (gd, corpus.get(top1['cid'], {})), sh
        kind = rival_kind(best[0], best[1]) if best else '别的'
        gap = round((gold['score'] - top1['score']) if gold else -9, 6)
        gap_sim = round((gold['sim'] - top1['sim']) if gold else -9, 6)
        rows.append({
            'id': qid, 'band': d['band'], 'q': d['q'],
            'rank': int(s.get('rank') or 99),
            'rival': top1['cid'], 'rival_title': top1['title'], 'rival_kind': kind,
            'rival_trace': top1['trace'],
            'gold': d['gold'][0] if d['gold'] else '',
            'gap': gap, 'gap_sim': gap_sim,
            'base_rank': (sysm.get(qid) or {}).get('rank'),
        })
    rows.sort(key=lambda x: -x['gap'])  # 差得最少（最接近翻盘）的排前面
    return rows[:top] if top else rows


def report(rows):
    out = []
    out.append('| 题 | 档 | 问句 | 金标名次 | 差多少分 | 挡路的是谁 | 是什么 | 挡路者的通道 |')
    out.append('|---|---|---|---|---|---|---|---|')
    for r in rows:
        tr = r['rival_trace']
        tr_s = '/'.join('%s#%s' % (k, v) for k, v in tr.items()) if isinstance(tr, dict) else '—'
        out.append('| %s | %s | %s | %d | %+.4f | %s「%s」 | %s | %s |'
                   % (r['id'], r['band'], r['q'], r['rank'], r['gap'],
                      r['rival'], r['rival_title'], r['rival_kind'], tr_s))
    out.append('')
    kind = {}
    for r in rows:
        kind[r['rival_kind']] = kind.get(r['rival_kind'], 0) + 1
    out.append('挡路者的类型：' + '、'.join('%s %d 道' % (k, v) for k, v in sorted(kind.items(), key=lambda x: -x[1])))
    near = sum(1 for r in rows if r['gap'] > -0.02)
    out.append('')
    out.append('其中 **%d 道差不到 0.02 分**——这类靠改口径/补作废标记就有机会翻，靠改问句不值。' % near)
    return '\n'.join(out)


def selftest():
    ok = 0
    g = {'id': 'm005', 'title': '路由器型号', 'content': '路由器换成了 BE6500，2026 年 10 月换的，穿墙比原来好一些。'}
    r1 = {'id': 'm029', 'title': '路由器中间那代', 'content': '路由器中间还换过一次，是一台 AX6000，用了半年，最后又换了。'}
    r2 = {'id': 'm114', 'title': '爸妈家的路由器', 'content': '爸妈家还是那台老路由器，一直没换，信号只够客厅用。'}
    assert rival_kind(g, r1) == '旧版本', rival_kind(g, r1)
    assert rival_kind(g, r2) == '别人的同类'
    ok += 2
    corpus = {'m005': g, 'm029': r1, 'm114': r2,
              'm032': {'id': 'm032', 'title': '备份策略', 'content': '重要文件存三份' * 40}}
    scores = {
        'S01': {'q': '我家现在的路由器是什么型号', 'band': 'scope', 'gold': ['m005'],
                'rows': [{'cid': 'm114', 'title': '爸妈家的路由器', 'score': 0.30, 'sim': 0.62, 'trace': {'vector': 1}},
                         {'cid': 'm005', 'title': '路由器型号', 'score': 0.29, 'sim': 0.60, 'trace': {'vector': 2}}]},
        'A01': {'q': '别的题', 'band': 'alias', 'gold': ['m005'],
                'rows': [{'cid': 'm005', 'title': '路由器型号', 'score': 0.3, 'sim': 0.6, 'trace': {}}]},
    }
    sysm = {'S01': {'rank': 2}, 'A01': {'rank': 1}}
    rows = analyze(scores, sysm, corpus, top=5)
    assert len(rows) == 1 and rows[0]['id'] == 'S01', rows
    assert abs(rows[0]['gap'] + 0.01) < 1e-9, rows[0]['gap']
    assert rows[0]['rival_kind'] == '别人的同类'
    ok += 3
    txt = report(rows)
    assert '挡路者的类型' in txt and '差不到 0.02' in txt
    ok += 1
    print('自测通过：%d 项' % ok)


def main():
    ap = argparse.ArgumentParser(description='最后一公里：差多少分、被谁挡、该谁修')
    ap.add_argument('--probe', action='store_true')
    ap.add_argument('--base', default='')
    ap.add_argument('--token', default='')
    ap.add_argument('--scores', default=os.path.join(ROOT, 'bench', 'results', 'lastmile_scores.json'))
    ap.add_argument('--system', default=os.path.join(ROOT, 'bench', 'results', 'lm_base.json'))
    ap.add_argument('--out', default='')
    ap.add_argument('--top', type=int, default=12)
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        selftest()
        return 0
    if a.probe:
        if not a.base or not a.out:
            raise SystemExit('--probe 要同时给 --base 和 --out。')
        scores = probe(a.base, a.token)
        tmp = a.out + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(scores, f, ensure_ascii=False, indent=1)
        os.replace(tmp, a.out)
        print('问了 %d 道题，已写 %s' % (len(scores), a.out))
        return 0

    with open(a.scores, encoding='utf-8') as f:
        scores = json.load(f)
    with open(a.system, encoding='utf-8') as f:
        sysm = {r['id']: r for r in (json.load(f).get('detail') or {}).get('http') or []}
    corpus = {d['id']: d for d in load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'corpus.jsonl'))}
    rows = analyze(scores, sysm, corpus, a.top)
    print(report(rows))
    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump({'rows': rows}, f, ensure_ascii=False, indent=1)
        print('\n已写 %s' % a.out)
    return 0


if __name__ == '__main__':
    sys.exit(main())