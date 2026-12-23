"""官网部署（tools/deploy_site.py）：只传公开文件、先备份再切换、失败不继续。全程不联网。"""

import hashlib
import io
import subprocess
import tarfile
import tempfile
from pathlib import Path
from unittest import mock

from fake_game import report
from _bootstrap import add_tools_path

add_tools_path()
import deploy_site as site  # noqa: E402


def main():
    checks = {}
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root = base / "site"
        files = {name: name.encode() for name in (*site.PUBLIC, "img/matches-1234abcd.webp", "_headers")}
        for name, data in files.items() | {(".git/config", b"private"), (".wrangler/secret", b"private"),
                                         ("img/key.pem", b"private"), ("draft.html", b"draft")}:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

        calls = []

        def run(cmd, **kwargs):
            calls.append(cmd[0])
            if cmd[0] == "wrangler":
                pages = Path(cmd[3])
                checks["Pages 只备份公开文件和 _headers"] = (
                    {p.relative_to(pages).as_posix(): p.read_bytes() for p in pages.rglob("*") if p.is_file()} == files
                    and kwargs["check"] and kwargs["cwd"] == root)
                (root / "index.html").write_bytes(b"later change")
                return
            data = kwargs["input"]
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
                actual = {p.name: tar.extractfile(p).read() for p in tar}
            checks["香港和 Pages 用同一份快照，香港不带 _headers"] = (
                actual == {k: v for k, v in files.items() if k != "_headers"})
            checks["严格校验主机指纹，整包摘要随 SSH 命令发送"] = (
                kwargs["check"] and "StrictHostKeyChecking=yes" in cmd
                and hashlib.sha256(data).hexdigest() in cmd[-1])

        (base / ".ssh").mkdir()
        (base / ".ssh" / "evo_hk").touch()
        with (mock.patch.object(Path, "home", return_value=base),
              mock.patch.object(site.shutil, "which", side_effect=lambda name: name),
              mock.patch.object(subprocess, "run", side_effect=run) as proc):
            site.deploy(root, dry_run=True)
            checks["试运行不调用 Wrangler 或 SSH"] = not proc.called
            site.deploy(root, dry_run=False)
            checks["先备份再传香港"] = calls == ["wrangler", "ssh"]
            proc.reset_mock()
            proc.side_effect = subprocess.CalledProcessError(1, ["wrangler"])
            try:
                site.deploy(root, dry_run=False)
            except subprocess.CalledProcessError:
                checks["备份出错立即停止"] = proc.call_count == 1
            else:
                checks["备份出错立即停止"] = False

        with mock.patch.object(Path, "is_junction", lambda p: p.name == "img"):
            try:
                site.snapshot(root)
            except OSError:
                checks["拒绝目录联接"] = True
            else:
                checks["拒绝目录联接"] = False
        (root / "privacy.html").write_bytes(b"")
        try:
            site.snapshot(root)
        except OSError:
            checks["空页面阻止部署"] = True
        else:
            checks["空页面阻止部署"] = False
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
