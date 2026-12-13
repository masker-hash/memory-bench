"""0.30 一键发布：跑总检 → 打 tag → 推 tag → 建 GitHub Release → 传 zip。

默认 dry-run，只打印要做的事和检查结果；确认后加 --go 才真发。

用法：
    python tools\\0.30-一键发布.py            # 演练，不动远端
    python tools\\0.30-一键发布.py --go       # 真发（会打 tag、推 tag、建 Release、传 zip）
"""
import argparse
import json
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TAG = "v0.30"
ZIP = ROOT / "发布" / "记忆库评测题库-0.30.zip"
BODY_FILE = ROOT / "tools" / "0.30-Release正文.md"
TOKEN_FILE = Path(r"F:\AI-WORK\记忆库\_secrets\gh.token")
REPO = "masker-hash/memory-bench"
PROXY = "http://127.0.0.1:7897"


def sh(args, mask=None):
    r = subprocess.run(args, cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    if mask:
        out = out.replace(mask, "***")
    return r.returncode, out


def api(path, token, payload=None, method="GET", raw=None, ctype=None, host="https://api.github.com"):
    url = host + path
    data = None
    headers = {"Authorization": "token " + token, "User-Agent": "bench-release",
               "Accept": "application/vnd.github+json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode()
        headers["Content-Type"] = "application/json"
    elif raw is not None:
        data = raw
        headers["Content-Type"] = ctype
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"https": PROXY, "http": PROXY}))
    with opener.open(req, timeout=60) as r:
        return json.loads(r.read().decode())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--go", action="store_true", help="真的发（默认只演练）")
    a = ap.parse_args()

    print("=== 1/5 总检 ===")
    rc, out = sh([sys.executable, str(ROOT / "tools" / "发版前总检.py")])
    print(out.splitlines()[-1] if out else "(没有输出)")
    if rc != 0:
        print("总检没过，不发。")
        return 1
    if not ZIP.exists():
        print("包不存在：%s" % ZIP)
        return 1
    body = BODY_FILE.read_text(encoding="utf-8")
    title = body.splitlines()[0].split("TITLE:", 1)[1].strip()
    text = body.split("BODY:", 1)[1].strip()
    print("标题：%s" % title)
    print("正文 %d 字；包 %d 字节" % (len(text), ZIP.stat().st_size))

    print("=== 2/5 tag ===")
    tags = sh(["git", "tag", "-l", TAG])[1]
    if tags.strip():
        print("本地已有 %s，跳过打 tag" % TAG)
    else:
        print("将打：git tag -a %s -m \"0.30 首发：真题 82、全量 96\"" % TAG)

    print("=== 3/5 推 tag ===")
    print("将推：git push <token>@github.com/%s.git %s" % (REPO, TAG))

    if not a.go:
        print("\n演练结束（什么都没动）。确认没问题加 --go 真发。")
        return 0

    token = TOKEN_FILE.read_text().strip()
    print("=== 2/5 tag（执行）===")
    if not tags.strip():
        rc, out = sh(["git", "tag", "-a", TAG, "-m", "0.30 首发：真题 82、全量 96"])
        print(out or ("tag 打好" if rc == 0 else "打 tag 失败"))
        if rc != 0:
            return 1
    print("=== 3/5 推 tag（执行）===")
    rc, out = sh(["git", "-c", "http.proxy=" + PROXY, "-c", "https.proxy=" + PROXY,
                  "push", "https://%s@github.com/%s.git" % (token, REPO), TAG], mask=token)
    print(out)
    if rc != 0:
        return 1

    print("=== 4/5 建 Release ===")
    try:
        rel = api("/repos/%s/releases" % REPO, token, {
            "tag_name": TAG, "name": title, "body": text, "draft": False, "prerelease": False},
            method="POST")
    except urllib.error.HTTPError as e:
        if e.code == 422:   # 这个 tag 已经有 Release 了，接着往下传附件
            print("这个 tag 已经有 Release，读出来继续：")
            rel = api("/repos/%s/releases/tags/%s" % (REPO, TAG), token)
        else:
            print("建 Release 失败：%s %s" % (e.code, e.read().decode()[:300]))
            return 1
    print("Release：%s" % rel.get("html_url"))
    rid = rel["id"]

    print("=== 5/5 传 zip ===")
    # 附件名用纯 ASCII：中文名到 GitHub 会被吃掉大半（实测「记忆库评测题库-0.30.zip」变成「-0.30.zip」）
    name = urllib.parse.quote("memory-bench-0.30.zip")
    up = api("/repos/%s/releases/%s/assets?name=%s" % (REPO, rid, name), token,
             raw=ZIP.read_bytes(), method="POST", ctype="application/zip",
             host="https://uploads.github.com")
    print("附件：%s（%d 字节）" % (up.get("browser_download_url"), up.get("size", 0)))
    print("\n发完了。剩下开公开榜、把链接贴出去这两件是人来做。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
