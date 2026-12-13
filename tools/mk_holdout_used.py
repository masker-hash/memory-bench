# -*- coding: utf-8 -*-
# 从已入仓的留出题里挑出「真的没在 100 题里出现过」的那部分，作为 hold-out
import io, json, os, sys
sys.path.insert(0, r'F:\AI-WORK\记忆库\题库-外挂\bench')
import run_bench as rb

ROOT = r'F:\AI-WORK\记忆库\题库-外挂'
HOLD = os.path.join(ROOT, r'bench\v2\questions_holdout.jsonl')

q100 = rb.pick_qset(rb.load_jsonl(rb.QUESTIONS), 100)
ids100 = {d['id'] for d in q100}
txt100 = {d['q'].strip() for d in q100}

keep, drop = [], []
for l in io.open(HOLD, encoding='utf-8'):
    l = l.strip()
    if not l:
        continue
    d = json.loads(l)
    if d['id'] in ids100 or d['q'].strip() in txt100:
        drop.append(d)
    else:
        keep.append(d)

print('留出题共 %d，与 100 题重叠 %d，可用 %d' % (len(keep) + len(drop), len(drop), len(keep)))
print('\n重叠的（id 或题面已在 100 题里）：%s' % [d['id'] for d in drop])
print('\n可用的 hold-out：')
for d in keep:
    print('  %-5s %-8s 金标 %-12s %s' % (d['id'], d.get('band'), ','.join(d.get('gold') or []) or '-', d['q']))

out = os.path.join(ROOT, r'bench\results\holdout_used.jsonl')
with io.open(out, 'w', encoding='utf-8', newline='\n') as fh:
    for d in keep:
        fh.write(json.dumps({'id': d['id'], 'band': d.get('band'), 'q': d['q'],
                             'gold': d.get('gold') or []}, ensure_ascii=False) + '\n')
print('\n落盘 %s' % out)
