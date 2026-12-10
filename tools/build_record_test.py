"""打包录制测试工具（便携版）成单文件 EvoRecord.exe。

    python tools/build_record_test.py

产物：dist/EvoRecord.exe（约 25 MB，含 numpy）。把它复制到装好的 Evo 目录里（和 Evo.exe、obs、ffmpeg 同级），
双击就会起网页控制台、自动开浏览器；录像落在那个数据文件夹的 _record_test\\ 里。

需要先装 PyInstaller（只在开发时用，不会打进程序）：python -m pip install pyinstaller
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "tools" / "record_test.spec"
OUT = ROOT / "dist" / "EvoRecord.exe"


def main():
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        raise SystemExit("还没装 PyInstaller，先运行：python -m pip install pyinstaller")

    if not SPEC.is_file():
        raise SystemExit(f"找不到打包配置：{SPEC}")

    print(f"打包中：{SPEC}")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", str(SPEC)],
                   cwd=str(ROOT), check=True)

    if not OUT.is_file():
        raise SystemExit(f"打包完了但没找到产物：{OUT}")
    mb = OUT.stat().st_size / 2 ** 20
    print(f"\n打好了：{OUT}（{mb:.1f} MB）")
    print("用法：复制到装好的 Evo 目录里（和 Evo.exe、obs、ffmpeg 同级），双击运行。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
