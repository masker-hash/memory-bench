# -*- coding: utf-8 -*-
"""对真 mnemo 跑整套评测（A 路径的参考实现）。

用法：
  python run_mnemo.py --base http://192.168.1.5:7788 --token xxx
  python run_mnemo.py --base ... --token xxx --no-seed     # 已经写过了
  python run_mnemo.py --base ... --token xxx --purge       # 只清理测试记忆

隔离策略：所有测试记忆写进 scope=bench，检索也只查 scope=bench，
跑完 --purge 一次性删掉，不碰用户真实记忆。
"""
import argparse, json, os, statistics, sys, time
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
BENCH = os.path.dirname(HERE)
SCOPE = "bench"


def load(name, bank="v1"):
    d = BENCH if bank == "v1" else os.path.join(BENCH, bank)
    with open(os.path.join(d, name), encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def api(s, base, token, method, path, **kw):
    h = {"Authorization": "Bearer " + token} if token else {}
    r = s.request(method, base.rstrip("/") + path, headers=h, timeout=60, **kw)
    r.raise_for_status()
    return r.json()


def purge(s, base, token):
    """删掉 scope=bench 下所有测试记忆。"""
    ids, off = [], 0
    while True:
        js = api(s, base, token, "GET", f"/v1/memories?scope={SCOPE}&limit=200&offset={off}")
        items = js if isinstance(js, list) else js.get("items", js.get("memories", []))
        if not items:
            break
        ids += [m["id"] for m in items]
        if len(items) < 200:
            break
        off += 200
    n = 0
    for mid in ids:
        try:
            api(s, base, token, "DELETE", f"/v1/memories/{mid}")
            n += 1
        except Exception as e:
            print("  删不掉", mid, e)
    print(f"清掉 {n}/{len(ids)} 条")
    return n


def seed(s, base, token, corpus):
    have = set()
    js = api(s, base, token, "GET", f"/v1/memories?scope={SCOPE}&limit=200&offset=0")
    items = js if isinstance(js, list) else js.get("items", js.get("memories", []))
    for m in items:
        for t in (m.get("tags") or []):
            if t.startswith("bench-"):
                have.add(t[6:])
    todo = [c for c in corpus if c["id"] not in have]
    print(f"库里已有 {len(have)} 条测试记忆，要写入 {len(todo)} 条")
    t0 = time.time()
    for i in range(0, len(todo), 20):
        chunk = todo[i:i + 20]
        payload = {"items": [{
            "content": c["content"], "title": c["title"],
            "tags": ["bench-" + c["id"]], "scope": SCOPE, "source": "bench",
        } for c in chunk]}
        try:
            api(s, base, token, "POST", "/v1/memories/batch", json=payload)
        except Exception as e:
            print("  批量失败，改单条：", e)
            for c in chunk:
                api(s, base, token, "POST", "/v1/memories", json={
                    "content": c["content"], "title": c["title"],
                    "tags": ["bench-" + c["id"]], "scope": SCOPE, "source": "bench"})
        print(f"  写入 {min(i+20, len(todo))}/{len(todo)}")
    print(f"写入耗时 {time.time()-t0:.1f}s")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--token", default="")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--no-seed", action="store_true")
    ap.add_argument("--purge", action="store_true")
    ap.add_argument("--out", default="")
    ap.add_argument("--bank", default="v1", help="v1 或 v2；决定读哪套语料/题目")
    a = ap.parse_args()
    if not a.out:
        a.out = os.path.join(BENCH, "results",
                             "mnemo_result.jsonl" if a.bank == "v1" else "mnemo_v2_result.jsonl")

    s = requests.Session()
    if a.purge:
        purge(s, a.base, a.token)
        return

    corpus = load("corpus.jsonl", a.bank)
    qs = load("questions.jsonl", a.bank)
    neg = load("questions_absent.jsonl", a.bank)

    if not a.no_seed:
        seed(s, a.base, a.token, corpus)

    tag2id = {}
    rows, lat = [], []
    for q in qs + neg:
        t0 = time.time()
        js = api(s, a.base, a.token, "GET",
                 f"/v1/search?q={requests.utils.quote(q['q'])}&k={a.k}&scope={SCOPE}")
        ms = (time.time() - t0) * 1000
        lat.append(ms)
        top = []
        for r in (js.get("results") or [])[:a.k]:
            hit = None
            for t in (r.get("tags") or []):
                if t.startswith("bench-"):
                    hit = t[6:]
                    break
            if hit is None:          # 没标记 → 用标题回查
                hit = next((c["id"] for c in corpus if c["title"] == r.get("title")), None)
            if hit:
                top.append(hit)
        rows.append({"id": q["id"], "top": top, "ms": round(ms)})
        print(f"  {q['id']} {round(ms):>5}ms -> {top[:3]}")

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps({"id": r["id"], "top": r["top"]}, ensure_ascii=False) + "\n")

    gold = {q["id"]: q["gold"] for q in qs}
    def rate(n):
        ok = sum(1 for r in rows if r["id"] in gold and set(r["top"][:n]) & set(gold[r["id"]]))
        return ok
    nq = len(gold)
    absent_ok = sum(1 for r in rows if r["id"].startswith("N") and r["top"] and
                    not set(r["top"]))
    n_abs = sum(1 for r in rows if r["id"].startswith("N"))
    hard = sum(1 for r in rows if r["id"].startswith("N") and r["top"])
    lat.sort()
    print("\n=== 结果 ===")
    print(f"@1 {rate(1)}/{nq} = {rate(1)/nq*100:.1f}%")
    print(f"@3 {rate(3)}/{nq} = {rate(3)/nq*100:.1f}%")
    print(f"@{a.k} {rate(a.k)}/{nq} = {rate(a.k)/nq*100:.1f}%")
    print(f"假题硬答 {hard}/{n_abs}（越低越好，0 最好）")
    print(f"延迟 p50 {lat[len(lat)//2]}ms  p95 {lat[int(len(lat)*0.95)]}ms  max {lat[-1]}ms")
    print(f"结果 -> {a.out}")


if __name__ == "__main__":
    main()
