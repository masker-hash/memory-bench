# -*- coding: utf-8 -*-
r"""规模压力：把语料从 118 条灌到 518 条，看 70% 掉多少。

为什么要有它（2026-12-15）：
  题库只在 118 条语料上量过。真实用户的库是几千条。118 条时候选池小得离谱：
  @5 的随机命中率是 5/118=4%，所以 @5 99% 几乎是白送的。**这套分到底是不是「小池子里的好看」，
  没人量过。**

  这轮只量**规模本身**：加 400 条「别人的事」（同事的旅行、表弟的摩托、客户的合同…），
  刻意避开主人自己的设备、家人、项目，也不制造新的同实体候选。理由：若同时引入「别人家的路由器」
  这类同实体干扰，分数掉了就分不清是「池子变大」还是「题目变歧义」。歧义那一层要重写题，
  另开一轮。

用法：
  python tools\规模压力.py --noise 400 --out bench\results\corpus_noise400.jsonl
  python tools\假题重测.py --base http://127.0.0.1:7820 --token <t> ^
      --corpus bench\results\corpus_noise400.jsonl --out bench\results\v52_114_noise400.json
"""
import argparse
import io
import json
import os
import random

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# 不许出现的词：这些是主人自己的东西/家人/项目，出现在噪声里就会变成「同实体干扰」，
# 把「规模」和「歧义」两件事搅在一起。宁可噪声单调，也别悄悄改题目难度。
BAN = ['NAS', '路由器', '内存', '显卡', '硬盘', '笔记本', '台式机', '手机', '键盘', '显示器',
       '打印机', '空调', '猫', '狗', '生日', '物业', '报销', '搬家', '装修', '咖啡', '快递',
       '周会', '驾照', '记账', '对账', '云盘', '密码', '打车', '买菜', '爸妈', '弟弟', '爱人',
       '青禾', '球', '扫地', '纪念日', '结婚', '洗', '屏', '书房的']

WHO = ['同事老周', '同事小林', '大学同学阿俊', '表弟', '邻居阿姨', '房东', '客户王总',
       '前同事小唐', '钓友老马', '高中同学阿May', '楼下便利店老板', '表哥', '合作方老陈']
WHAT = [
    ('fact', '旅行行程', ['去北海道的机票是 10 月 3 号早班，回程 10 号，酒店订在薄野，两晚 1800。',
                        '十月去了一趟成都，高铁四个半小时，住在春熙路附近，一晚 420。',
                        '签证材料交上去第 9 个工作日下来的，有效期到 2028 年。']),
    ('fact', '孩子的学校', ['孩子今年上二年级，班主任姓吴，班里 38 个人。',
                          '幼儿园一个月 3200，含午饭，接得晚另算 15 块一小时。']),
    ('fact', '摩托车保养', ['那台踏板车 5000 公里一保，换机油加滤芯一次 260。',
                          '摩托的交强险每年 320，去年在城西那家买的。']),
    ('fact', '私教课', ['私教课 12 节打包 3600，一次 50 分钟，教练姓何。',
                      '体验课是免费的，第二次开始按次算，180 一次。']),
    ('fact', '合同金额', ['那单合同含税 47 万，分三期付，最后一期验收后 30 天。',
                        '报价单改了三版，最后定在 32.8 万，不含硬件。']),
    ('fact', '婚礼', ['婚礼定在明年 5 月 18 号，桌数先报 18 桌，酒店能加到 22。',
                    '随礼一般 600，关系近的 1000，去年一共出了 7 次。']),
    ('fact', '租房水电', ['房租一个月 4200，押一付三，水电按表算，上个月电费 213。',
                        '房子是 89 平两居，朝向东南，明年 3 月到期。']),
    ('fact', '二手交易', ['相机是二手买的，机身 5800，快门数两万多。',
                        '镜头挂闲鱼 1900 出了，见面交易的，对方验了半小时。']),
    ('fact', '读书会', ['读书会两周一次，固定在周四晚上，一次两小时。',
                      '这个月读的是《置身事内》，下次轮到人讲第三章。']),
    ('fact', '露营装备', ['帐篷是四人款，重 4.2 公斤，搭起来要 15 分钟。',
                        '睡袋标温 -5 度，实际零下二度就有点顶不住。']),
    ('fact', '看牙', ['那颗牙做了根管，前后去了四次，一共 4200。',
                    '正畸方案报价 2.6 万，分 24 期，每期 1080。']),
    ('fact', '体检', ['体检套餐 1280，含胸部 CT，报告 5 个工作日出。',
                    '去年体检查出轻度脂肪肝，医生让少喝含糖饮料。']),
    ('fact', '眼镜', ['眼镜是防蓝光的，镜片 680，框 420，配了两副。',
                    '隐形眼镜月抛，一盒 6 片 89，用一个月。']),
    ('fact', '耳机音箱', ['耳机是降噪款，通勤戴着能挡住八成噪音。',
                        '那对音箱是二手收的，1200，接电脑要转接头。']),
    ('pref', '饮食偏好', ['不吃香菜，也不吃动物内脏，火锅只点鸳鸯。',
                        '早上必须一杯热的，晚上不碰主食。']),
    ('pref', '作息习惯', ['习惯把事攒到晚上做，白天效率低。',
                        '周末尽量不出门，能在家就在家。']),
    ('pref', '出行偏好', ['出差不坐红眼航班，宁可多花两百坐白天的。',
                        '地铁能到就不叫车，超过 40 分钟才考虑叫一辆。']),
    ('pref', '沟通方式', ['跟我对接最好发文字，别打电话。',
                        '开会喜欢先看材料，不喜欢现场听人念。']),
    ('pref', '消费习惯', ['买大件前会先放购物车三天，三天后还想要才买。',
                        '不爱办卡，健身房那种年卡一律不办。']),
    ('event', '换工作', ['那是 2025 年 3 月的事，提离职到入职隔了三周。',
                      '换工作那阵子通勤多花四十分钟，后来习惯了。']),
    ('event', '出差', ['上个月去深圳三天，住在会展中心那边，来回机票 2100。',
                    '那次出差赶上台风，航班延误了五个小时。']),
    ('event', '聚餐', ['上次聚餐十来个人，人均 180，最后 AA 的。',
                    '年底那顿是公司请的，在一家做江浙菜的馆子。']),
    ('event', '维修', ['热水器修了一次，换了个加热棒 260。',
                    '门锁换了一次，师傅上门 150，锁芯 320。']),
    ('doc', '会议纪要', ['开会定了三件事：排期往后挪一周、预算按原样、下周给初稿。',
                      '对方提了两个问题：接口谁维护、上线后谁值班。']),
    ('doc', '需求说明', ['需求里写的是支持导出，没说要支持批量，边界得再确认。',
                      '这一版的验收标准是：能用、不报错、有说明。']),
    ('fact', '养花', ['阳台那几盆多肉一个月浇一次，夏天遮阴。',
                    '买的营养土 5 升 29，掺了三成颗粒。']),
    ('fact', '做饭', ['常做的是番茄牛腩，牛腩先焯水再炖一个半小时。',
                    '那口锅是铸铁的，重是重，保温好。']),
    ('fact', '跑步', ['一般跑 5 公里，配速 6 分半，一周三次。',
                    '跑鞋 800 多一双，大概 600 公里换。']),
    ('fact', '英语课', ['英语课一周两次，线上一对一，一次 25 分钟。',
                      '报的是一年包，12800，可以冻结两次。']),
    ('fact', '租房中介', ['中介费是半个月房租，2100，签合同当天付。',
                        '看房看了六套，最后选的是离地铁 600 米那套。']),
]


def gen(noise, seed):
    rnd = random.Random(seed)
    dates = ['2024-%02d-%02d', '2025-%02d-%02d', '2026-%02d-%02d']
    out = []
    for i in range(noise):
        kind, topic, samples = WHAT[rnd.randrange(len(WHAT))]
        who = WHO[rnd.randrange(len(WHO))]
        body = samples[rnd.randrange(len(samples))]
        content = '%s%s' % (who, body) if rnd.random() < 0.7 else body
        d = dates[rnd.randrange(len(dates))]
        t = d % (rnd.randint(1, 12), rnd.randint(1, 28))
        out.append({'id': 'n%03d' % (i + 1), 'kind': kind,
                    'title': '%s·%s' % (topic, who) if rnd.random() < 0.5 else topic,
                    'content': content, 't': t})
    return out


def main():
    ap = argparse.ArgumentParser(description='规模压力：给语料加一批「别人的事」，量池子变大后掉多少')
    ap.add_argument('--noise', type=int, default=400)
    ap.add_argument('--seed', type=int, default=7)
    ap.add_argument('--out', default='')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    out = a.out or os.path.join(ROOT, 'bench', 'results', 'corpus_noise%d.jsonl' % a.noise)

    base = [json.loads(l) for l in io.open(os.path.join(ROOT, 'bench', 'v2', 'corpus.jsonl'),
                                           encoding='utf-8') if l.strip()]
    noise = gen(a.noise, a.seed)
    bad = [w for w in BAN if any(w in c['content'] or w in c['title'] for c in noise)]
    if bad:
        raise SystemExit('噪声里带了禁词（会变成同实体干扰）：%s' % '、'.join(bad))
    ids = {c['id'] for c in base} | {c['id'] for c in noise}
    if len(ids) != len(base) + len(noise):
        raise SystemExit('id 撞了')
    with io.open(out, 'w', encoding='utf-8', newline='\n') as f:
        for c in base + noise:
            f.write(json.dumps(c, ensure_ascii=False) + '\n')
    print('写了 %s：%d 条语料（原 %d + 噪声 %d，种子 %d）'
          % (out, len(base) + len(noise), len(base), len(noise), a.seed))
    print('接着跑：python tools\\假题重测.py --base <空库> --token <t> --corpus %s --out <成绩单>' % out)


def selftest():
    """三条：同种子必须一模一样；禁词一条都不许有；id 不许跟原语料撞。"""
    ok = True
    a, b = gen(120, 7), gen(120, 7)
    if a != b:
        print('  [错] 同种子两次生成不一样，结果没法复现')
        ok = False
    c = gen(120, 8)
    if a == c:
        print('  [错] 换种子生成的东西一样，说明种子没生效')
        ok = False
    bad = [w for w in BAN if any(w in x['content'] or w in x['title'] for x in a)]
    if bad:
        print('  [错] 噪声里出现禁词：%s' % '、'.join(bad))
        ok = False
    base = [json.loads(l) for l in io.open(os.path.join(ROOT, 'bench', 'v2', 'corpus.jsonl'),
                                           encoding='utf-8') if l.strip()]
    bid = {x['id'] for x in base}
    if bid & {x['id'] for x in a}:
        print('  [错] 噪声 id 跟原语料撞了')
        ok = False
    for x in a[:5]:
        if len(x['content']) < 10 or not x['title'] or not x['t']:
            print('  [错] 有条目字段不齐：%s' % x)
            ok = False
    print('  自测%s（%d 条噪声，禁词 %d 个）' % ('通过' if ok else '不通过', len(a), len(BAN)))
    return 0 if ok else 1


if __name__ == '__main__':
    import sys
    sys.exit(main() or 0)