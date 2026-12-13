# -*- coding: utf-8 -*-
"""安装题库：有记忆库就挂到它的控制页面上；没有就在桌面放一个快捷方式。

用法：双击 安装题库.bat（或 python 安装题库.py）
      python 安装题库.py --desktop     强制走桌面快捷方式（试装用）
      python 安装题库.py --check       只看会走哪条路，不动任何东西
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAGES = ["记忆库评测器.html", "别人跑出来多少.html", "接入你的库.html", "体检报告.html", "SKILL.md", "开始评测.ps1", "开始评测.bat"]
SUBDIRS = ["v2", "results"]
PAGE_ENTRY = "记忆库评测器.html"
URL_PORT = 7788

ROUTE_MARK = '@app.get("/bench/{rest:path}")'
ROUTE_BLOCK = '''    # ---------------------------------------------------------------- 题库（只读静态）
    # 题库是三个单文件网页 + 题目语料（v2/）+ 实测结果（results/），放在 mnemo/bench_site/。
    # 只读、不碰库、不需要令牌：页面自己拿 /v1 去问（问的时候页面里填地址与令牌）。
    _BENCH_SITE = Path(__file__).resolve().parent / "bench_site"

    def _bench_resolve(rest: str) -> Path:
        base = _BENCH_SITE.resolve()
        p = (base / (rest or "index.html")).resolve()
        if p != base and base not in p.parents:
            raise HTTPException(status_code=400, detail="路径不合法")
        if p.is_dir():
            p = p / "index.html"
        if not p.exists() or not p.is_file():
            raise HTTPException(status_code=404, detail="题库里没有这个文件")
        return p

    def _bench_media(name: str) -> str:
        low = name.lower()
        if low.endswith(".html"):
            return "text/html; charset=utf-8"
        if low.endswith(".json"):
            return "application/json"
        if low.endswith(".jsonl") or low.endswith(".txt") or low.endswith(".md"):
            return "text/plain; charset=utf-8"
        if low.endswith(".png"):
            return "image/png"
        return "application/octet-stream"

    @app.get("/bench", response_class=HTMLResponse)
    def bench_fix_slash() -> str:
        """题库首页固定带尾斜杠：否则页内相对链接会跑到站点根上去。"""
        return ('<meta charset="utf-8"><title>题库</title>'
                '<meta http-equiv="refresh" content="0;url=/bench/">'
                '<p style="font:15px/1.7 sans-serif;padding:26px">正在打开题库…<a href="/bench/">点这里继续</a></p>')

    @app.get("/bench/", response_class=HTMLResponse)
    def bench_home() -> FileResponse:
        p = _bench_resolve("index.html")
        return FileResponse(str(p), media_type="text/html; charset=utf-8")

    @app.get("/bench/{rest:path}")
    def bench_file(rest: str) -> FileResponse:
        p = _bench_resolve(rest)
        return FileResponse(str(p), media_type=_bench_media(p.name))

'''

PANEL_BTN = ('<a class="btn ghost small" href="/bench/" target="_blank" rel="noopener" '
             'style="text-decoration:none" title="118 条语料、74 道题：测你自己的库、看别人跑出来多少">题库</a>')
PANEL_ANCHOR = '<a class="btn ghost small" href="/help" target="_blank" rel="noopener" style="text-decoration:none">说明书</a>'


def say(msg=""):
    print(msg, flush=True)


def candidates():
    """可能装着记忆库的目录（往下两级找 mnemo/api.py 或 mnemo/ 包）。"""
    home = Path.home()
    out = []
    seen = set()

    def add(p: Path):
        try:
            r = p.resolve()
        except OSError:
            return
        if r in seen:
            return
        seen.add(r)
        out.append(r)

    here = HERE
    levels = [here] + [p for p in here.parents]
    for base in levels[:5]:
        add(base)
        add(base / "repo")
    add(home / "mnemo")
    add(home / "Documents" / "mnemo")
    add(Path(os.environ.get("LOCALAPPDATA", home)) / "mnemo")
    return out


def looks_like_mnemo(p: Path) -> bool:
    return (p / "mnemo" / "api.py").exists() and (p / "scripts" / "run_local.py").exists()


def probe_service(port: int):
    """探一下 7788 上跑的是不是 mnemo。是就返回它的 /health（里面有数据文件路径）。"""
    url = "http://127.0.0.1:%d/health" % port
    try:
        with urllib.request.urlopen(url, timeout=1.5) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return None
    # 只认 mnemo 的 /health：带向量后端和模型名，别人家的服务不会有这两样
    if isinstance(data, dict) and data.get("vector_backend") and data.get("embed"):
        data["_port"] = port
        return data
    return None


def program_from_health(data) -> Path | None:
    """从 /health 里的数据文件路径反推程序目录：<程序>/data/mnemo.db → <程序>。"""
    db = (data or {}).get("db") or ""
    if not db:
        return None
    p = Path(db)
    for up in (p.parent, p.parent.parent, p.parent.parent.parent):
        if looks_like_mnemo(up):
            return up
    return None


def find_mnemo():
    """先找服务（最准），再按位置猜。找到就返回 (程序目录, 服务信息或 None, 来源说明)。"""
    for port in (URL_PORT, 7789, 7790):
        h = probe_service(port)
        if h:
            prog = program_from_health(h)
            if prog:
                return prog, h, "从 %d 端口在跑的服务反推出来" % port
            return None, h, "%d 端口有记忆库在跑，但程序目录不在数据文件旁边" % port
    for c in candidates():
        if looks_like_mnemo(c):
            return c, probe_service(URL_PORT), "按文件夹位置找到"
    return None, probe_service(URL_PORT), ""


def copy_pages(site: Path) -> int:
    site.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in PAGES:
        src = HERE / f
        if src.exists():
            shutil.copy2(src, site / f)
            n += 1
    if (HERE / PAGE_ENTRY).exists():
        shutil.copy2(HERE / PAGE_ENTRY, site / "index.html")
    for d in SUBDIRS:
        s, t = HERE / d, site / d
        if not s.exists():
            continue
        t.mkdir(parents=True, exist_ok=True)
        for item in s.rglob("*"):
            if item.is_file():
                rel = item.relative_to(s)
                (t / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, t / rel)
    return n


def patch_api(api: Path) -> str:
    s = api.read_text(encoding="utf-8")
    if ROUTE_MARK in s:
        return "已挂过"
    anchor = '    @app.get("/lib/{name}")'
    if s.count(anchor) != 1:
        return "找不到插入点"
    api.with_suffix(".py.bak").write_text(s, encoding="utf-8")
    api.write_text(s.replace(anchor, ROUTE_BLOCK + anchor), encoding="utf-8")
    return "已加路由"


def patch_panel(panel: Path) -> str:
    if not panel.exists():
        return "没有面板文件"
    s = panel.read_text(encoding="utf-8")
    if "/bench/" in s:
        return "已挂过"
    if s.count(PANEL_ANCHOR) != 1:
        return "找不到按钮位置"
    panel.write_text(s.replace(PANEL_ANCHOR, PANEL_ANCHOR + "\n  " + PANEL_BTN), encoding="utf-8")
    return "已加按钮"


def make_shortcut() -> Path:
    desk = Path(os.path.join(os.environ.get("USERPROFILE", str(Path.home())), "Desktop"))
    if not desk.exists():
        desk = Path(os.path.join(os.environ.get("USERPROFILE", str(Path.home())), "OneDrive", "Desktop"))
    desk.mkdir(parents=True, exist_ok=True)
    target = HERE / PAGE_ENTRY
    if not target.exists():
        raise SystemExit("题库首页文件不在，先确认这个文件夹是完整的。")
    url = target.as_uri()
    lnk = desk / "记忆库评测.url"
    lnk.write_text("[InternetShortcut]\r\nURL=" + url + "\r\nIconIndex=0\r\n", encoding="utf-8")
    return lnk


def main():
    forced_desktop = "--desktop" in sys.argv
    only_check = "--check" in sys.argv

    say("=" * 54)
    say("  记忆库评测题库 · 安装")
    say("=" * 54)
    say()

    repo, health, why = find_mnemo()
    port = (health or {}).get("_port") or URL_PORT
    if forced_desktop:
        repo, health = None, health
        why = ""

    # ---------- 1. 有没有库 ----------
    say("[1/4] 找记忆库：" + (str(repo) if repo else "没有找到"))
    if repo and why:
        say("      （" + why + "）")

    if health:
        try:
            cnt = health.get("counts") or {}
            total = sum(v for v in cnt.values() if isinstance(v, int))
            say("[2/4] 服务在跑：%d 端口，库里 %s 条" % (port, total))
        except Exception:
            say("[2/4] 服务在跑：%d 端口" % port)
    else:
        say("[2/4] 服务没在跑（不影响安装，装完再启动就行）")

    # ---------- 2. 没库：桌面快捷方式 ----------
    if repo is None:
        if health:
            # 库在跑，只是程序目录不在常见位置：不丢快捷方式，直接说清楚
            say()
            say("[3/4] 库在跑，但题库没挂上去：我没找到记忆库的程序文件夹。")
            say("      两种办法任选：")
            say("      · 把本文件夹挪到记忆库程序文件夹的旁边，再双击一次本安装器；")
            say("      · 或者先这样用：双击本文件夹里的「记忆库评测器.html」，一样能测。")
            return
        if only_check:
            say("[3/4] 会走：桌面快捷方式")
            return
        say("[3/4] 这台电脑上没有记忆库，改在桌面放一个快捷方式…")
        lnk = make_shortcut()
        say("      已放到桌面：" + str(lnk))
        say()
        say("[4/4] 完成。以后双击桌面上那个「记忆库评测」就能打开题库。")
        say("      它不依赖记忆库；哪天装了记忆库，再双击一次本安装器，就会挂到控制页面里。")
        return

    # ---------- 3. 有库：挂上去 ----------
    site = repo / "mnemo" / "bench_site"
    say("[3/4] 把题库挂到记忆库上：" + str(site))
    if only_check:
        say("      会拷 %d 个文件（页面 + SKILL.md）+ v2/ + results/" % len(PAGES))
        say("[4/4] 会走：http://127.0.0.1:%d/bench/" % port)
        return

    n = copy_pages(site)
    r1 = patch_api(repo / "mnemo" / "api.py")
    r2 = patch_panel(repo / "mnemo" / "panel.html")
    say("      页面 %d 个；路由：%s；面板按钮：%s" % (n, r1, r2))

    if r1 not in ("已挂过", "已加路由"):
        say()
        say("[提示] 自动改程序没成功（%s）。改在桌面放快捷方式，功能一样。" % r1)
        lnk = make_shortcut()
        say("      已放到桌面：" + str(lnk))
        return

    # ---------- 4. 收尾 ----------
    say()
    say("[4/4] 完成。用法：")
    if r1 == "已加路由":
        say("      1) 把记忆库关掉重开一次（新加的题库入口要重启才生效）")
        say("      2) 打开 http://127.0.0.1:%d/bench/" % port)
        say("         或进管理面板，右上角多了一个「题库」按钮")
    else:
        say("      1) 题库早就挂好了，这次只是把页面更新到最新")
        say("      2) 打开 http://127.0.0.1:%d/bench/ ，或点面板右上的「题库」" % port)
    say("      3) 只想看别人跑出来多少：直接双击本文件夹里的「记忆库评测器.html」")
    say()
    say("      两句容易混的话：")
    say("      · 在题库页里「交给 AI 接」，是让 AI 把语料写进库、把分跑出来——那叫接入，")
    say("        它不会改记忆库的程序，所以控制页面里不会多出「题库」这一项。")
    say("      · 双击本安装器，才叫安装：题库这几个页面会搬进记忆库，控制页面里能点进来。")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        say()
        say("出错了：" + str(e))
        say("把这段文字发给帮你装库的人即可。")
    say()
    if "--check" not in sys.argv:
        try:
            input("按回车关闭…")
        except EOFError:
            pass
