# -*- coding: utf-8 -*-
r"""假题重测：一次跑完「100 道真题 + 14 道假题」，把两个假题数都量出来。

为什么要有这个脚本（2026-12-14 的欠账）：
  0.52 只改了四条真题的金标，假题文件一字未动，于是对外那句「硬拒答 0/14」
  是 0.50 那轮的数，一直标着「本版未重测」。要重测得让真题和假题在同一份
  全新空库上一起问——`run_bench.py --absent-mode inject` 只在 `--set >= 104`
  时加载假题，而 `--set` 不认 114（题库现在 100 道，114 既不是题库容量也不是
  白名单里的档），所以单靠命令行跑不出来，才有了这个封装。

它跟正式跑分是同一把尺子：
  - 写语料、算名次都直接调 bench\run_bench.py 的 http_backend / summarize；
  - 假题两个数分开量：inject 档看 count==0（硬拒答），search 档看 lvl>=2（软信号）。
    规矩是「假题两个数都要报」，只报好看的那个不算。

用法：
  python tools\假题重测.py --base http://127.0.0.1:7813 --token <token> --out F:\Temp\a114.json

前提：base 必须是**全新空库**（写完 118 条语料后库里只有这 118 条）。
往生产库灌测试数据会被 run_bench 自己挡下来。
"""
import argparse
import datetime
import importlib.util
import json
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def main():
    ap = argparse.ArgumentParser(description='假题重测：100 真题 + 14 假题，硬拒答与软信号各量一次')
    ap.add_argument('--base', default='http://127.0.0.1:7813')
    ap.add_argument('--token', default='')
    ap.add_argument('--k', type=int, default=5)
    ap.add_argument('--out', required=True)
    ap.add_argument('--code', default='', help='代码来源：镜像 tag 或 commit')
    ap.add_argument('--corpus', default='', help='换一份语料（默认 bench/v2/corpus.jsonl）：规模压力测试用')
    ap.add_argument('--write-order', default='file',
                    help='灌库顺序：file（默认，按 corpus.jsonl）/ reverse / sorted / shuffle:<种子>。'
                         '用来量「同一批语料换个写下顺序，名次会不会变」')
    a = ap.parse_args()

    rb = _load('rb', os.path.join(ROOT, 'bench', 'run_bench.py'))
    corpus0 = rb.load_jsonl(a.corpus or os.path.join(ROOT, 'bench', 'v2', 'corpus.jsonl'))
    corpus = list(corpus0)
    questions = rb.load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'questions.jsonl'))
    absent = rb.load_jsonl(os.path.join(ROOT, 'bench', 'v2', 'questions_absent.jsonl'))

    wo = (a.write_order or 'file').strip()
    if wo == 'reverse':
        corpus = list(reversed(corpus))
    elif wo == 'sorted':
        corpus = sorted(corpus, key=lambda c: c['id'])
    elif wo.startswith('shuffle:'):
        import random
        seed = int(wo.split(':', 1)[1])
        corpus = list(corpus)
        random.Random(seed).shuffle(corpus)
    elif wo != 'file':
        raise SystemExit('--write-order 只认 file / reverse / sorted / shuffle:<种子>')

    print('题库 %d 真题 / %d 假题 / %d 语料，灌进 %s（顺序 %s）' % (
        len(questions), len(absent), len(corpus), a.base, wo))

    t0 = time.time()
    # 一遍写库 + 只问真题
    rows, lat, mapping = rb.http_backend(a.base, a.token, corpus, questions, a.k,
                                         quiet=False, absent=None, absent_mode='off')
    real = rb.summarize(rows, lat, 'off')

    # 假题 1：inject 档 —— 库自己说 count==0 才算硬拒答
    a_rows, a_lat, _ = rb.http_backend(a.base, a.token, corpus, [], a.k,
                                       quiet=True, absent=absent, absent_mode='inject',
                                       mapping=mapping)
    hard = [r for r in a_rows if r.get('mode') == 'inject']
    hard_rej = sum(1 for r in hard if (r.get('count') or 0) == 0)

    # 假题 2：search 档 —— 看库自己标的 lvl=2（软信号），与硬拒答不是一个口径
    s_rows, s_lat, _ = rb.http_backend(a.base, a.token, corpus, [], a.k,
                                       quiet=True, absent=absent, absent_mode='search',
                                       mapping=mapping)
    soft_rows = [r for r in s_rows if r.get('mode') == 'search']
    soft = sum(1 for r in soft_rows if int(r.get('lvl') or 0) >= 2)

    absent_pack = {'n': len(absent),
                   'hard_reject': hard_rej,
                   'soft_signal': soft,
                   'mode': 'inject(硬) + search(软)'}

    # 合成 114 行答案单：前 100 行真题，后 14 行假题（band=absent）。
    # 为什么非要合成一份：`mbench score/claims` 只有在 qset>=114 时才去对假题，
    # 而 `--set` 不认 114；这份文件就是「合成 114 行」那个做法的产物，判分器直接能吃。
    # 假题行两个字段分别来自两次问法：top 取 inject（拒答就是空表），lvl 取 search。
    hard_by_id = {r['id']: r for r in hard}
    soft_by_id = {r['id']: r for r in soft_rows}
    merged = list(rows)
    for q in absent:
        h = hard_by_id.get(q['id'], {})
        s = soft_by_id.get(q['id'], {})
        merged.append({'id': q['id'], 'band': 'absent', 'q': q['q'],
                       'top': list(h.get('top') or []),
                       'count': h.get('count'),
                       'lvl': 2 if int(s.get('lvl') or 0) >= 2 else 0,
                       'mode': 'inject+search'})

    st = {}
    try:
        # 必须把 token 传进去：`/v1/policy` 要鉴权，不带 token 会 401，
        # 成绩单就丢掉了 policy 指纹——2026-12-14 晚正是因为这个，才说不清
        # 「发布那次 70 与今天 71/71/71」到底差在条件还是差在噪声。
        st = _load('libzt', os.path.join(HERE, '库状态.py')).lib_state(a.base, a.token)
    except Exception as e:  # 库状态拿不到不该让整轮白跑
        st = {'error': str(e)}
    st['ran_at'] = datetime.datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S%z')
    if a.code:
        st['code'] = a.code

    out = {'at': time.strftime('%Y-%m-%dT%H:%M:%S'),
           'env': {'set': len(questions) + len(absent), 'k': a.k, 'corpus_n': len(corpus),
                   'corpus_fp': rb.corpus_fp(corpus0), 'write_scope': 'bench',
                   'write_order': wo, 'fresh_lib': True, 'state': st},
           'corpus': len(corpus), 'questions': len(questions),
           'summary': {'http': real, 'absent': absent_pack},
           'absent_mode': 'inject',
           'detail': {'http': merged, 'absent_hard': hard, 'absent_soft': soft_rows}}
    tmp = a.out + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    os.replace(tmp, a.out)

    print('')
    print('真题 @1 %d (%d/%d) / @3 %d / @5 %d  MRR %.3f  p50 %.2fms' % (
        real['hit@1'], real['hit@1'], real['n'], real['hit@3'], real['hit@5'],
        real['mrr@5'], real.get('p50_ms') or 0))
    print('假题 硬拒答 %d/%d　软信号 %d/%d' % (hard_rej, len(absent), soft, len(absent)))
    print('版本 %s  用时 %.1fs  已写 %s' % (st.get('version', '?'), time.time() - t0, a.out))


if __name__ == '__main__':
    main()