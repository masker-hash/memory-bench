# -*- coding: utf-8 -*-
r"""通道新鲜度：把「进程内缓存」全捞出来，看谁会挡住刚写进去的数据。

为什么要有这个（2026-12-16）：
  `alias` 通道那条坑（`mem_alias` 整表缓存 60 秒、写入路径不清，灌完立刻测少 1 道，
  见 `docs\别名缓存-20261215.md`）不是孤例风险，是一类风险：**只要有进程内缓存、
  而写入路径不主动作废，新数据就会在一段时间内不可见**。这种错不会报错，只会让分数
  莫名其妙少一点。

  所以与其逐个通道去猜，不如机器扫一遍：把源码里所有 `self._xxx_cache` 捞出来，
  看它有没有 TTL、全仓有没有任何一处主动把它置空/clear。一屏看完，谁中招一目了然。

三档结论：
  `fresh_safe`   缓存有 TTL 且被主动作废（或按内容哈希为键，内容变了自然 miss）
  `ttl_only`     只有 TTL、没人主动清——最大滞后 = TTL，写进去要等 TTL 才看得见
  `never_clear`  连 TTL 都没有、也没人清——最危险

用法：
  python tools\通道新鲜度.py --scan
  python tools\通道新鲜度.py --scan --src F:\AI-WORK\记忆库\repo\mnemo
  python tools\通道新鲜度.py --check          # 只报 never_clear / ttl_only，有就退出码 1
  --selftest 造假源码目录自测，不碰真仓库
"""
import argparse
import glob
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_SRC = os.path.join(os.path.dirname(ROOT), 'repo', 'mnemo')

# 读缓存的两种写法：getattr(self, "_x_cache", ...) 与 self._x_cache
READ_PAT = re.compile(r'getattr\(\s*self\s*,\s*["\'](_\w*cache\w*)["\']|self\.(_\w*cache\w*)\b')
TTL_PAT = re.compile(r'policy\.get\(\s*["\']([\w.]*ttl[\w.]*)["\']')
TTL_FALLBACK = re.compile(r'time\.time\(\)')


def walk_py(src):
    out = []
    for p in glob.glob(os.path.join(src, '**', '*.py'), recursive=True):
        out.append(p)
    return out


def read_text(path):
    try:
        with open(path, encoding='utf-8') as f:
            return f.read()
    except Exception:
        return ''


def split_methods(text):
    """按 `    def ` 切方法，返回 [(名字, 方法体)]。不完美，但够用来找模式。"""
    spans = []
    for m in re.finditer(r'\n    def (\w+)\(', text):
        spans.append((m.start(), m.group(1)))
    out = []
    for i, (pos, name) in enumerate(spans):
        end = spans[i + 1][0] if i + 1 < len(spans) else len(text)
        out.append((name, text[pos:end]))
    return out


def cached_names(body):
    names = set()
    for m in READ_PAT.finditer(body):
        n = m.group(1) or m.group(2)
        # 名字里带 max/min/limit/size 的多半是「上限常量」不是缓存本体，别误报
        if any(x in n for x in ('_max_', '_min_', '_limit', '_size')):
            continue
        names.add(n)
    return names


def dirty_evidence(all_text, name):
    """脏标记：`_x_cache` 的失效可能不是置空，而是配套一个 `_x_dirty` 布尔。"""
    flag = re.sub(r'cache', 'dirty', name)
    if flag == name:
        return []
    hits = []
    for m in re.finditer(r'%s\s*=\s*(True|False|1|0)' % re.escape(flag), all_text):
        hits.append(m.group(0))
    return hits


def clear_evidence(all_text, name):
    """全仓找「主动作废」的痕迹。只认三种：置 None、clear()、del。"""
    pats = [r'%s\s*=\s*None' % re.escape(name),
            r'%s\s*\.clear\(\)' % re.escape(name),
            r'del\s+(?:self\.)?%s' % re.escape(name)]
    hits = []
    for p in pats:
        for m in re.finditer(p, all_text):
            hits.append(m.group(0))
    return hits


def scan(src):
    files = walk_py(src)
    if not files:
        return None
    texts = {p: read_text(p) for p in files}
    all_text = '\n'.join(texts.values())
    found = {}
    for p, text in texts.items():
        for mname, body in split_methods(text):
            for cname in cached_names(body):
                ttl = TTL_PAT.search(body)
                rec = found.setdefault(cname, {'cache': cname, 'files': set(), 'methods': set(),
                                              'ttl_keys': set(), 'has_clock': False})
                rec['files'].add(os.path.basename(p))
                rec['methods'].add(mname)
                if ttl:
                    rec['ttl_keys'].add(ttl.group(1))
                if TTL_FALLBACK.search(body):
                    rec['has_clock'] = True
    rows = []
    for cname, rec in sorted(found.items()):
        clears = clear_evidence(all_text, cname)
        dirty = dirty_evidence(all_text, cname)
        if clears or dirty:
            verdict = 'fresh_safe'
        elif rec['ttl_keys'] or rec['has_clock']:
            verdict = 'ttl_only'
        else:
            verdict = 'never_clear'
        rows.append({'cache': cname, 'files': ','.join(sorted(rec['files'])),
                     'methods': ','.join(sorted(rec['methods'])) or '-',
                     'ttl': ','.join(sorted(rec['ttl_keys'])) or ('按挂钟' if rec['has_clock'] else '-'),
                     'cleared': len(clears), 'dirty': len(dirty), 'verdict': verdict,
                     'clear_samples': (clears + dirty)[:2]})
    return rows


def fmt(rows):
    print('| 缓存 | 在哪 | 读它的方法 | TTL 键 | 置空 | 脏标记 | 结论 |')
    print('|---|---|---|---|---|---|---|')
    for r in rows:
        print('| `%s` | %s | %s | %s | %d 处 | %d 处 | %s |' % (
            r['cache'], r['files'], r['methods'], r['ttl'], r['cleared'], r['dirty'], r['verdict']))
    bad = [r for r in rows if r['verdict'] in ('never_clear', 'ttl_only')]
    hard = [r for r in rows if r['verdict'] == 'never_clear']
    print('')
    print('进程内缓存 %d 个：%d 个写入即失效（置空或脏标记），%d 个只靠 TTL 兜底，%d 个两样都没有。'
          % (len(rows), sum(1 for r in rows if r['verdict'] == 'fresh_safe'),
             sum(1 for r in rows if r['verdict'] == 'ttl_only'),
             sum(1 for r in rows if r['verdict'] == 'never_clear')))
    for r in bad:
        print('  · %s（%s）：%s' % (r['cache'], r['files'], r['verdict']))
    if hard:
        print('  never_clear 那几个要先人工核对失效判据（可能是按行数/版本比对，不是置空）。')
    return bad, hard


def selftest():
    import tempfile
    ok = 0
    d = tempfile.mkdtemp()
    # 甲：有缓存、有 TTL、没人清 → ttl_only
    open(os.path.join(d, 'a.py'), 'w', encoding='utf-8').write(
        "import time\n"
        "class A:\n"
        "    def _chan_a(self, policy):\n"
        "        ttl = float(policy.get('a.ttl_s', 60) or 60)\n"
        "        cache = getattr(self, '_a_cache', None)\n"
        "        if not cache or time.time() - cache[0] > ttl:\n"
        "            self._a_cache = (time.time(), [])\n"
        "        return self._a_cache[1]\n")
    # 乙：有缓存、没 TTL、也没人清 → never_clear
    open(os.path.join(d, 'b.py'), 'w', encoding='utf-8').write(
        "class B:\n"
        "    def _chan_b(self):\n"
        "        cache = getattr(self, '_b_cache', None)\n"
        "        if cache is None:\n"
        "            self._b_cache = [1, 2]\n"
        "        return self._b_cache\n")
    # 丙：有缓存、但别处会置空 → fresh_safe
    open(os.path.join(d, 'c.py'), 'w', encoding='utf-8').write(
        "import time\n"
        "class C:\n"
        "    def _chan_c(self, policy):\n"
        "        cache = getattr(self, '_c_cache', None)\n"
        "        if not cache:\n"
        "            self._c_cache = (time.time(), [])\n"
        "        return self._c_cache\n"
        "    def write(self):\n"
        "        self._c_cache = None\n")
    rows = scan(d)
    by = {r['cache']: r for r in rows}
    assert by['_a_cache']['verdict'] == 'ttl_only', by
    ok += 1
    assert by['_a_cache']['ttl'] == 'a.ttl_s', by
    ok += 1
    assert by['_b_cache']['verdict'] == 'never_clear', by
    ok += 1
    assert by['_c_cache']['verdict'] == 'fresh_safe', by
    ok += 1
    # 丁：目录不存在 → 返回 None，不炸
    assert scan(os.path.join(d, 'nope')) is None
    ok += 1
    print('自测 %d 项全过' % ok)
    return 0


def main():
    ap = argparse.ArgumentParser(description='通道新鲜度：谁会让刚写进去的数据看不见')
    ap.add_argument('--scan', action='store_true')
    ap.add_argument('--check', action='store_true', help='有 never_clear 就退出码 1（ttl_only 只是黄灯）')
    ap.add_argument('--strict', action='store_true', help='ttl_only 也算红')
    ap.add_argument('--src', default=DEFAULT_SRC)
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    src = a.src
    if not os.path.isdir(src):
        print('没找到源码目录：%s（这项检查只在有源码的机器上跑，CI 里跳过）' % src)
        return 0
    rows = scan(src)
    if rows is None:
        print('目录里没有 .py：%s' % src)
        return 0
    bad, hard = fmt(rows)
    if a.check:
        # 默认只有 never_clear 判红；ttl_only 是黄灯（要人看它到底会不会挡住新数据）
        if hard:
            return 1
        if a.strict and bad:
            return 1
        return 0
    return 0


if __name__ == '__main__':
    sys.exit(main())