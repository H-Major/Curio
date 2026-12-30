"""Build a deployment-specific portal without editing the shared frontend."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parent
out = root / "out"
with tempfile.TemporaryDirectory(dir=out) as temp:
    workspace = Path(temp)
    front = workspace / "frontend"
    remote = workspace / "remote"
    for name in ("src", "public"):
        shutil.copytree(root.parent / "frontend" / name, front / name)
    for name in ("index.html", "package.json", "pageShell.mjs", "remoteBuild.mjs"):
        shutil.copyfile(root.parent / "frontend" / name, front / name)
    (front / "node_modules").symlink_to(root.parent / "frontend/node_modules")
    remote.mkdir()
    for name in ("build_remote.py", "go.mod", "go.sum"):
        shutil.copyfile(root.parent / "remote" / name, remote / name)
    for name in ("internal", "cmd", "protocol"):
        shutil.copytree(root.parent / "remote" / name, remote / name)

    page = front / "src/components/views/IntroductionPage.vue"
    source = page.read_text()
    changes = {
        'href="/connect"': 'href="https://relay.curio.net.cn/connect"',
        "连接我的电脑": "远程连接",
        "import IntroAuthor from '@/components/intro/IntroAuthor.vue';": "",
        "<IntroAuthor signature />": "",
        '<IntroAuthor class="mt-16 px-3" />': (
            f'<a href="https://beian.miit.gov.cn/">{sys.argv[1]}</a>'
        ),
    }
    for original, replacement in changes.items():
        if source.count(original) != 1:
            raise SystemExit(f"介绍页已变更，请核对部署适配位置 {original}")
        source = source.replace(original, replacement)
    page.write_text(source)
    subprocess.run([sys.executable, remote / "build_remote.py", "site"], check=True)
    os.replace(remote / "bin/curio-relay", out / "curio-relay")
    if (out / "chat").exists():
        shutil.rmtree(out / "chat")
    (front / "portal-dist").rename(out / "chat")
