"""Prepare only public assets and the two Nginx virtual hosts."""
import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.add_argument("filing", help="工信部核发的网站备案号，含网站序号")
args = parser.parse_args()
if not re.fullmatch(r"苏ICP备[0-9]+号-[0-9]+", args.filing):
    parser.error("请核对江苏网站备案号及末尾的网站序号")

out = ROOT / "out"
site = out / "public"
site.mkdir(parents=True, exist_ok=True)
for name in ("index.html", "notes.css", "desk.svg"):
    content = (ROOT / "public" / name).read_text(encoding="utf-8")
    if name == "index.html":
        link = f'<a href="https://beian.miit.gov.cn/">{args.filing}</a>'
        if content.count("<!-- filing -->") != 1:
            parser.error("请检查页脚备案号插入位置")
        content = content.replace("<!-- filing -->", link)
    (site / name).write_text(content, encoding="utf-8")

relay = (ROOT.parent / "remote/deploy/nginx.example.conf").read_text(encoding="utf-8")
if relay.count("relay.example.org") != 1 or relay.count("    location / {") != 1:
    parser.error("请核对中转站 Nginx 模板")
config = (ROOT / "nginx.conf").read_text(encoding="utf-8")
relay = relay.replace(
    "    location / {",
    "    location = / { return 302 https://relay.curio.net.cn/connect; }\n    location / {",
)
config += "\n" + relay.replace("relay.example.org", "relay.curio.net.cn")
(out / "curio.conf").write_text(config, encoding="utf-8")
