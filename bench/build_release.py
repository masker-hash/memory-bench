# -*- coding: utf-8 -*-
"""【已停用：0.24 时代的手工打包脚本，别再跑它】

它现在跟源文件对不上，跑下去会产出一个自称 0.24、指纹写着老值的包：
  · 源文档 README_v2.md 还停在 0.24，脚本里那条 56.5% 的替换文本已经不存在，第一步就断言失败
  · 只复制四页，题库清单.html 与 index.html 都不在它清单里
  · 会把 _发布 整个改名成 _发布_v23bak，半路失败就留下一半新一半旧
  · LICENSE 段把 0.23 改成 0.24，会把 0.25 的许可文件改回旧版本号

发布包现在手工维护，改完页面用这三步验：
  python tools/页面一致性检查.py     # 两处副本、入口页、脚本语法
  python bench/_发布/发布自检.py      # 37 项
  指纹应为 06577d22d916335a（92 全题）、9283479580288d26（78 真题）

下面保留原逻辑只为留档；真要恢复自动打包，先把上面四件事逐条对齐 0.25。

---- 以下为原说明 ----
把 bench 目录打成对外发布包 _发布\（可重复执行）。

用法：python build_release.py
做四件事：
1. 复制文档 / 判分脚本 / 题库 / 四个网页
2. 去掉出题备注（note 字段），另存为 审校备注.jsonl
3. 抹掉作者本机痕迹（路径、内网 IP、账号名），隐藏成绩上传按钮
4. 跑判分脚本自检，失败就报错退出
"""
import io, json, os, shutil, subprocess, sys

BENCH = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BENCH, '_发布')
BAK = os.path.join(BENCH, '_发布_v23bak')


def read(p):
    return io.open(p, encoding='utf-8').read()


def write(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    io.open(p, 'w', encoding='utf-8', newline='').write(s)


def sub(s, a, b, n=1):
    c = s.count(a)
    assert c == n, '替换失败 %r 出现 %d 次（期望 %d）' % (a[:60], c, n)
    return s.replace(a, b)


# ---------- 0. 清目录 ----------
if os.path.isdir(BAK):
    shutil.rmtree(BAK)
if os.path.isdir(OUT):
    os.rename(OUT, BAK)
os.makedirs(OUT)

# ---------- 1. 文档与脚本 ----------
shutil.copy(os.path.join(BENCH, 'AGENT.md'), os.path.join(OUT, 'AGENT.md'))
shutil.copy(os.path.join(BENCH, 'README_v2.md'), os.path.join(OUT, 'README.md'))
shutil.copy(os.path.join(BENCH, 'CHANGELOG.md'), os.path.join(OUT, 'CHANGELOG.md'))
shutil.copy(os.path.join(BENCH, 'LICENSE'), os.path.join(OUT, 'LICENSE'))
shutil.copy(os.path.join(BENCH, '判分.py'), os.path.join(OUT, '判分.py'))
if os.path.isfile(os.path.join(BAK, '打开网页.bat')):
    shutil.copy(os.path.join(BAK, '打开网页.bat'), os.path.join(OUT, '打开网页.bat'))

# 1b. 参照成绩跟上最新一次实测（2026-12-11 真库 78 道：59/78）
s = read(os.path.join(OUT, 'README.md'))
s = sub(s, '**作者自己的 Z.mnemo 56.5%**：35/62，前三 87.1%，前五 93.5%。',
        '**作者自己的 Z.mnemo 75.6%**：59/78（78 道口径），前三 88.5%。')
s = sub(s, '这三个数只说明一件事：',
        '上面及格线与 Sys2 是 62 道老口径，作者的数是 78 道口径，两者不能直接横比。\n\n这三个数只说明一件事：')
write(os.path.join(OUT, 'README.md'), s)

s = read(os.path.join(OUT, 'AGENT.md'))
s = sub(s, '成绩 56.5%（35/62）', '成绩 75.6%（59/78），前三 88.5%')
write(os.path.join(OUT, 'AGENT.md'), s)

# ---------- 2. 题库：去 note，生成审校备注 ----------
os.makedirs(os.path.join(OUT, 'v2'))
notes = []
for name in ('questions.jsonl', 'questions_absent.jsonl'):
    lines = [l for l in read(os.path.join(BENCH, 'v2', name)).splitlines() if l.strip()]
    out = []
    for l in lines:
        d = json.loads(l)
        note = d.pop('note', '')
        notes.append({'id': d['id'], 'band': d.get('band', ''), 'note': note})
        out.append(json.dumps(d, ensure_ascii=False))
    write(os.path.join(OUT, 'v2', name), '\n'.join(out) + '\n')
shutil.copy(os.path.join(BENCH, 'v2', 'corpus.jsonl'), os.path.join(OUT, 'v2', 'corpus.jsonl'))
write(os.path.join(OUT, '审校备注.jsonl'),
      '\n'.join(json.dumps(x, ensure_ascii=False) for x in notes) + '\n')

# ---------- 3. 四个网页（一律脱敏后再写） ----------
HIDE = '<style>#fbBtn,.fbfoot{display:none!important}</style>\n'
os.makedirs(os.path.join(OUT, 'web'))

# 发布包里绝对不许留下的东西：作者本机路径、内网/穿透地址、私人账号、令牌、内部收集端口
BANNED = [
    ('本机路径', 'AI-WORK'),
    ('本机路径', 'C:\\Users'),
    ('用户名', '17656'),
    ('内网地址', '192.168.'),
    ('穿透地址', '100.64.'),
    ('穿透地址', '100.73.'),
    ('穿透地址', '100.124.'),
    ('私人账号', 'zzgg'),
    ('不存在的仓库', 'memory-bench-scores'),
    ('NAS 口令', 'zg761103'),
    ('令牌', 'mcp_cf0482'),
    ('令牌', 'dbb_99f1'),
    ('令牌', 'psn_93393'),
    ('令牌', 'hook_75ad'),
    ('内部收集端口', '127.0.0.1:7791'),
]


def scan(s, tag):
    bad = ['%s(%s)' % (n, k) for n, k in BANNED if k in s]
    assert not bad, '%s 没脱干净：%s' % (tag, '、'.join(bad))
    print('  脱敏检查 %s：干净' % tag)


def desens(s, tag):
    """把私人仓库/账号的链接换成占位，再统一扫一遍。"""
    for a, b in (('https://github.com/masker-hash/memory-bench-scores', 'https://github.com/你的账号/你的仓库'),
                 ('github.com/masker-hash/memory-bench-scores', 'github.com/你的账号/你的仓库'),
                 ('github.com/masker-hash/mnemo', 'github.com/你的账号/你的库')):
        s = s.replace(a, b)
    scan(s, tag)
    return s

# 3.1 跑分页
s = read(os.path.join(BENCH, '记忆库评测器.html'))
s = sub(s,
        "   想自己收成绩（比如作者本机），在页面里写 window.MB_UPLOAD_BASE='http://127.0.0.1:7791'。 */",
        "   想自己收成绩，在页面里写 window.MB_UPLOAD_BASE='http://你的收集服务:端口'。 */")
s = sub(s,
        '  <button data-v="http://127.0.0.1:7788">Z.mnemo · 装在这台电脑<br><span>http://127.0.0.1:7788</span></button>\n'
        '  <button data-v="http://100.64.0.10:7788">Z.mnemo · 装在 NAS 上<br><span>http://100.64.0.10:7788</span></button>\n',
        '  <button data-v="http://127.0.0.1:7788">记忆库装在这台电脑<br><span>http://127.0.0.1:7788</span></button>\n')
s = sub(s,
        '题库在 F:\\AI-WORK\\记忆库\\题库-外挂\\bench\\ 这个文件夹：AGENT.md 是说明；',
        '题库就在这个文件夹里（AGENT.md 旁边）：AGENT.md 是说明；')
s = sub(s, '<button id="fbBtn" onclick="fbOpen()">', HIDE + '<button id="fbBtn" onclick="fbOpen()">')
s = s.replace('http://192.168.1.10:7788', 'http://那台机器的IP:7788')
s = sub(s, "'Z.mnemo（我做的）'", "'Z.mnemo（这套库）'")
s = sub(s, 'placeholder="比如：github.com/masker-hash/mnemo，或者只写 masker-hash/mnemo"',
        'placeholder="比如：github.com/你的账号/你的库，或者只写 账号/库名"')
s = desens(s, '跑分页')
write(os.path.join(OUT, 'web', '记忆库评测器.html'), s)

# 3.1b LICENSE 版本号
lc = read(os.path.join(OUT, 'LICENSE'))
lc = lc.replace('0.23', '0.24')
lc = sub(lc, '来源 https://github.com/masker-hash/memory-bench-scores', '来源：随包提供的 0.24 题库（v2/ 与 web/ 目录）')
write(os.path.join(OUT, 'LICENSE'), lc)

# 3.2 报告页（原样，只藏上传按钮——它没有）
s = read(os.path.join(BENCH, '体检报告.html'))
s = desens(s, '报告页')
write(os.path.join(OUT, 'web', '体检报告.html'), s)

# 3.3 横评页
s = read(os.path.join(BENCH, '别人跑出来多少.html'))
s = sub(s, "window.MB_UPLOAD_BASE || 'http://192.168.1.10:7791'", "window.MB_UPLOAD_BASE || ''")
s = sub(s,
        '公开成绩收集处：<a href="https://github.com/masker-hash/memory-bench-scores" target="_blank" style="color:var(--accent)">github.com/masker-hash/memory-bench-scores</a>',
        '成绩收集处还没开，这一栏先空着；你自己跑的本机成绩不受影响。')
s = sub(s,
        'placeholder="比如：github.com/zzgg008/mnemo，或者只写 zzgg008/mnemo"',
        'placeholder="比如：github.com/你的账号/你的库，或者只写 账号/库名"')
s = sub(s, '<button id="fbBtn" onclick="fbOpen()">', HIDE + '<button id="fbBtn" onclick="fbOpen()">')
s = desens(s, '横评页')
write(os.path.join(OUT, 'web', '别人跑出来多少.html'), s)

# 3.4 接入页
s = read(os.path.join(BENCH, '接入你的库.html'))
s = desens(s, '接入页')
write(os.path.join(OUT, 'web', '接入你的库.html'), s)

# ---------- 4. 自检 ----------
tmp = os.path.join(os.environ.get('TEMP', '.'), 'relcheck')
if os.path.isdir(tmp):
    shutil.rmtree(tmp)
shutil.copytree(OUT, tmp)
r = subprocess.run([sys.executable, '判分.py', '--selftest'], cwd=tmp,
                   capture_output=True, text=True, encoding='utf-8', errors='replace')
print(r.stdout.strip() or r.stderr.strip())
assert r.returncode == 0, '自检没过，发布包不能用'

# ---------- 5. 发布说明 ----------
RELEASE_NOTE = '''# 这是一包什么

记忆库检索评测题库 0.24 的完整发布包。**先私有，不公开。**

- 全量指纹：`a51331be105089a6`（78 道真题 + 14 道假题 = 92 道）
- 62 道老口径指纹：`188e519c1c2f2a31`（和 0.23 一样，老成绩仍可比）
- 许可：CC BY 4.0（见 LICENSE）

# 怎么用

普通用户拿到这一包，最短路径是三步：

1. 双击 `打开网页.bat`，会打开跑分页。先看一遍「接入你的库」，两条路选一条（让页面自己连库跑，或把整包丢给 AI）。
2. 或者把 `AGENT.md` 整份丢给 AI，说一句「按 AGENT.md 把题库写进我的记忆库，跑完全部 92 道，给我成绩单」。AI 会自己取题、写库、跑题、报分。题量三档自选：快测 12 / 标准 62 / 全部 92。
3. 有 Python 就本地判分：`python 判分.py --selftest`，六项全过再 `python 判分.py --answers result.jsonl --set 92`。

# 包里有什么

```
AGENT.md          给 AI 的说明书（对外版，不含作者本机的任何路径）
README.md         给人看的：这套题是什么、怎么算分、及格线哪来的
CHANGELOG.md      每个版本改了什么
LICENSE           CC BY 4.0
判分.py           命令行判分，只要 Python 3.8+，无第三方依赖
打开网页.bat       双击打开网页版
v2/corpus.jsonl              118 条测试记忆
v2/questions.jsonl           78 道真题（已去掉出题备注）
v2/questions_absent.jsonl    14 道假题（已去掉出题备注）
web/                         四个单文件网页：跑分 / 报告 / 横评 / 接入
审校备注.jsonl     92 道题各自的出题意图。跑分时不要给被测系统看，也别让 AI 读进上下文。
```

# 十二个考察方向

| 档位 | 题数 | 考什么 |
| --- | --- | --- |
| fact 直接事实 | 8 | 原话里就有的单一事实 |
| alias 换个说法 | 8 | 同一件事换个词问 |
| hard 要拼一下 | 8 | 两条记忆合起来才答得出 |
| superseded 说法变过 | 10 | 旧答案已被新说法取代 |
| pref 偏好口味 | 8 | 「我喜欢 / 我不吃」这类 |
| event 事情经过 | 8 | 发生过什么、怎么处理的 |
| time 时间先后 | 10 | 哪件事在前、隔了多久 |
| multi 多跳 · 长文取细节 | 8 + 4 | 串两三条才答得出 / 长记录里挑细节 |
| count 计数与排除 | 2 | 一共几项、哪几项不算 |
| expire 过期与时效 | 2 | 老数据还能不能直接用 |
| conflict 冲突并存 | 2 | 两处说法不一样，得分清是谁的 |

假题 14 道：库里根本没有的信息。给答案就是瞎编。

# 特意没放进去的

- **36 道留出题**（`questions_holdout.jsonl`）：留着防「对着题调参」，下一版轮换进来。
- **作者的实验记录**（`实验记录-内部.md`）：几十条实测笔记，含本机路径和端口，属于内部材料。
- **成绩收集服务**：网页上「上传这次成绩」需要一个自己跑的服务端。包里默认留空，按钮也藏起来了，不影响本地跑分。

# 公开之前还要做的

1. 建仓库时先选 private，确认没问题再转 public。
2. 转 public 前，把 `README.md` 里的参照成绩再看一眼——那些数会被人拿去比较，要确保还是最新的。
3. 横评页上五家的成绩都是 62 题口径跑的，题库已经扩到 78 道真题，页脚有说明；有新的 78 题成绩再往里补。
4. 公开后如果改了题，必须同时改 `判分.py` 里的 `EXPECT_FP` 和网页上的指纹，否则别人的分会对不上。

# 已知限制

- 时间基准是 2026 年 12 月。2027 年以后跑，要告诉被测库「今天是 2026-12-11」。
- 网页版要靠浏览器的跨站设置才能连本机服务，连不上就让脚本跑，脚本不受 CORS 限制。
- 长文取细节、计数排除、过期时效、冲突并存这四档各只有 2 到 4 道，差一道就是 25 到 50 点，看单项分时别当精确值。
'''
write(os.path.join(OUT, '发布说明.md'), RELEASE_NOTE)

# ---------- 6. 汇总 ----------
n = 0
for f in ('v2/questions.jsonl', 'v2/questions_absent.jsonl'):
    n += len([l for l in read(os.path.join(OUT, f)).splitlines() if l.strip()])
print('发布包就绪：', OUT)
print('题目', n, '条；审校备注', len(notes), '条')
for root, _, files in os.walk(OUT):
    for f in files:
        p = os.path.join(root, f)
        print('  %-28s %7d B' % (os.path.relpath(p, OUT), os.path.getsize(p)))

