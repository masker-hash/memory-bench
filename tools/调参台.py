"""政策参数调参台：一次换一组 policy，跑同一套题，看分数动没动。

用法：
    python tools\\调参台.py --name 基线
    python tools\\调参台.py --name 扩大候选池 --overrides '{"large_pool": 100}'
    python tools\\调参台.py --name 基线二跑            # 同一配置再跑一次，量噪声

每组参数都会新建一个空库（写 118 条语料、跑 82 道真题），互不污染；
结果落在 --work（默认 %TEMP%\\调参台\\<名字>.json），里面带逐题名次。

为什么要有它：凭手感改一个数、看总分涨了就写进 policy，是这个项目以前最容易犯的错。
同一配置重跑本身就有 ±1～2 题的抖动，任何小于这个幅度的「提升」都不该当真。
先量噪声，再谈提升。
"""
from __future__ import annotations

import argparse, json, os, shutil, sqlite3, subprocess, sys, tempfile, time
import urllib.parse, urllib.request

PY = os.environ.get("MNEMO_PY") or sys.executable
REPO = os.environ.get("MNEMO_REPO") or r"F:\AI-WORK\记忆库\repo"
PANEL = os.environ.get("MNEMO_PANEL") or r"F:\AI-WORK\记忆库\_pclab\data\mnemo.db"
EMBED = os.environ.get("MNEMO_EMBED") or r"F:\AI-WORK\记忆库\_pclab\data_models\embed.json"
CORPUS = os.environ.get("MNEMO_CORPUS") or r"F:\AI-WORK\记忆库\题库-外挂\bench\v2\corpus.jsonl"
QS = os.environ.get("MNEMO_QS") or r"F:\AI-WORK\记忆库\题库-外挂\bench\v2\questions.jsonl"


def _get(base, path, timeout=30):
    with urllib.request.urlopen(base + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _post(base, path, body, timeout=60):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode("utf-8"),
                                headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _start(env, port):
    base = "http://127.0.0.1:%d" % port
    p = subprocess.Popen([PY, "-m", "mnemo.cli", "serve", "--port", str(port)], cwd=REPO, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t0 = time.time()
    while time.time() - t0 < 60:
        try:
            _get(base, "/health", timeout=1)
            return p, base
        except Exception:
            time.sleep(0.2)
    p.kill()
    raise SystemExit("服务没起来（端口 %d 被占或库坏了）" % port)


def _seed_policy(db, overrides, extra_alias=None, carry=True):
    panel_rows = list(sqlite3.connect(PANEL).execute("select key,value,note from policy")) if carry else []
    c = sqlite3.connect(db)
    c.execute("create table if not exists policy (key text primary key, value text, updated_at text, note text)")
    c.execute("delete from policy")
    c.executemany("insert or replace into policy(key,value,updated_at,note) values(?,?,?,?)",
                  [(k, v, "调参台", n) for k, v, n in panel_rows])
    for k, v in overrides.items():
        c.execute("insert or replace into policy(key,value,updated_at,note) values(?,?,?,?)",
                  (k, v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), "调参台", "覆盖"))

    # 别名表（人话→记忆措辞）也是「调过的库」的一部分，空库跑分如果把它漏掉，
    # 量的就不是同一个东西。这是 2026-12-13 查 P08 时发现的。
    c.execute("create table if not exists alias (term text primary key, canonical text not null, "
              "kind text not null default 'subject', weight real not null default 1.0)")
    n_alias = 0
    try:
        if carry:
            src = sqlite3.connect(PANEL)
            for term, canon, kind, w in src.execute("select term, canonical, kind, weight from alias"):
                c.execute("insert or replace into alias(term,canonical,kind,weight) values(?,?,?,?)",
                          (term, canon, kind, w))
                n_alias += 1
            src.close()
    except Exception:
        n_alias = 0
    for term, canon, kind, w in (extra_alias or []):
        c.execute("insert or replace into alias(term,canonical,kind,weight) values(?,?,?,?)",
                  (term, canon, kind, w))
        n_alias += 1
    c.commit()
    c.close()
    return len(panel_rows), n_alias


def run(name, overrides, work, port, k=5, extra_alias=None, carry=True):
    d = os.path.join(work, "库-" + name)
    if os.path.isdir(d):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    shutil.copy(EMBED, os.path.join(d, "embed.json"))
    env = dict(os.environ, MNEMO_DATA_DIR=d, MNEMO_DB=os.path.join(d, "mnemo.db"))
    # 先把 policy / alias 两张表建好再起服务：起服务后再改数据库，
    # 在 Windows 上会碰上文件句柄没放干净、报「disk I/O error」。
    base_rows, n_alias = _seed_policy(os.path.join(d, "mnemo.db"), overrides, extra_alias, carry)
    p, base = _start(env, port)
    try:
        corpus = [json.loads(l) for l in open(CORPUS, encoding="utf-8")]
        qs = [json.loads(l) for l in open(QS, encoding="utf-8")]
        mapping, t0 = {}, time.time()
        for m in corpus:
            r = _post(base, "/v1/memories", {"title": m["title"], "content": m["content"],
                                            "kind": m.get("kind", "fact"), "scope": "bench",
                                            "tags": ["bench-%s" % m["id"]]})
            mid = r.get("id") or (r.get("memory") or {}).get("id") or (r.get("data") or {}).get("id")
            mapping[str(mid)] = m["id"]
        write_s = time.time() - t0
        detail = []
        for q in qs:
            r = _get(base, "/v1/search?" + urllib.parse.urlencode({"q": q["q"], "k": k, "scope": "bench"}))
            items = r.get("results") or r.get("items") or r.get("hits") or r.get("data") or []
            ids = []
            for it in items:
                iid = str(it.get("id") or it.get("memory_id") or "")
                ids.append(mapping.get(iid, iid))
            detail.append({"id": q["id"], "band": q["band"], "rank":
                           next((i + 1 for i, x in enumerate(ids) if x in q["gold"]), None),
                           "top": ids, "gold": q["gold"]})
    finally:
        p.terminate()
        p.wait(10)

    N = len(detail)
    n1 = sum(1 for x in detail if x["rank"] == 1)
    n3 = sum(1 for x in detail if x["rank"] and x["rank"] <= 3)
    n5 = sum(1 for x in detail if x["rank"] and x["rank"] <= 5)
    res = {"name": name, "overrides": overrides, "panel_rows": base_rows, "aliases": n_alias,
           "write_s": round(write_s, 1),
           "at1": round(100.0 * n1 / N, 1), "at3": round(100.0 * n3 / N, 1), "at5": round(100.0 * n5 / N, 1),
           "hits": [n1, n3, n5], "detail": detail}
    with open(os.path.join(work, name + ".json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print("%-16s @1 %5.1f (%2d)  @3 %5.1f (%2d)  @5 %5.1f (%2d)  别名 %3d  写入 %.1fs"
          % (name, res["at1"], n1, res["at3"], n3, res["at5"], n5, n_alias, write_s))
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--overrides", default="{}", help="要覆盖的 policy，JSON 字符串")
    ap.add_argument("--work", default=os.path.join(tempfile.gettempdir(), "调参台"))
    ap.add_argument("--port", type=int, default=8470)
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--alias", default="[]",
                    help='额外别名，JSON 数组：[["说明","提交信息","subject",1.0], ...]')
    ap.add_argument("--no-panel", action="store_true", help="完全不搬面板的 policy 与别名（量默认设置）")
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    run(a.name, json.loads(a.overrides), a.work, a.port, a.k, json.loads(a.alias), not a.no_panel)

