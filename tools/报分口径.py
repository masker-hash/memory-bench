# -*- coding: utf-8 -*-
r"""报分口径：说「@1 70%」的时候，分母和「是不是真差」有没有写在同一段里？

为什么要有它（2026-12-16 凌晨）：
  这十几轮量出来的规矩，全靠人记：报分要带误差、带样本量、带条件；不许把噪声写成「提升」。
  可规矩一多就一定有人忘——换个人接手、或者三个月后的我自己，很可能又写出「@1 提到 73%」
  而把「100 道里多 1 道、p = 1.000」漏掉。历史上就差点这样写过（0.52 的 +5 曾被当成检索变强）。

  所以把它做成机器检查，进 CI。三条规矩，都能机械判：

  R1 裸分母：出现 `@1` 且同段有百分号，段内必须出现分母（任意 `/数字`、`数字 道/题`、
     英文 `items`）。否则读者只看到 70%，不知道这是 100 道里的 70 道还是 10 道里的 7 道。
     带「区间」的段跳过：那本来就是误差表达；表格行跳过：分档表自带「题数」列。
  R2 把噪声写成提升：段内的数字与「提升／涨／变强／进步／提高／变好」相隔 6 字以内，
     且同段没有 `p =`、`p=`、`不可区分`、`噪声`、`区间`、`±`、`Wilson`，就报。
     这样「证明不了变强」「不再涨」「会不会变好」这类反驳句不会误伤。
  R3 死链：`docs\xxx.md` 这种引用，文件必须存在。

  写 `口径豁免` 四个字的段整段跳过——历史文档的数字改不动，但必须写明为什么留。

用法：
  python tools\报分口径.py            # 扫 README 与 docs 下所有 md
  python tools\报分口径.py --selftest
"""
import argparse
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

DENOM = re.compile(r'/\s*\d+|\d+\s*(道|题)|items|--set\s*\d+|--k\s*\d+')
HEDGE = ['p =', 'p=', '不可区分', '噪声', '区间', '±', 'Wilson']
# 「不是检索变强」「不代表提升」「算不算变好」这类自己就把话说死的，也算写了检验
HEDGE_RE = re.compile(r'(不是|不代表|不能算|不算|算不算|别当|不该写成|证明不了)[^。；\n]{0,8}(变强|提升|提高|进步|变好)')
BOOST = re.compile(r'(提升|提高|涨|变强|进步|变好)[^。；，\n]{0,6}\d|\d[^。；，\n]{0,6}(提升|提高|涨|变强|进步|变好)')
REF = re.compile(r'docs[\\/]([^\s、，。）)]+\.md)')
TOOLREF = re.compile(r'tools[\\/]([^\s、，。）)`]+\.py)')
EXEMPT = '口径豁免'

files = [os.path.join(ROOT, 'README.md'), os.path.join(ROOT, '交接.md')] + sorted(glob.glob(os.path.join(ROOT, 'docs', '*.md')))


def paragraphs(text):
    """按空行切段；表格行与列表行单独成段（各自算一小段），免得一段扫全篇。
    ``` 围起来的代码块整块跳过：那是命令输出，不是给人读的报分。"""
    out, buf = [], []
    fence = False
    for line in text.splitlines():
        if line.strip().startswith('```'):
            fence = not fence
            if buf:
                out.append('\n'.join(buf))
                buf = []
            continue
        if fence:
            continue
        if not line.strip():
            if buf:
                out.append('\n'.join(buf))
                buf = []
            continue
        if line.lstrip().startswith(('|', '-', '*', '#', '>')):
            if buf:
                out.append('\n'.join(buf))
                buf = []
            out.append(line)
        else:
            buf.append(line)
    if buf:
        out.append('\n'.join(buf))
    return out


def sections(text):
    """按 `## ` 标题切小段（返回 [(标题, 正文)]）。分母是「一小节里说过一次就够」的事。"""
    out, title, buf = [], '', []
    for line in text.splitlines():
        if line.startswith('## ') or line.startswith('# '):
            if buf:
                out.append((title, '\n'.join(buf)))
                buf = []
            title = line.lstrip('# ').strip()
            continue
        buf.append(line)
    if buf:
        out.append((title, '\n'.join(buf)))
    return out


# 引号里的是「被提到的词」，不是断言：讲「变好了」这种句子不该算「我们在说变好」
QUOTE = re.compile(r'「[^」]{0,20}」|『[^』]{0,20}』|“[^”]{0,20}”')


def scan(text, name='', need_denom=True, need_toolref=True):
    """返回问题列表 [(规则, 摘录)]。纯函数，自测直接喂字符串。

    R1 按「小节」判分母：同一 ## 小节里出现过分母就算写过（分档、对比表常在表头或前一段交代）；
    带「区间」的段、表格行跳过。
    R2 按「段落」判：数字与提升词必须真的挨着，且同段要有检验/区间/噪声字样。
    R3 全篇判引用是否断链。
    `口径豁免` 二字所在段整段跳过：历史文档的数字改不动，但必须写明为什么留。
    need_denom=False 用于台账（num/den 由 metrics 机器字段保着，人读的 say 不必再重复分母）。
    """
    issues = []
    for title, body in sections(text):
        sec_has_denom = bool(DENOM.search(body))
        for para in paragraphs(body):
            flat = para.replace('\n', ' ')
            if EXEMPT in flat or flat.lstrip().startswith('|'):
                continue
            if need_denom and not sec_has_denom and '@1' in flat and '%' in flat and '区间' not in flat:
                issues.append(('R1 裸分母', (title + '｜' if title else '') + flat[:80]))
            if BOOST.search(QUOTE.sub('□', flat)) and not any(h in flat for h in HEDGE) and not HEDGE_RE.search(flat):
                issues.append(('R2 把差异写成提升', (title + '｜' if title else '') + flat[:80]))
    for m in REF.finditer(text):
        rel = m.group(1)
        if any(c in rel for c in '<>*…'):  # 模板占位，不是真引用
            continue
        if not os.path.exists(os.path.join(ROOT, 'docs', rel)):
            issues.append(('R3 死链', 'docs\\' + rel))
    for m in TOOLREF.finditer(text if need_toolref else ''):
        rel = m.group(1)
        if any(c in rel for c in '<>*…'):
            continue
        if not os.path.exists(os.path.join(ROOT, 'tools', rel)):
            issues.append(('R4 工具引用不存在', 'tools\\' + rel))
    return issues


def count_checked(text):
    """这篇里到底有多少句话被规矩「看见」了——用来证明检查不是空转。"""
    at1 = boost = 0
    for title, body in sections(text):
        for para in paragraphs(body):
            flat = para.replace('\n', ' ')
            if flat.lstrip().startswith('|'):
                continue
            if '@1' in flat and '%' in flat:
                at1 += 1
            if BOOST.search(flat):
                boost += 1
    return at1, boost


def main():
    ap = argparse.ArgumentParser(description='报分口径：同段必须有分母、有检验、引用不断链')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--stats', action='store_true', help='只报「看见多少句」，不判错')
    ap.add_argument('--out', help='把统计与违规清单写成 JSON')
    a = ap.parse_args()
    if a.selftest:
        return selftest()

    if a.stats:
        ta = tb = 0
        n = 0
        for p in files:
            with open(p, encoding='utf-8') as f:
                x, y = count_checked(f.read())
            ta += x
            tb += y
            n += 1
        print('扫 %d 份：带 @1 且带百分号的段落 %d 个，带提升类词的段落 %d 个' % (n, ta, tb))
        return 0
    bad = 0
    at1_paras = boost_paras = 0
    report = {'files': [], 'violations': []}
    for p in files:
        with open(p, encoding='utf-8') as f:
            txt = f.read()
        x, y = count_checked(txt)
        at1_paras += x
        boost_paras += y
        report['files'].append({'file': os.path.relpath(p, ROOT).replace('\\', '/'), 'at1_paras': x, 'boost_paras': y})
        issues = scan(txt, p, need_toolref=(os.path.basename(p) != '交接.md'))
        if not issues:
            continue
        bad += len(issues)
        print('--- %s' % os.path.relpath(p, ROOT))
        for rule, snip in issues:
            print('  [%s] %s' % (rule, snip))
            report['violations'].append({'file': os.path.relpath(p, ROOT).replace('\\', '/'), 'rule': rule, 'snip': snip})

    # 台账的 say / scope 也会被渲染成人看的文字，逐条按「一段」判；摘录带上 claim id
    cp = os.path.join(ROOT, 'bench', 'claims.json')
    if os.path.exists(cp):
        with open(cp, encoding='utf-8') as f:
            data = json.load(f)
        claims = data['claims'] if isinstance(data, dict) else data
        for c in claims:
            for field in ('say', 'scope'):
                for rule, snip in scan(c.get(field) or '', need_denom=False):
                    bad += 1
                    print('--- bench/claims.json %s.%s' % (c.get('id'), field))
                    print('  [%s] %s' % (rule, snip))
                    report['violations'].append({'file': 'bench/claims.json', 'claim': c.get('id'), 'field': field, 'rule': rule, 'snip': snip})
    report.update({'docs': len(files), 'claims': len(claims) if os.path.exists(cp) else 0,
                   'at1_paras': at1_paras, 'boost_paras': boost_paras, 'violations_count': bad})
    if a.out:
        op = a.out if os.path.isabs(a.out) else os.path.join(ROOT, a.out)
        os.makedirs(os.path.dirname(op), exist_ok=True)
        with open(op, 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
        print('写出 %s' % os.path.relpath(op, ROOT))
    print('')
    if bad:
        print('共 %d 处要处理（%d 份文件）' % (bad, len(files)))
        return 1
    print('扫了 %d 份，四条规矩全过' % len(files))
    return 0


def selftest():
    ok = True
    cases = [
        ('@1 70% 是这一版的分', 'R1 裸分母'),
        ('@1 70%（70/100）', None),
        ('@1 70%，100 道真题里 70 道', None),
        ('把 recent 打开后 @1 提升到 73%', 'R2 把差异写成提升'),
        ('@1 从 72 提到 73，p = 1.000，不可区分', None),
        ('这一版比上一版提升 5 道，McNemar p = 0.125', None),
        ('详见 docs\\不存在的文件.md', 'R3 死链'),
        ('复跑用 tools\\不存在.py', 'R4 工具引用不存在'),
        # —— 2026-12-16 全仓首扫踩到的误报，逐条钉成回归 ——
        ('| 档 | 题数 | @1 | 95% 区间 |', None),            # 表头：表自己带题数列
        ('**这条数能分辨多大的差**：@1 61.5–79.0', None),   # 纯区间，不是分数
        ('Our store on v0.51: @1 65%, 92 items', None),      # 英文分母
        ('**4 道的量级证明不了「变强了」**', None),          # 反驳句，数字与词隔太远
        ('到顶，不再涨', None),                              # 没有数字
        ('这一版分数会不会变好？', None),                    # 疑问句，无数字
        ('讲「变好了」的 12 段', None),                       # 引号里的是被提到的词
        ('把 recent 开关打开后 @1 提升 12 道', 'R2 把差异写成提升'),   # 真提升，仍要报
    ]
    # 「口径豁免」要单独验：把关键字放进同一段必须被跳过
    for text, want in cases:
        got = scan(text)
        rules = [g[0] for g in got]
        if want is None:
            if rules:
                print('  [错] 这段不该报：%r → %s' % (text, rules))
                ok = False
        elif want not in rules:
            print('  [错] %r 该报「%s」，实际 %s' % (text, want, rules))
            ok = False
    exempt = '这一版 @1 70%，历史数字不再改。口径豁免：旧发版文案，已随 0.53 重写。'
    if [g[0] for g in scan(exempt)]:
        print('  [错] 带「口径豁免」的段不该报')
        ok = False
    print('  自测%s' % ('通过' if ok else '不通过'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main() or 0)