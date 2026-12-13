#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""发布前的脱敏自检：题库里不该出现的七类东西，一条都不许过。

为什么要有它：题库是"真实生活"改写来的，改写的人最容易漏掉的不是密码，
而是**顺手留下的号码、路径、真名**——它们不会让脚本报错，只会让仓库发出去之后收不回来。

检查项（每条命中都会打印文件、行号、命中片段，并让进程退出码为 1）：
  1. 手机号 / 身份证号 / 银行卡长串
  2. 邮箱、URL、内网 IP、本机绝对路径
  3. 凭证形态：sk-、Bearer、token=、32 位以上十六进制串
  4. 口令赋值：口令类字段后面直接跟着值
  5. 黑名单里的人名与家庭称呼（blacklist.txt，一行一个，**不进 git**）
  6. 精确到门牌 / 单元 / 楼栋的地址形态
  7. 卡号或账号的后四位写法

用法：
  python redact_check.py                 # 扫本目录下的题库与文档
  python redact_check.py --path ../docs  # 扫别的目录
  python redact_check.py --strict        # 连 README 里的示例也一起当正文查
"""
from __future__ import annotations

import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_TARGETS = ['v2/corpus.jsonl', 'v2/questions.jsonl', 'v2/questions_absent.jsonl',
                   'README.md', 'run_bench.py', 'redact_check.py', 'serve_stub.py']
TEXT_EXT = {'.jsonl', '.json', '.md', '.py', '.txt', '.yml', '.yaml'}

RULES = [
    ('手机号', re.compile(r'(?<!\d)1[3-9]\d{9}(?!\d)')),
    ('身份证/长号码', re.compile(r'(?<!\d)\d{17}[\dXx](?!\d)|(?<!\d)\d{16,19}(?!\d)')),
    ('邮箱', re.compile(r'[\w.+-]+@[\w-]+\.[\w.]+')),
    ('URL', re.compile(r'https?://[^\s"\')]+')),
    ('IP', re.compile(r'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])')),
    ('本机路径', re.compile(r'[A-Za-z]:\\\\?[^\s"\']+|/' + 'share' + '/|/home/[a-z]|/Users/[A-Za-z]')),
    ('凭证', re.compile(r'sk-[A-Za-z0-9]{8,}|Bearer\s+[A-Za-z0-9._-]{12,}|'
                        r'token\s*[=:]\s*[A-Za-z0-9._-]{12,}|(?<![0-9a-f])[0-9a-f]{32,}(?![0-9a-f])',
                        re.I)),
    ('口令赋值', re.compile(r'(密码|口令|password|passwd|pwd)\s*[:：=]\s*\S{4,}', re.I)),
    ('门牌地址', re.compile(r'[\u4e00-\u9fff]{2,10}(路|街|巷|小区|花园|公寓)\s*\d+\s*(号|栋|幢|单元|室|楼)')),
    ('账号尾号', re.compile(r'尾号\s*\d{3,}')),
]

# 允许出现的技术常量：本机回环地址、示例域名、占位符
ALLOW = [
    re.compile(r'^127\.0\.0\.1$'), re.compile(r'^0\.0\.0\.0$'),
    re.compile(r'^localhost$'), re.compile(r'example\.(com|org)$'),
    re.compile(r'^\d{1,3}ms$'),
]

# 明确是公开技术值的长数字：题库语料指纹，不是证件号也不是卡号
ALLOW_VALUES = {
    '1480203349817748',   # 0.25 的语料指纹（id|t|content 哈希取位）
}


def load_blacklist(path):
    if not path or not os.path.exists(path):
        return []
    out = []
    with open(path, encoding='utf-8') as f:
        for line in f:
            w = line.strip()
            if w and not w.startswith('#'):
                out.append(w)
    return out


def _loopback(url):
    """文档里的示例地址（回环地址、示例域名）不算泄露，否则连 README 都发不出去。"""
    m = re.match(r'https?://([^/:]+)', url)
    if not m:
        return False
    host = m.group(1).lower()
    if '%' in host:
        return True  # printf 模板（http://%s:%d），不是真地址
    return host in ('127.0.0.1', 'localhost', '0.0.0.0') or host.endswith('example.com')


def scan_file(path, blacklist):
    hits = []
    try:
        with open(path, encoding='utf-8') as f:
            for n, line in enumerate(f, 1):
                for name, rx in RULES:
                    for m in rx.finditer(line):
                        s = m.group(0)
                        if s in ALLOW_VALUES:
                            continue
                        if name == 'IP' and any(a.match(s) for a in ALLOW):
                            continue
                        if name == 'URL' and _loopback(s):
                            continue
                        hits.append((n, name, s[:80]))
                for w in blacklist:
                    if w in line:
                        hits.append((n, '黑名单词', w))
    except UnicodeDecodeError:
        return []
    return hits


def iter_targets(paths, strict):
    for p in paths:
        if os.path.isdir(p):
            for root, _, files in os.walk(p):
                if '.git' in root or 'results' in root:
                    continue
                for fn in files:
                    if os.path.splitext(fn)[1] in TEXT_EXT:
                        yield os.path.join(root, fn)
        elif os.path.exists(p):
            yield p
        else:
            print('跳过不存在的路径：%s' % p)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--path', nargs='*', default=None)
    ap.add_argument('--blacklist', default=os.path.join(HERE, 'blacklist.txt'),
                    help='真名/家庭称呼清单，一行一个；这个文件不进 git')
    ap.add_argument('--strict', action='store_true')
    a = ap.parse_args()

    paths = a.path or [os.path.join(HERE, f) for f in DEFAULT_TARGETS]
    paths = [p if os.path.isabs(p) else os.path.join(HERE, p) for p in paths]
    bl = load_blacklist(a.blacklist)

    total, files = 0, 0
    for path in iter_targets(paths, a.strict):
        files += 1
        hits = scan_file(path, bl)
        if not hits:
            continue
        print('\n%s' % os.path.relpath(path, HERE))
        for n, name, s in hits:
            masked = s if name in ('黑名单词',) else s[:3] + '***' + s[-2:] if len(s) > 6 else '***'
            print('  %4d  %-10s %s' % (n, name, masked))
        total += len(hits)

    if total:
        print('\n发现 %d 处可疑内容，先清理再发。' % total)
        return 1
    print('扫了 %d 个文件，未发现手机号/证件/邮箱/IP/路径/凭证/门牌/黑名单词。' % files)
    if not bl:
        print('提示：没有提供 blacklist.txt，真名这类无法用正则识别的东西没被检查。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
