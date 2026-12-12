#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""记忆库评测 · 成绩收集 + 前 10 名榜单（带题库指纹校验）

只用 Python 标准库，一条命令起服务，不用装任何东西。

⚠ 端口别用 7790：NAS 上 7790 是记忆库的只读网关（mnemo-mcp-ro），撞了会把
   豆包的记忆通道顶掉。这个服务默认 7791。

起服务（本机自己试）：
    python collect_server.py --port 7791

放到常开的机器 / NAS 上：
    python collect_server.py --host 0.0.0.0 --port 7791 --db /path/scores.db

题库指纹：
    服务启动时读 ../v2/questions.jsonl 和 ../v2/questions_absent.jsonl，算一个
    16 位指纹（sha256 前 16 位）。页面也算同一个值一起传上来，对不上就拒收，
    这样旧版页面 / 改过题面的成绩不会混进榜。

接口：
    GET  /health              → {"ok":true,"n":12,"fp":"ea94...","questions":60}
    POST /score               → {"ok":true,"rank":3,"total":12}
    POST /score 指纹不对       → 409 {"ok":false,"err":"fingerprint mismatch",...}
    GET  /top10?limit=10      → {"total":12,"fp":"...", "items":[...]}

只存页面上明说的那 6 项：库名、分数、前三条、假题、六档、版本/备注，外加指纹。
不存 IP、不存 UA、不存任何记忆内容。
"""
import argparse
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

DB_LOCK = threading.Lock()
DB_PATH = "scores.db"
MAX_BODY = 32 * 1024

EXPECTED_FP = ""      # 启动时算出来；空字符串表示没算（--no-fp-check）
Q_COUNT = 0
ADMIN_TOKEN = ""      # 空表示删除接口关闭

# 跨站白名单：只有落在这里的 Origin 才回 CORS 头。
# 页面是 file:// 直接打开的，浏览器把它的 Origin 记成字符串 "null"，所以 "null" 要在册。
# 以前这里是 * ，等于任何网页都能往你本机 7791 写一条成绩。
# 注意 CORS 只挡浏览器，curl 这类不受限——真正的门槛是指纹校验，不是这一行。
ALLOWED_ORIGINS = set()

SCHEMA = """
CREATE TABLE IF NOT EXISTS scores (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  name    TEXT NOT NULL,
  gh      TEXT DEFAULT '',
  ver     TEXT NOT NULL,
  fp      TEXT NOT NULL,
  at1     REAL NOT NULL,
  hit     INTEGER NOT NULL,
  n       INTEGER NOT NULL,
  at3     REAL NOT NULL,
  neg     INTEGER NOT NULL,
  negans  INTEGER NOT NULL,
  bands   TEXT,
  page    TEXT,
  note    TEXT,
  lib     TEXT DEFAULT '',
  runs    INTEGER DEFAULT 1,
  med     REAL DEFAULT 0,
  spread  REAL DEFAULT 0,
  ts      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_name_ver_fp ON scores(name, ver, fp);
"""

MIGRATIONS = [
    # 老库升级：成绩里多一列「你测的是哪套配置」（向量模型 / 后端）
    ("lib", "ALTER TABLE scores ADD COLUMN lib TEXT DEFAULT ''"),
    # 2026-12-10：换新库重灌能差 13 个点，成绩必须带「跑了几次 / 中位 / 抖动」
    ("runs", "ALTER TABLE scores ADD COLUMN runs INTEGER DEFAULT 1"),
    ("med", "ALTER TABLE scores ADD COLUMN med REAL DEFAULT 0"),
    ("spread", "ALTER TABLE scores ADD COLUMN spread REAL DEFAULT 0"),
    # 2026-12-11：库自己会不会示弱。unsure = 它说「很可能没有」的题数，
    # shaky = 它说「有点勉强」的题数。只展示，不进排序：分数高但 unsure 也高，说明是蒙对的。
    ("unsure", "ALTER TABLE scores ADD COLUMN unsure INTEGER DEFAULT -1"),
    ("shaky", "ALTER TABLE scores ADD COLUMN shaky INTEGER DEFAULT -1"),
# 2026-12-11（21ar）：12 道假题里，它自己承认「很可能没有」几道 / 说「有点勉强」几道。
# 假题光数「给了几条」全是一样的 12/12，没区分力；这两个数才是这栏唯一能分高低的东西。
("neglow", "ALTER TABLE scores ADD COLUMN neglow INTEGER DEFAULT -1"),
("negmid", "ALTER TABLE scores ADD COLUMN negmid INTEGER DEFAULT -1"),
# 2026-12-11（21aw）：这库用的是哪套判断门限。'' = 老成绩没带；'new' 0.48/0.45；'old' 0.52/0.42；'custom'。
# 只用来在榜上标注口径，不参与排序、不影响分数。
("gate", "ALTER TABLE scores ADD COLUMN gate TEXT DEFAULT ''"),
]


# ---------------------------------------------------------------- 题库指纹
def fingerprint(qdir):
    """和页面上 JS 算的是同一个值：逐题 'id|band|gold,逗号|问句'，用 \\n 连起来取 sha256 前 16 位。"""
    lines = []
    for fn in ("questions.jsonl", "questions_absent.jsonl"):
        p = os.path.join(qdir, fn)
        if not os.path.exists(p):
            raise FileNotFoundError(p)
        with io.open(p, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                o = json.loads(ln)
                lines.append("|".join([
                    o.get("id", ""),
                    o.get("band", ""),
                    ",".join(o.get("gold") or []),
                    o.get("q", ""),
                ]))
    raw = "\n".join(lines).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16], len(lines)


# ---------------------------------------------------------------- 存储
def conn():
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def clean(s, limit):
    if s is None:
        return ""
    s = re.sub(r"[\x00-\x1f\x7f]", " ", str(s))
    return s.strip()[:limit]


def display_name(gh, name):
    """榜上显示谁：先看 GitHub 仓库名，没有才用自己起的名字。"""
    return (gh or "").strip() or (name or "").strip() or "未命名"


def rank_of(c, name, gh, ver, fp):
    shown = display_name(gh, name)
    rows = c.execute(
        "SELECT COALESCE(NULLIF(gh,''), name) AS who, MAX(at1) AS a, MAX(at3) AS t "
        "FROM scores WHERE ver=? AND fp=? GROUP BY who ORDER BY a DESC, t DESC, MIN(ts) ASC",
        (ver, fp)
    ).fetchall()
    for i, r in enumerate(rows, 1):
        if r["who"] == shown:
            return i, len(rows)
    return len(rows), len(rows)


class Handler(BaseHTTPRequestHandler):
    server_version = "mnemo-bench-collect/1.1"

    def _cors(self):
        # 不再无脑 *：只回显白名单里的 Origin，不在册就一个 CORS 头都不发（浏览器自己会拦）。
        origin = (self.headers.get("Origin") or "").strip()
        if "*" in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", "*")
        elif origin and origin in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        else:
            return
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "86400")

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_DELETE(self):
        """删一条成绩。要 --admin-token（或环境变量 MNEMO_BENCH_ADMIN），没配就整条路由关掉。

            curl -X DELETE 'http://host:7791/score?id=12' -H 'X-Admin-Token: 你的口令'
            curl -X DELETE 'http://host:7791/score?name=老王的库' -H 'X-Admin-Token: 你的口令'
        """
        if not ADMIN_TOKEN:
            return self._json(403, {"ok": False, "err": "delete disabled",
                                    "hint": "服务启动时没给 --admin-token，删除接口是关着的。"})
        if self.headers.get("X-Admin-Token") != ADMIN_TOKEN:
            return self._json(403, {"ok": False, "err": "bad token"})

        u = urlparse(self.path)
        if u.path not in ("/score", "/api/score"):
            return self._json(404, {"ok": False, "err": "unknown path"})
        q = parse_qs(u.query)
        sid = (q.get("id") or [""])[0]
        name = (q.get("name") or [""])[0]

        with DB_LOCK:
            c = conn()
            try:
                if sid.isdigit():
                    cur = c.execute("DELETE FROM scores WHERE id=?", (int(sid),))
                elif name:
                    cur = c.execute("DELETE FROM scores WHERE name=?", (clean(name, 24),))
                else:
                    return self._json(400, {"ok": False, "err": "need id or name"})
                c.commit()
                return self._json(200, {"ok": True, "deleted": cur.rowcount})
            finally:
                c.close()

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        with DB_LOCK:
            c = conn()
            try:
                if u.path == "/health":
                    n = c.execute("SELECT COUNT(*) FROM scores").fetchone()[0]
                    return self._json(200, {"ok": True, "n": n,
                                            "fp": EXPECTED_FP, "questions": Q_COUNT})

                if u.path in ("/top10", "/top", "/board"):
                    try:
                        limit = int((q.get("limit") or ["10"])[0])
                    except ValueError:
                        limit = 10
                    limit = max(1, min(limit, 100))
                    ver = (q.get("ver") or [""])[0]

                    sql = ("SELECT COALESCE(NULLIF(gh,''), name) AS who, "
                           "MAX(gh) gh, MAX(name) nm, MAX(med) med, MAX(runs) runs, MAX(spread) spread, "
                           "MAX(at1) a, MAX(at3) t, MAX(neg) neg, "
                           "MAX(negans) negans, MAX(n) n, MAX(hit) hit, MAX(lib) lib, MIN(ts) ts, "
                           # 「自曝没把握」要跟最好那一行对得上，不能 MAX 串到别的次去
                           "(SELECT unsure FROM scores s2 WHERE COALESCE(NULLIF(s2.gh,''), s2.name) = "
                           "   COALESCE(NULLIF(scores.gh,''), scores.name) AND s2.fp = scores.fp "
                           " ORDER BY s2.at1 DESC, s2.at3 DESC, s2.ts DESC LIMIT 1) unsure, "
                           "(SELECT shaky FROM scores s3 WHERE COALESCE(NULLIF(s3.gh,''), s3.name) = "
                           "   COALESCE(NULLIF(scores.gh,''), scores.name) AND s3.fp = scores.fp "
                           " ORDER BY s3.at1 DESC, s3.at3 DESC, s3.ts DESC LIMIT 1) shaky, "
                           "(SELECT neglow FROM scores s4 WHERE COALESCE(NULLIF(s4.gh,''), s4.name) = "
                           "   COALESCE(NULLIF(scores.gh,''), scores.name) AND s4.fp = scores.fp "
                           " ORDER BY s4.at1 DESC, s4.at3 DESC, s4.ts DESC LIMIT 1) neglow, "
                           "(SELECT negmid FROM scores s5 WHERE COALESCE(NULLIF(s5.gh,''), s5.name) = "
                           "   COALESCE(NULLIF(scores.gh,''), scores.name) AND s5.fp = scores.fp "
                           " ORDER BY s5.at1 DESC, s5.at3 DESC, s5.ts DESC LIMIT 1) negmid, "
                           "(SELECT gate FROM scores s6 WHERE COALESCE(NULLIF(s6.gh,''), s6.name) = "
                           "   COALESCE(NULLIF(scores.gh,''), scores.name) AND s6.fp = scores.fp "
                           " ORDER BY s6.at1 DESC, s6.at3 DESC, s6.ts DESC LIMIT 1) gate "
                           "FROM scores WHERE fp=? ")
                    args = [EXPECTED_FP]
                    if ver:
                        sql += "AND ver=? "
                        args.append(ver)
                    sql += "GROUP BY who ORDER BY a DESC, t DESC, ts ASC LIMIT ?"
                    args.append(limit)
                    rows = c.execute(sql, args).fetchall()

                    total = c.execute(
                        "SELECT COUNT(DISTINCT COALESCE(NULLIF(gh,''), name)) FROM scores WHERE fp=?",
                        (EXPECTED_FP,)
                    ).fetchone()[0]
                    items = [{
                        "rank": i,
                        "name": r["who"],
                        "self": r["nm"] if (r["gh"] or "") else "",
                        "gh": r["gh"] or "",
                        "at1": round(r["a"], 1),
                        "at3": round(r["t"], 1),
                        "hit": r["hit"],
                        "n": r["n"],
                        "neg": r["neg"],
                        "negans": r["negans"],
                        "lib": (r["lib"] or ""),
                        "runs": int(r["runs"] or 1),
                        "med": round(float(r["med"] or 0), 1),
                        "spread": round(float(r["spread"] or 0), 1),
                        "unsure": (int(r["unsure"]) if r["unsure"] is not None else -1),
                        "shaky": (int(r["shaky"]) if r["shaky"] is not None else -1),
                        "neglow": (int(r["neglow"]) if r["neglow"] is not None else -1),
                        "negmid": (int(r["negmid"]) if r["negmid"] is not None else -1),
                        "gate": (r["gate"] or ""),
                        "ts": r["ts"],
                    } for i, r in enumerate(rows, 1)]
                    return self._json(200, {"total": total, "fp": EXPECTED_FP, "items": items})

                return self._json(404, {"ok": False, "err": "unknown path"})
            finally:
                c.close()

    def do_POST(self):
        u = urlparse(self.path)
        if u.path not in ("/score", "/api/score"):
            return self._json(404, {"ok": False, "err": "unknown path"})

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            return self._json(400, {"ok": False, "err": "bad body size"})

        try:
            raw = self.rfile.read(length).decode("utf-8", "replace")
            p = json.loads(raw)
        except Exception:
            return self._json(400, {"ok": False, "err": "not json"})

        # ---- 题库指纹校验：对不上就不收 ----
        fp = clean(p.get("fp"), 32).lower()
        if EXPECTED_FP:
            if fp != EXPECTED_FP:
                return self._json(409, {
                    "ok": False,
                    "err": "fingerprint mismatch",
                    "got": fp or "(没带)",
                    "expect": EXPECTED_FP,
                    "hint": "题库对不上：页面或题库有一个是旧的。刷新页面再传；还不行就说明题库改过。",
                })

        try:
            n = int(p.get("n") or 0)
            hit = int(p.get("hit") or 0)
            at1 = float(p.get("at1") or 0)
        except (TypeError, ValueError):
            return self._json(400, {"ok": False, "err": "bad numbers"})

        if n <= 0 or n > 200 or hit < 0 or hit > n or not (0 <= at1 <= 100):
            return self._json(400, {"ok": False, "err": "numbers out of range"})

        # 分数据跟题数自洽：报的分不能高过 hit/n
        implied = round(100.0 * hit / n, 1)
        if abs(implied - at1) > 1.5:
            return self._json(400, {"ok": False, "err": "numbers disagree",
                                    "hint": "hit/n 和 at1 对不上，这几个数是页面自己算的，不该不一致。"})

        name = clean(p.get("name"), 24) or "未命名"
        gh = clean(p.get("gh"), 80)
        # 只留 owner/repo，别把整条 https 地址存进去
        m = re.search(r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$", gh)
        if m:
            gh = (m.group(1) + "/" + m.group(2))[:80]
        else:
            gh = ""
        ver = clean(p.get("ver"), 40) or "未知"
        page = clean(p.get("page"), 60)
        note = clean(p.get("note"), 500)
        # 「你测的是哪套配置」：向量模型名 + 向量后端。页面从库的 /health 自动读，
        # 读不到就让人手填。这一列不进排序，只上榜展示——不同配置的分数本来不该混着比。
        lib = clean(p.get("lib"), 120)
        # 2026-12-10：同一套题换新库重灌实测差 13 个点，所以「跑了几次 / 中位 / 抖动」跟成绩一起收。
        # 只展示，不参与排序（排序仍按本人历史最好成绩）。
        try:
            runs = max(1, min(int(p.get("runs") or 1), 20))
        except Exception:
            runs = 1
        try:
            med = float(p.get("median") or p.get("med") or 0) or at1
        except Exception:
            med = at1
        try:
            spread = abs(float(p.get("spread") or 0))
        except Exception:
            spread = 0.0
        ts = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        # 2026-12-11：库自己示弱的次数。没带（老页面）就存 -1，榜单显示「—」，不当 0 用。
        try:
            unsure = int(p.get("unsure")) if p.get("unsure") is not None else -1
        except (TypeError, ValueError):
            unsure = -1
        try:
            shaky = int(p.get("shaky")) if p.get("shaky") is not None else -1
        except (TypeError, ValueError):
            shaky = -1
        if unsure < -1 or unsure > n:
            unsure = -1
        if shaky < -1 or shaky > n:
            shaky = -1
        # 假题里的态度：上限是假题总道数（12），越界当没带
        try:
            neg_total = int(p.get("neg") or 0)
        except (TypeError, ValueError):
            neg_total = 0
        try:
            neglow = int(p.get("neglow")) if p.get("neglow") is not None else -1
        except (TypeError, ValueError):
            neglow = -1
        try:
            negmid = int(p.get("negmid")) if p.get("negmid") is not None else -1
        except (TypeError, ValueError):
            negmid = -1
        if neglow < -1 or (neg_total and neglow > neg_total):
            neglow = -1
        if negmid < -1 or (neg_total and negmid > neg_total):
            negmid = -1
        # 2026-12-11（21aw）：门限口径只认三个值，别的当没带（''）——不让随便一个字符串上榜。
        gate = str(p.get("gate") or "").strip().lower()
        if gate not in ("new", "old", "custom"):
            gate = ""
        bands = p.get("bands") if isinstance(p.get("bands"), dict) else {}

        with DB_LOCK:
            c = conn()
            try:
                shown = display_name(gh, name)
                old = c.execute(
                    "SELECT id, at1, at3, unsure, neglow, gate FROM scores "
                    "WHERE ver=? AND fp=? AND COALESCE(NULLIF(gh,''), name)=? "
                    "ORDER BY at1 DESC, at3 DESC, ts DESC LIMIT 1", (ver, fp, shown)
                ).fetchone()
                at3 = float(p.get("at3") or 0)
                keep_old = False
                if old:
                    if old["at1"] > at1:
                        keep_old = True
                    elif old["at1"] == at1:
                        if old["at3"] > at3:
                            keep_old = True
                        elif old["at3"] == at3:
                            # 同分同档：老那条要是缺「自曝没把握」，这次带了就收下这次（补一列，不改分）
                            old_uns = -1 if old["unsure"] is None else int(old["unsure"])
                            old_nl = -1 if old["neglow"] is None else int(old["neglow"])
                            # 补列规则：老行缺哪项、新行带哪项，就补进老行（就地改，不改分、不加行）
                            # 2026-12-11（21ar）：原来的做法是「再插一行」，同一秒内连传两次会
                            # 找不到刚插的那行 → 重复堆积。改成 UPDATE 老行，彻底不产生重复。
                            old_gate = (old["gate"] or "").strip() if "gate" in old.keys() else ""
                            fill = ((unsure >= 0 and old_uns < 0) or (neglow >= 0 and old_nl < 0)
                                    or (bool(gate) and not old_gate))
                            if fill:
                                c.execute(
                                    "UPDATE scores SET "
                                    " unsure=CASE WHEN ?>=0 AND (unsure IS NULL OR unsure<0) THEN ? ELSE unsure END,"
                                    " shaky =CASE WHEN ?>=0 AND (shaky  IS NULL OR shaky <0) THEN ? ELSE shaky  END,"
                                    " neglow=CASE WHEN ?>=0 AND (neglow IS NULL OR neglow<0) THEN ? ELSE neglow END,"
                                    " negmid=CASE WHEN ?>=0 AND (negmid IS NULL OR negmid<0) THEN ? ELSE negmid END,"
                                    " gate  =CASE WHEN ?<>'' AND (gate IS NULL OR gate='') THEN ? ELSE gate END "
                                    "WHERE id=?",
                                    (unsure, unsure, shaky, shaky, neglow, neglow,
                                     negmid, negmid, gate, gate, old["id"])
                                )
                                c.commit()
                                r, total = rank_of(c, name, gh, ver, fp)
                                return self._json(200, {"ok": True, "kept": "old", "filled": True,
                                                        "rank": r, "total": total, "shown": shown})
                            # 同分同档、口径不一样（比如把库里门限改了又重跑）：分数不动，只把尺子标签
                            # 换成最新这次上传的 —— 标签跟人走，不然升级过的库永远顶着「老门限」。
                            if gate and old_gate and old_gate != gate:
                                c.execute("UPDATE scores SET gate=? WHERE id=?", (gate, old["id"]))
                                c.commit()
                                r, total = rank_of(c, name, gh, ver, fp)
                                return self._json(200, {"ok": True, "kept": "old", "gate_updated": True,
                                                        "rank": r, "total": total, "shown": shown})
                            keep_old = True
                if keep_old:
                    r, total = rank_of(c, name, gh, ver, fp)
                    return self._json(200, {"ok": True, "kept": "old", "rank": r, "total": total,
                                            "shown": shown})
                c.execute(
                    "INSERT INTO scores (name,gh,ver,fp,at1,hit,n,at3,neg,negans,bands,page,note,lib,runs,med,spread,ts,unsure,shaky,neglow,negmid,gate) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (name, gh, ver, fp, at1, hit, n, at3,
                     int(p.get("neg") or 0), int(p.get("negans") or 0),
                     json.dumps(bands, ensure_ascii=False), page, note, lib,
                     runs, round(med, 1), round(spread, 1), ts, unsure, shaky, neglow, negmid, gate)
                )
                c.commit()
                r, total = rank_of(c, name, gh, ver, fp)
                return self._json(200, {"ok": True, "rank": r, "total": total, "shown": shown})
            finally:
                c.close()

    def log_message(self, fmt, *args):
        print("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), fmt % args))


def main():
    global DB_PATH, EXPECTED_FP, Q_COUNT, ADMIN_TOKEN, ALLOWED_ORIGINS
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1",
                    help="绑哪个地址。默认只听本机；要让局域网别的机器提交，显式 --host 0.0.0.0")
    ap.add_argument("--port", type=int, default=7791)
    ap.add_argument("--db", default="scores.db")
    ap.add_argument("--questions", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "v2"),
                    help="放 questions.jsonl 和 questions_absent.jsonl 的目录")
    ap.add_argument("--no-fp-check", action="store_true", help="关掉指纹校验（只在内网自测时用）")
    ap.add_argument("--admin-token", default=os.environ.get("MNEMO_BENCH_ADMIN", ""),
                    help="给了才开 DELETE /score 删除接口；也读环境变量 MNEMO_BENCH_ADMIN")
    ap.add_argument("--allow-origin", action="append", default=None, metavar="ORIGIN",
                    help="允许跨站提交的 Origin，可重复给。默认只放 file:// 页面（Origin: null）"
                         "和本机 127.0.0.1/localhost。要全放开，显式写 --allow-origin '*'")
    a = ap.parse_args()

    ADMIN_TOKEN = a.admin_token or ""
    if a.allow_origin:
        ALLOWED_ORIGINS = {x.strip() for x in a.allow_origin if x.strip()}
    else:
        ALLOWED_ORIGINS = {"null",
                           "http://127.0.0.1:%d" % a.port,
                           "http://localhost:%d" % a.port}
    print("允许跨站提交的 Origin：" + ", ".join(sorted(ALLOWED_ORIGINS)))
    DB_PATH = os.path.abspath(a.db)
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)

    if a.no_fp_check:
        EXPECTED_FP, Q_COUNT = "", 0
        print("!! 指纹校验已关闭，谁都能传任意分。只在内网自测时这么干。")
    else:
        try:
            EXPECTED_FP, Q_COUNT = fingerprint(os.path.abspath(a.questions))
            print("题库指纹 %s（%d 道题）来自 %s" % (EXPECTED_FP, Q_COUNT, os.path.abspath(a.questions)))
        except FileNotFoundError as e:
            print("算不出题库指纹：找不到 %s" % e.filename)
            print("要么用 --questions 指到 v2 目录，要么 --no-fp-check 强开（不建议）。")
            sys.exit(2)

    c = conn()
    c.executescript(SCHEMA)
    # 老库没有 gh 列就补上（已经有数据也不用重建）
    cols = [r[1] for r in c.execute("PRAGMA table_info(scores)").fetchall()]
    if "gh" not in cols:
        c.execute("ALTER TABLE scores ADD COLUMN gh TEXT DEFAULT ''")
        print("给老库补了一列 gh")
    for col, sql in MIGRATIONS:
        if col not in cols:
            c.execute(sql)
            print("给老库补了一列 " + col)
    c.commit()
    c.close()

    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print("collect server on http://%s:%d  db=%s" % (a.host, a.port, DB_PATH))
    print("页面 head 里的 MB_UPLOAD_BASE 要指到这里（别忘了是 7791，不是 7790）")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")


if __name__ == "__main__":
    main()

