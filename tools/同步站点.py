"""把发布包里的六个网页同步到 docs/，供 GitHub Pages 直接托管。

docs/ 生成出来的文件不要手改：改 bench/_发布/web/ 里的源文件，然后跑这个脚本。
"""
import io, os, shutil, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "bench", "_发布", "web")
DST = os.path.join(ROOT, "docs")

FILES = [
    "index.html",
    "记忆库评测器.html",
    "体检报告.html",
    "别人跑出来多少.html",
    "接入你的库.html",
    "题库清单.html",
    "怎么挑.html",
]

os.makedirs(DST, exist_ok=True)
for f in FILES:
    shutil.copyfile(os.path.join(SRC, f), os.path.join(DST, f))

# Pages 别执行 Jekyll，原样吐 html
io.open(os.path.join(DST, ".nojekyll"), "w", encoding="utf-8").write("")

print("同步 %d 页到 docs/" % len(FILES))
