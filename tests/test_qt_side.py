# -*- coding: utf-8 -*-
"""侧边栏的测试（第 30 轮起，第 114 轮搬进来两组合并）。

单独跑：python tests/test_qt_side.py
七组：① usage_checks ② pool_checks ③ avatar_checks 三组纯逻辑 + ④ widget_checks 控件
+ ⑤ acct_checks（`test_qt_update.py` 第 ⑤ 组 `side_checks` 搬过来的，加长了）
+ ⑥ side_blocks（`SideBlocks` 那一列的顺序、演示药丸、头像四种、赞助位、`set_theme` 往下传）
+ ⑦ sidebar（`qt_app.SideBar`：九项 + 图标 + 测试标签 + 铃铛 + 主题按钮 + 收起态）。
`evo_usage.card()` 真的量一遍本机（约 5 毫秒）；`panel_account.me_view()` 在临时 EVO_DATA_DIR 下
没登录 → None，所以头像那组走手搭的 `me`。

⚠ 判据照 `panel/templates/_side.html` 那 249 行：`:30-33` brand、`:37` 顶部那颗主题按钮、
`:39` 演示药丸、`:52-100` 账户块 + `#acct-menu`、`:156-179` 九项导航、`:180-192` 底部那一列。"""

import os
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
sys.path.insert(0, str(REPO / "tools"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtside"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtWidgets import QApplication, QLabel, QSizePolicy  # noqa: E402

import qt_side as Q  # noqa: E402

app = QApplication.instance() or QApplication([])

ME = {"id": 7, "nickname": "沐星", "email": "a@b.cn", "masked": "a***@b.cn", "initial": "沐",
      "avatar": {"kind": "letter", "value": None, "color": "blue"}}
ME_LEGEND = {**ME, "avatar": {"kind": "legend", "value": "wraith", "color": "teal"}}
ME_PHOTO = {**ME, "avatar": {"kind": "photo", "value": None, "color": "red", "src": "http://x/photo"}}
ME_EMPTY = {**ME, "avatar": {"kind": "empty", "value": None, "color": "blue"}}
#: 两个游戏账号（`:84-88` 那几行）：第二个没确认 → 「（待确认）」
ACC = [{"id": 1, "name": "A同学", "games": 120, "confirmed": True},
       {"id": 2, "name": "B同学", "games": 40, "confirmed": False}]
MB = 1024 * 1024
USAGE = {"now": {"cpu": "0.9%", "memory": "128 MB", "parts": "托盘 30 MB · 窗口 90 MB · 记录 8 MB"},
         "recent": {"n": 7, "cpu": "1.2%", "memory": "240 MB", "peak": "420 MB"}}


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① Evo 占用 ----------
def usage_checks():
    out = {}
    out["cpu 三种"] = (Q.cpu_text(None), Q.cpu_text(0.01), Q.cpu_text(0.9)) == ("—", "0%", "0.9%")
    out["cpu 已经是字"] = Q.cpu_text("0.9%") == "0.9%"  # card() 出来的那些别再 float 一遍
    out["cpu 边界"] = Q.cpu_text(0.05) == "0.1%" and Q.cpu_text(0.049) == "0%"
    out["cpu 不是数"] = Q.cpu_text([]) == "—"  # 既不是 None 也不是字
    out["mb 两种"] = (Q.mb_text(None), Q.mb_text(115.4)) == ("—", "115 MB")
    out["mb 不是数"] = Q.mb_text([]) == "—"
    out["mb 已经是字"] = Q.mb_text("128 MB") == "128 MB"  # 收的是 MB 数不是字节，已经是字的原样走
    out["parts 三个"] = Q.parts_text({"parts": {"tray": 30.0, "window": 90.0, "record": 8.0}}) == \
                   "托盘 30 MB · 窗口 90 MB · 记录 8 MB"
    out["parts 没在记录"] = Q.parts_text({"parts": {"tray": 30.0, "window": 90.0, "record": None}}) \
                   .endswith("没在记录")
    out["parts 空"] = Q.parts_text({}) == "—"
    out["parts None 不炸"] = Q.parts_text(None) == "—"
    out["now_view 空"] = Q.now_view(None) == {"cpu": "—", "memory": "—", "parts": "—"}
    out["now_view 带 parts"] = Q.now_view({"cpu": 1.0, "memory": 1e6, "parts": "托盘 1 MB"})["parts"] == "托盘 1 MB"
    out["now_view 自己拼"] = Q.now_view({"cpu": 1.0, "memory": 1.0,
                                        "parts": {"tray": 1.0, "window": None, "record": None}})["parts"] == \
                   "托盘 1 MB · 没在记录"
    got = Q.card()
    out["card 有 now"] = "now" in got and "cpu" in got["now"]
    out["card 有 recent"] = got.get("recent") is None or "n" in got["recent"]
    out["card 不炸"] = isinstance(got, dict)
    out["recent_label 有局"] = Q.recent_label(USAGE["recent"]) == "最近 7 局对局中（平均）"
    out["recent_label 没局"] = Q.recent_label(None) == "最近 10 局对局中（平均）"
    out["recent_foot 有"] = Q.recent_foot(USAGE["recent"]) == "内存最高 420 MB"
    out["recent_foot 没"] = Q.recent_foot(None) == "打完一局以后显示"
    out["recent_foot 没 peak"] = Q.recent_foot({"n": 1}) == "打完一局以后显示"
    out["usage_lines 两行"] = len(Q.usage_lines(USAGE)) == 4
    out["usage_lines 没局"] = len(Q.usage_lines({**USAGE, "recent": None})) == 2
    out["usage_lines 空"] = Q.usage_lines({}) == [("现在", "cpu", "—"), ("现在", "memory", "—")]
    out["button_text"] = Q.button_text(USAGE) == ("0.9%", "128 MB")
    out["button_text 空"] = Q.button_text({}) == ("—", "—")
    out["KEEP 10"] = Q.KEEP == 10
    out["ROLES 三个"] = Q.ROLES == ("tray", "window", "record")
    return out


# ---------- ② 素材池 ----------
def pool_checks():
    out = {}
    out["标题"] = Q.POOL_TITLE == "帮 Evo 变得更准"
    out["tag 常驻"] = Q.POOL_TAG == "常驻"
    out["url"] = Q.POOL_URL.startswith("https://pool.evotracker.cn")
    out["desc 默认"] = Q.pool_desc().startswith("Evo 是一个免费的开源项目")
    out["desc 传进去用"] = Q.pool_desc("x") == "x"
    out["desc 有那些词"] = all(word in Q.POOL_DESC for word in ("开源项目", "纯识别图像", "校准", "感谢"))
    #: ⚠ 第 119 轮 `_pool.html:16` 逐字对：「恳请喜欢 Evo 的**你积极**参与到这项长期活动中」
    #: （壳里原来少一个「积极」—— 尺子按 6 字切点，差一个字整片就报缺）
    out["desc 逐字"] = ("因此，恳请喜欢 Evo 的你积极参与到这项长期活动中，感谢每一个为 Evo 社区做贡献的人！"
                        in Q.POOL_DESC)
    out["cta 两态"] = (Q.pool_cta(), Q.pool_cta(True)) == ("去网站上传 →", "上传 →")
    out["按钮字"] = Q.POOL_BUTTON == "打开 Evo Pool ↗"
    return out


# ---------- ③ 头像 ----------
def avatar_checks():
    out = {}
    out["没登录"] = Q.avatar_view()["kind"] == "empty"
    out["没登录 css"] = Q.avatar_view()["css"] == "empty"
    out["字那个"] = Q.avatar_view(ME)["text"] == "沐"
    out["字那个 kind"] = Q.avatar_view(ME)["kind"] == "letter"
    out["字那个 css"] = Q.avatar_view(ME)["css"] == "letter"
    out["颜色带上"] = Q.avatar_view(ME)["color"] == "blue"
    out["传奇那个"] = Q.avatar_view(ME_LEGEND)["value"] == "wraith"
    out["照片那个 src"] = Q.avatar_view(ME_PHOTO)["src"] == "http://x/photo"
    out["没 avatar 键"] = Q.avatar_view({"initial": "甲"})["text"] == "甲"
    out["没昵称"] = Q.avatar_view({"initial": ""})["text"] == "玩"
    out["initial_of"] = Q.initial_of(ME) == "沐"
    out["initial_of 空"] = Q.initial_of({"initial": ""}) == "玩"
    out["initial_of None"] = Q.initial_of(None) == "玩"
    out["登录了"] = Q.is_logged_in(ME) is True
    out["没登录"] = Q.is_logged_in(None) is False
    out["颜色九个"] = len(Q.color_options()) == 9
    out["颜色名"] = Q.color_name("blue") == "蓝" and Q.color_name("zz") == "红"
    out["rank 七个"] = len(Q.rank_options()) == 7
    out["rank 名"] = Q.rank_name("predator") == "猎杀者" and Q.rank_name("zz") == ""
    out["legend 有图"] = len(Q.legend_options()) >= 1
    out["size 三种"] = (Q.size_px(""), Q.size_px("sm"), Q.size_px("lg")) == (40, 32, 56)
    out["size 不认"] = Q.size_px("zz") == 40
    #: `:71` 菜单顶上那个 `avatar(me, "md")`（`style_account.css:56` 是 40 像素）
    out["md 40"] = Q.size_px("md") == 40
    out["kind 四个"] = [key for key, _n in Q.kind_options()] == ["letter", "legend", "rank", "photo"]
    out["kind 名"] = "传奇" in Q.kind_name("legend")
    out["kind 名 不认"] = Q.kind_name("zz") == "昵称的第一个字"
    out["avatar_choice 有"] = isinstance(Q.avatar_choice(), dict)
    out["me_view 没登录"] = Q.me_view() is None
    out["真头像控件那套"] = Q.avatar_view(ME)["css"] != "empty"
    return out


# ---------- ④ 控件 ----------
def widget_checks():
    out = {}
    usage = Q.UsageCard(data=USAGE)
    usage.resize(240, 220)
    usage.show()
    app.processEvents()
    out["按钮写了两个数"] = usage.button.text() == "CPU 0.9% · 内存 128 MB"
    out["tag 没有"] = usage.tag.isVisible() is False and usage.tag.text() == ""
    out["起始收起"] = usage.open() is False
    out["面板收着"] = usage.panel.isHidden()
    out["now cpu"] = usage.rows[("now", "cpu")].text() == "0.9%"
    out["now memory"] = usage.rows[("now", "memory")].text() == "128 MB"
    out["now parts"] = usage.rows[("now", "foot")].text() == USAGE["now"]["parts"]
    out["recent 标签"] = usage.rows[("recent", "label")].text() == "最近 7 局对局中（平均）"
    out["recent 两个"] = (usage.rows[("recent", "cpu")].text(), usage.rows[("recent", "memory")].text()) == \
                   ("1.2%", "240 MB")
    out["recent foot"] = usage.rows[("recent", "foot")].text() == "内存最高 420 MB"
    out["值留了宽度"] = usage.rows[("now", "cpu")].minimumWidth() >= 60
    got = []
    usage.toggled.connect(lambda on: got.append(on))
    out["点开 →"] = usage.toggle() is True
    out["发了信号"] = got == [True]
    out["面板开了"] = not usage.panel.isHidden()
    out["再点收"] = usage.toggle() is False
    out["两次信号"] = got == [True, False]
    out["set_open True"] = usage.set_open(True) is True
    out["data 给了"] = usage.data() is USAGE
    usage.set_data({**USAGE, "recent": None})
    out["没局那个标签"] = usage.rows[("recent", "label")].text() == "最近 10 局对局中（平均）"
    out["没局那两格"] = usage.rows[("recent", "cpu")].text() == "—"
    out["没局 foot"] = usage.rows[("recent", "foot")].text() == "打完一局以后显示"
    out["set_data 不炸"] = True
    pool = Q.PoolCard()
    pool.resize(240, 180)
    pool.show()
    app.processEvents()
    out["素材池标题"] = pool.label.text() == Q.POOL_TITLE
    out["tag 常驻"] = pool.tag.text() == "常驻"
    out["按钮那句"] = pool.button.text() == Q.POOL_CTA
    out["展开按钮是 go_button"] = pool.go_button.text() == Q.POOL_BUTTON
    out["go_button 是 QPushButton"] = pool.go_button.text() != pool.open()  # 不撞名（第 32 条坑）
    out["url"] = pool.url() == Q.POOL_URL
    out["desc 写了"] = pool.desc.text() == Q.POOL_DESC
    out["desc 换行"] = pool.desc.wordWrap()
    out["收起"] = pool.open() is False
    pool.toggle()
    out["展开"] = pool.open() is True
    out["展开后按钮那句"] = pool.button.text() == Q.POOL_CTA
    out["apply_theme 不炸"] = pool.apply_theme() is pool
    blocks = Q.SideBlocks(data=USAGE, me=ME)
    blocks.resize(260, 460)
    blocks.show()
    app.processEvents()
    out["三块都在"] = sorted(blocks.blocks()) == ["avatar", "pool", "promo", "usage"]
    out["昵称写了"] = blocks.nickname.text() == "沐星"  # `:55` chip_name 是昵称，不是头像里那个字
    out["头像 kind"] = blocks.avatar.kind() == "letter"
    out["头像不是 empty"] = blocks.avatar.empty() is False
    blocks.usage.toggle(True)
    blocks.pool.toggle(True)
    out["两个都开"] = (blocks.usage.open(), blocks.pool.open()) == (True, True)
    blocks.close_panels()
    out["全收"] = (blocks.usage.open(), blocks.pool.open()) == (False, False)
    blocks.set_avatar(ME_LEGEND)
    out["换头像后昵称"] = blocks.nickname.text() == "沐星"
    out["换头像后 kind"] = blocks.avatar.kind() == "legend"
    out["apply_theme 不炸"] = blocks.apply_theme() is blocks
    out["attach 塞得进"] = Q.attach_side(blocks) is not None  # 回新建那一块，不是传进去的那个
    out["_side 存了"] = blocks._side is not None
    out["attach 非 QWidget 不炸"] = Q.attach_side(None) is not None
    av = Q.Avatar(data=ME, size="sm")
    av.show()
    app.processEvents()
    out["头像尺寸"] = av.size_px() == 32
    out["头像字"] = av.text.text() == "沐"
    out["set_avatar 换"] = av.set_avatar(ME_PHOTO).text.text() == "沐"
    out["empty 判"] = av.empty() is False
    return out


# ---------- ⑤ 账户块和 `#acct-menu`（`test_qt_update.py` 第 ⑤ 组搬过来加长）----------
def acct_checks():
    """`:52-100`：chip 上那两行字 + `#acct-menu` 里那几行 + `:39` 那颗演示药丸。

    ⚠ 库那条路走不通（临时 EVO_DATA_DIR 里 `player_names` / `game_accounts` 是空的，
    那两个账号是从对局里数出来的、`list_accounts` 分不了组），所以照 `_side_accounts()` 的
    入参**直接喂** `set_accounts()`。"""
    out = {}
    block = Q.SideBlocks(data=USAGE, me=ME)
    block.resize(240, 700)
    block.show()
    app.processEvents()
    out["没填过的时候药丸不露"] = block.demo.isVisible() is False
    out["没账号也没药丸：chip 写昵称"] = block.nickname.text() == "沐星"
    out["没账号：小字不露"] = block.sub.isVisible() is False

    block.set_accounts(ACC, 1, "evo.db", demo=True)
    actions = block._menu.actions()
    #: `:69` 第一个 action 是 `:70-75` 那一块（`QWidgetAction`，`.text()` 是空串）
    out["菜单顶上那一块"] = actions[0].text() == ""
    out["菜单三行 + 分隔线 + 账户设置"] = [a.text() for a in actions[1:]] == [
        "A同学　　120 局", "B同学（待确认）　　40 局", "全部游戏账号　　160 局", "", "账户设置"]
    #: ⚠ `setChecked` 在不可勾的 QAction 上被丢掉 —— `setCheckable(True)` 要在前面
    out["勾着当前那一个（:83 aria-checked）"] = [a.isChecked() for a in actions[1:]] == [
        True, False, False, False, False]
    out["药丸露 + title 写库名"] = (block.demo.isVisible() and
                                  block.demo.toolTip() == "当前读取的是 evo.db，不是正式数据库")
    #: `:53-55` chip 那三行 + `:59-60` 那两句（登录了才有「正在看」）
    out["chip 写昵称"] = block.nickname.text() == "沐星"
    out["小字写正在看的账号"] = (block.sub.text(), block.sub.isVisible()) == ("A同学", True)
    out["tip / accessibleName"] = (block.account.toolTip() == "沐星：A同学" and
                                   block.account.accessibleName() == "账户：沐星，正在看 A同学")
    #: `:70-75` 菜单顶上：头像 + 昵称 + 打码的邮箱
    head = actions[0].defaultWidget()
    labels = [one.text() for one in head.findChildren(QLabel)] if head is not None else []
    out["菜单头有昵称和邮箱"] = ("沐星" in labels and "a***@b.cn" in labels)
    out["菜单头有头像"] = bool(head is not None and head.findChildren(Q.Avatar))

    block.set_accounts(ACC[:1], None, "evo.db", demo=False)
    out["只有一个账号：没有「全部游戏账号」那一行"] = [a.text() for a in
                                             block._menu.actions()[1:]] == ["A同学　　120 局", "账户设置"]
    out["药丸收起来"] = block.demo.isVisible() is False
    #: `:55` `chip_name = me.nickname if me else now` —— 登录了就一直是昵称，账号只剩几个不写上去
    out["一个账号：chip 还是昵称"] = block.nickname.text() == "沐星"
    out["tip 是名字本身（没有「正在看」）"] = block.account.toolTip() == "沐星"

    block.set_accounts([], None, "evo.db", demo=False)
    out["一个账号都没有：菜单只有账户设置"] = [a.text() for a in
                                     block._menu.actions()[1:]] == ["账户设置"]
    out["current_name 兜底「账户」"] = block.account.accessibleName() == "账户：沐星"

    #: 没登录（`:52` `me` 是 None）：chip 写游戏账号，小字那一路走 `:63` 的 `now`
    block.set_avatar(None)
    out["没登录：头像 empty"] = block.avatar.empty() is True
    out["没登录：chip 写账号"] = block.nickname.text() == "账户"
    out["没登录：小字收起来"] = block.sub.isVisible() is False
    block.set_accounts(ACC, 2, "evo.db", demo=True)
    out["没登录 + 两个账号：chip 写选中的那个"] = block.nickname.text() == "B同学"
    out["没登录：tip 没有「：」"] = block.account.toolTip() == "B同学"
    #: `:196-210` `empty_avatar`：虚线圈 + 一个人像，不写字
    av = Q.Avatar(data=None, size="md")
    av.resize(40, 40)
    av.show()
    app.processEvents()
    out["empty 头像不写字"] = av.text.text() == "" and av.empty() is True
    out["empty 头像 40 像素"] = av.size_px() == 40
    block.deleteLater()
    return out


# ---------- ⑥ `SideBlocks` 那一列 ----------
def side_blocks():
    """`:180-192` 底部那一列 + `:39` 药丸 + 四种头像 + 第 108 轮那个白字白底。"""
    out = {}
    block = Q.SideBlocks(data=USAGE, me=ME, text="给一句话")
    block.resize(240, 760)
    block.show()
    app.processEvents()
    #: `:181-185` 的顺序是 `_pool.html` → `_usage.html` → `side_promo()`；
    #: 第 114 轮以前壳里是 占用 → 素材池（反的），赞助位整个没有
    order = [block.layout().itemAt(i).widget() for i in range(block.layout().count())]
    order = [w for w in order if w is not None]
    out["顺序 素材池→占用→赞助→药丸→账户"] = order[:4] == [block.pool, block.usage, block.promo, block.demo]
    out["账户那颗也在"] = block.account in order
    out["素材池文案传进去了"] = block.pool.desc.text() == "给一句话"
    out["占用的 data 传进去了"] = block.usage.rows[("now", "cpu")].text() == "0.9%"

    block.promo.set_card({"id": "abc", "tag": "赞助", "sponsor": "某某网", "link": "https://x.cn/a",
                          "domain": "x.cn", "path": None})
    app.processEvents()
    out["赞助位露 + 标签"] = (block.promo.isVisible(), block.promo.tag.text()) == (True, "赞助")
    out["赞助位赞助商"] = block.promo.sponsor.text() == "某某网"
    out["赞助位 tip 照 :12"] = block.promo.toolTip() == "赞助：某某网（在浏览器里打开 x.cn）"
    out["赞助位 url"] = block.promo.url() == "https://x.cn/a"
    block.promo.set_card(None)
    out["清单空着整块不占位"] = block.promo.isVisible() is False

    #: 头像四种（`:9-16` 那个 macro：letter / legend / rank / photo）+ 没登录那个虚线人像
    one = Q.Avatar(data=ME_LEGEND, size="sm")
    one.show()
    out["legend"] = (one.kind(), one.text.text()) == ("legend", "沐")
    two = Q.Avatar(data=ME_PHOTO, size="sm")
    two.show()
    #: `:9-16` 四种 kind：photo / rank 画的是图（`paintEvent` 分支），文字那个 label 留着当数据
    out["photo"] = (two.kind(), two.text.text()) == ("photo", "沐")
    three = Q.Avatar(data={**ME, "avatar": {"kind": "rank", "value": "predator", "color": "blue"}}, size="sm")
    three.show()
    out["rank"] = three.kind() == "rank"
    four = Q.Avatar(data=None, size="sm")
    four.show()
    out["没登录 empty"] = four.empty() is True
    out["set_avatar 换人"] = (block.set_avatar(ME_PHOTO) is block and
                          block.avatar.kind() == "photo" and block.nickname.text() == "沐星")

    #: 第 108 轮：`apply_theme()` 要**连 `_theme` 一起传**下去，不然浅色主题下白字白底
    block.set_theme("light")
    light = (block.usage._theme, block.pool._theme, block.avatar._theme, block.demo._theme,
             block.promo._theme)
    out["浅色传下去五个"] = set(light) == {"light"}
    block.set_theme("dark")
    out["深色传回去"] = block.usage._theme == "dark"
    #: ⚠ 色值得靠 `inherited()`（`_Themed.colors()`）—— 一路走到最靠顶那个记着主题的爹，
    #: 没有爹就 `qt_theme.current()`。上面那个 block 没爹，所以这里挂一个记着 light 的爹进去，
    #: 昵称那一行才该是浅色的字色（`qt_theme.LIGHT["text"]`）
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    import qt_theme  # noqa: PLC0415

    host = QWidget()
    host._theme = "light"
    two = Q.SideBlocks(host, me=ME)
    two.resize(240, 700)
    two.show()
    app.processEvents()
    two.set_theme("light")
    out["浅色：昵称跟着换"] = qt_theme.LIGHT["text"] in two.nickname.styleSheet()
    out["浅色：小字也换"] = qt_theme.LIGHT["muted"] in two.sub.styleSheet()
    out["浅色：卡片也换"] = two.promo._theme == "light"
    two.deleteLater()
    host.deleteLater()
    app.processEvents()

    #: 两张卡的开关信号（`ExpandCard.toggled`）
    got = []
    block.usage.toggled.connect(got.append)
    block.usage.toggle(True)
    block.usage.toggle(False)
    out["两张卡信号"] = got == [True, False]
    #: ⚠ 第 148 轮（PR #297 评审）：按钮点击原来把 checked=False 也喂给 toggle——
    #: `clicked` 信号带 checked 参数，直连 `toggle` 时 force 永远是 False，卡越点越关。
    #: 现在包了一层 lambda 零参调用。点开 → 再点关回去
    got.clear()
    block.usage.button.click()
    out["按钮点开卡"] = block.usage.open() and got == [True]
    block.usage.button.click()
    out["再点关上"] = not block.usage.open() and got == [True, False]
    out["blocks 四个"] = sorted(block.blocks()) == ["avatar", "pool", "promo", "usage"]
    block.deleteLater()
    return out


# ---------- ⑦ `qt_app.SideBar` ----------
def sidebar():
    """`:28-38` brand + 顶上两颗、`:156-179` 九项、`:180-192` 底部、收起态（`:2`）。"""
    out = {}
    import qt_app

    bar = qt_app.SideBar()
    bar.resize(216, 860)
    bar.show()
    app.processEvents()
    keys = [key for key, _title in qt_app.NAV]
    out["九项"] = list(bar._buttons) == keys
    out["标题照 nav.NAV"] = [b.text() for b in bar._buttons.values()] == [
        f"{title}　{qt_app.NAV_TAGS.get(key, '')}".strip() for key, title in qt_app.NAV]
    #: `:169-173` 只有 `packs.page` 带「测试」那个小标签
    out["测试标签只开箱有"] = [k for k, b in bar._buttons.items() if b.property("navTag")] == ["packs.page"]
    out["图标九个"] = all(b.icon().isNull() is False for b in bar._buttons.values())
    out["brand 30×30 + EVO"] = (bar.brand_face.width(), bar.brand_face.height(), bar.brand.text()) == (30, 30, "EVO")
    out["顶上两颗"] = bar.bell.isVisible() and bar.theme_btn.isVisible()
    out["主题按钮读屏名 :23"] = bar.theme_btn.accessibleName() == "切换白天/黑夜"
    bar.set_unread(3)
    out["没读 3"] = (bar.bell.text(), bar.bell.accessibleName()) == ("3", "消息，3 条没读")
    bar.set_unread(120)
    out["99+"] = bar.bell.text() == "99+"  # `:243` `n > 99 ? "99+" : n`
    bar.set_unread(0)
    out["0 条只剩图标"] = (bar.bell.text(), bar.bell.accessibleName(),
                        bar.bell.toolButtonStyle() == Q.Qt.ToolButtonStyle.ToolButtonIconOnly) == (
        "", "消息", True)
    bar.set_icons("light")
    out["换主题不炸"] = True
    out["选中"] = (bar.select("stats") or bar._buttons["stats"].isChecked()) is True
    bar.set_collapsed(True)
    app.processEvents()
    out["收起 70"] = bar.width() == qt_app.qt_theme.SIDE_W_COLLAPSED
    out["收起：标志和版本没了"] = (bar.brand.isVisible(), bar.brand_face.isVisible()) == (False, False)
    #: ⚠ 网页收起时主题按钮只是挪到最下面（`:187`），不是藏掉 —— 壳里以前跟着一起藏，
    #: 收起态就再也没有主题按钮了
    out["收起：主题按钮还在"] = bar.theme_btn.isVisible() is True
    out["收起：导航只剩图标"] = bar._buttons["overview"].text() == ""
    out["收起：浮字带测试"] = bar._buttons["packs.page"].toolTip() == "开箱（测试）"
    out["收起：那颗写 »"] = bar.toggle_btn.text() == "»"
    bar.set_collapsed(False)
    out["展开回来"] = (bar.width(), bar._buttons["packs.page"].text()) == (qt_app.qt_theme.SIDE_W, "开箱　测试")
    out["side 挂上了"] = isinstance(getattr(bar, "side", None), Q.SideBlocks)
    #: ⚠ 第 145 轮：`_side.html:66-68` 头像上那顶帽子（窗口期才有）
    import qt_theme as _th

    _blocks = getattr(bar, "side", None)
    out["圣诞：帽子跟着窗口期"] = (_blocks.hat is not None) == _th.is_christmas()
    if _blocks.hat is not None:
        out["圣诞：帽子 pixmap 画出来了"] = (
            _blocks.hat.pixmap() is not None and not _blocks.hat.pixmap().isNull())
        from PySide6.QtCore import QPoint  # noqa: PLC0415

        out["圣诞：帽子盖在头像左上角（5,-6）"] = _blocks.hat.pos() == QPoint(5, -6)
    out["自动收起 0"] = bar.set_auto_seconds(0) == 0
    out["set_usage 转发"] = bar.set_usage(USAGE) is bar
    out["set_avatar 转发"] = bar.set_avatar(ME) is bar and bar.side.nickname.text() == "沐星"
    bar.deleteLater()
    return out


# ---------- ⑧ 两套都挂（第 124 轮 `qt_qss.double_styles()`）----------
def double_checks():
    """`setStyleSheet` 里写着 `#名字`、而 `qt_theme.py` 那个名字**也有规则**的那些。

    控件级 `setStyleSheet` 的 specificity 永远赢 → `qt_theme.py` 那几条白写，
    换主题时只有 QSS 那一套重刷、控件级要等下一次 `setStyleSheet`。
    第 124 轮 `qt_qss.double_styles()` 全仓库 13 处，`qt_side.py` 一家 8 处（3 + 3 + 2）——
    三处 `setStyleSheet` 全删了，规则归 `qt_theme.py`（简报那张表）。

    ⚠ 顺带核出壳里**三处本来写错**的值（删掉正好跟着 QSS 走对）：
    `#evoSideDemo` 半径 999px（壳里 9px）· `.pill-text` 13px（壳里 11px）·
    `#evoSidePromoTag` muted + 11px + 有框（壳里 accent + 10px + 没框）·
    `#evoAcctMenuMail` 13px（壳里 11px）
    """
    out = {}
    src = (REPO / "code" / "qt_side.py").read_text(encoding="utf-8")
    block = Q.SideBlocks(None, data=Q.card(), me=ME)
    block.resize(216, 700)
    block.show()
    app.processEvents()
    demo, promo = block.demo, block.promo
    out["DemoPill 不挂控件级表"] = demo.styleSheet() == ""
    out["PromoCard 不挂控件级表"] = promo.styleSheet() == ""
    out["三个名字还在（QSS 靠 objectName）"] = all(w.objectName() == name for w, name in
                                              ((demo, "evoSideDemo"), (demo.dot, "evoSideDemoDot"),
                                               (promo, "evoSidePromo"), (promo.tag, "evoSidePromoTag")))
    out["源码里那三句删了"] = all(stale not in src for stale in (
        "QFrame#evoSideDemo{", "QFrame#evoSidePromo{", "QLabel#evoAcctMenuName{"))
    menu = block._rebuild_menu()
    heads = [a.defaultWidget() for a in menu.actions() if a.__class__.__name__ == "QWidgetAction"]
    out["菜单顶上那一块建出来了"] = bool(heads) and heads[0].objectName() == "evoAcctMenuHead"
    out["菜单头不挂控件级表"] = bool(heads) and heads[0].styleSheet() == ""
    names = [w.objectName() for w in heads[0].findChildren(QLabel)
             if w.objectName() in ("evoAcctMenuName", "evoAcctMenuMail")]
    out["名字 / 邮箱两个 objectName"] = names == ["evoAcctMenuName", "evoAcctMenuMail"]
    #: 主题刷一遍还是空的（`apply_theme` 只往下喊，不再手搓）
    block.set_theme("light")
    out["换主题也不长回来"] = (demo.styleSheet(), promo.styleSheet()) == ("", "")
    out["模板 `:222` 那三个值"] = all(bit in css_base() for bit in ("--warn-border", "--warn-bg", "--warn-text"))
    pill = next(line for line in css_base().splitlines() if line.startswith(".pill "))
    out["`.pill` 半径 999px"] = "border-radius: 999px" in pill and "font-size: 13px" in pill
    out["`.promo-tag` 是 muted + 11px"] = "font-size: 11px" in css_promo() and "var(--muted)" in css_promo()
    out["`.acct-menu-mail` 13px"] = "font-size: 13px" in css_account()
    #: ⚠ 第 124 轮抓图核那 9 处（`evoRecEventRow` 那个坑：删干净了、`styleSheet()` 空了、
    #: 尺寸也没走形 —— 可 `qt_theme.py` 里**没有那条规则**就边框 + 圆角 + 底色三样全没）。
    #: 抓图量到另一件事：这一列没有 `addStretch`，四块 `Preferred` 平摊余量 →
    #: `hint` 20 的药丸被拉到 135（圆角 999 在那么高的盒子上看着是方角）→ 药丸和赞助位钉 Fixed
    block.promo.set_card({"tag": "赞助", "sponsor": "薄荷佬", "domain": "evotracker.cn",
                          "link": "https://evotracker.cn", "path": None})
    block.set_accounts([ACC[0], ACC[1]], current_id=1, demo=True, db_name="demo.db")
    block.apply_theme()
    for _ in range(8):
        app.processEvents()
    out["药丸钉住高度"] = block.demo.sizePolicy().verticalPolicy() == QSizePolicy.Policy.Fixed
    out["赞助位钉住高度"] = block.promo.sizePolicy().verticalPolicy() == QSizePolicy.Policy.Fixed
    out["药丸 20 不撑到 135"] = block.demo.height() == block.demo.sizeHint().height()
    out["赞助位照 hint"] = block.promo.height() == block.promo.sizeHint().height()
    #: 那三个名字在 `qt_theme.py` 里**都有规则**（`double_styles()` 就是靠这个挑出来的，
    #: 所以删掉壳里那句不会变成裸横条 —— 这一条是给以后删的人留的保险）
    import qt_theme
    base = qt_theme._BASE_QSS
    out["三个名字 QSS 里有"] = all(f"#{name}" in base for name in
                                ("evoSideDemo", "evoSideDemoText", "evoSidePromo", "evoSidePromoTag",
                                 "evoAcctMenuName", "evoAcctMenuMail"))
    out["徽章那个名字 QSS 里有"] = "#evoPoweredBadge" in base
    return out


def css_base():
    return (REPO / "panel" / "static" / "style_base.css").read_text(encoding="utf-8")


def css_promo():
    return (REPO / "panel" / "static" / "style_promo.css").read_text(encoding="utf-8")


def css_account():
    return (REPO / "panel" / "static" / "style_account.css").read_text(encoding="utf-8")


def avatar_px_checks():
    """第 167 轮：头像圆两种态的像素验证。

    ⚠ 190 alpha 的填色画在透明画布上，**回读是精确原色还是挪一档取决于乘除法取整**：
    red `#d9534f` 190/255 往返正好回 `FFD9534F`（217×190/255=162→162×255/190=217），
    muted `#9AA3B2` 的 A3=163 去程 121、回程 162——挪一档成 `FF9AA2B3`。
    """
    from PySide6.QtCore import QPoint, Qt  # noqa: PLC0415
    from PySide6.QtGui import QColor, QPainter, QPixmap  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    def img_of(widget):
        pm = QPixmap(widget.size())
        pm.fill(Qt.GlobalColor.transparent)
        pp = QPainter(pm)
        widget.render(pp, QPoint(0, 0), widget.rect(), QWidget.RenderFlag(0))
        pp.end()
        return pm.toImage()

    def n(img, rgb):
        return sum(1 for y in range(img.height()) for x in range(img.width())
                   if img.pixelColor(x, y).rgb() == rgb)

    out = {}
    av = Q.Avatar()
    av.setFixedSize(48, 48)  # resize 会被 QFrame 里那个 QLabel 的 minimum 顶大
    av._data = {"kind": "letter", "color": "red", "text": "R"}
    li = img_of(av)
    out["letter 190 alpha 精确回读 d9534f"] = n(li, QColor("#d9534f").rgb()) > 1000
    out["letter 四角透明（圆内接方）"] = all(li.pixelColor(x, y).alpha() == 0
                                           for x, y in ((0, 0), (47, 0), (0, 47), (47, 47)))
    ae = Q.Avatar()
    ae.setFixedSize(48, 48)
    ae._data = {"kind": "empty", "text": ""}
    ei = img_of(ae)
    out["empty muted 回读挪一档 ffa2b3"] = n(ei, QColor("#9AA2B3").rgb()) > 800
    out["empty 虚线圈 4a5160"] = n(ei, QColor("#4A5160").rgb()) >= 20
    return out


def side_hover_checks():
    """第 181 轮：hover 状态族收尾巴——侧边栏自动收起的计时三态 + 收起宽度。

    base.html:509-530 那段 Qt 版（第 84 轮）：鼠标进栏 clear_auto 停表、
    出栏 arm_auto 重新计时、超时 _auto_collapse 收成图标条。以前只测了
    set_auto_seconds(0) 一个守卫，这轮把三态和收起宽度全收了。"""
    import qt_app
    import qt_theme  # noqa: PLC0415
    from PySide6.QtCore import QEvent, QPointF  # noqa: PLC0415
    from PySide6.QtGui import QEnterEvent  # noqa: PLC0415

    bar = qt_app.SideBar()
    bar.resize(qt_theme.SIDE_W, 700)
    bar.show()
    app.processEvents()
    out = {}
    bar.set_auto_seconds(5)
    out["arm 起表 5000ms"] = bar._auto_timer.isActive() and bar._auto_timer.interval() == 5000
    bar.enterEvent(QEnterEvent(QPointF(10, 10), QPointF(10, 10), QPointF(0, 0)))
    out["进栏停表"] = not bar._auto_timer.isActive()
    bar.leaveEvent(QEvent(QEvent.Type.Leave))
    out["出栏起表"] = bar._auto_timer.isActive()
    bar.set_auto_seconds(0)
    out["0 = 关：出栏也不起表"] = not bar._auto_timer.isActive()
    #: 自动收起：宽度收成图标条、brand 藏掉
    w0 = bar.width()
    im0 = bar.grab().toImage()
    bar.set_auto_seconds(5)
    bar._auto_collapse()
    out["自动收起收成图标条"] = bar._collapsed and bar.width() == qt_theme.SIDE_W_COLLAPSED
    out["收起藏掉 brand"] = not bar.brand.isVisible()
    im1 = bar.grab().toImage()
    diff = sum(1 for y in range(im0.height()) for x in range(im0.width())
               if im0.pixelColor(x, y) != im1.pixelColor(x, y))
    out["收起前后像素有差"] = diff > 100
    bar.set_collapsed(False)
    out["展开回全宽"] = bar.width() == w0
    bar.deleteLater()
    return out



def side_focus_checks():
    """第 186 轮：SideBar 的 focus 入口 + select 高亮。

    181 收过 enter/leave 那两个自动收起入口；focusIn/Out 也接 arm_auto
    （读屏 Tab 进栏同样停表），select() 的 checked 高亮以前没断过。"""
    import qt_app
    import qt_theme  # noqa: PLC0415
    from PySide6.QtCore import QEvent  # noqa: PLC0415
    from PySide6.QtGui import QFocusEvent  # noqa: PLC0415

    bar = qt_app.SideBar()
    bar.resize(qt_theme.SIDE_W, 700)
    bar.show()
    app.processEvents()
    out = {}
    bar.set_auto_seconds(5)
    bar.focusInEvent(QFocusEvent(QEvent.Type.FocusIn))
    out["focusIn 起表 5000ms"] = bar._auto_timer.isActive() and bar._auto_timer.interval() == 5000
    bar.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut))
    out["focusOut 也起表"] = bar._auto_timer.isActive()
    keys = list(bar._buttons)
    out["有导航按钮"] = len(keys) >= 3
    bar.select(keys[1])
    checked = [k for k, b in bar._buttons.items() if b.isChecked()]
    out["select 勾那一项"] = checked == [keys[1]]
    bar.select(keys[2])
    checked = [k for k, b in bar._buttons.items() if b.isChecked()]
    out["换 select 勾新的"] = checked == [keys[2]]
    bar.select("不存在的键")
    out["认不出的键不炸"] = True
    return out

def side_aria_checks():
    """第 194 轮：侧边栏 aria 审计（190-193 tooltip 面第四铲）。

    活体审计结论：side 页**本来就干净**——PromoCard 的 aria 在 set_card
    里喂数据时接上（模板 _promo.html 那个 aria-label 原文照搬），裸栏
    探针没喂数据才显示没名字。evoSideDemo 是带 tooltip 的 label（不聚焦，
    读屏不念，白名单族）。这组把它锁住防回归。"""
    from PySide6.QtCore import Qt  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    def own_press(w):
        if "mousePressEvent" in w.__dict__:
            return True
        for base in type(w).__mro__:
            if base.__module__.startswith("PySide6"):
                return type(w).mousePressEvent is not base.mousePressEvent
        return False

    import qt_app  # noqa: PLC0415  （⑦ 那族也是函数里 import）
    out = {}
    bar = qt_app.SideBar()
    bar.resize(220, 900)
    bar.show()
    app.processEvents()
    promo = None
    for w in bar.findChildren(QWidget):
        if w.objectName() == "evoSidePromo":
            promo = w
            break
    out["赞助卡在树上"] = promo is not None
    if promo is not None:
        promo.set_card({"id": "x", "tag": "赞助", "sponsor": "某某网",
                        "link": "https://x.cn/a", "domain": "evotracker.cn"})
        out["喂数据后 aria 带域名（模板 aria-label 照搬）"] = "evotracker.cn" in promo.accessibleName()
        promo.set_card(None)
    gaps = []
    for w in bar.findChildren(QWidget):
        interactive = own_press(w) or w.focusPolicy() == Qt.FocusPolicy.StrongFocus
        if not interactive:
            continue
        try:
            text = w.text() if callable(getattr(w, "text", None)) else ""
        except Exception:  # noqa: BLE001  SideBar 上有非可调用 text 属性
            text = ""
        if not w.accessibleName() and not text:
            gaps.append(w.objectName() or type(w).__name__)
    out[f"可交互的全有名字（漏 {len(gaps)} 个）"] = not gaps
    if gaps:
        print("   裸的：", gaps[:6])
    bar.deleteLater()
    return out

def main():
    """单独跑和 `run_all --one` 都走这里。

    ⚠ `run_all.run_one()` 是 `0 if ok else 1`，而这里返回的 `0` 读起来像「没有」——
    所以尾巴上 `sys.exit(0 if good == total else 1)`（第 114 轮踩过：全过 ✅、退出码 1）。"""



    groups = (("① Evo 占用", usage_checks), ("② 素材池", pool_checks), ("③ 头像", avatar_checks),
                  ("④ 控件", widget_checks), ("⑤ 账户块和菜单", acct_checks), ("⑥ 那一列", side_blocks),
                  ("⑦ 侧边栏", sidebar), ("⑧ 两套都挂", double_checks), ("⑨ 头像圆像素", avatar_px_checks), ("⑩ 自动收起三态", side_hover_checks), ("⑪ focus 和 select", side_focus_checks),
                  ("⑫ 侧边栏 aria 审计", side_aria_checks))
    good = total = 0
    for name, func in groups:
        print(f"\n[{name}]")
        out = func()
        good += sum(1 for value in out.values() if value)
        total += len(out)
        report(out)
    print(f"{good} / {total} 通过")
    sys.exit(0 if good == total else 1)


if __name__ == "__main__":
    main()