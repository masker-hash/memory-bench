# -*- coding: utf-8 -*-
"""候选题试跑：拿真库问一遍候选问句，看标准答案排第几。

为什么要有这个：光看"gold 在语料里""有干扰条"不够——实测告诉我，9 道候选题
**全部 @1 命中**，等于送分。一个评测往里加送分题，@1 会假性上升，分档统计也就没意义了。
所以补题的正确做法是：先试跑，只留"现在答不到、但答案唯一"的题（最好排 2–5 名）。

用法（要先起一个写好了 118 条语料的干净库）：
  python tools\\0.51-候选题试跑.py --base-url http://127.0.0.1:7802 --token *** --file tools\\0.51-候选题.jsonl
  python tools\\0.51-候选题试跑.py ... --keep 2-5    # 只列可以收的
"""
import argparse
import json
import pathlib
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent


def search(base, token, q, k=5):
    req = urllib.request.Request(base.rstrip("/") + "/v1/search",
                                 data=json.dumps({"query": q, "k": k, "scope": "bench"}).encode("utf-8"),
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + token},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=20) as r:
        o = json.loads(r.read().decode("utf-8"))
    rows = o.get("results") or o.get("rows") or o.get("items") or []
    ids = []
    for x in rows:
        # 库里存的是 mem_xxx，真正的语料编号在 tags 里的 bench-<编号> 上
        for t in (x.get("tags") or []):
            if isinstance(t, str) and t.startswith("bench-"):
                ids.append(t[len("bench-"):])
                break
    return ids


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--token", required=True)
    ap.add_argument("--file", default=str(ROOT / "tools" / "0.51-候选题.jsonl"))
    ap.add_argument("--k", type=int, default=5)
    a = ap.parse_args()

    cand = [json.loads(x) for x in pathlib.Path(a.file).read_text(encoding="utf-8").splitlines() if x.strip()]
    print("%-6s %-10s %-4s %s" % ("题号", "档", "名次", "问句"))
    print("-" * 78)
    keep, drop = [], []
    for c in cand:
        ids = search(a.base_url, a.token, c["q"], a.k)
        gold = set(c.get("gold") or [])
        rank = next((i + 1 for i, mid in enumerate(ids) if mid in gold), None)
        tag = "命中" if rank == 1 else ("未中" if rank is None else "第%d名" % rank)
        print("%-6s %-10s %-4s %s" % (c["id"], c["band"], tag, c["q"]))
        (drop if rank == 1 else keep).append((c["id"], rank))
    print("-" * 78)
    print("@1 就命中（送分，不该收）：%s" % (", ".join(i for i, _ in drop) or "无"))
    print("没 @1 命中（值得收，但要人看一眼答案是否唯一）：%s" % (", ".join("%s=%s" % (i, r) for i, r in keep) or "无"))
    print("统计：%d 道里 @1 命中 %d 道" % (len(cand), len(drop)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
