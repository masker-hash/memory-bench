# -*- coding: utf-8 -*-
"""mnemo 记忆库在线备份（不停服务，一条不丢）

用法（在任意目录执行）：
    python 备份记忆库.py --db "F:\\AI-WORK\\记忆库\\repo\\data\\mnemo.db"
    python 备份记忆库.py --db "...\\mnemo.db" --out "D:\\备份\\mnemo-2026-12-11.db"

为什么不能直接拷 mnemo.db：
    服务在跑的时候，最近的写入还压在旁边的 mnemo.db-wal 里没合并进主文件。
    只拷主文件会丢掉这部分，而且拷出来的文件能正常打开、检查也不报错——
    看起来完全正常，但少了东西。
    这个脚本用的是 SQLite 自带的在线备份，会把主文件和那部分增量一起取一份快照。
"""
import argparse
import os
import sqlite3
import sys
import time


def human(n):
    return "%.1f MB" % (n / 1024 / 1024)


def main():
    ap = argparse.ArgumentParser(description="mnemo 记忆库在线备份")
    ap.add_argument("--db", required=True, help="库文件路径，例如 ...\\data\\mnemo.db")
    ap.add_argument("--out", default="", help="备份文件路径（默认放在库旁边，带日期）")
    a = ap.parse_args()

    src = os.path.abspath(a.db)
    if not os.path.exists(src):
        print("找不到库文件：%s" % src)
        return 2
    out = a.out or os.path.join(os.path.dirname(src),
                                "mnemo-backup-%s.db" % time.strftime("%Y%m%d-%H%M"))
    out = os.path.abspath(out)
    if os.path.exists(out):
        print("目标已存在，换个名字：%s" % out)
        return 2
    os.makedirs(os.path.dirname(out), exist_ok=True)

    wal = src + "-wal"
    wal_kb = os.path.getsize(wal) / 1024 if os.path.exists(wal) else 0
    print("源库：%s（%s）" % (src, human(os.path.getsize(src))))
    if wal_kb:
        print("       旁边还有 %.1f KB 未合并的增量，会一起备份进去" % wal_kb)

    t0 = time.time()
    s = sqlite3.connect(src, timeout=30)
    d = sqlite3.connect(out)
    s.backup(d)
    d.close()
    s.close()
    ms = (time.time() - t0) * 1000

    c = sqlite3.connect("file:%s?mode=ro" % out.replace("\\", "/"), uri=True)
    n = c.execute("select count(*) from memory").fetchone()[0]
    act = c.execute("select count(*) from memory where state='active'").fetchone()[0]
    integ = c.execute("PRAGMA integrity_check").fetchone()[0]
    c.close()

    print("\n备份完成：%s（%s，用时 %.0f 毫秒）" % (out, human(os.path.getsize(out)), ms))
    print("  共 %d 条（可检索 %d 条），完整性检查：%s" % (n, act, integ))
    if integ != "ok":
        print("  完整性检查没过，这份备份别用，换个方式重来")
        return 1
    print("  建议：拷到别处存着；要恢复时把这个文件改名成 mnemo.db，放回原目录即可")
    return 0


if __name__ == "__main__":
    sys.exit(main())
