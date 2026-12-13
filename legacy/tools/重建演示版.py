# -*- coding: utf-8 -*-
"""生成一份「带演示成绩」的副本，只为看跑完之后的样子。

源页面不改动；副本里多一段 __DEMO_PAYLOAD 和一条黄色提示条，
点「看完了，恢复原样」会把 localStorage 还原。

用法：
    python tools/重建演示版.py
    python tools/重建演示版.py --bench F:\\AI-WORK\\记忆库\\题库-外挂\\bench --out D:\\演示-跑完分
    python tools/重建演示版.py --payload tools\\demo_payload.json

默认 bench 取仓库里的 bench/，默认输出到仓库同级目录的「演示-跑完分」。
"""

import argparse
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

PAGES = [
    "记忆库评测器.html",
    "体检报告.html",
    "别人跑出来多少.html",
    "接入你的库.html",
]

DEMO_STYLE = """<style>
#demobar{position:relative;z-index:1;background:#ffe9a8;color:#5a4300;
  font:600 13.5px/1.5 -apple-system,"Microsoft YaHei",sans-serif;padding:9px 14px;margin:0 0 14px;border-radius:10px;
  display:flex;align-items:center;gap:14px;justify-content:center;flex-wrap:wrap}
#demobar a{color:#7a3b00;text-decoration:underline;cursor:pointer}
</style>
"""

DEMO_BAR = (
    '<div id="demobar">这是<b>演示数据</b>，不是真的跑分——只为让你看跑完之后的页面。'
    '<a onclick="__demoClear()">看完了，恢复原样</a></div>'
)

DEMO_BLOCK = """<script>
/* 演示：往页面里塞一份假的跑分成绩，只为让你看「跑完之后长什么样」。
   动真数据之前先把原值备份起来，点「恢复」就还原，不用手抄。 */
(function(){
  var D = window.__DEMO_PAYLOAD;
  var K = ["mb_last_v2", "mb_last_ts", "mb_last_meta", "mb_runs", "mb_lib", "mb_mode", "mb_hist"];
  try{
    if (!localStorage.getItem('mb_demo_backup')) {
      var bak = {};
      K.forEach(function(k){ bak[k] = localStorage.getItem(k); });
      localStorage.setItem('mb_demo_backup', JSON.stringify(bak));
    }
    localStorage.setItem('mb_last_v2', JSON.stringify(D.rows));
    localStorage.setItem('mb_last_ts', String(D.ts));
    localStorage.setItem('mb_last_meta', JSON.stringify(D.meta));
    localStorage.setItem('mb_lib', D.lib);
    localStorage.setItem('mb_runs', JSON.stringify({'demo|92': D.runs}));
    localStorage.setItem('mb_mode', 'api');
    try{ localStorage.setItem('mb_qset','92'); }catch(e){}
    if(D.hist) localStorage.setItem('mb_hist', JSON.stringify(D.hist));
  }catch(e){}
})();
window.__demoClear = function(){
  try{
    var bak = JSON.parse(localStorage.getItem('mb_demo_backup')||'{}');
    ["mb_last_v2", "mb_last_ts", "mb_last_meta", "mb_runs", "mb_lib", "mb_mode", "mb_hist"].forEach(function(k){
      if (bak[k] === null || bak[k] === undefined) localStorage.removeItem(k);
      else localStorage.setItem(k, bak[k]);
    });
    localStorage.removeItem('mb_demo_backup');
  }catch(e){}
  location.reload();
};
</script>
"""

WRAP_RE = re.compile(r'<div class="wrap">[ \t]*\r?\n', re.I)


def load_payload(path):
    with io.open(path, encoding="utf-8") as f:
        data = json.load(f)
    for key in ("rows", "meta", "ts", "runs", "lib"):
        if key not in data:
            raise SystemExit("演示数据缺字段 %s：%s" % (key, path))
    return data


def read(path):
    with io.open(path, encoding="utf-8") as f:
        return f.read()


def write(path, text):
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def inject(name, src_text, payload_text):
    """把 payload、注入块、提示条、样式塞进页面副本。"""
    if "window.__DEMO_PAYLOAD" in src_text or 'id="demobar"' in src_text:
        raise SystemExit("%s 看起来已经是演示版，别在演示版上再注一遍" % name)

    head = src_text.find("<head>")
    if head < 0:
        raise SystemExit("%s 里找不到 <head>" % name)

    body = src_text[: head + 6] + "\n" + payload_text + "\n" + DEMO_BLOCK + "\n" + src_text[head + 6:]

    tail = body.find("</head>")
    if tail < 0:
        raise SystemExit("%s 里找不到 </head>" % name)
    body = body[:tail] + DEMO_STYLE + body[tail:]

    m = WRAP_RE.search(body)
    if not m:
        raise SystemExit("%s 里找不到 <div class=\"wrap\">" % name)
    body = body[: m.end()] + DEMO_BAR + "\n" + body[m.end():]

    return body


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench", default=os.path.join(REPO, "bench"), help="源页面所在目录")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(REPO), "演示-跑完分"), help="副本输出目录")
    ap.add_argument("--payload", default=os.path.join(HERE, "demo_payload.json"), help="演示成绩数据")
    args = ap.parse_args()

    if not os.path.isdir(args.bench):
        raise SystemExit("源目录不存在：%s" % args.bench)
    if not os.path.isfile(args.payload):
        raise SystemExit("演示数据不存在：%s" % args.payload)

    os.makedirs(args.out, exist_ok=True)
    payload = load_payload(args.payload)
    payload_text = "<script>window.__DEMO_PAYLOAD = " + json.dumps(payload, ensure_ascii=False) + ";</script>"

    ok = 0
    for name in PAGES:
        src_file = os.path.join(args.bench, name)
        if not os.path.isfile(src_file):
            print("跳过（源页面不存在）：%s" % name)
            continue
        out = inject(name, read(src_file), payload_text)
        write(os.path.join(args.out, name), out)
        print("%s → %d 字节" % (name, len(out)))
        ok += 1

    entry = os.path.join(args.bench, PAGES[0])
    if os.path.isfile(entry):
        copy = read(os.path.join(args.out, PAGES[0]))
        write(os.path.join(args.out, "index.html"), copy)
        print("index.html → %d 字节（等于 %s）" % (len(copy), PAGES[0]))

    if ok == 0:
        raise SystemExit("一页都没生成，检查 --bench")

    print("完成：%s" % args.out)


if __name__ == "__main__":
    main()
