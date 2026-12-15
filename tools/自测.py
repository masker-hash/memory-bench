# -*- coding: utf-8 -*-
r"""工具自测总闸：产数的 Python 工具各跑一遍离线自测。

为什么要它（2026-12-15 凌晨）：
  Rust 那边 79 项单测守着判分器，可**真正在产数的是 tools\ 这几个 Python 脚本**——
  `漂移.py` 说「挪了几道」、`评分卡.py` 把 0/14 拼进卡里、`库状态.py` 算 policy 指纹。
  它们算错没有第二个人能发现，因为人只会照着它们的结果往台账里填。
  所以每个产数工具都给了 `--selftest`（造离线假数据、跑真 CLI、对输出的数），
  这里一次跑完，CI 里也跑一遍。

用法：python tools\自测.py
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = ['统计.py', '库状态.py', '漂移.py', '评分卡.py', '分档.py', '规模压力.py', '失手归因.py',
         '可答性.py', '实体簇.py', '改写稳定.py', '设定对比.py', '条件敏感.py', '报分口径.py', '并发压测.py', '写入压测.py', '注入口径.py', '重建一致.py', '判别力.py', '零分档.py', '最后一公里.py', '别名缓存.py', '就绪闸.py', '通道新鲜度.py', '失手图谱.py', '一键复现.py', '拒答阈值.py', '总览.py', '验收.py', '拒答分层.py', '假题难度.py', '拒答分数.py', '金标体检.py']


def main():
    bad = []
    for name in TOOLS:
        p = os.path.join(HERE, name)
        if not os.path.exists(p):
            print('[跳过] %s 不在了' % name)
            continue
        r = subprocess.run([sys.executable, p, '--selftest'], capture_output=True)
        out = (r.stdout + r.stderr).decode('utf-8', 'replace').strip()
        mark = '[OK]' if r.returncode == 0 else '[错]'
        print('%s %-10s %s' % (mark, name, out.replace('\n', ' ') if out else ''))
        if r.returncode != 0:
            bad.append(name)
    print('')
    if bad:
        print('自测不通过：%s' % '、'.join(bad))
        return 1
    print('全部 %d 个工具自测通过' % len(TOOLS))
    return 0


if __name__ == '__main__':
    sys.exit(main())