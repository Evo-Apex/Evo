"""工具页那一块（阶段 4 第 12 个模板，2026-12-18 第 19 轮）。

搬这四个：

    tools.html               34 行   工具页：四张卡（panel_tools.TOOLS）
    tools_apex_help.html     52 行   语音包与启动排查：四张说明卡（`where` 那几行来自 launch_options.WHERE）
    tools_launch.html        81 行   启动项：左边 4 组 19 项、右边拼好的一整行
    _tools_launch_mine.html 110 行   「自己配」那一栏
    _tools_launch_copy.html  30 行   「抄作业」那一栏（community.py，方案要先审后发）

网页那边启动项那一大块还有四个 `_tools_launch_*_script.html`（725 行 JS：点选、拼行、校验、抄作业、
投稿、读 Steam 的本机文件）和 `tools_launch_files.js`。壳里那些 JS 换成 Qt 控件本身，
所以只看三个模板 + `launch_options.py`（GROUPS / WHERE / CREDIT / entries / preview / export 全是纯的）。

数据从哪儿来：

- `panel_tools.TOOLS`：`(endpoint, 名字, 说明, 图标名)` 四条，图标是 tools.html 里那四个 SVG
- `launch_options.entries()`：19 项，每项 `(组 id, set id, dict)`；`set` 相同的互相替换
  （窗口模式三选一、配音四选一）；带 `fields` 的要填数字（锁帧、分辨率），填错不装进框、写明原因
- `launch_options.preview(item)`：把 `{fps}` 那种占位换成真数字
- `launch_options.WHERE`：右边「贴到哪儿」两行（Steam / EA App）
- `launch_options.CREDIT`：最下面那一行感谢

壳里多的一件事：**记在这台电脑上**（网页是 localStorage 的 evo-launch，下次打开还在）。
壳里写 `EVO_DATA_DIR/launch_pick.json`——`{"picked": [...], "values": {"fps": 240}}`，
存不进去也不影响用（下次从空的开始）。

选中的那一行怎么拼（网页 tools_launch_pick_script.html 那套）：

1. 按清单顺序（`entries()` 的顺序，不是点击顺序）挑出选中的项
2. 同一个 `set` 只留第一个选中的
3. 每项的 `args` 过一遍 `preview()`（占位换成填的数字）
4. 用空格连起来

运行：python tests/test_qt_tools.py
"""

from __future__ import annotations

import json

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

import launch_options
import panel_tools
import qt_theme
from qt_overview import _Themed

# ---------- 常量 ----------

# tools.html 里那四个图标（24×24 的 viewBox，线宽 2、圆头，和侧边栏一样）
TOOL_ICONS = {
    "launch": ('<rect x="3" y="4.5" width="18" height="15" rx="2"></rect>'
               '<path d="m7 9.5 3 2.5-3 2.5"></path><path d="M12.5 15h4"></path>'),
    "settings": ('<circle cx="12" cy="12" r="8"></circle><circle cx="12" cy="12" r="3"></circle>'
                 '<path d="M12 2v4m0 12v4M2 12h4m12 0h4"></path>'),
    "help": ('<path d="M3 14v-3a9 9 0 0 1 18 0v3m0 2v2a3 3 0 0 1-3 3h-3"></path>'
             '<rect x="3" y="12" width="4" height="6" rx="1.5"></rect>'
             '<rect x="17" y="12" width="4" height="6" rx="1.5"></rect>'),
    "calibrate": ('<path d="M8 3H5a2 2 0 0 0-2 2v3m13-5h3a2 2 0 0 1 2 2v3m0 8v3a2 2 0 0 1-2 2h-3m-8 0H5a2 2 0 0 1-2-2v-3"></path>'
                  '<circle cx="12" cy="12" r="3"></circle>'),
}
TOOL_TITLE = "工具"
TOOL_SUB = "打 Apex 用得上的小工具（长期更新中）"
#: `tools.html:15` 那个 `<p class="muted">` 的第二句（带一个链接）。壳里原来只搬了第一句 ——
#: 抓图上那张头卡空着一行高、后面半句「如果你也是创作者…」整句没了（第 56 类那一族）。
#: 富文本里的 `<a href>` 要 `TextBrowserInterActive` 才点得动，`setOpenExternalLinks` 才走默认处理
TOOL_SUB_MORE = (
    "如果你也是创作者，欢迎前往 "
    # `.text-link`（style_settings.css:242）是 `info-text` + 下划线 + 2px 偏移。
    # ⚠ 颜色走 `$info_text` 占位、`apply_theme()` 里按主题填 —— 富文本里的颜色 QSS 管不着：
    # 深色 `#8EC0FF`、浅色 `#1D4F99`（`style_base.css:58/75` 那两个 `info_text`）
    '<a href="https://github.com/Evo-Apex/Evo" style="color: $info_text; text-decoration: underline">'
    "https://github.com/Evo-Apex/Evo</a> 提出 PR！")


def tool_sub_html(link):
    """头卡那一行（标题下面那句 + 提 PR 的链接）。`link` 是主题里那个 `info_text`。"""
    return f"{TOOL_SUB}。{TOOL_SUB_MORE.replace('$info_text', str(link))}"
PICK_FILE = "launch_pick.json"
CARD_GAP = 16
#: 「抄作业」那一栏的三句话（问的时候、有方案的时候、空的）
#: `_tools_launch_copy.html:23` 那个 `#lo-state-text`「正在读取别的玩家分享的方案…」。
#: ⚠ 第 117 轮：壳里原来写的是「正在问社区…」—— 壳里自己编的一句（第 56 类）
COPY_ASKING = "正在读取别的玩家分享的方案…"
COPY_COUNT = "{count} 个方案 · 点「抄这一行」贴到剪贴板"
#: 交完一份方案以后那一栏写的两句话（没网、没登录、审没过都是前一句）
SHARE_DONE = "交上去了 · 共 {count} 项，审过以后大家就能抄"
SHARE_FAILED = "没交上去 · 检查一下登录，再试一次"

# 「设置没生效」那一段里，WHERE 每一项的写法（tools_apex_help.html 第 46 行）
WHERE_INTRO = "配置文件在这里："

__all__ = ["TOOL_ICONS", "TOOL_TITLE", "TOOL_SUB", "PICK_FILE", "CARD_GAP", "TOOL_TITLES", "tool_icon",
           "pick_path", "load_pick", "save_pick", "build_line", "ToolCard", "ToolsPage", "HelpSection",
           "ToolsHelpPage", "ToolsLaunchPage", "ToolsRoot"]


# ---------- 工具页 ----------

TOOL_TITLES = {
    "tools.launch": "启动项",
    "tools.apex_settings": "游戏设置方案",
    "tools.apex_help": "语音包与启动排查",
    "ui_calibration.page": "识别校准中心",
}


def tool_icon(name, color, size=22):
    """tools.html 那四个 SVG（内联在模板里的），用 qt_theme.svg_pixmap 转成图标。"""
    body = TOOL_ICONS.get(name) or TOOL_ICONS["launch"]
    return qt_theme.svg_pixmap(body, color, size, viewbox="0 0 24 24", stroke=2)


class ToolCard(_Themed, QFrame):
    """一张工具卡（`.card.tool-card`）：图标 + 名字 + 说明 + 右边一个箭头。

    ⚠ 第 404 轮复查：`tools.html:22-29` 2 处 aria-hidden="true"——tool-icon 工具图标（:22
    那张 22 像素剪影）+ tool-go 箭头（:29 右边那个 svg）。壳里那批是 icon_label QLabel
    setPixmap（tool_icon SourceIn 合成）+ 手搓箭头字形——图没 accessibleName 读屏天然
    不念（aria-hidden 等价，这条是复查）。
    """

    clicked = Signal(str)  # endpoint

    def __init__(self, endpoint, name, blurb, icon, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoToolCard")
        self.setProperty("card", True)
        self._endpoint = endpoint
        self._name = name
        self._blurb = blurb
        self._icon = icon
        box = QHBoxLayout(self)
        box.setContentsMargins(20, 18, 20, 18)
        box.setSpacing(14)
        self.icon_label = QLabel()
        self.icon_label.setObjectName("evoToolIcon")
        self.icon_label.setFixedSize(38, 38)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.icon_label)
        text = QVBoxLayout()
        text.setSpacing(4)
        self.name = QLabel(name)
        self.name.setObjectName("evoToolName")
        text.addWidget(self.name)
        self.blurb = QLabel(blurb)
        self.blurb.setObjectName("evoToolBlurb")
        self.blurb.setProperty("muted", True)
        self.blurb.setWordWrap(True)
        text.addWidget(self.blurb)
        wrap = QWidget()
        wrap.setObjectName("evoToolText")
        wrap.setLayout(text)
        box.addWidget(wrap, 1)
        self.arrow = QLabel("→")
        self.arrow.setObjectName("evoToolGo")
        self.arrow.setProperty("muted", True)
        box.addWidget(self.arrow)
        self.setProperty("_evo_hand_cursor", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # **整张卡是按钮，但它是个 QFrame** —— 光有 `mousePressEvent` 的话只有鼠标能按：
        # Tab 走不到（`focusPolicy` 默认 `NoFocus`）、读屏念不出（没 accessibleName）。
        # 网页那边 `.card.tool-card` 是 `<a href>`，天然有这三样。
        # （2026-12-21 第 64 轮：工具页四张卡是这一页**全部**入口，审计报「245 控件 33 可见
        # 0 按钮」就是因为 `findChildren(QAbstractButton)` 扫不到 QFrame；第 84 轮给
        # `qt_audit.scan_clickable()` 补了这一族 —— 认「自己定了 `clicked` 信号的 QWidget」，
        # `QPushButton2` 那种也算，工具页从「点 1 颗」变成 11 颗。）
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(name)
        self.setAccessibleDescription(blurb)
        self.setToolTip(blurb)

    def endpoint(self):
        return self._endpoint

    def mousePressEvent(self, _event):
        self.clicked.emit(self._endpoint)

    def keyPressEvent(self, event):
        """回车和空格跟鼠标点一下一样（Qt 的 QAbstractButton 就是这个约定）。"""
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit(self._endpoint)
            return
        QFrame.keyPressEvent(self, event)

    def apply_theme(self):
        colors = self.colors()
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 15px; font-weight: 600;")
        self.blurb.setStyleSheet(f"color: {colors['muted']}; font-size: 13px;")
        self.arrow.setStyleSheet(f"color: {colors['muted']}; font-size: 16px;")
        self.icon_label.setPixmap(tool_icon(self._icon, colors["text"]))


class ToolsPage(_Themed, QWidget):
    """工具页（`tools.html`）：上面一张标题卡，下面 2×2 的四张工具卡。"""

    tool_opened = Signal(str)  # endpoint

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoPage")
        self._tools = list(panel_tools.TOOLS)
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("evoScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        shell.addWidget(self.scroll)
        body = QWidget()
        body.setObjectName("evoToolsBody")
        self.scroll.setWidget(body)
        root = QVBoxLayout(body)
        root.setContentsMargins(qt_theme.CONTENT_PAD[0], qt_theme.CONTENT_PAD[1], qt_theme.CONTENT_PAD[1],
                                qt_theme.CONTENT_PAD[2])
        root.setSpacing(CARD_GAP)
        head = QFrame()
        head.setObjectName("evoToolsHead")
        head.setProperty("card", True)
        head_box = QVBoxLayout(head)
        head_box.setContentsMargins(24, 22, 24, 22)
        head_box.setSpacing(6)
        self.title = QLabel(TOOL_TITLE)
        self.title.setObjectName("evoToolsH1")
        head_box.addWidget(self.title)
        self.sub = QLabel(tool_sub_html("#8EC0FF"))
        self.sub.setObjectName("evoStatsNote")
        self.sub.setProperty("muted", True)
        self.sub.setWordWrap(True)
        self.sub.setTextFormat(Qt.TextFormat.RichText)
        self.sub.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextBrowserInteraction | Qt.TextInteractionFlag.TextSelectableByMouse)
        self.sub.setOpenExternalLinks(True)
        head_box.addWidget(self.sub)
        root.addWidget(head)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(CARD_GAP)
        self.cards = {}
        for index, (endpoint, name, blurb, icon) in enumerate(self._tools):
            card = ToolCard(endpoint, name, blurb, icon)
            card.clicked.connect(self.tool_opened.emit)
            grid.addWidget(card, index // 2, index % 2)
            self.cards[endpoint] = card
        row = QWidget()
        row.setLayout(grid)
        root.addWidget(row)
        root.addStretch(1)
        # apply_theme 里顺手设图标（ToolCard 的 pixmap 只有它自己会设）——qt_app 只在切主题时调，
        # 不在这儿调一次的话工具卡左边那格是空的
        self.apply_theme()

    def endpoints(self):
        return list(self.cards)

    def apply_theme(self):
        self.sub.setText(tool_sub_html(self.colors()["info_text"]))
        for card in self.cards.values():
            card.apply_theme()


# ---------- 语音包与启动排查 ----------

# tools_apex_help.html 里那四段（第 4 段的编号列表里插 WHERE 那两行）
HELP_BLOCKS = (
    ("Steam 语音包", (
        "在库里右键 Apex Legends，打开「属性 → 通用 → 语言」，选要下载的语言。",
        # ⚠ 模板第 15 行原文是「（比如日语是 `general_japanese` 开头的几个 `.mstr`）」，
        # 壳里以前自己改成「日语是 ja、英语是 en」—— 那是两个语言码，不是那批文件的前缀
        "下载完后，从「属性 → 已安装文件 → 浏览」打开游戏文件夹，把 audio\\ship 里对应语言的 .mstr 语音文件"
        "复制到别处备份（比如日语是 general_japanese 开头的几个 .mstr）。",
        "切回平时用的界面语言。切回语言后 Steam 会删掉刚下的语音文件，等 Steam 下载完再把备份的文件复制回 "
        "audio\\ship。",
        "在「启动项」里选对应的配音，复制到 Steam 的「启动选项」。",
    ), "游戏更新后如果进不了游戏，先删掉配音启动项，再按上面的步骤重新弄一遍。", None),
    ("EA App 语音包", (
        "通过 EA App 安装 Apex Legends 时，在安装界面选择要下载的语言。",
        "在「启动项」里选已安装的配音，复制到 EA App 的「高级启动选项」。",
    ), "从 Steam 安装的游戏用 Steam 管理。EA App 已有安装的语言选项因游戏而异，可查 EA 的语言设置帮助。",
     "EA App 帮助 ↗"),
    ("打不开游戏或进游戏就闪退", (
        "把原来的启动项复制到文本里留一份，再清空启动项，试一次默认启动。",
        "Steam 在「属性 → 已安装文件」验证游戏文件完整性。EA App 在游戏卡片的「管理」菜单里选「修复」。",
        "重启启动器后仍然打不开时，记下错误码，根据报错查 EA 的故障排查。",
    ), None, "EA 的 Apex 帮助 ↗"),
    ("设置没生效", (
        "核对当前启动平台和账号。",
    ), "同时出现两套分辨率、窗口或配音参数时，先保留一套再试。退出游戏后重新启动才能看出改动。",
     "打开启动项"),
)
HELP_LINKS = {
    "EA App 帮助 ↗": "https://help.ea.com/en/ea-app/",
    # ⚠ 模板第 41 行那颗按钮上写的是「EA 的 Apex 帮助 ↗」（不是「Apex 故障排查」）
    "EA 的 Apex 帮助 ↗": "https://help.ea.com/en/games/apex-legends/",
}


class HelpSection(_Themed, QFrame):
    """排查页那张卡（`.card.apex-tool-section`）：标题 + 编号列表 + 一句说明 + 一个链接。"""

    link_clicked = Signal(str)

    def __init__(self, title, steps, note=None, link=None, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoToolSection")
        self.setProperty("card", True)
        self._steps = list(steps)
        self._note = note
        self._link = link
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 20, 22, 20)
        box.setSpacing(10)
        self.title = QLabel(title)
        self.title.setObjectName("evoCardHead")
        box.addWidget(self.title)
        self.list = QLabel(self._text())
        self.list.setObjectName("evoToolSteps")
        self.list.setWordWrap(True)
        self.list.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(self.list)
        self.note = QLabel(note or "")
        self.note.setObjectName("evoStatsNote")
        self.note.setProperty("muted", True)
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        self.note.setVisible(bool(note))
        self.link = QPushButton(link or "")
        self.link.setObjectName("evoTextLink")
        self.link.setFlat(True)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.link.setProperty("_evo_hand_cursor", True)
        self.link.setCursor(Qt.CursorShape.PointingHandCursor)
        # 发的是**网址**不是按钮上那行字（`HELP_LINKS`）：以前 emit 的是 `link`，
        # 于是 `_open_url("EA App 帮助 ↗")` 把中文当地址交给 QDesktopServices
        self.link.clicked.connect(lambda _c=False: self.link_clicked.emit(HELP_LINKS.get(link or "", "")))
        box.addWidget(self.link, 0, Qt.AlignmentFlag.AlignLeft)
        self.link.setVisible(bool(link))

    def _text(self):
        where = list(launch_options.WHERE)
        lines = []
        for index, step in enumerate(self._steps, 1):
            lines.append(f"{index}. {step}")
            if step == "核对当前启动平台和账号。":
                lines.append(WHERE_INTRO)
                # ⚠ 模板第 46 行是 `<li>{{ path }}。</li>` —— **只渲染 path**，name 那半边
                # （「Steam」/「EA App」）是 `<li>` 前面那个 `name` 变量，模板压根没打出来。
                # 壳里以前写 `f"{name}：{path}"` 把 name 也带上了。照模板来。
                lines.extend(f"    {path}。" for _name, path in where)
        return "\n".join(lines)

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']};")
        self.list.setStyleSheet(f"color: {colors['text']}; font-size: 13px;")
        self.note.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")


class ToolsHelpPage(_Themed, QWidget):
    """语音包与启动排查（`tools_apex_help.html`）：2×2 四张说明卡。"""

    tool_opened = Signal(str)  # 「打开启动项」那个链接
    link_opened = Signal(str)  # 外部网址（用桌面服务打开）

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoPage")
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("evoScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        shell.addWidget(self.scroll)
        body = QWidget()
        body.setObjectName("evoToolsBody")
        self.scroll.setWidget(body)
        root = QVBoxLayout(body)
        root.setContentsMargins(qt_theme.CONTENT_PAD[0], qt_theme.CONTENT_PAD[1], qt_theme.CONTENT_PAD[1],
                                qt_theme.CONTENT_PAD[2])
        root.setSpacing(CARD_GAP)
        back = QPushButton("← 工具")
        back.setObjectName("evoGhost")
        back.setFlat(True)
        back.setProperty("_evo_hand_cursor", True)
        back.setCursor(Qt.CursorShape.PointingHandCursor)
        back.clicked.connect(lambda: self.tool_opened.emit("tools.page"))
        root.addWidget(back, 0, Qt.AlignmentFlag.AlignLeft)
        self.title = QLabel("语音包与启动排查")
        self.title.setObjectName("evoToolsH1")
        root.addWidget(self.title)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(CARD_GAP)
        self.sections = {}
        for index, (title, steps, note, link) in enumerate(HELP_BLOCKS):
            section = HelpSection(title, steps, note, link)
            if link in HELP_LINKS:  # 「打开启动项」那一格是页内跳转，不连外面
                section.link_clicked.connect(self.link_opened.emit)
            if link == "打开启动项":
                section.link_clicked.connect(lambda _url="": self.tool_opened.emit("tools.launch"))
            grid.addWidget(section, index // 2, index % 2)
            self.sections[title] = section
        row = QWidget()
        row.setLayout(grid)
        root.addWidget(row)
        root.addStretch(1)
        self.apply_theme()

    def apply_theme(self):
        for section in self.sections.values():
            section.apply_theme()


# ---------- 启动项：选了什么怎么拼、记在哪儿 ----------

def pick_path():
    """记在这台电脑上那个文件（网页是 localStorage 的 evo-launch）。"""
    try:
        import paths

        return paths.DATA_DIR / PICK_FILE
    except Exception:
        return None


def load_pick():
    """{"picked": [...], "values": {...}}；读不出来就当空的（下次从空的开始）。"""
    path = pick_path()
    if path is None or not path.is_file():
        return {"picked": [], "values": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"picked": [], "values": {}}
    if not isinstance(data, dict):
        return {"picked": [], "values": {}}
    picked = [str(x) for x in (data.get("picked") or []) if isinstance(x, (str, int))]
    values = data.get("values") if isinstance(data.get("values"), dict) else {}
    return {"picked": picked, "values": {str(k): v for k, v in values.items()}}


def save_pick(picked, values):
    """存不进去也不影响用（返回 False，页面照常用）。"""
    path = pick_path()
    if path is None:
        return False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"picked": list(picked), "values": dict(values)}, ensure_ascii=False),
                        encoding="utf-8")
        return True
    except Exception:
        return False


def build_line(picked, values, entries=None):
    """拼好的一整行。

    规则（网页 tools_launch_pick_script.html 那套）：按**清单顺序**（不是点击顺序）、同一个 set 只留第一个、
    每项的 args 过一遍 preview（`{fps}` 换成填的数字）。
    数字填错的项跳过（`values` 里没有它、或不在 min/max 里）。
    返回 (文本, 跳过的原因列表)。
    """
    entries = list(entries or launch_options.entries())
    seen = set()
    parts, skipped = [], []
    for group_id, set_id, item in entries:
        key = item["id"]
        if key not in picked:
            continue
        if set_id:
            if set_id in seen:
                skipped.append(f"{item['label']}：和前面那个「{set_id}」重复，只留一个")
                continue
            seen.add(set_id)
        text, why = _fill(item, values)
        if why:
            skipped.append(why)
            continue
        parts.append(text)
    return " ".join(parts), skipped


def _fill(item, values):
    """一项的 args 过一遍数字：占位全填上了就返回文本，缺一个或超范围就返回原因。"""
    fields = list(item.get("fields") or [])
    if not fields:
        return item.get("preview") or item.get("args") or "", ""
    args = item.get("args") or ""
    used = {}
    for field in fields:
        key = field["key"]
        raw = values.get(key)
        if raw is None:  # 没填过就用清单里的默认值（网页那边是 input 的 value 属性）
            raw = field.get("default")
        try:
            number = float(str(raw).strip())
        except (TypeError, ValueError):
            return "", f"{item['label']}：「{field['label']}」要填数字"
        low, high = field.get("min"), field.get("max")
        if low is not None and number < float(low):
            return "", f"{item['label']}：「{field['label']}」不能小于 {low}"
        if high is not None and number > float(high):
            return "", f"{item['label']}：「{field['label']}」不能大于 {high}"
        used[key] = int(number) if float(number).is_integer() else number
    out = args
    for key, number in used.items():
        out = out.replace("{" + key + "}", str(number))
    if launch_options.FIELD.search(out):
        return "", f"{item['label']}：还差一个数字"
    return out, ""


# ---------- 启动项：自己配那一栏 ----------


class ToolsLaunchPage(_Themed, QWidget):
    """启动项（`tools_launch.html`）那一层壳：← 工具 + 标题 + 那句「试验性功能」，
    下面整块是 `qt_launch.LaunchPage`。

    **第 82 轮换的**：以前这一层自己实现了一半 —— 四组 19 项、拼行、复制、`launch_pick.json`
    记在这台电脑上，`LoGroup` / `LoItem` / `LoBox` / `LoTick` 四个小件都是为它写的；
    但「抄作业」那一栏只有两个 tab 按钮（`pick_tab` 只 `setChecked`，点进去是空的），
    「分享我的方案」「投稿」两个弹窗、非官方那一栏都没有。

    `qt_launch.py` 是照着 `tools_launch.html` + `_tools_launch_copy.html` +
    `_tools_launch_dialogs.html` + `_tools_launch_tips_script.html` 写的**那一整页**
    （1281 行、9 个类，`launch_state` / `dump_state` 自己管存盘、`live_presets` / `live_tips`
    走 `community.py`），**全仓库除了它自己的测试没有一处 import**。所以这一层留壳，
    里面换成它 —— `Lo*` 那四个小件随之退休（下一个提交删）。"""

    tool_opened = Signal(str)

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoPage")
        self._entries = list(launch_options.entries())
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("evoScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        shell.addWidget(self.scroll)
        body = QWidget()
        body.setObjectName("evoToolsBody")
        self.scroll.setWidget(body)
        root = QVBoxLayout(body)
        root.setContentsMargins(qt_theme.CONTENT_PAD[0], qt_theme.CONTENT_PAD[1], qt_theme.CONTENT_PAD[1],
                                qt_theme.CONTENT_PAD[2])
        root.setSpacing(CARD_GAP)
        back = QPushButton("← 工具")
        back.setObjectName("evoGhost")
        back.setFlat(True)
        back.setProperty("_evo_hand_cursor", True)
        back.setCursor(Qt.CursorShape.PointingHandCursor)
        back.clicked.connect(lambda: self.tool_opened.emit("tools.page"))
        root.addWidget(back, 0, Qt.AlignmentFlag.AlignLeft)
        self.title = QLabel("启动项")
        self.title.setObjectName("evoToolsH1")
        root.addWidget(self.title)
        self.sub = QLabel("当前暂时是试验性功能！欢迎使用体验")
        self.sub.setObjectName("evoStatsNote")
        self.sub.setProperty("muted", True)
        root.addWidget(self.sub)
        # 整块换成 qt_launch 那一页
        import qt_launch

        #: 非官方那一栏（`_tools_launch_tips_script.html`）。`community.tips()` 要联网 ——
        #: ⚠ 第 115 轮：原来这儿是**同步问**（`self._tips = _launch.live_tips()`），
        #: `community._call` 是同步 HTTP，没网的时候整个窗口冻在那儿（`fill_copy()` 那个
        #: docstring 第 82 轮就写过一次同样的坑，那一支修了、这一支没修）。
        #: 改成先空着建、第一帧再问，`TipsList` 顶上那行状态就是 `:61` 那句
        self._tips = []
        self.page = qt_launch.attach_launch(self, groups=self._grouped(), tips=self._tips)
        QTimer.singleShot(0, self._fill_tips_now)
        self.page.asked_copy.connect(self.fill_copy)
        self.page.asked_share.connect(lambda: self._dialog(qt_launch.ShareDialog))
        self.page.asked_tip.connect(lambda: self._dialog(qt_launch.TipDialog))
        root.addWidget(self.page, 1)
        root.addWidget(_credit())
        self.page.apply_theme()

    def _grouped(self):
        """19 个三元组按组分好（组名从 `launch_options.GROUPS` 取）。"""
        names = {g["id"]: g["title"] for g in launch_options.GROUPS}
        out = []
        for group_id, _set_id, item in self._entries:
            for one in out:
                if one[0] == group_id:
                    one[2].append(item)
                    break
            else:
                out.append([group_id, names.get(group_id, group_id), [item]])
        return [tuple(one) for one in out]

    def fill_copy(self, _tab=None):
        """「抄作业」那一栏第一次打开才联网问（`qt_launch.live_presets()` → `community.presets()`）。

        ⚠ **摆一帧再问**：网页那边是 `fetch` 异步，壳里 `community._call` 是同步 HTTP ——
        直接问会把整窗冻住（探针里没网时就是卡在那儿，20 分钟不动）。先写「正在问…」
        画出去，下一帧再问（同 `qt_settings.reload_shots` 那个 `QTimer.singleShot(0)` 的做法）。
        方案先审后发，所以审过之前显示 `preset_name()` 自动起的名；点一行抄那一行。"""

        self.page.clear_copy()
        self.page.copy_state.setText(COPY_ASKING)
        QTimer.singleShot(0, self._fill_copy_now)
        return COPY_ASKING

    def _fill_tips_now(self):
        """第一帧再问「非官方」（`:52-70`）。`TipsList.state` 就是 `:61` 那句状态行。"""
        import qt_launch

        self.page.tips.set_loading(True)
        host = QApplication.instance()
        if host is not None:
            host.processEvents()
        try:
            self._tips = qt_launch.live_tips()
        except Exception:  # noqa: BLE001  没网、没登录都算空的
            self._tips = []
        self.page.tips.set_tips(self._tips, None)
        return self.page.tips.set_loading(False, "" if self._tips else "这一栏现在是空的")

    def _fill_copy_now(self):
        import qt_launch

        try:
            presets = qt_launch.live_presets()
        except Exception:  # noqa: BLE001  没网、没登录都算空的
            presets = []
        if not presets:
            self.page.copy_state.setText(qt_launch.part_desc(qt_launch.PART_EMPTY))
            return self.page.copy_state.text()
        approved = [one for one in presets if qt_launch.is_approved(one)] or presets
        for one in approved:
            self.page.add_copy_row(qt_launch.PresetRow(self.page, one, {}, self._use))
        self.page.copy_state.setText(COPY_COUNT.format(count=len(approved)))
        return len(approved)

    def _use(self, one):
        """点一行方案：抄那一行（`preset_line()` 拼成命令行贴到剪贴板）。"""
        import qt_launch

        text, _order = qt_launch.preset_line(one, self._entries)
        QApplication.clipboard().setText(text)
        self.page.copy_state.setText("已复制：" + text)
        return text

    def _dialog(self, kind):
        """分享 / 投稿那个弹窗（模态）。

        ⚠ **第 108 轮**：原来只有 `kind(self.page)` —— 那两个弹窗的构造签名是
        `ShareDialog(parent, items, signed_in, nickname, name_max, blocked)` 和
        `TipDialog(parent, signed_in, args_max, effect_max, effect_min, per)`，
        只给一个 parent → `items` 是空的、`signed_in` 恒为 True、昵称空串，
        于是「分享我的方案」永远停在 `empty` 那一 part（「一件都没选」），
        两个弹窗的 `submitted` 信号也没人接（第 103 类：链末端落在空壳上）。
        现在：勾选项 + 那几格数字喂进去、登录状态问 `community.mine()`、
        `submitted` 接上 `community.share()` / `community.submit_tip()`，
        交完重问一次非官方那一栏（方案先审后发、投稿也是，网页那边脚本就是这么刷的）"""
        import qt_launch

        page = getattr(self, "page", None)
        me = qt_launch.live_mine() or {}
        signed_in = bool(me.get("account"))
        if kind is qt_launch.ShareDialog:
            dialog = kind(page, items=self._share_items(), signed_in=signed_in,
                          nickname=str(me.get("account") or ""))
            dialog.submitted.connect(lambda payload: self._shared(page, payload))
        else:
            dialog = kind(page, signed_in=signed_in)
            dialog.submitted.connect(lambda payload: self._tip_submitted(page, payload))
        dialog.apply_theme()
        dialog.exec()
        dialog.deleteLater()
        return True

    def _share_items(self):
        """勾上的那几项 → `[{"id", "values"}]`（`community.share()` 要的那个形状，
        `values` 是那一行几格数字，`cmd_line()` 拿它拼 `+args`）"""
        out = []
        for one in getattr(self.page, "items", []) or []:
            if one.id() not in dict(self.page._chosen):
                continue
            out.append({"id": one.id(),
                        "values": {key: row.value() for key, row in one.fields.items() if str(row.value())}})
        return out

    def _shared(self, page, payload):
        """交上去一份方案。`community.share()` 回的是服务器那份（审过之前显示自动起的名）"""
        import qt_launch

        got = qt_launch.live_share(str(payload.get("name") or ""), payload.get("items") or [],
                                   bool(payload.get("signed")))
        if got is None:
            self.page.copy_state.setText(SHARE_FAILED)
            return None
        self.page.copy_state.setText(SHARE_DONE.format(count=len(payload.get("items") or [])))
        return got

    def _tip_submitted(self, page, payload):
        """投一条（先审后发）。交完重问非官方那一栏"""
        import qt_launch

        got = qt_launch.live_submit_tip(str(payload.get("args") or ""), str(payload.get("effect") or ""))
        if got is None:
            return None
        self.page.tips.set_tips(qt_launch.live_tips(force=True), None)
        return got

    def launch_body(self):
        return getattr(self, "page", None)

    def picked(self):
        return list(self.page.items) if self.page is not None else []

    def line(self):
        return self.page.command() if self.page is not None else ""

    def pick_tab(self, key):
        if self.page is not None:
            self.page.set_tab(key)

    def apply_theme(self):
        one = getattr(self, "page", None)
        if one is not None:
            one.apply_theme()


def _credit():
    """最下面那一行感谢（`.lo-credit`，用户定的：点名字打开他的 GitHub）。"""
    label = QLabel(f"启动项清单参考了 {launch_options.CREDIT['name']} 的整理")
    label.setObjectName("evoLoCredit")
    label.setProperty("muted", True)
    return label


# ---------- 最外面那一层 ----------


class CalibrationPage(_Themed, QStackedWidget):
    """识别校准中心的壳（第 23 轮）：把 `qt_calibration.CalibrationPage` 包一层塞进 ToolsRoot。

    ⚠ 基类原来是 `_Themed, QWidget`，`__init__` 里却调 `QStackedWidget.__init__(self, parent)`
    再用 `self.addWidget` —— 实例根本不是 QStackedWidget，`TypeError: descriptor '__init__'
    requires a ... QStackedWidget object but received a 'CalibrationPage'`。**这个壳从写下
    第一天起就跑不起来**（第 82 轮 `_build` 第一次真去实例化才炸出来）。"""

    def __init__(self, conn=None, parent=None):
        import qt_calibration

        QStackedWidget.__init__(self, parent)
        self.setObjectName("evoToolsCalibration")
        self._page = qt_calibration.CalibrationPage(conn, self)
        self.addWidget(self._page)

    def page(self):
        return self._page

    def apply_theme(self):
        one = getattr(self._page, "apply_theme", None)
        if one is not None:
            one()
        return self


class ApexSettingsPage(_Themed, QStackedWidget):
    """游戏设置方案的壳（第 22 轮）：把 `qt_apex_settings.ApexSettingsPage` 包一层塞进 ToolsRoot。

    ⚠ 和上面那个壳同一个毛病：基类写 `QWidget`、`__init__` 调 `QStackedWidget.__init__`。"""

    def __init__(self, parent=None):
        import qt_apex_settings

        QStackedWidget.__init__(self, parent)
        self.setObjectName("evoToolsApexSettings")
        self._page = qt_apex_settings.ApexSettingsPage(self)
        self.addWidget(self._page)

    def page(self):
        return self._page

    def apply_theme(self):
        one = getattr(self._page, "apply_theme", None)
        if one is not None:
            one()
        return self


class ToolsRoot(QStackedWidget):
    """工具那一块最外面一层：工具页 / 启动项 / 排查（网页是三个网址）。

    第 20 轮补「游戏设置方案」（tools_apex_settings.html 98 行）和「识别校准中心」
    （tools_ui_calibration.html 246 行，panel_ui_calibration 714 行蓝图）。"""

    tool_opened = Signal(str)

    #: 第一次点才建的那两个壳（各自包里一整页，见 `_build`）
    LAZY = {"tools.apex_settings": "apex_settings", "ui_calibration.page": "calibration"}

    def __init__(self, parent=None, conn=None):
        QStackedWidget.__init__(self, parent)
        #: 校准中心要连库（框选的区域写回 config/）；`qt_app._make_page` 传进来
        self._conn = conn
        self._pages = {}
        self.page_tools = ToolsPage()
        self.page_launch = ToolsLaunchPage()
        self.page_help = ToolsHelpPage()
        for key, widget in (("tools.page", self.page_tools), ("tools.launch", self.page_launch),
                            ("tools.apex_help", self.page_help)):
            self.addWidget(widget)
            self._pages[key] = widget
        self.page_tools.tool_opened.connect(self.open_tool)
        self.page_launch.tool_opened.connect(self.open_tool)
        self.page_help.tool_opened.connect(self.open_tool)
        self.page_help.link_opened.connect(_open_url)
        self.setCurrentWidget(self.page_tools)

    def page_for(self, key):
        return self._pages.get(key)

    def open_tool(self, key):
        """点一张工具卡：认得的换层，那两个第一次点才建。

        **第 82 轮才接上**：`CalibrationPage`（:933）和 `ApexSettingsPage`（:947）两个壳第 22、23 轮
        就写好了，`__init__` 里只登记了 tools / launch / apex_help 三个 —— 点那两张工具卡
        `open_tool` 一直 `return False`，`qt_calibration` 和 `qt_apex_settings` 那 7 个类
        运行时零实例，「游戏设置方案」和「识别校准中心」两页谁也打不开。"""
        widget = self._pages.get(key)
        if widget is None:
            widget = self._build(key)
        if widget is None:
            return False
        self.setCurrentWidget(widget)
        return True

    def _build(self, key):
        """懒建那两个壳。键跟 `panel_tools.TOOLS` 那四项一致（:43-45）。"""
        which = self.LAZY.get(key)
        if which is None:
            return None
        if which == "apex_settings":
            widget = ApexSettingsPage(self)
        else:
            widget = CalibrationPage(self._conn, self)
        self.addWidget(widget)
        self._pages[key] = widget
        return widget

    def current_endpoint(self):
        for key, widget in self._pages.items():
            if widget is self.currentWidget():
                return key
        return "tools.page"


def _open_url(url):
    """外部网址用系统默认浏览器打开（网页那边是 target=_blank）。

    两个都在 QtGui —— QDesktopServices 在 QtCore 里没有（第 30 轮踩过一次，
    第 59 轮「真应用」审计又扫出来一次：写成了 from PySide6.QtCore import，
    工具页那个「在浏览器打开」一点就 ImportError）。"""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices

    QDesktopServices.openUrl(QUrl(url))
