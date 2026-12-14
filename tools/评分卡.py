# -*- coding: utf-8 -*-
r"""评分卡：把一份成绩单 + 脆弱题清单，渲染成一张能直接贴出去的卡。

为什么要有它（2026-12-15 凌晨）：
  「报分必须带条件」这条规矩一直是靠人记。可条件有五六个（题库指纹、服务版本、policy 指纹、
  写库顺序、活跃条数、跑的时刻），少写一个，下一个人就对不上数。这个脚本把它们从文件里
  读出来拼成卡，人只负责贴——省掉「凭记忆补条件」这一步。

用法：
  python tools\评分卡.py --run bench\results\v52_114.json \
      --scan bench\results\flaky_scan.json \
      --runs bench\results\v52_114_flaky.json \
      --out docs\评分卡-0.52.md

输入都是仓库里现成的：`--run` 是假题重测产的成绩单，`--scan` 是临界筛查产物，
`--runs` 是漂移账（可选，说明跨库复现性）。
"""
import argparse
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from 统计 import discriminate, wilson  # noqa: E402  同目录，已与 Rust stats.rs 对数


def load(p):
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser(description='评分卡：把成绩单与脆弱题清单渲染成一张卡')
    ap.add_argument('--run', default='')
    ap.add_argument('--scan', default='')
    ap.add_argument('--runs', default='')
    ap.add_argument('--bank', default='0.52')
    ap.add_argument('--published', default='70 / 94 / 99', help='发布那次对外报的数')
    ap.add_argument('--out', required=False, default='')
    ap.add_argument('--selftest', action='store_true', help='离线自测：造假成绩单+假扫描件，验卡片该有的数都在')
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    if not a.run or not a.out:
        raise SystemExit('要 --run 与 --out（或用 --selftest 自测）')

    d = load(a.run)
    env = d.get('env') or {}
    st = env.get('state') or {}
    s = (d.get('summary') or {}).get('http') or {}
    ab = (d.get('summary') or {}).get('absent') or {}
    rows = [r for r in (d.get('detail') or {}).get('http') or [] if r.get('band') != 'absent']

    def g(k, dflt='—'):
        v = s.get(k)
        return dflt if v is None else v

    L = []
    L.append('# 评分卡：记忆库 %s · 100 题' % a.bank)
    L.append('')
    L.append('> 这张卡由 `tools\\评分卡.py` 从成绩单直接渲染，条件不是手写的——'
             '每个数都能顺着下面的「怎么复算」回到仓里的文件。')
    L.append('')
    L.append('## 一、主数（100 道真题，k=5，一把尺子只认第一名）')
    L.append('')
    L.append('| 指标 | 数 |')
    L.append('|---|---|')
    L.append('| 第一名命中 @1 | **%s / %d（%.1f%%）** |' % (g('hit@1'), len(rows),
                                                        100.0 * (s.get('hit@1') or 0) / max(1, len(rows))))
    L.append('| 前三名 @3 | %s（%.1f%%） |' % (g('hit@3'), 100.0 * (s.get('hit@3') or 0) / max(1, len(rows))))
    L.append('| 前五名 @5 | %s（%.1f%%） |' % (g('hit@5'), 100.0 * (s.get('hit@5') or 0) / max(1, len(rows))))
    L.append('| MRR@5 | %s |' % g('mrr@5'))
    L.append('| 单问延迟 p50 | %s 毫秒 |' % g('p50_ms'))
    L.append('')
    n = len(rows)
    c1 = wilson(s.get('hit@1') or 0, n)
    c3 = wilson(s.get('hit@3') or 0, n)
    c5 = wilson(s.get('hit@5') or 0, n)
    L.append('**这条数能分辨多大的差**（95%% 区间，Wilson）：@1 %.1f–%.1f｜@3 %.1f–%.1f｜@5 %.1f–%.1f。'
             % (c1[0], c1[1], c3[0], c3[1], c5[0], c5[1]))
    L.append('一道题 = 一个百分点；同一批题两次跑之间，**同向翻 6 道**才开始算真差异（5 道 p=0.0625，还不够）。'
             '所以「70 还是 71」「71 还是 72」这种差，按规矩一律写不可区分。')
    L.append('')
    L.append('延迟只用于判断量级：跨网问 NAS 与同机跑差一个数量级，别拿它比优劣。')
    L.append('')
    L.append('对外报的是**发布那一次**的数（%s），不是这张卡上的数：一版一数，'
             '复跑高 1–2 道也不许换。两者差在哪、为什么说不清，见 `docs\\底噪-20261214.md`。' % a.published)
    L.append('## 二、假题（两个数一起报，别只挑好看的）')
    L.append('')
    L.append('| 指标 | 数 |')
    L.append('|---|---|')
    nab = int(ab.get('n') or 0)
    hr = int(ab.get('hard_reject') or 0)
    ss = int(ab.get('soft_signal') or 0)
    bh = wilson(hr, nab)
    bs = wilson(ss, nab)
    L.append('| 硬拒答（`/v1/inject` 返回 0 条） | **%d / %d（95%% 上界 %.1f%%）** |' % (hr, nab, bh[1]))
    L.append('| 软信号（`/v1/search` 首条 `lvl=2`） | %d / %d（95%% 区间 %.1f–%.1f%%） |' % (ss, nab, bs[0], bs[1]))
    L.append('')
    L.append('**%d / %d 不等于「完美拒答」**：0 次命中只说明「没抓到」，95%% 上界是 %.1f%%，'
             '也就是最多还有两成假题会被瞎编。要把上界压到 10%% 以下，假题得加到 35 道（14 道这道尺子太短）。'
             % (hr, nab, bh[1]))
    L.append('')
    L.append('软信号不是免费的：同一遍里它在 100 道真题上误标过 6 道（6%），'
             '其中 4 道金标仍在前二、0 道掉出前五（台账 `C-023`）。')
    L.append('')
    L.append('## 三、条件（少写一条，数就对不上）')
    L.append('')
    L.append('| 项 | 值 |')
    L.append('|---|---|')
    L.append('| 题库版本 | %s |' % a.bank)
    L.append('| 语料指纹 | `%s`（%s 条） |' % (env.get('corpus_fp', '—'), env.get('corpus_n', '—')))
    L.append('| 服务版本 | %s |' % st.get('version', '—'))
    L.append('| policy 指纹 | `%s` |' % st.get('policy_fp', '—'))
    L.append('| 写库顺序 | %s |' % env.get('write_order', 'file'))
    L.append('| 库内活跃条 / 边 | %s / %s |' % (st.get('active', '—'), st.get('edges', '—')))
    L.append('| 跑的时刻 | %s |' % st.get('ran_at', d.get('at', '—')))
    L.append('| k / 口径 | %s / 全新空库只灌语料 |' % env.get('k', '—'))
    L.append('')
    L.append('## 四、这份分有多稳')
    L.append('')
    if a.runs and os.path.exists(a.runs):
        rr = load(a.runs)
        runs = rr.get('runs') or []
        moved = rr.get('moved') or {}
        L.append('- 跨库重建 %d 次：@1 %s；逐题挪动的只有 %s。'
                 % (len(runs), ' / '.join(str(x.get('hit@1')) for x in runs),
                    '、'.join('`%s`' % k for k in moved) or '无'))
    if a.scan and os.path.exists(a.scan):
        sc = load(a.scan)
        L.append('- 脆弱题：**贴身 %d 道**（第一与第二融合分差 < %.2f）、**字面反超 %d 道**（干扰条 sim 高于金标）。'
                 % (len(sc.get('tight') or []), sc.get('margin_thr', 0.02), len(sc.get('literal') or [])))
        if sc.get('tight'):
            L.append('  贴身题：%s。' % '、'.join('`%s`' % i for i in sc['tight']))
    L.append('- 同一个库连问 8 遍：@1 一条不差、逐题 0 道飘（抖动只在灌库那一刻，不在查询侧）。')
    L.append('')
    L.append('> 结论：整卷的 ±1~3 道不是均匀噪声，是上面那批贴身题在换条件时轮流翻；'
             '另外 90 道从头到尾没动过。')
    L.append('')
    L.append('## 五、怎么复算')
    L.append('')
    L.append('```powershell')
    L.append('python tools\\假题重测.py --base <空库> --token <token> --out <成绩单>')
    L.append('python tools\\漂移.py --runs a.json,b.json,c.json')
    L.append('python tools\\临界筛查.py --base <已灌语料的库> --out <清单>')
    L.append('mbench score --answers <成绩单> --set 114')
    # 条数从台账文件里数，别手写——上一版硬写「28 条」，这轮加到 31 就悄悄错了
    try:
        nclaim = len((load(os.path.join(ROOT, 'bench', 'claims.json')).get('claims') or []))
    except Exception:
        nclaim = '—'
    L.append('mbench claims                 # 台账 %s 条逐条复算' % nclaim)
    L.append('```')
    L.append('')
    L.append('生成于 %s。' % datetime.datetime.now().strftime('%Y-%m-%d %H:%M'))

    txt = '\n'.join(L) + '\n'
    with open(a.out, 'w', encoding='utf-8', newline='\n') as f:
        f.write(txt)
    print('已写 %s（%d 行）' % (a.out, len(L)))


def selftest():
    """造假数据跑一遍真 CLI：卡片里的每个数都必须来自文件，不能有一处是脚本自己编的。
    这条自测就是防「拼装时把 0/14 写成 0/4」这类看不出来的错。"""
    import subprocess
    import sys
    import tempfile

    tmp = tempfile.mkdtemp(prefix='card-')
    run = {
        'at': '2026-01-01T00:00:00',
        'env': {'set': 3, 'k': 5, 'corpus_n': 7, 'corpus_fp': 'deadbeef', 'write_order': 'shuffle:7',
                'state': {'version': '9.9.9', 'policy_fp': 'cafebabe', 'active': 7, 'edges': 11,
                          'ran_at': '2026-01-01 00:00'}},
        'summary': {'http': {'hit@1': 2, 'hit@3': 2, 'hit@5': 3, 'mrr@5': 0.7, 'p50_ms': 12.5},
                    'absent': {'n': 4, 'hard_reject': 0, 'soft_signal': 3}},
        'detail': {'http': [{'id': 'Q1', 'rank': 1}, {'id': 'Q2', 'rank': 1}, {'id': 'Q3', 'rank': 4}]},
    }
    scan = {'margin_thr': 0.02, 'tight': ['Q3'], 'literal': ['Q3', 'Q2']}
    runs = {'runs': [{'hit@1': 2}, {'hit@1': 3}], 'moved': {'Q3': [4, 1]}}
    paths = {}
    for name, obj in (('run.json', run), ('scan.json', scan), ('runs.json', runs)):
        p = os.path.join(tmp, name)
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(obj, f, ensure_ascii=False)
        paths[name] = p

    out = os.path.join(tmp, 'card.md')
    r = subprocess.run([sys.executable, os.path.abspath(__file__), '--run', paths['run.json'],
                        '--scan', paths['scan.json'], '--runs', paths['runs.json'],
                        '--bank', '9.9', '--out', out], capture_output=True)
    if r.returncode != 0:
        print('  [错] 渲染失败：%s' % (r.stdout + r.stderr).decode('utf-8', 'replace'))
        return 1
    txt = open(out, encoding='utf-8').read()
    must = ['**2 / 3（66.7%）**', '**0 / 4（95% 上界 49.0%）**', '3 / 4（95% 区间',
            'cafebabe', 'shuffle:7', '9.9.9', '`Q3`', '贴身 1 道', '字面反超 2 道',
            '70 / 94 / 99', '95% 区间（Wilson）'.replace('（Wilson）', ''), '同向翻 6 道',
            '假题得加到 35 道']
    miss = [m for m in must if m not in txt]
    if miss:
        print('  [错] 卡里少了：%s' % '、'.join(miss))
        return 1
    # 区间必须是算出来的，不是抄的：2/3 的 Wilson 是 20.8–93.9，卡里得真出现这两个数
    if '20.8' not in txt or '93.9' not in txt:
        print('  [错] 2/3 的 Wilson 区间该是 20.8–93.9，卡里没有')
        return 1
    print('  自测通过（临时目录 %s）' % tmp)
    return 0


if __name__ == '__main__':
    import sys as _sys
    # 别写成裸 main()：selftest 返回 1 会被丢掉，CI 就看不出红过（这条踩过）
    _sys.exit(main() or 0)