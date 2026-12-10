# PyInstaller 打包配置：Evo 录制测试工具（便携版）。一般不直接用，运行 python tools/build_record_test.py。
# 打包方式：单文件（onefile）——一个 EvoRecord.exe，放到装好的 Evo 目录里双击就能用。
#
# 只带录制需要的东西：recorder、obs_engine、game_detect、app_settings、paths 是标准库 + 项目内模块，
# 不打包 opencv / onnxruntime / rapidocr 这些识别用的重依赖；numpy 必须带（capture 要用），体积约 25 MB。
import os

ROOT = os.path.dirname(SPECPATH)  # 项目文件夹（本文件在 tools/ 里）
CODE = os.path.join(ROOT, "code")
TOOLS = os.path.join(ROOT, "tools")

datas = [(os.path.join(ROOT, "config"), "config")]  # recording.json、lang（game_lang.load 要读）

a = Analysis(
    [os.path.join(TOOLS, "record_test.py")],
    pathex=[CODE, TOOLS],
    datas=datas,
    excludes=[
        "tkinter", "matplotlib", "IPython", "pytest",
        # 正式版才用得到的重依赖：录制这条路不 import 它们。
        # 注意 numpy 不能排：obs_engine 查「OBS 在图形设置里用哪块显卡」时要 import capture，而 capture 要 numpy
        # （2026-12-10 实测排掉它会在双显卡笔记本上判断不了 OBS 跑哪块卡，日志里还会多一条 ModuleNotFoundError）。
        "cv2", "rapidocr", "onnxruntime", "dxcam", "mss", "PIL",
        "comtypes", "psutil", "pystray", "pythonnet", "clr", "webview", "cryptography",
    ],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="EvoRecord",
    console=True,  # 留个控制台：看得到网页地址和日志，关掉窗口就是退出
    upx=False,     # 不压缩：压缩过的 exe 更容易被杀毒软件误报（和正式版一致）
)
