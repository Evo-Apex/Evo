"""推荐主播弹窗（`_esports_recommend.html` 181 行 + `code/recommend.py` 189 行）。

第 28 轮，阶段 4 收尾的第二个小模板。反馈版 #136（2026-12-08 用户定的）：电竞页「正在进行」标题
那行的「推荐主播」按钮、主播看直播页右边名单最下面一行，都开这个弹窗，把主播或选手的直播间地址
推荐给维护者。

```
直播间地址  最多 1000 字（recommend.URL_MAX = 300 是服务器那头的上限）
类型        选手 / 主播（KINDS）
平台        抖音 / 虎牙 / 斗鱼 / 哔哩哔哩 / 快手（HOSTS 的键，地址里认出来了就自动填）
推荐理由    最多 100 字（REASON_MAX）；不能带网址、不能有 BLOCKED 里那些词
```

三页：表单 → 忙碌（发出去了） → 「收到了，审核通过后会出现在主播名单里」。

**数据层白捡**：`recommend.py` 189 行 flask 污染 1（`create` 里取 telemetry 那处）——`find_link` /
`link_platform` / `platform_name` / `check` 全是纯函数，`HOSTS` / `KINDS` / `ERRORS` / `BLOCKED` 是常量。

第 28 轮四个坑见 `docs/面板.md`「Qt 壳里的推荐主播弹窗」。
"""

# ---------- 纯逻辑（壳里那一层；recommend.py 那些原样 re-export）----------
TITLE = "推荐主播"
#: `_esports_recommend.html:18` 那个 `<fieldset class="fb-types"><legend>选手还是主播</legend>`。
#: ⚠ 第 118 轮以前壳里写的是「类型」—— 网页那一档没有这两个字（第 56 类：壳里编的说明句）；
#: 壳里 `kind` 用的是下拉（`:20-21` 网页是五个单选），上面那一行标签还是照抄模板那句
KIND_LEGEND = "选手还是主播"
DONE_TEXT = "收到了，审核通过后会出现在主播名单里。"
#: `:47` `<p class="support-text logs-busy">…正在提交…`（壳里原来写「发出去了…」）
BUSY_TEXT = "正在提交…"
#: ⚠ 第 122 轮：这两句壳里原来自己编的（「https://live.bilibili.com/12345」/「为什么推荐：打得好看、
#: 讲得清楚、人不多但氛围好…」）—— 模板 `:12` 和 `:37` 各有一句，逐字抄过来（第 56 类）
URL_PLACEHOLDER = "粘贴直播间网址，或者 App 里分享的链接"
REASON_PLACEHOLDER = "比如：技术好，解说有意思"
REASON_MAX = 100
URL_MAX = 300
#: `:12` 那个 `maxlength="1000"`（`cfg.url_max`，输入框的上限）；`URL_MAX = 300` 是 `recommend.py`
#: 那个**服务器**上限，两个不是一回事，别互相顶
URL_INPUT_MAX = 1000
#: `:71` `urlProblem()` 那三句（壳里原来是「填一个直播间地址」/「地址要以 http:// 或 https:// 开头」/
#: 「选一个平台」，模板里都没有 → 第 56 类）
ERR_NO_URL = "贴一个直播间地址"
ERR_UNKNOWN_URL = "认不出这个地址：要斗鱼、虎牙、B站、抖音或 Twitch 的直播间地址"
ERR_NO_PLATFORM = "选一下在哪个平台直播"
#: `:78` 那句「这是{name}的地址，平台选的是{name}」
ERR_PLATFORM_MISMATCH = "这是{found}的地址，平台选的是{picked}"
KINDS = (("player", "选手", "打这个游戏的选手"), ("streamer", "主播", "直播这个游戏的"))
PLATFORM_ORDER = ("douyin", "huya", "douyu", "bilibili", "kuaishou")
def config(kinds=None, platforms=None):
    """模板 6 行那个 `cfg`：`kinds` 和 `platforms` 两个选项表。"""
    return {"kinds": list(kinds or KINDS), "platforms": list(platforms or platform_options())}


def platform_options():
    """平台那几个单选（模板 27–31 行 `cfg.platforms`）。"""
    try:
        import recommend

        return [(key, recommend.platform_name(key)) for key in PLATFORM_ORDER if key in (recommend.HOSTS or {})]
    except Exception:  # noqa: BLE001
        return [("bilibili", "哔哩哔哩"), ("douyu", "斗鱼"), ("huya", "虎牙")]


def find_link(text):
    return _delegate("find_link", text)


def link_platform(link):
    return _delegate("link_platform", link)


def platform_name(key):
    got = _delegate("platform_name", key)
    return got or key


def _delegate(name, *args):
    try:
        import recommend

        return getattr(recommend, name)(*args)
    except Exception:  # noqa: BLE001 —— 认不出来就当没认出来
        return None


def errors():
    """`recommend.ERRORS` 那十个码 → 中文。"""
    try:
        import recommend

        return dict(recommend.ERRORS)
    except Exception:  # noqa: BLE001
        return {}


def blocked():
    try:
        import recommend

        return dict(recommend.BLOCKED)
    except Exception:  # noqa: BLE001
        return {"words": "推荐理由里有不允许的词，改一改再提交", "link": "推荐理由里不能带网址"}


def url_error(text):
    """地址那一格的红字（模板 `:13` 那个 `rec-url-err` + `:71` `urlProblem()` 前两问）。

    ⚠ 第 122 轮以前壳里写的是「填一个直播间地址」/「地址太长了（最多 300 个字）」/
    「地址要以 http:// 或 https:// 开头」—— 三句模板里都没有（第 56 类），而且模板还多两问：
    地址挑不出网址（`:73`）、网址认的平台和选的那个对不上（`:78`）。"""
    text = (text or "").strip()
    if not text:
        return ERR_NO_URL
    if len(text) > URL_INPUT_MAX:
        return f"地址太长了（最多 {URL_INPUT_MAX} 个字）"
    return ""


def link_problem(text, picked=""):
    """`:71-79` `urlProblem()` 那两问：`(格子, 话)`；没问题回 `("", "")`。

    和 `url_error` 分开是因为模板里这两问是**连着**问的（先挑网址、再看平台对不对），
    而「地址空着」那一问归 `url_error`。"""
    link = find_link(text)
    found = link and link_platform(link)
    if not found:
        return "url", ERR_UNKNOWN_URL
    if picked and picked != found:
        return "platform", ERR_PLATFORM_MISMATCH.format(found=platform_name(found), picked=platform_name(picked))
    return "", ""


def reason_error(text, reason):
    """理由那一格的红字（模板 38 行 `rec-reason-err`）：`recommend.check` 那一支的壳里版。"""
    reason = (reason or "").strip()
    if not reason:
        return "写一句推荐理由"
    if len(reason) > REASON_MAX:
        return f"太长了（最多 {REASON_MAX} 个字）"
    bad = blocked()
    for word, _text in bad.items():
        if word in reason:
            return _text if word == "words" else _text
    if find_link(reason):
        return blocked()["link"]
    return ""


def platform_error(text):
    if not text:
        return ERR_NO_PLATFORM
    return ""


def form_error(url, platform, reason):
    """三格一起查（模板 40 行 `rec-form-err`）。回第一个错的键和字。"""
    for key, text in (("url", url_error(url)), ("platform", platform_error(platform)),
                      ("reason", reason_error(url, reason))):
        if text:
            return key, text
    return "", ""


def counters(url, reason):
    """`:35` 那个 `span.num.muted.fb-counter`：`0/100`（模板里**只有理由那一格**有计数器；
    地址那格的壳里留着当上限提示，格式跟着理由那个走，没空格）。"""
    return (f"{len(url or '')}/{URL_INPUT_MAX}", f"{len(reason or '')}/{REASON_MAX}")


def payload(url, kind, platform, reason):
    """`recommend.create` 那个入参（模板 169 行）。"""
    return {"url": (url or "").strip(), "kind": kind, "platform": platform, "reason": (reason or "").strip()}


def create(url, kind, platform, reason):
    """真的发（`recommend.create`）；发不了回 `{"ok": False, "error": …}`。"""
    got = _delegate("create", payload(url, kind, platform, reason))
    if got is None:
        #: `:167` 那个 `.catch()` —— 模板写的是「Evo 的后台没有回答」
        return {"ok": False, "error": "Evo 的后台没有回答"}
    return got if isinstance(got, dict) else {"ok": bool(got)}


def check(text, kind, platform, reason):
    """`recommend.check`（4 元组）的壳里版。"""
    got = _delegate("check", text, kind, platform, reason)
    return got if isinstance(got, tuple) else (None, False, None, None)


def done_index():
    """三页：0 表单 / 1 忙碌 / 2 收到。"""
    return 2


def kind_names():
    return [(key, name) for key, name, _desc in KINDS]


__all__ = ["TITLE", "KIND_LEGEND", "DONE_TEXT", "BUSY_TEXT", "URL_PLACEHOLDER", "REASON_PLACEHOLDER", "REASON_MAX",
           "URL_MAX", "URL_INPUT_MAX", "ERR_NO_URL", "ERR_UNKNOWN_URL", "ERR_NO_PLATFORM", "ERR_PLATFORM_MISMATCH",
           "KINDS", "PLATFORM_ORDER", "config", "platform_options", "find_link", "link_platform",
           "platform_name", "errors", "blocked", "url_error", "link_problem", "reason_error", "platform_error",
           "form_error", "counters", "payload", "create", "check", "done_index", "kind_names"]

# ---------- Qt 那一半 ----------
# ⚠ 第 118 轮 ruff 抓出来六个从来没用过的（`Path`、`Signal`、`QButtonGroup`、`QFrame`、
# `qt_theme`，加上下面那条 `qt_settings` 的 import）—— 全仓库没有一处从外面拿的，删
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel,
                               QPlainTextEdit, QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from qt_feedback import _Themed  # 主题那一套（colors / set_theme）
# ⚠ 那条 `from qt_settings import SettingRow, SwitchBox` 也在上面删掉的六个里：**从来没用过** ——
# 下面两处注释说的正是「没塞进 SettingRow 那套横排」（第 28 轮踩过，标题列被挤成 60 px 一个字
# 一行）。留着它的代价是：`qt_esports` 现在 import 这个模块，那条链就把 `qt_settings` 一起拖进来
# —— `qt_settings` 自己 import 时炸一下（`PLATFORM_ACCOUNT_DESC` 那个 NameError），电竞页跟着一起炸


class PlatformCombo(QComboBox):
    """平台那一格（模板 27–31 行是五个单选；壳里用下拉，理由见 docs/面板.md）。"""

    def __init__(self, parent=None, options=None):
        QComboBox.__init__(self, parent)
        for value, name in options or platform_options():
            self.addItem(name, value)

    def value(self):
        return self.currentData()

    def select(self, value):
        index = self.findData(value)
        if index >= 0:
            self.setCurrentIndex(index)
        return self


class RecommendDialog(_Themed, QDialog):
    """三页：表单 → 忙碌 → 收到。"""
    DIALOG_WIDTH = 560  # 网页 `.dialog` 那一档的宽

    def __init__(self, parent=None, cfg=None):
        # parent 可能不是 QWidget（open_dialog 的宿主是个普通对象）：不是就自己当顶层窗口
        QDialog.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoRecDialog")
        self.setWindowTitle(TITLE)
        self.resize(460, 400)
        self._cfg = cfg or config()
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(10)
        self.title = QLabel(TITLE)
        self.title.setObjectName("evoSectionTitle")
        box.addWidget(self.title)
        self.stack = QStackedWidget()
        self.stack.addWidget(self._form())
        self.stack.addWidget(self._busy())
        self.stack.addWidget(self._done())
        box.addWidget(self.stack, 1)

    def _form(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        # 地址（模板 11–15 行是 label 在上、input 在下；塞进 SettingRow 那套横排的话，
        # 标题列会被输入框的 minimumSizeHint 挤成 60 px 一个字一行，第 28 轮踩过 → 这两格竖排）
        self.url_label = QLabel("直播间地址")
        self.url_label.setObjectName("evoLoFieldName")
        box.addWidget(self.url_label)
        self.url = QPlainTextEdit()
        self.url.setObjectName("evoRecUrl")
        self.url.setMaximumHeight(54)
        self.url.setMinimumHeight(48)
        self.url.setPlaceholderText(URL_PLACEHOLDER)
        self.url.textChanged.connect(self._typed)
        #: ⚠ 第 226 轮：`_esports_recommend.html:14` 那颗输入框的
        #: `aria-describedby="rec-url-err"`——placeholder 读屏不一定念，
        #: 挂一份进 accessibleDescription（err 出现时同步进 desc）
        self.url.setAccessibleDescription(URL_PLACEHOLDER)
        box.addWidget(self.url)
        #: ⚠ 第 123 轮：三格红字建的时候是**露着的**（只有一句空字），`self.err` 那格有
        #: `setVisible(False)` 它们三个没有 —— 模板 `:13` `:33` `:39` 那三个 `<p class="fb-err">`
        #: 是空的（CSS 不给高度），壳里该跟着一律先藏着
        self.url_err = QLabel("")
        self.url_err.setObjectName("evoLoNote")
        #: ⚠ 第 247 轮：`_esports_recommend.html:13` `role="alert"`——网页读屏
        #: 自动念「警告」。壳里 QLabel 只念 text，补 accessibleName
        self.url_err.setAccessibleName("地址错误")
        self.url_err.setVisible(False)
        box.addWidget(self.url_err)
        self.counters = QLabel("")
        self.counters.setObjectName("evoLoNote")
        box.addWidget(self.counters)
        # 类型 + 平台（模板 18–31 行也是 label 在上、控件在下；横排塞 SettingRow 会多一个「打开」按钮，
        # 第 28 轮踩过 → 四格全部竖排）
        self.kind_label = QLabel(KIND_LEGEND)
        self.kind_label.setObjectName("evoLoFieldName")
        box.addWidget(self.kind_label)
        self.kind = QComboBox()
        self.kind.setObjectName("evoRecKind")
        for key, name in kind_names():
            self.kind.addItem(name, key)
        self.kind.currentIndexChanged.connect(self._typed)
        box.addWidget(self.kind)
        self.platform_label = QLabel("平台")
        self.platform_label.setObjectName("evoLoFieldName")
        box.addWidget(self.platform_label)
        self.platform = PlatformCombo(self, self._cfg.get("platforms"))
        self.platform.setObjectName("evoRecPlatform")
        self.platform.currentIndexChanged.connect(self._typed)
        box.addWidget(self.platform)
        self.platform_err = QLabel("")
        self.platform_err.setObjectName("evoLoNote")
        #: ⚠ 第 247 轮：`_esports_recommend.html:22` `role="alert"`（平台错误）
        self.platform_err.setAccessibleName("平台错误")
        self.platform_err.setVisible(False)
        box.addWidget(self.platform_err)
        # 理由（同样竖排）
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        self.reason_label = QLabel("推荐理由")
        self.reason_label.setObjectName("evoLoFieldName")
        row.addWidget(self.reason_label)
        row.addStretch(1)
        self.reason_count = QLabel("")
        self.reason_count.setObjectName("evoLoNote")
        row.addWidget(self.reason_count)
        box.addLayout(row)
        self.reason = QPlainTextEdit()
        self.reason.setObjectName("evoRecReason")
        self.reason.setMaximumHeight(64)
        self.reason.setMinimumHeight(58)
        self.reason.setPlaceholderText(REASON_PLACEHOLDER)
        self.reason.textChanged.connect(self._typed)
        #: ⚠ 第 226 轮：`:38` 那颗输入框的 `aria-describedby="rec-reason-err"`
        self.reason.setAccessibleDescription(REASON_PLACEHOLDER)
        box.addWidget(self.reason)
        self.reason_err = QLabel("")
        self.reason_err.setObjectName("evoLoNote")
        self.reason_err.setWordWrap(True)
        self.reason_err.setVisible(False)
        box.addWidget(self.reason_err)
        self.err = QLabel("")
        self.err.setObjectName("evoLoNote")
        self.err.setWordWrap(True)
        box.addWidget(self.err)
        self.err.setVisible(False)
        # 按钮
        row = QHBoxLayout()
        row.setContentsMargins(0, 6, 0, 0)
        row.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("evoGhost")
        cancel.clicked.connect(self.close)
        row.addWidget(cancel)
        self.submit = QPushButton("提交")
        self.submit.setObjectName("evoPrimary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.submit.setProperty("_evo_hand_cursor", True)
        self.submit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.submit.clicked.connect(self.send)
        row.addWidget(self.submit)
        box.addLayout(row)
        self.refresh()
        return page

    def _busy(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        self.busy = QLabel(BUSY_TEXT)
        self.busy.setObjectName("evoLoNote")
        box.addWidget(self.busy)
        box.addStretch(1)
        return page

    def _done(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(12)
        # 第 59 轮：叫 self.done_label 不叫 self.done —— QDialog 有个 C++ 虚函数 done(int)，
        # closeEvent 走它；实例属性里塞了个 QLabel 就把那个方法遮住了，
        # Shiboken 拿 QLabel 当方法调 → 点 ×、按 Esc、点「好」三条路全炸
        # TypeError: Error calling Python override of QDialog::done():
        #            'PySide6.QtWidgets.QLabel' object is not callable。
        # （全仓扫过一遍，同类遮挡就这一处：qt_calibration.py:388 那个 self.event
        #   是 QWidget 不是 QDialog，QWidget 没有 done()）
        self.done_label = QLabel(DONE_TEXT)
        self.done_label.setObjectName("evoLoText")
        self.done_label.setWordWrap(True)
        box.addWidget(self.done_label)
        box.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        #: `:50` `#rec-ok` 那颗写的是「好的」（壳里原来一个「好」）
        again = QPushButton("好的")
        again.setObjectName("evoPrimary")
        again.clicked.connect(self.close)
        row.addWidget(again)
        box.addLayout(row)
        return page

    # ---------- 行为 ----------
    def _typed(self):
        """地址一改就认平台（模板 21 行那段脚本：认出抖音就把平台填成抖音）。"""
        self.platform.select(_delegate("link_platform", _delegate("find_link", self.url.toPlainText())) or "")
        self.refresh()
        return self

    def refresh(self):
        url, reason = self.url.toPlainText(), self.reason.toPlainText()
        got = counters(url, reason)
        self.counters.setText(f"地址 {got[0]}")
        self.reason_count.setText(got[1])
        return self

    def values(self):
        return {"url": self.url.toPlainText(), "kind": self.kind.currentData(),
                "platform": self.platform.value(), "reason": self.reason.toPlainText()}

    def fill(self, url="", kind="streamer", platform="", reason=""):
        self.url.setPlainText(url or "")
        index = self.kind.findData(kind)
        if index >= 0:
            self.kind.setCurrentIndex(index)
        if platform:
            self.platform.select(platform)
        self.reason.setPlainText(reason or "")
        self.refresh()
        if not platform:
            self._typed()  # 没给平台就照地址认（地址是空的就什么都不选）
        return self

    def step(self, index):
        self.stack.setCurrentIndex(max(0, min(2, int(index))))
        return self.stack.currentIndex()

    def show_error(self, text, key=""):
        self.err.setText(text)
        self.err.setVisible(bool(text))
        for label, one in (("url", self.url_err), ("platform", self.platform_err), ("reason", self.reason_err)):
            one.setText(text if key in ("", label) else "")
            one.setVisible(bool(text) and key in ("", label))
        #: ⚠ 第 298 轮：`_esports_recommend.html:102` JS setAttribute("aria-invalid")
        #: ——网页读屏念「无效」。壳里 url 报错时补 accessibleDescription 报无效态
        err_text = text if key in ("", "url") else ""
        self.url.setAccessibleDescription(f"{err_text}（无效）" if err_text else URL_PLACEHOLDER)
        return text

    def send(self):
        """三格一起查 → 发 → 走三页（模板 `:152-160` 那一串）。"""
        got = self.values()
        key, text = form_error(got["url"], got["platform"], got["reason"])
        if not key:
            #: `:71-79` `urlProblem()` 那两问（地址挑不出网址 / 平台和地址对不上）
            key, text = link_problem(got["url"], got["platform"])
        if key:
            self.show_error(text, key)
            return self.stack.currentIndex()
        self.show_error("")
        self.step(1)
        out = create(got["url"], got["kind"], got["platform"], got["reason"])
        if out.get("ok"):
            self.step(2)
        else:
            #: `:170` `res.error`、`:167` catch 那句「Evo 的后台没有回答」
            self.show_error("没提交上：" + (out.get("error") or "Evo 的后台没有回答"))
            self.step(0)
        return self.stack.currentIndex()

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 15px; font-weight: 600;")
        for label in (self.url_err, self.platform_err, self.reason_err, self.err, self.counters,
                      self.busy, self.reason_count):
            label.setStyleSheet(f"color: {colors['danger_border']}; font-size: 11px;")
        for one in (self.url_label, self.reason_label, self.kind_label, self.platform_label):
            one.setStyleSheet(f"color: {colors['text']}; font-size: 12px; font-weight: 600;")
        return self


def attach_button(page, cfg=None):
    """电竞页那个「推荐主播」按钮（模板 1–5 行：「正在进行」标题那行、看直播页名单最下面一行）。"""
    button = QPushButton(TITLE)
    button.setObjectName("evoGhost")
    button.setProperty("_evo_hand_cursor", True)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.clicked.connect(lambda: open_dialog(page, cfg))
    page._rec_button = button
    page._rec_dialog = None
    return button


def open_dialog(page, cfg=None):
    dialog = getattr(page, "_rec_dialog", None)
    if dialog is None:
        dialog = RecommendDialog(page, cfg)
        page._rec_dialog = dialog
    dialog.fill()
    dialog.step(0)
    dialog.show()
    return dialog


__all__ += ["PlatformCombo", "RecommendDialog", "attach_button", "open_dialog"]
