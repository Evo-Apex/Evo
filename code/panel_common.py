"""Evo 窗口各个页面共用的小函数（2026-12-10 从 panel_app.py 拆出来；不注册路由，panel_app 和各个 panel_*.py 都可以直接导入）：
- 数据库连接（每次网页请求打开一次，panel_app 在请求结束时关掉）、数据库文件在哪
- 设置页"改了就存"的回法（autosave、setting_saved）、页面顶部的按钮点完跳回原来的页面（back_to_page）
- 多账号：现在看的是哪个账号（account_view）、账号的展示名
- 几个显示用的小函数（时间、正负号、文件大小、屏幕分辨率）和传奇头像
"""

import json
import pathlib
import re
import threading
from datetime import date, datetime, timedelta

import account_store
import app_settings
import calibration
import game_window
import nav as _nav
import storage
from paths import CONFIG_DIR, PANEL_DIR


#: 这七个是 flask 的（`:13` 那一行 `from flask import …`），第 118 轮改成**用到才 import**
#: （PEP 562 的模块级 `__getattr__`）。
#: ⚠ 为什么：`qt_bench` ③ 冷启动 1.257 s，`-X importtime` 量出来 `import qt_app` 931 ms 里
#: **384 ms 是 `panel_common` → flask → werkzeug + jinja2**（werkzeug.serving 99.7 + flask.app
#: 146 + flask.json 143.7 + flask.globals 137.3 + jinja2 46.5…）。而壳那边只要这个模块里的
#: 小函数（`signed` / `time_text` / `LEGEND_ICONS` / `size_text`），`qt_model.py:29` 一
#: `from panel_common import signed, time_text` 就把整个 flask 拉进启动路径 —— 原则 2「轻量」。
#: ⚠ 安全性：翻了一遍全部 `from panel_common import …`（`panel_app` + 11 个 `panel_*.py`），
#: **没有一个经这儿转手要 flask 那七个名字**（它们自己 import flask）。
#: 七个名字一个都没变：`panel_common.url_for(...)` 照旧走 `__getattr__`，第二次是普通全局查找。
_FLASK_NAMES = ("flash", "g", "jsonify", "redirect", "request", "session", "url_for")
#: ⚠ `panel_account` 也走这一档（第 118 轮）：它 `:17` 是 `from flask import Blueprint, …,
#: render_template, …` —— 一个货真价实的 flask 蓝图模块。上面那七个名字改懒以后
#: `importtime` 里 flask 从 384 ms 变 258 ms，**剩下的全是它拉进来的**（297 ms）。
#: 本模块只有两处用它（`:200` / `:240` 那个 `default_view_for()`），都在函数体里。
_LAZY_MODULES = ("panel_account",)


def __getattr__(name):
    """flask 那七个名字、和 `panel_account` 用到才 import（上面那一块）。别的不认。"""
    if name in _LAZY_MODULES:
        import importlib

        value = importlib.import_module(name)
        globals()[name] = value
        return value
    if name in _FLASK_NAMES:
        import flask

        value = getattr(flask, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# 侧边栏的导航：(页面, 显示名)。顺序也决定切换页面时，选中标签的底色从哪边滑过来。
# 2026-12-18 挪进 nav.py（Qt 壳只要这九项，不想为了读它把 flask 拉进启动路径）；这里再导出去一次，
# 老代码和测试里的 panel_common.NAV 照旧能用
NAV = _nav.NAV
# 页面上的按钮点完以后可以跳回去的页面：导航里的，加上不在导航里的赛季页
BACK_PAGES = tuple(endpoint for endpoint, _ in NAV) + ("seasons.page",)
# 多账号：账号的展示名存在设置里，按数据库文件名分开（演示数据不会串到正式数据）
ACCOUNT_DISPLAY_NAMES_KEY = "account_display_names"
ACCOUNT_DISPLAY_NAME_MAX = 32
app = None  # panel_app 设：面板的 Flask 应用（db_path 在网页请求以外也会用到，比如账户页的云备份、测试）


class Routes:
    """总览、战绩、数据页用的路由登记（2026-12-11 从 panel_app.py 拆到 panel_overview / panel_matches / panel_stats 等时加的）：
    写法和 Blueprint 一样（@routes.route、@routes.get、@routes.post、@routes.template_global()），但端点名不加前缀，
    模板里的 url_for("matches")、url_for("stats") 和以前一样。panel_app 里调 routes.register(app) 登记到应用上。"""

    def __init__(self):
        self.rules = []  # (网址, 函数, 参数)
        self.globals = []  # 模板里能直接用的函数

    def route(self, rule, **options):
        def add(func):
            self.rules.append((rule, func, options))
            return func
        return add

    def get(self, rule, **options):
        return self.route(rule, methods=["GET"], **options)

    def post(self, rule, **options):
        return self.route(rule, methods=["POST"], **options)

    def template_global(self):
        def add(func):
            self.globals.append(func)
            return func
        return add

    def register(self, flask_app):
        for rule, func, options in self.rules:
            flask_app.add_url_rule(rule, func.__name__, func, **options)
        for func in self.globals:
            flask_app.add_template_global(func)


# ---------- 数据库连接：每次网页请求打开一次，请求结束时关闭（panel_app.close_db） ----------

_CLEARED = set()  # 已经取消过旧的大厅校准待确认、补过段位的数据库（每个进程每个数据库只做一次）
_CLEARING = {}  # db_key -> threading.Event：同库并发首访时单飞，锁内仅纯内存操作禁 IO
_CLEARED_LOCK = threading.Lock()


def _ensure_calibrated(conn, db_key):
    while True:
        with _CLEARED_LOCK:
            if db_key in _CLEARED:
                return
            waiter = _CLEARING.get(db_key)
            if waiter is None:
                waiter = threading.Event()
                _CLEARING[db_key] = waiter
                owner = True
            else:
                owner = False
        if not owner:
            waiter.wait()
            continue
        ok = False
        try:
            calibration.clear_old_flags(conn)
            calibration.drop_misreads(conn)  # 以前读错的大厅读数（前后一样、夹在中间不一样的）：删掉
            calibration.fix_rps(conn)  # 以前的局：每一小段只缺一局 RP 的，按前后的段位补上、改过来（见 calibration.py）
            calibration.fill_ranks(conn)  # 以前没有段位的局：用前后的大厅、经验值页和各局 RP 补上
            ok = True
        finally:
            with _CLEARED_LOCK:
                if ok:
                    _CLEARED.add(db_key)
                _CLEARING.pop(db_key, None)
            waiter.set()
        return


def db():
    #: ⚠ flask 那几个名字第 118 轮挪到用到才 import（启动路径少 384 ms）。
    #: 模块**内部**的全局名字不走 PEP 562 那个 `__getattr__`，
    #: 所以函数体里再 import 一次（`NameError: name 'request' is not defined`）
    from flask import g

    if "db" not in g:
        target = db_path()
        db_key = target
        g.db = storage.connect(target)
        if db_key not in _CLEARED:  # 以前大厅校准对不上标的待确认：取消（现在战绩页显示校准行）
            _ensure_calibrated(g.db, db_key)
    return g.db


def db_path(conn=None):
    """返回当前请求实际使用的数据库绝对路径 跟随登录的 Evo 账户自动隔离。

    ⚠ `conn` 给壳里用（第 112 轮）：壳里没有应用上下文，两条路都抛（`"db_path" in g` 抛完
    退 `account_store.active_db(...)`，那条路里面还要 `current_app`）。给了连接就直接问它。"""
    #: ⚠ flask 那几个名字第 118 轮挪到用到才 import（启动路径少 384 ms）。
    #: 模块**内部**的全局名字不走 PEP 562 那个 `__getattr__`，
    #: 所以函数体里再 import 一次（`NameError: name 'request' is not defined`）
    from flask import g

    if conn is not None:
        row = conn.execute("PRAGMA database_list").fetchone()
        try:
            file_name = row["file"]
        except (TypeError, IndexError, KeyError):
            file_name = row[2] if len(row) > 2 else ""
        return pathlib.Path(file_name).resolve()
    try:
        if "db_path" in g:
            return g.db_path
    except RuntimeError:
        return _active_db()
    resolved = _active_db()
    g.db_path = resolved
    return resolved


def _active_db():
    """当前那个账号的库在哪（网页走 Flask 的 `app.config["DB"]`，**壳里走 `storage.DB_PATH`**）。

    ⚠ 第 118 轮抓出来的老 bug：原来 `db_path()` 里两条回落都写
    `account_store.active_db(app.config["DB"])`，而 `app` 是 `panel_app` 设的那个模块全局 ——
    壳里它是 **None**（`:36` 那个 `app = None`）。网页那边碰不到是因为「不在应用上下文里」
    这种情况只发生在壳里：`RuntimeError` 那一支回落以后紧接着又走同一句、再抛
    `AttributeError: 'NoneType' object has no attribute 'config'`。
    `qt_account._confirm_delete_acct()` → `set_account_display_name()` → `db_path()` 这条链上，
    第 118 轮把 flask 挪出启动路径以后才露出来（`run_all --quick` 红 36 组里的一组）"""
    config = app.config["DB"] if app is not None else storage.DB_PATH
    return account_store.active_db(config).resolve()


def is_demo_db():
    return account_store.is_demo_db(db_path())


# ---------- 设置页改了就存、按钮点完跳回原来的页面 ----------

def autosave():
    """设置页改了就存（2026-11-28 用户要的：去掉"保存"按钮）：页面脚本带 X-Evo-Fetch: 1 提交，回 JSON、不刷新页面，
    结果写在那一行下面（settings.html 的 data-autosave）。不带的（没开脚本）照旧提示 + 跳回设置页。"""
    #: ⚠ flask 那几个名字第 118 轮挪到用到才 import（启动路径少 384 ms）。
    #: 模块**内部**的全局名字不走 PEP 562 那个 `__getattr__`，
    #: 所以函数体里再 import 一次（`NameError: name 'request' is not defined`）
    from flask import request

    return request.headers.get("X-Evo-Fetch") == "1"


def setting_saved(text, error=False, anchor="", reload=False, page="settings.page", **extra):
    """一项设置存完（或没存上）：自动保存时回 {ok, text, reload}（reload：页面上别处也要跟着变，脚本重新打开这一页，
    结果照样写在那一行下面）；不然照旧把 text 放在页面最上面，跳回 page（默认设置页）的 anchor。"""
    #: ⚠ flask 那几个名字第 118 轮挪到用到才 import（启动路径少 384 ms）。
    #: 模块**内部**的全局名字不走 PEP 562 那个 `__getattr__`，
    #: 所以函数体里再 import 一次（`NameError: name 'request' is not defined`）
    from flask import flash, jsonify, redirect, url_for

    if autosave():
        return jsonify({"ok": not error, "text": text, "reload": reload, **extra}), (400 if error else 200)
    flash(text, "error" if error else "ok")
    return redirect(url_for(page) + anchor)


def switch_saved(text, on, error=False, redirect_to=None, **extra):
    """设置页开关无刷新保存时回 JSON 给顶部浮动 Toast 否则照旧 flash 并跳回原页"""
    #: ⚠ flask 那几个名字第 118 轮挪到用到才 import（启动路径少 384 ms）。
    #: 模块**内部**的全局名字不走 PEP 562 那个 `__getattr__`，
    #: 所以函数体里再 import 一次（`NameError: name 'flash' is not defined`）
    #: ⚠ 第 130 轮：这个函数是上游 #293 那批新加的（开关无刷新保存），合到 Qt 壳这一支的时候
    #: 上面那七个名字已经改懒了 → `tests/test_predator_line` 和 `test_floating_toast`
    #: 双双 `NameError: name 'flash' is not defined`（`/settings` 那一排开关全 500）
    from flask import flash, jsonify, redirect

    if autosave():
        return jsonify({"ok": not error, "text": text, "on": bool(on), **extra}), (400 if error else 200)
    flash(text, "error" if error else "ok")
    return redirect(redirect_to) if redirect_to is not None else back_to_page()


_WATCH_BACK_RE = re.compile(r"/esports/[A-Za-z0-9_-]{1,40}/watch")


def _safe_back_path(base):
    """仅允许跳回面板主页 电竞子页或合法观看页"""
    #: ⚠ `url_for` 第 118 轮挪到用到才 import 那一档——模块**内部**的全局名字不走
    #: PEP 562 那个 `__getattr__`，函数体里再 import 一次（同 `back_to_page()`，
    #: 不然 ruff F821、跑起来 NameError）
    from flask import url_for

    if not base or "\\" in base or ".." in base or base.startswith("//"):
        return False
    allowed = [url_for(endpoint) for endpoint in BACK_PAGES] + [
        url_for("esports.custom_watch"),
        url_for("esports.streamers"),
        url_for("esports.scrims"),
        url_for("esports.weekly"),
    ]
    return base in allowed or _WATCH_BACK_RE.fullmatch(base) is not None


def back_to_page():
    """页面顶部的提问、提示条上的按钮点完后，回到原来的页面。只允许跳回本面板的几个页面。"""
    #: ⚠ flask 那几个名字第 118 轮挪到用到才 import（启动路径少 384 ms）。
    #: 模块**内部**的全局名字不走 PEP 562 那个 `__getattr__`，
    #: 所以函数体里再 import 一次（`NameError: name 'request' is not defined`）
    from flask import redirect, request, url_for

    #: 上游 #293 那批加的两道闸：控制字符（换行/DEL 塞进 `next` 伪造跳转）和
    #: 白名单（`_safe_back_path()`，多认 esports 那几个 watch 页）
    raw = request.form.get("next", "")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        return redirect(url_for("overview"))
    base, _, query = raw.partition("?")
    if not _safe_back_path(base):
        return redirect(url_for("overview"))
    return redirect(base + ("?" + query if query else ""))


# ---------- 多账号 ----------

def selected_account_id(accounts, db_name):
    """纯内存计算当前请求选中的账号编号（与 account_view 同一口径，供缩略图路由零连库复用）。"""
    #: ⚠ `panel_account` 也是用到才 import 那一档（`:24` 那一行挪走的）——
    #: 模块**内部**的全局名字不走 PEP 562 那个 `__getattr__`（`NameError`）
    import panel_account

    #: ⚠ flask 那几个名字第 118 轮挪到用到才 import（启动路径少 384 ms）。
    #: 模块**内部**的全局名字不走 PEP 562 那个 `__getattr__`，
    #: 所以函数体里再 import 一次（`NameError: name 'request' is not defined`）
    from flask import session

    if len(accounts) < 2:
        return None
    choice = session.get("account")
    if choice is None:
        choice = panel_account.default_view_for(db_name)
    if choice == "all":
        return None
    current = next((a for a in accounts if a["id"] == choice), None) or max(accounts, key=lambda a: a["last"])
    return current["id"]


def db_name(conn=None):
    """`db_path().name`（那个库的文件名）——**壳里那一档**（第 112 轮，第 110 类那一族）。

    `db_path()` 两条路都要 Flask：`"db_path" in g` 抛完退 `account_store.active_db(...)`，
    那条路里面还有两处要应用上下文。壳里手上就是连接，从 `PRAGMA database_list` 上问。"""
    return db_path(conn).name


def account_view(conn=None):
    """现在看的是哪个账号（每次网页请求算一次）。返回字典：
    accounts（所有账号）、current（看的账号；None = 不分账号）、all（选了"全部账号"）、
    names（筛选对局用的玩家名；None = 不按账号筛选）。
    只有 1 个账号（或还没认出过玩家名）时不分账号，和以前一样显示全部（包括还没认出玩家名的局）。
    有 2 个以上时：这个窗口里选过就看选的那个；没选过（每次打开窗口）看最近玩过的账号——在小号上打完、打开 Evo 看到的就是小号。

    ⚠ 第 110 类（2026-12-22 第 112 轮）：这个函数里有三处要 Flask —— `g`（缓存 + `in g` 那一句自己就抛）、
    `session.get("account")`、`db()`。壳里没有应用上下文，`qt_detail.toggle_favorite()` →
    `panel_recordings.favorite_for_match()` → `_match_recordings()` → 这里 → **RuntimeError**，
    外面那个 bare except 吞掉 → 战绩页那颗收藏星星按下去什么都没发生
    （`qt_shots --nav --keys matches` 抓到整段栈）。`conn` 给壳里用（同 `panel_recordings._db`）；
    壳里没有 session，「这个窗口里选过」那一档走账户页的默认（`default_view_for`），
    窗口里换账号是 `qt_matches` 自己传进来的。"""
    #: ⚠ `panel_account` 也是用到才 import 那一档（`:24` 那一行挪走的）——
    #: 模块**内部**的全局名字不走 PEP 562 那个 `__getattr__`（`NameError`）
    import panel_account

    #: ⚠ flask 那几个名字第 118 轮挪到用到才 import（启动路径少 384 ms）。
    #: 模块**内部**的全局名字不走 PEP 562 那个 `__getattr__`，
    #: 所以函数体里再 import 一次（`NameError: name 'request' is not defined`）
    from flask import g, session

    from flask import has_app_context  # noqa: PLC0415

    live = has_app_context()
    if live and "account_view" in g:
        return g.account_view
    everyone = display_accounts(storage.accounts(conn if conn is not None else db()), conn)
    view = {"accounts": everyone, "current": None, "all": False, "names": None, "account_id": None}
    if len(everyone) >= 2:
        choice = session.get("account") if live else None
        name = db_name(conn)
        if choice is None:  # 这个窗口里还没选过：账户页"打开 Evo 时先看"（没设就是最近玩过的）
            choice = panel_account.default_view_for(name)
        if choice == "all":
            view["all"] = True
        else:
            target_id = selected_account_id(everyone, name)
            current = next((a for a in everyone if a["id"] == target_id), None)
            if current is not None:
                view.update(current=current, names=current["raw"], account_id=current["id"])
    if live:
        g.account_view = view
    return view


def match_visible(row):
    """按当前账号视图复核这局是否可见 与列表同一规则"""
    if row is None:
        return False
    acct_id = account_view()["account_id"]
    if acct_id is None:
        return True
    try:
        return "account_id" in row.keys() and row["account_id"] == acct_id
    except (TypeError, AttributeError):
        return False


def account_display_names(conn=None):
    """当前数据库的账号编号 → 自定义展示名。按数据库文件名分开，演示数据不会串到正式数据。"""
    all_names = app_settings.get(ACCOUNT_DISPLAY_NAMES_KEY, {})
    if not isinstance(all_names, dict):
        return {}
    names = all_names.get(db_name(conn), {})
    return names if isinstance(names, dict) else {}


def display_accounts(accounts, conn=None):
    """给账号加 display_name 多个未自定义展示名的同名账号附带平台标签便于区分。

    ⚠ `conn` 给壳里用（第 112 轮，第 110 类那一族）：`account_display_names()` 里面那句
    `db_path()` 要应用上下文 —— 壳里一路从 `qt_detail` 把连接递下来。"""
    custom = account_display_names(conn)
    base_labels = {a["id"]: custom.get(str(a["id"])) or a["name"] for a in accounts}
    counts = {}
    for label in base_labels.values():
        counts[label] = counts.get(label, 0) + 1
    label_platforms = {}
    for a in accounts:
        label = base_labels[a["id"]]
        for ident in a.get("identities") or ():
            label_platforms[(label, ident["platform"])] = label_platforms.get((label, ident["platform"]), 0) + 1
    out = []
    for a in accounts:
        label = base_labels[a["id"]]
        if counts[label] > 1 and str(a["id"]) not in custom:
            idents = a.get("identities") or []
            if idents:
                first = idents[0]
                if label_platforms.get((label, first["platform"]), 0) > 1:
                    label = f"{label}（{first['label']} · {first['short']}）"
                else:
                    label = f"{label}（{first['label']}）"
            else:
                label = f"{label}（#{a['id']}）"
        out.append({**a, "display_name": label})
    return out


def display_player_name(name, account_id=None):
    """一个识别名在界面上应显示的账号名 找不到所属账号时照原样显示"""
    if account_id is not None:
        for account in account_view()["accounts"]:
            if account["id"] == account_id:
                return account["display_name"]
    if not name:
        return name
    key = storage.name_key(name)
    for account in account_view()["accounts"]:
        if any(storage.name_key(raw) == key for raw in account["raw"]):
            return account["display_name"]
    return name


def set_account_display_name(account_id, name):
    """保存或清除当前数据库中一个账号的展示名；name 为空表示恢复识别名。"""
    all_names = app_settings.get(ACCOUNT_DISPLAY_NAMES_KEY, {})
    all_names = dict(all_names) if isinstance(all_names, dict) else {}
    db_names = all_names.get(db_path().name, {})
    db_names = dict(db_names) if isinstance(db_names, dict) else {}
    if name:
        db_names[str(account_id)] = name
    else:
        db_names.pop(str(account_id), None)
    if db_names:
        all_names[db_path().name] = db_names
    else:
        all_names.pop(db_path().name, None)
    app_settings.set_value(ACCOUNT_DISPLAY_NAMES_KEY, all_names)


# ---------- 显示用的小函数 ----------

def time_text(ended_at):
    if not ended_at:
        return "—"
    dt = datetime.strptime(ended_at, "%Y-%m-%d %H:%M:%S")
    if dt.date() == date.today():
        return f"今天 {dt:%H:%M}"
    if dt.date() == date.today() - timedelta(days=1):
        return f"昨天 {dt:%H:%M}"
    return f"{dt:%m-%d %H:%M}"


def signed(n):
    """RP 这类有正负的数：+28、−17（用真正的减号，和游戏里一样）。"""
    return f"+{n:,}" if n >= 0 else f"−{-n:,}"


def size_text(n):
    if n >= 1024 ** 3:
        return f"{n / 1024 ** 3:.1f} GB"
    if n >= 1024 ** 2:
        return f"{n / 1024 ** 2:.0f} MB"
    return f"{n / 1024:.0f} KB"


def screen_size():
    """主显示器的实际分辨率（优先使用设置页手动覆盖，否则读取硬件物理分辨率）。读不到返回 None。"""
    return game_window.effective_screen_size()


# ---- 传奇头像（战绩页、总览页）----

def load_legend_icons():
    """传奇头像：中文名 → static 里的图标（python tools/legend_icons.py 生成，文件名是 config/legends.json 的编号；
    许可各不相同，见 panel/static/legends/LICENSE.txt）。没有图标的传奇不在里面，面板上只显示名字。"""
    try:
        legends = json.loads((CONFIG_DIR / "legends.json").read_text(encoding="utf-8"))["legends"]
    except (OSError, ValueError, KeyError):
        return {}
    folder = PANEL_DIR / "static" / "legends"
    return {info["zh"]: f"legends/{key}.svg" for key, info in legends.items() if (folder / f"{key}.svg").is_file()}


LEGEND_ICONS = load_legend_icons()

# ---- 名字 → 编号：三段兜底（第 81 轮加）----
# `LEGEND_ICONS` 的键只有 config/legends.json 里那 28 个**官中名**，可 matches.legend 那一列存的东西
# 不止那 28 个。维护者本机的真库 19 个名字里 9 个查不到，分三类：
#
#   ① 英文原名       "Valkyrie"      —— 游戏是英文界面时旧版 Evo 存的就是原文
#   ② 旧译名 / 别字   血猎犬、邦加罗尔、生命线、华森
#   ③ 真没图          破坏者、幽灵、熔炉、淡粉水母（28 份素材里都没有，等新传奇加 assets/legends/）
#
# ①② 在这里兜住，③ 留给调用方画灰圆 + 首字。**只影响显示，不动 matches.legend 那一列** ——
# `server/stats/worker.js:423` 那句「Evo 认传奇是比头像，认出来发的都是这个名字」是新版的口径，
# 老库里的局一局不少，重命名数据不如查的时候兜一次。
#
# ⚠ 别名只写「素材里真有的编号」。以后新传奇上线，先 assets/legends/ 放图、config/legends.json 加一行、
# 跑 tools/legend_icons.py，别名才有地方指。
# 只写**真别名**：官中名（恶灵、直布罗陀、动力小子、侵蚀、疯玛吉、地平线、瓦尔基里……）本来就在
# LEGEND_ICONS 的键里，`legend_key` 第一段就认了，写进别名表是白写。
LEGEND_ALIASES = {
    "血猎犬": "bloodhound", "猎犬": "bloodhound", "寻血狗": "bloodhound",
    "邦加罗尔": "bangalore", "班伽罗尔": "bangalore",
    "生命线": "lifeline", "医疗兵": "lifeline",
    "华森": "wattson", "沃森": "wattson", "电女": "wattson",
    "探索者": "pathfinder",
    "毒气": "caustic", "毒气男": "caustic",
    "先觉": "seer",
}


def load_legend_index():
    """官中名 / 英文原名 / 别名 → config/legends.json 里的编号。"""
    try:
        legends = json.loads((CONFIG_DIR / "legends.json").read_text(encoding="utf-8"))["legends"]
    except (OSError, ValueError, KeyError):
        return {}, {}
    zh2key, en2key = {}, {}
    for key, info in legends.items():
        if isinstance(info, dict):
            if info.get("zh"):
                zh2key[info["zh"]] = key
            if info.get("en"):
                en2key[info["en"].lower()] = key
        else:
            zh2key[str(info)] = key
    return zh2key, en2key


_ZH2KEY, _EN2KEY = load_legend_index()


def legend_key(name):
    """一列 `legend` → config/legends.json 里的编号（认不出返回空串）。

    顺序：**官中名 → 别名表 → 英文原名**（不区分大小写、去掉空格和下划线）。
    """
    key = str(name or "").strip()
    if not key:
        return ""
    if key in LEGEND_ICONS and key in _ZH2KEY:
        return _ZH2KEY[key]
    hit = LEGEND_ALIASES.get(key)
    if hit and f"legends/{hit}.svg" in LEGEND_ICONS.values():
        return hit
    return _EN2KEY.get(key.lower().replace(" ", "").replace("_", ""), "")


def legend_icon(name):
    """一列 `legend` → `LEGEND_ICONS` 里那个相对路径（`legends/wraith.svg`），认不出返回空串。

    ⚠ 不能写成 `LEGEND_ICONS.get(name)` —— 那个键只有 28 个官中名，英文原名和旧译名全落空。
    """
    key = legend_key(name)
    return f"legends/{key}.svg" if key else ""
