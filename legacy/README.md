# legacy：归档的 Python 脚本

这里的脚本已经**不参与发版，也不参与维护**。留着的用途只有一个：某天要回答「当初这道题是怎么造出来的」「这个数字怎么算出来的」时，能翻到原样。

维护链已经全部换成 Rust（`rust/mbench`，二进制 `mbench`）。对照关系：

| 原来 | 现在 |
|---|---|
| `tools/发版前总检.py` | `mbench preflight` |
| `tools/题库体检.py` | `mbench audit` |
| `tools/页面一致性检查.py` | `mbench pages` |
| `tools/数字核对.py` | `mbench nums` |
| `tools/打zip.py` | `mbench pack` |
| `tools/收分.py` | `mbench collect` |
| `bench/_发布/发布自检.py`（48 项） | `mbench selfcheck` |
| `bench/adapters/audit_bench.py` | `mbench audit` |
| `bench/adapters/make_page_v2.py`、`patch_pages_v22.py`、`build_pages_v2.py` | `mbench emit-web` / `emit-list` |
| `bench/判分.py`（同名两份） | `mbench score`（口径一致，已逐题对齐） |

## 目录

- `tools/`：扩题、拆档、调参、发布等一次性脚本（`0.30-一键发布.py`、`0.50-拆档.py`、`0.51-候选题试跑.py`、`0.51-候选题体检.py`、`0.51-清单.py`、`t429_eval.py`、`t429_gate.py`、`合并0.30.py`、`同步站点.py`、`调参台.py`、`重建演示版.py`）
- `adapters/`：0.30～0.51 期间造题、量假题、跑各家后端的实验脚本（29 个），其中 `collect_server.py` 是那套「收集服务」原型
- 根目录：`build_page*.py`、`build_release.py`、`redact_check.py`、`serve_stub.py`、`备份记忆库.py`、`安装题库.py`、`fix_text_v2.py`
- `bench-一次性脚本/`：0.30～0.34 那些「直接改 HTML 字符串」的打补丁脚本（`_add_manual.py`、`_newbie.py`、`_restructure.py`、`_split.py` 等 10 个）和它们依赖的 `page_template.html`。0.51 起七页由 `mbench emit-web` / `emit-list` 生成，这类补丁脚本一律不再用——改页面要改生成器，别改产物
- 页面备份与上传小工具（`bench/_bak_*.html`、`bench/_upload_widget.html`、`bench/bench.html`）一直没入库，`.gitignore` 也不收——留在本机，不入库；要翻旧版用 `git log --follow` 看那七个页面文件

## 规矩

1. 不要在这里修 bug。要改行为，改 `rust/mbench`。
2. 不要把这些脚本接回 CI 或发版流程。它们依赖当时的目录结构和本机路径，换个地方就跑不起来。
3. 真要重跑某个考古脚本，先 `git log --follow` 看它最后一次跑通时仓库长什么样，再决定值不值得。

包内仍有 6 个 Python 脚本（`判分.py`、`run_bench.py`、`收分.py`、`提交.py`、`连通自检.py`、`发布自检.py`）和 `adapters/样例.py`——那些是**给拿到发布包的人跑的**，不依赖 cargo、不改仓库，因此保留。二进制版要等「按平台发预编译」那条做完再说。
