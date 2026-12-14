# mbench（Rust 版）

记忆库评测题库的 Rust 工具。**题库和语料编在二进制里**——这是仓库里唯一一份「活」的题库，
磁盘上那些 `v2/*.jsonl` 是从它导出来的副本，由 `mbench verify` 逐字节核对。

这么改的原因：以前同一份题库在三个地方各存一份（`bench/v2`、`bench/_发布/v2`、
产品仓 `bench_site/v2`），靠脚本比对保持一致。谁忘了同步、或者只改了其中两份，
判分、页面、打包就各读各的，谁都不报错——0.51 收尾时就真出过一次（`_发布` 那份假题文件
和主目录那份连排版都不一样，内容相同、字节不同，靠这次 `verify` 才翻出来）。

## 能干什么

| 命令 | 干什么 |
|---|---|
| `mbench verify` | 自检：100 道真题 / 14 道假题 / 118 条语料，六类指纹对不对，磁盘副本和内嵌的逐字节是否一致 |
| `mbench selfcheck [目录]` | 发布包自检 57 项（题库/语料/假题/页面/文档/判分器），默认查 `bench/_发布` |
| `mbench collect 验|表 目录 [--写]` | 核别人交的成绩：口径/指纹/环境/重判一致/抽 5 题；`表` 出 markdown，`--写` 写进 README 标记块 |
| `mbench preflight [--zip 包] [--unzip 解包目录]` | 发版前总检 22 项（本机全量；没给包文件时少一项）：题库行数与三份逐字节、六类指纹、写入顺序、体检、数字、页面按钮、包内真名、包条目/体积/可复现、包内自检 |
| `mbench nums [--results 结果.json]` | 数字核对七类：16 位指纹在不在册、README 成绩块与基准数字差多少、控制字符与版本行、旧口径有没有当场交代、README / 交接 / 台账 / 工作流里的「cargo test N 项」是不是同一个数、源码里 `#[test]` 有几条（必须等于那个 N） |
| `mbench claims [--md [--check]]` | 结论台账：`bench/claims.json` 里每条对外说法当场复算（分数重跑 / 分档重算 / 行数 / 体积 / 比例算术），active 的出处必须已入库，作废的必须写原因；`--md` 渲染文档里那块清单，`--check` 逐字比（防手改） |
| `mbench audit` | 题库体检 37 项：规模、编号、答案与语料对得上、13 档计数、问句质量（重复/过短/超长/送分泄漏）、语料质量、假题标记词 |
| `mbench pages [--no-node]` | 六页两处副本逐份比哈希、发布包入口页在不在、每段 `<script>` 交给 `node --check` |
| `mbench fp` | 只打印指纹（114 / 100 / 92 / 106 / 62 / 题面 / 语料），给脚本用 |
| `mbench dump questions\|absent\|corpus --out 文件` | 从内嵌数据重建 JSONL（重建副本、打包都走它） |
| `mbench score --answers 结果.json --set 100 [--out 成绩.json] [--json]` | 判分，规则与旧 `判分.py` 逐条对齐 |
| `mbench whatif --answers 结果.json --edits 改动.json` | 改题预演：拿着一份跑分结果离线算「把金标改成这样，@1 / @3 / @5 变成多少」，逐题给出名次前后；只认金标改动，改题面（带 `q`）直接拒绝，MRR／耗时算不出来 |
| `mbench unique [--answers 结果.json] [--min 3] [--max 6]` | 字面唯一性体检：问句里有没有「全库只在一个条目出现」的片段；加 `--answers` 还会给出**严口径**三档（≥3 / ≥4 / ≥5 字各剔掉几道、剩几道、@1 掉到多少）——对外报 65% 必须带「剔掉后」那一句，就由它算 |
| `mbench misses --answers 结果.json [--band 档位] [--top N] [--gold]` | 失手台账：第一名没中的题逐条列出，第一条返回谁、金标排第几；加 `--gold` 把两边正文摊开并打五种机械标签（旧条抢新条／归属抢位／过程条抢位／多答案题／比较题） |
| `mbench spec [--doc 文档] [--results 结果.json] [--gaps 分差.json]` | 施工单对账：`docs/失手规格.md` 那 33 行逐列对 `v51_100.json` 和 `v51_100_gaps.json`——题号/档位/名次/题面/分差/第一名/金标标题，对不上逐条报。**不进包**（`docs/` 不随包发），挂在 CI 上 |
| `mbench diff --a 旧结果.json --b 新结果.json [--show N]` | 两次跑分对比：第一名救回几道、丢掉几道、净变化，逐题名次怎么挪；两份题集不一致会单独告警。改完检索先用它出账 |
| `mbench emit-web [--out 文件] [--check]` | 生成页面里那段 `const DATA = {...}`；`--check` 只比对现有页面，不一致就报错退出 |
| `mbench emit-list [--out 文件] [--check]` | 生成「题库清单」整页（114 道逐题列，附 gold 语料原文）；`--check` 同上 |
| `mbench pack [--out 文件] [--check] [--raw] [--root 仓库]` | 把 `bench/_发布` 打成 zip：内容取 `git show HEAD:`、时间戳锚「最后一次动过 `_发布` 的提交」、有未提交改动就拒绝。`--check` 按**条目**（名字/CRC/大小/属性/解压字节）跟 `发布/` 里的成品比，不比整包 sha256——压缩器已从 C 版 zlib 换成 Rust 版，字节必然不同而内容一致 |

## 怎么构建

需要 Rust 1.75+。Windows 上如果仓库路径带中文（比如 `F:\AI-WORK\记忆库\...`），
mingw 链接器会打不开输出文件，必须把 target 目录指到纯 ASCII 路径：

```powershell
$env:CARGO_TARGET_DIR = "F:\Temp\mb-target"
cd rust\mbench
cargo build --release
cargo test --release          # 58 项：指纹、分档、100 题真跑成绩、挑题规则、成绩单结构、施工单、对比账、结论台账、严口径三档那三个数，外加 14 项金标准（含「用法行把每个子命令都列上」「指纹块能原样贴回源码」）、6 项台账反证、3 项自检（2 反证 + 1 干净对照）、4 项体检（3 反证 + 1 对照）、2 项总检反证、4 项页面（3 反证 + 1 对照）、5 项数字（4 反证 + 1 对照）、5 项失手标签反证、4 项预演反证、2 项严口径反证、4 项对比反证、2 项打包反证、2 项清单页反证、1 项源码条数反证
```

`rust\build.ps1` 把上面这些包好了，直接跑它也行。

## 页面数据怎么重生成

```powershell
cd rust\mbench
cargo run --release -- emit-web --out ..\..\bench\_发布\web\data.txt
```

`rust\regen-web.ps1` 会自动把生成的 `const DATA = ...;` 换进两份页面副本
（`bench/_发布/web/记忆库评测器.html` 和 `bench/记忆库评测器.html`），换完跑
`python tools\页面一致性检查.py` 验两份 MD5 一致。

`web数据-parts.json` 里放的是**不由题库推导**的三个字段：`systems`（0.50 那轮 90 道的对照行）、
`sig`（显著性两两比较）、`targets`（空）。它们描述的是「跑出来的结果」，不该由题库算出来。

## 和 Python 版的关系

判分、指纹、挑题这套逻辑已经在 Rust 里跑通，并且用 `cargo test` 钉住了数字：
100 题真跑结果必须复现 `65 / 92 / 99`、多答案 33 道里前五全中 24 道（72.7%）。

打包（`打zip.py`）、发布自检、各项体检、页面构建脚本目前仍是 Python——它们搬完之前，
Python 那份还得留着，否则 CI 与打包会断。`legacy/` 目录是给搬完之后归档用的。
