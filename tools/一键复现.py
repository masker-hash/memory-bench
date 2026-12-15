# -*- coding: utf-8 -*-
"""一键复现：从零起一个空库，灌 118 条，问 100 题，跟我报的那份成绩单对比。

前面所有结论都建立在「我能跑出 72」上，但拿到仓库的人要照着交接文档拼六七条命令、
自己找端口和目录。这个工具把那条链收成一条：

  python tools\\一键复现.py --port 7842

做的事：
  1. 起一个空库（docker run，NAS 上）
  2. 等 /health 起来
  3. 灌库前把别名表缓存设成 1 秒并回读（就绪闸）
  4. 灌 118 条 → 问 100 题 → 出成绩单
  5. 与 --expected 那份逐题比，报三数差与翻转题
  6. 清理容器与数据目录（--keep 保留）

只读服务端、只往新容器里写，不碰生产库。--dry-run 只打印将要执行的命令（密码打码）。
"""
import argparse
import importlib
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

PLINK = r'C:\Program Files\PuTTY\plink.exe'
CRED = r'F:\AI-WORK\人格情绪\部署凭据-NAS.txt'
HOST = 'ZG@192.168.1.5'
IMAGE = 'mnemo:20261130-dry'
DEFAULT_TOKEN = 'ta_51014cc488ed20ec6daf30f3'  # 2026-12-15 换 tools-admin（rotate-old 待退休）
DATA_ROOT = '/share/CACHEDEV1_DATA/Container/mnemo'


def read_pw(path=CRED):
    with io.open(path, encoding='utf-8', errors='replace') as f:
        for ln in f:
            m = re.match(r'^\s*\^?密码\s*[:：]\s*(\S+)', ln)
            if m:
                return m.group(1).strip()
    raise SystemExit('凭据文件里没找到密码行：%s' % path)


def mask(cmd, pw):
    return cmd.replace(pw, '***') if pw else cmd


def ssh(cmd, pw, timeout=180):
    """在 NAS 上跑一条 sh 命令。BusyBox，别用 bash 语法。

    非登录 shell 的 PATH 里没有 docker（实测 `sh: docker: command not found`），
    所以每条命令前先把 container-station 的 bin 补进 PATH，否则起库那一步会静默失败。
    """
    full = 'export PATH=/share/CACHEDEV1_DATA/.qpkg/container-station/bin:$PATH; ' + cmd
    p = subprocess.run([PLINK, '-batch', '-pw', pw, HOST, full],
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace', timeout=timeout)
    return p.returncode, (p.stdout or ''), (p.stderr or '')


def base_url(host, port):
    return 'http://%s:%d' % (host, port)


def health(url):
    try:
        with urllib.request.urlopen(url + '/health', timeout=3) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError):
        return False


def wait_health(url, seconds=90, quiet=False):
    t0 = time.time()
    while time.time() - t0 < seconds:
        if health(url):
            if not quiet:
                print('  库起来了：%s（%.0f 秒）' % (url, time.time() - t0))
            return True
        time.sleep(2)
    return False


def docker_run(port, name, data_dir, token):
    return ('docker run -d --name %s -p %d:7788 '
            '-v %s:/data '
            '-v %s/app/mnemo:/app/mnemo:ro '
            '-v %s/models:/models:ro '
            '-e TZ=Asia/Shanghai -e MNEMO_EMBED=onnx -e MNEMO_VEC=auto '
            '-e MNEMO_SCHEDULER=0 -e MNEMO_HALF_LIFE_DAYS=21 '
            '-e MNEMO_TOKEN=%s %s'
            % (name, port, data_dir, DATA_ROOT, DATA_ROOT, token, IMAGE))


def cleanup_cmds(name, data_dir):
    return ['docker rm -f %s' % name,
            'docker run --rm -v %s:/data --entrypoint sh %s -c "rm -rf /data/*"'
            % (data_dir, IMAGE),
            'rmdir %s' % data_dir]


def diff_summary(exp, act):
    """三数与逐题：返回 (三数是否全同, 差在哪, 翻转清单)。"""
    same = (exp.get('hit1') == act.get('hit1') and exp.get('hit3') == act.get('hit3')
            and exp.get('hit@5') == act.get('hit@5'))
    gaps = []
    for k, label in (('hit1', '@1'), ('hit3', '@3'), ('hit@5', '@5')):
        if exp.get(k) != act.get(k):
            gaps.append('%s %s→%s' % (label, exp.get(k), act.get(k)))
    flips = []
    for q in exp['rank']:
        if q in act['rank'] and exp['rank'][q] != act['rank'][q]:
            flips.append((q, exp['rank'][q], act['rank'][q]))
    return same, gaps, flips


def do_selftest():
    ok = 0
    assert base_url('192.168.1.5', 7842) == 'http://192.168.1.5:7842'
    ok += 1
    c = docker_run(7842, 'bench-7842', '/share/CACHEDEV1_DATA/Container/mnemo/bench-7842', 'T')
    assert '--name bench-7842' in c and '-p 7842:7788' in c
    ok += 1
    assert 'bench-7842:/data' in c
    ok += 1
    assert 'MNEMO_TOKEN=T' in c
    ok += 1
    cl = cleanup_cmds('bench-7842', '/x/bench-7842')
    assert cl[0] == 'docker rm -f bench-7842'
    ok += 1
    assert 'rm -rf /data/*' in cl[1] and cl[2] == 'rmdir /x/bench-7842'
    ok += 1
    assert mask('plink -pw abc123 ZG@h ls', 'abc123').endswith('ZG@h ls')
    ok += 1
    assert 'abc123' not in mask('plink -pw abc123 ZG@h ls', 'abc123')
    ok += 1
    e = {'rank': {'A': 1, 'B': 2}, 'hit1': 2, 'hit3': 2, 'hit@5': 2}
    a = {'rank': {'A': 1, 'B': 2}, 'hit1': 2, 'hit3': 2, 'hit@5': 2}
    same, gaps, flips = diff_summary(e, a)
    assert same and not gaps and not flips
    ok += 1
    a2 = {'rank': {'A': 1, 'B': 3}, 'hit1': 2, 'hit3': 2, 'hit@5': 2}
    same2, gaps2, flips2 = diff_summary(e, a2)
    assert same2 and not gaps2 and flips2 == [('B', 2, 3)]
    ok += 1
    a3 = {'rank': {'A': 3, 'B': 2}, 'hit1': 1, 'hit3': 2, 'hit@5': 2}
    same3, gaps3, _ = diff_summary(e, a3)
    assert (not same3) and gaps3 == ['@1 2→1']
    ok += 1
    assert read_pw_parse('【凭据】\n密码: qwe123\n其它: x') == 'qwe123'
    ok += 1
    print('自测 %d 项全过' % ok)


def read_pw_parse(text):
    for ln in text.splitlines():
        m = re.match(r'^\s*\^?密码\s*[:：]\s*(\S+)', ln)
        if m:
            return m.group(1).strip()
    return None


def main():
    ap = argparse.ArgumentParser(description='一键复现：起空库、灌库、跑分、与既有成绩单对比')
    ap.add_argument('--host', default='192.168.1.5')
    ap.add_argument('--port', type=int, default=7842)
    ap.add_argument('--name', default='')
    ap.add_argument('--dir', default='')
    ap.add_argument('--token', default=DEFAULT_TOKEN)
    ap.add_argument('--expected', default=os.path.join(ROOT, 'bench', 'results', 'gt_base.json'))
    ap.add_argument('--out', default=os.path.join(ROOT, 'bench', 'results', 'repro.json'))
    ap.add_argument('--wait', type=int, default=90)
    ap.add_argument('--keep', action='store_true', help='跑完保留容器，方便再问几次')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        do_selftest()
        return

    name = a.name or ('bench-%d' % a.port)
    data_dir = a.dir or ('%s/bench-%d' % (DATA_ROOT, a.port))
    url = base_url(a.host, a.port)
    run_cmd = docker_run(a.port, name, data_dir, a.token)
    cl = cleanup_cmds(name, data_dir)

    if a.dry_run:
        print('会执行：')
        print('  1) ssh: %s' % run_cmd.replace(a.token, '***'))
        print('  2) 等 %s/health 起来（最多 %d 秒）' % (url, a.wait))
        print('  3) python tools\\重建一致.py --build --base %s --token *** --order orig --out %s'
              % (url, a.out))
        print('  4) 与 %s 逐题比' % os.path.basename(a.expected))
        if not a.keep:
            for i, c in enumerate(cl, 1):
                print('  5.%d) ssh: %s' % (i, c))
        return

    pw = read_pw()
    print('起库：%s' % name)
    rc, out, err = ssh('docker rm -f %s 2>/dev/null; ' % name + run_cmd, pw)
    if rc != 0 and 'Error' in (err or ''):
        print('起库失败：%s' % (err or '').strip()[:300])
        return 2
    if not wait_health(url, a.wait):
        print('库没起来（%.0f 秒内 /health 不通），先清理再看日志' % a.wait)
        _, log, _ = ssh('docker logs --tail 30 %s' % name, pw)
        print(log.strip()[:800])
        if not a.keep:
            for c in cl:
                ssh(c, pw)
        return 3

    rc_mod = importlib.import_module('重建一致')
    try:
        rc_mod.build(url, a.token, 'orig', a.out, code='repro')
    except SystemExit as e:
        print('灌库/跑分失败：%s' % e)
        if not a.keep:
            for c in cl:
                ssh(c, pw)
        return 4
    except Exception as e:
        print('灌库/跑分异常：%r' % e)
        if not a.keep:
            for c in cl:
                ssh(c, pw)
        return 4

    if not a.keep:
        print('清理容器与数据目录…')
        for c in cl:
            ssh(c, pw)

    if not os.path.exists(a.expected):
        print('没有对比基准 %s，成绩单已写 %s' % (a.expected, a.out))
        return 0
    exp, act = rc_mod.load(a.expected), rc_mod.load(a.out)
    same, gaps, flips = diff_summary(exp, act)
    print('')
    print('基准 %s：@1 %s / @3 %s / @5 %s' % (exp['name'], exp['hit1'], exp['hit3'], exp['hit@5']))
    print('本次 %s：@1 %s / @3 %s / @5 %s' % (act['name'], act['hit1'], act['hit3'], act['hit@5']))
    if same:
        print('三数一致。')
    else:
        print('三数不一致：%s' % '；'.join(gaps))
    print('逐题：%d 道里 %d 道名次不同' % (act['n'] or 0, len(flips)))
    for q, x, y in flips[:15]:
        print('  %-6s %s → %s' % (q, x, y))
    if len(flips) > 15:
        print('  …（共 %d 道，全量看成绩单 json）' % len(flips))
    print('')
    print('一句话：%s' % ('这次跑出来的数与仓库里那份一样，链路可复现。'
                        if same else '这次跑出来的数与仓库里那份不同，先看上面的翻转题与基准的环境指纹。'))
    return 0 if same else 1


if __name__ == '__main__':
    sys.exit(main())