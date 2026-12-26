"""一键更新那一条（`panel/templates/_update.html` 那三个宏 + `updater.state()`）。

`_update.html` 149 行三个宏：`banner(offer, job)`（顶部提示条，`base.html:118` 调）、
`status(job)`（设置页「当前版本」下面那句）、`actions(job, newest)`（设置页右边那几颗）。
八个 phase：`manual`（只能去官网）/ `need_cdk`（选了国内渠道、还没填 CDK）/
`available`（可以点「立即更新」）/ `downloading`（`checking`：正在重新查最新版本；
`asking`：正在问 Mirror酱 要下载地址）/ `extracting` / `failed` / `ready`
（下载好了，`blocked` 是现在不能安装的原因）/ `installing`。

**第 114 轮才挂上**：`updater.py` 447 行、`update_check.py` 那套检查、
`panel_update.py` 那七个路由、设置页「检查更新」那一颗全在，可 `grep updater code/qt_*.py`
**只有两行注释** —— 壳里能查有没有新版本，**查完不能下载、不能安装、不能取消、不能重试**：

| 网页 | 壳里（第 114 轮以前） |
|---|---|
| `updater.state(offer)` 八个 phase | 没人问 |
| `banner()` 那条 `.banner-info.update-banner` | 没有 |
| `download_button` / `install_button` / `cancel_button` | 没有 |
| 「以后再说」（`updates.dismiss_update`） | 没有 |
| `updater.take_result()`「已更新到 x.y.z」那条 flash | 没有（`evo_app.py:1093` 那个 `just_updated` 只喂了 `installed.after_update`） |
| 下载/解压每半秒问一次进度、ready+blocked 每 2 秒问一次 | 没有 |

`data-update-poll` 那两个节拍见 `poll_ms()`。
"""

from qt_overview import _Themed

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

#: 下载、解压时多久问一次（`base.html` 那段脚本 `data-update-poll`）
POLL_MS = 500
#: `ready` + `blocked`：Apex 开着不能装，每 2 秒问一次、窗口重新聚焦时再问一次
READY_MS = 2000
#: 横幅里那个图标（`.banner-info svg { flex: none }`，`_update.html:64` 那个 `width="18" height="18"`）
ICON_PX = 18
BAR_H = 6

__all__ = ["POLL_MS", "READY_MS", "ICON_PX", "BAR_H", "PHASES", "current", "poll_ms",
           "progress_text", "headline", "plan", "status_lines", "settings_plan", "BUSY",
           "Progress", "UpdateBanner"]

#: `data-busy`：那颗按下去以后、页面还没回来之前换成的字（`_update.html:38` `data-busy="正在开始…"`、
#: `:43` `data-busy="正在准备安装…"`、`:146` 那颗「检查更新」是「正在检查…」）。
#: 网页那边是 `base.html` 那段脚本统一换的（`[data-busy]`），壳里 `updater.start_download`
#: 是**同步**返回的（后台线程去下），可那一下也得看得见按了哪颗
#: ⚠ 第 123 轮：`check` 那一支原来没有 —— `:44` 那行注释自己写着「`:146` 那颗「检查更新」是
#: 「正在检查…」」，可表里没这一格（`--min 4` 报的就是它）
BUSY = {"download": "正在开始…", "download-global": "正在开始…", "install": "正在准备安装…",
        "check": "正在检查…"}

#: `updater.state()` 那八个 phase
PHASES = ("manual", "need_cdk", "available", "downloading", "extracting", "failed", "ready", "installing")


def current(latest=None):
    """现在该显示什么（`updater.state(update_check.known_newer())`）。

    `panel_app.py:283` 那两行是同一个调用。没有新版本、读不出来都回 None。"""
    try:
        import updater
        import update_check

        offer = latest if latest is not None else update_check.known_newer()
        if not offer:
            return None
        return updater.state(offer)
    except Exception:  # noqa: BLE001 —— 没打包、没有 latest.json 都走这一支
        return None


def poll_ms(job):
    """`data-update-poll` 那个节拍：0.5 秒（下载、解压）/ 2 秒（下好了但 Apex 开着）/ None（不用问）。"""
    phase = str((job or {}).get("phase") or "")
    if phase in ("downloading", "extracting"):
        return POLL_MS
    if phase == "ready" and (job or {}).get("blocked"):
        return READY_MS
    return None


def progress_text(job):
    """进度那句（`_update.html:24` 那个 `data-progress-text`）。

    三种：正在查最新版本… / 正在向 Mirror酱 要下载地址… / `42% · 18.3 / 44.1 MB`。"""
    job = job or {}
    if job.get("checking"):
        return "正在查最新版本…"
    if job.get("asking"):
        return "正在向 Mirror酱 要下载地址…"
    done = job.get("done_mb")
    total = job.get("total_mb")
    if done is None or total is None:
        return f"{int(job.get('percent') or 0)}%"
    return f"{int(job.get('percent') or 0)}% · {done} / {total} MB"


def headline(job, version="", offer=None):
    """横幅左边那句（`_update.html:66-92` 那八个分支）。

    回 `(主句, 那句小提示, 是不是错误那句)`。小提示两种：`update-error`（没下载成功的原因）
    和 `update-hint`（现在不能安装的原因）。"""
    job = job or {}
    phase = str(job.get("phase") or "")
    new = str(job.get("version") or (offer or {}).get("version") or "")
    tip = ""
    err = False
    if phase == "manual":
        text = f"Evo 有新版本 {new}，你现在用的是 {version}"
    elif phase == "need_cdk":
        text = f"Evo 有新版本 {new}。你选的是国内渠道（Mirror酱），要先在设置页填 CDK"
    elif phase == "available":
        text = f"Evo 有新版本 {new}，你现在用的是 {version}"
    elif phase == "downloading":
        text = f"正在下载 Evo {new}"
    elif phase == "extracting":
        text = f"正在解压 Evo {new}…"
    elif phase == "failed":
        #: `:82` `没下载成功：<span class="update-error">{{ job.error }}</span>` —— 同一个
        #: `<span class="grow">` 里那个冒号
        text = f"Evo {new} 没下载成功："
        tip = str(job.get("error") or "")
        err = True
    elif phase == "ready":
        #: `:88-90` `已下载好{% if job.blocked %}<span class="update-hint">{{ job.blocked }}</span>{% endif %}`
        #: —— `.update-hint { display: block }`，**另起一行**（`style_settings.css:245`）
        text = f"Evo {new} 已下载好"
        tip = str(job.get("blocked") or "")
    elif phase == "installing":
        text = f"正在安装 Evo {new}：Evo 会关闭几秒钟，装好后自动重新打开"
    else:
        text = f"Evo 有新版本 {new}" if new else "Evo 有新版本"
    return text, tip, err


def plan(job):
    """横幅右边那几颗（`download_button` / `install_button` / `cancel_button` + 「以后再说」）。

    回 `[(键, 字, 是不是主按钮)]`。键给 `UpdateBanner.asked` 那个信号：
    `page`（去官网，`offer.page`）/ `settings`（设置页更新那一栏）/ `download` /
    `download-global`（这次用国际渠道，不改设置）/ `install` / `cancel` / `dismiss`。"""
    job = job or {}
    phase = str(job.get("phase") or "")
    out = []
    if phase == "manual":
        out.append(("page", "查看更新内容并下载 ↗", False))
    elif phase == "available":
        out.append(("settings", "更新内容", False))
        out.append(("download", "立即更新", True))
    elif phase == "need_cdk":
        out.append(("settings", "去填写", False))
        if job.get("global_ok"):
            out.append(("download-global", "这次用国际渠道下载", False))
    elif phase == "downloading":
        out.append(("cancel", "取消", False))
    elif phase == "failed":
        out.append(("download", "重试", False))
        if job.get("channel") == "cn" and job.get("global_ok"):
            out.append(("download-global", "这次改用国际渠道下载", False))
        out.append(("page", "去官网下载 ↗", False))
    elif phase == "ready":
        out.append(("install", "安装并重新启动", True))
    #: `:94` 那句 `{% if job.phase in ('manual','need_cdk','available','failed','ready') %}`
    if phase in ("manual", "need_cdk", "available", "failed", "ready"):
        out.append(("dismiss", "以后再说", False))
    return out


def status_lines(job):
    """设置页「当前版本」下面那句（`_update.html:105-127` 那个 `status` 宏）。

    回 `(那句, 红不红)`。五个 phase 有字、其余三个（manual / available / need_cdk 之外
    那些）没有 —— `need_cdk` 那句在 `:112`：「你选的是国内渠道（Mirror酱）：
    在上面填好 CDK 才能一键更新」；`ready` 那句 `:117` 尾巴上还有
    「**战绩数据不受影响**」（顶部那条横幅没有这半句）。"""
    job = job or {}
    phase = str(job.get("phase") or "")
    if phase == "downloading":
        #: `:108` `('正在下载…' if job.channel != 'cn' else '正在从 Mirror酱 下载…')`
        return ("正在从 Mirror酱 下载…" if job.get("channel") == "cn" else "正在下载…"), False
    if phase == "extracting":
        return "正在解压…", False
    if phase == "need_cdk":
        return "你选的是国内渠道（Mirror酱）：在上面填好 CDK 才能一键更新", False
    if phase == "failed":
        return f"没下载成功：{job.get('error') or ''}", True
    if phase == "ready":
        return ("已下载好，点「安装并重新启动」：Evo 会关闭几秒钟，装好后自动重新打开。"
                "战绩数据不受影响"), False
    if phase == "installing":
        return "正在安装：Evo 会关闭几秒钟，装好后自动重新打开", False
    return "", False


def settings_plan(job):
    """设置页「当前版本」右边那几颗（`_update.html:129-149` 那个 `actions` 宏）。

    和 `plan()`（顶部横幅那份）差三处：`manual` 是「去官网下载 ↗」（横幅那份是
    「查看更新内容并下载 ↗」）、`available` 那颗带体积（`:135` `立即更新 · 44 MB`，
    `size_mb` 没有时写「国内渠道」）、`failed` 的「重试」是主按钮。
    「检查更新」那颗**不在这里** —— 它是 `UPDATE_ROWS` 里那一行自带的。"""
    job = job or {}
    phase = str(job.get("phase") or "")
    if phase == "manual":
        return [("page", "去官网下载 ↗", True)]
    if phase == "available":
        size = job.get("size_mb")
        label = f"立即更新 · {size} MB" if size else "立即更新 · 国内渠道"
        return [("download", label, True)]
    if phase == "need_cdk":
        return ([("download-global", "这次用国际渠道下载", False)] if job.get("global_ok") else [])
    if phase == "downloading":
        return [("cancel", "取消", False)]
    if phase == "failed":
        out = [("download", "重试", True)]
        if job.get("channel") == "cn" and job.get("global_ok"):
            out.append(("download-global", "这次改用国际渠道下载", False))
        out.append(("page", "去官网下载 ↗", False))
        return out
    if phase == "ready":
        return [("install", "安装并重新启动", True)]
    return []


class Progress(_Themed, QWidget):
    """`.update-progress`：横条 + 那句 + 「备用线路」。

    网页是 `<div class="progress" role="progressbar" aria-valuemin/max/now>` 里面一个
    `.progress-bar`（`width: 42%`，`transition: width .45s linear`）；解压那一档是
    `.progress-busy`（`width: 35%` + `evo-busy` 那个来回走的动画）。
    壳里横条是两张 `QFrame`（底 + 那条），宽度按比例算 —— 动画不搬（`style_motion.css:70`
    关了「动画效果」本来就停在中间）。

    ⚠ 第 467 轮复查（P2 aria-label 面）：`_update.html` 2 条 aria-label 壳侧对账——
    下载进度（:20 → 壳侧横条 QFrame + QLabel 那句顶着）· 正在解压（:28 → 同格顶着）
    ——壳侧 accessibleName/文字全顶着，读屏念名字（aria-label 等价）。
    """

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoUpdateProgress")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(BAR_H)
        self._track = QFrame(self)
        self._track.setObjectName("evoProgressTrack")
        self._bar = QFrame(self._track)
        self._bar.setObjectName("evoProgressBar")
        self._percent = 0
        self._place()

    def resizeEvent(self, event):  # noqa: N802
        self._place()
        QWidget.resizeEvent(self, event)

    def _place(self):
        """那条按百分比摆（`_place` 单独一个方法：`set_percent` 和 `resizeEvent` 都要它）。"""
        width = max(0, int(self.width() * self._percent / 100.0))
        self._bar.setGeometry(0, 0, width, BAR_H)

    def set_percent(self, percent):
        self._percent = max(0, min(100, int(percent or 0)))
        #: ⚠ 第 248 轮：`_update.html:20` `role="progressbar" aria-valuenow`——网页
        #: 读屏念「进度条，42%」。壳里 Progress 是 QWidget 手搓横条，只画宽度——
        #: 补 accessibleDescription 报百分比
        #: ⚠ 第 309 轮：补「进度条」角色——网页 role="progressbar" 读屏念「进度条，42%」
        self.setAccessibleDescription(f"进度条，{self._percent}%")
        self._place()
        return self._percent

    def set_busy(self, on):
        """解压那一档（`.progress-busy`）：不知道还要多久，摆三分之一宽。"""
        if on:
            self._bar.setGeometry(0, 0, max(1, int(self.width() * 0.35)), BAR_H)
        else:
            self._place()
        return bool(on)


class UpdateBanner(_Themed, QFrame):
    """有新版本那一条（`base.html:118` `{{ upd.banner(update_offer, update_job) }}`）。

    网页 `.banner-info.update-banner`：一个 18×18 的圈加向上箭头 + `.grow` 文字 +
    进度 + 几颗按钮 + 「以后再说」。壳里一颗 `QFrame`：上排「圈 + 文字」下排「进度 + 按钮」
    （`.banner-info` 是 `flex-wrap: wrap`，摆不下就换行）。

    `asked` 那个信号带一个键（`plan()` 那七种），窗口那边接。

    ⚠ 第 427 轮复查：`_update.html:62` 1 处 aria-hidden="true"——横幅左边那个 18×18 的
    圈加向上箭头 svg。壳里那批是 QLabel setPixmap 顶着的图标（`self.icon`，`ICON_PX` 18）
    ——整条 role="status"/"alert" 报文字，图标天然不念（aria-hidden 等价，这条是复查）。
    """

    asked = Signal(str)

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoUpdateBanner")
        self.setProperty("evoUpdate", True)
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 8, 8, 8)
        box.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(12)
        self.icon = QLabel()
        self.icon.setObjectName("evoUpdateIcon")
        self.icon.setFixedSize(18, 18)
        top.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        self.text = QLabel("")
        self.text.setObjectName("evoUpdateText")
        self.text.setWordWrap(True)
        top.addWidget(self.text, 1)
        box.addLayout(top)

        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        self.progress = Progress()
        self.progress_label = QLabel("")
        self.progress_label.setObjectName("evoProgressText")
        self.progress_label.setVisible(False)
        bottom.addWidget(self.progress, 1)
        bottom.addWidget(self.progress_label, 0)
        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(8)
        bottom.addLayout(self.buttons)
        box.addLayout(bottom)
        self._box = box
        self._job = None
        self._result = None
        #: 主句存一份（`_show_tip` 拿它拼提示，不从 `text.text()` 拼 —— 那个已经拼过提示了）
        self._base = ""
        #: 按下去换过字那一颗（`_press` / `_unbusy`）
        self._busy = None

    # ---------- 数据 ----------
    def set_state(self, job, version="", offer=None, result=None):
        """摆一次。`job` 是 `updater.state()` 那一坨（None = 没有新版本）；
        `result` 是 `updater.take_result()`（刚一键更新过，`:74-80` 那两条 flash）。"""
        self._unbusy()
        self._job = job or None
        self._result = result or None
        if self._result:
            self._show_result()
            return self
        text, tip, err = headline(self._job, version, offer)
        self._base = text
        self.text.setText(text)
        #: ⚠ 第 294 轮：`_update.html:23` progress-text `role="status" aria-atomic="true"`
        #: ——网页读屏整块念。壳里 QLabel 变文字，补 accessibleDescription 同步
        self.text.setAccessibleDescription(text)
        phase = str((self._job or {}).get("phase") or "")
        self._show_tip(tip, err)
        self._show_progress(self._job, phase)
        self._show_buttons(plan(self._job))
        self._draw_icon()
        self.setVisible(True)
        return self

    def _show_result(self):
        """`base.html:74-80` 那两条 flash：`ok` →「已更新到 Evo x.y.z，祝你上分永不红buff。」；
        否则 →「x.y.z 没装上：<原因>。可以在"设置"页重试，或者去官网下载新版本。」"""
        got = self._result or {}
        version = str(got.get("version") or "")
        if got.get("ok"):
            self.text.setText(f"已更新到 Evo {version}，祝你上分永不红buff。")
        else:
            self.text.setText(f"Evo {version} 没装上：{got.get('error') or ''}。"
                              f"可以在「设置」页重试，或者去官网下载新版本。")
        self._base = self.text.text()
        self._show_buttons([])
        self.setVisible(True)
        return self

    def _show_tip(self, tip, err):
        """`update-error`（没下载成功的原因，红）和 `update-hint`（现在不能安装的原因）。

        拼在主句后面而不是另起一个 label：`.banner-info` 是 `flex-wrap` 的，
        网页那边也是同一个 `<span class="grow">` 里塞的（`:89` 那个 `update-hint`）。"""
        #: ⚠ 从 `self._base` 拼、**不从 `self.text.text()` 拼**：`set_state()` 每半秒来一次，
        #: 拿已经拼过的那句再拼一遍就成了「没下载成功：连接超时连接超时连接超时」
        base = str(self._base)
        if not tip:
            self.text.setText(base)
            return base
        #: 没下载成功那一种主句自带冒号（`没下载成功：<span class="update-error">`）；
        #: 别的那种 `.update-hint` 是 `display: block` → **另起一行**
        mark = "" if base.endswith("：") else "\n"
        self.text.setText(f"{base}{mark}{tip}")
        return tip

    def _show_progress(self, job, phase):
        """下载 → 真进度；解压 → `.progress-busy`；别的 phase 整块收起来。"""
        if phase == "downloading":
            self.progress.setVisible(True)
            self.progress.set_busy(False)
            self.progress.set_percent(int((job or {}).get("percent") or 0))
            self.progress_label.setText(progress_text(job))
            self.progress_label.setVisible(True)
            return
        if phase == "extracting":
            self.progress.setVisible(True)
            self.progress.set_busy(True)
            self.progress_label.setText("正在解压…")
            self.progress_label.setVisible(True)
            return
        self.progress.setVisible(False)
        self.progress_label.setVisible(False)
        #: ⚠ 那句也得清：不清的话下一个 phase 读 `text()` 还是上一次那句「正在解压…」
        self.progress_label.setText("")

    def _show_buttons(self, items):
        """右边那几颗。`.update-banner .btn { padding: 6px 14px }` —— 比页面上那颗矮一点。"""
        while self.buttons.count():
            item = self.buttons.takeAt(0)
            widget = item.widget()
            if widget is None:
                continue
            #: ⚠ 光 `deleteLater()` 删不掉：它发的是 `DeferredDelete`，
            #: `QApplication.processEvents()` 的 `AllEvents` **不含** `DeferredDeletion` ——
            #: 每半秒刷一次就攒一排（量出来第三次刷新有 16 颗按钮）。
            #: 先 `removeWidget` + `hide()`（不闪）再 `deleteLater()`
            self.buttons.removeWidget(widget)
            widget.setParent(None)
            widget.hide()
            widget.deleteLater()
        for key, label, primary in items or []:
            button = QPushButton(label)
            button.setObjectName("evoPrimary" if primary else "evoGhost")
            button.setProperty("evoBannerBtn", True)
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFixedHeight(30)
            #: `install_button`（`:47`）：`{% if job.blocked %}disabled aria-describedby=…{% endif %}`
            #: —— Apex 开着时变灰、原因写在旁边（`:90` 那个 `update-hint`），不只放在悬停提示里
            if key == "install" and (self._job or {}).get("blocked"):
                button.setEnabled(False)
            button.clicked.connect(lambda _c=False, which=key, btn=button: self._press(which, btn))
            self.buttons.addWidget(button)
        return len(items or [])

    def _press(self, key, button):
        """按下那一颗先换成 `BUSY` 那个字、再禁用（`:38` `data-busy="正在开始…"`）。

        网页那边是脚本统一换的；壳里 `start_download` 同步返回、后台线程去下，
        所以下一刷（半秒后）就把字换回来 —— `_unbusy()` 在 `set_state()` 开头调。"""
        #: ⚠ 第 124 轮：跟 `qt_rec_edit._busy_text()` / `qt_rec_settings._busy_press()` 收成一份
        #: （`qt_clips.press_busy()`，模板那边是 `base.html:603-611` 一段脚本统一换的三件事）。
        #: ⚠ 这一份是**第四档** `restore=False`：`start_download` 同步返回、后台线程去下，
        #: 换回字要等下一刷（`_unbusy()` 在 `set_state()` 开头）—— `finally` 立刻换回的话
        #: 那一排按钮在下载的整个过程里都写着「正在开始…」以外的字
        import qt_clips

        label = BUSY.get(key)
        if label:
            self._busy = (button, button.text())
            qt_clips.press_busy(button, label, lambda: self.asked.emit(key), restore=False)
            return key
        qt_clips.press_busy(button, label, lambda: self.asked.emit(key))
        return key

    def _unbusy(self):
        """换回来（下一刷开头）。按钮可能已经被 `_show_buttons()` 换掉了 —— 那就是回来了。"""
        got = getattr(self, "_busy", None)
        if not got:
            return
        button, label = got
        self._busy = None
        if button is not None:
            button.setText(label)
        return label

    def _draw_icon(self):
        """`:64` 那个 18×18 的圈 + 向上箭头（`<circle cx=12 cy=12 r=9>` +
        `<path d="M12 16 V8">` + `<path d="M8.5 11.5 L12 8 L15.5 11.5">`）。

        走 `qt_theme.svg_pixmap`（导航那 11 个图标同一条路：24×24 的 SVG 片段 + 字色 +
        目标尺寸），不用 `QPainter` 手画 —— 描边 2 像素、圆头圆角那一套它都带着。"""
        import qt_theme

        body = ('<circle cx="12" cy="12" r="9"></circle><path d="M12 16 V8"></path>'
                '<path d="M8.5 11.5 L12 8 L15.5 11.5"></path>')
        image = qt_theme.svg_pixmap(body, self.colors()["info_text"], ICON_PX)
        if image is not None and not image.isNull():
            self.icon.setPixmap(image)
        return self.icon

    # ---------- 主题 ----------
    def apply_theme(self):
        self._draw_icon()
        self.progress.apply_theme()
        return self

    # ---------- 读回来（测试用） ----------
    def phase(self):
        return str((self._job or {}).get("phase") or "")

    def button_labels(self):
        return [button.text() for button in self.findChildren(QPushButton) if button.property("evoBannerBtn")]

    def result_text(self):
        return self.text.text()