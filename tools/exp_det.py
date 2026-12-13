# 确定性实验：同一份库、同一个进程，100 道题连问三遍，名次会不会变
# 用法：python exp_det.py <端口>
import sys, json
sys.path.insert(0, r'F:\AI-WORK\记忆库\题库-外挂\bench')
import run_bench as rb

port = sys.argv[1]
BASE = 'http://127.0.0.1:%s' % port
TOK = 'bench-local-2026'

corpus = rb.load_jsonl(rb.CORPUS)
questions = rb.pick_qset(rb.load_jsonl(rb.QUESTIONS), 100)

runs = []
mp = None
for i in range(3):
    if mp is None:
        rows, lat, mp = rb.http_backend(BASE, TOK, corpus, questions, 5, quiet=True)
    else:
        rows, lat, _ = rb.http_backend(BASE, TOK, [], questions, 5, quiet=True, mapping=mp)
    res = rb.summarize(rows, lat)
    runs.append((rows, res))
    print('第 %d 遍  @1=%d @3=%d @5=%d MRR=%.3f p50=%.2f' % (
        i + 1, res['hit@1'], res['hit@3'], res['hit@5'], res['mrr@5'], res['p50_ms'] or 0))

base_rank = {r['id']: r['rank'] for r in runs[0][0]}
base_top = {r['id']: tuple(r['top'][:5]) for r in runs[0][0]}
for i, (rows, res) in enumerate(runs[1:], 2):
    d_rank = [(r['id'], base_rank.get(r['id']), r['rank'])
              for r in rows if base_rank.get(r['id']) != r['rank']]
    d_top = [r['id'] for r in rows if base_top.get(r['id']) != tuple(r['top'][:5])]
    print('第 1 遍 vs 第 %d 遍：名次不同 %d 道，前五序列不同 %d 道' % (i, len(d_rank), len(d_top)))
    if d_rank:
        print('   名次变动：', d_rank[:8])
    if d_top:
        print('   前五变了：', d_top[:8])

out = {'port': port,
       'runs': [{'hit@1': r['hit@1'], 'hit@3': r['hit@3'], 'hit@5': r['hit@5'],
                 'mrr@5': r['mrr@5'], 'p50_ms': r['p50_ms']} for _, r in runs],
       'ranks': [{r['id']: r['rank'] for r in rows} for rows, _ in runs],
       'top': [{r['id']: r['top'][:5] for r in rows} for rows, _ in runs]}
json.dump(out, open(r'F:\Temp\det100.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('落盘 F:\\Temp\\det100.json')
