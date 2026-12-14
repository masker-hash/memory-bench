# -*- coding: utf-8 -*-
r"""日期回填：把语料自带的真实日期写回库里，让「多久没被用到」这一项真的能分档。

为什么需要它（2026-12-14）：
  run_bench.py 灌库时只传 title/content/kind/scope/tags，语料自带的 `t` 被丢掉，
  于是 118 条的 created_at / last_access_at 全是灌库那一刻。所有条同一个时刻 =
  时近折价对每条同值 = 这一项在尺子上等于不存在。想量「时间判断」值多少分，
  必须先把真日期灌进去。

为什么必须连 last_access_at 一起改：
  检索里时近折价的基准是 `last_access_at or created_at`（见记忆库 mnemo\decay.py
  的 _recency_base）。只改 created_at 的话，last_access_at 还是灌库时刻，档位照样是
  d7 = 1.0，一动不动（实测过：@1 仍 66、逐题零变化）。

用法（先停服务，SQLite 写入期间不能被占）：
  python tools\日期回填.py --data F:\Temp\mb_dated\data --dry-run
  python tools\日期回填.py --data F:\Temp\mb_dated\data

匹配方式：库里每条语料的 tags 里有 `bench-<语料id>`（与跑分器写入时约定一致）。
只动 scope='bench' 的行，其它 scope 一律不碰。
"""
import argparse
import json
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_CORPUS = os.path.join(ROOT, 'bench', 'v2', 'corpus.jsonl')

# 只这三列管「这条什么时候存在」；后两列是「最后一次被用到」，缺了它时近折价不生效。
COLS_CORE = ('created_at', 'stored_at', 'valid_from')
COLS_ACCESS = ('last_access_at', 'updated_at')


def load_corpus(path):
    out = {}
    with open(path, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            d = json.loads(line)
            t = (d.get('t') or '').strip()
            if t:
                out[d['id']] = t
    return out


def parse_tags(raw):
    """库里的 tags 存成 JSON 数组字符串（'["bench-m001", "vis:open"]'）。"""
    if not raw:
        return []
    try:
        v = json.loads(raw)
        if isinstance(v, list):
            return [str(x).strip() for x in v]
    except Exception:
        pass
    return [x.strip() for x in str(raw).split(',') if x.strip()]


def stamp(t):
    """语料里的 t 是日期（2026-10-18），补一个无关紧要的钟点，统一成 Z 结尾的 ISO。"""
    t = t.strip()
    if 'T' in t:
        return t if t.endswith('Z') else t + 'Z'
    return t + 'T12:00:00Z'


def main():
    ap = argparse.ArgumentParser(description='把语料真实日期回填进库（只动 scope=bench）')
    ap.add_argument('--data', required=True, help='库目录（含 mnemo.db）')
    ap.add_argument('--corpus', default=DEFAULT_CORPUS, help='语料 jsonl')
    ap.add_argument('--dry-run', action='store_true', help='只报数，不写')
    ap.add_argument('--keep-access', action='store_true',
                    help='只改 created/stored/valid_from，不动 last_access_at（那样时近折价仍不生效）')
    a = ap.parse_args()

    db = os.path.join(a.data, 'mnemo.db')
    if not os.path.exists(db):
        print('没有这个库：%s' % db)
        return 2
    if not os.path.exists(a.corpus):
        print('没有这份语料：%s' % a.corpus)
        return 2
    corpus = load_corpus(a.corpus)
    if not corpus:
        print('语料里没有带 t 的条目')
        return 2

    cols = list(COLS_CORE) + ([] if a.keep_access else list(COLS_ACCESS))
    sets = ', '.join('%s=?' % c for c in cols)
    hit, miss = 0, []
    con = sqlite3.connect(db, timeout=15)
    con.row_factory = sqlite3.Row
    try:
        rows = con.execute("SELECT id, tags FROM memory WHERE scope='bench'").fetchall()
        plan = []
        for r in rows:
            cid = None
            for tg in parse_tags(r['tags']):
                if tg.startswith('bench-'):
                    cid = tg[len('bench-'):]
                    break
            if cid and cid in corpus:
                plan.append((stamp(corpus[cid]), r['id']))
            else:
                miss.append(r['id'])
        print('库里 bench 行 %d 条，能对上语料的 %d 条，对不上 %d 条' % (len(rows), len(plan), len(miss)))
        if a.keep_access:
            print('注意：--keep-access 下 last_access_at 仍是灌库时刻，时近折价不会生效')
        if a.dry_run:
            for ts, mid in plan[:3]:
                print('  例：%s → %s' % (mid, ts))
            print('dry-run，没有写库')
            return 0
        for ts, mid in plan:
            con.execute('UPDATE memory SET %s WHERE id=?' % sets, tuple([ts] * len(cols)) + (mid,))
            hit += 1
        con.commit()
        print('已回填 %d 条（列：%s）' % (hit, ', '.join(cols)))
        return 0
    finally:
        con.close()


if __name__ == '__main__':
    sys.exit(main())