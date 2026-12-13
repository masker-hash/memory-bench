"""0.30 发版前总检：把《0.30-发版前验收.md》里的条目尽量机械跑一遍，打印 通过/不通过。

用法：
    python tools\\发版前总检.py
    python tools\\发版前总检.py --zip 发布\\记忆库评测题库-0.48.zip --unzip F:\\Temp\\打包根17\\记忆库评测题库-0.48

只读，不改任何文件。
"""
import argparse
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "bench"
PUB = BENCH / "_发布"
REPO = Path(r"F:\AI-WORK\记忆库\repo")
# 外部系统真名不进明文：这串是 base64，跑的时候还原，扫描照样扫
import base64 as _b64
FORBIDDEN = [ _b64.b64decode(x).decode() for x in ["cXdlbg==", "bWVtMA==", "emVw", "bGV0dGE=", "bWVtb3M=", "Y29nbmVl", "bWVtb2Jhc2U=", "Z3JhcGhpdGk="] ]
FP100, FP114, FP92, FP106, FP62NEW, FPCORPUS, FPSEQ = "08848daf322c07a6", "f432fa08196fdd3e", "819071c92cf38232", "cb5df8a890534926", "458459dff9cf0e50", "1480203349817748", "638611d6"
# 题面指纹（id|gold|q，不含档位）：守的是"旧成绩还算不算数"，变了就必须重跑。
FPCONTENT = "8c08203e993abf29"

ok = []
bad = []


def mbench():
    """Rust 版工具的位置：先看环境变量 MBENCH，再看默认构建目录。"""
    import os
    exe = os.environ.get("MBENCH")
    if exe:
        return exe
    for c in (ROOT / "rust" / "mbench" / "target" / "release" / "mbench.exe",
              ROOT / "rust" / "mbench" / "target" / "release" / "mbench",
              Path(r"F:\Temp\mb-target\release\mbench.exe")):
        if c.exists():
            return str(c)
    raise SystemExit("找不到 mbench，先 cargo build --release，或设环境变量 MBENCH")


def check(cond, label, detail=""):
    (ok if cond else bad).append(label)
    print(("[OK]  " if cond else "[!!]  ") + label + (("  " + detail) if detail else ""))


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load_grader():
    spec = importlib.util.spec_from_file_location("judge030", BENCH / "判分.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def loose_text(p):
    """按 UTF-8 / GB18030 两种都试，返回可搜的文本（.bat 是 GB18030）。"""
    b = p.read_bytes()
    for enc in ("utf-8", "gb18030"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", default=str(ROOT / "发布" / "记忆库评测题库-0.51.zip"))
    ap.add_argument("--unzip", default=r"F:\Temp\打包根18\记忆库评测题库-0.50")
    a = ap.parse_args()
    zp, uz = Path(a.zip), Path(a.unzip)
    g = load_grader()

    print("=== 一、题库 ===")
    q1, q2 = BENCH / "v2" / "questions.jsonl", PUB / "v2" / "questions.jsonl"
    n = len(q1.read_text(encoding="utf-8").strip().splitlines())
    check(n == 100, "questions.jsonl 是 100 行", "实际 %d 行" % n)
    same3 = sha(q1) == sha(q2) == sha(REPO / "mnemo" / "bench_site" / "v2" / "questions.jsonl")
    check(same3, "三份 questions.jsonl 逐字节一致（bench / _发布 / 产品仓）")
    names = [p.name for p in uz.rglob("*")] if uz.exists() else []
    check(not any("holdout" in x for x in names), "包内没有 holdout（留出池）")
    qs, ng = g.load_bank()
    # 口径（与 判分.py 一致）：92/106 = 摘掉 0.45 那 8 道后的老口径；62 新集 = 再摘掉 0.30 与 0.51 补的题，剩那 62 道。
    check(g.fingerprint(g.pick_qset(qs, 100), []) == FP100, "100 题指纹", g.fingerprint(g.pick_qset(qs, 100), []))
    # 题面指纹一起判：只重分档位时它不变，0.45 那次跑的成绩就还作数；一变就说明题面动了。
    cfp = g.content_fingerprint(qs, ng)
    check(g.fingerprint(qs, ng) == FP114 and cfp == FPCONTENT,
          "114 全量指纹，且题面指纹未变（旧成绩可沿用）",
          "%s；题面 %s" % (g.fingerprint(qs, ng), cfp))
    check(g.fingerprint(g.pick_qset(qs, 92), []) == FP92, "92 老口径指纹", g.fingerprint(g.pick_qset(qs, 92), []))
    check(g.fingerprint(g.pick_qset(qs, 62), []) == FP62NEW, "62 新集指纹",
          g.fingerprint(g.pick_qset(qs, 62), []))
    check(g.corpus_fingerprint() == FPCORPUS, "语料指纹", g.corpus_fingerprint())
    # 写入顺序指纹：跟每次真跑结果文件里的 env.corpus_fp 走，两轮必须一致，且等于公布值。
    seqs = []
    for f in ("v30_k5_fresh_82.json", "v30_lvl_96.json"):
        p = BENCH / "results" / f
        if p.exists():
            seqs.append(json.loads(p.read_text(encoding="utf-8")).get("env", {}).get("corpus_fp"))
    check(bool(seqs) and set(seqs) == {FPSEQ},
          "写入顺序指纹（两轮结果文件 env.corpus_fp 一致）", "、".join(str(x) for x in seqs))

    print("=== 一（续）、题库体检 ===")
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "题库体检.py")],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    line = ((r.stdout or "").strip().splitlines() or [""])[-1]
    ck_line = [x for x in (r.stdout or "").splitlines() if x.startswith("通过 ")]
    check(r.returncode == 0, "题库体检（编号/答案/分档/语料/假题全过）",
          ck_line[-1] if ck_line else line)

    print("=== 一（续二）、数字核对 ===")
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "数字核对.py")],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = ((r.stdout or "").strip().splitlines() or [""])[-2:]
    check(r.returncode == 0, "数字核对（文档里的指纹与成绩对得上实测）",
          " / ".join(x.strip() for x in tail if x.strip()))

    print("=== 二、脚本 ===")
    r = subprocess.run([sys.executable, "判分.py", "--selftest"], cwd=str(uz if uz.exists() else BENCH),
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    check("自检全部通过" in (r.stdout or ""), "判分器九项自检（解包目录里跑）")
    pick62 = g.pick_qset(qs, 62)
    check(len(pick62) == 62, "内部复测档 --set 62 还能筛出 62 道", "实际 %d" % len(pick62))
    page = (PUB / "web" / "记忆库评测器.html").read_text(encoding="utf-8")
    check('data-v="62"' not in page, "跑分页没有 62 这个按钮")
    check(all(('data-v="%d"' % k) in page for k in (12, 100, 114)), "跑分页保留了 12 / 100 / 114")

    print("=== 三、页面 ===")
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "页面一致性检查.py")],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = (r.stdout or "").strip().splitlines()[-1:] or [""]
    check(r.returncode == 0, "页面一致性检查（脚本自己判 0 失败）", tail[0])

    print("=== 四、名字 ===")
    files = [p for p in uz.rglob("*") if p.is_file()] if uz.exists() else []
    hits = []
    for p in files:
        t = loose_text(p).lower()
        for w in FORBIDDEN:
            if w in t:
                hits.append("%s:%s" % (p.relative_to(uz).as_posix(), w))
    check(not hits, "包内 8 个外部系统真名一个都没出现", "命中 %d 处：%s" % (len(hits), hits[:4]) if hits else "")

    print("=== 五、包 ===")
    if zp.exists():
        with zipfile.ZipFile(zp) as z:
            ents = z.namelist()
        top = [e for e in ents if "/" not in e]
        webc = [e for e in ents if e.startswith("web/")]
        adp = [e for e in ents if e.startswith("adapters/")]
        check(len(top) == 17 and len(webc) == 7 and len(adp) == 2 and len(set(ents)) == 29,
              "29 条目（17 顶层含 CITATION.cff、收分.py、提交.py + 7 页 + 3 份 v2 + 2 份 adapters）", "%d 条目" % len(set(ents)))
        # 体积 + 「这包就是当前提交打的」一起判。mbench pack --check 按 HEAD 的内容和
        # 提交时间重打一遍，再把条目逐条比（名字/CRC/大小/属性/解压字节）；_发布 有未提交
        # 改动时它会直接拒绝——这正是要防的漏。压缩器不同，整包 sha256 不再强求相同。
        r2 = subprocess.run([mbench(), "pack", "--check", "--out", str(zp)],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
        repro = "条目逐一致" in (r2.stdout or "")
        check(zp.stat().st_size == 263476 and repro,
              "包体积，且这包是当前提交打出来的（mbench pack --check 条目逐一致）",
              "%d 字节；%s" % (zp.stat().st_size, "可复现" if repro else "对不上当前提交"))
    else:
        check(False, "包存在", str(zp))
    r = subprocess.run([sys.executable, "发布自检.py"], cwd=str(uz), capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    check("全部 48 项通过" in (r.stdout or ""), "包内 发布自检 48/48")

    print("\n=== 结论 ===")
    print("通过 %d 项，不通过 %d 项" % (len(ok), len(bad)))
    if bad:
        for b in bad:
            print("  没通过：" + b)
        return 1
    print("可以发。")
    return 0


if __name__ == "__main__":
    sys.exit(main())




















