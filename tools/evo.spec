# PyInstaller 打包配置。一般不直接用它，运行 python tools/build.py 即可（会先生成图标，打包后再放入许可证）。
# 打包方式：文件夹模式（onedir）——一个很小的 Evo.exe 启动器 + _internal 文件夹（依赖、配置、网页、识别模型）。
import os
import subprocess

from PyInstaller.utils.hooks import collect_data_files, copy_metadata

ROOT = os.path.dirname(SPECPATH)  # 项目文件夹（本文件在 tools/ 里）
CODE = os.path.join(ROOT, "code")  # 程序代码
# 素材只打包 git 里有的（2026-11-09 用户确认）：assets/ 里还有只在本机的东西（派圈助手的选手照片 2 GB、队标、头像），绝不能进安装包
ASSETS = subprocess.run(["git", "ls-files", "-z", "assets"], cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8").split("\0")
# 微信小程序（绑定、上传战绩：cloud_sync.py、panel_cloud.py、_cloud.html；国内备用线路 cloud_relay.py）：
# 2026-12-01 起在 git 里（以前只在开发者电脑上）。画二维码的 qr.py 总是打进安装包（看直播页的 B站扫码登录也用它）。
# 小程序上线以前不打进安装包（0.4.0–0.4.3），Evo 找不到它们就不显示那一栏、不同步；2026-10-29 派圈助手过审发布，0.5.0 起打进去（用户确认）
WITH_CLOUD = True
CLOUD_MODULES = ["cloud_sync", "panel_cloud", "cloud_relay"]  # cloud_relay：国内备用线路（2026-11-19）

datas = [
    (os.path.join(ROOT, "config"), "config"),                    # 识别规则
    (os.path.join(ROOT, "panel", "templates"), "panel/templates"),  # 面板网页
    (os.path.join(ROOT, "panel", "static"), "panel/static"),        # 面板样式、字体
    (os.path.join(ROOT, "CHANGELOG.md"), "."),                      # 公告卡片的"更新日志"（notice_center.py，2026-12-07）
    # 2026-12-19 第 45 轮摘壳：原来这里还有一条 build/webview2/MicrosoftEdgeWebview2Setup.exe → "webview2"
    # （2 MB，电脑上没有 WebView2 时问用户要不要装）。Evo 自己的窗口和斗鱼登录窗口都换成 Qt 以后不需要它了
    # ——登录窗口要的是 QWebEngineView（可选的 PySide6-Addons，见 requirements.txt），不是随包带的那个安装程序。
    # tools/build.py 的 get_webview2_setup() 留着不删：webview2.unblock() 还管去掉 DLL 上的下载标记
]
datas += [(os.path.join(ROOT, path), os.path.dirname(path)) for path in ASSETS if path]  # 图标、传奇头像、段位徽章、提示音
datas += collect_data_files("rapidocr")      # 识别模型（.onnx）和识别引擎的配置（.yaml）
datas += copy_metadata("pystray")            # pystray 的许可证信息（LGPL 要求）
datas += copy_metadata("cryptography")      # 局域网传战绩用的临时证书
datas += copy_metadata("psutil")            # 局域网适配器和子网
# PySide6 的许可证信息（LGPL-3.0 要求，add_licenses 那份 README 指着它）：2026-12-19 第 46 轮加
for _qt_meta in ("PySide6-Essentials", "PySide6_Addons"):
    try:
        datas += copy_metadata(_qt_meta)
    except Exception:  # noqa: BLE001  没装那个包（Addons 是可选的）
        pass

a = Analysis(
    [os.path.join(CODE, "evo_app.py")],
    pathex=[CODE],
    datas=datas,
    excludes=["tkinter", "matplotlib", "IPython", "pytest", *([] if WITH_CLOUD else CLOUD_MODULES)],  # 用不到的大模块
    # pystray 是 LGPL：以 .py 源文件形式放在 _internal/pystray 里（不压进程序内部），别人可以换成自己改过的版本
    module_collection_mode={"pystray": "py"},
)
# OpenCV 自带的视频读写组件（ffmpeg，29 MB）：Evo 只读写图片，用不到（2026-10-17 实测读图、存 PNG、缩放、比对都不会加载它）
# ⚠ 第 120 轮复核过：cv2 剩下的 82 MB 全在 cv2.pyd 一个文件里（静态链接的 OpenCV），没有第二刀
a.binaries = [b for b in a.binaries if "opencv_videoio_ffmpeg" not in b[0]]
# opengl32sw.dll（19.7 MB，第 47 轮量出来的）：Mesa 的软件 OpenGL 后备。Evo 用 Qt Widgets（raster 软件光栅，
# 走 GDI / Direct2D，plugins/platforms 里 qwindows.dll + qdirect2d.dll 都在），没有一处 QOpenGLWidget
# → 用不到。真要用 OpenGL 的控件时 Qt 会自己找显卡的 opengl32.dll，找不到才退到这个软件版
a.binaries = [b for b in a.binaries if "opengl32sw" not in b[0]]
# Qt6WebEngineQuick.dll（0.6 MB，第 112 轮）：QtQuick 那一套的 WebEngine，壳全是 Qt Widgets
a.binaries = [b for b in a.binaries if "Qt6WebEngineQuick" not in b[0]]
# ---------- 剪枝表（datas 那一侧，第 120 轮抽出来）----------
# 第 47 / 112 轮在这儿留过三条散过滤（sboms / devtools debug.pak / locales），第 120 轮又加三样，
# 抽成一个 `_trimmed()` 谓词 + 一个循环。每条的理由写在它上面；加一条 = 表里加一行。
# binaries 那三样（ffmpeg / opengl32sw / WebEngineQuick）留在上面不抽：才三条，抽了反而绕。
# ⚠ `tools/qt_bench.py --internal` 按顶层目录报账，剪没剪一眼看得见
KEEP_LOCALES = {"zh-CN.pak", "zh-TW.pak", "en-US.pak"}  # 第 112 轮：Chromium 界面语言包 53 份留三份
#: Qt 自己的界面语言包（第 120 轮）：`PySide6/translations/` 收进来 193 个共 12 MB。全仓没有一处
#: 装 QTranslator（grep 零命中）—— 壳的对话框全是 Qt Widgets 自己画的、中文字符串写死的；
#: QFileDialog 那种标准对话框在 Windows 上走系统原生对话框，按钮也不靠 .qm。留 zh_CN / zh_TW / en
#: 三份，哪天有人装 QTranslator 想要中文还在。**跟 Chromium 无关**：WebEngine 的界面语言走
#: `locales/` 那些 `.pak` + `icudtl.dat`，不读 .qm —— 第 120 轮剪完拿 LoginDialog 验过
KEEP_TRANSLATIONS = {"qt_zh_CN.qm", "qt_zh_TW.qm", "qt_en.qm"}


def _trimmed(path):
    """datas 里这一条剪不剪。`path` 是 TOC 里的原始路径。

    ⚠ 第 120 轮踩的：PyInstaller TOC 里 datas 的 `d[0]` 是**相对路径 + 单反斜杠**
    （`PySide6\\translations\\qt_fa.qm`），第 112 轮那句 `replace("\\\\", "/")` 换的是
    **双**反斜杠，一个都没换掉 —— locales 那条规则因为是不带分隔符的子串才躲过一劫，
    `"/sboms/"` 那条其实从来没生效过。这里统一归一化成 `/` 再配"""
    path = path.replace("\\\\", "/").replace("\\", "/")
    base = os.path.basename(path)
    if "/sboms/" in path:  # 第 47 轮（2.5 MB）：copy_metadata 把 SBOM 也拉进来了，许可证 README 只要许可证全文
        return True
    if "qtwebengine_locales" in path:  # 第 112 轮（43.6 MB）：Chromium 界面语言包，按系统语言挑一份
        return base not in KEEP_LOCALES
    if path.startswith("PySide6/translations/"):  # 第 120 轮（9.9 MB）：Qt 界面语言包，见上面那段注释
        # ⚠ TOC 里是**相对路径**（`PySide6\translations\qt_fa.qm`，无前导 `/`）——
        # 用 in 配 `/PySide6/translations/` 永远不中（第 120 轮 build 完发现 193 个一个没剪）
        return base not in KEEP_TRANSLATIONS
    if base.startswith("qtwebengine_resources") and base.endswith(".debug.pak"):
        # 第 120 轮（2.5 MB）：三份 debug 资源，和下面 devtools 那份同类 —— 只在打开 Chromium
        # 开发者工具时加载；同目录非 debug 那份才是运行时用的。⚠ 按 basename 前缀配不按子串配：
        # `qtwebengine_devtools_resources.pak`（11.1 MB）也含 `qtwebengine_resources` 这个子串
        # （第 112 轮的注释说它「起来就要」——第 121 轮实测推翻，见下面那条）
        return True
    if base == "qtwebengine_devtools_resources.debug.pak":
        # 第 112 轮（72.3 MB）：只在打开 Chromium 开发者工具时加载（F12 / QTWEBENGINE_REMOTE_DEBUGGING）。
        # 壳里没有一处开它（qt_login.LoginDialog 那个小窗口只是加载一个登录页、收 Cookie）
        return True
    if base == "qtwebengine_devtools_resources.pak" and not os.environ.get("EVO_DEVTOOLS"):
        # 第 122 轮（11.1 MB）：非 debug 那份 devtools pak。第 112 轮的注释说「QtWebEngineProcess
        # 起来就要」——第 121 轮实测推翻：挪走它，offscreen QWebEngineView 照样 loadFinished True
        # （profile、cookieStore 都在）；Qt 官方 deploying 文档也写它是 "tools for remote debugging"
        # （`web_engine_library_info.cpp` 里独立的 key，启动不加载）。壳里没有一处开 devtools。
        # 代价：打包版没法 F12 调登录页 —— 要调时 `python tools/build.py --devtools`（置
        # EVO_DEVTOOLS=1，这条规则跳过，pak 回去）
        return True
    if base == "v8_context_snapshot.debug.bin":
        # 第 120 轮（2.3 MB）：同目录那份 v8_context_snapshot.bin（0.7 MB）才是运行时用的
        return True
    return False


a.datas = [d for d in a.datas if not _trimmed(d[0])]
if not WITH_CLOUD:
    a.datas = [d for d in a.datas if os.path.basename(d[0]) != "_cloud.html"]
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Evo",
    console=False,  # 不显示黑色终端窗口；运行记录写在数据文件夹的 logs\evo.log（数据文件夹在哪见 paths.py）
    icon=os.path.join(ROOT, "build", "icon", "evo.ico"),
    upx=False,  # 不压缩：压缩过的 exe 更容易被杀毒软件误报
)
coll = COLLECT(exe, a.binaries, a.datas, name="Evo", upx=False)
