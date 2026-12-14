# -*- coding: utf-8 -*-
r"""分档误差：把「13 档各多少分」摊开，并在样本太小的档上直接写「不单独报」。

为什么要有它（2026-12-15）：
  页面与横评里一直挂着十三档的百分比，读者会拿「count 0%」跟「时间 79%」比。
  可 count 档只有 3 道题——0/3 的 95% 区间是 **0–56%**，它跟 79% 根本不构成对比。
  这个脚本把每档的题数与 Wilson 区间一起打出来，并给出「并成四组」的报法：
  四组的题数都够，百分比才站得住。

用法：
  python tools\分档.py --run bench\results\v52_114.json
  python tools\分档.py --run bench\results\v52_114.json --minsample 8
"""
import argparse
import json
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from 统计 import fisher, wilson  # noqa: E402

# 并组口径：十三档 → 四组（外加偏好单列）。改档名必须同步这里，未归组的档会当场报错，
# 免得新加一档悄悄从表里漏掉。
GROUPS = [
    ('定位类（别名/事实/硬题/长文）', ['alias', 'fact', 'hard', 'longdoc']),
    ('冲突/更新类（冲突/过期/被更新/实体范围）', ['conflict', 'expire', 'superseded', 'scope']),
    ('多跳/计数类', ['multi', 'count']),
    ('时间/事件类', ['time', 'event']),
    ('偏好类', ['pref']),
]


def load(p):
    with open(p, encoding='utf-8') as f:
        d = json.load(f)
    rows = [r for r in (d.get('detail') or {}).get('http') or [] if r.get('band') != 'absent']
    if not rows:
        raise SystemExit('%s 里没有逐题结果（detail.http 是空的）' % p)
    return rows


def main():
    ap = argparse.ArgumentParser(description='分档误差：每档题数 + @1 + Wilson 区间，样本不够的写明不单独报')
    ap.add_argument('--run', default='', help='成绩单（要带 detail.http 的 band 字段）')
    ap.add_argument('--minsample', type=int, default=10, help='少于这么多道就不单独报（默认 10）')
    ap.add_argument('--md', action='store_true', help='输出 markdown 表')
    ap.add_argument('--selftest', action='store_true', help='离线自测：造一份假成绩单，验「小样本被标出」与「未归组的档」')
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    if not a.run:
        raise SystemExit('要 --run（或用 --selftest 自测）')

    rows = load(a.run)
    by = Counter(r['band'] for r in rows)
    hit = Counter(r['band'] for r in rows if r.get('rank') == 1)
    known = {b for _, bs in GROUPS for b in bs}
    unknown = sorted(set(by) - known)
    if unknown:
        raise SystemExit('有档没归组：%s —— 先在 GROUPS 里给它找位置，别让它从表里漏掉'
                         % '、'.join(unknown))

    if a.md:
        print('| 档 | 题数 | @1 | 95% 区间 | 能不能单独报 |')
        print('|---|---|---|---|---|')
    else:
        print('按档（%d 道，k=5，只认第一名）' % len(rows))
    for b, n in by.most_common():
        k = hit[b]
        lo, hi = wilson(k, n)
        ok = '可单独报' if n >= a.minsample else '**不单独报**（只有 %d 道）' % n
        if a.md:
            print('| %s | %d | %d/%d（%.1f%%） | %.1f–%.1f | %s |'
                  % (b, n, k, n, 100.0 * k / n, lo, hi, ok))
        else:
            print('  %-10s %2d 道  @1 %d/%d（%5.1f%%）  区间 %5.1f–%5.1f  %s'
                  % (b, n, k, n, 100.0 * k / n, lo, hi, ok))
    small = [b for b, n in by.items() if n < a.minsample]
    print('')
    print('十三档里有 %d 档题数不到 %d 道：%s' % (len(small), a.minsample, '、'.join(sorted(small)) or '无'))

    print('')
    print('并成四组再报（题数够、区间才站得住）')
    if a.md:
        print('')
        print('| 组 | 题数 | @1 | 95% 区间 |')
        print('|---|---|---|---|')
    tot = 0
    got = []
    for name, bands in GROUPS:
        n = sum(by[b] for b in bands)
        k = sum(hit[b] for b in bands)
        tot += n
        if not n:
            continue
        lo, hi = wilson(k, n)
        got.append((name, n, k, lo, hi))
        if a.md:
            print('| %s | %d | %d/%d（%.1f%%） | %.1f–%.1f |'
                  % (name, n, k, n, 100.0 * k / n, lo, hi))
        else:
            print('  %-34s %2d 道  @1 %d/%d（%5.1f%%）  区间 %5.1f–%5.1f%s'
                  % (name, n, k, n, 100.0 * k / n, lo, hi,
                     '' if n >= a.minsample else '  ← 还不够'))
    if tot != len(rows):
        raise SystemExit('并组后题数 %d ≠ 总数 %d：有档漏了或重了' % (tot, len(rows)))

    # 两组谁更强：用 Fisher 精确检验，不用「区间重叠不看」——
    # 区间重叠是保守到没用的判据（重叠也可能显著）；不重叠也不等于显著。
    # 而且比了 N 对就要提多重比较：门限该收到 0.05/N，否则两对「刚好 0.04」是运气。
    print('')
    pairs = []
    for i in range(len(got)):
        for j in range(i + 1, len(got)):
            n1, n2 = got[i][1], got[j][1]
            k1, k2 = got[i][2], got[j][2]
            pairs.append((got[i][0].split('（')[0], got[j][0].split('（')[0],
                          k1, n1 - k1, k2, n2 - k2, fisher(k1, n1 - k1, k2, n2 - k2)))
    gate = 0.05 / len(pairs) if pairs else 0.05
    hits = [x for x in pairs if x[-1] < gate]
    soft = [x for x in pairs if 0.05 > x[-1] >= gate]
    for a1, a2, k1, b1, k2, b2, p in pairs:
        tag = '可区分' if p < gate else ('擦边（多重比较后不算）' if p < 0.05 else '分不开')
        print('  %-12s vs %-12s  %d/%d 对 %d/%d  Fisher p = %.3f  %s'
              % (a1, a2, k1, k1 + b1, k2, k2 + b2, p, tag))
    print('  比了 %d 对，门限按多重比较收到 %.4f（0.05/%d）；过线 %d 对，擦边 %d 对'
          % (len(pairs), gate, len(pairs), len(hits), len(soft)))
    print('')
    print('合计 %d 道（并组前后必须相等，脚本自己查）' % tot)


def _fake_run(path, pairs):
    rows = [{'id': 'Q%03d' % i, 'band': b, 'rank': r, 'q': '假题'} for i, (b, r) in enumerate(pairs)]
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({'detail': {'http': rows}}, f, ensure_ascii=False)


def selftest():
    """自测守两件事：小样本档必须被点名；新加一档没归组必须报错（否则它会从表里悄悄消失）。"""
    import subprocess
    import tempfile

    ok = True
    tmp = tempfile.mkdtemp(prefix='band-')
    p = os.path.join(tmp, 'run.json')
    pairs = ([('fact', 1)] * 5 + [('fact', 3)] * 5 +      # 10 道、5 中 → 够样本
             [('count', 3)] * 3 +                          # 3 道全失 → 必须标不单独报
             [('multi', 1)] * 8 + [('multi', 2)] * 3 +     # 11 道 8 中
             [('time', 1)] * 6 + [('time', 4)] * 2)        # 8 道 6 中
    _fake_run(p, pairs)

    r = subprocess.run([sys.executable, os.path.abspath(__file__), '--run', p, '--md'],
                       capture_output=True)
    txt = r.stdout.decode('utf-8', 'replace')
    if r.returncode != 0:
        print('  [错] 跑不起来：%s' % (txt + r.stderr.decode('utf-8', 'replace')))
        return 1
    if '| count | 3 | 0/3（0.0%） | 0.0–56.1 | **不单独报**' not in txt:
        print('  [错] count 3 道全失，必须标「不单独报」且区间 0–56.1：\n%s' % txt)
        ok = False
    if '| fact | 10 | 5/10（50.0%） | 23.7–76.3 | 可单独报' not in txt:
        print('  [错] fact 10 道该是 5/10 且可单独报：\n%s' % txt)
        ok = False
    # 并组：多跳/计数 = 11 + 3 = 14，命中 8
    if '| 多跳/计数类 | 14 | 8/14（57.1%）' not in txt:
        print('  [错] 多跳/计数组该是 14 道 8 中：\n%s' % txt)
        ok = False
    if '合计 32 道' not in txt:
        print('  [错] 总数该是 10+11+8+3 = 32：\n%s' % txt)
        ok = False

    # 未归组的档必须报错
    q = os.path.join(tmp, 'bad.json')
    _fake_run(q, [('超新档', 1)])
    r2 = subprocess.run([sys.executable, os.path.abspath(__file__), '--run', q], capture_output=True)
    msg = (r2.stdout + r2.stderr).decode('utf-8', 'replace')
    if r2.returncode == 0 or '没归组' not in msg:
        print('  [错] 未归组的档必须报错：%s' % msg)
        ok = False

    print('  自测%s（临时目录 %s）' % ('通过' if ok else '不通过', tmp))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main() or 0)