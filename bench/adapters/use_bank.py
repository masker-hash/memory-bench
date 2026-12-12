# -*- coding: utf-8 -*-
"""切换题库版本（默认仍在 v1，确认后再切 v2）。

  python use_bank.py v2   # 把 v2 的语料/题目铺到 bench 根目录，原来的根文件备份进 v1/
  python use_bank.py v1   # 退回 v1

只动本机的 jsonl 文件，不碰 NAS 上的记忆库。
"""
import os, shutil, sys

B = r"F:\AI-WORK\记忆库\题库-外挂\bench"
FILES = ("corpus.jsonl", "questions.jsonl", "questions_absent.jsonl")


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("v1", "v2"):
        print("用法：python use_bank.py v1|v2")
        return
    want = sys.argv[1]

    # 先把当前根目录的题库快照进它自己那一版，保证两边都能来回切
    root_marker = os.path.join(B, "_bank_version.txt")
    cur = "v1"
    if os.path.exists(root_marker):
        cur = open(root_marker, encoding="utf-8").read().strip() or "v1"
    if cur == want:
        print(f"已经是 {want}，不用切")
        return

    src_dir = os.path.join(B, cur)
    os.makedirs(src_dir, exist_ok=True)
    for f in FILES:
        shutil.copy2(os.path.join(B, f), os.path.join(src_dir, f))
    print(f"当前 {cur} 已备份到 {src_dir}")

    if want == "v1":
        src = os.path.join(B, "v1")
    else:
        src = os.path.join(B, "v2")
    for f in FILES:
        p = os.path.join(src, f)
        if not os.path.exists(p):
            print(f"缺少 {p}，先跑 adapters/make_v2.py")
            return
        shutil.copy2(p, os.path.join(B, f))
    open(root_marker, "w", encoding="utf-8").write(want)

    n = sum(1 for _ in open(os.path.join(B, "corpus.jsonl"), encoding="utf-8"))
    m = sum(1 for _ in open(os.path.join(B, "questions.jsonl"), encoding="utf-8"))
    print(f"已切到 {want}：语料 {n} 条，题 {m} 道")
    print("提醒：网页里的横评数字和 corpus_n 都是按当时那套题库跑出来的，切换后要重跑再更新页面。")


if __name__ == "__main__":
    main()
