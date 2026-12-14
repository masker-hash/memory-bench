# -*- coding: utf-8 -*-
r"""统计：Wilson 区间 + McNemar 精确检验，只这两个，不引第三方库。

为什么单独一个文件（2026-12-15）：
  Rust 那边 `stats.rs` 早就有这两样（台账 C-020 的 60.4–78.1、C-021 的 p=0.125 都是它当场复算的）。
  可真正往外写数的 Python 工具（`评分卡.py` 拼假题的 0/14、`漂移.py` 说差几道）手里没有，
  只能靠人脑补「0/14 到底能不能读成完美」。补一份，但**不许自成一套**：

  自测里钉死了 Rust 那边已经对外说过的值（70/100 → 60.4–78.1、4 救 0 丢 → 0.125、
  7 救 2 丢 → 0.1797、0/100 上限 3.7、100/100 下限 96.3）。两边哪天不一致，自测当场红——
  不然就会出现「卡里写 60.4–78.1、台账复算出 60.5–78.0」这种谁也说不清的账。

用法：
  from 统计 import wilson, mcnemar, discriminate
  lo, hi = wilson(0, 14)        # (0.0, 21.5)  百分比
  p = mcnemar(3, 0)             # 0.25
  ok, why = discriminate(3, 0)  # (False, '不可区分：…')
"""
import math

Z = 1.959964  # 95%，与 Rust 侧同一个常数


def wilson(k, n, z=Z):
    """Wilson 区间，返回百分比 (lo, hi)。n<=0 时给 (0.0, 100.0)，不抛、不出 NaN。
    不用「比例 ± 1.96 倍标准差」：0 道命中或全对时那个会算出负数、超过 100%。"""
    k = float(k)
    n = float(n)
    if n <= 0:
        return (0.0, 100.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(max(0.0, c - h) * 100, 1), round(min(1.0, c + h) * 100, 1))


def mcnemar(b, c):
    """成对精确检验：b 是「这次中、那次不中」的题数，c 是反过来的。只数翻过来的那几道。
    同一批题之间不独立，拿两个比例做检验会高估显著性。"""
    b, c = int(b), int(c)
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(0, k + 1)) / float(2 ** n)
    return min(1.0, 2 * tail)


def discriminate(b, c, alpha=0.05):
    """一句话判定：这点翻转到不到「能说整卷真动了」。
    返回 (是否可区分, 人话)。n=100 时门槛是 6 道同向——5 道 p=0.0625 还不够。"""
    p = mcnemar(b, c)
    if b + c == 0:
        return (False, '一道没翻：两份逐题相同')
    if p < alpha:
        return (True, '可区分（p = %.3f）：%d 道同向翻，整卷确实动了，不是抽题噪声' % (p, max(b, c)))
    return (False, '不可区分（p = %.3f）：%d 对 %d 这么点翻转换个库也会出现，别当提升或退步报'
            % (p, b, c))


def fisher(a, b, c, d):
    """两比例精确检验（Fisher 双侧）：表 [[a, b], [c, d]]，a/c 是两组各自命中。
    **别用「区间重叠」判两组强弱**：区间重叠是保守到没用的判据——重叠了也可能显著，
    不重叠也可能不显著。不同组的题不是同一批题，所以这里不能用配对检验（McNemar）。"""
    n = a + b + c + d
    r1, r2, c1 = a + b, c + d, a + c
    if n == 0:
        return 1.0

    def prob(x):
        return math.comb(r1, x) * math.comb(r2, c1 - x) / float(math.comb(n, c1))

    lo, hi = max(0, c1 - r2), min(r1, c1)
    obs = prob(a)
    tot = 0.0
    for x in range(lo, hi + 1):
        px = prob(x)
        if px <= obs * (1 + 1e-9):
            tot += px
    return min(1.0, tot)


def selftest():
    ok = True

    def eq(got, want, what):
        nonlocal ok
        if abs(got - want) > 0.051:
            print('  [错] %s：算成 %s，该是 %s' % (what, got, want))
            ok = False

    # 一、与 Rust stats.rs / 台账 C-020、C-021 已对外说过的数逐条对齐
    eq(wilson(70, 100)[0], 60.4, '70/100 下限（C-020 写 60.4）')
    eq(wilson(70, 100)[1], 78.1, '70/100 上限（C-020 写 78.1）')
    eq(wilson(0, 100)[1], 3.7, '0/100 上限（Rust 注释 3.70）')
    eq(wilson(100, 100)[0], 96.3, '100/100 下限（Rust 注释 96.30）')
    eq(mcnemar(4, 0), 0.125, '4 救 0 丢（C-021 写 0.125）')
    eq(mcnemar(7, 2), 0.1797, '7 救 2 丢（Rust 断言写 0.1797）')

    # 二、边界：两端不许越界
    if wilson(0, 100)[0] != 0.0 or wilson(100, 100)[1] != 100.0:
        print('  [错] 0/100 下限必须恰为 0、100/100 上限必须恰为 100')
        ok = False
    lo0, hi0 = wilson(0, 0)
    if (lo0, hi0) != (0.0, 100.0):
        print('  [错] n=0 该给 0–100，不能崩：%s' % ((lo0, hi0),))
        ok = False

    # 三、样本放大必须更窄（同样的比例）
    w100 = wilson(65, 100)
    w1000 = wilson(650, 1000)
    if not (w1000[1] - w1000[0] < w100[1] - w100[0]):
        print('  [错] 650/1000 的区间该比 65/100 窄：%s vs %s' % (w1000, w100))
        ok = False

    # 四、「差几道才算真差」这条规矩本身
    eq(mcnemar(10, 0), 0.002, '10 道同向（Rust 注释约 0.002）')
    if not (mcnemar(6, 0) < 0.05 <= mcnemar(5, 0)):
        print('  [错] 门槛该是 6 道：6 道 p=%.4f 该显著、5 道 p=%.4f 该不显著'
              % (mcnemar(6, 0), mcnemar(5, 0)))
        ok = False
    if discriminate(5, 0)[0] or not discriminate(6, 0)[0]:
        print('  [错] discriminate 在 5/6 道上判反了')
        ok = False
    if mcnemar(0, 0) != 1.0 or mcnemar(3, 3) != 1.0:
        print('  [错] 两边一样多、或一道没翻，p 必须顶到 1.0')
        ok = False

    # 五、0/14 这个「假题完美拒答」的天花板：上界必须是 21.5，不是 0
    eq(wilson(0, 14)[1], 21.5, '0/14 上限（0 次命中不等于 0 风险）')
    eq(wilson(8, 14)[0], 32.6, '8/14 下限')
    eq(wilson(8, 14)[1], 78.6, '8/14 上限')

    # 六、两组比较用 Fisher，不用「区间重叠」
    eq(fisher(3, 0, 0, 3), 0.1, '3/3 对 0/3（教科书值 0.1）')
    eq(fisher(6, 4, 4, 6), 0.6563, '6/10 对 4/10（两比例几乎一样，p 该大）')
    eq(fisher(12, 12, 18, 4), 0.0324, '冲突/更新类 vs 时间/事件类（本轮真数据）')
    if fisher(0, 3, 0, 3) != 1.0:
        print('  [错] 两组一模一样时 p 必须顶到 1.0')
        ok = False

    print('  自测%s（与 Rust stats.rs 的六个对外值逐个对齐）' % ('通过' if ok else '不通过'))
    return 0 if ok else 1


if __name__ == '__main__':
    import sys
    sys.exit(selftest())