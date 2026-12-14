# -*- coding: utf-8 -*-
r"""一键跑分：把「报分要带的东西」一次备齐，少一次手工粘贴少一次错。

为什么要有这个脚本（2026-12-14 实测）：
  同一份题库、同一段代码、同一个空库结构，@1 在两次不同时点的跑分里出过 65 和 66；
  三个现成的检索开关（clue_title_boost / subject_head_boost / title_contain_boost）
  逐个开起来各跑一遍，@1 一动不动。也就是说**±1 道是这套环境的底噪**，
  低于 2 道的差异不能当结论。要让人相信一个数，必须同时给出它是谁跑出来的。

所以每份成绩单至少带四样：
  1. 服务端 version（/health）
  2. 代码从哪来（--code，包路径或 commit；版本号会落后于代码）
  3. 库状态指纹（policy_fp / edges / active / schema，走 库状态.py）
  4. 什么时候灌的库（ran_at；时间类题对灌库时刻敏感）

用法：
  python tools\跑分.py --base http://127.0.0.1:7817 --out F:\Temp\r.json --code "repo@e6603ea"
  加 --warm 1 先灌一遍丢掉的库再算（想让库进热态就这么用）
  加 --repeat 3 同库问三遍，看轮内抖不抖

写成 env.state，mbench diff --strict 认这个字段；两边 version 不同会直接点名。
"""
import argparse
import datetime
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def load_lib_state():
    """借 tools\\库状态.py 的 lib_state，别在这儿抄一份指纹算法。"""
    p = os.path.join(HERE, '库状态.py')
    spec = importlib.util.spec_from_file_location('libzt', p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def run_bench(base, set_n, out, repeat=1, extra=None, token=''):
    cmd = [sys.executable, os.path.join(ROOT, 'bench', 'run_bench.py'),
           '--backend', 'http', '--base-url', base, '--token', token,
           '--set', str(set_n), '--k', '5', '--absent-mode', 'off',
           '--quiet', '--out', out, '--repeat', str(repeat)]
    if extra:
        cmd += extra
    r = subprocess.run(cmd, cwd=ROOT)
    if r.returncode != 0:
        raise SystemExit('run_bench 退出码 %d，成绩单没出来' % r.returncode)
    with open(out, encoding='utf-8') as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser(description='一键跑分：跑一遍 + 记 version / 代码来源 / 库状态 / 时刻')
    ap.add_argument('--base', default='http://127.0.0.1:7817')
    ap.add_argument('--set', type=int, default=100)
    ap.add_argument('--out', required=True)
    ap.add_argument('--code', default='', help='代码来源：包路径或 commit，别留空')
    ap.add_argument('--warm', type=int, default=0, help='先灌几遍库（结果丢掉），让库进热态')
    ap.add_argument('--repeat', type=int, default=1)
    ap.add_argument('--token', default='', help='带 token 的库必须给，否则写入 401（NAS 上都是这种）')
    a = ap.parse_args()

    if a.warm:
        tmp = tempfile.NamedTemporaryFile(suffix='.json', delete=False)
        tmp.close()
        try:
            for i in range(a.warm):
                print('  预热第 %d/%d 遍（结果丢掉）' % (i + 1, a.warm))
                run_bench(a.base, a.set, tmp.name, 1, token=a.token)
        finally:
            os.unlink(tmp.name)

    res = run_bench(a.base, a.set, a.out, a.repeat, token=a.token)
    zt = load_lib_state()
    st = zt.lib_state(a.base, a.token)
    st['ran_at'] = datetime.datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S%z')
    if a.code:
        st['code'] = a.code
    res.setdefault('env', {})['state'] = st
    tmp = a.out + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    os.replace(tmp, a.out)

    s = res.get('summary', {}).get('http', {})
    print('')
    print('@1 %d / @3 %d / @5 %d  MRR %.3f  version %s' % (
        s.get('hit@1', 0), s.get('hit@3', 0), s.get('hit@5', 0),
        s.get('mrr@5', 0.0), st.get('version', '?')))
    print('代码来源 %s   灌库时刻 %s   库 active %s / edges %s / policy_fp %s' % (
        st.get('code') or '(没填！这份成绩单只能当"某次跑出来的")',
        st.get('ran_at'), st.get('active'), st.get('edges'), st.get('policy_fp')))
    print('已写 %s（env.state 已带上四样，mbench diff --strict 认它）' % a.out)


if __name__ == '__main__':
    main()