# -*- coding: utf-8 -*-
r"""补别名：把「用户会怎么指这件事」写进 mem_alias，看同义指代到底能救几道。

为什么需要它（2026-12-14）：
  第一百零八节量出 8 道失手的金标字面覆盖率是 0.00——「存文件那台机器」和「家里的 NAS
  是两盘位」在字面上没有一处重合。现有 alias 是标题/正文切片变体，造不出这种人临时起的外号。
  这个脚本就是拿手写样本来验证：「alias 生成源换成指代说法」这条建议到底值几分。

用法（先停服务，SQLite 写入期间不能被占）：
  python tools\补别名.py --data F:\Temp\mb_alias\data --aliases bench\v2\别名候选-0.53.json --dry-run
  python tools\补别名.py --data F:\Temp\mb_alias\data --aliases bench\v2\别名候选-0.53.json

匹配方式：语料 id（m001）→ 库里那条的 memory id，靠 tags 里的 `bench-<语料id>`。
只往 mem_alias 插，不改 memory 表、不动正文。
"""
import argparse
import json
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_ALIASES = os.path.join(ROOT, 'bench', 'v2', '别名候选-0.53.json')


def parse_tags(raw):
    if not raw:
        return []
    try:
        v = json.loads(raw)
        if isinstance(v, list):
            return [str(x).strip() for x in v]
    except Exception:
        pass
    return [x.strip() for x in str(raw).split(',') if x.strip()]


def main():
    ap = argparse.ArgumentParser(description='按清单给语料条补别名（只写 mem_alias）')
    ap.add_argument('--data', required=True, help='库目录（含 mnemo.db）')
    ap.add_argument('--aliases', default=DEFAULT_ALIASES, help='别名清单 json')
    ap.add_argument('--dry-run', action='store_true', help='只报数，不写')
    a = ap.parse_args()

    db = os.path.join(a.data, 'mnemo.db')
    if not os.path.exists(db):
        print('没有这个库：%s' % db)
        return 2
    with open(a.aliases, 'r', encoding='utf-8') as f:
        spec = json.load(f)
    entries = spec.get('entries') or []
    if not entries:
        print('清单里没有 entries')
        return 2

    con = sqlite3.connect(db, timeout=15)
    con.row_factory = sqlite3.Row
    try:
        by_cid = {}
        for r in con.execute("SELECT id, tags FROM memory WHERE scope='bench'"):
            for tg in parse_tags(r['tags']):
                if tg.startswith('bench-'):
                    by_cid[tg[len('bench-'):]] = r['id']
        total = 0
        for e in entries:
            cid = e.get('id')
            phrases = [p for p in (e.get('phrases') or []) if p and p.strip()]
            if not cid or not phrases:
                print('  跳过（缺 id 或 phrases）：%s' % cid)
                continue
            mid = by_cid.get(cid)
            if not mid:
                print('  对不上库：%s（语料没灌进去？）' % cid)
                continue
            added = 0
            for p in phrases:
                if a.dry_run:
                    added += 1
                    continue
                cur = con.execute("INSERT OR IGNORE INTO mem_alias(mid, phrase) VALUES(?,?)", (mid, p))
                added += cur.rowcount
            total += added
            print('  %-5s → %s  计划 %d 条，%s %d 条' % (cid, mid, len(phrases),
                                                    '可写' if a.dry_run else '实写', added))
        if not a.dry_run:
            con.commit()
        print('合计 %d 条%s' % (total, '（dry-run，没有写库）' if a.dry_run else ''))
        return 0
    finally:
        con.close()


if __name__ == '__main__':
    sys.exit(main())