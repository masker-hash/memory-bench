# -*- coding: utf-8 -*-
"""把一个「能开网址」的记忆库接到这套题上的最简样例。

用法：
    python adapters\\样例.py --base-url http://127.0.0.1:7788 --out result.jsonl
    python 判分.py --answers result.jsonl --set 82

前提：你已经把 v2\\corpus.jsonl 的 118 条原样写进库里，并且库里能按 id 找回它们。
改两处就能用：BASE 的地址、ask() 里取 id 的那一行。
"""
import argparse, json, os, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
V2 = os.path.join(os.path.dirname(HERE), "v2")


def load(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def ask(base, q, k=5, token=""):
    """问一句，返回前 k 个结果的语料 id。换成你库的接口就改这里。"""
    req = urllib.request.Request(
        base.rstrip("/") + "/v1/search",
        data=json.dumps({"query": q, "k": k}).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 **({"Authorization": "Bearer " + token} if token else {})},
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        hits = json.loads(r.read() or b"{}").get("hits") or []
    ids = []
    for h in hits[:k]:
        # ⚠️ 关键一行：这里要把你库里的记录换回语料 id（m001…m118）。
        # 常见做法是写入时把语料的 id 存成 tag/前缀；样例假设结果里直接带 corpus_id。
        cid = h.get("corpus_id") or h.get("tag") or h.get("id") or ""
        if cid.startswith("m") and cid[1:].isdigit():
            ids.append(cid)
    return ids


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--token", default="")
    ap.add_argument("--out", default="result.jsonl")
    ap.add_argument("--set", default="82", choices=["82", "96"])
    a = ap.parse_args()

    qs = load(os.path.join(V2, "questions.jsonl"))
    if a.set == "96":
        qs += load(os.path.join(V2, "questions_absent.jsonl"))

    with open(a.out, "w", encoding="utf-8") as f:
        for q in qs:
            f.write(json.dumps({"id": q["id"], "top": ask(a.base_url, q["q"], token=a.token)},
                               ensure_ascii=False) + "\n")
    print("写好 %s：%d 道" % (a.out, len(qs)))
    print("下一步：python 判分.py --answers %s --set %s" % (a.out, a.set))


if __name__ == "__main__":
    main()
