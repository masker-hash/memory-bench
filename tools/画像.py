# -*- coding: utf-8 -*-
r"""名次画像：金标到底「没召回」还是「排不上去」。

为什么需要（2026-12-14）：34 道失手一直按「金标缺项 / 旧条抢新条」这类语义标签归类，
但标签不回答一个更基本的问题——**金标压根没进来，还是进来了排不到第一？**
这两件事的修法完全相反：前者要补别名/改问法，后者只能动排序。

做法：每道题只问一次、k=20（只问不写，不碰库），然后给每个失手题归一个几何位置：
  A 召回失败：k=20 里也没有金标
  B 金标更像：金标的向量相似度居然比第一名高，却被加分通道挤下去
  C 差一口气：分数差 ≤0.02
  D 明显落后：0.02~0.06
  E 大幅落后：>0.06
再顺手算「只按向量相似度排会得几分」，用来判断字面/加成通道是净赚还是净亏。

加 --coverage 还会算「问句的二字片段有多少比例出现在候选条里」：
金标覆盖率明显低于干扰条，说明**问句用的词压根不在金标正文里**（纯指代/别称），
那不是干扰项设计得坏，是检索缺「同义指代」能力。

用法：
  python tools\画像.py --base http://127.0.0.1:7822
  python tools\画像.py --base ... --out F:\Temp\chan.json
  python tools\画像.py --base ... --coverage      # 多两列字面覆盖率
"""
import argparse
import io
import json
import os
import re
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
QFILE = os.path.join(ROOT, 'bench', 'v2', 'questions.jsonl')


def load_q(path=QFILE):
    return [json.loads(x) for x in io.open(path, encoding='utf-8') if x.strip()]


def load_corpus(path=None):
    path = path or os.path.join(ROOT, 'bench', 'v2', 'corpus.jsonl')
    return {o['id']: o for o in (json.loads(x) for x in io.open(path, encoding='utf-8') if x.strip())}


def bigrams(s):
    s = re.sub(r'[^\u4e00-\u9fffA-Za-z0-9]', '', s)
    return {s[i:i + 2] for i in range(len(s) - 1)} or {s}


def cover(q, cid, corp):
    """问句的二字片段有多少比例在候选条的标题+正文里出现过。"""
    c = corp.get(cid)
    if not c:
        return 0.0
    qb = bigrams(q)
    return len(qb & bigrams(c['title'] + c['content'])) / max(1, len(qb))


def search(base, q, k=20, token='', timeout=20):
    url = base.rstrip('/') + '/v1/search?q=' + urllib.parse.quote(q) + '&k=%d&scope=bench' % k
    req = urllib.request.Request(url, headers={'Accept': 'application/json'})
    if token:
        req.add_header('Authorization', 'Bearer %s' % token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8', 'replace')) or {}


def seq_of(res):
    out = []
    for n, it in enumerate(res.get('results') or [], 1):
        if not isinstance(it, dict):
            continue
        cid = next((t[len('bench-'):] for t in (it.get('tags') or [])
                    if isinstance(t, str) and t.startswith('bench-')), '?')
        out.append({'n': n, 'cid': cid, 'score': it.get('score') or 0, 'sim': it.get('sim') or 0,
                    'title': it.get('title'),
                    'trace': {k: v for k, v in (it.get('trace') or {}).items() if v}})
    return out


def rank_by(seq, gold, key):
    order = sorted(seq, key=lambda x: -(x[key] or 0))
    for n, it in enumerate(order, 1):
        if it['cid'] in gold:
            return n
    return 0


def bucket(rank):
    if rank == 1:
        return '第1'
    if rank in (2, 3):
        return '2-3'
    if rank in (4, 5):
        return '4-5'
    if rank and rank <= 10:
        return '6-10'
    if rank:
        return '10外'
    return '没有'


def kind_of(r):
    g, t1 = r['g'], r['top1']
    if not g:
        return 'A 召回失败（k=20 里也没有金标）'
    d = (t1['score'] or 0) - (g['score'] or 0)
    if g['sim'] >= t1['sim'] - 1e-9:
        return 'B 金标更像却被加分挤掉'
    if d <= 0.02:
        return 'C 差一口气（≤0.02）'
    if d <= 0.06:
        return 'D 明显落后（0.02~0.06）'
    return 'E 大幅落后（>0.06）'


def main():
    ap = argparse.ArgumentParser(description='名次画像：分清「没召回」和「排不上」')
    ap.add_argument('--base', default='http://127.0.0.1:7822')
    ap.add_argument('--k', type=int, default=20)
    ap.add_argument('--token', default='')
    ap.add_argument('--out', default='')
    ap.add_argument('--coverage', action='store_true', help='多算两列：问句对金标/对第一名的字面覆盖率')
    a = ap.parse_args()

    qs = load_q()
    rows = []
    for o in qs:
        res = search(a.base, o['q'], a.k, a.token)
        seq = seq_of(res)
        g = next((x for x in seq if x['cid'] in set(o['gold'])), None)
        rows.append({'id': o['id'], 'band': o['band'], 'q': o['q'], 'gold': o['gold'],
                     'seq': seq, 'g': g, 'top1': seq[0] if seq else None,
                     'expanded': res.get('expanded') or []})
    if a.out:
        with io.open(a.out, 'w', encoding='utf-8') as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)

    print('题库 %d 题，k=%d' % (len(rows), a.k))
    print('按服务端最终分数：@1 %d  @3 %d  @5 %d' % (
        sum(1 for r in rows if r['g'] and r['g']['n'] == 1),
        sum(1 for r in rows if r['g'] and r['g']['n'] <= 3),
        sum(1 for r in rows if r['g'] and r['g']['n'] <= 5)))
    print('只按向量相似度：  @1 %d  @3 %d  @5 %d   ← 加成通道是净赚还是净亏，看这行' % (
        sum(1 for r in rows if rank_by(r['seq'], r['gold'], 'sim') == 1),
        sum(1 for r in rows if 0 < rank_by(r['seq'], r['gold'], 'sim') <= 3),
        sum(1 for r in rows if 0 < rank_by(r['seq'], r['gold'], 'sim') <= 5)))

    bk = {}
    for r in rows:
        bk[bucket(r['g']['n'] if r['g'] else 0)] = bk.get(bucket(r['g']['n'] if r['g'] else 0), 0) + 1
    print('\n金标名次分布：' + ' | '.join('%s %d' % (k, bk[k]) for k in ['第1', '2-3', '4-5', '6-10', '10外', '没有'] if k in bk))

    miss = [r for r in rows if not (r['g'] and r['g']['n'] == 1)]
    kinds = {}
    for r in miss:
        kinds.setdefault(kind_of(r), []).append(r)
    print('\n%d 道失手的几何位置：' % len(miss))
    for k in sorted(kinds):
        print('  %-26s %2d 道  %s' % (k, len(kinds[k]), ' '.join(x['id'] for x in kinds[k])))

    if a.coverage:
        corp = load_corpus()
        lead_t1 = lead_g = tie = 0
        print('\n字面覆盖率（问句二字片段落在候选条里的比例）：')
        for r in miss:
            g, t1 = r['g'], r['top1']
            cg = cover(r['q'], g['cid'], corp) if g else 0.0
            ct = cover(r['q'], t1['cid'], corp)
            if ct > cg + 0.05:
                lead_t1 += 1
                tag = '干扰条字面更像'
            elif cg > ct + 0.05:
                lead_g += 1
                tag = '金标字面更像'
            else:
                tie += 1
                tag = '差不多'
            print('  %-5s %-10s 金标 %.2f / 第一条 %.2f  %s' % (r['id'], r['band'], cg, ct, tag))
        print('  汇总：干扰条更字面 %d｜金标更字面 %d｜差不多 %d' % (lead_t1, lead_g, tie))
        print('  读法：金标覆盖率接近 0 而干扰条明显更高 → 问句用了金标里没有的说法（指代/别称），')
        print('        那是检索缺同义能力，不是干扰项设计得坏。')

    b = kinds.get('B 金标更像却被加分挤掉') or []
    if b:
        print('\nB 类逐条（向量更像却输，说明加分通道把谁抬起来了）：')
        for r in b:
            g, t1 = r['g'], r['top1']
            print('  %s [%s] %s' % (r['id'], r['band'], r['q']))
            print('     第一条 %s sim=%.3f 通道%s' % (t1['cid'], t1['sim'], t1['trace']))
            print('     金标   %s sim=%.3f 通道%s' % (g['cid'], g['sim'], g['trace']))

    print('\n怎么读：多数落在 C/D/E 说明问句和语料的说法没接上（补别名、改问法）；'
          '落在 B 说明排序加成在把对的压下去；落在 A 才是真召回缺口。')


if __name__ == '__main__':
    main()