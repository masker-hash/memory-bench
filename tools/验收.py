# -*- coding: utf-8 -*-
"""一条命令跑完整个验收集。

平时发版前要手打十来条命令：台账复算、文档数字、题库体检、发版总检、
包自检、页面一致、两处页面数据、施工单对账、工具自测、结论归位、报分口径。
漏一条就可能把坏东西推上去（2026-12-16 就漏过 preflight，结果交接里混进
了控制字符，推完才发现）。这个脚本按 CI 的顺序跑一遍，出一张表，末行直接
给「可以发 / 不能发」。

另外多查一件 CI 靠人手维护、容易漏的事：工具清单三方是否对齐——
  1. CI 冒烟列表里写了、但 tools 下没这个文件（死名字）
  2. tools 下有 --selftest、但没进 自测.py（自测漏跑）
  3. tools 下有 --selftest、但没进 CI 冒烟列表（CI 漏跑）

用法：
  python tools\验收.py                # 全跑
  python tools\验收.py --fast         # 跳过最慢的几项（selfcheck / 自测）
  python tools\验收.py --check-lists  # 只查工具清单三方对齐（CI 里就跑这一条）
  python tools\验收.py --selftest     # 自测
"""
import argparse
import io
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEF_MBENCH = r'F:\Temp\mb-target\release\mbench.exe'


def run(cmd, cwd=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True)
    txt = (r.stdout or b'') + (r.stderr or b'')
    return r.returncode, txt.decode('utf-8', 'replace')


def tail(txt, n=1):
    lines = [x.strip() for x in txt.strip().split('\n') if x.strip()]
    return lines[-1] if lines else ''


def pick(txt, pat):
    for line in txt.split('\n'):
        if pat in line:
            return line.strip()
    return ''


# ---------------------------------------------------------------- 清单对齐

def ci_py_names(yml_text):
    """从 workflow 的 `for f in ...; do` 块里取出 .py 名字。

    只算 tools 那一层的：workflow 里另有一处 for 列表跑的是 `bench/_发布` 下的
    收分/提交/连通自检/发布自检，那几个不在 tools 目录，混进来会误报成死名字。
    所以先按 step 切块，跳过带 `working-directory: bench/_发布` 的块。
    """
    names = set()
    blocks = re.split(r'\n\s*- name:', yml_text)
    for b in blocks:
        if 'bench/_发布' in b:
            continue
        if 'tools' not in b:
            continue
        for m in re.finditer(r'for f in ([^\n]+?);\s*do', b):
            for x in m.group(1).split():
                x = x.strip().strip('"').strip("'")
                if x.endswith('.py'):
                    names.add(x)
    return names


def tools_with_selftest(tools_dir, skip=('自测.py',)):
    out = set()
    if not os.path.isdir(tools_dir):
        return out
    for f in sorted(os.listdir(tools_dir)):
        if not f.endswith('.py') or f in skip:
            continue
        rc, txt = run([sys.executable, os.path.join(tools_dir, f), '--help'])
        if '--selftest' in txt:
            out.add(f)
    return out


def selftest_roster(tools_dir):
    p = os.path.join(tools_dir, '自测.py')
    if not os.path.exists(p):
        return set()
    src = io.open(p, encoding='utf-8').read()
    m = re.search(r'TOOLS\s*=\s*\[(.*?)\]', src, re.S)
    if not m:
        return set()
    return set(re.findall(r"['\"]([^'\"]+\.py)['\"]", m.group(1)))


def check_ledger(root=ROOT, tools_dir=None, workflow=None, probe=True):
    """三方对齐检查。返回 (问题列表, 明细 dict)。"""
    tools_dir = tools_dir or os.path.join(root, 'tools')
    workflow = workflow or os.path.join(root, '.github', 'workflows', 'selftest.yml')
    detail = {}
    bad = []

    if not os.path.exists(workflow):
        return ['找不到 workflow：%s' % workflow], detail
    yml = io.open(workflow, encoding='utf-8').read()
    ci = ci_py_names(yml)
    actual = set(f for f in os.listdir(tools_dir) if f.endswith('.py')) if os.path.isdir(tools_dir) else set()
    detail['ci'] = len(ci)
    detail['actual'] = len(actual)

    dead = sorted(ci - actual)
    if dead:
        bad.append('CI 冒烟列表里有、tools 下没有：%s' % '、'.join(dead))

    if probe:
        sel = tools_with_selftest(tools_dir)
    else:
        sel = selftest_roster(tools_dir)
    detail['selftest'] = len(sel)

    roster = selftest_roster(tools_dir)
    miss_roster = sorted(sel - roster)
    if miss_roster:
        bad.append('有 --selftest 但没进 自测.py：%s' % '、'.join(miss_roster))

    miss_ci = sorted(sel - ci)
    if miss_ci:
        bad.append('有 --selftest 但没进 CI 冒烟列表：%s' % '、'.join(miss_ci))

    extra_roster = sorted(roster - actual)
    if extra_roster:
        bad.append('自测.py 里写了、文件不在：%s' % '、'.join(extra_roster))

    return bad, detail


# ---------------------------------------------------------------- 主流程

def build_steps(mbench, fast):
    m = [mbench]
    steps = [
        ('台账复算', m + ['claims'], '全部'),
        ('台账与文档一致', m + ['claims', '--md', '--check'], '一致'),
        ('文档数字', m + ['nums'], '类通过'),
        ('题库体检', m + ['audit'], '不通过 0'),
        ('发版总检', m + ['preflight'], '可以发'),
        ('页面一致', m + ['pages'], '全过'),
        ('页面数据未手改-web', m + ['emit-web', '--check'], ''),
        ('页面数据未手改-list', m + ['emit-list', '--check'], ''),
        ('施工单对账', m + ['spec'], ''),
        ('工具自测', [sys.executable, os.path.join(HERE, '自测.py')], '全部'),
        ('结论归位', [sys.executable, os.path.join(HERE, '总览.py'), '--check'], '全覆盖'),
        ('报分口径', [sys.executable, os.path.join(HERE, '报分口径.py')], '全过'),
    ]
    if not fast:
        steps.insert(5, ('发布包自检', m + ['selfcheck'], '项通过'))
    return steps


def show(steps, mbench):
    print('题库验收（%d 项）' % (len(steps) + 1))
    print('')
    width = max(len(s[0]) for s in steps)
    bad = []
    for name, cmd, want in steps:
        rc, txt = run(cmd, cwd=ROOT)
        ok = rc == 0 and (want == '' or want in txt)
        # emit --check 成功时安静，失败才说话；所以只看返回码
        if name.startswith('页面数据未手改'):
            ok = rc == 0
        mark = '通过' if ok else '不通过'
        line = tail(txt, 1)
        if len(line) > 66:
            line = line[:66] + '…'
        print('  %-8s %-*s %s' % (mark, width, name, line))
        if not ok:
            bad.append(name)

    lbad, ld = check_ledger()
    ok = not lbad
    print('  %-8s %-*s CI %d 个 / 实有 %d 个 / 自带自测 %d 个' % (
        '通过' if ok else '不通过', width, '工具清单对齐', ld.get('ci', 0), ld.get('actual', 0), ld.get('selftest', 0)))
    for x in lbad:
        print('           · %s' % x)
    if not ok:
        bad.append('工具清单对齐')

    print('')
    if bad:
        print('不能发：%s' % '、'.join(bad))
        return 1
    print('可以发。')
    return 0


def selftest():
    """在临时目录里造一份假的 workflow 与假的 tools，验证三类漏都能抓到。"""
    import tempfile
    import shutil

    ok = 0
    total = 0

    def case(name, cond):
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
            print('  [OK] %s' % name)
        else:
            print('  [错] %s' % name)

    tmp = tempfile.mkdtemp()
    try:
        tools = os.path.join(tmp, 'tools')
        wf = os.path.join(tmp, '.github', 'workflows')
        os.makedirs(tools)
        os.makedirs(wf)

        # 一个带 --selftest 的工具、一个不带（用 argparse 的 --help 自证）
        io.open(os.path.join(tools, '甲.py'), 'w', encoding='utf-8').write(
            'import argparse\np=argparse.ArgumentParser()\np.add_argument("--selftest",action="store_true")\np.parse_args()\n')
        io.open(os.path.join(tools, '乙.py'), 'w', encoding='utf-8').write(
            'import argparse\np=argparse.ArgumentParser()\np.add_argument("--x")\np.parse_args()\n')
        io.open(os.path.join(tools, '自测.py'), 'w', encoding='utf-8').write(
            "TOOLS = [\n    '甲.py',\n    '丙.py',\n]\n")
        io.open(os.path.join(wf, 'selftest.yml'), 'w', encoding='utf-8').write(
            "      - name: x\n        run: |\n          for f in 乙.py 丁.py; do\n"
            "            python \"tools/$f\" --help > /dev/null\n          done\n")

        bad, d = check_ledger(root=tmp, tools_dir=tools,
                             workflow=os.path.join(wf, 'selftest.yml'), probe=True)
        joined = '\n'.join(bad)
        case('抓到：CI 写了但文件不在（丁）', '丁.py' in joined)
        case('抓到：有自测但没进 自测.py（甲）', '甲.py' in joined)
        case('抓到：有自测但没进 CI（甲）', '甲.py' in joined)
        case('抓到：自测.py 写了但文件不在（丙）', '丙.py' in joined)
        case('没误报乙（不带自测，只在 CI 里）', '乙.py' not in joined)
        case('明细数字对得上（CI 2 个）', d.get('ci') == 2)

        # 全部对齐时不报
        io.open(os.path.join(wf, 'selftest.yml'), 'w', encoding='utf-8').write(
            "          for f in 甲.py 乙.py; do\n"
            "            python \"tools/$f\" --help\n")
        io.open(os.path.join(tools, '自测.py'), 'w', encoding='utf-8').write(
            "TOOLS = ['甲.py']\n")
        bad2, _ = check_ledger(root=tmp, tools_dir=tools,
                               workflow=os.path.join(wf, 'selftest.yml'), probe=True)
        case('三方对齐时报空', bad2 == [])

        case('workflow 不存在要报', check_ledger(root=tmp, tools_dir=tools,
                                                workflow=os.path.join(tmp, 'nope.yml'))[0] != [])
        case('只有 --help 的工具不算自带自测',
             '乙.py' not in tools_with_selftest(tools))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print('')
    if ok == total:
        print('验收.py 自测 %d 项通过' % total)
        return 0
    print('验收.py 自测 %d 项里 %d 项通过' % (total, ok))
    return 1


def main():
    ap = argparse.ArgumentParser(description='一条命令跑完整个验收集')
    ap.add_argument('--mbench', default=DEF_MBENCH, help='mbench 可执行文件')
    ap.add_argument('--fast', action='store_true', help='跳过发布包自检（最慢的一项）')
    ap.add_argument('--check-lists', action='store_true', help='只查工具清单三方对齐')
    ap.add_argument('--selftest', action='store_true', help='自测')
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    if a.check_lists:
        bad, d = check_ledger()
        print('CI %d 个 / 实有 %d 个 / 自带自测 %d 个' % (d.get('ci', 0), d.get('actual', 0), d.get('selftest', 0)))
        for x in bad:
            print('  · %s' % x)
        if bad:
            print('工具清单没对齐：%d 处' % len(bad))
            return 1
        print('工具清单三方对齐。')
        return 0

    if not os.path.exists(a.mbench):
        print('找不到 mbench：%s（用 --mbench 指定）' % a.mbench)
        return 1
    return show(build_steps(a.mbench, a.fast), a.mbench)


if __name__ == '__main__':
    sys.exit(main())