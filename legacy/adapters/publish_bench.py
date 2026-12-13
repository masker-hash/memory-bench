#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""
把本地题库发布到 GitHub（或只改仓库可见性）。

为什么要这个脚本：题库的唯一真源在本地这个文件夹，GitHub 上那份是副本。
每次改完题库，跑一条命令同步过去，不要手工搬，也不要在网页上贴。

用法
----
只看看会传什么，不联网、不改任何东西：
    python adapters\publish_bench.py --dry-run

第一次发布（建仓库 + 上传 5 个文件 + 设可见性）：
    set GITHUB_TOKEN=ghp_xxx
    python adapters\publish_bench.py --repo masker-hash/memory-bench --visibility private

只改可见性（数据不动）：
    python adapters\publish_bench.py --repo zzgg008/memory-bench --visibility private --only-visibility

改完题库后重新同步：
    python adapters\publish_bench.py --repo zzgg008/memory-bench-kit --visibility public

Token 怎么来：GitHub → Settings → Developer settings → Personal access tokens
→ Fine-grained token，选你自己的账号，权限勾 Repository permissions → Contents: Read and write，
再加 Administration: Read and write（只有要建仓库 / 改可见性时才需要）。
"""

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BENCH = os.path.dirname(HERE)              # …\题库-外挂\bench
V2 = os.path.join(BENCH, "v2")
API = "https://api.github.com"

SPLIT_AT = 84   # corpus-1 放前 84 条（m001–m084），corpus-2 放后 34 条（m101–m134），合计 118


def read_jsonl(path, strip=()):
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            d = json.loads(line)
            for k in strip:
                d.pop(k, None)
            out.append(d)
    return out


def dumps(d):
    return json.dumps(d, ensure_ascii=False, separators=(", ", ": "))


def build_files():
    """返回 [(远端路径, 文本内容)]，顺序即写入顺序。"""
    corpus = read_jsonl(os.path.join(V2, "corpus.jsonl"))
    if len(corpus) != 118:
        print(f"!! 语料应该是 118 条，现在是 {len(corpus)} 条，先停下来检查", file=sys.stderr)
        sys.exit(2)
    # 本地 AGENT.md 写的是「一个 corpus.jsonl」，发布时要换成拆开后的两个文件
    agent = open(os.path.join(BENCH, "AGENT.md"), encoding="utf-8").read()
    agent = agent.replace(
        "| `corpus.jsonl` | 118 | `{\"id\":\"m001\",\"title\":\"…\",\"content\":\"…\",\"t\":\"2026-11-20\"}` —— 要写进记忆库的测试记忆；`t` 是记录日期，能存就存，不存也能测 |",
        "| `corpus-1.jsonl` | 84 | 同上格式 —— 主生活记忆（m001–m084） |\n"
        "| `corpus-2.jsonl` | 34 | 同上格式 —— 同话题、不同事实的干扰记忆（m101–m134） |")
    files = [
        ("AGENT.md", agent),
        ("corpus-1.jsonl", "".join(dumps(c) + "\n" for c in corpus[:SPLIT_AT])),
        ("corpus-2.jsonl", "".join(dumps(c) + "\n" for c in corpus[SPLIT_AT:])),
        # 题目里的 note 是作者自己看的批注，对外不带，免得给被测系统暗示
        ("questions.jsonl", "".join(dumps(q) + "\n"
                                   for q in read_jsonl(os.path.join(V2, "questions.jsonl"), strip=("note",)))),
        ("questions_absent.jsonl", "".join(dumps(q) + "\n"
                                          for q in read_jsonl(os.path.join(V2, "questions_absent.jsonl"), strip=("note",)))),
    ]
    # 仓库首页说明：本地叫 README_v2.md（v1 那份留着不删），发布时占 README.md 的位置
    readme = os.path.join(BENCH, "README_v2.md")
    if os.path.exists(readme):
        files.append(("README.md", open(readme, encoding="utf-8").read()))
    return files


def call(method, url, token, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "publish-bench")
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read().decode()
            return r.status, (json.loads(body) if body.strip() else None)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:500]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="masker-hash/memory-bench", help="owner/name")
    ap.add_argument("--visibility", choices=["public", "private"], default=None)
    ap.add_argument("--branch", default="main")
    ap.add_argument("--only-visibility", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    files = build_files()

    print(f"题库目录：{BENCH}")
    for name, text in files:
        n = text.count("\n")
        print(f"  {name:<24} {len(text.encode('utf-8')):>7} 字节  {n:>4} 行")
    print(f"目标仓库：{a.repo}   可见性：{a.visibility or '不改'}   分支：{a.branch}")

    if a.dry_run:
        print("\n[dry-run] 预览：corpus-1 前 3 行 / questions 前 2 行")
        print("\n".join(files[1][1].splitlines()[:3]))
        print("\n".join(files[3][1].splitlines()[:2]))
        print("\n[dry-run] 没有联网，什么都没改。")
        return

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        print("\n!! 没有 GITHUB_TOKEN。先 set GITHUB_TOKEN=ghp_xxx 再跑。", file=sys.stderr)
        sys.exit(2)

    owner, repo = a.repo.split("/", 1)

    # 1) 仓库不存在就建
    st, body = call("GET", f"{API}/repos/{owner}/{repo}", token)
    if st == 404:
        print(f"\n仓库不存在，创建 {a.repo} …")
        st, body = call("POST", f"{API}/user/repos", token, {
            "name": repo,
            "private": (a.visibility != "public"),
            "auto_init": True,
            "description": "记忆库检索评测题库（116 条虚构语料 + 60 道题）",
        })
        if st not in (200, 201):
            print(f"!! 建仓库失败 {st}: {body}", file=sys.stderr)
            sys.exit(3)
        print("   建好了")
    elif st != 200:
        print(f"!! 读仓库失败 {st}: {body}", file=sys.stderr)
        sys.exit(3)

    # 2) 传文件
    if not a.only_visibility:
        for name, text in files:
            path = name
            st, cur = call("GET", f"{API}/repos/{owner}/{repo}/contents/{path}?ref={a.branch}", token)
            sha = cur.get("sha") if isinstance(cur, dict) and st == 200 else None
            if isinstance(cur, dict) and cur.get("content"):
                old = base64.b64decode(cur["content"]).decode("utf-8", "ignore")
                if old.replace("\r\n", "\n") == text:
                    print(f"  = {name} 没变，跳过")
                    continue
            payload = {"message": f"bench: 同步 {name}",
                       "content": base64.b64encode(text.encode("utf-8")).decode(),
                       "branch": a.branch}
            if sha:
                payload["sha"] = sha
            st, body = call("PUT", f"{API}/repos/{owner}/{repo}/contents/{path}", token, payload)
            print(("  + " if st in (200, 201) else f"  !! {st} ") + name)

    # 3) 可见性
    if a.visibility:
        want_private = (a.visibility == "private")
        st, body = call("PATCH", f"{API}/repos/{owner}/{repo}", token, {"private": want_private})
        print(f"  可见性 → {a.visibility}：{st}")
        if st != 200:
            print(f"!! 改可见性失败：{body}", file=sys.stderr)

    print("\n完成。仓库地址：https://github.com/" + a.repo)


if __name__ == "__main__":
    main()
