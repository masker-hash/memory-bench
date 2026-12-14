# -*- coding: utf-8 -*-
r"""漂移账：把「换一个空库重建再跑一遍」的逐题名次差摊开，量化那个 ±1 道。

为什么要有它（2026-12-14 晚）：
  对外报分要带「底噪」两个字，可这句话一直没有账。0.52 发布那次 @1 是 70，同一天在
  两个独立重建的空库上重跑出 71 / 71 / 72——到底整卷在飘，还是只有几道题坐在临界点上？
  这两个结论的处置完全不同：前者说明这套分只能看大数，后者说明把临界题标出来，
  其余题目可以当硬指标用。

和 `稳定性.py` 的分工（别混）：
  稳定性.py 是**同一个库**连问 N 遍（只问不写），量的是轮内抖；
  本脚本是**不同库**各跑一遍的成绩单互比，量的是重灌库的漂——两者不是一件事。

用法：
  python tools\漂移.py --runs "bench\results\v52_114.json,bench\results\v52_114_r2.json,bench\results\v52_114_r3.json"
  python tools\漂移.py --runs "a.json,b.json" --md
"""
import argparse
import json
import os


def load_run(path):
    with open(path, encoding='utf-8') as f:
        d = json.load(f)
    rows = (d.get('detail') or {}).get('http') or []
    ranks, qs = {}, {}
    for r in rows:
        if r.get('band') == 'absent':
            continue
        ranks[r['id']] = int(r.get('rank') or 99)
        qs[r['id']] = r.get('q', '')
    if not ranks:
        raise SystemExit('%s 里没有逐题名次（detail.http 是空的）' % path)
    n = len(ranks)
    hit = lambda k: sum(1 for v in ranks.values() if v <= k)
    mrr = sum(1.0 / v if v <= 5 else 0.0 for v in ranks.values()) / n
    return {'path': path, 'ranks': ranks, 'q': qs, 'n': n,
            'at1': hit(1), 'at3': hit(3), 'at5': hit(5), 'mrr': round(mrr, 3)}


def main():
    ap = argparse.ArgumentParser(description='漂移账：多份成绩单互比，看哪几道题的名次会挪')
    ap.add_argument('--runs', required=True, help='逗号分隔的成绩单路径（≥2 份，最好是独立重建的库）')
    ap.add_argument('--md', action='store_true', help='输出 markdown 表，方便贴进文档')
    ap.add_argument('--out', default='', help='把逐遍汇总写成 claims 能吃的 runs 文件（kind=det 用）')
    a = ap.parse_args()

    paths = [p.strip() for p in a.runs.split(',') if p.strip()]
    if len(paths) < 2:
        raise SystemExit('至少要两份成绩单：一份比不出漂不漂')
    runs = [load_run(p) for p in paths]
    ids = set(runs[0]['ranks'])
    for r in runs[1:]:
        if set(r['ranks']) != ids:
            raise SystemExit('题号对不上：%s 与 %s 的题集不同，不能比'
                             % (os.path.basename(runs[0]['path']), os.path.basename(r['path'])))

    print('比了 %d 份：%s' % (len(runs), ' / '.join(os.path.basename(p) for p in paths)))
    for r in runs:
        print('  %-22s @1 %d  @3 %d  @5 %d  MRR %.3f'
              % (os.path.basename(r['path']), r['at1'], r['at3'], r['at5'], r['mrr']))

    at1s = [r['at1'] for r in runs]
    print('')
    print('@1：%s（区间宽 %d 道）' % (' / '.join(str(x) for x in at1s), max(at1s) - min(at1s)))

    moved, flip1, flip3, flip5 = [], [], [], []
    for qid in sorted(ids):
        rk = [r['ranks'][qid] for r in runs]
        if len(set(rk)) > 1:
            moved.append((qid, rk))
            if len({1 if x == 1 else 0 for x in rk}) > 1:
                flip1.append(qid)
            if len({1 if x <= 3 else 0 for x in rk}) > 1:
                flip3.append(qid)
            if len({1 if x <= 5 else 0 for x in rk}) > 1:
                flip5.append(qid)

    print('名次挪过的 %d 道（@1 翻转 %d、@3 翻转 %d、@5 翻转 %d）'
          % (len(moved), len(flip1), len(flip3), len(flip5)))
    if a.md:
        print('')
        print('| 题 | 各份名次 | 问句 |')
        print('|---|---|---|')
        for qid, rk in moved:
            print('| %s | %s | %s |' % (qid, ' / '.join(str(x) for x in rk),
                                        runs[0]['q'].get(qid, '')[:30]))
    else:
        for qid, rk in moved:
            print('  %-6s %s   %s' % (qid, ' '.join(str(x) for x in rk),
                                      runs[0]['q'].get(qid, '')[:34]))
    if not moved:
        print('  一道都没挪：这几份的差别只来自汇总，不来自任何单题。')

    if a.out:
        # 给 claims 的 kind=det 用：它只看 runs[] 里的 hit@1/hit@3/hit@5/mrr@5 是否逐遍相同。
        # 逐题有没有挪动 det 管不着，所以另把 moved 落进去当人看的证据。
        payload = {
            'runs': [{'file': os.path.basename(r['path']), 'hit@1': r['at1'], 'hit@3': r['at3'],
                      'hit@5': r['at5'], 'mrr@5': r['mrr']} for r in runs],
            'at1_range': max(at1s) - min(at1s),
            'moved': {qid: rk for qid, rk in moved},
        }
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        print('已写 %s' % a.out)


if __name__ == '__main__':
    main()