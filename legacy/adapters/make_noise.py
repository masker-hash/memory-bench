# -*- coding: utf-8 -*-
"""生成「噪声分档」：同一套 62 道题，把语料池从 118 条扩到 318 / 1118 条，看分数掉多少。

噪声设计（这一条很关键，写错了整档就废）：
- 全部是**别人家、别人手上的事**（老周、小许、陈姐…），主语一次都不出现「我」；
- 话题和真题同域（路由器、扫地机、床单、体检、搬家、出游、内存…），所以是「近邻干扰」，不是随便塞乱码；
- 数值和真题的真值故意都不一样，不会凭空造出第二个「正确答案」。

输出：bench\\v2_noise200\\ 、bench\\v2_noise1000\\（各自带 corpus.jsonl + 两个题库文件）
用法：python make_noise.py
"""
import io
import json
import os

B = r"F:\AI-WORK\记忆库\题库-外挂\bench"
V2 = os.path.join(B, "v2")

NAMES = ["老周", "老韩", "小许", "阿亮", "陈姐", "老赵", "小李", "老王",
         "小潘", "阿峰", "老马", "小徐", "阿杰", "老高", "小唐", "阿文",
         "老宋", "小曾", "阿超", "老丁", "小顾", "阿凯", "老薛", "小汪",
         "阿楠", "老鲁", "小谭", "阿龙", "老袁", "小霍", "阿泽", "老曹",
         "小阮", "阿彬", "老蒋", "小崔", "阿辉", "老夏", "小洪", "阿康"]

V = {
    "router": ["华为 AX3", "小米 AX3000T", "TP-Link XDR3010", "华硕 AX56U", "网件 R7000", "中兴 AX3000"],
    "phone": ["12+256 的", "8+128 的", "16+512 的", "8+256 的", "12+512 的"],
    "ram": ["8G", "16G", "32G", "64G"],
    "inch": ["21", "23.8", "24", "27", "32"],
    "pet": ["布丁", "花卷", "豆豆", "年糕", "可乐"],
    "vac": ["科沃斯", "石头", "追觅", "米家"],
    "wash": ["一个月", "两周", "三周", "一个半月"],
    "month": ["三月", "五月", "七月", "九月", "十一月"],
    "city": ["西安", "厦门", "长沙", "昆明", "哈尔滨", "洛阳"],
    "coffee": ["美式", "拿铁", "手冲", "速溶"],
    "sleep": ["十点", "十一点", "十二点", "十点半"],
    "ball": ["周一", "周三", "周五", "周日"],
    "fee": ["一千八", "两千三", "三千一", "两千六"],
    "bb": ["电信 300M", "联通 500M", "移动 1000M", "广电 200M"],
    "fridge": ["鸡蛋和牛奶", "速冻水饺", "酸奶和水果", "剩菜和啤酒"],
    "app": ["随手记", "鲨鱼记账", "一木记账", "Excel"],
    "day": ["每月 5 号", "每月 10 号", "每季度末", "每月 25 号"],
    "proj": ["星桥", "南山二期", "云栖", "临港改造"],
    "meet": ["周二上午", "周四下午", "周五上午", "周一晚上"],
    "disk": ["1T", "2T", "4T", "500G"],
    "year": ["2015", "2017", "2019", "2021"],
    "birth": ["正月里", "四月底", "六月中", "十月末"],
    "pick": ["菜鸟驿站", "门卫室", "快递柜", "隔壁小卖部"],
}

FACTS = [
    ("{n}家的路由器", "{n}家路由器是{v}，用了两年多没出过毛病。", "router"),
    ("{n}换手机", "上个月{n}把手机换成了{v}，说拍照比原来强不少。", "phone"),
    ("{n}的台机", "{n}的台式机是 i5 配{v}内存，主要拿来打游戏。", "ram"),
    ("{n}的显示器", "{n}工位上那台显示器是{v}寸的，说看着有点小。", "inch"),
    ("{n}家的猫", "{n}家那只猫叫{v}，特别怕生，来人就往床下钻。", "pet"),
    ("{n}家的扫地机", "{n}家扫地机是{v}的，一周跑三次。", "vac"),
    ("{n}换洗的频率", "{n}家床单被套{v}洗一次，说太懒了。", "wash"),
    ("{n}去体检", "{n}上个月去体检，说血脂有点高，被医生说了。", "month"),
    ("{n}搬家", "{n}去年{v}搬的家，东西到现在还没拆完。", "month"),
    ("{n}国庆出门", "{n}国庆带娃去了{v}，回来堵了六个小时。", "city"),
    ("{n}喝咖啡", "{n}只喝{v}，不加糖，一天两杯。", "coffee"),
    ("{n}作息", "{n}一般{v}就睡了，早上六点起。", "sleep"),
    ("{n}打球", "{n}每周{v}打一次羽毛球，场地费 AA。", "ball"),
    ("{n}家的物业费", "{n}家物业费一年{v}块，说涨价了。", "fee"),
    ("{n}家的宽带", "{n}家宽带是{v}的，测速总不达标。", "bb"),
    ("{n}家冰箱", "{n}家冰箱里常年放着{v}，基本不动。", "fridge"),
    ("{n}记账", "{n}用{v}记账，记了三年，说每月能省几百。", "app"),
    ("{n}公司报销", "{n}说他们公司报销要在{v}之前交，过了就等下月。", "day"),
    ("{n}手上的项目", "{n}手上的项目叫{v}，卡在客户验收那一步。", "proj"),
    ("{n}他们组周会", "{n}他们组周会挪到{v}了，因为有人要接孩子。", "meet"),
    ("{n}的备用机", "{n}还有一台备用机，内存{v}，只用来收验证码。", "ram"),
    ("{n}买硬盘", "{n}买了个{v}的移动硬盘存素材，说终于不用删了。", "disk"),
    ("{n}的驾照", "{n}驾照是{v}年拿的，到现在没怎么开过。", "year"),
    ("{n}的生日", "{n}生日在{v}，每年都叫一桌人吃饭。", "birth"),
    ("{n}收快递", "{n}的快递都放{v}，有时候放三天才去拿。", "pick"),
]


def noise(n):
    out = []
    for i, name in enumerate(NAMES[:n]):
        for j, (title, body, slot) in enumerate(FACTS):
            vals = V[slot]
            out.append({
                "id": "x%03d" % (i * len(FACTS) + j + 1),
                "kind": "noise",
                "title": title.format(n=name),
                "content": body.format(n=name, v=vals[(i * 7 + j) % len(vals)]),
                "t": "2026-%02d-%02d" % (1 + (j % 11), 5 + (i % 20)),
            })
    return out


def load(p):
    with io.open(p, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def main():
    base = load(os.path.join(V2, "corpus.jsonl"))
    for tag, n in (("v2_noise200", 8), ("v2_noise1000", 40)):
        d = os.path.join(B, tag)
        os.makedirs(d, exist_ok=True)
        rows = base + noise(n)
        with io.open(os.path.join(d, "corpus.jsonl"), "w", encoding="utf-8", newline="\n") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        for fn in ("questions.jsonl", "questions_absent.jsonl"):
            with io.open(os.path.join(V2, fn), encoding="utf-8") as f, \
                 io.open(os.path.join(d, fn), "w", encoding="utf-8", newline="\n") as g:
                g.write(f.read())
        print("%s：语料 %d 条（真语料 %d + 噪声 %d）" % (tag, len(rows), len(base), len(rows) - len(base)))

    # 自检：噪声里不许出现「我」，也不许和真题金标撞同一个 id
    for tag in ("v2_noise200", "v2_noise1000"):
        rows = load(os.path.join(B, tag, "corpus.jsonl"))
        bad = [r["id"] for r in rows if r["kind"] == "noise" and "我" in r["content"]]
        assert not bad, "噪声里出现了「我」：%s" % bad[:5]
        assert len({r["id"] for r in rows}) == len(rows), "id 有重复"
    print("自检过：噪声主语都是别人，没有 id 冲突")


if __name__ == "__main__":
    main()
