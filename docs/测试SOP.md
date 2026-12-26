# 测试 SOP

什么时候跑哪些测试（2026-11-04 用户定的；2026-11-21 加了"跑模型相关的几组"这一档，同一天改成几组同时跑；2026-12-05 用户定："不发版、攒着更新的时候不用全量测试"，平时跑 `--quick`，全部留给发版）。测试是为了确认没改坏：按改动的范围跑，不多跑，也不少跑。

## 为什么平时不跑全部

全部约 4 分钟，八成时间花在 26 组"整局重放"上：用 `tests/fake_game.py` 把真实截图从头到尾喂给记录程序，把整个模型跑一遍（最慢的两组，游戏里的数据页、游戏画面比例，各约 3.5 分钟）。其余 60 多组是几秒钟的小检查，同时跑约 40 秒，相当于单元测试。

所以平时只跑和改动有关的小检查，加上一组最短的整局重放；全部的整局重放留给发版（`tools/release.py` 自己会跑全部，没通过不打包）。代价是识别改坏了可能要到发版时才发现，见下面「发版前」。

## 平时（不发版）

### 不跑

- 只改文档、注释：`docs/`、AGENTS.md、CLAUDE.md、`release/` 里的文字，代码里的说明和注释
- 改官网（官网仓库 `E:\Evo-Apex\site`）、宣传图：这些不在测试里，打开看效果

### 跑 `python tests/run_all.py --quick`（几秒到约 1 分钟）

改了代码都用这一条：页面、底座、模型（识别、`config/`、记录程序、录像）、数据库 `storage.py`、测试工具、开发脚本。脚本看 git 里**还没提交**的改动，自动挑组，所以要在提交之前跑：

- 改了 `code/` 里的程序（`tests/` 里的帮手如 `fake_game.py` 也算）：跑顺着 import 能走到它的组，间接 import 的也算（比如页面的测试都经过 `panel_app`，改了哪个页面的程序都会跑到）
- 改了 `config/` 里的规则文件（如 `hud.json`、`lang/en/summary.json`）：算作改了读它的程序（代码里写着这个文件名的）；参照图（`config/templates/`）认不出是谁读的，当作模型全改了
- 改了别的文件（`tools/` 的脚本、`panel/` 的页面……）：跑测试文件里写着这个文件名的组
- 改了某个 `test_*.py`、`tests/` 里的正确答案（CSV、JSON）：跑这一组、读这份答案的组，是整局重放也跑
- 整局重放只加跑最短的一组（简体中文的匹配局，约 20 秒），而且只在它用到了改到的程序时跑：改页面、电竞、更新这些用不到它，不跑
- 开头几行写着跑几组、改到了哪些、加不加跑整局重放；"没有组测到"的改动列在下面，提交说明里写清楚是怎么验证的（打开页面看了、运行了一次脚本……）；改了服务器会提醒另外跑 `node server/<名字>/test*.mjs`
- 已经提交了、没有还没提交的改动时：跑所有不是整局重放的组，加上最短的一组整局重放（约 1 分钟）

12-05 按上次各组的用时估：改页面模板 1 组、几秒；改 `tools/publish.py` 5 组、约 8 秒；改识别的 `screens.py` 11 组、约 30 秒；改 `storage.py` 59 组、约 40 秒。

只想跑某一组：`python tests/test_sounds.py`（换成那一组的文件名；直接在 `tests/` 中按文件名或模块引用查找）。

拿不准时跑 `--quick` 就够了，不用再往多跑一档：发版时的全部兜底。

### 想多查一点时（可选）

- 大改识别、适配新界面，想现在就知道整局重放有没有坏：`python tests/run_all.py --model`（约 3.5 分钟）。跑两种组：① 所有整局重放；② 测试文件里直接 import 了这次改到的程序的组（看 git 里还没提交的改动，含新文件）
  - 改了 `config/` 里的某个规则文件：只算改了读它的那几个程序；参照图认不出是谁读的，当作全改了
  - 只改了录像（`tests/run_all.py` 内置 `RECORDING_MODULES` 中的文件和它们读的 `recording.json`）：整局重放只跑最短的一组。重放时录像是关着的，测不到录像；录像关着时什么都不做，由"录像的录制核心"那一组查
  - 没有还没提交的改动：当作模型全改了，整局重放都跑
- 全部：`python tests/run_all.py`（约 4 分钟）

### 审网友的 PR

照 [PR_review.md](PR_review.md) 做：作者那里没有截图，改了模型、`storage.py` 的，照旧在本机跑全部（2026-12-05 用户定的，不改成 `--quick`）。作者跑不了整局重放，CI 也不跑，只有维护者本机能发现识别被改坏；合并前发现可以请作者在 PR 里修，合进 `main` 以后再发现，就要在几十个提交里找是谁弄坏的。这种 PR 一个月几个，放在后台跑。

## 发版前

- 发新版本：`tools/release.py` 自己先跑全部，没通过不打包，不用另外跑
- 攒得差不多、准备发版的前一天，在后台跑一次全部（`python tests/run_all.py`）：有问题早点修，不用等发版当天被拦下来
- 全部没通过、不知道是哪个提交弄坏的：先看没通过的那一项写的是什么读错了；还找不到，用 `git bisect` 把提交一半一半地试（每一步只跑没通过的那一组 `python tests/test_xxx.py`）

## 几组同时跑（2026-11-21 起）

- `run_all.py`（全部、`--quick`、`--model`）每一组单独开一个进程，同时跑几组：默认是 CPU 线程数的一半（开发电脑 16 线程，同时跑 8 组）。全部从约 15 分钟降到约 3.5 分钟（11-21 实测 215 秒），一项检查都没少。以前一组接一组跑，大部分时间在等识别引擎，只用到一个核。同时跑时每组只用一个核（OpenCV 也设成单线程），不然各组互相抢，最慢的那组会拖到两倍多。现在卡在最慢的两组（游戏里的数据页、游戏画面比例，同时跑时各约 3.5 分钟）上，再快要把它们拆开或者记下识别结果
- 每组有自己的临时数据文件夹，互不干扰。上次用时久的先跑（记在 `build/test_times.json`，不进 git），总时间最短；每组跑完就把它的输出整段打出来，最后的结果表照原来的顺序
- `-j N` 改同时跑几组（`-j 1` 就是一组接一组，怀疑几组互相干扰时用）；一组 20 分钟没跑完当作卡住了，算没通过
- 打游戏时别跑：同时跑时 CPU 占得满

## 跑完以后

- 全部 ✅ 才算没改坏。"⏭ 跳过"是找不到截图（截图只在开发者电脑的 `captures/` 里），不算通过，要说出来
- 有 ❌：先修好再提交。不改测试里的正确答案去迁就代码，除非确认原来的答案错了，并告诉用户
- 提交说明的"怎么验证的"里写跑了哪几组（`--quick` 开头那行写着）、结果怎样

## 查 Evo 窗口（2026-12-19 起）

改 `code/qt_*.py` 之后光看测试不够 —— 有些毛病只在真窗口上看得见（切页卡不卡、字叠没叠、豆腐块）。这几条是第 61–63 轮踩出来的：

- **别用维护者的鼠标**。`SetCursorPos` / `mouse_event` / `SetForegroundWindow` 都会抢指针。合法的三条路：
  ① `QWidget.grab()` 从**自己 show 出来的**窗口上截（最好的路，中文正常、不抢鼠标）；
  ② `QT_QPA_PLATFORM=offscreen` + `grab()`（布局对，但**中文全是豆腐块 □** —— QPA 没有 CJK 字体库，`qt_theme.register_fonts()` 救不回来）；
  ③ BitBlt 只读截图，要活窗口在。
- **探针脚本用 `write` 工具写**，别用 `pwsh -c` 嵌三引号（那个坏了八次）。
- **输出这样回读**：`cmd /c ".venv\Scripts\python.exe -u 脚本 > %TEMP%\qtprobe\out.txt 2>&1"`，再 `read_bytes()` + utf-8/utf-16 兜底。pwsh 管道会把 Qt 那句 `Cannot find font` 的 stderr 提成 `NativeCommandError` 并把 stdout 截断，`| Select-Object -First N` 同样截。
- **offscreen 要跟上真窗口的主题**：`qt_theme.register_fonts()` **和** `win.apply_theme(...)` 都要调，不调 `apply_theme` 侧边栏量出来是 h=25 step 29，调了才是活窗口的 h=43 step 47。
- **杀窗口按命令行，不按进程名**：`Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match 'qt_shell|qt_app|probe_win' }`。窗口已经开着更省事：`EnumWindows` 找标题「Evo」→ `PostMessage(hwnd, 0x0010, 0, 0)` 发 `WM_CLOSE`。详见 [AGENTS.md](../AGENTS.md) 协作约定。
- **量切页耗时**分三段：A `show_page` 本身 / B 紧跟的 `processEvents` 排干 / C 一次 `grab()` 强制真绘制。九页跑三轮，第 1 轮是冷启动（建页 + 首次取数），第 2、3 轮是热的。**热的还慢才是每次都干**，只有第 1 轮慢是一次性成本。
- **在同一个进程里造第二次「冷」**：`win._pages.pop(key)` + `win.pages.removeWidget` + `setParent(None)` + `deleteLater()`，再走一遍。忘调 `deleteLater` 会攒两份控件，量出来的数不可信（第 63 轮就是这么把 esports 的 1579 ms 误判成一次真实卡顿的）。
- **探针 id 往下接着编**：`%TEMP%\qtprobe\ov4xxx.py`，下一个空闲是 **4580**。

## 整窗自动审计 `tools/qt_audit.py`（2026-12-21 第 64 轮起）

改 `code/qt_*.py` 之后想把九页都过一遍眼睛，跑这个。它自己造数据、自己切页、自己抓图、自己找毛病，**不用人点任何东西**：

```
python tools/qt_audit.py                        # 九页全扫，截图 + 报告
python tools/qt_audit.py --click                # 每页把能点的按钮也点一遍
python tools/qt_audit.py --page esports.page --live   # 只一页 + 真平台（查豆腐块）
python tools/qt_audit.py --theme light --limit 5 --keep --json
```

- **为什么不用鼠标**：切页在进程内调 `win.show_page(key)`；点按钮用 `QAbstractButton.click()`（Qt 内部直接调 `animateClick()`，不经过 `SendInput`，指针一动不动）；抓图用 `QWidget.grab()`（走 QPaintEngine，不 BitBlt 屏幕）。三条路一条 Win32 输入都不发，窗口甚至可以不上前台
- **验收数据**：20 局边界行（第一名 / 垫底 / 0 杀 0 伤害 / 全 `None` / 超长传奇名 / 跨天 23:59 / 跨月 00:01 / 跨年 / 收藏 / 待确认 / 双排三排 / 伤害 6000+）+ 8 条反馈（160 字标题、240 字正文）+ 9 个整局和 3 个高光片段。库让 **`storage.connect()` 建**，别自己 `CREATE TABLE` —— 自己建的列名会错，`sync_names()` 立刻 `no such column: name_key`。录像页的数据源是**文件夹**不是库：`panel_recordings.folder()` → `recorder.video_files()` 扫一层子文件夹里的 `*.mp4` → 读旁边同名 `.json`；假 mp4 写 2 KB 零字节就够（`mp4_duration()` 找不到 `moov` box 返回 `None`，`load()` 接着用 meta 里的 `duration`）
- **审计项**：① 越界 ② 零宽 ③ 重叠 ④ 豆腐块 ⑤ 只剩省略号 ⑥ 脏值（`None`·`nan`·`Infinity`，词边界匹配）⑦ 空态 ⑧ 标题空 ⑨ 控件数（>800 提示虚拟化候选）⑩ 按钮没 `objectName` ⑪ 文字被裁 ⑫ 假按钮，加一条「窗口被顶宽」。⑦⑩⑫ 只报 ⚠ 不算不过
- **⑤ 只查 `QLabel`**：elide（`Qt::ElideRight`）只会发生在 QLabel 上，`QAbstractButton` 的 `text()` 是原样绘制。`evoRecQuick`「删除筛选结果…」那个 `…` 是「点开会问一句」的 UI 约定，`evoMapsNext`「正在获取…」是加载态占位 —— 拿长度当判据会把两种都报成 ❌
- **⑫ 假按钮**：光标是手型、不是 `QAbstractButton`、而且 `focusPolicy` 里没 `StrongFocus` —— 三条都满足才报。手型光标在告诉玩家「这儿能点」，可它是 `QFrame`：Tab 跳不过来、空格没反应、读屏什么都念不出。全仓库这种 `QFrame` 当按钮有 21 处（`grep 'def mousePressEvent|\.mousePressEvent *=' code/qt_*.py`），第 64 轮修了工具页四张卡、总览那条待确认横幅、设置页 10 个开关，剩下的等审计报出来再修。**父链上已经有人是手型光标的跳过**（Qt 的 cursor 沿父子链继承，4 张卡的 13 个控件第一版全报了一遍）
- **抓图落在** `%TEMP%\evo-audit\shots\<页名>.png`。offscreen 那一档中文是豆腐块，但 rect 和 text 是准的 —— 十二项里十一项审的都是 rect 和 text，两档一样准，只有豆腐块要 `--live`
- **`EVO_DATA_DIR` 必须在任何项目代码 import 之前设**：`code/paths.py:218` 是 `DATA_DIR, DATA_SOURCE = resolve_data_dir()`，**模块级常量**，只在 import 那一刻读一次 env。而 `make_db()` 第一行就是 `import storage` → `paths` 在这一步进来。env 设晚了的后果是审计的录像页和反馈页**审的是维护者的真文件夹**，造出来的 12 个录像和 8 条反馈全摆在没人看的地方（第 64 轮完整复查抓到的最要命的一条）。同理 `feedback_cache.json` 是 `data` 的**兄弟**不是儿子（`feedback._disk_path()` 读 `DATA_DIR / "feedback_cache.json"`）
- **看报告之前先想：这一项的判据是不是把三种东西混成一种了**。⑪ 的 234 条里三类假阳性（折行的正文 / tooltip 混进来 / grid 格子装不下）、⑫ 的 25 条里九条是子控件继承的手型光标、⑤ 的 3 条全是加载态和 UI 约定 —— 每一类都是「一个判据量了三种控件」
- **看报告先看「窗口被顶宽」**：单页的 `minimumSizeHint()` 会经 `QStackedWidget` 变成整窗的最小宽度，一个 QLabel 写满一行字就能把 1280 顶到 1522，**而且切回哪一页都不缩回来**。第 64 轮抓到的两个真 bug 都是这个病
- **每页切之前脚本自己 `resize(1280, 860)`**：不然第一页顶宽之后，后面每一页都量到撑出来的宽度，「谁顶宽的」这条就废了
- **`except Exception` 别包得太宽**：⑫ 第一版整段包在 `try: … except Exception: continue` 里，结果 `Qt` 忘了 import、`NameError` 被那个 except 吞掉，整项静默失效 —— 跑出来 0 条，看着像「没有假按钮」。**宽 except 兜住的不只是 Qt 的怪毛病，还有自己写错的名字。** 去掉 try，让 NameError 炸到 `audit_page` 那层报成「这一页炸了」
- **排干之后还要 30 轮 `processEvents()`**：骨架换真页只要 2 轮，但 grid 的 `minimumSize` 一层层传上去、窗口被顶宽或者卡片塌下去，都是那之后才发生。只多跑 1 轮就抓图，抓到的是布局中途的样子（第 64 轮那 436 条假阳性就是这么来的）

## 测试是怎么做的

- `tests/fake_game.py` 用"假摄像头"把真实截图按顺序喂给记录程序，数据写进临时文件夹（不碰正式数据），时钟是假的。正确答案写在 `tests/` 里的 CSV 和测试文件里
- 临时文件夹：测试先 import 了 `fake_game`，`tempfile.mkdtemp`、`TemporaryDirectory` 不写 `dir=` 也都建在这一组自己的临时文件夹里，结束时一起删（2026-12-08 起；以前建在系统的 `%TEMP%` 里没人删，两个月攒了几千个、几 GB）。测试里拿 Flask 的文件响应（`send_file`）用 `with`，用完就关。输出最后出现"⚠ 测试的临时文件夹没删干净"时，是有文件到结束还开着，照它列的文件去查
- 每一组是一个 `tests/test_*.py`，有一个顶层 `main()`，经 `run_all.py` 的 `result_to_exit_code()` 映射为子进程退出码（`0` 通过、`3` 跳过、其余非 `0` 失败）：支持按进程退出码返回 `int`（`0` 通过、`3`/`SKIP_CODE` 跳过、其它非 `0` 整数失败，直接 `raise SystemExit(0/1/3)` 同样有效），也兼容存量布尔写法（`True` 通过、`False` 没通过、`None` 跳过）；返回其它类型一律报错判失败。`run_all.py` 会跑 `tests/` 里所有的 `test_*.py`，不用登记（2026-12-05 起；以前要登记，有 4 组忘了，发版时一直没跑）；想让结果表里显示好懂的名字，加进 `run_all.py` 的 `TESTS`（写模块名，如 `"test_sounds"`），不然用文件开头说明的第一句。`run_all.py` 用 `--one 模块名` 在单独的进程里跑一组
- 测试只 import 项目代码，项目代码不能 import 测试（否则 PyInstaller 会把测试打进安装包）。要用 `tools/` 里的脚本时，用 subprocess 运行它
