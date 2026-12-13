# -*- coding: utf-8 -*-
"""0.50 拆档：把 S01 / S02 / S04 从 superseded 挪到新档 scope。

默认**只预演、不改任何文件**：算新旧指纹、按 0.48 那轮真跑结果重算各档、
列出哪些文件里写着指纹需要跟着改。确认没问题再加 --apply 改题库。

为什么默认 dry-run：改 band 会让 90 / 104 / 82 / 96 / 62 五个指纹全变，
README、AGENT、收分、总检、数字核对、页面里都写死了指纹；一口气改错一处，
总检和数字核对就会红，而且这三份 questions.jsonl 必须逐字节一致（含产品仓）。

用法：
    python tools\\0.50-拆档.py                 # 预演
    python tools\\0.50-拆档.py --apply         # 真改（只改仓库里两份，产品仓要手动同步）
"""
import argparse
import copy
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "bench"
PUB = BENCH / "_发布"
REPO = Path(r"F:\AI-WORK\记忆库\repo")
SCOPE_IDS = ["S01", "S02", "S04"]          # 交接第二十五节核过：这三道是实体范围，不是旧版本
TARGET = "scope"
RESULTS = BENCH / "results" / "v48_final_104.json"


def load_grader():
    spec = importlib.util.spec_from_file_location("judge050", PUB / "判分.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def read_lines(p):
    return p.read_text(encoding="utf-8").splitlines()


def fps(g, qs, ng):
    return {
        "90": g.fingerprint(g.pick_qset(qs, 90), []),
        "104": g.fingerprint(qs, ng),
        "82": g.fingerprint(g.pick_qset(qs, 82), []),
        "96": g.fingerprint(g.pick_qset(qs, 96), ng),
        "62": g.fingerprint(g.pick_qset(qs, 62), []),
    }


def band_table(rows):
    """按已跑出来的逐题排名，重算每档 n / 第一名命中 / 前三命中。"""
    out = {}
    for it in rows:
        b, r = it["band"], it["rank"]
        cell = out.setdefault(b, {"n": 0, "h1": 0, "h3": 0})
        cell["n"] += 1
        cell["h1"] += 1 if r == 1 else 0
        cell["h3"] += 1 if r <= 3 else 0
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真改题库（默认只预演）")
    a = ap.parse_args()

    g = load_grader()
    qs, ng = g.load_bank()
    before = fps(g, qs, ng)

    # 三份必须逐字节一致（总检第一项就是这么查的）
    copies = [BENCH / "v2" / "questions.jsonl",
              PUB / "v2" / "questions.jsonl",
              REPO / "mnemo" / "bench_site" / "v2" / "questions.jsonl"]
    print("=== 一、三份题库一致性 ===")
    hashes = {}
    for p in copies:
        if p.exists():
            hashes[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()[:12]
    for k, v in hashes.items():
        print("  %s  %s" % (v, k))
    if len(set(hashes.values())) != 1:
        print("  [!!] 三份不一致，先对齐再拆档")
    else:
        print("  [OK] 一致")

    print("\n=== 二、现在 vs 拆档后的指纹 ===")
    qs2 = copy.deepcopy(qs)
    moved = []
    for q in qs2:
        if q["id"] in SCOPE_IDS and q.get("band") == "superseded":
            q["band"] = TARGET
            moved.append(q["id"])
    if not moved:
        print("  [跳过] 这三道已经是 %s 了，说明已经拆过" % TARGET)
    after = fps(g, qs2, ng)
    for k in ("90", "104", "82", "96", "62"):
        mark = "变" if before[k] != after[k] else "不变"
        print("  %-4s %s → %s  %s" % (k, before[k], after[k], mark))

    print("\n=== 三、按 0.48 那轮真跑结果重算各档 ===")
    if RESULTS.exists():
        rows = json.loads(RESULTS.read_text(encoding="utf-8"))["detail"]["http"]
        b = band_table(rows)
        rows2 = copy.deepcopy(rows)
        for it in rows2:
            if it["id"] in SCOPE_IDS:
                it["band"] = TARGET
        a2 = band_table(rows2)
        print("  %-11s %-12s %s" % ("档", "拆档前", "拆档后"))
        for band in sorted(set(b) | set(a2)):
            f = b.get(band, {"n": 0, "h1": 0, "h3": 0})
            t = a2.get(band, {"n": 0, "h1": 0, "h3": 0})
            print("  %-11s %2d/%2d @3 %2d   %2d/%2d @3 %2d"
                  % (band, f["h1"], f["n"], f["h3"], t["h1"], t["n"], t["h3"]))
        tot_f = sum(x["h1"] for x in b.values()), sum(x["n"] for x in b.values())
        tot_t = sum(x["h1"] for x in a2.values()), sum(x["n"] for x in a2.values())
        print("  合计 @1：%d/%d → %d/%d（必须一点不动）" % (tot_f[0], tot_f[1], tot_t[0], tot_t[1]))
        print("  注：这是拿旧排名重算，不是新跑；出包前仍要用真跑复核一遍别的不动。")

    print("\n=== 四、写着指纹、需要跟着改的文件 ===")
    pat = re.compile("|".join(before.values()))
    skip = ("发布", "bench_v3", "_bak", ".git", "打包根", "results")
    need = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or p.suffix not in (".md", ".py", ".html", ".json", ".yml", ".cff"):
            continue
        s = str(p)
        if any(x in s for x in skip):
            continue
        try:
            t = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        if pat.search(t):
            need.append(p.relative_to(ROOT).as_posix())
    for x in sorted(need):
        print("  " + x)
    print("  共 %d 份" % len(need))

    if not a.apply:
        print("\n预演完，没改任何文件。改题库加 --apply；改完记得同步产品仓并重新出包。")
        return 0

    if not moved:
        return 0

    print("\n=== 五、改题库（仓库内两份） ===")
    for p in (BENCH / "v2" / "questions.jsonl", PUB / "v2" / "questions.jsonl"):
        lines = read_lines(p)
        out = []
        hit = 0
        for line in lines:
            try:
                q = json.loads(line)
            except Exception:
                out.append(line)
                continue
            if q.get("id") in SCOPE_IDS and q.get("band") == "superseded":
                line = line.replace('"band": "superseded"', '"band": "scope"', 1)
                hit += 1
            out.append(line)
        p.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
        print("  %s 改了 %d 行" % (p.relative_to(ROOT).as_posix(), hit))

    qs3, ng3 = g.load_bank()
    print("\n=== 六、改完的新指纹（写进文档用） ===")
    for k, v in fps(g, qs3, ng3).items():
        print("  %-4s %s" % (k, v))
    print("\n还没做的：")
    print("  1. 产品仓同步（总检第一项查三份逐字节一致）：")
    print("     copy /Y \"%s\" \"%s\"" % (PUB / "v2" / "questions.jsonl", REPO / "mnemo" / "bench_site" / "v2" / "questions.jsonl"))
    print("  2. 判分器认新档（两处 BAND_ORDER、BAND_ALL、展示十档、--set 12 取样）")
    print("  3. 上面第四节约文件里的指纹，一个不剩地换掉（旧值降级成历史）")
    print("  4. 版本号 0.50：README 首行 / 发布说明 / LICENSE-CONTENT 三处，然后重新出包")
    print("  5. 出包后：总检 20/20、发布自检 48/48、数字核对 5 类 0 处、页面一致性全过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
