# -*- coding: utf-8 -*-
"""账户页左栏最下面那块「微信小程序」（`_cloud.html` 256 行，第 34 轮，阶段 4 收尾）。

数据是 `cloud_sync.py` + 路由 `panel_cloud.py`（方案见 `docs/小程序.md`）。绑定以后每局战绩同步到云端，
在微信小程序里看。

- **没绑定**：说明 +「绑定微信」（对话框里显示二维码，5 分钟内有效，每 2 秒问一次绑定好了没有；绑好后问
  绑定前记录的局要不要也传，2026-10-24 用户决定要问）
- **绑定了**：绑定时间、上次同步、「立即同步」、「解绑…」（确认一次，**云端的数据一起删**——2026-11-11 用户
  决定，原来「只解绑、云端留着」的数据手机上看不到也删不掉）
- **看演示数据时不能绑定**（2026-12-01 以前在设置页「常规」下面，用户要求挪到账户页）

那个对话框有**四个 step**（`data-step`）：`qr` / `expired` / `old` / `done`，每步那组按钮不同
（`STEP_ACTIONS`）。两套说明（`data-howto`）：`wxcode` 是领到小程序码时用微信扫一扫，`qr` 是码池空了用
Evo 自己画的二维码、要在小程序里扫——**标题跟着码换**（模板 62–63 行，2026-12-01 反馈版 #32：原来一律写
「用微信扫码绑定」，玩家拿微信的扫一扫扫了自己画的二维码，打开的是官网的网址）。

第 34 轮的坑见 `docs/面板.md`「Qt 壳里的微信小程序那块」。
"""

# ---------- 一、那几个数 ----------
POLL_MS = 2000        # 模板 192 行：每 2 秒问一次绑定好了没有
EXPIRE_SECONDS = 300  # 5 分钟
REUSE_LEFT = 60       # 上一个绑定码还剩这么多秒以上，重新打开对话框时就用回它
MINI_NAME = "派圈助手"
CARD_TITLE = "微信小程序"
ANCHOR = "cloud"


# ---------- 二、view（panel_cloud.view 那份） ----------
def when(text):
    """`_when()`：「12-18 23:00」那种；空或读不出来回空。"""
    got = str(text or "").strip()
    if not got:
        return ""
    return got


def last_text(last):
    """模板 25 行那句（`panel_cloud.view` 里算的）：上次同步传了什么。"""
    got = last or {}
    at = when(got.get("at"))
    if got.get("ok"):
        parts = [f"{got['matches']} 局" if got.get("matches") else None,
                 f"{got['lobby']} 次大厅读数" if got.get("lobby") else None]
        got_text = "、".join(part for part in parts if part)
        return f"上次同步：{at}" + (f"，传了 {got_text}" if got_text else "，没有新的数据")
    return f"上次同步：{at}，没传上（{got.get('error')}），会自动再试"


def cloud_view(status=None, bound_text="", demo=False, mini_name=MINI_NAME):
    """`panel_cloud.view()` 压成一份 dict（`cloud_sync.status()` 那个 dict + 三个算出来的）。"""
    got = dict(status or {})
    last = got.get("last")
    return {"bound": bool(got.get("bound")), "bound_at": got.get("bound_at"),
            "bound_text": bound_text or when(got.get("bound_at")), "last": last,
            "last_text": got.get("last_text") or last_text(last),
            "last_failed": bool(last) and not last.get("ok"), "demo": bool(got.get("demo") or demo),
            "mini_name": mini_name,
            "old": got.get("old"), "old_count": int(got.get("old_count") or 0),
            "matches": got.get("matches"), "lobby": got.get("lobby")}


def name_text(view):
    """模板 13 行那句：绑定后，即可在微信小程序「派圈助手」上随时查看并且分享自己的战绩。"""
    return f"绑定后，即可在微信小程序「{(view or {}).get('mini_name') or MINI_NAME}」上随时查看并且分享自己的战绩"


def bound_name_text(view):
    """模板 24 行。"""
    got = view or {}
    return f"绑定于 {got.get('bound_text') or ''}。每局结束后自动同步，在小程序「{got.get('mini_name') or MINI_NAME}」里查看"


def demo_note():
    """模板 14 行：现在看的是演示数据，不能绑定。"""
    return "现在看的是演示数据，不能绑定"


def can_bind(view=None):
    """模板 17 行那个 disabled：看演示数据时不能绑定。"""
    return not bool((view or {}).get("demo"))


def ask_old(view=None):
    """模板 35 行那个条件：绑定时关掉了对话框、没回答 → 在这里接着问。"""
    got = view or {}
    return got.get("old") is None and bool(got.get("old_count"))


# ---------- 三、绑定对话框的四个 step ----------
STEP_QR = "qr"
STEP_EXPIRED = "expired"
STEP_OLD = "old"
STEP_DONE = "done"
STEPS = (STEP_QR, STEP_EXPIRED, STEP_OLD, STEP_DONE)
STEP_ACTIONS = {STEP_QR: [], STEP_EXPIRED: ["retry"], STEP_OLD: ["old-no", "old-yes"], STEP_DONE: ["done"]}
ACTION_TEXTS = {"retry": "重新获取", "old-no": "只传以后的", "old-yes": "也传上去", "done": "好的"}
ACTION_ORDER = ("retry", "old-no", "old-yes", "done")
CANCEL_TEXT = "取消"
STEP_OK_TEXT = "绑定成功"
EXPIRED_TEXT = "二维码过期了（5 分钟内有效）。点“重新获取”换一个。"
DONE_TEXT = "之后每局结束后会自动同步，在小程序「{mini}」里就能看到。"
#: ⚠ 第 118 轮照模板对：`_cloud.html:86` 那句尾巴是「以后也可以在账户页的**这一块**回答」
#: （壳里自己编了「这一栏」，第 56 类）。整句是一个字面量、中间没有 `qt_copy` 的分隔符，
#: 所以「以后也可以在账户页的这一块回答」那一整片才对得上
OLD_TEXT = ("绑定前记录的 {count} 局要不要也传上去？回答之前只传绑定以后的对局，"
            "以后也可以在账户页的这一块回答。")
QR_WAIT_TEXT = "正在生成二维码…"
COUNTDOWN_TAIL = " 内有效"
COUNTDOWN_HEAD = "等待扫码 · "


def step_names():
    return list(STEPS)


def step_actions(name):
    """模板 150–157 行那个 `step(name, actions)`：这一步显哪几个按钮。"""
    return list(STEP_ACTIONS.get(name, []))


def action_text(key):
    return ACTION_TEXTS.get(key, key)


def action_keys():
    return list(ACTION_ORDER)


def step_ok(name):
    return name in (STEP_OLD, STEP_DONE)


def countdown_text(seconds):
    """模板 78 行那个 `5:00`。"""
    left = max(0, int(seconds or 0))
    return f"{left // 60}:{left % 60:02d}"


def expired_text():
    return EXPIRED_TEXT


def done_text(view=None):
    return DONE_TEXT.format(mini=(view or {}).get("mini_name") or MINI_NAME)


def old_text(count):
    return OLD_TEXT.format(count=int(count or 0))


def countdown_label():
    return COUNTDOWN_HEAD + "{clock}" + COUNTDOWN_TAIL


# ---------- 四、两套说明（data-howto） ----------
#: ⚠ 第 118 轮：`:70` 那句最后那个 `“绑定”` 拆成第二个字面量 —— 模板那一片是
#: 「在打开的页面里点」（`“绑定”` 前面那个弯引号就是分界），壳里写成一整句的话
#: `shell_words()` 切出来是「在打开的页面里点“绑定”」，对不上
HOWTO_WXCODE = ("wxcode", ("打开微信，点右上角的“+”→“扫一扫”",
                           "扫上面的小程序码，在打开的页面里点" + "“绑定”"))
HOWTO_QR = ("qr", ("在微信里打开小程序「{mini}」", "在“我的”里点“扫码绑定”，扫上面的二维码"))
HOWTO_WARN = "这个码要在小程序里扫，微信的“扫一扫”扫不了"
HOWTO_KINDS = ("wxcode", "qr")
TITLE_WXCODE = "绑定微信"
TITLE_QR = "在「{mini}」里扫码绑定"


def howto_kind(has_image):
    """领到小程序码（image）时用 `wxcode`；码池空了用 Evo 自己画的（svg）时用 `qr`。"""
    return HOWTO_WXCODE[0] if has_image else HOWTO_QR[0]


def howto_lines(kind, view=None):
    got = (view or {}).get("mini_name") or MINI_NAME
    return [line.format(mini=got) for line in (HOWTO_WXCODE[1] if kind == HOWTO_WXCODE[0] else HOWTO_QR[1])]


def howto_warn(kind):
    """模板 76 行那句警告只有 `qr` 那套有。"""
    return HOWTO_WARN if kind == HOWTO_QR[0] else ""


def howto_of(view=None):
    """两套一起给（`data-howto` 那两组 `<ol>`）。"""
    out = {}
    for kind in HOWTO_KINDS:
        out[kind] = {"lines": howto_lines(kind, view), "warn": howto_warn(kind)}
    return out


def qr_title(kind, view=None):
    """模板 62–63 行那个反馈 #32：标题跟着码换。"""
    if kind == HOWTO_QR[0]:
        return TITLE_QR.format(mini=(view or {}).get("mini_name") or MINI_NAME)
    return TITLE_WXCODE


# ---------- 五、解绑确认框 ----------
UNBIND_TITLE = "解绑微信？"
UNBIND_DESC = ("解绑后 Evo 不再上传战绩，这台电脑已经传到云端的战绩会一起删掉，不能恢复。"
               "电脑上的战绩不受影响，重新绑定时可以再传上去。")
UNBIND_BUTTON = "解绑"
SYNC_TEXT = "立即同步"
#: ⚠ 第 153 轮：`_cloud.html` 那四个 form 的 `data-busy` 字（`:28` 同步 / `:43` 只传以后的 /
#: `:48` 也传上去 / `:107` 解绑框）。网页那边按下之后 `base.html:939-962` 那段脚本把按钮
#: 换成这句、禁掉、挂 `aria-busy`；壳里走 `qt_clips.press_busy()`（同一份实现，
#: `qt_rec_settings.py:1522` 那一族）。接线在 `qt_account` 那三个 handler 里
SYNC_BUSY = "正在同步…"
OLD_SAVE_BUSY = "正在保存…"
OLD_UPLOAD_BUSY = "正在上传…"
UNBIND_BUSY = "正在解绑…"


def unbind_texts():
    return {"title": UNBIND_TITLE, "desc": UNBIND_DESC, "button": UNBIND_BUTTON}


def check_result(got):
    """`/cloud/check` 那个回包 → 下一步（模板 170–193 行那个 `poll`）。"""
    result = dict(got or {})
    if not result.get("bound"):
        return {"step": None, "bound": False, "old_count": int(result.get("old_count") or 0), "error": ""}
    if result.get("old_count"):
        return {"step": STEP_OLD, "bound": True, "old_count": int(result["old_count"]), "error": ""}
    return {"step": STEP_DONE, "bound": True, "old_count": 0, "error": ""}


def bind_result(got):
    """`/cloud/bind` 那个回包 → `(kind, title, error)`。"""
    result = dict(got or {})
    if not result.get("ok"):
        return {"kind": "", "title": TITLE_WXCODE, "error": result.get("error") or "", "image": "", "svg": "",
                "code": "", "expires_in": 0}
    kind = howto_kind(bool(result.get("image")))
    return {"kind": kind, "title": qr_title(kind, {"mini_name": result.get("mini_name")}),
            "error": "", "image": result.get("image") or "", "svg": result.get("svg") or "",
            "code": result.get("code") or "", "expires_in": int(result.get("expires_in") or 0)}


def reusable(left, same_db=True, got=None):
    """`_bind_code()` 那个复用判断：同库未过期、剩得多于 `REUSE_LEFT` 就用回它。"""
    return bool(same_db and got is not None and int(left or 0) > REUSE_LEFT)


def bind_error_text(demo=False, message=""):
    """`/cloud/bind` 那两句 flash / error。"""
    return demo_note() if demo else (message or "")


# ---------- 六、真取 ----------
def _active_db(db_path=None):
    """`panel_cloud._db_path()` 那个（壳里没有 Flask 的请求上下文）。"""
    import storage

    raw = str(db_path or getattr(storage, "DB_PATH", "") or "")
    try:
        import account_store

        return str(account_store.active_db(raw or None))
    except Exception:  # noqa: BLE001
        return raw


def live_view(db_path=None):
    """`panel_cloud.view()` 那一路走到底。

    ⚠ **第 108 轮**：原来是 `import panel_cloud; return panel_cloud.view()` —— 而那个
    `view()` 第一句就是 `cloud_sync.status(_db_path())`，`_db_path()` 读的是
    `current_app.config["DB"]`。壳里没有 app context → `RuntimeError`，外面那个
    `except` 一口吞掉，于是**永远回下面那一份空 dict**：明明绑着也显示「绑定微信」、
    「上次同步」那一行永远空、演示数据那句提醒永远不露。
    现在照 `panel_cloud.view()` 的算法自己算一遍（`when` / `last_text` / `demo` 三样跟着）"""
    path = _active_db(db_path)
    try:
        import cloud_sync

        got = cloud_sync.status(path)
    except Exception:  # noqa: BLE001
        return {"bound": False, "bound_at": None, "bound_text": "", "last": None, "last_text": None,
                "last_failed": False, "demo": False, "mini_name": MINI_NAME, "old": None, "old_count": 0}
    last = got.get("last")
    last_text = None
    if last:
        if last.get("ok"):
            parts = [f"{last['matches']} 局" if last.get("matches") else None,
                     f"{last['lobby']} 次大厅读数" if last.get("lobby") else None]
            got_text = "、".join(part for part in parts if part)
            last_text = f"上次同步：{when(last.get('at'))}" + (f"，传了 {got_text}" if got_text else "，没有新的数据")
        else:
            last_text = f"上次同步：{when(last.get('at'))}，没传上（{last.get('error')}），会自动再试"
    try:
        import account_store

        demo = account_store.is_demo_db(path)
    except Exception:  # noqa: BLE001
        demo = False
    return {**got, "bound_text": when(got.get("bound_at")), "last_text": last_text,
            "last_failed": bool(last) and not last.get("ok"), "demo": bool(demo), "mini_name": mini_name()}


def status_of(db_path=None):
    try:
        import cloud_sync

        return cloud_sync.status(db_path)
    except Exception:  # noqa: BLE001
        return {}


def mini_name():
    try:
        import panel_cloud

        return panel_cloud.MINI_NAME
    except Exception:  # noqa: BLE001
        return MINI_NAME


def sync_now(db_path=None):
    """`/cloud/sync`：绑着就后台传一次。"""
    try:
        import cloud_sync

        if not cloud_sync.bound(db_path):
            return False
        cloud_sync.sync_in_background(db_path)
        return True
    except Exception:  # noqa: BLE001
        return False


def answer_old(upload, db_path=None):
    """`/cloud/old`。"""
    try:
        import cloud_sync

        cloud_sync.choose_old(bool(upload), db_path)
        cloud_sync.sync_in_background(db_path)
        return True
    except Exception:  # noqa: BLE001
        return False


def do_unbind(db_path=None):
    """`/cloud/unbind`。"""
    try:
        import cloud_sync

        cloud_sync.unbind(db_path)
        return True
    except Exception:  # noqa: BLE001
        return False


def check_bind(db_path=None):
    """`/cloud/check`。"""
    try:
        import cloud_sync

        return cloud_sync.check_bind(db_path)
    except Exception:  # noqa: BLE001
        return {"bound": False, "old_count": 0}


def start_bind(db_path=None):
    """`/cloud/bind`。

    ⚠ **第 108 轮**：`panel_cloud.bind()` 那个路由回的是 `{"ok": True, image, svg, code, expires_in}`，
    而 `bind_result()` 第一句就是 `if not result.get("ok")` —— `cloud_sync.start_bind()`
    直接给的那份**没有 `ok`**，于是壳里领到码也算失败：`kind` 空、二维码那一格
    永远是「正在生成二维码…」。"""
    try:
        import cloud_sync

        return {"ok": True, **cloud_sync.start_bind(db_path)}
    except Exception as exc:  # noqa: BLE001  连不上（没网、演示库）就是那一句 error
        return {"ok": False, "error": str(exc) or "要不到绑定码", "image": "", "svg": "", "code": "",
                "expires_in": 0}


def svg_pixmap(svg, size=232):
    """一整张 SVG → QPixmap（云端码池领空了以后 `qr.svg()` 画的那张二维码，37×37 那个 viewBox）。

    ⚠ 码池空的时候 `start_bind` 给的是 **svg** 不是 PNG（`image` 是 None），
    而 `feed_bind` 只认 `image` 那一支 → 白框里一直写着「正在生成二维码…」，
    玩家等五分钟也扫不着。`qt_theme.svg_pixmap()` 是图标那一支（currentColor 换色、留 12 像素间距），
    这一张是完整文档、自带 fill，所以单独画。"""
    from PySide6.QtGui import QPainter
    from PySide6.QtSvg import QSvgRenderer

    text = str(svg or "").strip()
    if not text:
        return None
    renderer = QSvgRenderer(QByteArray(text.encode("utf-8")))
    if not renderer.isValid():
        return None
    canvas = QPixmap(size, size)
    canvas.fill(QColor("#FFFFFF"))
    painter = QPainter(canvas)
    renderer.render(painter)
    painter.end()
    return canvas


__all__ = ["POLL_MS", "EXPIRE_SECONDS", "REUSE_LEFT", "MINI_NAME", "CARD_TITLE", "ANCHOR", "when", "last_text",
           "cloud_view", "name_text", "bound_name_text", "demo_note", "can_bind", "ask_old", "STEP_QR",
           "STEP_EXPIRED", "STEP_OLD", "STEP_DONE", "STEPS", "STEP_ACTIONS", "ACTION_TEXTS", "ACTION_ORDER",
           "CANCEL_TEXT", "STEP_OK_TEXT", "EXPIRED_TEXT", "DONE_TEXT", "OLD_TEXT", "QR_WAIT_TEXT",
           "COUNTDOWN_TAIL", "COUNTDOWN_HEAD", "step_names", "step_actions", "action_text", "action_keys",
           "step_ok", "countdown_text", "expired_text", "done_text", "old_text", "countdown_label", "HOWTO_WXCODE",
           "HOWTO_QR", "HOWTO_WARN", "HOWTO_KINDS", "TITLE_WXCODE", "TITLE_QR", "howto_kind", "howto_lines",
           "howto_warn", "howto_of", "qr_title", "UNBIND_TITLE", "UNBIND_DESC", "UNBIND_BUTTON", "SYNC_TEXT",
           "SYNC_BUSY", "OLD_SAVE_BUSY", "OLD_UPLOAD_BUSY", "UNBIND_BUSY",
           "unbind_texts", "check_result", "bind_result", "reusable", "bind_error_text", "live_view", "status_of",
           "mini_name", "sync_now", "answer_old", "do_unbind", "check_bind", "start_bind", "feed_check",
           "svg_pixmap"]

# ---------- Qt 那一半 ----------
from PySide6.QtCore import QByteArray, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
                               QWidget)

from qt_feedback import _Themed


class CloudCard(_Themed, QFrame):
    """模板 7–57 行那块卡：两态（没绑定 / 已绑定）+ 那个「绑定微信」按钮。

    ⚠ 第 421 轮复查：`_cloud.html:23-77` 2 处 aria-hidden="true"——cloud-on 已绑定圆点
    （:23 「已绑定微信」后面那个小绿点）+ cloud-pulse 脉冲（:77 绑定弹窗等扫码那页
    那个跳动的脉冲圈）。壳里那批是手搓圆点 QLabel/装饰字形 + 脉冲 QFrame 描边——
    读屏只念 accessibleName（那行报「已绑定微信」），装饰件天然不念（aria-hidden 等价）。
    """

    asked_bind = Signal()
    asked_sync = Signal()
    asked_unbind = Signal()
    answered = Signal(bool)   # 只传以后的 / 也传上去

    def __init__(self, parent=None, view=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoCloudCard")
        self._view = cloud_view(view)
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(6)
        title = QLabel(CARD_TITLE)
        title.setObjectName("evoCloudTitle")
        box.addWidget(title)
        # 没绑定那态
        self.guest = QWidget(self)
        gbox = QHBoxLayout(self.guest)
        gbox.setContentsMargins(0, 0, 0, 0)
        gbox.setSpacing(8)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(2)
        self.guest_name = QLabel("在手机上看战绩")
        self.guest_name.setObjectName("evoCloudName")
        text.addWidget(self.guest_name)
        self.guest_desc = QLabel(name_text(self._view))
        self.guest_desc.setObjectName("evoCloudDesc")
        self.guest_desc.setWordWrap(True)
        text.addWidget(self.guest_desc)
        self.guest_demo = QLabel(demo_note())
        self.guest_demo.setObjectName("evoCloudDesc")
        self.guest_demo.setWordWrap(True)
        text.addWidget(self.guest_demo)
        holder = QWidget(self.guest)
        holder.setLayout(text)
        gbox.addWidget(holder, 1)
        self.bind_button = QPushButton("绑定微信")
        self.bind_button.setObjectName("evoCloudBind")
        #: ⚠ 第 344 轮复查：`_cloud.html:17` cloud-bind-btn `aria-haspopup="dialog"`
        #: ——网页读屏念「弹出对话框」。壳里 bind_button 补 accessibleDescription
        #: （haspopup 等价，279-284 已收，这条是复查）
        self.bind_button.setAccessibleDescription("弹出绑定微信对话框")
        self.bind_button.clicked.connect(lambda: self.asked_bind.emit())
        gbox.addWidget(self.bind_button)
        box.addWidget(self.guest)
        # 已绑定那态
        self.host = QWidget(self)
        hbox = QVBoxLayout(self.host)
        hbox.setContentsMargins(0, 0, 0, 0)
        hbox.setSpacing(4)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        btext = QVBoxLayout()
        btext.setContentsMargins(0, 0, 0, 0)
        btext.setSpacing(2)
        self.host_name = QLabel("已绑定微信")
        self.host_name.setObjectName("evoCloudName")
        btext.addWidget(self.host_name)
        self.host_desc = QLabel(bound_name_text(self._view))
        self.host_desc.setObjectName("evoCloudDesc")
        self.host_desc.setWordWrap(True)
        btext.addWidget(self.host_desc)
        self.last = QLabel("")
        self.last.setObjectName("evoCloudLast")
        self.last.setWordWrap(True)
        btext.addWidget(self.last)
        bholder = QWidget(self.host)
        bholder.setLayout(btext)
        row.addWidget(bholder, 1)
        self.sync_button = QPushButton(SYNC_TEXT)
        self.sync_button.setObjectName("evoCloudSync")
        self.sync_button.clicked.connect(lambda: self.asked_sync.emit())
        row.addWidget(self.sync_button)
        self.unbind_button = QPushButton("解绑…")
        self.unbind_button.setObjectName("evoCloudUnbind")
        #: ⚠ 第 344 轮复查：`_cloud.html:32` cloud-unbind-btn `aria-haspopup="dialog"`
        #: ——网页读屏念「弹出对话框」。壳里 unbind_button 补 accessibleDescription
        #: （haspopup 等价，279-284 已收，这条是复查）
        self.unbind_button.setAccessibleDescription("弹出解绑确认对话框")
        self.unbind_button.clicked.connect(lambda: self.asked_unbind.emit())
        row.addWidget(self.unbind_button)
        hbox.addLayout(row)
        # 补问那块（模板 35–55 行）
        self.old_box = QWidget(self.host)
        obox = QHBoxLayout(self.old_box)
        obox.setContentsMargins(0, 4, 0, 0)
        obox.setSpacing(8)
        otext = QVBoxLayout()
        otext.setContentsMargins(0, 0, 0, 0)
        otext.setSpacing(2)
        self.old_name = QLabel("")
        self.old_name.setObjectName("evoCloudName")
        self.old_name.setWordWrap(True)
        otext.addWidget(self.old_name)
        self.old_desc = QLabel("回答之前只传绑定以后的对局")
        self.old_desc.setObjectName("evoCloudDesc")
        otext.addWidget(self.old_desc)
        oholder = QWidget(self.old_box)
        oholder.setLayout(otext)
        obox.addWidget(oholder, 1)
        self.old_no = QPushButton("只传以后的")
        self.old_no.setObjectName("evoCloudOldNo")
        self.old_no.clicked.connect(lambda: self.answer(False))
        obox.addWidget(self.old_no)
        self.old_yes = QPushButton("也传上去")
        self.old_yes.setObjectName("evoCloudOldYes")
        self.old_yes.clicked.connect(lambda: self.answer(True))
        obox.addWidget(self.old_yes)
        hbox.addWidget(self.old_box)
        box.addWidget(self.host)
        self.set_view(self._view)

    def view(self):
        return self._view

    def bound(self):
        return bool(self._view.get("bound"))

    def last_text(self):
        return self.last.text()

    def ask(self, upload=True):
        self.answered.emit(bool(upload))
        return self._view

    def answer(self, upload=True):
        self.answered.emit(bool(upload))
        return self._view

    def set_view(self, view=None):
        if view is not None:
            self._view = cloud_view(view)
        got = self._view
        bound = bool(got.get("bound"))
        self.guest.setVisible(not bound)
        self.host.setVisible(bound)
        if not bound:
            self.guest_desc.setText(name_text(got))
            self.guest_demo.setVisible(bool(got.get("demo")))
            self.bind_button.setEnabled(can_bind(got))
            return got
        self.host_desc.setText(bound_name_text(got))
        self.last.setText(got.get("last_text") or "")
        self.last.setVisible(bool(got.get("last_text")))
        self.last.setProperty("failed", bool(got.get("last_failed")))
        self.sync_button.setEnabled(True)
        self.old_box.setVisible(ask_old(got))
        self.old_name.setText(f"绑定前记录的 {got.get('old_count') or 0} 局要不要也传上去？")
        return got

    def apply_theme(self):
        colors = self.colors()
        self.title_label = self.findChild(QLabel, "evoCloudTitle")
        for name in ("evoCloudTitle", "evoCloudName"):
            for label in self.findChildren(QLabel):
                if label.objectName() == name:
                    label.setStyleSheet(f"color: {colors['text']}; font-size: 13px; font-weight: 600;")
        for label in self.findChildren(QLabel):
            if label.objectName() == "evoCloudDesc":
                label.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
            elif label.objectName() == "evoCloudLast":
                label.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


class BindDialog(_Themed, QDialog):
    """模板 60–101 行那个对话框：四个 step（qr / expired / old / done）+ 二维码 + 倒计时 + 两套说明 +
    警告 + 错误 + 四个按钮（每步显哪几个按 `step_actions`）。

    模板里那两个定时器（每 2 秒问一次绑定好了没有、每秒拨倒计时）在这里是两个 `QTimer`：`poll` 和 `tick`。
    offscreen 测试里不 `start()`，直接喂 `feed_bind()` / `feed_check()`。"""
    DIALOG_WIDTH = 420  # 网页 `.dialog` 那一档的宽

    def __init__(self, parent=None, view=None, image=None, svg="", error="", db_path=None):
        QDialog.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoCloudDialog")
        self.setWindowTitle("绑定微信")
        self._view = cloud_view(view)
        #: 传云端的哪一份库（`/cloud/check`、`/cloud/old` 都要它）。不给就 `cloud_sync._resolve_db()` 自己算
        self._db = str(db_path) if db_path else None
        #: 云端自己画的那张（PNG 的 base64）——`feed_bind` 之前先摆上，不然头一帧是「正在生成二维码…」
        self._svg = str(svg or "")
        self._step = STEP_QR
        self._kind = HOWTO_WXCODE[0]
        self._left = EXPIRE_SECONDS
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(8)
        self.title = QLabel(TITLE_WXCODE)
        self.title.setObjectName("evoCloudDialogTitle")
        box.addWidget(self.title)
        # 二维码那一步
        self.qr_box = QFrame(self)
        self.qr_box.setObjectName("evoCloudQr")
        qbox = QVBoxLayout(self.qr_box)
        qbox.setContentsMargins(8, 8, 8, 8)
        self.qr = QLabel(QR_WAIT_TEXT)
        self.qr.setObjectName("evoCloudQrImage")
        self.qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # ⚠ 第 108 轮：`.cloud-qr` 是 **232×232 白底那个方块**
        # （`style_settings.css:376`：`width: 232px; height: 232px; padding: 6px;
        # border-radius: 8px; background: #FFFFFF; box-shadow: 0 0 0 1px var(--border)`，
        # `align-self: center`）。壳里只写了 `setFixedHeight(180)`、宽一点不限 →
        # 整个对话框塌到标题那么宽（抓图 200×415），二维码那格挤成一条，
        # 「正在生成二维码…」折成两行还压着边
        self.qr.setFixedSize(232, 232)
        qbox.addWidget(self.qr, 0, Qt.AlignmentFlag.AlignHCenter)
        box.addWidget(self.qr_box)   # ⚠ 白框在说明**上面**（`_cloud.html:66` 那个 div 的顺序）
        self.howto_lines_labels = []
        for kind in HOWTO_KINDS:
            for line in howto_lines(kind, self._view):
                label = QLabel(line)
                label.setObjectName("evoCloudHowto")
                label.setWordWrap(True)
                label.setProperty("kind", kind)
                label.setVisible(kind == self._kind)
                # ⚠ 第 108 轮：`.cloud-howto` / `.cloud-warn` / `.cloud-wait` 是
                # `[data-step="qr"]` 的**直接孩子**（`_cloud.html:65-79`：div 里先是
                # `.cloud-qr` 那个 232×232 白框，然后才是 `<ol class="cloud-howto">`、
                # `<p class="cloud-warn">`、`<p class="cloud-wait">`），
                # 不在 `.cloud-qr` 里面。壳里三样都塞进了 `qr_box` →
                # 白框连着文字一起长高（232 那块加三行说明），网页那边是白框下面三行字
                box.addWidget(label)
                self.howto_lines_labels.append(label)
        self.warn = QLabel(howto_warn(self._kind))
        self.warn.setObjectName("evoCloudWarn")
        self.warn.setWordWrap(True)
        box.addWidget(self.warn)
        self.warn.setVisible(bool(howto_warn(self._kind)))
        self.wait = QLabel("")
        self.wait.setObjectName("evoCloudWait")
        box.addWidget(self.wait)
        self.wait.setVisible(False)
        # expired / old / done 那三步各一段话
        self.expired_text_label = QLabel(EXPIRED_TEXT)
        self.expired_text_label.setObjectName("evoCloudStep")
        self.expired_text_label.setWordWrap(True)
        box.addWidget(self.expired_text_label)
        self.expired_text_label.setVisible(False)
        self.old_text_label = QLabel("")
        self.old_text_label.setObjectName("evoCloudStep")
        self.old_text_label.setWordWrap(True)
        box.addWidget(self.old_text_label)
        self.old_text_label.setVisible(False)
        self.done_text_label = QLabel(done_text(self._view))
        self.done_text_label.setObjectName("evoCloudStep")
        self.done_text_label.setWordWrap(True)
        box.addWidget(self.done_text_label)
        self.done_text_label.setVisible(False)
        self.error = QLabel("")
        self.error.setObjectName("evoCloudError")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.error.setAccessibleName("云同步错误")
        box.addWidget(self.error)
        self.error.setVisible(False)
        self.status = QLabel("")
        self.status.setObjectName("evoCloudStatus")
        box.addWidget(self.status)
        # 五个按钮（取消 + 四个 action）
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        self.cancel_button = QPushButton(CANCEL_TEXT)
        self.cancel_button.setObjectName("evoCloudCancel")
        self.cancel_button.clicked.connect(self.close)
        row.addWidget(self.cancel_button)
        row.addStretch(1)
        self.actions = {}
        for key in ACTION_ORDER:
            button = QPushButton(action_text(key))
            button.setObjectName("evoCloudAction")
            button.clicked.connect(lambda _c=False, k=key: self.act(k))
            row.addWidget(button)
            self.actions[key] = button
        box.addLayout(row)
        self._tick = QTimer(self)
        self._tick.timeout.connect(self._on_tick)
        self._poll = QTimer(self)
        self._poll.setInterval(POLL_MS)
        self._poll.timeout.connect(self._on_poll)
        self.set_step(STEP_QR)
        if error:
            self.feed_error(error)
        return

    # ---------- 状态 ----------
    def step(self):
        return self._step

    def kind(self):
        return self._kind

    def left(self):
        return self._left

    def old_count(self):
        return int(self._view.get("old_count") or 0)

    def visible_actions(self):
        return [key for key, button in self.actions.items() if not button.isHidden()]

    def set_step(self, name):
        """模板 150–157 行那个 `step(name, actions)`。"""
        self._step = name if name in STEPS else STEP_QR
        want = set(STEP_ACTIONS.get(self._step, []))
        for key, button in self.actions.items():
            button.setVisible(key in want)
        self.qr_box.setVisible(self._step == STEP_QR)
        self.expired_text_label.setVisible(self._step == STEP_EXPIRED)
        self.old_text_label.setVisible(self._step == STEP_OLD)
        self.done_text_label.setVisible(self._step == STEP_DONE)
        self.wait.setVisible(self._step == STEP_QR and self._left > 0)
        if self._step == STEP_OLD:
            self.old_text_label.setText(old_text(self.old_count()))
        return self._step

    def act(self, key):
        if key == "retry":
            return self.start()
        if key in ("old-no", "old-yes"):
            return self.answer_with_error(key == "old-yes")
        if key == "done":
            return self.close()
        return None

    def answer(self, upload):
        """绑定前那几局要不要也传（模板 187 行那个 `answer`）。

        ⚠ **第 108 轮**：原来只写 `self._view["old"]` —— 一个没人读的内存字段，
        网页那边是 `POST /cloud/old`（`cloud_sync.choose_old()` + 立刻同步一遍）。"""
        self._view["old"] = bool(upload)
        #: ⚠ 第 413 轮（Relogys review 5057307419）：原来这儿丢掉 `answer_old()` 的
        #: 返回值、直接 `return bool(upload)`——点 `old-no`（upload=False）恒返回 False
        #: → `answer_with_error` 恒触发红字；`old-yes` 失败时反而返回 True 恒静默。
        #: 改成直接用 `answer_old()` 的返回值判断成败（True=传成功 / False=异常）。
        ok = answer_old(bool(upload), self._db)  # 模块级那个（同文件上面 279 行）
        return ok

    def answer_with_error(self, upload):
        """`answer()` 加一步：失败时错误进 old 那屏自己那条红字。

        ⚠ 第 230 轮：`_cloud.html:87` 那个 `#cloud-old-error`（`role="alert"` hidden）
        ——old 那屏答「只传以后的/也传上去」失败时，网页把错误写进 old 屏下面那条
        （跟二维码屏 `#cloud-error` 分开）；壳里原来 `answer()` 失败**静默**，
        这里补上。"""
        ok = self.answer(upload)
        if not ok:
            self.feed_error("没传上去，稍后再试。")
        return ok

    def say(self, text):
        self.status.setText(text or "")
        return text

    def feed_error(self, message):
        """`fail(message)`：模板 159 行那个。"""
        self.error.setText(message or "")
        self.error.setVisible(bool(message))
        return message

    def set_image(self, pixmap):
        """领到码了：画上去 + 换标题 + 换两套说明 + 起两个定时器。"""
        if pixmap is not None and not pixmap.isNull():
            self.qr.setPixmap(pixmap.scaled(180, 180, Qt.AspectRatioMode.KeepAspectRatio,
                                            Qt.TransformationMode.SmoothTransformation))
        self.set_step(STEP_QR)
        self.feed_error("")
        self.wait.setVisible(self._left > 0)
        return self._step

    def feed_bind(self, got):
        """`/cloud/bind` 那个回包。"""
        result = bind_result(got)
        self._kind = result["kind"]
        self.title.setText(result["title"])
        for label in self.howto_lines_labels:
            label.setVisible(label.property("kind") == self._kind)
        warn = howto_warn(self._kind)
        self.warn.setText(warn)
        self.warn.setVisible(bool(warn))
        if result["image"]:
            loaded = QPixmap()
            loaded.loadFromData(result["image"].encode("utf-8"))  # 认不出来就是 isNull，别 fromhex 炸（第 37 条坑）
            if not loaded.isNull():
                self.set_image(loaded)
        elif result["svg"]:
            # 码池领空了：Evo 自己画的那张（要在小程序里点「扫码绑定」扫）
            drawn = svg_pixmap(result["svg"])
            if drawn is not None:
                self.set_image(drawn)
        if result["error"]:
            self.set_step(STEP_QR)
            self.feed_error(result["error"])
            self.actions["retry"].setVisible(True)
        return result

    #: ⚠ 第 141 轮 ruff F811：原来这儿还有一份光转发的 `feed_check`，被下面 :840
    #: 那份带 STEP_OLD 判断的同名方法罩着——转发那份删掉（模块级的 `feed_check()` 还在）

    def start(self):
        self._left = EXPIRE_SECONDS
        self.set_step(STEP_QR)
        self.feed_error("")
        self._tick.start(1000)
        self._poll.start(POLL_MS)
        return self._step

    def stop(self):
        self._tick.stop()
        self._poll.stop()
        return False

    def _on_tick(self):
        self._left = max(0, self._left - 1)
        self.wait.setText(countdown_label().format(clock=countdown_text(self._left)))  # 模块级函数，不是方法
        if self._left <= 0:
            self.stop()
            self.set_step(STEP_EXPIRED)
        return self._left

    def _on_poll(self):
        """每 2 秒问一次绑定好了没有（模板里那个 `poll`，网页是 `POST /cloud/check`）。

        ⚠ **第 108 轮**：这个定时器第 37 轮就建了、`start()` 也 start 了，
        回调只有一句 `return self._left` —— 二维码举在那儿五分钟，绑没绑上都不问，
        绑好了也不切到「补问那几局」那一屏。

        同步问（网页也是同步）：`cloud_sync.check_bind()` 一次 HTTP，几十毫秒，
        只在二维码还在那一屏问（`_step == STEP_QR and _left > 0`），过期那屏 `_on_tick` 自己停掉。"""
        if self._step != STEP_QR or self._left <= 0:
            return self._left
        self._last = check_bind(self._db)
        if not self._last.get("bound"):
            return self._left
        self.stop()  # 绑上了：两个定时器都停，倒计时那行不再走
        result = feed_check(self, self._last)
        if self._step == STEP_OLD:
            self.old_text_label.setText(old_text(result.get("old_count") or 0))
        return self._step

    def feed_check(self, got):
        """单独喂一次 `/cloud/check` 的回包（`_on_poll` 和测试都用它）。"""
        result = feed_check(self, got)
        if self._step == STEP_OLD:
            self.old_text_label.setText(old_text(result.get("old_count") or 0))
        return result


def feed_check(card, got):
    """`BindDialog.feed_check` 的真身（模块级那份，测试里不用建对话框就能喂）。"""
    result = check_result(got)
    card._view["old_count"] = result["old_count"]
    if result["step"] is not None:
        card.set_step(result["step"])
    return result

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 15px; font-weight: 600;")
        for label in self.findChildren(QLabel):
            if label.objectName() == "evoCloudHowto":
                label.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
            elif label.objectName() == "evoCloudStep":
                label.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.warn.setStyleSheet(f"color: #c8a05a; font-size: 11px;")
        self.error.setStyleSheet(f"color: #d08a80; font-size: 11px;")
        return self


class UnbindDialog(_Themed, QDialog):
    DIALOG_WIDTH = 520  # 网页 `.dialog` 那一档的宽
    """模板 105–115 行那个确认框：确认一次，云端的数据一起删。"""

    confirmed = Signal()

    def __init__(self, parent=None):
        QDialog.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoCloudUnbindDialog")
        texts = unbind_texts()
        self.setWindowTitle(texts["title"])
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(8)
        self.title = QLabel(texts["title"])
        self.title.setObjectName("evoCloudDialogTitle")
        box.addWidget(self.title)
        self.desc = QLabel(texts["desc"])
        self.desc.setObjectName("evoCloudUnbindDesc")
        self.desc.setWordWrap(True)
        box.addWidget(self.desc)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_button = QPushButton(CANCEL_TEXT)
        self.cancel_button.setObjectName("evoCloudCancel")
        self.cancel_button.clicked.connect(self.close)
        row.addWidget(self.cancel_button)
        self.ok_button = QPushButton(texts["button"])
        self.ok_button.setObjectName("evoCloudUnbindOk")
        self.ok_button.clicked.connect(self.confirm)
        row.addWidget(self.ok_button)
        box.addLayout(row)
        return

    def texts(self):
        return unbind_texts()

    def confirm(self):
        self.confirmed.emit()
        return True

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 15px; font-weight: 600;")
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        return self


def open_bind(parent=None, view=None, image=None, svg="", error="", db_path=None):
    """「绑定微信」那个对话框。`svg` 是码池领空时 Evo 自己画的那张（没有 PNG 就画它）。"""
    dialog = BindDialog(parent, view, image, svg, error, db_path)
    dialog.resize(340, 420)
    dialog.show()
    if svg and not image:
        dialog.set_image(svg_pixmap(str(svg)))
    return dialog


def open_unbind(parent=None):
    dialog = UnbindDialog(parent)
    dialog.resize(380, 220)
    dialog.show()
    return dialog


def cloud_card(view=None):
    return CloudCard(view=view)


def attach_cloud(page, view=None):
    """塞进账户页左栏最下面那一块。"""
    card = CloudCard(page if isinstance(page, QWidget) else None, view)
    if isinstance(page, QWidget):
        page._cloud = card
    return card


__all__ += ["CloudCard", "BindDialog", "UnbindDialog", "open_bind", "open_unbind", "cloud_card", "attach_cloud"]
