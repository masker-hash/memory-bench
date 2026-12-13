# -*- coding: utf-8 -*-
"""把 bench\\_发布 打成一个能直接发的 zip（取代当年放在 F:\\Temp 里的临时脚本）。

为什么要有这个：0.48 那个包是拿 F:\\Temp\\dsh-root\\mkzip2x.py 打的，那个脚本
不在仓库里、现在已经没了。也就是说仓库**没法自己复现自己发出去的包**——下次
改题库谁也不知道该按什么顺序、什么压缩参数打，打出来体积对不上 259,634，
总检就红。所以把它补进 tools\\，并且拿 0.48 的成品做对照验证。

条目顺序是照 0.48 成品记下来的（17 个顶层 → v2 → adapters → web），
压缩 deflate、时间戳沿用源文件 mtime，这样同样的源文件打出来应该逐字节一样。

用法：
    python tools\\打zip.py                       # 打到 发布\\记忆库评测题库-<版本>.zip
    python tools\\打zip.py --out X.zip           # 指定输出
    python tools\\打zip.py --check               # 打完跟现有 0.48 成品比对，打印一致/不一致
"""
import argparse
import hashlib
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


def build(src: Path, dst: Path):
    files = collect(src)
    if files is None:
        return None
    dst.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            rel = p.relative_to(src).as_posix()
            zi = zipfile.ZipInfo(rel, date_time=time.localtime(p.stat().st_mtime)[:6])
            zi.compress_type = zipfile.ZIP_DEFLATED
            # 属性两档照抄 0.48 成品的字节（普通文件 / .bat 可执行那份），
            # 不照抄的话内容、体积都对，但整包 sha256 会不一样，没法说"复现了成品"。
            zi.external_attr = 0o20177600000 if p.suffix.lower() == ".bat" else 0o20155400000
            z.writestr(zi, p.read_bytes())
    return dst


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(PUB))
    ap.add_argument("--out", default=str(ROOT / "发布" / "记忆库评测题库-0.48.zip"))
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    src, out = Path(a.src), Path(a.out)
    if a.check:
        tmp = out.with_name(out.stem + "-重打.zip")
        if build(src, tmp) is None:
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
            tmp.unlink()   # 句柄没关会因为 WinError 32 删不掉，所以放在 with 外面
        return 0 if same else 1

    if build(src, out) is None:
        return 2
    print("打好：%s" % out)
    print("体积：%d 字节，条目 %d" % (out.stat().st_size, len(zipfile.ZipFile(out).namelist())))
    print("记得：体积变了要同步 tools\\发版前总检.py 里那个常量。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
