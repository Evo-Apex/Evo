"""单独上传官网：python tools/deploy_site.py [--dry-run]。和 publish.py 第 5 步使用同一份工作区快照。"""

import argparse
import hashlib
import io
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

SITE = Path(__file__).resolve().parents[2] / "site"
PUBLIC = (
    "index.html", "privacy.html", "changelog.html", "bind.html", "404.html",
    "style.css", "bind.css", "favicon.ico", "img/evo-e.png", "img/favicon-e-32.png", "img/quark.svg",
    "fonts/ChakraPetch-500.woff2", "fonts/ChakraPetch-600.woff2", "fonts/ChakraPetch-700.woff2", "fonts/OFL.txt",
)
HOST = "root@47.242.57.106"


def snapshot(site):
    """只读允许公开的文件，拒绝符号链接和 Windows 目录联接。新页面需同步更新清单。"""
    for directory in (site, site / "img", site / "fonts"):
        if directory.is_symlink() or directory.is_junction() or not directory.is_dir():
            raise OSError(f"官网目录缺失或指向别处：{directory}")
    shots = sorted(f"img/{p.name}" for p in (site / "img").iterdir()
                   if re.fullmatch(r"(matches|overview|settings)-[0-9a-f]{8}\.webp", p.name))
    files = {}
    for name in (*PUBLIC, *shots, "_headers"):
        path = site / name
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            raise OSError(f"官网文件缺失、为空或指向别处：{path}")
        files[name] = path.read_bytes()
    return files


def archive(files):
    """在内存中打包，避免把站点目录中的其他资料或 Pages 配置传到香港。"""
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as tar:
        for name, data in files.items():
            if name != "_headers":
                item = tarfile.TarInfo(name)
                item.size = len(data)
                tar.addfile(item, io.BytesIO(data))
    return output.getvalue()


# 同一时刻只允许一个切换。切换前核对整包，切换后从本机经 Caddy 读取网页，验证公网证书和文件内容。
ACTIVATE = r"""
set -euo pipefail
cd /srv/evotracker
exec 9>.deploy.lock
flock -n 9
old=$(readlink current)
test -d "$old"
umask 022
new=$(mktemp -d releases/RELEASE-XXXXXX)
cat > "$new.tar.gz"
echo "DIGEST  $new.tar.gz" | sha256sum -c -
tar --no-same-owner -xzf "$new.tar.gz" -C "$new"
unlink "$new.tar.gz"
chmod 755 "$new"
switch_site() {
    ln -s "$1" "$new.link"
    mv -Tf "$new.link" current
}
rollback() {
    if [ "$(readlink current)" = "$new" ]; then
        switch_site "$old"
        echo "HTTPS check failed, restored $old" >&2
    fi
}
trap rollback EXIT
switch_site "$new"
check() {
    curl -fsS --max-time 10 --resolve evotracker.cn:443:127.0.0.1 "https://evotracker.cn/$1" | cmp - "$new/$2"
}
check "" index.html
check changelog changelog.html
check privacy privacy.html
check "bind?c=TEST" bind.html
check style.css style.css
trap - EXIT
echo "HTTPS OK: $old -> $new"
"""


def deploy(site, *, dry_run):
    files = snapshot(site)
    data = archive(files)
    digest = hashlib.sha256(data).hexdigest()
    print(f"    {len(files) - 1} 个官网文件，香港压缩包 {len(data)} 字节。Pages 另带 _headers。", flush=True)
    if dry_run:
        print("    （试运行）只检查本机文件，不上传。")
        return

    key = Path.home() / ".ssh" / "evo_hk"
    ssh, wrangler = shutil.which("ssh"), shutil.which("wrangler")
    if not ssh or not wrangler or not key.is_file():
        raise OSError(f"请检查 OpenSSH、Wrangler 和本机密钥 {key}")
    with tempfile.TemporaryDirectory(prefix="evo-pages-") as tmp:
        for name, content in files.items():
            path = Path(tmp) / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(content)
        print("    先备份到 evotracker.pages.dev", flush=True)
        subprocess.run([wrangler, "pages", "deploy", tmp, "--project-name", "evotracker",
                        "--branch", "main", "--commit-dirty=true"], cwd=site, check=True)

    print("    部署香港官网，核对压缩包、证书和网页", flush=True)
    script = ACTIVATE.replace("RELEASE", digest[:12]).replace("DIGEST", digest)
    cmd = [ssh, "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
           "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=20", "-i", str(key), HOST,
           "bash -c " + shlex.quote(script)]
    try:
        subprocess.run(cmd, input=data, check=True)
    except subprocess.CalledProcessError as e:
        raise OSError(f"香港官网部署失败（SSH 返回码 {e.returncode}），请核对上方输出后重试") from e


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="检查本机文件，不联网")
    try:
        deploy(SITE, dry_run=parser.parse_args().dry_run)
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"官网部署中止：{error}")
