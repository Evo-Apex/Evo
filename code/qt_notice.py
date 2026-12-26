"""公告卡片（`_notice_center.html` 151 行 + `code/notice_center.py` 121 行）。

第 29 轮，阶段 4 收尾。2026-12-07 用户定的，取代窗口顶部那条公告提示条：打开 Evo 窗口时弹一张大卡片，
左边两栏「公告」「更新日志」。

**弹不弹那套状态机**（`notice_center.py` 1–17 行那段注释，用户定的）：

```
托盘新开一个窗口时弹（托盘菜单、单击托盘图标、再次双击 Evo、启动 Evo）→ request_open() 记一笔，
    窗口画的第一页 take_open_request() 取走；窗口已经开着时只调到前面，不弹
玩家点过「在新版本更新之前保持关闭」→ 这一版里不再弹（notice_center_closed 记版本号），
    Evo 换版本恢复；但来了还没看过的**重要**公告照样弹
新玩家第一次打开不弹（先回答页面顶部那几个提问），下一次打开再弹
先开哪一栏：有没看过的重要公告 → 公告；刚换了版本（这一版的日志没在卡片里看过）→ 更新日志；
    别的时候 → 公告
```

`notice_center.view(new_window)` 一次给全 8 个键：`open` / `tab` / `enabled` / `notices` / `new_count` /
`log_new` / `closed` / `version`。`changelog()` 读 `CHANGELOG.md`，三个分类上色（`GROUP_KINDS`：
新增 add / 改进 imp / 修复 fix，别的同「改进」）。

模板 89–109 行那两段脚本：看了哪一栏就发一次 `seen`（公告发新那些的 id、日志发 `what: log`），
更新日志**第一次打开这一栏时才取**（`/notice-center/log`）——卡片每一页都放着，不把整份日志塞进每一页。
壳里照搬：`NoticePanel` 先画「正在读取…」，`select("log")` 时才 `load_log()`。

第 29 轮四个坑见 `docs/面板.md`「Qt 壳里的公告卡片」。
"""


# ---------- 纯逻辑（壳里那一层；notice_center.py 那些原样转）----------
TITLE = "公告和更新日志"
TAB_NAMES = (("notice", "公告"), ("log", "更新日志"))
NOTICE_TAG = "公告"
IMPORTANT_TAG = "重要公告"
NEW_TAG = "新"
KEEP_LABEL = "在新版本更新之前保持关闭"
EMPTY_ON = "请打开自动检查更新以接收公告"
#: `:41` 那个 `<a class="btn" href="{{ url_for('settings.page') }}#h-update">去设置打开</a>` ——
#: `enabled is False` 那一档空态底下那颗（`:42`），以前壳里只有上面那句话、没有这颗按钮
EMPTY_ON_BTN = "去设置打开"
EMPTY_NONE = "现在没有公告"
READING = "正在读取…"
READ_FAIL = "没读到更新日志"
VERSIONS = {"add": "新增", "imp": "改进", "fix": "修复"}
FALLBACK_KIND = "imp"
GROUP_KINDS = {"新增": "add", "改进": "imp", "修复": "fix"}


def view(new_window=False):
    """`notice_center.view()` 的壳里版：8 个键，读不到就回一份空白的（壳里不能抛）。"""
    try:
        import notice_center

        return notice_center.view(new_window)
    except Exception as error:  # noqa: BLE001
        return blank_view(str(error))


def blank_view(error=""):
    return {"open": False, "tab": "notice", "enabled": True, "notices": [], "new_count": 0,
            "log_new": False, "closed": False, "version": "", "error": error}


def notices_of(data):
    """公告列表（`nc.notices`，已经带 new / date）。"""
    return list((data or {}).get("notices") or [])


def new_ids(data):
    """模板 49 行那个 `data-new-ids`：`selectattr('new')|map(attribute='id')|join(',')`。"""
    return ",".join(str(n.get("id", "")) for n in notices_of(data) if n.get("new"))


def has_important(data):
    """有没看过的**重要**公告（决定先开哪一栏、以及「保持关闭」还压不压得住）。"""
    return any(n.get("new") and n.get("level") == "important" for n in notices_of(data))


def tab_of(data):
    """先开哪一栏（模板 105 行 `log if log_new and not important else notice`）。"""
    return "log" if (data or {}).get("log_new") and not has_important(data) else "notice"


def tab_names():
    return list(TAB_NAMES)


def tab_label(key):
    """右边标题那个字（模板 118 行 `title.textContent = tab.querySelector('.nc-tab-label').textContent`）。"""
    return dict(TAB_NAMES).get(key, "公告")


def should_open(data, new_window=True):
    """这一回弹不弹（`view()["open"]` 的壳里版，方便测试传自己的数据）。"""
    if not new_window:
        return False
    if not (data or {}).get("notices"):
        return not (data or {}).get("closed", False)
    return bool(has_important(data) or not (data or {}).get("closed", False))


def count_text(data):
    """左栏那两个标：公告后面那个数、更新日志后面那个「新」。"""
    got = data or {}
    return (str(got.get("new_count") or ""), "新" if got.get("log_new") else "")


def notice_tag(notice):
    return IMPORTANT_TAG if notice.get("level") == "important" else NOTICE_TAG


def notice_date(notice):
    """模板 55 行那个日期（`notice_center.notice_date`：id 是 `20261102-1530` 时写 `11-02`）。"""
    got = notice_center_date(notice.get("id", ""))
    return got or notice.get("date")


def notice_center_date(nid):
    try:
        import notice_center

        return notice_center.notice_date(nid)
    except Exception:  # noqa: BLE001
        return None


def empty_text(data):
    """公告那一栏空的时候写什么（模板 36–47 行：自动检查更新关着 → 另一句）。"""
    if (data or {}).get("enabled") is False:
        return EMPTY_ON
    return EMPTY_NONE


def changelog(path=None):
    try:
        import notice_center

        return notice_center.changelog(path)
    except Exception:  # noqa: BLE001
        return []


def versions_text(versions):
    """更新日志：几个版本、多少条（左栏不给数，只给「新」，这个给正文上面那行小字用）。"""
    total = sum(len(g.get("items") or []) for v in versions or [] for g in (v.get("groups") or []))
    return f"{len(versions or [])} 个版本 · {total} 条"


def kind_of(group):
    """分类 → 颜色键（`GROUP_KINDS`，别的同「改进」）。"""
    return GROUP_KINDS.get((group or {}).get("name", ""), FALLBACK_KIND)


def group_kind_name(group):
    return VERSIONS.get(kind_of(group), "改进")


def versions_rows(versions):
    """正文那份清单：`[(版本, 日期, [(分类, 颜色键, [条])])]`。"""
    out = []
    for one in versions or []:
        groups = []
        for group in one.get("groups") or []:
            items = group.get("items") or []
            if items:
                groups.append((group.get("name", ""), kind_of(group), items))
        if groups:
            out.append((one.get("version", ""), one.get("date") or "", groups))
    return out


def notice_rows(data):
    """公告那份清单：`[(tag, new, date, text, link)]`。"""
    out = []
    for one in notices_of(data):
        out.append((notice_tag(one), bool(one.get("new")), notice_date(one), one.get("text") or "",
                    one.get("link") or ""))
    return out


def brand_text(data):
    """左栏那行 `EVO` + 版本号（模板 13 行）。"""
    return "EVO", (data or {}).get("version") or ""


def mark_log_seen():
    try:
        import notice_center

        notice_center.mark_log_seen()
        return True
    except Exception:  # noqa: BLE001
        return False


def set_closed(keep):
    try:
        import notice_center

        notice_center.set_closed(bool(keep))
        return bool(keep)
    except Exception:  # noqa: BLE001
        return bool(keep)


def request_open():
    try:
        import notice_center

        notice_center.request_open()
        return True
    except Exception:  # noqa: BLE001
        return False


def take_open_request():
    try:
        import notice_center

        return bool(notice_center.take_open_request())
    except Exception:  # noqa: BLE001
        return False


__all__ = ["TITLE", "TAB_NAMES", "NOTICE_TAG", "IMPORTANT_TAG", "NEW_TAG", "KEEP_LABEL", "EMPTY_ON", "EMPTY_NONE",
           "READING", "READ_FAIL", "VERSIONS", "FALLBACK_KIND", "GROUP_KINDS", "view", "blank_view",
           "notices_of", "new_ids", "has_important", "tab_of", "tab_names", "tab_label", "should_open",
           "count_text", "notice_tag", "notice_date", "empty_text", "changelog", "versions_text", "kind_of",
           "group_kind_name", "versions_rows", "notice_rows", "brand_text", "mark_log_seen", "set_closed",
           "request_open", "take_open_request"]

# ---------- Qt 那一半 ----------
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from qt_feedback import _Themed  # 主题那一套


class NoticeRow(QFrame):
    """公告列表里的一条（模板 51–59 行 `<li class="nc-notice">`）。重要公告那个 tag 换个颜色。"""

    def __init__(self, parent=None, tag="", is_new=False, date="", text="", link=""):
        QFrame.__init__(self, parent)
        self.setObjectName("evoNcNotice")
        self.setProperty("important", tag == IMPORTANT_TAG)
        box = QVBoxLayout(self)
        box.setContentsMargins(8, 6, 8, 6)
        box.setSpacing(3)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(6)
        self.tag = QLabel(tag)
        self.tag.setObjectName("evoNcNoticeTag")
        top.addWidget(self.tag)
        self.is_new = is_new
        self.badge = QLabel(NEW_TAG)
        self.badge.setObjectName("evoNcNew")
        top.addWidget(self.badge)
        self.badge.setVisible(bool(is_new))
        self.date = QLabel(date or "")
        self.date.setObjectName("evoNcDate")
        top.addWidget(self.date)
        self.date.setVisible(bool(date))
        top.addStretch(1)
        box.addLayout(top)
        self.text = QLabel(text)
        self.text.setObjectName("evoNcNoticeText")
        self.text.setWordWrap(True)
        box.addWidget(self.text)
        self.link = QLabel("详情 ↗" if link else "")
        self.link.setObjectName("evoNcLink")
        box.addWidget(self.link)
        self.link.setVisible(bool(link))

    def important(self):
        return self.tag.text() == IMPORTANT_TAG


#: 网页 `.nc { grid-template-columns: 196px minmax(0, 1fr) }`；`.nc-rail` 左右各 12 内边距
RAIL_W = 196
RAIL_INNER = RAIL_W - 24


class NoticeTab(QPushButton):
    """左栏那两个 tab（模板 15–24 行：一个 label + 后面那个数或「新」）。"""

    def __init__(self, parent=None, key="notice", label="", badge=""):
        QPushButton.__init__(self, parent)
        self.setObjectName("evoNcTab")
        self.setProperty("ncKey", key)
        self.setCheckable(True)
        self.setProperty("_evo_hand_cursor", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 7, 10, 7)
        row.setSpacing(6)
        self.name = QLabel(label)
        row.addWidget(self.name)
        row.addStretch(1)
        self.badge = QLabel(badge)
        self.badge.setObjectName("evoNcBadge")
        row.addWidget(self.badge)
        self.badge.setVisible(bool(badge))

    def set_badge(self, badge):
        """公告那一栏是那个数、日志那一栏是「新」（模板 18、23 行两种写法）。"""
        self.badge.setText(badge or "")
        self.badge.setVisible(bool(badge))
        return self

    def set_selected(self, on):
        #: ⚠ 第 239 轮：`_notice_center.html:131` `setAttribute("aria-selected")`
        #: ——网页选中那颗 QSS 高亮 + 读屏念「选定」。setChecked 对偶底色，
        #: 但 aria-selected 是**读屏状态**——补 accessibleDescription
        self.setChecked(bool(on))
        self.setAccessibleDescription("选定" if on else "")
        return self


class NoticeCenter(_Themed, QDialog):
    """整张卡片（模板 9–75 行）。

    ⚠ 第 394 轮复查：`_notice_center.html:16-45` 5 处 aria-hidden="true"——svg 图标 20/20/18
    （:16/:21/:31 那几颗标题/状态图标）+ nc-empty-icon 空态图标 28（:39/:45 空态那颗大图标）。
    壳里那批全是 QLabel 文字/手搓字形/装饰 QFrame——读屏只念 accessibleName（空态报那两句话、
    图标天然不念），装饰件不念（aria-hidden 等价，这条是复查）。
    图标天然不念），装饰件不念（aria-hidden 等价，这条是复查）。

    ⚠ 第 465 轮复查（P2 aria-label 面）：`_notice_center.html` 3 条 aria-label 壳侧对账——
    公告和更新日志（:9 → dialog 本体 setWindowTitle/accessibleName 顶着）· 公告和更新
    日志 tablist（:14 → NoticeTab :285 顶着）· 关闭（:30 → nc-x btn 顶着）——壳侧
    accessibleName/文字全顶着，读屏念名字（aria-label 等价）。
    """

    changed = Signal(str, object)   # 切栏 / 勾那个框
    # ⚠ 第 110 轮补：网页 `style_base.css:322`
    # `.dialog.nc-dialog { width: min(880px, calc(100vw - 48px)); height: min(600px, …) }`
    # —— 壳里写死 `resize(820, 560)`，比网页窄 60、矮 40（`tools/qt_dialogs.py` 量出来的）。
    # 高度那 600 也在 `showEvent` 那一档里兜（`_Themed.DIALOG_HEIGHT`），宽走 DIALOG_WIDTH
    DIALOG_WIDTH = 880
    DIALOG_HEIGHT = 600

    def __init__(self, parent=None, data=None, changelog_path=None):
        QDialog.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoNcDialog")
        self.setWindowTitle(TITLE)
        self.resize(880, 600)
        self._data = data or blank_view()
        self._log = None
        self._log_failed = False
        self._changelog_path = changelog_path
        self._was_closed = bool(self._data.get("closed"))
        self._told = {}

        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addLayout(self._rail())
        body.addLayout(self._main(), 1)
        box.addLayout(body, 1)
        box.addLayout(self._foot())
        # 建完就切一次栏，不然两个 tab 都没亮（第 29 轮踩过：NoticeTab 是 checkable，
        # 可 select() 只在点击时跑，刚建好谁都不亮）
        self.select(self._data.get("tab", "notice"))

    def _rail(self):
        #: ⚠ 第 278 轮：`_notice_center.html:14` nc-tabs `aria-orientation="vertical"`
        #: ——网页读屏念「公告和更新日志，竖向标签页」。壳里 tabs 是 VBox 竖排，
        #: 补 accessibleDescription 报方向
        """左栏：品牌 + 两个 tab（模板 12–25 行）。

        ⚠ 第 110 轮：网页 `style_base.css:325` `.nc { grid-template-columns: 196px minmax(0, 1fr) }`
        —— **左栏是写死 196 的**。壳里这个 VBox 没宽度，`QHBoxLayout` 把带 stretch 的那一列
        （右边正文）撑满，左栏只拿到最小宽 → 量出来 **48 像素**，
        `.nc-tab-label { white-space: nowrap }` 那一条又没做 → 「更新日志」竖着折成三行。
        """
        out = QVBoxLayout()
        out.setContentsMargins(14, 14, 10, 14)
        out.setSpacing(10)
        name, version = brand_text(self._data)
        self.brand = QLabel(name)
        self.brand.setObjectName("evoNcBrand")
        out.addWidget(self.brand)
        self.brand_version = QLabel(version)
        self.brand_version.setObjectName("evoNcVersion")
        out.addWidget(self.brand_version)
        self.tabs = {}
        counts = count_text(self._data)
        for key, label in tab_names():
            one = NoticeTab(None, key, label, counts[0] if key == "notice" else counts[1])
            one.clicked.connect(lambda _checked, k=key: self.select(k))
            #: ⚠ 第 287 轮：`_notice_center.html:15/:20` nc-t-notice/nc-t-log
            #: `aria-controls="nc-p-notice/nc-p-log"`——网页读屏念「控制 公告/更新日志」。
            #: 壳里 one 是 NoticeTab，补 accessibleDescription
            one.setAccessibleDescription("控制 " + ("公告" if key == "notice" else "更新日志"))
            #: ⚠ 第 366 轮复查：`_notice_center.html:35/:65` tabpanel tabindex="0"
            #: ——网页 tab panel 可聚焦（tabindex=0 进 Tab 序）。壳里 panel 是 QStackedWidget
            #: 页（setCurrentIndex 切），tab button 是 NoticeTab（setChecked 切）——
            #: tabindex 等价，壳侧 QStackedWidget 页天然可聚焦（252 已收，这条是复查）
            one.setMinimumWidth(RAIL_INNER)
            self.tabs[key] = one
            out.addWidget(one)
        self.brand.setMinimumWidth(RAIL_INNER)
        self.brand_version.setMinimumWidth(RAIL_INNER)
        out.addStretch(1)
        #: ⚠ 第 278 轮：`_notice_center.html:14` nc-tabs `aria-orientation="vertical"`
        #: ——网页读屏念「公告和更新日志，竖向标签页」。壳里 tabs 是 VBox 竖排，
        #: 补 accessibleDescription 报方向
        host = out.parentWidget()
        if host is not None:
            host.setAccessibleDescription("公告和更新日志，竖向标签页")
        return out

    def _main(self):
        """右栏：标题 + 关闭 + 两页正文（模板 27–68 行）。"""
        out = QVBoxLayout()
        out.setContentsMargins(18, 14, 18, 10)
        out.setSpacing(8)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel(tab_label(self._data.get("tab", "notice")))
        self.title.setObjectName("evoNcTitle")
        head.addWidget(self.title)
        head.addStretch(1)
        self.close_button = QPushButton("关闭")
        self.close_button.setObjectName("evoNcX")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.close_button.setProperty("_evo_hand_cursor", True)
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.clicked.connect(self.close)
        head.addWidget(self.close_button)
        out.addLayout(head)
        self.stack = QStackedWidget()
        self.stack.addWidget(self._notice_page())
        self.stack.addWidget(self._log_page())
        out.addWidget(self.stack, 1)
        return out

    def _open_settings(self):
        """`_notice_center.html:41` 那颗：去设置页的「更新」那一栏（`#h-update`）。

        走 `changed("settings-update", …)` 那一档 —— `NoticeCenter.changed` 是宿主接的
        那个口子（切栏 / 勾那个框都发它），宿主那侧 `show_page("settings")` + 滚到更新那一栏。"""
        self.changed.emit("settings-update", {"section": "update"})
        return "update"

    def _notice_page(self):
        """公告那一页（模板 34–63 行：空的话两句话 + 图标；有的话一个 ol）。"""
        page = QFrame()
        page.setObjectName("evoNcPage")
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        self.empty = QLabel(empty_text(self._data))
        self.empty.setObjectName("evoNcEmptyTitle")
        # ⚠ 第 110 轮：没有公告的时候 `self.list` 是隐藏的，`box.addWidget(self.list, 1)`
        # 那一格 stretch 归它 —— 于是这一行 QLabel 被拉到 **496 高**、字还居中
        # （量到 geometry (0,0,772,496)）。对齐钉在左上，高按 sizeHint
        self.empty.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        box.addWidget(self.empty, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.empty.setVisible(not notices_of(self._data))
        #: `:38-42` 那个空态底下那颗「去设置打开」（只有 `enabled is False` 那一档有）
        self.empty_btn = QPushButton(EMPTY_ON_BTN)
        self.empty_btn.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.empty_btn.setProperty("_evo_hand_cursor", True)
        self.empty_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.empty_btn.clicked.connect(self._open_settings)
        box.addWidget(self.empty_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.empty_btn.setVisible((self._data or {}).get("enabled") is False)
        self.list = QListWidget()
        self.list.setObjectName("evoNcList")
        self.list.setFrameShape(QFrame.Shape.NoFrame)
        self.list.setSpacing(6)
        self.list.setVisible(bool(notices_of(self._data)))
        box.addWidget(self.list, 1)
        self._fill_notices()
        return page

    def _log_page(self):
        """日志那一页（模板 65–67 行：先画「正在读取…」，第一次切过来才取）。"""
        page = QFrame()
        page.setObjectName("evoNcPage")
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        self.log_hint = QLabel("")
        self.log_hint.setObjectName("evoNcVersion")
        box.addWidget(self.log_hint)
        # **第 82 轮换的**：以前这里是个平铺的 `QListWidget`，一行「分类 + 前两条」。
        # `_notice_log.html` + `qt_notices_small.NoticeLog` 是**一个版本一块卡**（`VersionBlock`：
        # 版本号 + 日期 + 三个分类各一组），新的在上面 —— 换成它
        import qt_notices_small

        self.log = qt_notices_small.NoticeLog(page, log=[], version=self._data.get("version") or "")
        box.addWidget(self.log, 1)
        self.log_reading = QLabel(READING)
        self.log_reading.setObjectName("evoNcEmptyTitle")
        box.addWidget(self.log_reading)
        self.log_reading.setVisible(True)
        return page

    def _foot(self):
        """底下那一行（模板 69–72 行）。"""
        out = QHBoxLayout()
        out.setContentsMargins(18, 8, 18, 14)
        out.setSpacing(10)
        self.keep = QCheckBox(KEEP_LABEL)
        self.keep.setObjectName("evoNcKeep")
        self.keep.setChecked(bool(self._data.get("closed")))
        self.keep.toggled.connect(self._keep_changed)
        out.addWidget(self.keep)
        out.addStretch(1)
        self.ok = QPushButton("知道了")
        self.ok.setObjectName("evoNcOk")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.ok.setProperty("_evo_hand_cursor", True)
        self.ok.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ok.clicked.connect(self.close)
        out.addWidget(self.ok)
        return out

    # ---------- 状态 ----------
    def data(self):
        return self._data

    def set_data(self, data):
        self._data = data or blank_view()
        self._was_closed = bool(self._data.get("closed"))
        self._fill_notices()
        counts = count_text(self._data)
        self.tabs["notice"].set_badge(counts[0])
        self.tabs["log"].set_badge(counts[1])
        self.keep.setChecked(bool(self._data.get("closed")))
        self.empty.setText(empty_text(self._data))
        self.select(tab_of(self._data))  # 不是 data["tab"]：模板 105 行是算出来的（第 29 轮踩过）
        return self

    def _fill_notices(self):
        """模板 49–61 行那个 `<ol class="nc-list">`：一条一张卡（标签 + 新 + 日期一行、正文一行、链接一行）。"""
        data = self._data
        self.list.clear()
        for tag, is_new, date, text, link in notice_rows(data):
            item = QListWidgetItem(self.list)
            item.setData(Qt.ItemDataRole.UserRole, {"tag": tag, "new": is_new, "date": date,
                                                    "text": text, "link": link})
            item.setSizeHint(item.sizeHint())
            row = NoticeRow(self.list, tag, is_new, date, text, link)
            self.list.setItemWidget(item, row)
            item.setSizeHint(row.sizeHint())

    def active(self):
        return "log" if self.stack.currentIndex() else "notice"

    def select(self, key):
        """切栏（模板 110–122 行那个 select：aria-selected、hidden、标题、滚到顶、seen）。"""
        key = "log" if key == "log" else "notice"
        self.stack.setCurrentIndex(0 if key == "notice" else 1)
        for name, tab in self.tabs.items():
            tab.set_selected(name == key)
            #: ⚠ 第 245 轮：`_notice_center.html:15/:20` `aria-controls="nc-p-notice/nc-p-log"`
            #: ——网页 tab 按钮带 aria-controls（「控制哪块」），读屏念「控制公告/日志」。
            #: 壳里 set_selected 切 stack + setChecked 对偶，但 aria-controls 是
            #: **读屏态**——补 accessibleDescription
            #: ⚠ 第 296 轮：`_notice_center.html:131` JS setAttribute("aria-selected")
            #: ——网页读屏念「已选中」。壳里 set_selected 是视觉态，
            #: 补 accessibleDescription 报选中态
            tab.setAccessibleDescription(("控制公告" if name == "notice" else "控制更新日志")
                                          + ("，已选中" if name == key else ""))
        self.title.setText(tab_label(key))
        if key == "log":
            self.load_log()
        self.seen(key)
        self.changed.emit(key, {})
        return key

    def open_tab(self, key=None):
        """`open(dialog.dataset.tab)`（模板 132–137 行）。"""
        self.select(key or self._data.get("tab", "notice"))
        return self.active()

    # ---------- 更新日志 ----------
    def load_log(self):
        """第一次切到日志那一栏才取（模板 100–109 行）。"""
        if self._log is not None or self._log_failed:
            return self.log.count()
        self._log_failed = True
        versions = changelog(self._changelog_path)
        rows = versions_rows(versions)
        self.log.set_log(versions, self._data.get("version") or "")
        if rows:
            self.log_reading.setVisible(False)
            self.log.setVisible(True)
            self.log_hint.setText(versions_text(versions))
        else:
            self.log.setVisible(False)
            self.log_reading.setText(READ_FAIL)
        self._log = versions
        return self.log.count()

    def loaded(self):
        return self._log is not None

    # ---------- 看过没看过 ----------
    def seen(self, key):
        """模板 89–99 行那个 seen：一栏只发一次（`told`）。"""
        if self._told.get(key):
            return False
        self._told[key] = True
        if key == "log":
            mark_log_seen()
            self._told["log"] = True
        else:
            ids = new_ids(self._data)
            if ids:
                self._told["notices"] = ids
        self.changed.emit("seen", {"tab": key})
        return True

    def told(self):
        return dict(self._told)

    def _keep_changed(self, on):
        """勾那个框 → 关卡片时才发（模板 138–143 行在 close 里比 `wasClosed`）。"""
        self.changed.emit("keep", {"keep": bool(on)})
        return bool(on)

    def keep_changed(self):
        """关卡片时该不该发 `keep`（模板 138 行那个比较）。"""
        if self.keep.isChecked() != self._was_closed:
            self._was_closed = self.keep.isChecked()
            set_closed(self.keep.isChecked())
            self.changed.emit("closed", {"keep": self._was_closed})
            return True
        return False

    def closeEvent(self, event):
        self.keep_changed()
        QDialog.closeEvent(self, event)

    def apply_theme(self):
        colors = self.colors()
        self.brand.setStyleSheet(f"color: {colors['text']}; font-size: 13px; font-weight: 700;")
        self.brand_version.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 16px; font-weight: 600;")
        for one in (self.empty, self.log_hint, self.log_reading):
            one.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        for tab in self.tabs.values():
            tab.setStyleSheet(f"color: {colors['text']}; font-size: 12px; text-align: left;")
        for index in range(self.list.count()):
            row = self.list.itemWidget(self.list.item(index))  # 只收一个参数（第 29 轮踩过）
            if row is None:
                continue
            row.tag.setStyleSheet(f"color: {colors['accent'] if row.important() else colors['muted']}; font-size: 11px;")
            row.text.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
            row.date.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
            row.link.setStyleSheet(f"color: {colors['accent']}; font-size: 11px;")
        return self


def open_notice_center(parent=None, data=None, changelog_path=None, key=None):
    """侧边栏那个铃铛 / 「查看公告」按钮点一下（模板 146–148 行 `[data-notice-center-open]`）。

    ⚠ `data` 缺省得自己 `view()` 一份：`NoticeCenter.__init__` 是 `data or blank_view()`，
    不传就是一份**空的** —— 公告列表、版本号、`closed` 全没，卡片开着一条公告都不显示。
    """
    dialog = NoticeCenter(parent, data if data is not None else view(), changelog_path)
    dialog.open_tab(key)
    dialog.apply_theme()
    if isinstance(parent, QWidget):
        dialog.show()
    return dialog


def attach_open(page, data=None, changelog_path=None):
    """塞进侧边栏那个铃铛（`qt_chrome`）：`page._notice_data = …`。

    没 `__dict__` 的宿主（探针里那个 `object()`）回 None——`setattr` 在 `__slots__` 那种身上会抛。"""
    if not hasattr(page, "__dict__"):
        return None
    page._notice_data = data or blank_view()
    page._notice_changelog = changelog_path
    return page


__all__ += ["NoticeTab", "NoticeCenter", "open_notice_center", "attach_open"]
