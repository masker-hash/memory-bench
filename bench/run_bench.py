#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mnemo-bench：一套脱敏题库 + 一支独立评测脚本。

它回答一个问题：**给一台记忆库 80 条真实感的生活记忆，用户用大白话提问时，
正确的那条能不能排到前面？**

三件事必须做到，否则数字会骗人：
  1. 题库与"被测系统"解耦——同一套题可以量 mnemo，也可以量任何实现了
     `POST /v1/search` 的检索服务（`--backend http`）。
  2. 题目按"失败原因"分档（见 questions.jsonl 的 band），只报一个总分等于什么都没说。
  3. 自带两个离线的参考基线（词面 / 向量），先知道地板在哪，再谈你的系统值不值。

用法：
  python run_bench.py                      # 跑三个离线基线，出表
  python run_bench.py --backend hybrid --top 5
  python run_bench.py --backend http --base-url http://127.0.0.1:7788 --token XXX
  python run_bench.py --check              # 只做题库自检（id 唯一、金标存在、分档齐全）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))


def _data(*names):
    """先找 v2/ 里的新题库，没有再退回同目录的老文件（v2 是发版口径）。"""
    for n in names:
        p = os.path.join(HERE, n)
        if os.path.exists(p):
            return p
    return os.path.join(HERE, names[-1])


CORPUS = _data(os.path.join('v2', 'corpus.jsonl'), 'corpus.jsonl')
QUESTIONS = _data(os.path.join('v2', 'questions.jsonl'), 'questions.jsonl')
BANDS = ['fact', 'alias', 'hard', 'superseded', 'scope', 'pref', 'event',
         'time', 'multi', 'longdoc', 'count', 'expire', 'conflict']
ABSENT = _data(os.path.join('v2', 'questions_absent.jsonl'), 'questions_absent.jsonl')

# 0.30 补的 4 道 + 轮换换进的 16 道，共 20 道。「老口径 62」= 82 道删掉这 20 道，和网页、判分器同一套规则。
# 0.45 补的 8 道（跨条聚合 + 时间指认各 4 道）：90 = 82 + 8；104 = 90 + 14 道假题。
NEW90_IDS = {'M09', 'M10', 'M11', 'M12', 'T11', 'T12', 'T13', 'T14'}
NEW_IDS = {'LD05', 'LD06', 'CF03', 'CF04',
           'HO03', 'HO04', 'HO06', 'HO07', 'HO08', 'HO10', 'HO11', 'HO12',
           'HO14', 'HO15', 'HO17', 'HO18', 'HO19', 'HO23', 'HO24', 'HO26'}
BAND_ORDER = ['fact', 'alias', 'hard', 'superseded', 'scope', 'pref', 'event',
              'time', 'multi', 'longdoc', 'conflict']


def pick_qset(questions, qset):
    """按网页同一套规则挑这一轮要问哪几道（12 快测 / 62 内部老口径 / 82 真题 / 96 全量）。

    原来 --set 不认识时静默掉进 12 题快测，跑出来像"整个题库只有 12 道对 3 道"，
    0.51 补题时被这个坑骗过一次（--set 99 跑出 12 题）。现在只认明确的值：
    12 / 62 / 82 / 96 / 90 / 104，外加"正好等于当前题库题数"——补题试跑不用再改白名单。
    """
    n = len(questions)
    if qset == n:                      # 补题后的任意题量：等于库容量就是全量
        return questions
    if qset in (90, 104):
        if qset < n:
            raise SystemExit('--set %d 小于题库现有 %d 道，会少问题；要全量请用 --set %d'
                             % (qset, n, n))
        return questions
    if qset in (82, 96):
        return [q for q in questions if q['id'] not in NEW90_IDS]
    if qset == 62:
        return [q for q in questions if q['id'] not in NEW_IDS and q['id'] not in NEW90_IDS]
    if qset != 12:
        raise SystemExit('--set %d 不认识：可选 12 / 62 / 82 / 96 / 90 / 104，'
                         '或正好等于题库题数（当前 %d 道）' % (qset, n))
    by_band = {}
    for q in questions:
        by_band.setdefault(q.get('band') or '?', []).append(q['id'])
    order = [b for b in BAND_ORDER if by_band.get(b)]
    ids = [by_band[b][0] for b in order]
    for i in range(1, 6):
        if len(ids) >= 12:
            break
        for b in order:
            if len(ids) >= 12:
                break
            if i < len(by_band[b]):
                ids.append(by_band[b][i])
    keep = set(ids[:12])
    return [q for q in questions if q['id'] in keep]


# ---------------------------------------------------------------- 题库读写 / 自检
def load_jsonl(path):
    out = []
    with open(path, encoding='utf-8') as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError as e:
                raise SystemExit('%s 第 %d 行不是合法 JSON：%s' % (os.path.basename(path), n, e))
    return out


def check(corpus, questions):
    errs, warns = [], []
    cid = [d['id'] for d in corpus]
    if len(cid) != len(set(cid)):
        dup = sorted({x for x in cid if cid.count(x) > 1})
        errs.append('语料 id 重复：%s' % ', '.join(dup))
    qid = [q['id'] for q in questions]
    if len(qid) != len(set(qid)):
        dup = sorted({x for x in qid if qid.count(x) > 1})
        errs.append('题号重复：%s' % ', '.join(dup))
    have = set(cid)
    for q in questions:
        if q.get('band') not in BANDS:
            errs.append('%s 的 band 不认识：%s' % (q['id'], q.get('band')))
        golds = q.get('gold') or []
        if not golds:
            errs.append('%s 没有金标' % q['id'])
        for g in golds:
            if g not in have:
                errs.append('%s 的金标 %s 不在语料里' % (q['id'], g))
    cnt = {b: sum(1 for q in questions if q.get('band') == b) for b in BANDS}
    for b, n in cnt.items():
        if n == 0:
            warns.append('分档 %s 一道题都没有' % b)
        elif n < 5:
            warns.append('分档 %s 只有 %d 题，数字不稳' % (b, n))
    return errs, warns, cnt


# ---------------------------------------------------------------- 离线检索基线
_PUNCT = re.compile(r'[\s，。、；：？！“”‘’（）()《》【】…—·,.;:?!"\'\-]+')
_CJK = re.compile(r'[\u4e00-\u9fff]')
# 极简停用：只有语气词和疑问词，不含任何领域词（不针对题库调，换了题材照样成立）
_PARTICLE = re.compile(r'[了吗呢吧啊呀哦嘛哈]')
STOP = {'什么', '怎么', '哪个', '哪些', '多少', '多大', '多久', '多长', '几号', '几点',
        '时候', '现在', '一个', '这个', '那个', '我们', '你们', '他们', '可以', '需要'}


def terms(text):
    """中文按字符二元组切 + 单字兜底，英文/数字按词切。

    只切二元组会漏掉「猫」「车」这种单字核心词（问「猫多大了」时，库里写的是
    「养了一只猫」——「猫」不在任何二元组里，整题就永远搜不到）。所以单字也进索引，
    只是在打分时按 UNI_W 降权。不需要任何词典。
    """
    text = _PUNCT.sub(' ', text.lower())
    out = []
    for chunk in text.split():
        if _CJK.search(chunk):
            chunk = _PARTICLE.sub('', chunk)
            chars = list(chunk)
            out.extend(chars)
            out.extend(''.join(chars[i:i + 2]) for i in range(len(chars) - 1))
        else:
            out.append(chunk)
    return [t for t in out if t and t not in STOP]


UNI_W = 0.35  # 单字权重：给「猫」「车」这类词留活口，又不让它压过二元组


def tw(token):
    return UNI_W if len(token) == 1 and _CJK.match(token) else 1.0


class BM25:
    """词面基线。中文口语查询上它其实很强——它输的正是"换个说法就问不到"。"""
    k1, b = 1.2, 0.75

    def __init__(self, docs):
        self.docs = docs
        self.tfs = [self._tf(terms(d['title'] + ' ' + d['content'])) for d in docs]
        self.len = [sum(t.values()) for t in self.tfs]
        self.avg = sum(self.len) / max(1, len(self.len))
        df = {}
        for tf in self.tfs:
            for t in tf:
                df[t] = df.get(t, 0) + 1
        N = len(docs)
        self.idf = {t: math.log(1 + (N - v + 0.5) / (v + 0.5)) for t, v in df.items()}

    @staticmethod
    def _tf(ts):
        d = {}
        for t in ts:
            d[t] = d.get(t, 0) + 1
        return d

    def rank(self, query):
        qt = terms(query)
        scores = []
        for i, tf in enumerate(self.tfs):
            s = 0.0
            for t in qt:
                if t not in tf:
                    continue
                f = tf[t]
                s += tw(t) * self.idf.get(t, 0) * f * (self.k1 + 1) / (
                    f + self.k1 * (1 - self.b + self.b * self.len[i] / (self.avg or 1)))
            scores.append(s)
        return scores


class Vec:
    """向量基线（有意的简化版）：字符二元组的 tf-idf 哈希到固定维度后做余弦。

    它模拟"纯向量、只看语义相近"的那类系统：同主题的长文天然更容易蹭到分，
    而一句精确但用词不同的短答案容易沉下去。这不是 mnemo 的向量，别拿来对比绝对值。
    """
    def __init__(self, docs, dim=16384):
        # 维度给够，让哈希碰撞少到可以忽略——否则「向量基线」测的其实是碰撞率，
        # 我这边实测：4096 维时它和词面基线一模一样，16384 维才露出它自己的问题。
        self.dim = dim
        df = {}
        tfs = []
        for d in docs:
            tf = BM25._tf(terms(d['title'] + ' ' + d['content']))
            tfs.append(tf)
            for t in tf:
                df[t] = df.get(t, 0) + 1
        N = len(docs)
        self.idf = {t: math.log(1 + N / (1 + v)) for t, v in df.items()}
        self.vecs = [self._vec(tf) for tf in tfs]

    def _hash(self, t):
        # FNV-1a 32 位：和网页版用同一个哈希，两个版本的分档数才对得上。
        # （用 md5 也行，但浏览器里得再塞一份 md5，不值。）
        h = 2166136261
        for b in t.encode('utf-8'):
            h = ((h ^ b) * 16777619) & 0xFFFFFFFF
        return h % self.dim

    def _vec(self, tf):
        v = [0.0] * self.dim
        for t, f in tf.items():
            v[self._hash(t)] += tw(t) * (1 + math.log(f)) * self.idf.get(t, 1.0)
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def rank(self, query):
        qv = self._vec(BM25._tf(terms(query)))
        return [sum(a * b for a, b in zip(qv, dv)) for dv in self.vecs]


def rrf(*rankings, k=60):
    """倒数排名融合：只看名次不看分数，所以两个基线的量纲不用对齐。"""
    scores = [0.0] * len(rankings[0])
    for sc in rankings:
        order = sorted(range(len(sc)), key=lambda i: -sc[i])
        for r, i in enumerate(order, 1):
            scores[i] += 1.0 / (k + r)
    return scores


def title_boost(query, docs, scores):
    """标题覆盖加成：标题里真出现了问句的词，说明这条是"讲这件事"而不只是"提到这件事"。"""
    qt = set(terms(query))
    out = []
    for d, s in zip(docs, scores):
        tt = set(terms(d['title']))
        cov = len(qt & tt) / max(1, len(qt))
        out.append(s * (1 + 0.6 * cov))
    return out


# ---------------------------------------------------------------- 评测
def evaluate(rank_fn, corpus, questions, k=5, top_show=0):
    idx = {d['id']: i for i, d in enumerate(corpus)}
    rows, lat = [], []
    for q in questions:
        t0 = time.perf_counter()
        scores = rank_fn(q['q'])
        ms = (time.perf_counter() - t0) * 1000
        lat.append(ms)
        order = sorted(range(len(scores)), key=lambda i: -scores[i])[:k]
        ids = [corpus[i]['id'] for i in order]
        golds = q['gold']
        rank = 99
        for g in golds:
            if g in ids:
                rank = min(rank, ids.index(g) + 1)
        rows.append({'id': q['id'], 'band': q['band'], 'q': q['q'], 'rank': rank,
                     'top': ids[:5], 'gold': golds})
    return rows, lat


def summarize(rows, lat, absent_mode='search'):
    # 假题不进真题的分子分母（否则 14 道假题会把 @1 抬起来，判分器那边也不这么算）。
    real = [r for r in rows if r['band'] != 'absent']
    fake = [r for r in rows if r['band'] == 'absent']
    n = len(real)
    hit = lambda k: sum(1 for r in real if r['rank'] <= k)
    mrr = sum(1.0 / r['rank'] if r['rank'] <= 5 else 0.0 for r in real) / max(1, n)
    bands = {}
    for b in BANDS:
        sub = [r for r in rows if r['band'] == b]
        if not sub:
            continue
        bands[b] = {'n': len(sub),
                    'hit1': sum(1 for r in sub if r['rank'] == 1),
                    'hit3': sum(1 for r in sub if r['rank'] <= 3),
                    'rate1': round(sum(1 for r in sub if r['rank'] == 1) / len(sub), 3)}
    lat_sorted = sorted(lat)
    return {'n': n,
            'hit@1': hit(1), 'hit@3': hit(3), 'hit@5': hit(5),
            'rate@1': round(hit(1) / n, 3), 'rate@3': round(hit(3) / n, 3),
            'rate@5': round(hit(5) / n, 3),
            'mrr@5': round(mrr, 3),
            'p50_ms': round(lat_sorted[len(lat_sorted) // 2], 2) if lat_sorted else None,
            'p90_ms': round(lat_sorted[int(len(lat_sorted) * 0.9)], 2) if lat_sorted else None,
            'bands': bands,
            # 拒答有两种说法：inject 档看 count==0（记成 rank 1），search 档看库自己标的 lvl=2。
            # 2026-12-12：search 档原来一律算 0，把「它自己知道没有」也记成了没拒答。
            'absent': {'n': len(fake),
                       'rejected': sum(1 for r in fake
                                       if r['rank'] == 1 or int(r.get('lvl') or 0) >= 2),
                       'low': sum(1 for r in fake if int(r.get('lvl') or 0) >= 2),
                       'mode': absent_mode},
            'rows_n': len(rows)}


def fmt_table(res_by_backend):
    head = '%-10s %6s %6s %6s %6s %7s %8s' % ('backend', '@1', '@3', '@5', 'MRR', 'p50ms', '最差档')
    lines = [head, '-' * len(head)]
    for name, r in res_by_backend.items():
        worst = min(r['bands'].items(), key=lambda kv: kv[1]['rate1']) if r['bands'] else ('-', {})
        lines.append('%-10s %5.1f%% %5.1f%% %5.1f%% %6.3f %7.2f  %s(%.0f%%)' % (
            name, r['rate@1'] * 100, r['rate@3'] * 100, r['rate@5'] * 100, r['mrr@5'],
            r['p50_ms'] or 0, worst[0], (worst[1].get('rate1') or 0) * 100))
    return '\n'.join(lines)


def fmt_bands(res_by_backend):
    lines = ['分档 pass@1（括号内为题数）：', '']
    head = '%-10s' % 'backend' + ''.join('%12s' % b for b in BANDS)
    lines += [head, '-' * len(head)]
    for name, r in res_by_backend.items():
        cells = []
        for b in BANDS:
            d = r['bands'].get(b)
            cells.append('%11s' % ('%.0f%%(%d)' % (d['rate1'] * 100, d['n'])) if d else '%12s' % '-')
        lines.append('%-10s' % name + ''.join(cells))
    return '\n'.join(lines)


# ---------------------------------------------------------------- HTTP 后端
def http_json(url, payload, token, timeout=30, method='POST'):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header('Content-Type', 'application/json; charset=utf-8')
    if token:
        req.add_header('Authorization', 'Bearer ' + token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        raise SystemExit('%s 返回 %s：%s' % (url, e.code, e.read()[:300].decode('utf-8', 'replace')))
    except urllib.error.URLError as e:
        raise SystemExit('连不上 %s（%s）。先确认服务在跑，再看 --base-url 和 --token。' % (url, e.reason))


def _pick_id(obj):
    if not isinstance(obj, dict):
        return None
    for k in ('id', 'memory_id', 'mem_id'):
        if obj.get(k):
            return obj[k]
    for k in ('data', 'memory', 'result', 'item'):
        got = _pick_id(obj.get(k))
        if got:
            return got
    return None


def _pick_results(obj):
    if isinstance(obj, list):
        return obj
    if not isinstance(obj, dict):
        return []
    for k in ('results', 'items', 'hits', 'matches', 'data'):
        v = obj.get(k)
        if isinstance(v, list):
            return v
        if isinstance(v, dict):
            got = _pick_results(v)
            if got:
                return got
    return []


def http_backend(base, token, corpus, questions, k, quiet=False, absent=None, absent_mode='search',
                 mapping=None):
    base = base.rstrip('/')
    t0 = time.time()
    if mapping is None:
        mapping = {}
        for i, d in enumerate(corpus, 1):
            body = {'title': d['title'], 'content': d['content'],
                    'kind': d.get('kind', 'fact'), 'scope': 'bench',
                    'tags': ['bench-%s' % d['id']]}
            try:
                r = http_json(base + '/v1/memories', body, token)
            except SystemExit:
                raise SystemExit('写入语料 %s 时失败（见上面那条）。换个空库再试，别往生产库灌测试数据。' % d['id'])
            mid = _pick_id(r)
            if not mid:
                raise SystemExit('写入 %s 后没拿到 id，返回是：%s' % (d['id'], json.dumps(r, ensure_ascii=False)[:200]))
            mapping[d['id']] = mid
            if not quiet and i % 20 == 0:
                print('  已写入 %d/%d' % (i, len(corpus)), file=sys.stderr)
        if not quiet:
            print('  写入完成，用时 %.1fs' % (time.time() - t0), file=sys.stderr)
    else:
        # --repeat 时：只写一遍，之后每遍只问。重复写入会把语料灌成 N 份，分数就不真了。
        if not quiet:
            print('  语料已写过一遍（干跑），这一遍只问不写', file=sys.stderr)

    def _get_ids(r):
        """取 id 列表，另外捞一条「库自己承不承认没有」：第一条带 lvl=2，或整体 confident=false。

        2026-12-12（0.30）：假题这一维要能判，就得让库自己说话。响应里没有这个信号时返回 0，
        不替它猜 —— 猜出来的拒答率没有意义。
        """
        got, lvl = [], 0
        for n, it in enumerate(_pick_results(r)):
            mid = _pick_id(it) if isinstance(it, dict) and _pick_id(it) else it
            got.append(mid)
            if n == 0 and isinstance(it, dict):
                try:
                    if int(it.get('lvl') or 0) >= 2:
                        lvl = 2
                except Exception:
                    pass
        if not lvl and got:
            try:
                if (r or {}).get('confident') is False:
                    lvl = 2
            except Exception:
                pass
        return got, lvl

    def inject_ask(query, n=3, floor=0.12):
        """问 /v1/inject：库里没有相关条目时它会自己给 count=0，那才算拒答。"""
        qq = urllib.parse.quote(query)
        url = base + '/v1/inject?q=' + qq + '&n=%d&floor=%s&chars=900&scope=bench' % (n, floor)
        try:
            req = urllib.request.Request(url, headers={'Accept': 'application/json'})
            if token:
                req.add_header('Authorization', 'Bearer %s' % token)
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode('utf-8', 'replace')) or {}
        except Exception as e:
            return {'count': 0, 'reason': 'inject 调用失败：%s' % e}

    def rank_fn(query):
        # 各家检索接口写法不一样，按最常见往下试，第一个有结果的就用：
        # ① GET ?q=&k=&scope=bench  ② GET ?q=&k=（有的库把 bench 排除在不限域之外，
        # 有的库不认识 scope，①空②才有）③ POST 带 body（只吃 POST 的库）
        qq = urllib.parse.quote(query)
        tries = [
            ('GET',  base + '/v1/search?q=' + qq + '&k=%d&scope=bench' % k, None),
            ('GET',  base + '/v1/search?q=' + qq + '&k=%d' % k, None),
            ('POST', base + '/v1/search', {'query': query, 'k': k, 'scope': 'bench'}),
            ('POST', base + '/v1/search', {'query': query, 'k': k}),
        ]
        errors = []
        for method, url, body in tries:
            try:
                got, lvl = _get_ids(http_json(url, body, token, method=method))
            except SystemExit as e:
                errors.append(str(e))
                continue
            if got:
                return got, lvl
        if len(errors) == len(tries):
            raise SystemExit('四种问法都被拒了，最后一条：' + errors[-1])
        return [], 0  # 都连通了，库就是没返回条目 —— 算没命中，不报错

    rows, lat = [], []
    back = {mapping[c]: c for c in mapping}
    for q in questions:
        t = time.perf_counter()
        ids, lvl = rank_fn(q['q'])
        lat.append((time.perf_counter() - t) * 1000)
        ids = [back.get(x, x) for x in ids][:k]
        rank = 99
        for g in q['gold']:
            if g in ids:
                rank = min(rank, ids.index(g) + 1)
        rows.append({'id': q['id'], 'band': q['band'], 'q': q['q'], 'rank': rank,
                     'top': ids[:5], 'gold': q['gold'], 'lvl': lvl})
    # 假题：库里根本没有的信息。
    # 2026-12-12（0.30）：这一维的判法必须跟接口一起说清 ——
    #   search 档：只记「给没给条目」。search 天生返回前 k 条，给条目是接口性质，不是答错；
    #   inject 档：问 /v1/inject（带 scope 与 floor），它自己说 count==0 才算拒答；
    #   off    档：这条接口测不了，一行不记，报告里写「接口不测」，不给假的 0/14。
    for q in (absent or []):
        t = time.perf_counter()
        if absent_mode == 'inject':
            j = inject_ask(q['q'])
            lat.append((time.perf_counter() - t) * 1000)
            rej = (j.get('count') or 0) == 0
            # 2026-12-12：给了条目就把条目记下来（映射回题库里的语料 id）。
            # 原来这里写死 top=[]，结果文件里「没拒答」和「拒答」看起来一样，
            # 判分器只能按空数组报表，把「回了 14 条」误读成「14 道真拒答」。
            ids = []
            for it in (j.get('items') or []):
                mid = it.get('id') if isinstance(it, dict) else it
                if mid:
                    ids.append(back.get(mid, mid))
            rows.append({'id': q['id'], 'band': 'absent', 'q': q['q'], 'mode': 'inject',
                         'rank': (1 if rej else 99), 'top': ids[:5], 'gold': [],
                         'count': (j.get('count') or 0),
                         'reason': str(j.get('reason') or '')[:60]})
            continue
        ids, lvl = rank_fn(q['q'])
        lat.append((time.perf_counter() - t) * 1000)
        ids = [back.get(x, x) for x in ids][:k]
        rows.append({'id': q['id'], 'band': 'absent', 'q': q['q'], 'mode': 'search',
                     'rank': 99, 'top': ids[:5], 'gold': [], 'lvl': lvl})
    return rows, lat, mapping


# ---------------------------------------------------------------- 跑几遍，取中位
def merge_runs(all_res, all_detail, repeat):
    """把 N 遍的结果合成一份「中位 + 区间」。

    为什么必须这么做：同一配置连跑六次，第一名命中在 72.0–74.4 之间晃 2.4 点，
    抖动全在六道边界题上（A05、CF02、H04、LD02、M01、S04）。报最好那一次等于挑数，
    因为读者无从知道下一次会掉到哪。中位数与区间一起报，才是这套题能对外的口径。
    """
    keys = ('rate@1', 'rate@3', 'rate@5', 'mrr@5', 'p50ms')
    med = {}
    for name in list(all_res[0].keys()):
        runs = [r[name] for r in all_res]
        m = {'range': {}}

        def pick(vs):
            s = sorted(vs)
            n = len(s)
            return s[n // 2] if n % 2 else round((s[n // 2 - 1] + s[n // 2]) / 2.0, 3)
        for k in keys:
            if k not in runs[0]:
                continue
            vals = [x[k] for x in runs]
            m[k] = pick(vals)
            m['range'][k] = [min(vals), max(vals)]
        # 命中数也留中位，报告里两个数对得上
        for k in ('hit@1', 'hit@3', 'hit@5', 'n', 'hit@1_absent', 'n_absent', 'reject', 'soft'):
            if k in runs[0]:
                vals = [x[k] for x in runs]
                m[k] = sorted(vals)[len(vals) // 2]
        # 分档与假题这两块也要合成，否则汇总表取「最差档」时会拿不到 bands
        m['bands'] = {}
        for b in (runs[0].get('bands') or {}):
            vals1 = [r['bands'][b]['rate1'] for r in runs if b in r.get('bands', {})]
            m['bands'][b] = {'n': runs[0]['bands'][b]['n'],
                             'rate1': pick(vals1) if vals1 else runs[0]['bands'][b]['rate1'],
                             'hit1': sorted([r['bands'][b]['hit1'] for r in runs if b in r.get('bands', {})])[len(runs) // 2],
                             'hit3': sorted([r['bands'][b]['hit3'] for r in runs if b in r.get('bands', {})])[len(runs) // 2]}
        if 'absent' in runs[0]:
            m['absent'] = dict(runs[0]['absent'])
            m['absent']['rejected'] = sorted([r['absent']['rejected'] for r in runs])[len(runs) // 2]
            m['absent']['low'] = sorted([r['absent']['low'] for r in runs])[len(runs) // 2]
        m['p50ms'] = m.pop('p50ms', None)
        m['p50_ms'] = sorted([r['p50_ms'] for r in runs if r.get('p50_ms')])[len(runs) // 2] if runs[0].get('p50_ms') else None
        m['repeat'] = repeat
        med[name] = m
    # 逐题名次取中位：边界题会显示它真实的稳定位置
    detail = {}
    for name in all_detail[0].keys():
        rows = []
        for i in range(len(all_detail[0][name])):
            ranks = [d[name][i]['rank'] for d in all_detail]
            s = sorted(ranks)
            rk = s[len(s) // 2] if len(s) % 2 else int(round((s[len(s) // 2 - 1] + s[len(s) // 2]) / 2.0 + 1e-9))
            row = dict(all_detail[0][name][i])
            row['rank'] = rk
            row['rank_runs'] = ranks
            rows.append(row)
        detail[name] = rows
    return med, detail


def fmt_repeat(res):
    """一行说清：每一遍各是多少、中位是多少、区间多宽。"""
    lines = []
    for name, r in res.items():
        if r.get('repeat', 1) < 2:
            continue
        for k, lab in (('rate@1', '第一名'), ('rate@3', '前三条'), ('rate@5', '前五条')):
            if k not in r:
                continue
            rg = (r.get('range') or {}).get(k) or [r[k], r[k]]
            lines.append('%s %s：中位 %.1f%%（区间 %.1f–%.1f，%d 遍）' % (
                name, lab, r[k] * 100, rg[0] * 100, rg[1] * 100, r['repeat']))
    return '\n'.join(lines)


# ---------------------------------------------------------------- 不带服务器也能打分
def load_results(path):
    """读「我系统的答案」：JSON（{题号: [id...]}）或 CSV（题号,id,id,...）都行。

    这条路是给不想写 HTTP 服务的人用的：你在自己那边把每道题的前 k 条 id 导出来，
    丢进来就能出分档表。格式越土越好，Excel 另存 CSV 也算。
    """
    txt = open(path, encoding='utf-8-sig').read().strip()
    out = {}
    if txt.startswith('{') or txt.startswith('['):
        data = json.loads(txt)
        if isinstance(data, list):
            for row in data:
                out[str(row['id'])] = [str(x) for x in (row.get('top') or row.get('ids') or [])]
        else:
            for k, v in data.items():
                if isinstance(v, dict):
                    v = v.get('top') or v.get('ids') or []
                out[str(k)] = [str(x) for x in v]
        return out
    for line in txt.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        parts = [p.strip().strip('"') for p in line.split(',')]
        parts = [p for p in parts if p]
        if len(parts) >= 2:
            out[parts[0]] = parts[1:]
    if not out:
        raise SystemExit('%s 里没读到任何结果。格式见 AGENT.md 第 7 节「交回什么」。' % path)
    return out


def external_backend(answers, questions, k):
    """把外部给的答案当名次序直接算分。没答的题按 99 名记，不偷偷跳过。"""
    rows, lat = [], []
    for q in questions:
        ids = [x for x in (answers.get(q['id']) or [])][:k]
        rank = 99
        for g in q['gold']:
            if g in ids:
                rank = min(rank, ids.index(g) + 1)
        rows.append({'id': q['id'], 'band': q['band'], 'q': q['q'], 'rank': rank,
                     'top': ids[:5], 'gold': q['gold']})
        lat.append(0.0)
    missing = [q['id'] for q in questions if q['id'] not in answers]
    if missing:
        print('注意：%d 道题没在你的结果里（按未命中算）：%s%s' % (
            len(missing), '、'.join(missing[:6]), ' …' if len(missing) > 6 else ''),
            file=sys.stderr)
    return rows, lat


def _ids_from_stdout(s):
    """从一条命令的输出里抠 id：先按 JSON 解，解不动就按行/空格取「像 id 的串」。"""
    s = (s or '').strip()
    if s[:1] in '[{':
        try:
            data = json.loads(s)
            got = []
            for it in _pick_results(data):
                got.append(_pick_id(it) if isinstance(it, dict) else str(it))
            return [g for g in got if g]
        except Exception:
            pass
    got = []
    for line in s.splitlines():
        line = line.strip()
        if not line:
            continue
        if line[:1] in '[{':
            try:
                data = json.loads(line)
                for it in _pick_results(data):
                    got.append(_pick_id(it) if isinstance(it, dict) else str(it))
                continue
            except Exception:
                pass
        got.append(line.split()[0])
    return [g for g in got if g]


def cmd_backend(cmd, questions, k):
    """给「有 CLI、没 HTTP」的系统用：把问句塞进 {q} 跑一条命令，从 stdout 里取 id。

    例：--cmd 'mytool search --json "{q}"'
    """
    rows, lat = [], []
    for q in questions:
        line = cmd.replace('{q}', q['q'])
        t = time.perf_counter()
        try:
            r = subprocess.run(line, shell=True, capture_output=True, text=True,
                               encoding='utf-8', errors='replace', timeout=60)
        except subprocess.TimeoutExpired:
            raise SystemExit('命令 60 秒没返回，卡在这题上：%s' % line)
        lat.append((time.perf_counter() - t) * 1000)
        ids = _ids_from_stdout(r.stdout)[:k]
        if not ids and r.returncode != 0:
            print('提示：命令退出码 %s，stderr：%s' % (r.returncode, (r.stderr or '')[:200]),
                  file=sys.stderr)
        rank = 99
        for g in q['gold']:
            if g in ids:
                rank = min(rank, ids.index(g) + 1)
        rows.append({'id': q['id'], 'band': q['band'], 'q': q['q'], 'rank': rank,
                     'top': ids[:5], 'gold': q['gold']})
    return rows, lat


def corpus_fp(corpus):
    """语料写入顺序指纹：按实际写进库的行序，逐行 `id|title|content|kind|scope` 取 sha256 前 8 位。

    顺序会改分（0.26 实测：同一批 118 条、同一批 12 题，正序 @1 4/12、倒序 3/12）。
    所以它要进成绩单：两份成绩能不能并排看，先看这 8 位对不对得上。
    """
    h = hashlib.sha256()
    for d in corpus:
        line = '|'.join([d.get('id', ''), d.get('title', ''), d.get('content', ''),
                         d.get('kind', 'fact'), 'bench'])
        h.update((line + '\n').encode('utf-8'))
    return h.hexdigest()[:8]


def lib_state(base, token=''):
    """库状态指纹：同一份语料，库不一样分数就不一样，所以报分必须能说清「跑在哪份状态上」。

    2026-12-14 踩的坑：同一套 100 题、同一份语料、policy 逐项相同，隔一天复跑是 61.0%
    而不是仓里记的 65.0%，24 道题名次变了。原因在会长的派生状态——联想图（edge）、
    衰减（recency）、扩展（expand）。这三样不写进结果文件，一年后没人能解释差在哪。

    拿不到就留空，绝不挡住跑分。
    """
    out = {}
    base = (base or '').rstrip('/')
    if not base:
        return out

    def get(path):
        try:
            req = urllib.request.Request(base + path, headers={'Accept': 'application/json'})
            if token:
                req.add_header('Authorization', 'Bearer %s' % token)
            with urllib.request.urlopen(req, timeout=3) as r:
                return json.loads(r.read().decode('utf-8', 'replace'))
        except Exception:
            return None

    pol = get('/v1/policy')
    if isinstance(pol, dict) and pol:
        raw = json.dumps(pol, ensure_ascii=False, sort_keys=True).encode('utf-8')
        out['policy_fp'] = hashlib.sha256(raw).hexdigest()[:16]
        for k in ('expand.enabled', 'recency_enabled', 'query.rewrite'):
            if k in pol:
                out[k] = pol[k]
    st = get('/v1/stats')
    if isinstance(st, dict):
        if isinstance(st.get('counts'), dict) and st['counts'].get('active') is not None:
            out['active'] = st['counts']['active']
        if isinstance(st.get('edges'), dict) and st['edges']:
            out['edges'] = sum(v for v in st['edges'].values() if isinstance(v, int))
        if st.get('schema_version'):
            out['schema'] = str(st['schema_version'])
    return out

def lib_env(base, token=''):
    """只读地问一下对方库的 embedder / 向量后端。拿不到就留空，绝不让它挡住跑分。"""
    out = {}
    base = (base or '').rstrip('/')
    if not base:
        return out
    for path in ('/v1/health', '/health'):
        try:
            req = urllib.request.Request(base + path, headers={'Accept': 'application/json'})
            if token:
                req.add_header('Authorization', 'Bearer %s' % token)
            with urllib.request.urlopen(req, timeout=3) as r:
                h = json.loads(r.read().decode('utf-8', 'replace'))
            if not isinstance(h, dict):
                continue
            for src, dst in (('embed', 'embed'), ('embedding_model', 'embed'),
                             ('model', 'embed'), ('vector_backend', 'vector_backend'),
                             ('vector_store', 'vector_backend')):
                if h.get(src) and dst not in out:
                    out[dst] = str(h[src])
            if h.get('embed_quality'):
                out['embed_quality'] = str(h['embed_quality'])
            if out:
                return out
        except Exception:
            continue
    return out


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--backend', default='all',
                    choices=['all', 'lex', 'vec', 'hybrid', 'http', 'results', 'cmd'])
    ap.add_argument('--base-url', default='http://127.0.0.1:7788')
    ap.add_argument('--token', default=os.environ.get('MNEMO_TOKEN', ''))
    ap.add_argument('--results', help='--backend results 时：你的结果文件（JSON 或 CSV）')
    ap.add_argument('--cmd', help='--backend cmd 时：每条题跑一次的命令，问句用 {q} 占位')
    ap.add_argument('--k', type=int, default=8)
    ap.add_argument('--set', type=int, default=100, dest='qset',
                    help='问几道：12 快测 / 62 老口径（内部复测）/ 82 真题 / 96 连 14 道假题一起问；'
                         '默认 100（现役）。也可以是正好等于题库题数的值，补题试跑用。')
    ap.add_argument('--questions', default=None,
                    help='换一份题库文件来跑（默认 bench/v2/questions.jsonl）；补题试跑时不必改仓库白名单')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--print-config', action='store_true',
                    help='只打印这次要用的参数（题量、k、写入顺序指纹、对方的 embedder）然后退出，不写库、不跑题')
    ap.add_argument('--top', type=int, default=0, help='打印前 N 个失败题')
    ap.add_argument('--out', default=os.path.join(HERE, 'results', 'bench.json'))
    ap.add_argument('--absent-mode', default='off', choices=['off', 'search', 'inject'],
                    help='假题那 14 道怎么问：off=不测（接口测不了这一维，默认）/ search=只记给没给条目 / inject=问 /v1/inject，它自己说没有才算拒答')
    ap.add_argument('--repeat', type=int, default=1, metavar='N',
                    help='同一批题在同一个库里重问 N 遍，取中位并给区间（对外报分建议 5）。'
                         '写库只写一遍，后面几遍只问。注意：这只量「查询侧」的抖动；'
                         '要是想量「重新建库」的抖动，得每遍都清库重写（自家用 tools\\调参台.py）。')
    ap.add_argument('--quiet', action='store_true')
    a = ap.parse_args()

    corpus = load_jsonl(CORPUS)
    if a.questions and not os.path.exists(a.questions):
        raise SystemExit('--questions 指的文件不存在：%s' % a.questions)
    qs_all = load_jsonl(a.questions or QUESTIONS)   # 自检始终看全库，不受 --set 影响
    questions = pick_qset(qs_all, a.qset)
    absent = load_jsonl(ABSENT) if (a.qset >= 104 and a.absent_mode != 'off') else []
    if not a.quiet:
        print('这一轮按 --set %d 问：%d 道真题%s'
              % (a.qset, len(questions), '，外加 %d 道假题' % len(absent) if absent else ''), file=sys.stderr)
        if a.qset == 12:
            print('注：12 题快测按档序取样，只覆盖前 11 档，count / expire 两档不在内；'
                  '它看趋势，不能和全量分横比。', file=sys.stderr)
    errs, warns, cnt = check(corpus, qs_all)

    env = {'set': a.qset, 'k': a.k, 'corpus_fp': corpus_fp(corpus),
           'write_scope': 'bench', 'corpus_n': len(corpus)}
    if a.backend == 'http':
        env.update(lib_env(a.base_url, a.token))
        env['base'] = a.base_url
        # 库状态指纹：同一份语料、不同的联想图/衰减，分数会差好几道
        st = lib_state(a.base_url, a.token)
        if st:
            env['state'] = st
        # 跑之前就把退化嵌入喊出来：这一档跑出来的分只能证明「连得上」，不能拿去比
        q = str(env.get('embed_quality') or '').lower()
        if 'degraded' in q:
            print('\n[警告] 这个库的嵌入是退化档（%s）。分数会掉到 40%% 上下，只够证明连通，'
                  '别拿去跟别人比。' % env.get('embed_quality'), file=sys.stderr)
        elif not q:
            print('\n[提醒] /health 里没有 embed_quality，确认它是真向量再拿去比。', file=sys.stderr)

    if a.print_config:
        print(json.dumps(env, ensure_ascii=False, indent=1))
        print('\n复现条件就是上面这几行：同一套题量 + 同一个 k + 同一个写入顺序指纹 + 同一类 embedder。'
              '换掉任何一项，两次的分数就不能并排比。')
        return 0

    if a.check:
        print('语料 %d 条，题目 %d 道' % (len(corpus), len(qs_all)))
        print('分档：' + '，'.join('%s %d' % (b, cnt[b]) for b in BANDS))
        for w in warns:
            print('提醒：' + w)
        if errs:
            print('\n自检不通过：')
            for e in errs:
                print('  - ' + e)
            return 2
        print('自检通过。')
        return 0
    if errs:
        for e in errs:
            print('自检不通过：' + e)
        return 2

    lex, vec = BM25(corpus), Vec(corpus)

    def mk_hybrid(query):
        s1 = title_boost(query, corpus, lex.rank(query))
        s2 = title_boost(query, corpus, vec.rank(query))
        return rrf(s1, s2)

    backends = {}
    if a.backend in ('all', 'lex'):
        backends['lex'] = lambda q: lex.rank(q)
    if a.backend in ('all', 'vec'):
        backends['vec'] = lambda q: vec.rank(q)
    if a.backend in ('all', 'hybrid'):
        backends['hybrid'] = mk_hybrid

    results, detail = {}, {}
    all_res, all_detail = [], []
    repeat = max(1, a.repeat)
    if a.backend == 'results' and not a.results:
        raise SystemExit('--backend results 要配 --results 文件路径（JSON 或 CSV）。')
    if a.backend == 'cmd' and not a.cmd:
        raise SystemExit('--backend cmd 要配 --cmd "你的命令 {q}"。')
    http_map = None
    for turn in range(repeat):
        if repeat > 1 and not a.quiet:
            print('\n===== 第 %d / %d 遍 =====' % (turn + 1, repeat), file=sys.stderr)
        one_res, one_detail = {}, {}
        for name, fn in backends.items():
            rows, lat = evaluate(fn, corpus, questions, k=a.k)
            one_res[name] = summarize(rows, lat)
            one_detail[name] = rows
        if a.backend == 'http':
            rows, lat, http_map = http_backend(a.base_url, a.token, corpus, questions, a.k,
                                               a.quiet, absent, a.absent_mode, mapping=http_map)
            one_res['http'] = summarize(rows, lat, a.absent_mode)
            one_detail['http'] = rows
        if a.backend == 'results':
            rows, lat = external_backend(load_results(a.results), questions, a.k)
            one_res['yours'] = summarize(rows, lat)
            one_detail['yours'] = rows
        if a.backend == 'cmd':
            rows, lat = cmd_backend(a.cmd, questions, a.k)
            one_res['yours'] = summarize(rows, lat)
            one_detail['yours'] = rows
        all_res.append(one_res)
        all_detail.append(one_detail)

    if repeat > 1:
        results, detail = merge_runs(all_res, all_detail, repeat)
        noise = fmt_repeat(results)
        if noise:
            print('\n重复 %d 遍（取中位，别看最好那次）：' % repeat)
            print(noise)
        if not a.quiet:
            print('\n[口径] 报分请写「中位 + 区间」，并注明是哪种重复：库内重问，还是每遍重建库。'
                  '实测：同一个库内重问三遍，分一模一样（查询是确定的）；'
                  '换一次新建的空库重跑才会动 2–3 点。两件事别混着说。', file=sys.stderr)
    else:
        results, detail = all_res[0], all_detail[0]

    print(fmt_table(results))
    print()
    print(fmt_bands(results))

    if a.top:
        for name, rows in detail.items():
            miss = [r for r in rows if r['rank'] > 1]
            if not miss:
                continue
            print('\n%s 的失败题（前 %d 道）：' % (name, min(a.top, len(miss))))
            for r in miss[:a.top]:
                print('  %s [%s] %s → 金标 %s，实际前3 %s' % (
                    r['id'], r['band'], r['q'], ','.join(r['gold']), ','.join(r['top'])))

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, 'w', encoding='utf-8') as f:
        json.dump({'at': time.strftime('%Y-%m-%dT%H:%M:%S'),
                   'env': env,
                   'corpus': len(corpus), 'questions': len(questions),
                   'summary': results,
                   'absent_mode': a.absent_mode,
                   'detail': detail}, f, ensure_ascii=False, indent=1)
    if not a.quiet:
        print('\n明细已写入 %s' % a.out)
        if a.backend == 'http':
            print('提醒：那 %d 条测试语料还留在你的库里，每条 tags 里都有 bench-<编号> 标记。\n'
                  '　　　想清干净就按这个前缀删；不删也不影响你自己用，只是多占点地方。'
                  % len(corpus))
    return 0


if __name__ == '__main__':
    sys.exit(main())

