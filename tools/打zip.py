# -*- coding: utf-8 -*-
"""打bench/_发布 成一个能直接发的 zip（取代当年放在 F:\\Temp 里的临时脚本）。

为什么非要在仓库里：0.48 的包是 `F:\\Temp\\dsh-root\\mkzip2x.py` 打的，那文件早没了，
等于仓库复现不了自己发出去的包。补了这个脚本，包才是一个提交能重新长出来的东西。

**按提交内容打，不按工作区字节打**：这台机器 git 开了 `core.autocrlf`，一 `git checkout`
工作区文本就变 CRLF，本地看着没事，打进 zip 每条都大一圈（0.50 那次跑分页从
198,852 变成 201,734），体积常量立刻对不上；别人机器上再打又是另一个包。
所以这里直接取 `git show HEAD:<path>` 的字节，保证"同一个提交，谁打都是同一串字节"。
代价是必须**先提交再打包**，`bench/_发布` 有未提交改动就直接拒绝，不猜。

    python tools\\打zip.py                      # 打到 发布\\记忆库评测题库-0.50.zip
    python tools\\打zip.py --out X.zip          # 指定输出
    python tools\\打zip.py --check              # 重打一份跟现存成品逐字节比
    python tools\\打zip.py --raw                # 按工作区字节打（只用来对齐 0.48 那种老包）
"""
import argparse
import hashlib
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PUB = ROOT / "bench" / "_发布"
TOP_ORDER = [
    "AGENT.md", "CHANGELOG.md", "LICENSE", "LICENSE-CONTENT", "NOTICE",
    "CITATION.cff", "README.en.md", "README.md", "run_bench.py", "判分.py",
    "收分.py", "提交.py", "发布自检.py", "发布说明.md", "打开网页.bat",
    "提交成绩.md", "连通自检.py",
]
SUB_DIRS = ["v2", "adapters", "web"]


def git(*args) -> bytes:
    return subprocess.run(["git"] + list(args), cwd=str(ROOT),
                          capture_output=True, check=True).stdout


def dirty_pub() -> list:
    out = git("status", "--porcelain", "--", "bench/_发布").decode("utf-8", "replace")
    return [x for x in out.splitlines() if x.strip()]


def collect(src: Path):
    """按 0.48 成品的顺序排条目；出现没见过的文件就报出来，不闷头打包。"""
    known = set(TOP_ORDER)
    tops = sorted(p.name for p in src.iterdir() if p.is_file())
    extra = [x for x in tops if x not in known]
    missing = [x for x in TOP_ORDER if x not in tops]
    if extra or missing:
        print("[!!] 顶层文件跟 0.48 那时的清单对不上")
        if missing:
            print("     少了：%s" % missing)
        if extra:
            print("     多了：%s" % extra)
        return None
    out = [src / n for n in TOP_ORDER]
    for d in SUB_DIRS:
        if not (src / d).is_dir():
            print("[!!] 缺目录 %s" % d)
            return None
        out += sorted(p for p in (src / d).rglob("*") if p.is_file())
    return out


def head_time() -> tuple:
    """用"最后一次改到 bench/_发布 的那次提交"的时间，当包里所有条目时间戳。

    不能用文件 mtime：git checkout 会把 mtime 刷成"现在"，同一个提交在
    两台机器上打出来的 zip 就只差时间戳、sha256 不一样，"复现"两个字就没了。

    也不能直接用 HEAD：改完 tools/ 或文档再提交一次，HEAD 变了、内容没变，
    包却跟着变，总检里"这包是当前提交打的"那条就会永远红。锚在最后一次
    动过 _发布 的提交上，工具和文档怎么提交都不影响包。
    """
    s = git("log", "-1", "--format=%cd", "--date=format:%Y-%m-%dT%H:%M:%S",
            "--", "bench/_发布").decode().strip()
    if not s:
        s = git("log", "-1", "--format=%cd", "--date=format:%Y-%m-%dT%H:%M:%S").decode().strip()
    y, mo, d = (int(x) for x in s[:10].split("-"))
    hh, mm, ss = (int(x) for x in s[11:19].split(":"))
    return (y, mo, d, hh, mm, ss)


def build(src: Path, dst: Path, raw: bool = False):
    files = collect(src)
    if files is None:
        return None
    if not raw:
        dirty = dirty_pub()
        if dirty:
            print("[!!] bench/_发布 还有没提交的改动，先提交再打包（否则打出来的是旧内容）：")
            for d in dirty[:6]:
                print("     " + d)
            return None
        stamp = head_time()
    dst.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            rel = p.relative_to(src).as_posix()
            dt = tuple(time.localtime(p.stat().st_mtime)[:6]) if raw else stamp
            zi = zipfile.ZipInfo(rel, date_time=dt)
            zi.compress_type = zipfile.ZIP_DEFLATED
            # 属性两档照抄 0.48 成品的字节（普通文件 / .bat 可执行那份），
            # 不照抄的话内容、体积都对，但整包 sha256 会不一样，没法说"复现了成品"。
            zi.external_attr = 0o20177600000 if p.suffix.lower() == ".bat" else 0o20155400000
            if raw:
                data = p.read_bytes()
            else:
                data = git("show", "HEAD:bench/_发布/" + rel)
            z.writestr(zi, data)
    return dst


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(PUB))
    ap.add_argument("--out", default=str(ROOT / "发布" / "记忆库评测题库-0.50.zip"))
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--raw", action="store_true", help="按工作区字节打（老包对齐用）")
    a = ap.parse_args()
    src, out = Path(a.src), Path(a.out)

    if a.check:
        tmp = out.with_name(out.stem + "-重打.zip")
        if build(src, tmp, a.raw) is None:
            return 2
        print("重打：%d 字节，条目 %d" % (tmp.stat().st_size, len(zipfile.ZipFile(tmp).namelist())))
        if not out.exists():
            print("\n[!!] 没有可比的成品：%s" % out)
            return 2
        h = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
        same = h(tmp) == h(out)
        print("跟现存成品 %s 比：%s" % (out.name, "逐字节一致" if same else "不一致"))
        if not same:
            with zipfile.ZipFile(out) as zo, zipfile.ZipFile(tmp) as zn:
                print("  体积 %d vs %d" % (out.stat().st_size, tmp.stat().st_size))
                for i, j in zip(zo.infolist(), zn.infolist()):
                    if (i.filename, i.file_size, i.compress_size) != (j.filename, j.file_size, j.compress_size):
                        print("  差异：%s %d/%d  vs  %s %d/%d" % (i.filename, i.file_size, i.compress_size,
                                                                  j.filename, j.file_size, j.compress_size))
        if tmp.exists():
            tmp.unlink()
        return 0 if same else 1

    if build(src, out, a.raw) is None:
        return 2
    print("打好：%s" % out)
    print("体积：%d 字节，条目 %d" % (out.stat().st_size, len(zipfile.ZipFile(out).namelist())))
    print("记得：体积变了要同步 tools\\发版前总检.py 里那个常量。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
