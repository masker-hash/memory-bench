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
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from 统计 import discriminate  # noqa: E402  同目录的统计.py，自测里已与 Rust 对数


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
    ap.add_argument('--runs', default='', help='逗号分隔的成绩单路径（≥2 份，最好是独立重建的库）')
    ap.add_argument('--md', action='store_true', help='输出 markdown 表，方便贴进文档')
    ap.add_argument('--out', default='', help='把逐遍汇总写成 claims 能吃的 runs 文件（kind=det 用）')
    ap.add_argument('--selftest', action='store_true', help='离线自测：造三份假成绩单，验「挪动」与「题集不一致」两条')
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    if not a.runs:
        raise SystemExit('要 --runs（或用 --selftest 自测）')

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

    # 差几道才算真差：这条以前靠嘴说「1–2 道是噪声」，现在当场算。
    # 成对检验只数翻过来的那几道（同一批题之间不独立，比两个比例会高估显著性）。
    first, last = runs[0], runs[-1]
    gained = sum(1 for q in ids if first['ranks'][q] != 1 and last['ranks'][q] == 1)
    lost = sum(1 for q in ids if first['ranks'][q] == 1 and last['ranks'][q] != 1)
    can, why = discriminate(gained, lost)
    print('@1 成对看（%s → %s）：后一份多中 %d 道、少中 %d 道'
          % (os.path.basename(first['path']), os.path.basename(last['path']), gained, lost))
    print('  → %s' % why)
    if can:
        print('  注意：这条说的是「整卷真动了」，不等于「变强了」——同一批题改过金标也会翻（见台账 C-021）。')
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


def _fake_run(path, ranks):
    """造一份最小可比的成绩单：只有 detail.http 的 id / rank / q。"""
    rows = [{'id': i, 'rank': r, 'q': '假题 %s' % i} for i, r in ranks.items()]
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({'detail': {'http': rows}}, f, ensure_ascii=False)


def selftest():
    """自测为什么值得写：这个脚本产出的「挪几道」是要往台账里填的数，
    它自己算错没有第二个人能发现。造三份假成绩单，只要有一处对不上就红。"""
    import subprocess
    import sys
    import tempfile

    ok = True
    tmp = tempfile.mkdtemp(prefix='drift-')
    a = os.path.join(tmp, 'a.json')
    b = os.path.join(tmp, 'b.json')
    c = os.path.join(tmp, 'c.json')
    _fake_run(a, {'Q1': 1, 'Q2': 2, 'Q3': 1})
    _fake_run(b, {'Q1': 1, 'Q2': 2, 'Q3': 1})
    _fake_run(c, {'Q1': 1, 'Q2': 1, 'Q3': 1})   # 只有 Q2 从第 2 到第 1

    out = subprocess.run([sys.executable, os.path.abspath(__file__), '--runs', '%s,%s,%s' % (a, b, c)],
                         capture_output=True)
    txt = out.stdout.decode('utf-8', 'replace')
    if out.returncode != 0 or '挪过的 1 道' not in txt or 'Q2' not in txt:
        print('  [错] 三份里只有 Q2 该动：%s' % (txt.strip() or out.stderr.decode('utf-8', 'replace')))
        ok = False
    if '@1：2 / 2 / 3' not in txt:
        print('  [错] @1 该是 2 / 2 / 3：%s' % txt.strip())
        ok = False
    # 只有 1 道翻：得当场说「不可区分」，不能让人自己拿 1 道去当提升
    if '不可区分' not in txt or '多中 1 道、少中 0 道' not in txt:
        print('  [错] 1 道翻转必须判「不可区分」：%s' % txt.strip())
        ok = False

    # 6 道同向翻才该判「可区分」（p=0.031）
    e = os.path.join(tmp, 'e.json')
    f = os.path.join(tmp, 'f.json')
    _fake_run(e, {('Q%d' % i): 5 for i in range(1, 7)} | {'Q7': 1})
    _fake_run(f, {('Q%d' % i): (1 if i <= 6 else 5) for i in range(1, 7)} | {'Q7': 1})
    oute = subprocess.run([sys.executable, os.path.abspath(__file__), '--runs', '%s,%s' % (e, f)],
                          capture_output=True)
    txte = oute.stdout.decode('utf-8', 'replace')
    if '可区分' not in txte or '不可区分' in txte:
        print('  [错] 6 道同向翻该判「可区分」：%s' % txte.strip())
        ok = False

    d = os.path.join(tmp, 'd.json')
    _fake_run(d, {'Q1': 1, 'Q2': 1})             # 题集不同，必须拒比
    out2 = subprocess.run([sys.executable, os.path.abspath(__file__), '--runs', '%s,%s' % (a, d)],
                          capture_output=True)
    msg2 = (out2.stdout + out2.stderr).decode('utf-8', 'replace')
    if out2.returncode == 0 or '题号对不上' not in msg2:
        print('  [错] 题集不一样时必须拒比，却通过了')
        ok = False

    out3 = subprocess.run([sys.executable, os.path.abspath(__file__), '--runs', a], capture_output=True)
    if out3.returncode == 0:
        print('  [错] 只给一份也通过了')
        ok = False

    print('  自测%s（临时目录 %s）' % ('通过' if ok else '不通过', tmp))
    return 0 if ok else 1


if __name__ == '__main__':
    import sys
    sys.exit(main() or 0)