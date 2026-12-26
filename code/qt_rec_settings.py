"""设置页「录像」那一栏（`_settings_recording.html` 886 行的上半，1–446）。

第 27 轮，阶段 4 最后一个模板的前半：录像的开关、策略、试录、起录点、模式、剪高光、保留条件、
录制画面、画质、声音、麦克风、硬盘上限、保存位置。剩下 446–886 那 440 行是截图清理那一块
（`_shots.html`），第 28 轮。

**数据层白捡**：`panel_recordings.settings_view()`（1630–1725 行）是个纯函数，40 个键一次给全，
只有一处 `session.pop(NOTE_KEY)` 是 flask 的——壳里把 note 从外面传进来。2300 行的
`panel_recordings.py` 里那几十处 flask 命中全在路由和 `app_template_global` 上。

```
录下每一局   开关 + 「这台电脑用 NVIDIA 显卡编码」 + 用不了时那句 + 重新检测
录制策略     Evo（自己录）/ OBS（用玩家自己的 OBS）；选 OBS 时画质那几项不显示，不是变灰
试录         按已保存的设置试录，手动停止
从哪里开始录  跳伞时（默认）/ 选传奇时
录哪些模式   排位 / 匹配 / 外卡 三个勾
剪高光       录制模式（整局 / 只录高光）+ 高光包括哪些事件 + 每种事件前后几秒
整局保留条件  全部保留 / 只保留吃鸡局 / 按条件（击杀 ≥ N、击倒、助攻、吃鸡）
录制画面     只录 Apex 的窗口 / 录整个屏幕（Windows 10 上窗口录不了，那一项 disabled）
画质         分辨率 × 帧数 × 画质 × 编码格式 + 自定义码率 + 「一局约 X GB」那一行
声音         只录 Apex 的声音 / 电脑上所有的声音；选后者时多一行「录哪个播放设备」
麦克风       开关 + 设备 + 音量滑块 + 录 5 秒测试
硬盘上限     1–10000 GB + 保护空间那句（还剩几局、几局被保护）
保存位置     当前路径 + 更改保存位置… + 恢复默认
```

第 28 轮之前还差的：`_shots.html` 那一块、`RecordingTest` / `MicTest` 那两个后台线程、
`read_obs()` 那条链。

第 115 轮（照模板补说明）：`tools/qt_copy.py --keys _settings_recording.html --min 4`
那一趟从 48 条缺字降到 4 条，剩那 4 条是尺子自己的切分差（见 `COPY` 那段注释）。
补进去的除了字，还有**壳里原来根本没有的六块东西**：

```
:23-27   「重新检测」那颗按钮        `recheck()` 第 27 轮就写好了，一直没人调
:56-57   OBS 策略的说明 + 状态      两个 div，壳里只有一个 desc → 说明进 desc、状态进 error
:83-95   试录那一组另外五颗         壳里只有一颗「试录」：录起来停不掉、录完开不了文件夹、删不掉
:156-179 「高级选项」那个折叠块      四种事件前后几秒 + 「恢复默认的秒数」，壳里只有四个勾
:203-217 保留条件三处名字          容器 / 那句提示 / 「至少 N 杀」那个框
:254-285 画质那三句                规格提示 + AV1 / H.265 各自跟着编码格式变的那两句
:388-443 硬盘上限和保存位置         `:388` 那句说明、`:390` 那个黄条、`:422`/`:428`/`:443`
```

**第 118 轮**（lead 那条「QLabel 建了塞进 layout 以后没人更新它」）：

```
:84      `<div id="rec-test-status" role="status" aria-live="polite">`
```

整栏唯一一个活状态 div。网页每 250 ms 读一次 `recording_test.status()` 往里写一句
（脚本 `:796-801` 六个分支）。壳里 `RecPanel` 栏头右边那一格就是它的位置 ——
`:1609` `QLabel("")` 建出来、`head.addWidget()` 挂上去，**全文件没有一处 `setText`**，
永远一个空标签躺在那儿。第 118 轮：

- `test_status_text(status)` —— `:796-801` 那六个分支（`obs_engine.RecordingCheck.status()`
  给的正好是 `elapsed` / `summary` / `error` 这三个键）
- `RecSection._test_status()` 写进 `RecPanel.status`（`status_label` 那个属性），
  `idle` 就收起来
- `RecPanel._test_t`（250 ms）—— 试录活着的时候才转，`idle` 自动停
- 顺手补 `_test_state()` 里漏的两处换字：`:758` 「开始试录」↔「重新试录」、
  `:765` 「取消」↔「取消试录」；`_test_extra()` 里 `:838` `:839` `:846` `:850` `:871` `:875`
  那六句

坑见 `docs/面板.md`「Qt 壳里的录像设置栏」。
"""

from pathlib import Path

# ---------- 名字表（照 panel_recordings 136–165 行那七张）----------
STRATEGY_NAMES = {"evo": "Evo", "obs": "OBS"}
START_NAMES = {"drop": "跳伞时", "select": "选传奇时"}
SOURCE_NAMES = {"window": "只录 Apex 的窗口", "desktop": "录整个屏幕"}
MODE_NAMES = {"full": "整局录像", "highlights": "只录高光"}
SIZE_NAMES = {"native": "原画面", "1080p": "1080p（推荐）", "720p": "720p"}
CODEC_NAMES = {"h264": "H.264", "hevc": "H.265", "av1": "AV1"}
AUDIO_SOURCE_NAMES = {"game": "只录 Apex 的声音", "system": "电脑上所有的声音"}
HIGHLIGHT_NAMES = {"knocked": "自己倒地"}
# ⚠ 第 84 轮：第三项照 `_settings_recording.html:200` 写全 ——「只保留满足条件的局」
KEEP_MODES = (("all", "全部保留"), ("wins", "只保留吃鸡局"), ("filtered", "只保留满足条件的局"))
LIMIT_RANGE = (1, 10000)
MIC_VOLUME = (0, 100)
EVENT_LEAD = 3
EVENT_TAIL = 6
TITLE = "录像"
BETA_TAG = "实验"


# ---------- 说明文字（照 `panel/templates/_settings_recording.html` 原文抄）----------
# 第 115 轮。`tools/qt_copy.py` 那把尺子是**照模板逐句查壳里有没有**：模板那边
# `qt_copy.py:86 tag_pieces()` 按 `，。；：、` 和空格切句，壳那边 `:113 shell_words()`
# 多切了 `！？ … — · （） 「」 《》`。所以**一句里带 `（）`、`……`、`！` 的，两边切出来
# 的块不一样、必然对不上** —— 这种就在下面照模板那个断点用 `+` 拆成几个字面量
# （`ast` 里 `+` 是 BinOp，每一段各是一个 `Constant`，`shell_words` 连原样整段一起收）。
# 不带那些标点的照抄一整句就行。每条上面写模板的 `文件:行号`。
#
# ⚠ 这四条还是对不上，是**尺子自己的切分差**、不是壳里少字（`--min 4` 全表 48 条，
# 补完剩这 4 条，`--min 4/5/6` 都一样）：模板 piece 中间带 `（`，壳那边把 `（）` 当
# 分隔符切开了 ——
#   `:195` 不符合的局（如落地成盒）会自动删掉   壳里 `:381` 那句一字不差
#   `:274` 码率（kbps                        壳里 `码率（kbps）` 一字不差
#   `:390` 再录一局（约                       壳里 `再录一局（约 X）就超过上限` 一字不差
#   `:443` 改回默认位置（数据文件夹里的          壳里 `改回默认位置（数据文件夹里的 recordings）` 一字不差
# 要压掉得在壳里单放一条「正好等于模板那个 piece」的字面量（把括号里的内容切一半），
# 那是为了骗尺子改文案，不值得。测试 `copy_checks()` 把这一组钉成已知豁免。

#: `:53` 策略选 Evo 时那句（固定的，不跟着当前值变）
STRATEGY_EVO_DESC = "如果出现不稳定的情况，请选择 OBS 方案"
#: `:56` 选 OBS 时那句（2026-11-29 用户改的说法）
STRATEGY_OBS_DESC = "使用自己的 OBS 软件录制：画质、声音和其他参数请直接在 OBS 里设置"

#: `:68` / `:70` 「从 OBS 读取」那颗按钮和它那个 form 的 `data-busy`
OBS_READ_LABEL = "从 OBS 读取"
OBS_READ_BUSY = "正在读取…"
#: `:24` / `:26` 「重新检测」那颗按钮和它那个 form 的 `data-busy`
RECHECK_LABEL = "重新检测"
RECHECK_BUSY = "正在检测…"

#: ---------- 第 130 轮：上游 #293 那批加的六句 ----------
#: `:19` 那个 `#rec-encoder-status` 的 `encoder_pending` 那一支
#: （`{% elif rec.encoder_pending %}正在检测显卡硬件编码器…{% endif %}`）
ENCODER_PENDING = "正在检测显卡硬件编码器…"
#: `:317` 那个 `<option value="" disabled selected>`（`rec.devices_pending` 那一支）
DEVICE_PENDING = "正在检测播放设备…"
#: `:362` 同上（`rec.mics_pending`）
MIC_PENDING = "正在检测麦克风…"
#: `:450-452` 那个 `#rec-move-existing` 的 `<span>`
#: ⚠ 整串放一个常量：`（` `，` 都是 `qt_copy` 的分隔符，拆散了对不上
MOVE_VIDEOS_LABEL = "同时搬迁现有旧录像（推荐，自动保留隐藏的 .json、.jpg 与 .favorite 旁车）"
#: `:458` `copying` / `verifying` 那一支（`:460` `failed` 那一支跟着）
MOVE_VIDEOS_RUN = "正在迁移旧录像到 {target}（{percent}%）…"
MOVE_VIDEOS_FAILED = "迁移未完成：{error}"
#: `:319` `:364` 那颗 `#rec-devices-refresh` / `#rec-mics-refresh`（`data-refresh-devices`）
DEVICES_REFRESH = "刷新设备"
#: `:465` 那个 `#rec-move-start-btn`（`btn btn-primary`）
MOVE_START = "开始迁移"
#: 第 141 轮：预检那几句（`_settings_recording.html:955-990` runCheck / `:1006-1010`）
MOVE_CHECK_SUMMARY = ("将把 {videos} 个录像（共 {files} 个文件，含隐藏旁车，约 {total}）"
                      "安全迁移到 {target}{free}。全部复制校验通过后再切换保存位置并清理旧文件。")
MOVE_CHECK_FAIL = "不能迁移到这里：{why}"
MOVE_CHECK_ERROR = "预检失败：Evo 没有回答"
MOVE_STARTED = "正在启动后台迁移…"

#: `:83` 试录那一行
TEST_DESC = "按已保存的设置试录，手动停止；试录视频仅临时预览，不会加入录像库，退出自动清理。"
#: `:83` 后半那句只有 Evo 策略时有（`{% if rec.strategy == 'evo' %}`）
TEST_DESC_APEX = "找不到 Apex 时会录整个屏幕。"
#: `:88` / `:89` / `:90` / `:91` / `:92` / `:95` 试录那一组另外五颗
TEST_START = "开始试录"       # `:87`
TEST_START_AGAIN = "重新试录"  # `:758` 那一支：录过一次以后这颗按钮换字
TEST_STOP = "停止试录"
TEST_CANCEL = "取消"
TEST_CANCEL_ON = "取消试录"    # `:765` 那一支：starting 那一格换字
TEST_BUSY = "正在处理…"
TEST_OPEN = "打开所在目录"
TEST_DELETE = "删除试录"
TEST_REPLAY = "试录回放"

#: `:84` 那个 `<div id="rec-test-status" role="status" aria-live="polite">` —— 整栏唯一一个
#: `role="status"`。网页每 250 ms 读一次 `recording_test.status()` 往里写一句（脚本 `:796-801`）。
#: 壳里这个 div 落在 `RecPanel` 头那一排右边：第 118 轮以前那一格是个空 `QLabel`
#: （`:1609` 建出来 `head.addWidget()` 挂上去，**全文件没有一处给它 setText**）。
TEST_STATUS_STARTING = "正在准备试录…"
TEST_STATUS_RECORDING = "正在录制，已录 "   # `:797` 后面接秒数
TEST_STATUS_RECORDING_TAIL = " 秒"
TEST_STATUS_SAVING = "正在处理试录视频…"
TEST_STATUS_ERROR = "试录失败："
TEST_STATUS_DISCARDED = "试录已丢弃"
TEST_STATUS_DONE = "试录完成 · "           # `:801` 后面接 summary
TEST_STATUS_READ_FAIL = "试录状态读取失败"   # `:782`
TEST_STATUS_STOPPING = "正在结束试录…"      # `:838`
TEST_STATUS_CANCELLING = "正在取消试录…"    # `:839`
TEST_DELETED = "已删除试录"                # `:871`
TEST_DELETE_FAIL = "删除试录失败"           # `:875`
TEST_OPEN_FAIL = "无法打开试录所在目录"      # `:846` `:850`

#: `:156` 高光事件多语种那句。三段都是照模板的断点拆的：`<a …>反馈群</a>` 把一句切成
#: 两个 run（`击倒、…欢迎加入` 和 `帮助适配！`），`……` 两边尺子切法不一样（顶上那段说过），
#: 所以「助攻击倒等事件…欢迎加入」得单独占一个 `Constant`
HL_LANG_DESC = ("击倒、"
                + "助攻击倒等事件还在适配多语种中……欢迎加入"
                + "反馈群"
                + "帮助适配！")
#: `:160` 那个 `<details><summary>`「高级选项」
HL_MORE_TITLE = "高级选项"
#: `:169` / `:173` 两个滑块的 `aria-label`（`{{ e.name }}：事件前录几秒`）
HL_BEFORE_LABEL = "事件前录几秒"
HL_AFTER_LABEL = "事件后录几秒"
#: `:179` 「恢复默认的秒数」
HL_MORE_RESET = "恢复默认的秒数"

#: `:195` 整局保留条件那一行下面那句（固定的，不跟着下拉框变）。中间那对括号是
#: 尺子的切分差（见顶上那段），壳里这一句和模板一字不差
KEEP_DESC = "默认每局都留；选了后两项，打完一局并读完击杀事件，不符合的局（如落地成盒）会自动删掉，节省硬盘"

#: `:203` `#rec-keep-options` 那个容器的 `aria-label`
KEEP_GROUP_LABEL = "满足任一项即保留整局"
#: `:204` `满足以下<strong>任意一项</strong>即保留整局：` —— `<strong>` 那两个断点照拆
KEEP_HINT = "满足以下" + "任意一项" + "即保留整局："
#: `:217` 至少 N 杀那个框的 `aria-label`
KEEP_MIN_KILLS_LABEL = "保留整局所需的最少击杀数"

#: `:254` 画质那一组顶上那句（三个下拉的 `aria-describedby` 都连着它）。
#: `Evo` 那个前缀照模板拆：模板的中文 run 从「建」字起（`Evo建议您在…`）
SPECS_HINT = "Evo" + "建议您在当且仅当您的电脑配置足够高的时候再选择更高的录制规格。"
#: `:274` 码率那一行的名字（`rec-kbps`）
KBPS_LABEL = "码率（kbps）"
#: `:284` AV1 那两句。`AV1` 前缀和 `H.264` 后缀照模板断点拆
#: （模板的中文 run 到「H」就断了 —— ASCII 的 `.` 不在那个字符类里）
CODEC_AV1_NOTE = ("AV1" + "虽然在储存空间上会更省，但是其录制的MP4格式不被微信和QQ等主流平台识别，因此推荐使用H"
                  + ".264录制")
#: `:285` H.265 那两句
CODEC_HEVC_NOTE = "H.265 录像当前暂不生成缩略图且跳过黑屏检测，不影响正常录制与播放"

#: `:377` 麦克风那行「再听一遍」
MIC_REPLAY = "再听一遍"

#: `:388` 硬盘上限那句的后半（前半按当前数字拼）
LIMIT_DESC_TAIL = "。超过上限时，录完一局从最旧的删起，跳过收藏和快速剪辑"
#: `:390` 保护空间那个黄条，四段
LIMIT_WARN_HEAD = "收藏和快速剪辑共占 "
LIMIT_WARN_OVER = "已达到上限"
LIMIT_WARN_DONE = "。新录的未收藏录像也可能被自动清理。可调高上限，或"
LIMIT_WARN_LINK = "去录像页取消收藏。"

#: `:429` 「更改保存位置…」那个折叠里那句（`<p class="setting-desc">`）。
#: ⚠ 第 144 轮：以前壳里只有短的那半截（`:422` 时代那句「已经录好的不会搬过去，
#: 还留在原来的地方。」挂在浏览… 的 tooltip 上）—— `qt_copy` 严口径抓出 `:429` 整句
#: 「默认仅更改新录像的保存位置，已经录好的不会搬过去，还留在原来的地方。」缺一截。
#: 网页那边这句是**常显**的（`<details>` 展开就在 summary 下面），壳里挂浏览… 的
#: tooltip + 保存位置那一行的说明下面（`set_error` 那一格，跟硬盘上限那个黄条同路）
FOLDER_DESC = "默认仅更改新录像的保存位置，已经录好的不会搬过去，还留在原来的地方。"
#: `:430` 那个 `#rec-sidecar-warning` 黄条（`banner-warn`）。
#: ⚠ 第 144 轮：`qt_copy` 抓出来壳里整条没有。网页那边**常显**（`<details>` 里面），
#: `<code>` 那几个是行内代码 —— 壳里纯文本，代码片段直接写进去
SIDECAR_WARNING = ("若手动搬运旧录像，请直接搬运整个 YYYY-MM（按月份）和 highlights 文件夹"
                   "（内含隐藏的 .json 与 .favorite 文件），切勿仅复制 .mp4，"
                   "否则事件时间轴、高光关联与收藏标记会丢失。")
#: `:422` 「更改保存位置…」那个折叠里那句（浏览… 的 tooltip；`:429` 整句见 `FOLDER_DESC`）
FOLDER_HINT = "已经录好的不会搬过去，还留在原来的地方。"
#: `:428` 文件夹那个框的标签
FOLDER_LABEL = "存到哪个文件夹"
#: `:443` 恢复默认那颗按钮（模板原文；`:390` 那个黄条里的链接是另一句）
FOLDER_RESET = "改回默认位置（数据文件夹里的 recordings）"


# ---------- 纯逻辑 ----------
class _NoSession(dict):
    """`settings_view()` 里唯一那处 flask：`session.pop(NOTE_KEY, None)`。

    壳里没有 request，塞一个 dict 进去顶掉模块级的 `session`（`pop` 用 dict 的那个）。"""

    def get(self, key, default=None):
        return dict.get(self, key, default)


def _with_session(func, session=None):
    """把 `panel_recordings.session` 临时换成 `_NoSession`（换回来，别污染别的模块）。"""
    import panel_recordings

    saved = getattr(panel_recordings, "session", None)
    panel_recordings.session = session if session is not None else _NoSession()
    try:
        return func()
    finally:
        if saved is None:
            del panel_recordings.session
        else:
            panel_recordings.session = saved


def collect(session=None):
    """整栏的数据（`panel_recordings.settings_view()` 的壳里版）。

    第 27 轮的坑就是这一处：`session.pop(NOTE_KEY, None)` 在 request context 外面抛
    「Working outside of request context」，整栏就剩一个 `{"shown": False, "error": …}`。
    塞一个 `_NoSession` 顶掉模块级的 session 就通了。"""
    try:
        import panel_recordings

        return _with_session(panel_recordings.settings_view, session)
    except Exception as error:  # noqa: BLE001 —— 没装 ffmpeg / 没内置 OBS 时也要能画
        return {"shown": False, "error": str(error)}


def note_of(view, where):
    """某一项下面那句结果（模板 8–10 行的 `note()` 宏）：`{"where", "text", "error"}`。"""
    note = (view or {}).get("note")
    if isinstance(note, dict) and note.get("where") == where:
        return note
    return None


def note_text(view, where=""):
    got = note_of(view, where)
    return (got or {}).get("text", "") if got else ""


def shown(view):
    """这一栏显不显示（模板 12 行：没带 ffmpeg 又没开着时整栏不显示）。"""
    return bool((view or {}).get("shown"))


def blocked_note(view):
    """开关下面那句「用不了」（模板 22 行）。"""
    return (view or {}).get("blocked") or ""


def encoder_text(view):
    """「这台电脑用 NVIDIA 显卡编码」（模板 `:19`）。

    ⚠ 第 130 轮：`:19` 那个 `{% if %}…{% elif rec.encoder_pending %}正在检测显卡硬件编码器…{% endif %}`
    —— 还没测出来那一支壳里回的是空串（那一行整个不显），上游加了这句"""
    got = view or {}
    if got.get("encoder"):
        return f"这台电脑用 {got['encoder']}编码"
    if got.get("encoder_pending"):
        return ENCODER_PENDING
    return ""


def encoder_pending(view):
    """`:19` 那个 `aria-busy="true"`（还没测出来的那一档）。"""
    got = view or {}
    return bool(got.get("encoder_pending") and not got.get("encoder"))


def recheck(view):
    """要不要给「重新检测」那个按钮（模板 23、1705 行）。"""
    return bool((view or {}).get("recheck"))


def strategy_note(view):
    """录制策略下面那句（模板 `:50-58`）。

    ⚠ 第 115 轮：原来这一支**两种策略各回一句自己的** —— 选 OBS 时回的是「OBS 连上了」
    那种状态，`:56` 那句固定的说明（「使用自己的 OBS 软件录制：画质、声音和其他参数请
    直接在 OBS 里设置」，2026-11-29 用户改的说法）壳里根本没有。模板那边是**两个 div**：
    `:56` 说明（`rec-obs-desc`）+ `:57` 状态（`rec-obs-status`）。壳里一行只有一个
    `desc`，所以说明走 `desc`、状态走 `line.error` 那一格（见 `strategy_status`）。"""
    if (view or {}).get("strategy") == "obs":
        return STRATEGY_OBS_DESC
    return STRATEGY_EVO_DESC


def strategy_status(view):
    """选 OBS 时下面那句「OBS 连上了 / 还没连上」（模板 `:57`，`rec-obs-status`）。

    没选 OBS 时回空串。写在行下面 `error` 那一格（`SettingRow.error`，`:770`）。"""
    got = view or {}
    if got.get("strategy") != "obs":
        return ""
    obs = got.get("obs") or {}
    if obs.get("ok"):
        return obs.get("text") or "OBS 连上了"
    return obs.get("error") or "还没连上 OBS"


def test_desc(view):
    """试录那一行（模板 `:83`）。后半那句只有 Evo 策略时有 —— OBS 策略下试录走
    `RecordingCheck`，抓的是 OBS 那边的画面，不存在「找不到 Apex」。"""
    tail = TEST_DESC_APEX if (view or {}).get("strategy") == "evo" else ""
    return TEST_DESC + tail


def test_status_text(status):
    """`:84` 那个 `role="status"` 里写的一句（网页脚本 `:796-801` 那六个分支）。

    `obs_engine.RecordingCheck.status()`（`:2070` 那一支）给的正好是这三个键：
    `{"state": "recording", "elapsed": 3.2}` / `{"state": "done", "summary": "…"}` /
    `{"state": "error", "error": "…"}`，其余只有 `state`。

    ⚠ `discarded` 那一支网页有、壳里没有：`RecordingTest.delete()` 删完把 `self.check`
    置成 None → `status()` 回 `idle`，所以那句 `已删除试录`（`:871`）由
    `_test_extra()` 删完直接给，不走这里。"""
    got = status or {}
    state = str(got.get("state") or "idle")
    if state == "starting":
        return TEST_STATUS_STARTING
    if state == "recording":
        return TEST_STATUS_RECORDING + f"{int(got.get('elapsed') or 0)}" + TEST_STATUS_RECORDING_TAIL
    if state == "saving":
        return TEST_STATUS_SAVING
    if state == "error":
        return TEST_STATUS_ERROR + str(got.get("error") or TEST_STATUS_READ_FAIL)
    if state == "done":
        return TEST_STATUS_DONE + str(got.get("summary") or "")
    return ""


def obs_only(view, key):
    """选 OBS 策略时**不显示**的那几项（模板 229 行注释：不显示，不是变灰）。"""
    return (view or {}).get("strategy") != "obs" or key not in (
        "source", "sizes", "fps", "qualities", "kbps", "codec", "audio_sources", "devices", "mics", "mic")


def strategy_options(view):
    return [(one.get("value"), one.get("name")) for one in (view or {}).get("strategies") or []]


def start_options(view):
    return [(one.get("value"), one.get("name")) for one in (view or {}).get("starts") or []]


def start_desc(view):
    return (view or {}).get("start_desc") or START_NAMES.get((view or {}).get("start"), "")


def mode_options(view):
    return [(one.get("value"), one.get("name")) for one in (view or {}).get("modes") or []]


def event_rows(view, key="hl_events"):
    """高光包括 / 保留条件那些勾（模板 148、206 行）。"""
    return [(one.get("kind"), one.get("name"), bool(one.get("on")))
            for one in (view or {}).get(key) or []]


def event_names(view, key="hl_events"):
    return [(kind, name) for kind, name, _on in event_rows(view, key)]


def source_options(view):
    """录制画面那两个（`window` 在 Windows 10 上 disabled）。"""
    return [(one.get("value"), one.get("name"), bool(one.get("disabled")))
            for one in (view or {}).get("sources") or []]


def source_label(view):
    for value, name, _disabled in source_options(view):
        if value == (view or {}).get("source"):
            return name
    return ""


def audio_options(view):
    return [(one.get("value"), one.get("name")) for one in (view or {}).get("audio_sources") or []]


def size_options(view):
    return [(one.get("value"), one.get("name")) for one in (view or {}).get("sizes") or []]


def fps_options(view):
    return [(int(one), f"{one} 帧") for one in (view or {}).get("fps") or []]


def quality_options(view):
    return [(one.get("value"), one.get("name")) for one in (view or {}).get("qualities") or []]


def codec_options(view):
    return [(one.get("value"), one.get("name"), bool(one.get("ready")), one.get("why", ""))
            for one in (view or {}).get("codecs") or []]


def codec_names(view):
    return [(value, name) for value, name, _ready, _why in codec_options(view)]


def codec_why(view, value):
    """不能选的原因（模板 286 行：写在这行下面，不写进选项——选项一长下拉框被撑宽）。"""
    for one, name, ready, why in codec_options(view):
        if one == value and not ready:
            return why
    return ""


def device_options(view):
    """`:317` 那个 `<select>` 的选项。

    ⚠ 第 130 轮：`rec.devices` 空的时候模板画一颗 `<option value="" disabled selected>
    正在检测播放设备…</option>` —— 壳里原来回空列表，那一行一个选项都没有。"""
    got = (view or {}).get("devices") or []
    if not got:
        return [("", DEVICE_PENDING, True)] if device_pending(view) else []
    return [(one.get("value"), one.get("name"), bool(one.get("selected"))) for one in got]


def mic_options(view):
    """`:362` 同上（`正在检测麦克风…`）。"""
    got = (view or {}).get("mics") or []
    if not got:
        return [("", MIC_PENDING, True)] if mic_pending(view) else []
    return [(one.get("value"), one.get("name"), bool(one.get("selected"))) for one in got]


def device_pending(view):
    """`:316` 那个 `aria-busy="true"`。"""
    return bool((view or {}).get("devices_pending") and not (view or {}).get("devices"))


def mic_pending(view):
    """`:361` 同上。"""
    return bool((view or {}).get("mics_pending") and not (view or {}).get("mics"))


def move_videos_text(view):
    """`:454-462` 那个 `#rec-move-panel` 那一句（三个 phase 各一支）。

    `phase` 是 `copying` / `verifying` / `failed` 的时候才显（`:455` 那个 `hidden`）。"""
    move = (view or {}).get("move") or {}
    phase = str(move.get("phase") or "idle")
    if phase in ("copying", "verifying"):
        return MOVE_VIDEOS_RUN.format(target=move.get("target") or "", percent=move.get("percent") or 0)
    if phase == "failed":
        return MOVE_VIDEOS_FAILED.format(error=move.get("error") or "")
    return ""


def move_videos_shown(view):
    """`:455` 那个 `hidden`（`copying` / `verifying` / `failed` 三档才显）。"""
    return str(((view or {}).get("move") or {}).get("phase") or "idle") in ("copying", "verifying", "failed")


def selected_device(view):
    for value, _name, on in device_options(view):
        if on:
            return value
    return ""


def selected_mic(view):
    for value, _name, on in mic_options(view):
        if on:
            return value
    return ""


def device_row_shown(view):
    """「录哪个播放设备」只在声音选「电脑上所有的声音」时显示（模板 307 行）。"""
    return ((view or {}).get("current") or {}).get("audio_source") == "system"


def mic_row_shown(view):
    return (view or {}).get("strategy") == "evo"


def quality_row_shown(view):
    return (view or {}).get("custom") is True


def estimate_text(view):
    """「一局约 X GB，硬盘剩 Y GB 能存 Z 局」那一行（模板 245 行下面）。"""
    # `settings_view()["estimate"]` 是**字符串**（panel_recordings.estimate 直接回一句给人看的话），
    # 不是 dict：第 27 轮那个坑是照 dict 写就 AttributeError 了
    got = (view or {}).get("estimate")
    if isinstance(got, str):
        return got
    if isinstance(got, dict):
        text = got.get("text") or ""
        if text:
            return text
        size = got.get("bytes") or got.get("mb")
        return f"一局约 {size_text(size)}" if size else ""
    return ""


def estimate_for(view, size, fps, quality, codec):
    """`estimates` 那张表按组合查（键是 `size|fps|quality|codec`）。"""
    table = (view or {}).get("estimates") or {}
    return table.get(f"{size}|{fps}|{quality}|{codec}")


def estimate_for_kbps(view, kbps):
    """自定义码率那一支（键是 `custom|kbps`）。"""
    table = (view or {}).get("estimates") or {}
    for key, value in table.items():
        if key == f"custom|{kbps}":
            return value
    return None


def size_text(n):
    """字节数 → 「1.2 GB」（模板 197 行的壳里版）。"""
    try:
        value = float(n)
    except (TypeError, ValueError):
        return "0 B"
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def limit_text(view):
    return f"{(view or {}).get('limit', 30)} GB"


def limit_clamp(value, low=None, high=None):
    """硬盘上限那个框：越界就夹回去（模板 157 行的 LIMIT_RANGE）。"""
    low, high = low or LIMIT_RANGE[0], high or LIMIT_RANGE[1]
    try:
        got = int(float(str(value).strip().rstrip("Gg")))
    except (TypeError, ValueError):
        return None
    return max(low, min(high, got))


def used_text(view):
    """「已用 X GB · N 个录像 · 硬盘剩 Y」——存完之后那行小字（`set_view` 里写 `note`）。

    ⚠ 第 115 轮以前**这一句也是那一行的说明**，于是模板 `:388` 那句「当前有 N 个录像，
    共 X，收藏占用 Y。超过上限时，录完一局从最旧的删起，跳过收藏和快速剪辑」壳里一个字
    都没有。说明改成 `limit_desc()`，这一支只留给存完以后那行回话。"""
    got = view or {}
    free = got.get("free") or ""
    tail = f" · 硬盘剩 {free}" if free else ""
    return f"已用 {got.get('used', '0 B')} · {got.get('count', 0)} 个录像{tail}"


def limit_desc(view):
    """硬盘上限那一行的说明（模板 `:388`）：「当前有 N 个录像，共 X，收藏占用 Y。
    超过上限时，录完一局从最旧的删起，跳过收藏和快速剪辑」。

    `favorite_used` 是 `panel_recordings._protected_space()`（`:919`）给的收藏占用。"""
    got = view or {}
    head = (f"当前有 {got.get('count', 0)} 个录像，共 {got.get('used', '0 B')}，"
            f"收藏占用 {got.get('favorite_used') or '0 B'}")
    return head + LIMIT_DESC_TAIL


def protected_text(view):
    """保护空间那句（模板 389 行 `protected_at_limit`）。"""
    got = view or {}
    if got.get("protected_at_limit"):
        return got.get("protected_text") or "几局还在保护里，删不掉"
    return ""


def limit_warn(view):
    """保护空间那个黄条（模板 `:389-391` 那个 `banner-warn`）：「收藏和快速剪辑共占 X，
    已达到上限 / 再录一局（约 Y）就超过上限。新录的未收藏录像也可能被自动清理。
    可调高上限，或去录像页取消收藏。」

    闸门照模板 `:389` 那个 `{% if rec.protected_at_limit %}` —— 收藏和剪辑加起来再加
    一局就满上限的时候才提醒，不是「收藏占了多少」就提醒。

    ⚠ 第 115 轮：模板这个 div 壳里一个字都没有，`protected_text()` 只在 `protected_at_limit`
    为真时给一句「几局还在保护里，删不掉」而且**没人调**（死函数）。这一支照模板写、
    `_line()` 的 `limit` 那一支挂到行下面 `error` 那一格。"""
    got = view or {}
    if not got.get("protected_at_limit"):
        return ""
    middle = LIMIT_WARN_OVER if got.get("protected_over") else \
        f"再录一局（约 {got.get('match_size') or '0 B'}）就超过上限"
    return LIMIT_WARN_HEAD + got.get("protected_used", "") + "，" + middle \
        + LIMIT_WARN_DONE + LIMIT_WARN_LINK


def keep_label(view):
    """整局保留条件那一行显示哪个（模板 198–205 行三个 option 的判断）。"""
    rules = (view or {}).get("keep_rules") or {}
    if rules.get("preset") == "wins":
        return "只保留吃鸡局"
    if rules.get("enabled"):
        return "按条件"
    return "全部保留"


def keep_kill_row(view):
    """按条件时那个「击杀 ≥ N」（模板 212 行 `selectattr('kind','equalto','kill')`）。"""
    rules = (view or {}).get("keep_rules") or {}
    for one in rules.get("events") or []:
        if one.get("kind") == "kill":
            return one
    return None


def mic_volume_value(view):
    got = (view or {}).get("current") or {}
    return int(got.get("mic_volume", 50) or 0)


def folder_text(view):
    return (view or {}).get("folder", "")


def folder_failed(view):
    """保存位置那一支出错时（模板 404 行 `folder_failed`）。"""
    note = note_of(view, "folder")
    return bool(note and note.get("error"))


def folder_options_text(view):
    """「恢复默认」那颗按钮的字（模板 `:443`）。

    ⚠ 第 115 轮以前回的是「恢复默认位置」—— 模板原文是「改回默认位置（数据文件夹里的
    recordings）」，玩家不知道回哪儿去。"""
    return FOLDER_RESET if (view or {}).get("custom_folder") else ""


def row_plan(view):
    """这一栏要画哪些行、什么类型（配置驱动那张表；`obs_only` 和几个 `*_row_shown` 决定显不显示）。"""
    plan = []
    plan.append(("enabled", "录下每一局", encoder_text(view) or "对局结束时开始录，退出自动清理。", "switch"))
    #: ⚠ 第 115 轮：模板 `:22-27` 检测不过的时候开关下面还有一颗「重新检测」
    #: （`data-busy="正在检测…"`，`:24`）。`recheck()` 第 27 轮就写好了、**一直没人调**
    if recheck(view):
        plan.append(("recheck", "重新检测", blocked_note(view) or None, "button", RECHECK_LABEL))
    plan.append(("strategy", "录制策略", strategy_note(view), "select"))
    if (view or {}).get("strategy") == "obs":
        plan.append(("read_obs", "从 OBS 读取", None, "button"))
    plan.append(("test", "试录", test_desc(view), "button"))
    plan.append(("start", "从哪里开始录", start_desc(view), "select"))
    plan.append(("game_modes", "录哪些模式", (view or {}).get("modes_desc", ""), "checks"))
    plan.append(("mode", "录制模式", None, "select"))
    #: ⚠ 第 115 轮：说明照模板 `:156`（多语种那句），类型从 `checks` 改成 `hl` ——
    #: `:160` 那个 `<details>`「高级选项」里还有每种事件前后几秒两个滑块（`:169`/`:173`）
    #: 和 `:179`「恢复默认的秒数」，壳里原来只有四个勾
    plan.append(("hl_events", "高光包括", HL_LANG_DESC, "hl"))
    if ((view or {}).get("mode") or "full") == "full":
        # ⚠ 第 84 轮：说明照 `_settings_recording.html:195` —— 网页那一行下面是一句**固定**的解释
        # （「默认每局都留；选了后两项……」），不是当前选的那个词。壳里塞的是 `keep_label(view)`，
        # 于是选着「全部保留」的时候说明和下拉框一模一样、连着两行「全部保留」
        plan.append(("keep", "整局保留条件", KEEP_DESC, "keep"))
    if obs_only(view, "source"):
        plan.append(("source", "录制画面", None, "select"))
        plan.append(("quality", "画质", estimate_text(view), "quality"))
        plan.append(("audio", "声音", None, "select"))
        if device_row_shown(view):
            plan.append(("device", "录哪个播放设备", (view or {}).get("device_hint", ""), "select"))
        # ⚠ 第 113 轮：模板 `:333-334` 那个 `<div class="rec-group">` 上面有一个小标题
        # `<h3 class="rec-subhead">麦克风</h3>`，把开关、设备、音量归成一组；三行原来叫
        # 「录麦克风 / 麦克风设备 / 麦克风音量」，有了小标题以后改短（`:337` 那个注释写着）。
        # 壳里三行的名字是「麦克风 / 设备 / 音量」—— 第一行该叫「录制」，小标题另起一行
        #: ⚠ 第 114 轮：这一格的字以前写的是 `""` —— 小标题建出来了、`evoSubHead` 那套 QSS 也贴上了，
        #: **就是没字**（模板 `:334` 那个 `<h3 class="rec-subhead" id="rec-mic-title">麦克风</h3>`）。
        #: 尺子量不出来：它 `text()` 是空、`height()` 有值、`qt_place` 看的是「挂上去没摆进去」，
        #: 摆是摆进 grid 的，只是字是空的（第 112 类「调试小字骗过尺子」那一族）。
        plan.append(("sub_mic", "麦克风", None, "subhead"))
        plan.append(("mic", "录制", None, "switch"))
        if mic_row_shown(view):
            plan.append(("mic_device", "设备", None, "select"))
            plan.append(("mic_volume", "音量", None, "volume"))
            plan.append(("mic_test", "测试麦克风", f"录 {(view or {}).get('mic_test_seconds', 5)} 秒放给自己听。", "button"))
    #: ⚠ 第 115 轮：说明照模板 `:388`（原来塞的是 `used_text()` 那句「已用 X · N 个录像」，
    #: 那是存完以后那行回话）。`:390` 那个黄条另走 `limit_warn()`、挂在行下面
    plan.append(("limit", "硬盘上限", limit_desc(view), "limit"))
    plan.append(("folder", "保存位置", folder_text(view), "folder"))
    #: ⚠ 第 130 轮：`:450-452` 那个 `#rec-move-existing` 复选框（`setting-desc` 那一档、
    #: 挂在保存按钮下面）+ `:454-462` 那个 `#rec-move-panel` 的进度那一句
    plan.append(("move_videos", MOVE_VIDEOS_LABEL,
                 move_videos_text(view) or None, "move"))
    return plan


def save_row(section, key, value):
    """**一栏里那一行存下去**（网页那边是一条 POST：`panel_recordings.py:1943-2320` 那 22 条路由）。

    ⚠ 第 112 轮以前 `RecPanel._changed()` 只干这个：`self.note.setText(f"{key} = {value}")` ——
    17 行按下去、拨上去，**一个字节都不写**（第 109 类「信号链末端落在空壳上」）。
    `tools/qt_dead.py` 还判它「按了 15 颗、什么都没发生 0 颗」：那行小字变了就算「有反应」，
    ⚠ 调试用的那行小字把空按下那把尺子骗了（第 112 轮抓图上「文件夹 = pick」那种字才看得见）。

    返回一句给人看的话（网页那边 `_done()` 的 `text`）；`None` = 不用说话。存不下的时候
    **原样返回那句原因**，不吞。"""
    import app_settings
    import highlights
    import obs_control
    import panel_recordings as PR
    import recorder

    settings = app_settings.load()
    if key == "enabled":
        on = bool(value)
        if on:
            # 网页 `:1943` 那三道闸：ffmpeg、内置 OBS（用玩家自己的 OBS 录就不用检测）、显卡编码器。
            # 原因写在开关下面那行（`note`），这里不重复
            ffmpeg = PR._ffmpeg()
            own_obs = obs_control.strategy(settings) == "obs"
            if not ffmpeg or (not own_obs and not PR._obs_dir()):
                return None
        app_settings.set_value(PR.ENABLED_KEY, on)
        return "已开启" if on else "已关闭"
    if key == "strategy":
        app_settings.set_value(obs_control.STRATEGY_KEY, str(value))
        return "保存了：从下一局开始按这个录"
    if key == "start":
        app_settings.set_value(recorder.START_KEY, str(value))
        return "保存了：从下一局开始录"
    if key == "source":
        app_settings.set_value(recorder.SOURCE_KEY, str(value))
        return "保存了：从下一局开始录"
    if key == "game_modes":
        # 网页 `:2012`：全勾上时不记（以后加了新模式也录）、一个都不勾存不上
        picked = _picked(section, "game_modes")
        chosen = [one for one in recorder.CHOOSABLE_MODES if one in picked]
        if not chosen:
            return "没保存：至少要勾一种模式"
        app_settings.set_value(recorder.MODES_KEY,
                               None if len(chosen) == len(recorder.CHOOSABLE_MODES) else chosen)
        return "已保存，从下一局开始生效"
    if key == "mode":
        # 整局录像 / 只录高光（网页 `:2085` 那条 routes 里的 mode）
        mode = str(value)
        if mode not in highlights.MODES:
            return "没保存：选项不对，刷新一下页面再试"
        app_settings.set_value(highlights.MODE_KEY, mode)
        return "保存了：从下一局开始只录高光" if mode == "highlights" else "保存了"
    if key == "hl_events":
        rules = recorder.load_rules()
        cfg = highlights.config(rules)
        top = cfg.get("max_seconds", 60)
        picked = dict((kind, dict(one)) for kind, one in cfg["events"].items())
        saved = _saved(highlights.CHOICES_KEY, settings) or {}
        for kind, one in (saved or {}).items():
            if kind in picked and isinstance(one, dict):
                for moment in ("before", "after"):
                    if one.get(moment) is not None:
                        picked[kind][moment] = one[moment]
        for kind, on in (value or {}).items():
            if kind not in picked:
                return "没保存：选项不对，刷新一下页面再试"
            picked[kind]["on"] = bool(on)
            for moment in ("before", "after"):
                got = picked[kind].get(moment)
                if got is None or not 0 <= float(got) <= top:
                    return f"没保存：前后几秒要在 0 到 {top} 之间"
        if str(_saved(highlights.MODE_KEY, settings) or "") == "highlights" \
                and not any(one.get("on") for one in picked.values()):
            return "没保存：只录高光时至少要勾一种事件"
        app_settings.set_value(highlights.CHOICES_KEY, picked)
        return "保存了：从下一局开始按这个录"
    if key == "hl_seconds":
        #: ⚠ 第 115 轮：「高级选项」那个折叠块里每种事件前后几秒（模板 `:169`/`:173`）。
        #: 网页那边和四个勾**共用一个 form**（`:148` 那个 `rec-hl-form`），壳里勾和滑块
        #: 是两个控件、各发各的信号，所以单独一支。存的地方也一样是 `CHOICES_KEY`：
        #: 先照默认铺一遍、把玩家改过的盖上去、再改这两个数、整份写回（`hl_events` 那一支
        #: 只带 `{事件: 勾没勾}`，照它写会把秒数冲掉）
        rules = recorder.load_rules()
        cfg = highlights.config(rules)
        top = cfg.get("max_seconds", 60)
        picked = dict((kind, dict(one)) for kind, one in cfg["events"].items())
        saved = _saved(highlights.CHOICES_KEY, settings) or {}
        for kind, one in (saved or {}).items():
            if kind in picked and isinstance(one, dict):
                for moment in ("before", "after"):
                    if one.get(moment) is not None:
                        picked[kind][moment] = one[moment]
        for kind, pair in (value or {}).items():
            if kind not in picked:
                return "没保存：选项不对，刷新一下页面再试"
            before, after = (list(pair) + [None, None])[:2] if pair else (None, None)
            for got in (before, after):
                if got is None or not 0 <= float(got) <= top:
                    return f"没保存：前后几秒要在 0 到 {top} 之间"
            picked[kind]["before"] = int(before)
            picked[kind]["after"] = int(after)
        app_settings.set_value(highlights.CHOICES_KEY, picked)
        return "保存了：从下一局开始按这个录"
    if key == "hl_reset":
        #: 模板 `:179`「恢复默认的秒数」：网页是同一个 form 上那颗 `name="reset"` 的按钮
        #: （路由把玩家改过的 before/after 删掉、`on` 留着）。壳里没路由，等价做法是
        #: **照 `highlights` 的默认重铺一遍、`on` 从存着的那份合上来、秒数不取存的**
        #: —— ⚠ 第 115 轮头一遍写错成「和 `hl_events` 一样先铺默认再盖存着的」，
        #: 存着的秒数又盖回来，按了等于没按
        rules = recorder.load_rules()
        cfg = highlights.config(rules)
        picked = dict((kind, dict(one)) for kind, one in cfg["events"].items())
        saved = _saved(highlights.CHOICES_KEY, settings) or {}
        for kind, one in saved.items():
            if kind in picked and isinstance(one, dict) and one.get("on") is not None:
                picked[kind]["on"] = bool(one["on"])
        app_settings.set_value(highlights.CHOICES_KEY, picked)
        #: ⚠ 别在这里报「前 3 秒、后 6 秒」：默认是**每种事件各一套**（`highlights` 里
        #: kill 是 30/10、knock 是 20/10、champion 是 25/10…），第 115 轮头一遍照着
        #: `EVENT_LEAD`/`EVENT_TAIL` 报了个数，跟存回去的对不上。模板 `:179` 那颗按钮
        #: 本身也只写「恢复默认的秒数」、不带数
        return "改回默认了"
    if key == "recheck":
        #: 模板 `:23-27` 那颗「重新检测」（`/settings/recording/recheck` → `panel_recordings.recheck`）：
        #: 显卡编码器检测不过的时候重跑一遍，结果照旧写在开关下面那行。⚠ `PR.recheck()` 不能直接调 ——
        #: 那一支最后走 `_done()`（`:1934`），头一句就是 `request.headers.get(…)`，壳里没有
        #: request context 当场 RuntimeError、那句人话跟着丢。所以照 `:1961-1974` 走一遍
        return _recheck_text()
    if key == "read_obs":
        #: 模板 `:67-72`「从 OBS 读取」（`/settings/recording/obs/read`）：读 OBS 自己存的
        #: 控制接口设置（端口、密码）存进设置，OBS 开着就试着连。⚠ 第 115 轮以前这一支
        #: **根本没有** —— 按钮建出来了、按下去 `save_row` 走到底 `return None`，一个字都不写
        import obs_control

        found = obs_control.find_settings(settings)
        if found is None:
            return "没找到 OBS 的设置：装了 OBS 吗？要 28 以上的版本（2022 年 8 月以后的）"
        app_settings.set_value(obs_control.CONF_KEY, found["conf"])
        if found["version"] is not None:
            return f"读到了，已连上 OBS {found['version']}".rstrip()
        if not found["enabled"]:
            return (f"读到了，但 OBS 的控制接口还没打开：{obs_control.ENABLE_HINT}，"
                    '点"确定"以后再点一次"从 OBS 读取"')
        if found["error"] is None:
            return "读到了。OBS 现在没开着，Apex 启动时 Evo 会帮你打开"
        return f"读到了，但连不上：{found['error']}"
    if key == "keep":
        # 这一行三颗控件混着发信号：下拉发 mode、勾发 `{事件: 勾没勾}`、
        # 「至少 N 杀」发 `{"min_kills": n}` —— 后两种都只带自己那一下，
        # 所以 mode 记在栏上（`_keep_mode`）、勾从控件上现读（`_keep_box`），
        # 发过来的是 dict 就照它覆盖（⚠ 原来整个忽略 `value`，「至少 N 杀」拉一格什么都不存）
        rules = _keep_state(section)
        if isinstance(value, dict):
            rules.update({one: two for one, two in value.items() if one in ("min_kills", "mode")})
        mode = str(rules.get("mode") or "all")
        picked = list(rules.get("events") or [])
        min_kills = rules.get("min_kills")
        lo, hi = highlights.KEEP_MIN_KILLS_RANGE
        if min_kills is None:
            min_kills = highlights.keep_rules(settings)["min_kills"]
        if not lo <= int(min_kills) <= hi:
            return f"没保存：最少击杀数要在 {lo} 到 {hi} 之间"
        if mode == "filtered" and not picked:
            return "没保存：按条件保留时至少要勾一项"
        if mode == "wins":
            saved = {"enabled": True, "events": list(highlights.KEEP_PRESET_EVENTS["wins"]),
                     "min_kills": int(min_kills), "preset": "wins"}
        else:
            saved = {"enabled": mode == "filtered", "events": picked or list(highlights.KEEP_DEFAULT_EVENTS),
                     "min_kills": int(min_kills)}
        app_settings.set_value(highlights.KEEP_RULES_KEY, saved)
        if mode == "wins":
            return f"已保存：从下一局开始只保留{highlights.describe_keep(saved)}的整局录像"
        if saved["enabled"]:
            return f"已保存：从下一局开始只保留满足「{highlights.describe_keep(saved)}」的整局录像"
        return "已保存：整局录像恢复为全部保留"
    if key == "quality":
        which, got = value if isinstance(value, tuple) else (None, value)
        rules = recorder.load_rules()
        if which in (None, "size", "fps", "quality", "codec", "kbps"):
            if which == "size" and str(got) not in rules["sizes"]:
                return "没保存：选项不对，刷新一下页面再试"
            if which == "fps" and int(got) not in rules["fps"]:
                return "没保存：选项不对，刷新一下页面再试"
            if which == "quality" and str(got) not in [*rules["bits_per_pixel"], recorder.CUSTOM]:
                return "没保存：选项不对，刷新一下页面再试"
            if which == "codec" and str(got) not in rules["encoders"]:
                return "没保存：这台电脑的显卡编不了这个"
            if which == "kbps" and got not in rules["custom_kbps"]:
                return None      # 没选自定义时也记下码率框里的数（网页 `:2063`）
            app_settings.set_value({"size": "recording_size", "fps": "recording_fps",
                                    "quality": "recording_quality", "codec": "recording_codec",
                                    "kbps": "recording_kbps"}[which],
                                   int(got) if which in ("fps", "kbps") else got)
            return "保存了：从下一局开始按这个录" if which != "kbps" else None
        return None
    if key == "audio":
        app_settings.set_value("recording_audio_source", str(value))
        return "保存了"
    if key in ("device", "audio_device"):
        # ⚠ `device_options()` 给的是 `{"value": 设备 ID, "name": 名字}`（网页 `:2079` 那个
        # `names = {o["value"]: o["name"] …}`）—— 原来写 `one["id"]`，KeyError 当场炸
        found = {str(one.get("value")): one.get("name", "")
                 for one in PR.device_options(app_settings.load())}
        app_settings.set_value(recorder.AUDIO_DEVICE_KEY,
                               {"id": str(value), "name": found.get(str(value), "")} if value else None)
        return "保存了"
    if key == "mic":
        app_settings.set_value("recording_mic", bool(value))
        return None      # 网页 `:2168`：开关自己写着已开启/已关闭，下面不另写
    if key == "mic_device":
        found = {str(one.get("value")): one.get("name", "")
                 for one in PR.mic_options(app_settings.load())}
        app_settings.set_value(recorder.MIC_DEVICE_KEY,
                               {"id": str(value), "name": found.get(str(value), "")} if value else None)
        return "保存了"
    if key == "mic_volume":
        try:
            number = int(round(float(value)))
        except (TypeError, ValueError):
            number = 50      # 滑块给的不是数：跟网页那边 `int(request.form[...])` 落回默认一个意思
        app_settings.set_value("recording_mic_volume", max(0, min(100, number)))
        return None
    if key == "limit":
        lo, hi = LIMIT_RANGE
        gb = float(value)
        if not lo <= gb <= hi:
            return f"没保存：要填 {lo} 到 {hi} 之间的数"
        app_settings.set_value("recording_limit_gb", int(gb) if gb == int(gb) else gb)
        used = sum(one.stat().st_size for one in PR._videos(PR.folder()))
        if used > gb * 2 ** 30:      # 现在不删（录完一局才删）：先说清楚
            return (f"保存了。现在的录像共 {PR.size_text(used)}，超过了上限："
                    "录完下一局时会从最旧的删起，跳过已收藏的录像和快速剪辑")
        return "保存了"
    if key == "folder":
        return _folder_write(section, value)
    #: 第 141 轮：旧录像一键迁移的两支（网页 `/settings/recording/move/check` 和 `/start`）
    if key == "move_check":
        return _move_check(bool(value))
    if key == "move_start":
        return _move_start()
    if key in ("mic_test", "test"):
        return _test_write(section, key)
    if key in ("test_stop", "test_delete", "test_open", "test_replay", "mic_replay"):
        return _test_extra(section, key, value)
    return None


def _recheck_text():
    """`panel_recordings.recheck()`（`:1961-1974`）的壳里版，只取那句给人看的话。

    `save_row()` 那两支为什么不直接调：`_done()`（`:1934`）头一句读 `request.headers`，
    壳里没有 request context（`_with_session()` 只顶掉 `session`、没顶 `request`）。"""
    import app_settings
    import obs_control
    import panel_recordings as PR
    import recorder

    ffmpeg, obs_dir = PR._ffmpeg(), PR._obs_dir()
    if not ffmpeg:
        return "找不到录像要用的组件（ffmpeg）"
    if not obs_dir and obs_control.strategy(app_settings.load()) != "obs":
        return PR.NO_OBS
    found = PR.check_encoders(obs_dir)
    if found.get("busy"):
        return found["why"]
    encoder = found.get(recorder.FALLBACK_CODEC)
    if not encoder:
        return "重新检测了一遍，依旧无法使用"
    return f"检测通过：这台电脑用 {PR.family_name(encoder)} 显卡编码，现在可以正常录制"


def _saved(key, settings):
    return (settings or {}).get(key)


def _picked(section, key):
    """那一行勾了哪几个（`ChecksBox.values()`）—— 信号里只有**这一下**那一个，
    存的时候要整份，所以从控件上现读。"""
    line = getattr(section, "rows", {}).get(key)
    box = getattr(line, "widget", None) if line is not None else None
    values = getattr(box, "values", None)
    if callable(values):
        return [kind for kind, on in values().items() if on]
    return []


def _keep_state(section):
    """保留条件那一块：下拉的 mode + 勾的那几项 + 至少 N 杀（三种控件混着发信号，
    所以现读控件：`{事件: 勾没勾}` 从那个 `ChecksBox` 上拿，mode 和杀数记在栏上）。"""
    import highlights

    box = getattr(section, "_keep_box", None)
    values = getattr(box, "values", None)
    picked = [kind for kind, on in values().items() if on] if callable(values) else []
    return {"mode": getattr(section, "_keep_mode", "all"),
            "min_kills": getattr(section, "_keep_kills", None),
            "picked": set(picked),
            "events": [one for one in highlights.KEEP_EVENTS if one in picked]}


def _folder_write(section, value):
    """保存位置那一行：`open` = 打开文件夹（网页是 POST `/settings/recording/folder` 那个 form）、
    `pick` = 浏览…（**非模态**：模态的话审图那几把尺子按到它就卡住）、`reset` = 回到数据文件夹里的 recordings。"""
    import app_settings
    import panel_recordings as PR

    if value == "open":
        path = PR.folder()
        try:
            import os
            os.startfile(str(path))     # noqa: S606
            return None
        except Exception as exc:  # noqa: BLE001
            return f"打不开：{exc}"
    if value == "reset":
        app_settings.set_value("recording_dir", None)
        return "改回默认位置了"
    from PySide6.QtWidgets import QFileDialog  # noqa: PLC0415

    dlg = QFileDialog(section)
    dlg.setWindowTitle("选择录像保存位置")
    dlg.setFileMode(QFileDialog.FileMode.Directory)
    dlg.setOption(QFileDialog.Option.DontUseNativeDialog, False)
    #: 模板 `:428` 那个 `<label class="label" for="rec-folder-input">存到哪个文件夹</label>`
    try:
        dlg.setLabelText(QFileDialog.LabelType.String, FOLDER_LABEL)
    except (TypeError, AttributeError):
        pass
    dlg.setDirectory(str(PR.folder().parent if PR.folder().exists() else PR.folder()))
    dlg.fileSelected.connect(lambda chosen, _dlg=dlg: _folder_chosen(_dlg, chosen))
    dlg.show()
    return None


def _folder_chosen(dlg, chosen):
    raw = str(chosen or "").strip().strip('"')
    if not raw:
        return None
    problem = __import__("panel_recordings").folder_problem(raw)
    if problem:
        return problem
    default = str(__import__("panel_recordings").DATA_DIR.joinpath("recordings")).lower()
    same = raw.lower() == default
    #: ⚠ 第 141 轮：网页那边复选框拦在**表单提交前**——预检时 `recording_dir` 还是旧的、
    #: input 里是新的，`check(target=新, current=旧)` 两个都在手上。壳里浏览…选完当场就
    #: 把 `recording_dir` 切了，旧路径没处找 → 切之前记进 `recording_move_from`，
    #: 「同时搬迁」那一支拿它当来源；回到默认位置就清掉
    old = str(__import__("panel_recordings").folder())
    __import__("app_settings").set_value("recording_dir", None if same else raw)
    __import__("app_settings").set_value("recording_move_from", None if same or str(old).lower() == default
                                         else old)
    return "保存了"


def _move_source():
    """(目标, 来源)：目标 = 当前保存位置，来源 = 换位置时记下的旧文件夹。"""
    import app_settings

    import panel_recordings as PR
    return str(PR.folder()), str(app_settings.load().get("recording_move_from") or "")


def _move_busy():
    """`panel_recordings.py:2956` 那个忙碌闸（试录/对局/已有迁移），壳里照用。"""
    import panel_recordings as PR

    got = getattr(PR, "_recording_busy_reason", None)
    if got is None:
        return None
    try:
        return got()
    except Exception:  # noqa: BLE001  没 ffmpeg 的机器上 recording_test 那条链可能没建
        return None


#: ⚠ 第 148 轮：上一次预检过没过（`_move_check` 写、`RecPanel` 的 move_check 分支读——
#: 网页那边 runCheck 通过才露「开始迁移」那颗）
_MOVE_CHECK_OK = {"ok": False}


def _move_check(on):
    """预检（`_settings_recording.html:955-990` `runCheck`）：回一句给人看的话。

    没勾/取消时回空串（网页那边是把面板藏回去，壳里 `RecPanel._changed` 收）。

    ⚠ 第 148 轮（PR #297 评审）：顺手记一笔过没过（`_MOVE_CHECK_OK`）——网页那边
    runCheck 通过才 `actions.hidden = false`，开始按钮预检通过后才露；壳里原来
    只认 copying/verifying/failed 三个 phase，预检完还是藏着。"""
    import panel_recordings as PR
    import recording_move

    target, source = _move_source()
    if not on:
        _MOVE_CHECK_OK["ok"] = False
        return ""
    blocked = _move_busy()
    try:
        #: 没来源（没换过位置）就递空串——`check` 那句「请先选一个文件夹」正是给这种情况的
        info = recording_move.check(target if source and not blocked else "", current=source,
                                    exe_dir=PR.EXE_DIR)
    except Exception:  # noqa: BLE001  `:986` 那个 catch：预检失败：Evo 没有回答
        _MOVE_CHECK_OK["ok"] = False
        return MOVE_CHECK_ERROR
    why = blocked or info.get("problem")
    if why:
        _MOVE_CHECK_OK["ok"] = False
        return MOVE_CHECK_FAIL.format(why=why)
    _MOVE_CHECK_OK["ok"] = True
    free = info.get("free_bytes")
    return MOVE_CHECK_SUMMARY.format(
        videos=info.get("video_count") or 0, files=info.get("file_count") or 0,
        total=PR.size_text(info.get("total_bytes") or 0), target=info.get("target") or "",
        free=("（目标盘剩余 " + PR.size_text(free) + "）") if free is not None else "")


def _move_start():
    """启动后台迁移（`/settings/recording/move/start`）：`MoveError` 就是那两句拒绝。"""
    import panel_recordings as PR
    import recording_move

    target, source = _move_source()
    try:
        recording_move.start(target, current=source, exe_dir=PR.EXE_DIR,
                             default_dir=PR.DATA_DIR / "recordings")
    except Exception as exc:  # noqa: BLE001  MoveError 也在这（`正在迁移录像，请稍等`）
        return f"没开始：{exc}"
    return MOVE_STARTED


def _test_write(section, key):
    """试录 / 测试麦克风：设置页那一支第 83 轮就写好了（`qt_settings._press_test` /
    `_press_mic_test`），这一栏那一行按下去走它 —— `RecSection` → `RecPanel` → 栈 → `SettingsPage`。"""
    names = ("_press_test_mic", "_press_mic_test") if key == "mic_test" \
        else ("_press_test", "_press_record_test")
    owner = section
    for _ in range(6):
        for name in names:
            handler = getattr(owner, name, None)
            if handler is not None:
                got = handler()
                if isinstance(got, str) or got is None:
                    return got
                # ⚠ 那一支成功的时候回的是 `RecordingTest` 那个对象（给调用方拿去 `status()` 的），
                # 直接塞进那行小字就是 `<panel_recordings.RecordingTest object at 0x…>`
                status = getattr(got, "status", None)
                if callable(status):
                    got = status()
                if isinstance(got, dict):     # `{"state": "starting", …}` → 一句人话
                    state = str(got.get("state") or "")
                    got = {"starting": "开始试录…", "recording": "正在录，按一下就停",
                           "saving": "正在处理试录视频…"}.get(state, state or "试录")
                return str(got)
        parent = owner.parentWidget()
        if parent is None or parent is owner:
            break
        owner = parent
    return "这一层壳里没有试录那一支。"


def _test_extra(section, key, value):
    """试录那一组另外五颗 + 麦克风那颗「再听一遍」（第 115 轮）。

    模板 `:87-95` 那一组一共六颗按钮，按状态轮流露：`:87` 开始试录（`rec-test-start`）、
    `:88` 停止试录、`:89` 取消、`:90` 「正在处理…」（`saving` 的时候占着位置）、
    `:91` 打开所在目录、`:92` 删除试录，`:95` 还有 `<video aria-label="试录回放">` 那个
    回放框。壳里原来**只有一颗**「试录」—— 录起来以后停不掉、录完开不了文件夹、删不掉。

    `value` 是 `True`/`False`（停止试录 / 取消：网页那边是 `stop(keep)`，`keep=False`
    就是 starting 阶段直接作废）。"""
    import os

    import panel_recordings as PR

    test = PR.recording_test
    if key == "test_stop":
        #: `:838` `stop("1", "正在处理…", "正在结束试录…")` —— 忙的是按钮、那句是 `:84`
        section._test_status("saving", {"state": "saving"})
        return TEST_STATUS_STOPPING if test.stop(bool(value)) else "没在录"
    if key == "test_cancel":
        #: `:839` `stop("0", "正在取消…", "正在取消试录…")`
        section._test_status("saving", {"state": "saving"})
        return TEST_STATUS_CANCELLING if test.stop(bool(value)) else "没在录"
    if key == "test_delete":
        #: `:871` 删成功那句 / `:875` 删失败那句。`RecordingTest.delete()` 回 `None` 就是成了
        #: （`:1877` 那条链：`delete()` 返回问题描述，没问题回 None）
        text = test.delete()
        section._test_status("idle", None)
        return TEST_DELETED if text is None else (text or TEST_DELETE_FAIL)
    if key == "test_open":
        check = getattr(test, "check", None)
        path = getattr(check, "path", None) if check is not None else None
        folder = getattr(check, "folder", None) if check is not None else None
        target = Path(path).parent if path else folder
        if target is None or not Path(target).exists():
            return "还没有录好的试录"
        try:
            os.startfile(str(target))     # noqa: S606
            return None
        except Exception as exc:  # noqa: BLE001
            #: `:846` `say(r.error || "无法打开试录所在目录", true)` / `:850` 同一个说法
            return f"{TEST_OPEN_FAIL}：{exc}"
    #: `:95` 试录回放 / `:377` 再听一遍 —— 网页那边是 `<video>` 自己播，壳里走设置页
    #: 那个 `_play_file()`（`qt_settings.py:2920`，QtMultimedia 的 `QMediaPlayer`）
    page = section
    for _ in range(6):
        play = getattr(page, "_play_file", None)
        if play is not None:
            if key == "mic_replay":
                path = getattr(PR.mic_test, "path", None)
                if path is None:
                    return "还没有录好的试音"
            else:
                check = getattr(test, "check", None)
                path = getattr(check, "path", None) if check is not None else None
                if path is None:
                    return "还没有录好的试录"
            play(path)
            return None
        parent = page.parentWidget()
        if parent is None or parent is page:
            break
        page = parent
    return "这一层壳里没有播放器。"


__all__ = ["STRATEGY_NAMES", "START_NAMES", "SOURCE_NAMES", "MODE_NAMES", "SIZE_NAMES", "CODEC_NAMES",
           "AUDIO_SOURCE_NAMES", "HIGHLIGHT_NAMES", "KEEP_MODES", "LIMIT_RANGE", "MIC_VOLUME", "EVENT_LEAD",
           "EVENT_TAIL", "TITLE", "BETA_TAG", "collect", "note_of", "note_text", "shown", "blocked_note",
           "encoder_text", "recheck", "strategy_note", "strategy_status", "test_desc", "obs_only",
           "strategy_options", "start_options", "start_desc", "limit_desc", "limit_warn",
           "mode_options", "event_rows", "event_names", "source_options", "source_label", "audio_options",
           "size_options", "fps_options", "quality_options", "codec_options", "codec_names", "codec_why",
           "device_options", "mic_options", "selected_device", "selected_mic", "device_row_shown",
           "mic_row_shown", "quality_row_shown", "estimate_text", "estimate_for", "estimate_for_kbps",
           "size_text", "limit_text", "limit_clamp", "used_text", "protected_text", "keep_label",
           "keep_kill_row", "mic_volume_value", "folder_text", "folder_failed", "folder_options_text",
           "row_plan", "STRATEGY_EVO_DESC", "STRATEGY_OBS_DESC", "OBS_READ_LABEL", "RECHECK_LABEL",
           "RECHECK_BUSY", "ENCODER_PENDING", "DEVICE_PENDING", "MIC_PENDING",
           "MOVE_VIDEOS_LABEL", "MOVE_VIDEOS_RUN", "MOVE_VIDEOS_FAILED",
           "DEVICES_REFRESH", "MOVE_START",
           "MOVE_CHECK_SUMMARY", "MOVE_CHECK_FAIL", "MOVE_CHECK_ERROR", "MOVE_STARTED",
           "encoder_pending", "device_pending", "mic_pending", "move_videos_text", "move_videos_shown",
           "TEST_DESC", "TEST_DESC_APEX", "TEST_START", "TEST_START_AGAIN",
           "TEST_STOP", "TEST_CANCEL", "TEST_CANCEL_ON", "TEST_BUSY",
           "TEST_OPEN", "TEST_DELETE", "TEST_REPLAY", "TEST_STATUS_STARTING", "TEST_STATUS_RECORDING",
           "TEST_STATUS_RECORDING_TAIL", "TEST_STATUS_SAVING", "TEST_STATUS_ERROR",
           "TEST_STATUS_DISCARDED", "TEST_STATUS_DONE", "TEST_STATUS_READ_FAIL",
           "TEST_STATUS_STOPPING", "TEST_STATUS_CANCELLING", "TEST_DELETED", "TEST_DELETE_FAIL",
           "TEST_OPEN_FAIL", "test_status_text", "HL_LANG_DESC", "HL_MORE_TITLE", "HL_BEFORE_LABEL",
           "HL_AFTER_LABEL", "HL_MORE_RESET", "KEEP_DESC", "KEEP_GROUP_LABEL", "KEEP_HINT",
           "KEEP_MIN_KILLS_LABEL", "SPECS_HINT", "KBPS_LABEL", "CODEC_AV1_NOTE", "CODEC_HEVC_NOTE",
           "MIC_REPLAY", "LIMIT_DESC_TAIL", "LIMIT_WARN_HEAD", "LIMIT_WARN_OVER", "LIMIT_WARN_DONE",
           "LIMIT_WARN_LINK", "FOLDER_HINT", "FOLDER_DESC", "SIDECAR_WARNING", "FOLDER_LABEL", "FOLDER_RESET"]

# ---------- Qt 那一半 ----------
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

import qt_clips
import qt_settings as S
from qt_settings import SettingRow, SettingsSection  # 设置页那一套复用


class ChecksBox(QWidget):
    """那一排勾（高光包括、录哪些模式、保留条件）。

    `toggled` 和 `RecSection.changed` 两边都声明成 `(str, object)`：一边 `dict` 一边 `object` 的话
    PySide 认为签名不兼容，`connect` 直接 RuntimeError（第 27 轮踩过）。"""

    toggled = Signal(str, object)

    def __init__(self, parent=None, key="", rows=None, name="", desc=""):
        QWidget.__init__(self, parent)
        self.key = key
        #: ⚠ 第 219 轮：`_settings_recording.html:117/:145/:203/:336` 那四个
        #: `role="group"`——网页 aria-labelledby 指的小标题就是组名；壳里
        #: 三处 ChecksBox 和 keep 那组各挂一份（keep 那组外面已有 box 名字）
        if name:
            self.setAccessibleName(name)
        #: ⚠ 第 227 轮：`:117/:145/:197` 那三组的 `aria-describedby`
        #: （rec-modes-desc / rec-hl-lang / rec-keep-desc）——组描述
        if desc:
            self.setAccessibleDescription(desc)
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        self.boxes = {}
        for kind, name, on in rows or []:
            one = QCheckBox(name)
            one.setChecked(bool(on))
            one.setObjectName("evoRecCheck")
            one.toggled.connect(lambda checked, name=kind: self._flip(name, checked))
            box.addWidget(one)
            self.boxes[kind] = one
        box.addStretch(1)
        self._busy = False

    def _flip(self, kind, on):
        if self._busy:
            return
        self.toggled.emit(self.key, {kind: bool(on)})

    def set_rows(self, rows):
        self._busy = True
        for kind, _name, on in rows:
            box = self.boxes.get(kind)
            if box is not None:
                box.setChecked(bool(on))
        self._busy = False
        return self

    def values(self):
        return {kind: box.isChecked() for kind, box in self.boxes.items()}

    def checked(self):
        return [kind for kind, box in self.boxes.items() if box.isChecked()]


class RecSection(SettingsSection):
    """录像那一栏：`row_plan()` 那些行照类型画（复用设置页的 `SettingRow`，多的类型在这里补）。

    ⚠ 第 386 轮复查：`_settings_recording.html:39-463` 9 处 aria-hidden="true"——
    switch-track/knob（:39/:346 两颗开关轨道旋钮，同 SwitchBox :376 已收那支）+
    rec-hl-chevron 折叠箭头 + rec-hl-mark 事件图标 + rec-meter 电平表（:376/:463 麦克风
    电平/搬家电平）+ rec-unit 单位字「GB」。壳里那批全是手绘 paintEvent/QLabel 文字/
    装饰 QFrame——读屏只念 accessibleName（meter 报电平、unit 报单位），装饰件天然不念
    （aria-hidden 等价，这条是复查）。
    """

    changed = Signal(str, object)   # (键, 值)

    def __init__(self, parent=None):
        SettingsSection.__init__(self, "video", parent)
        self.title.setText(f"{TITLE} {BETA_TAG}")
        #: ⚠ 第 327 轮：`_settings_recording.html:13` h-video `aria-labelledby`
        #: ——网页读屏念 settings-card section 时带那个标题「录像」。壳里 title 是 QLabel
        #: （setVisible(False) 但读屏仍报），补 accessibleDescription（labelledby 等价，245 已收，这条是复查）
        self.title.setAccessibleDescription("录像标题")
        #: 模板 `:84` 那个 `role="status"` 落在哪儿由 `RecPanel` 说了算（它在栏头右边那一格），
        #: 单独 new 一个 `RecSection` 测的时候是 None，`_test_status()` 就当没这回事
        self.status_label = None
        # ⚠ 第 84 轮：`RecPanel` 顶上自己有一个「录像 实验」（`qt_rec_settings.py:639`，
        # 右边还挂着 status），栏里这个 `SettingsSection` 又带一个 —— 截图上「录像 实验」
        # **上下两行**，中间还压着第一行的说明。标题归面板，栏里这个藏掉
        self.title.setVisible(False)

    def fill_plan(self, view):
        """照 `row_plan(view)` 画。"""
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.rows = {}
        current = (view or {}).get("current") or {}
        for index, row in enumerate(row_plan(view)):
            line = self._line(row, view, current, index)
            self.grid.addWidget(line, index, 0)
            self.rows[row[0]] = line
        #: ⚠ 第 130 轮：`:319` `:364` 那两颗 `data-refresh-devices` 和 `:465` 那颗
        #: `#rec-move-start-btn` —— 网页那边是**行内**的按钮（`select` 旁边 / 进度下面），
        #: 壳里 `SettingRow` 那一套只画 `label` + `desc` + 一个控件，塞不进行里 → 挂在 plan
        #: 最后一行下面（`:450-452` 那颗复选框正下面，跟网页的位置一样）。
        #: ⚠ 不进 `row_plan()`：进了就得改四处写死行数的那几条检查，而且它们不是「一行」
        #: ⚠ 不进 `self.rows`：那个字典是「plan 里那一行」的，这两颗是行外的按钮 ——
        #: 塞进去 `widget_checks` 那几条查行数的检查全 +2
        if "devices_refresh" not in self.rows:
            self.devices_refresh = QPushButton(DEVICES_REFRESH)
            self.devices_refresh.setObjectName("evoGhost")
            self.grid.addWidget(self.devices_refresh, len(row_plan(view)), 0)
        if "move_start" not in self.rows:
            self.move_start = QPushButton(MOVE_START)
            self.move_start.setObjectName("evoRecMoveStart")
            #: `:455` 那个 `hidden`：`phase` 是 `copying` / `verifying` / `failed` 的时候才显
            self.move_start.setVisible(move_videos_shown(view))
            #: 第 141 轮：`:456` 那颗 `#rec-move-start-btn`——以前建出来**没接线**
            #: （网页那边 startBtn 是 runCheck 通过后才露、按下去 POST /move/start）
            self.move_start.clicked.connect(lambda: self.changed.emit("move_start", None))
            self.grid.addWidget(self.move_start, len(row_plan(view)) + 1, 0)
        return self

    def _line(self, row, view, current, index):
        key, label, desc, kind = row[:4]
        #: 第 5 格当按钮的字（`SettingRow.set_row()` `:941` 那一支：`len(row) > 4` 时
        #: 按钮不拿行名当字）。以前这里 `key, label, desc, kind = row` 四格解包，
        #: 带第 5 格的行直接 ValueError
        text = str(row[4]).strip() if len(row) > 4 and str(row[4]).strip() else ""
        if kind == "subhead":
            # ⚠ 第 113 轮：模板那个 `<h3 class="rec-subhead">`（`_settings_recording.html:334`）：
            # 一排小字 + 一条下划线，把下面几行归成一组。没有名字那一栏、没有控件
            head = QLabel(label or "")
            head.setObjectName("evoSubHead")
            #: ⚠ 第 219 轮：`_settings_recording.html:336` 那个 `role="group"`
            #: （`#rec-mic` 整组 aria-labelledby 指这个 h3）——subhead 就是组名
            if key == "sub_mic":
                head.setAccessibleName("麦克风 组")
            return head
        line = SettingRow(self)
        #: ⚠ 第 316 轮：`_settings_recording.html:26/:62/:70/:87` 那批按钮/下拉
        #: `aria-describedby="rec-blocked/rec-obs-desc/rec-obs-status/rec-test-desc"`
        #: ——网页读屏念控件时带那句说明。壳里 desc 由 SettingRow.set_row 挂
        #: accessibleDescription（describedby 等价，225-228 已收，这条是复查）
        line.set_row((key, label, desc, kind if kind in ("switch", "select", "volume", "button") else "text")
                     if not text else (key, label, desc, kind if kind in ("switch", "select", "volume", "button") else "text", text))
        if kind == "select":
            combo = line.widget
            options = {"strategy": strategy_options(view), "start": start_options(view),
                       "mode": mode_options(view), "source": [(a, b) for a, b, _c in source_options(view)],
                       "audio": audio_options(view),
                       "device": [(a, b) for a, b, _c in device_options(view)],
                       "mic_device": [(a, b) for a, b, _c in mic_options(view)]}.get(key) or []
            combo.blockSignals(True)
            combo.clear()
            for value, name in options:
                combo.addItem(str(name), value)
            combo.blockSignals(False)
            combo.currentIndexChanged.connect(lambda _i, name=key, combo=combo: self.changed.emit(name, combo.currentData()))
            line.widget = combo
            line.kind = "select"
            #: ⚠ 第 115 轮：选 OBS 的时候下面那句状态（模板 `:57` `rec-obs-status`）。
            #: 说明那一格给的是 `:56` 那句固定说明，状态没地方放 —— `SettingRow` 第三个
            #: label（`qt_settings.py:770` 那个 `error`）一直空着，正好用它
            if key == "strategy":
                line.set_error(strategy_status(view))
        elif kind == "checks":
            rows = event_rows(view, key) if key != "game_modes" else [
                (one.get("value"), one.get("name"), bool(one.get("on"))) for one in (view or {}).get("game_modes") or []]
            box = ChecksBox(self, key, rows, name=label, desc=desc)
            box.toggled.connect(self.changed)
            self._put(line, box)
        elif kind == "hl":
            #: ⚠ 第 115 轮：模板 `:148-181` —— 四个勾 + `:160` 那个 `<details>`「高级选项」
            block = self._put(line, self._hl_block(view, line))
            #: `line.widget` 仍然指那个 `ChecksBox`：`_picked()` 和测试都按它取勾没勾
            line.widget = getattr(block, "_checks", None) or block
        elif kind == "quality":
            self._put(line, self._quality_block(view, current, line))
        elif kind == "keep":
            self._put(line, self._keep_block(view, line))
        elif kind == "limit":
            spin = QSpinBox(self)
            low, high = LIMIT_RANGE
            spin.setRange(low, high)
            spin.setValue(limit_clamp((view or {}).get("limit", 30)) or 30)
            spin.setSuffix(" GB")
            spin.valueChanged.connect(lambda v, key=key: self.changed.emit(key, v))
            #: ⚠ 第 228 轮：`_settings_recording.html:403` 那个 spin 的
            #: `aria-describedby="rec-limit-desc rec-limit-status…"`——行里的 desc
            #: （limit_desc 那句「超过上限时，录完一局从最旧的删起…」）挂
            #: accessibleDescription，聚焦 spin 时念得出那条规则
            spin.setAccessibleDescription(desc or limit_desc(view) or "")
            self._put(line, spin)
            #: ⚠ 第 115 轮：模板 `:389-391` 那个黄条挂在**说明下面**（左那一列，不是 spin 旁边）：
            #: `setting-name` + `setting-desc` + `banner-warn` 三行。`SettingRow` 第三个 label
            #: （`qt_settings.py:770` 那个 `error`）一直空着，正好用它
            line.set_error(limit_warn(view))
        elif kind == "folder":
            self._put(line, self._folder_block(view, line))
            #: ⚠ 第 144 轮：`:429` 那句常显说明 + `:430` 那个 `#rec-sidecar-warning` 黄条。
            #: 网页那边两句都在 `<details>` 里面（`:427` summary「更改保存位置…」下面），
            #: 壳里没有 `<details>` 那一层 —— 说明那一句挂 `set_error()`（行名下面第三格，
            #: 跟硬盘上限 `:390` 那个黄条同路）；黄条跟着**说明下面**那一格（`_folder_block`
            #: 里面写）。两句常显，不看 phase —— 网页那边也是常显（`:426` 那个 `folder_open`
            #: 只决定 `<details>` 开不开，`:429`/`:430` 两个 `<p>` 永远在里面）
            line.set_error(FOLDER_DESC)
        elif kind == "move":
            #: 第 141 轮：`:450-452` `#rec-move-existing` 那颗复选框——行名就是
            #: `MOVE_VIDEOS_LABEL` 那句话，右边只放一颗勾；勾上 = 网页那边勾了再按提交
            #: 的拦截（直接发 `move_check` 预检）。预检那句写进说明那一格
            box = QCheckBox()
            box.setObjectName("evoRecCheck")
            box.setAccessibleName(MOVE_VIDEOS_LABEL)
            #: ⚠ 第 148 轮（PR #297 评审）：原来发的是**行键** `move_videos`，处理器
            #: 只认 `move_check`——勾上预检 0 次、开始按钮一直藏着。网页那边勾上就
            #: 发 `move/check` 预检（`_settings_recording.html` `#rec-move-existing`）
            box.toggled.connect(lambda on: self.changed.emit("move_check", bool(on)))
            self._put(line, box)
            line.widget = box
            self._move_box = box
        if key in ("test", "mic_volume"):
            self._extra_buttons(view, line, key)
        line.toggled.connect(lambda one, on, name=key: self.changed.emit(name, on))
        # ⚠ 第 112 轮：`select` 那一支**不接 `line.pressed`** —— `SettingRow` 自己在
        # `set_row()` 里把下拉的 `currentIndexChanged` 接到了 `pressed`，发的是
        # `f"{key}=值"` 那种文本；上面那条 `currentIndexChanged` 又发一遍干净的 `currentData()`。
        # 一颗控件发两遍：`save_row()` 先拿 `"strategy=obs"` 存一遍（垃圾），
        # 再拿 `"obs"` 存一遍 —— 净结果对，但 `settings.json` 里躺着的就是那个垃圾形状
        # （夹具 `evo_fixture.py` 那份 settings.json 被这么灌进去过 5 个键）。
        # 按钮/滑块那些行没有这一层，照旧
        if kind != "select":
            line.pressed.connect(lambda text_, name=key: self.changed.emit(name, text_))
        #: ⚠ 第 115 轮：`recheck` / `read_obs` 那颗按钮按下去以后换字（模板 `:24` / `:68`
        #: 那两个 form 的 `data-busy`）。网页是 `_busy()` 把按钮 disable 掉再换字，
        #: 壳里存下来换、`save_row` 回来再换回去
        if key in ("recheck", "read_obs"):
            line.pressed.disconnect()
            busy = RECHECK_BUSY if key == "recheck" else OBS_READ_BUSY
            line.pressed.connect(lambda _t, name=key, btn=line.widget, busy=busy: self._busy_press(name, btn, busy))
        return line

    def _busy_press(self, name, button, busy):
        """那颗按钮按下去到存完之间的 `data-busy` 那一瞬（`_settings_recording.html:24` `:68`
        那两个 form 的 `data-busy`）。

        ⚠ 第 124 轮：走 `qt_clips.press_busy()` —— 原来这里自己写一份「换字 + 禁掉 + 换回去」，
        `qt_rec_edit` 和 `qt_update` 各写一份，**三份实现三样**（只有这一份禁了按钮、
        只有 `qt_rec_edit` 换回来，`aria-busy` 三份都没设）。"""
        return qt_clips.press_busy(button, busy, lambda: self.changed.emit(name, None))

    def _extra_buttons(self, view, line, key):
        """试录那一行另外五颗（模板 `:88-95`）/ 麦克风音量那行的「再听一遍」（`:377`）。

        壳里原来一颗「试录」按到底：录起来停不掉、录完打不开文件夹、删不掉。
        哪几颗露着照 `panel_recordings.recording_test.status()` 定（网页那边是每 250 ms
        读一次状态、按 `hidden` 切，壳里在画的时候读一次 + `changed` 回来再刷一次）。"""
        import panel_recordings as PR

        buttons = {}
        if key == "mic_volume":
            button = QPushButton(MIC_REPLAY)
            button.setObjectName("evoGhost")
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip("把刚才录的那几秒放一遍")
            button.clicked.connect(lambda _c=False: self.changed.emit("mic_replay", None))
            line._slot.addWidget(button)
            buttons["mic_replay"] = button
            return buttons

        start = line.widget
        specs = (("test_stop", TEST_STOP, True), ("test_cancel", TEST_CANCEL, False),
                 ("test_open", TEST_OPEN, None), ("test_delete", TEST_DELETE, None),
                 ("test_replay", TEST_REPLAY, None))
        for name, text, keep in specs:
            button = QPushButton(text)
            button.setObjectName("evoGhost")
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            if name == "test_replay":
                #: 模板 `:95` 那个 `<video controls aria-label="试录回放">`：壳里没有视频框，
                #: 用一颗按钮走设置页那个 `_play_file()`，`accessibleName` 照模板写
                button.setAccessibleName(TEST_REPLAY)
            button.clicked.connect(lambda _c=False, one=name, keep=keep: self.changed.emit(one, keep))
            line._slot.addWidget(button)
            buttons[name] = button
        busy = QLabel(TEST_BUSY)
        busy.setObjectName("evoLoNote")
        busy.setVisible(False)
        line._slot.addWidget(busy)
        buttons["_busy"] = busy
        buttons["_start"] = start
        self._test_btns = buttons
        self._test_state(buttons, PR.recording_test.status())
        return buttons

    def _test_state(self, buttons, status):
        """按试录状态摆那几颗（模板 `:86-95` 那串 `{% if %}`）+ 换两颗的字 + 写 `:84` 那句状态。

        ⚠ 第 118 轮以前只做「哪几颗露着」：`:758` 录完以后按钮该换成「重新试录」、
        `:765` starting 那一格该换成「取消试录」、`:84` 那个 `role="status"` 整栏唯一
        的活状态一句都没有。"""
        state = str((status or {}).get("state") or "idle")
        active = state in ("starting", "recording", "saving")
        done = state == "done"
        path = None
        try:
            import panel_recordings as PR
            check = getattr(PR.recording_test, "check", None)
            path = getattr(check, "path", None) if check is not None else None
        except Exception:  # noqa: BLE001
            path = None
        for name, on in (("test_stop", state in ("starting", "recording")),
                         ("test_cancel", state == "starting"),
                         ("test_open", done and bool(path)),
                         ("test_delete", done),
                         ("test_replay", done and bool(path))):
            widget = buttons.get(name)
            if widget is not None:
                widget.setVisible(on)
        cancel = buttons.get("test_cancel")
        if cancel is not None:
            #: `:765` `discard.textContent = isStarting ? "取消试录" : "取消"`
            cancel.setText(TEST_CANCEL_ON if state == "starting" else TEST_CANCEL)
        start = buttons.get("_start")
        if start is not None:
            start.setVisible(not active)
            #: `:758` `button.textContent = isDone ? "重新试录" : "开始试录"`
            start.setText(TEST_START_AGAIN if done else TEST_START)
        busy = buttons.get("_busy")
        if busy is not None:
            busy.setVisible(state == "saving")
        self._test_status(state, status)
        return state

    def _test_status(self, state, status):
        """`:84` 那句写进栏头右边那一格（`RecPanel.status`，没挂就当没这回事）。"""
        label = getattr(self, "status_label", None)
        if label is None:
            return ""
        text = "" if state == "idle" else test_status_text(status)
        label.setText(text)
        #: ⚠ 第 255 轮：`_settings_recording.html:84` `role="status" aria-live="polite"`
        #: ——网页读屏自动播报「试录状态」变化。壳里 QLabel 变文字要
        #: setAccessibleDescription 才播报（status 是 accessibleName）——同步
        label.setAccessibleDescription(text)
        label.setVisible(bool(text))
        return text

    def _put(self, line, widget):
        """把自绘的那个塞进 SettingRow 右边那一格。"""
        while line._slot.count():
            item = line._slot.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        line._slot.addWidget(widget)
        line.widget = widget
        return widget

    def _quality_block(self, view, current, line):
        """画质那一块：网页是**五个 setting**（`_settings_recording.html:245-290`）——
        分辨率、帧数、画质、码率（只在画质选"自定义"时显示）、编码格式，每个左边一个名字右边一个下拉。

        ⚠ 第 84 轮以前是一个五列的 grid 挤在一行里：`_slot` 那格没那么宽，grid 把每列压到
        60 像素 —— 截图上「原画面」被切掉一个字、「120 帧」只剩「120」，
        「自定义码率」那个下拉因为 `kbps_choices` 没给而**一格都没有**。"""
        box = QWidget()
        grid = QGridLayout(box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        grid.setColumnStretch(1, 1)
        self._quality_boxes = {}

        def add(key, label, combo):
            row = grid.rowCount()
            name = QLabel(label)
            name.setObjectName("evoLoNote")
            grid.addWidget(name, row, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(combo, row, 1)
            self._quality_boxes[key] = (name, combo)
            return combo

        def make(options, key, width=150):
            combo = QComboBox()
            for value, name in options:
                combo.addItem(str(name), value)
            combo.setMaximumWidth(width)
            combo.currentIndexChanged.connect(
                lambda _i, name=key, combo=combo: self.changed.emit("quality", (name, combo.currentData())))
            return combo

        current = current or {}
        #: ⚠ 第 115 轮：模板 `:254` 那句「Evo建议您在当且仅当您的电脑配置足够高的时候再
        #: 选择更高的录制规格。」摆在三个下拉上面（`:256`/`:265`/`:274` 那三个
        #: `aria-describedby` 都连着它）。壳里原来没有，`:254` 那句整句丢着
        specs = QLabel(SPECS_HINT)
        specs.setObjectName("evoLoNote")
        specs.setWordWrap(True)
        specs.setAccessibleName(SPECS_HINT)
        grid.addWidget(specs, 0, 0, 1, 2)
        size_combo = add("size", "分辨率", make(size_options(view), "size"))
        fps_combo = add("fps", "帧数", make([(int(one), f"{one} 帧") for one in (view or {}).get("fps") or []], "fps"))
        quality = make(quality_options(view), "quality")
        quality_combo = add("quality", "画质", quality)
        #: ⚠ 第 225 轮：`_settings_recording.html:256/:262/:268` 三颗 select 的
        #: `aria-describedby="rec-specs-hint"`——壳等价是 accessibleDescription：
        #: 读屏聚焦下拉时念得出那句规格提示（hint 在块顶上，离得远）
        for one in (size_combo, fps_combo, quality_combo):
            one.setAccessibleDescription(SPECS_HINT)
        kbps = QComboBox()
        for one in (view or {}).get("kbps_choices") or []:
            kbps.addItem(str(one), one)
        kbps.setMaximumWidth(110)
        kbps.currentIndexChanged.connect(lambda _i: self.changed.emit("quality", ("kbps", kbps.currentData())))
        add("kbps", KBPS_LABEL, kbps)
        codec = QComboBox()
        for value, name, ready, _why in codec_options(view):
            codec.addItem(name, value)
            codec.model().item(codec.count() - 1).setEnabled(ready)
        codec.setMaximumWidth(150)
        codec.currentIndexChanged.connect(lambda _i: self.changed.emit("quality", ("codec", codec.currentData())))
        add("codec", "编码格式", codec)
        # 网页那个 `rec-kbps-row` 只在画质选"自定义"时显示（脚本切换），没选时也一起提交
        quality.currentIndexChanged.connect(lambda _i: self._quality_show(kbps, quality.currentData()))
        self._quality_show(kbps, quality.currentData(), current.get("quality"))
        why = QLabel(codec_why(view, current.get("codec")))
        why.setObjectName("evoLoNote")
        why.setWordWrap(True)
        why.setVisible(bool(codec_why(view, current.get("codec"))))
        grid.addWidget(why, grid.rowCount(), 0, 1, 2)
        #: ⚠ 第 115 轮：模板 `:284`/`:285` 那两句跟着当前编码格式变（网页是两个 div 各带
        #: `hidden`，脚本按 `<select>` 的值切）：AV1 省空间但微信 QQ 不认、H.265 不出缩略图。
        #: 壳里原来只有「这台电脑的显卡编不了 X」那一支 `why`，选上了以后一句说明都没有
        self._codec_notes = {}
        for name, text in (("av1", CODEC_AV1_NOTE), ("hevc", CODEC_HEVC_NOTE)):
            note = QLabel(text)
            note.setObjectName("evoLoNote")
            note.setWordWrap(True)
            note.setVisible(False)
            grid.addWidget(note, grid.rowCount(), 0, 1, 2)
            self._codec_notes[name] = note
        codec.currentIndexChanged.connect(lambda _i: self._codec_note(codec.currentData()))
        self._codec_note(codec.currentData())
        return box

    def _codec_note(self, value):
        """`:284`/`:285` 那两句：只露当前编码格式那一条（网页 `#rec-codec-av1` / `-hevc`）。"""
        name = str(value or "")
        for which, note in (getattr(self, "_codec_notes", None) or {}).items():
            note.setVisible(which == name)
        return name

    def _hl_block(self, view, line):
        """「高光包括」那一行（模板 `:148-181`）：四个勾 + `:160` 那个 `<details>`。

        ⚠ 第 115 轮以前壳里只有四个勾 —— `:160`「高级选项」那个折叠块整个没有，
        `:169`/`:173` 每种事件前后几秒两个滑块、`:179`「恢复默认的秒数」全丢着。
        返回外面那层 QWidget，`_checks` 属性指里面的 `ChecksBox`（`_picked()` 要用）。"""
        box = QWidget()
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        checks = ChecksBox(self, "hl_events", event_rows(view), name="高光包括", desc=HL_LANG_DESC)
        checks.toggled.connect(self.changed)
        column.addWidget(checks)
        more = QPushButton(HL_MORE_TITLE)
        more.setObjectName("evoGhost")
        more.setCheckable(True)
        more.setProperty("_evo_hand_cursor", True)
        more.setCursor(Qt.CursorShape.PointingHandCursor)
        column.addWidget(more, 0, Qt.AlignmentFlag.AlignRight)
        #: 展开以后那个面板：每种事件一行「名字 + 前 N 秒 + 后 M 秒」，最后「恢复默认的秒数」
        panel = QWidget()
        rows = QVBoxLayout(panel)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(2)
        top = int((view or {}).get("hl_max") or 60)
        self._hl_spins = {}
        for kind, name, on in event_rows(view):
            one = next((row for row in (view or {}).get("hl_events") or [] if row.get("kind") == kind), {})
            grid = QHBoxLayout()
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(6)
            label = QLabel(name)
            label.setObjectName("evoLoNote")
            grid.addWidget(label)
            pair = {}
            for moment, text in (("before", HL_BEFORE_LABEL), ("after", HL_AFTER_LABEL)):
                spin = QSpinBox()
                spin.setRange(0, top)
                spin.setValue(int(one.get(moment, EVENT_LEAD if moment == "before" else EVENT_TAIL) or 0))
                spin.setPrefix("" if moment == "before" else "后 ")
                spin.setSuffix(" 秒")
                spin.setAccessibleName(f"{name}：{text}")
                #: ⚠ 第 276 轮：`_settings_recording.html:169/:173` `aria-valuetext`——
                #: 网页读屏念「事件前录几秒：N」。壳里 spin 是 QSpinBox（有原生
                #: valuenow），补 accessibleDescription 报带单位的文本
                spin.setAccessibleDescription(f"{name}：{text}")
                spin.setToolTip(f"{name}：{text}")
                grid.addWidget(spin)
                pair[moment] = spin
            rows.addLayout(grid)
            self._hl_spins[kind] = pair
        for spin in [one for pair in self._hl_spins.values() for one in pair.values()]:
            spin.valueChanged.connect(lambda _v: self._hl_seconds())
        reset = QPushButton(HL_MORE_RESET)
        reset.setObjectName("evoGhost")
        reset.setProperty("_evo_hand_cursor", True)
        reset.setCursor(Qt.CursorShape.PointingHandCursor)
        reset.clicked.connect(lambda _c=False: self.changed.emit("hl_reset", None))
        rows.addWidget(reset, 0, Qt.AlignmentFlag.AlignRight)
        panel.setVisible(False)
        column.addWidget(panel)
        more.toggled.connect(panel.setVisible)
        box._checks = checks
        self._hl_box = checks
        return box

    def _hl_seconds(self):
        """滑块动一下就把四种事件的前后秒数整份发出去（`save_row` 的 `hl_seconds` 那一支）。"""
        value = {kind: (pair["before"].value(), pair["after"].value())
                 for kind, pair in (getattr(self, "_hl_spins", None) or {}).items()}
        self.changed.emit("hl_seconds", value)
        return value

    def _hl_reset_spins(self):
        """「恢复默认的秒数」按下去以后把滑块摆回默认（网页那边是整页重载）。

        挡信号：`setValue` 那一下**不是玩家改的**（第 84 轮下拉那一族同一个坑），
        不挡的话摆一次就等于又发一遍 `hl_seconds`、把刚存回去的默认又盖成滑块上的旧值。"""
        import app_settings
        import highlights

        choices = highlights.choices(app_settings.load())
        for kind, pair in (getattr(self, "_hl_spins", None) or {}).items():
            one = choices.get(kind) or {}
            for moment in ("before", "after"):
                spin = pair.get(moment)
                if spin is None or one.get(moment) is None:
                    continue
                spin.blockSignals(True)
                spin.setValue(int(one[moment]))
                spin.blockSignals(False)
        return choices

    def _quality_show(self, kbps, quality, current=None):
        """「码率」那一行只在画质选自定义的时候出现（网页 `#rec-kbps-row` 那个 hidden）。
        ⚠ 第 84 轮以前用 `quality_row_shown(view)` 当可见性 —— 那个判的是整个画质栏显不显示，
        于是码率那一行**一直显示**、又因为没选项是个空格子。"""
        value = quality if current is None else current
        want = str(value or "") in self._custom_quality
        for widget in self._quality_boxes.get("kbps", ()):
            widget.setVisible(want)
        return want

    # 画质是这一档的时候才显示码率那一行（`recorder.CUSTOM`，网页那边是 `rec.custom`）
    import recorder as _recorder

    _custom_quality = (_recorder.CUSTOM,)

    def _keep_block(self, view, line):
        box = QWidget()
        grid = QVBoxLayout(box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(4)
        #: ⚠ 第 115 轮：模板 `:203` 那个 `<div id="rec-keep-options" aria-label="满足任一项即保留整局">`
        #: —— 壳里原来没有名字，读屏和审图那几把尺子都只知道它是个空 QWidget
        box.setAccessibleName(KEEP_GROUP_LABEL)
        combo = QComboBox()
        for value, name in KEEP_MODES:
            combo.addItem(name, value)
        index = {"全部保留": 0, "只保留吃鸡局": 1, "按条件": 2}.get(keep_label(view), 0)
        combo.setCurrentIndex(index)
        def set_mode(_i, combo=combo):
            self._keep_mode = str(combo.currentData())
            self.changed.emit("keep", self._keep_mode)

        combo.currentIndexChanged.connect(set_mode)
        self._keep_mode = str(combo.currentData())
        grid.addWidget(combo)
        hint = QLabel(KEEP_HINT)
        hint.setObjectName("evoLoNote")
        hint.setVisible(False)
        grid.addWidget(hint)
        kill = keep_kill_row(view)
        row = ChecksBox(self, "keep", [(one[0], one[1], one[2]) for one in event_rows(view, "keep_rules_events")], name="整局保留条件", desc=KEEP_DESC)
        row.toggled.connect(self.changed)
        grid.addWidget(row)
        spin = QSpinBox()
        spin.setRange(*(S.keep_rules_range(view) if hasattr(S, "keep_rules_range") else (0, 999)))
        spin.setValue(int(kill.get("value", kill.get("on") and 5 or 5) if isinstance(kill, dict) else 5))
        spin.setPrefix("至少 ")
        spin.setSuffix(" 杀")
        #: ⚠ 第 115 轮：模板 `:217` 那个 `aria-label="保留整局所需的最少击杀数"`
        spin.setAccessibleName(KEEP_MIN_KILLS_LABEL)
        spin.setToolTip(KEEP_MIN_KILLS_LABEL)
        def set_kills(number, spin=spin):
            self._keep_kills = int(number)
            self.changed.emit("keep", {"min_kills": int(number)})

        spin.valueChanged.connect(set_kills)
        self._keep_kills = spin.value()
        self._keep_box = row
        grid.addWidget(spin)

        # 网页 `#rec-keep-options` 那个 div 带 hidden：没开条件、或者选的是「只保留吃鸡局」时
        # 整块不出（`_settings_recording.html:203`）。⚠ 第 84 轮以前勾和「至少 N 杀」一直摆着，
        # 跟上面那个下拉一起占了 108 像素高、还多一句「全部保留」
        def flip(index):
            on = int(index) == 2
            for widget in (hint, row, spin):
                widget.setVisible(on)
            return on

        combo.currentIndexChanged.connect(flip)
        flip(combo.currentIndex())
        return box

    def _folder_block(self, view, line):
        """保存位置那一行右边那一格（`_settings_recording.html:403-425`）。

        ⚠ 第 112 轮以前是「一个 260 宽的只读 `QLineEdit` 装着路径 + 浏览…」：
        网页那边路径是**行名下面那一行 `.setting-path`**（完整写出来，不截）、
        右边只有**一颗「打开文件夹」**（POST `/settings/recording/folder` 那个 form），
        浏览… 在底下 `<details>`「更改保存位置…」里面。
        于是壳里路径出现了两遍，右边那个框还从左截（QLineEdit 只读时停在末尾）。
        行名下面那句说明由 `_line()` 那一支写（`folder_text(view)`），这里只摆按钮。

        ⚠ 第 115 轮：浏览… 点开的那个框底下模板 `:422` 还有一句「已经录好的不会搬过去，
        还留在原来的地方。」、`:428` 那个框的标签是「存到哪个文件夹」。壳里走的是
        `QFileDialog`：标签用 `setLabelText()` 给，那句话挂在浏览… 的 tooltip 上。"""
        #: ⚠ 第 144 轮：box 改成两行（第一排按钮 + 第二排 `:430` 黄条），
        #: 原来 `QHBoxLayout(box)` 直接挂 box 上 —— 黄条没地方放
        box = QWidget()
        _outer = QVBoxLayout(box)
        _outer.setContentsMargins(0, 0, 0, 0)
        _outer.setSpacing(4)
        grid_holder = QWidget()
        grid = QHBoxLayout(grid_holder)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        open_btn = QPushButton("打开文件夹")
        open_btn.setObjectName("evoGhost")
        open_btn.setProperty("_evo_hand_cursor", True)
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.clicked.connect(lambda: self.changed.emit("folder", "open"))
        grid.addWidget(open_btn)
        pick = QPushButton("浏览…")
        pick.setObjectName("evoGhost")
        pick.setProperty("_evo_hand_cursor", True)
        pick.setCursor(Qt.CursorShape.PointingHandCursor)
        pick.setToolTip(FOLDER_HINT)
        pick.clicked.connect(lambda: self.changed.emit("folder", "pick"))
        grid.addWidget(pick)
        if folder_options_text(view):
            reset = QPushButton(folder_options_text(view))
            reset.setObjectName("evoGhost")
            reset.setProperty("_evo_hand_cursor", True)
            reset.setCursor(Qt.CursorShape.PointingHandCursor)
            reset.clicked.connect(lambda: self.changed.emit("folder", "reset"))
            grid.addWidget(reset)
        #: ⚠ 第 144 轮：`:430` 那个 `#rec-sidecar-warning` 黄条。网页常显（`<details>` 里面），
        #: 壳里摆在按钮那一排下面（box 改 QVBoxLayout：第一排按钮、第二排黄条）
        warn = QLabel(SIDECAR_WARNING)
        warn.setObjectName("evoRecSidecar")  #: 黄底黄边那一档走 `qt_theme` 的 QSS
        warn.setWordWrap(True)
        warn.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        _outer.addWidget(grid_holder)
        _outer.addWidget(warn)
        #: 路径同时给行名下面那一行（网页 `.setting-path`）：`_line()` 已经写了，这里兜一道
        note = getattr(line, "desc", None)
        if note is not None and folder_text(view):
            note.setText(folder_text(view))
            note.setVisible(True)
        return box


class RecPanel(QScrollArea):
    """整栏（外面套一个滚动区，886 行那一栏内容高）。

    ⚠ 第 458 轮复查（P2 aria-label 面）：`_settings_recording.html` 5 条 aria-label
    壳侧对账——试录回放（:95 → :1590 button TEST_REPLAY）· 事件前/后录几秒（:169/:173 →
    :1801 spin.setAccessibleName）· 满足任一项（:203 → :1875 KEEP_GROUP_LABEL）·
    保留整局（:217 → :1801 spin 同格）——壳侧 accessibleName 全顶着，读屏念名字
    （aria-label 等价）。
    """

    category = "video"  # 设置页 select() 按这个认栏

    own_rows = True  # 设置页看到这一句就不替我 fill（第 27 轮那个 hasattr 坑）

    def __init__(self, parent=None, view=None):
        QScrollArea.__init__(self, parent)
        self.setWidgetResizable(True)
        self.inner = QWidget()
        self.setWidget(self.inner)
        box = QVBoxLayout(self.inner)
        box.setContentsMargins(0, 0, 16, 0)
        box.setSpacing(10)
        head = QHBoxLayout()
        self.title = QLabel(f"{TITLE} {BETA_TAG}")
        self.title.setObjectName("evoSectionTitle")
        head.addWidget(self.title)
        head.addStretch(1)
        self.status = QLabel("")
        self.status.setObjectName("evoLoNote")
        #: ⚠ 第 118 轮：这一格以前是个**永远空的 QLabel** —— 建出来挂上去，全文件没有一处
        #: `setText`。它对应的就是模板 `_settings_recording.html:84` 那个
        #: `<div id="rec-test-status" role="status" aria-live="polite">`（整栏唯一一个活状态）。
        #: `RecSection._test_status()` 拿 `status_label` 这个属性写值
        self.status.setAccessibleName("试录状态")
        self.status.setVisible(False)
        head.addWidget(self.status)
        box.addLayout(head)
        self.section = RecSection(self.inner)
        self.section.status_label = self.status
        self.section.changed.connect(self._changed)
        box.addWidget(self.section)
        #: 网页那边脚本每 250 ms 读一次 `recording_test.status()`（`:796-801`）。壳里同样：
        #: 试录跑起来的时候这个定时器才转，`idle` 了就停（`_test_poll()`）
        self._test_t = QTimer(self)
        self._test_t.setInterval(250)
        self._test_t.timeout.connect(self._test_poll)
        #: 第 141 轮：网页 `:1004` 那个 `pollTimer`——copying/verifying 期间 400 ms 读一次
        #: 迁移进度，done/failed 就停。跟试录那个错开节奏
        self._move_t = QTimer(self)
        self._move_t.setInterval(400)
        self._move_t.timeout.connect(self._move_poll)
        self.note = QLabel("")
        self.note.setObjectName("evoLoNote")
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        self.note.setVisible(False)
        box.addStretch(1)
        self.set_view(view if view is not None else collect())

    def _test_poll(self):
        """250 ms 一次，把 `:84` 那句状态刷一遍（网页脚本同一个节奏）。

        ⚠ 只在试录活着的时候转：`idle` 且没路径就停掉，不然这一栏没事也每秒读四次盘。"""
        import panel_recordings as PR

        buttons = getattr(self.section, "_test_btns", None)
        if not buttons:
            return ""
        try:
            status = PR.recording_test.status()
        except Exception:  # noqa: BLE001  读不出来照网页 `:782` 那句
            status = {"state": "error", "error": TEST_STATUS_READ_FAIL}
        state = self.section._test_state(buttons, status)
        if state == "idle":
            self._test_t.stop()
        return state

    def test_watch(self):
        """外面（`qt_app` / 探针）想手动刷一次状态就调这个；返回现在那一格的字。

        ⚠ 第 119 轮：`showEvent` 也要调它，而 `qt_place` / `qt_complete` 会把九页各
        `show()` 一遍 —— 那几趟机器上不一定有 ffmpeg、`recording_test` 那条链不一定建起来。
        `:782` 那句「试录状态读取失败」本来就是网页给这种情况准备的回退，壳里照抄：
        读不出来就写那句，不抛出去。"""
        import panel_recordings as PR

        buttons = getattr(self.section, "_test_btns", None)
        if not buttons:
            return ""
        try:
            status = PR.recording_test.status()
        except Exception:  # noqa: BLE001  没 ffmpeg、盘没挂上、状态文件正在写
            status = {"state": "error", "error": TEST_STATUS_READ_FAIL}
        state = self.section._test_state(buttons, status)
        if state in ("starting", "recording", "saving"):
            self._test_t.start()
        return self.status.text()

    def showEvent(self, event):
        """这一栏露出来就刷一次试录状态（第 119 轮）。

        为什么放这儿而不是 `qt_app` 的 `show_page` 里：`_test_t` 只在 `changed` 信号里
        start（按了试录/停止/取消），从别处启动的试录没人刷那一格 —— 而**这一栏唯一能
        被看见的时候**就是它自己在屏幕上。放 `showEvent` 里不用谁接线，切页面/最小化回来
        都盖到。`qt_app` 那根线（lead 接）于是只是「更早一点」，不接也能用。

        ⚠ 只在活着的时候转：`_test_poll()` 读到 `idle` 自己 `stop()`。"""
        super().showEvent(event)
        self.test_watch()

    def hideEvent(self, event):
        """收起就停（切到别的页那 250 ms 还在读盘的话，白读一整晚）。"""
        super().hideEvent(event)
        self._test_t.stop()

    def _changed(self, key, value):
        """那一行存下去（第 112 轮以前这里只写一行 `f"{key} = {value}"`，
        17 行按下去一个字节都不写）。⚠ 存完**不重建**这一栏：`set_view()` 会
        `deleteLater()` 掉所有行重画，`fill_plan` 里那些下拉虽然 `blockSignals` 了，
        但第 100 轮那个无穷递归的教训在这儿一样成立 —— 下一次显示这一栏再取真数。"""
        got = save_row(self.section, key, value)
        #: ⚠ 第 115 轮：试录那一组按状态轮流露（模板 `:86-95` 那串 `{% if %}`），
        #: 存完照 `recording_test.status()` 再摆一次 —— 网页那边是每 250 ms 读一遍
        btns = getattr(self.section, "_test_btns", None)
        if btns and key in ("test", "test_stop", "test_open", "test_delete", "test_replay"):
            try:
                import panel_recordings as PR
                self.section._test_state(btns, PR.recording_test.status())
            except Exception:  # noqa: BLE001  没装 ffmpeg 的机器上 `recording_test` 那条链可能没建
                pass
        #: ⚠ 第 115 轮：「恢复默认的秒数」按下去以后那四个滑块也得跳回去 —— 网页那边是
        #: form 提交、整页重载，壳里存完**不重建**这一栏（上面那条递归的教训），所以手动摆
        if key == "hl_reset":
            self.section._hl_reset_spins()
        #: 第 141 轮：迁移那两支——预检那句写进「同时搬迁」那一行的说明（网页是写进
        #: `#rec-move-summary`），勾上/开跑就把 400 ms 的进度轮询转起来
        if key == "move_check":
            line = self.section.rows.get("move_videos")
            if line is not None and getattr(line, "desc", None) is not None:
                line.desc.setText(str(got or ""))
                line.desc.setVisible(bool(got))
            #: ⚠ 第 148 轮（PR #297 评审）：预检通过才露「开始迁移」（网页 runCheck
            #: 那句 `actions.hidden = false`）；迁移中的三个 phase 照旧一直露
            import recording_move

            phase = str(recording_move.state().get("phase") or "idle")
            start_btn = getattr(self.section, "move_start", None)
            if start_btn is not None:
                start_btn.setVisible(bool(_MOVE_CHECK_OK.get("ok")) or phase in ("copying", "verifying", "failed"))
            if value and self._move_t is not None:
                self._move_t.start()
        elif key == "move_start":
            import recording_move

            if str(recording_move.state().get("phase") or "") in ("copying", "verifying"):
                self._move_t.start()
        # ⚠ 试录那一支回的是 `RecordingTest` 那个对象（`qt_settings._press_test` 给调用方的），
        # 不是给人看的字 —— 直接塞 QLabel 当场 `TypeError: setText called with wrong argument types`
        text = "" if got is None else (got if isinstance(got, str) else str(got))
        self.note.setText(text)
        self.note.setVisible(bool(text))
        return value

    def _move_poll(self):
        """400 ms 一次读迁移进度（`_settings_recording.html:994-1032` `pollProgress`）。

        网页那边进度写 `#rec-move-summary` + 那根 meter；壳里 meter 没有（一行字带
        百分比，`MOVE_VIDEOS_RUN` 本来就含），进度那句写进那一行的说明。
        `done` 了就整栏刷一遍（网页是 1.2 秒后 `location.reload()`）+ 清掉
        `recording_move_from`——来源记的那笔账用完就销。"""
        import app_settings

        import recording_move

        st = recording_move.state()
        phase = str(st.get("phase") or "idle")
        line = self.section.rows.get("move_videos")
        if line is not None and getattr(line, "desc", None) is not None:
            text = move_videos_text({"move": st})
            line.desc.setText(text)
            line.desc.setVisible(bool(text))
        self.section.move_start.setVisible(move_videos_shown({"move": st}))
        if phase in ("copying", "verifying"):
            return phase
        self._move_t.stop()
        if phase == "done":
            app_settings.set_value("recording_move_from", None)
            self.set_view(collect())
        return phase

    def set_view(self, view):
        self._view = view or {}
        self.section.fill_plan(self._view)
        blocked = blocked_note(self._view)
        self.note.setText(blocked or used_text(self._view))
        self.note.setVisible(bool(blocked or used_text(self._view)))
        return self

    def view(self):
        return getattr(self, "_view", {})

    def apply_theme(self):
        """设置页 `apply_theme()` 会挨个栏调，这一栏也得有（第 27 轮踩过）。"""
        self.title.setStyleSheet("font-size: 15px; font-weight: 600;")
        for line in self.section.rows.values():
            # ⚠ 第 113 轮：小标题那一行是个光 `QLabel`，没有 `apply_theme()`
            # （设置页 `apply_theme()` 会挨个栏调，第 27 轮踩过一次，这回是 QLabel 这一支）
            if hasattr(line, "apply_theme"):
                line.apply_theme()
        return self

    def row(self, key):
        return self.section.rows.get(key)


def attach_page(page, view=None):
    """把录像那一栏塞进设置页那个 QStackedWidget（替掉 `SettingsSection("video")` 那个占位的）。

    第 59 轮：`page.pages` 里没有 `video` 时（`qt_settings.collect` 那个写死的
    `call(lambda: False, False)` 把录像栏按掉了）—— `RecPanel(page, view)` 构造时
    `parent=page` 已经挂上，没进任何布局就画在页面左上角（那一个「录像 实验」的小方块，
    还把下面设置项的文字压花了）。摘下来删掉，等 categories 里有 video 了再走下面那条替换。"""
    panel = RecPanel(page, view)
    section = page.pages.get("video")
    if section is None:
        panel.setParent(None)
        panel.deleteLater()
        return None
    index = list(page.pages.values()).index(section)
    page.stack.removeWidget(section)
    section.deleteLater()
    page.stack.insertWidget(index, panel)
    page.pages["video"] = panel
    return panel


__all__ += ["ChecksBox", "RecSection", "RecPanel", "attach_page"]
