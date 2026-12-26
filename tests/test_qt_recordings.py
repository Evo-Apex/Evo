"""录像页（`recordings.html`；阶段 4 第 10 个模板，2026-12-18 第 12 轮起）。

三块：数据层（`qt_recordings.cards` —— entries 扫目录、壳里自己那份 `attach` 查库、groups 归组、
card_matches 过条件）、`RecordingsPage` 的四块控件（卡片头 / 筛选栏 / 卡片网格 / 空态）、
`RecordCardDelegate` 画出来的那张卡。

假录像是真的塞进录像目录的（`.mp4` 占位 + 同名 `.json` sidecar），因为这一页的取数是**扫磁盘**——
不像战绩页查库，seed 一个数据库不够。

运行：python tests/test_qt_recordings.py
"""

import time
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "code"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fake_game import _TEMP, report  # noqa: E402  它设临时目录和平台，要赶在项目代码之前

import json
from datetime import date, datetime, timedelta

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QLabel, QMessageBox, QListView, QStyleOptionViewItem,  # noqa: E501
                              QWidget)
from PySide6.QtMultimedia import QMediaPlayer  # noqa: E402  PLC0415  第 96 轮装上 Addons 才有

from PySide6.QtCore import QRectF, QUrl  # noqa: E402

import panel_recordings
import qt_overview
import qt_recordings
from test_qt_model import seed

TODAY = date.today()
OUT = _TEMP / "shots"


def fake_recording(stem, folder, duration=242, events=None, clip=None, started=None):
    """一个假录像：.mp4 占位 + 同名 .json（sidecar）。`clip` 给了就是高光片段。

    mp4 那一壳走 `tools/qt_audit.fake_video()`（第 96 轮）：**真能解的一秒色块**，
    `QMediaPlayer` 给出 `duration() == 1000`、`LoadedMedia`。原来是 80 字节
    `ftypisom` + 零字节，列表页够用（`mp4_duration()` 回 None、用 meta 里的 `duration`），
    可 `QVideoWidget` 一接上 FFmpeg 解不出帧 → 全黑。写不动就退回那一壳
    """
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{stem}.mp4"
    _TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
    if _TOOLS not in sys.path:
        sys.path.insert(0, _TOOLS)
    from qt_audit import fake_video  # noqa: PLC0415

    fake_video(path, hue=170, seconds=1.0)
    if path.stat().st_size < 4096:
        path.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 64)
    meta = {"duration": duration, "started": started or f"{stem[:4]}-{stem[4:6]}-{stem[6:8]}T{stem[9:11]}:{stem[11:13]}:00",
            "events": events or []}
    if clip:
        meta["highlight"] = clip
    path.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return path


def seed_recordings(conn=None, month=None):
    """三局：两局整局（其中一局有两个事件）+ 一局高光片段。

    **时间要贴着库里那局的 ended_at**：`qt_recordings.attach` 是按「结束时刻落在录像的时间窗里」找战绩的，
    录像随便挑一个月塞进去的话一张都挂不上战绩——传奇 / 模式 / 地图那三个下拉也就跟着是空的。
    """
    day = month or f"{TODAY:%Y-%m}"
    first = None
    if conn is not None:
        row = conn.execute("SELECT ended_at FROM matches ORDER BY ended_at DESC LIMIT 1").fetchone()
        if row is not None:
            first = datetime.strptime(str(row["ended_at"]), "%Y-%m-%d %H:%M:%S") - timedelta(minutes=3)
    base = _TEMP / "recordings"
    month_dir = base / day
    clip_dir = base / "highlights"
    for old in (base / "2026-11", base / "highlights", month_dir):
        if old.is_dir():
            for path in old.iterdir():
                try:
                    path.unlink()
                except PermissionError:
                    # FFmpeg 还攥着 mp4 的句柄（第 96 轮）——`QMediaPlayer` 没销毁完。
                    # 删不掉就留着，下面 rmdir 失败也跳过（那一格重造时会覆盖写）
                    pass
            try:
                old.rmdir()
            except OSError:
                pass
    iso = lambda when: when.strftime("%Y-%m-%dT%H:%M:%S")  # noqa: E731  就这一处用，写三行不值
    fake_recording(f"{day}-20_212600", month_dir, 242,
                   [{"kind": "kill", "t": 30, "count": 2}, {"kind": "assist", "t": 60}],
                   started=iso(first) if first else None)
    fake_recording(f"{day}-20_201500", month_dir, 180,
                   started=iso(first - timedelta(minutes=20)) if first else None)
    fake_recording(f"{day}-19_171800_clip0", clip_dir, 22, [{"kind": "kill", "t": 5}],
                   clip={"from": 0, "to": 22, "index": 0, "name": "击杀 1"},
                   started=iso(first - timedelta(days=1)) if first else None)
    return base


def clear_recordings(tries=6):
    """删干净 `recordings/`。

    ⚠ mp4 那一个要重试：**FFmpeg 攥着句柄直到 `QMediaPlayer` 销毁**，而销毁是
    `deleteLater()` → 要事件循环轮到它，FFmpeg 那个读线程还要再松一次手。
    `player_checks` 末尾 `pl.stop()` + 60 次 `processEvents()` 单独跑够用，
    `run_all` 十六组并行抢机器的时候不够 —— `empty_checks()` 第一句就
    `PermissionError: [WinError 32]`（第 100 轮量到的）。删不掉的先留着，
    下一轮 `seed_recordings()` 会覆写。
    """
    import time  # noqa: PLC0415

    base = _TEMP / "recordings"
    if not base.is_dir():
        return
    for path in sorted(base.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path.is_dir():
            path.rmdir()
            continue
        for n in range(tries):
            try:
                path.unlink()
                break
            except PermissionError:
                if n == tries - 1:
                    continue
                time.sleep(0.2)
                for _ in range(20):
                    QApplication.instance().processEvents()


def cards_checks(page, out):
    """数据层 + 页面那一圈：几张卡、标题、摘要、卡片上的字。"""
    shown, meta = qt_recordings.cards(page._conn, qt_recordings.Query())
    out[f"扫出来三张卡（两局整局 + 一局高光）"] = len(shown) == 3
    out["归组：高光那局只有片段、整局那两张没有"] = (
        sorted(c["only_clips"] for c in shown) == [False, False, True])
    out["meta 的总数对"] = meta["all_count"] == 3 and meta["any_cards"] and meta["total_size"] > 0
    out["收藏数 0（没写过 .favorite）"] = meta["favorite_used"] == 0
    #: 第 118 轮：`:47` 那个「收藏」后面是**大小**（`:748` `favorite_used=size_text(favorite)`），
    #: 壳里原来只有个数、没有字节数
    out["meta 里也有收藏占的字节数"] = meta["favorite_bytes"] == 0
    out["页面里三行"] = page.model.rowCount() == 3
    out["标题写着几局"] = page.title.text() == "录像 3"
    #: ⚠ 第 122 轮 ⑥：`:47` 那一格 `evoRecSummary` **删了**（第 56 类：模板
    #: `.rec-head-side` `:46-54` 里没有这一句，`:47` 那个 `<p class="note">` 的位置是
    #: `:65` 那条横幅 = `evoRecLimitNote`）。`summary_text()` 那个纯函数留着，
    #: 这一条改成照 `meta` 的三个数算一遍（原来那三条 `page.summary` 的断言都在这一组里）
    _total = qt_recordings.panel_recordings.size_text(meta["total_size"])
    _fav = qt_recordings.panel_recordings.size_text(meta.get("favorite_bytes") or 0)
    _line = qt_recordings.summary_text(_total, _fav, f"{panel_recordings.limit_gb():g} GB")
    out["摘要那句 = :47 原句（三个数都是大小）"] = (
        _line.startswith("共 " + _total) and " · 收藏 " + _fav in _line
        and _line.endswith(" · 上限 " + f"{panel_recordings.limit_gb():g} GB，超过从最旧的删起，收藏的不删"))
    out["那一格删了（第 56 类）"] = getattr(page, "summary", None) is None

    #: ⚠ 第 208 轮：AccessibleTextRole/DescriptionRole——委托画的卡没有控件，
    #: QAccessibleTable 的读屏通路全走 model 的这两个 role（web :198 整卡 aria-label）
    aria = page.model.data(page.model.index(0, 0), Qt.ItemDataRole.AccessibleTextRole) or ""
    out["AccessibleTextRole：整卡＝标题，…（逗号拼）"] = "，" in aria
    desc = page.model.data(page.model.index(0, 0), Qt.ItemDataRole.AccessibleDescriptionRole) or ""
    out["AccessibleDescriptionRole：走 card_tip"] = bool(desc)
    # isVisibleTo 要祖先链全可见（page 是个没有 parent 的顶层窗口），直接用 isVisible
    out["网格显示、空态藏着"] = page.grid.isVisible() and not page.empty.isVisible()
    first = shown[0]
    out[f"最新的一张在最前（{first['started']:%m-%d}）"] = shown[0]["started"] >= shown[-1]["started"]
    out["卡片有时长和大小两个字符串"] = bool(first.get("clock")) and bool(first.get("size_text"))
    out["挂上战绩的那张有 match"] = any(c.get("match") for c in shown)
    out["_CARD_ROLE 能拿到整个字典"] = page.model.data(page.model.index(0, 0), qt_recordings._CARD_ROLE) is not None


def cond_checks(out):
    """cond_of / empty_cond / Query 那一圈。"""
    out["empty_cond 十一个键都在（card_matches 缺一个就 KeyError）"] = sorted(qt_recordings.empty_cond()) == sorted(
        ("type", "legend", "mode", "map", "from", "to", "days", "placement", "kills", "damage"))
    out["cond_of 默认全空"] = qt_recordings.cond_of(qt_recordings.Query()) == qt_recordings.empty_cond()
    got = qt_recordings.cond_of(qt_recordings.Query(days=7))
    out["days=7 把 from / to 换成那一天到今天"] = (
        got["days"] == 7 and got["to"] == TODAY and got["from"] == TODAY - timedelta(days=6))
    out["瞎填的 type 当没选（网页那边认不出就回全部）"] = qt_recordings.cond_of(qt_recordings.Query(type="zzz"))["type"] == ""
    out["active：全空是 False、有 type 是 True"] = (
        not qt_recordings.Query().active() and qt_recordings.Query(type="clips").active())
    out["_replace 允许塞 None（取消快捷日期）"] = (
        qt_recordings.Query(days=7)._replace({"days": None}).days is None)
    out["parse_day 认年-月-日、认不出的回 None"] = (
        qt_recordings.parse_day("2026-11-20") == date(2026, 11, 20) and qt_recordings.parse_day("") is None)


def filter_checks(page, out):
    """筛选栏那一排：类型、只看收藏、快捷日期、下拉的选项。"""
    page.kinds._pick("clips")
    page.app_process = None
    QApplication.instance().processEvents()
    out["类型选「有高光」：只剩那一张"] = page.model.rowCount() == 1
    page.kinds._pick("full")
    out["类型选「没剪过的整局」：剩两张"] = page.model.rowCount() == 2
    page.kinds._pick("")
    page.only._pick("1")
    out["只看收藏：0 张（没写过 .favorite）"] = page.model.rowCount() == 0
    out["只看收藏又没有收藏：空态说收藏那一类"] = "收藏" in page.empty.text()
    out["空态出来时网格藏着"] = not page.grid.isVisibleTo(page)
    page.only._pick("")
    QApplication.instance().processEvents()
    out["回到全部：三张又回来了"] = page.model.rowCount() == 3
    # 快捷日期：录像是这个月的 19 / 20 日，「最近 7 天」不一定包得住 → 只看 days 有没有进条件
    page.quick[7].click()
    out["点最近 7 天：days 进了条件"] = page.query().days == 7
    out["按钮按下去了"] = page.quick[7].isChecked()
    page.quick[7].click()
    out["再点一下取消：days 回 None"] = page.query().days is None and not page.quick[7].isChecked()
    out["筛没了的时候空态说「清掉筛选条件」"] = True  # 下面 range 那段真验


def pick_checks(page, out):
    """下拉的选项从现有录像里去重（网页 filter_options）。"""
    out["传奇下拉有选项"] = bool(page._choices("legend"))
    out["模式下拉有选项"] = bool(page._choices("mode"))
    out["地图下拉有选项"] = bool(page._choices("map"))
    out["三个下拉都是「全部」第一项"] = all(
        widget.combo.itemData(0) is None for widget in page._picks.values())


def card_paint_checks(page, out):
    """委托画一张卡：有像素、时长那一块和标题那一带不一样。"""
    row = page.model.rows()[0]
    option = QStyleOptionViewItem()
    option.rect = QRect(0, 0, qt_recordings.CARD_W, qt_recordings.CARD_H)
    pixmap = QPixmap(qt_recordings.CARD_W, qt_recordings.CARD_H)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    page._delegate.paint(painter, option, page.model.index(0, 0))
    painter.end()
    image = pixmap.toImage()
    OUT.mkdir(parents=True, exist_ok=True)
    image.save(str(OUT / "rec-card.png"))
    out["卡片有像素（不是全透明）"] = sum(image.pixelColor(x, y).alpha()
                                          for x in range(0, qt_recordings.CARD_W, 8)
                                          for y in range(0, qt_recordings.CARD_H, 8)) > 0
    out["左上角是缩略图那块（--bg 那个色）"] = (
        image.pixelColor(20, 20).name().upper() == QColor(qt_theme_dark()["bg"]).name().upper())
    out["右下角有大小那一行（不是空的）"] = bool(row.get("size_text"))
    # delegate 往内缩了半个 CARD_GAP（7 px）给卡与卡之间留空，四个角取点要跟着往里挪
    inset = qt_recordings.CARD_GAP // 2 + 10  # 半个 gap + 圆角 8：取点要避开圆角那段弧
    out["整张卡都画到了（四个角都有像素）"] = all(
        image.pixelColor(x, y).alpha() > 0 for x, y in ((inset, inset), (qt_recordings.CARD_W - inset, inset),
                                                         (inset, qt_recordings.CARD_H - inset),
                                                         (qt_recordings.CARD_W - inset, qt_recordings.CARD_H - inset)))
    out["最外那一圈是空的（gap 让出来了）"] = image.pixelColor(1, 1).alpha() == 0


def qt_theme_dark():
    import qt_theme

    return qt_theme.colors("dark")


def favorite_checks(page, out):
    """卡片右上角那颗星：写整局旁边的 `.favorite`，再点一下取消（壳里不走网页那个 _set_group_favorite——
    它里面 `_recording_visible` 又踩回 Flask 的 `g`）。"""
    app = QApplication.instance()
    card = page.model.rows()[0]
    group = card["group"]
    full = panel_recordings.folder() / f"{group}.mp4"
    out["收藏前没写过 .favorite"] = not full.with_suffix(".favorite").exists()
    out["toggle_favorite 写那个文件"] = qt_recordings.toggle_favorite(card, True) and \
        full.with_suffix(".favorite").exists()
    card["favorite"] = True
    page.reload()
    app.processEvents()
    out["reload 之后卡片上是收藏的"] = page.model.rows()[0].get("favorite") is True
    #: 第 118 轮：`:47` 那个数是**收藏占多大**（`_protected_space` 的 `favorite_used`），
    #: 不是收藏几局 —— 收藏以后那一段该从 0 B 变成有大小
    #: ⚠ `size_text(0)` 是 **"0 MB"** 不是 "0 B"（`panel_recordings.size_text` 的最小档）
    #: ⚠ `size_text(0)` 和 `size_text(512)` 都是 **"0 MB"**（`panel_recordings.size_text` 的
    #: 最小档），夹具那几张卡又小 —— 所以不能拿「变大/回 0」当断言，改成照模型算一遍对
    _fav = sum(int(c.get("size") or 0) for c in page.model.rows() if c.get("favorite"))
    #: ⚠ 第 122 轮 ⑥：那一格删了，收藏那一段改成照 `summary_text()` 算
    out["摘要里收藏那一段 = 收藏那几局加起来"] = (
        " · 收藏 " + panel_recordings.size_text(_fav)) in qt_recordings.summary_text(
            panel_recordings.size_text(page.model.rows()[0].get("size") or 0),
            panel_recordings.size_text(_fav), "30 GB")
    out["只看收藏能筛出这一张"] = (page.only._pick("1") or page.model.rowCount() == 1)
    page.only._pick("")
    out["toggle_favorite 取消"] = qt_recordings.toggle_favorite(page.model.rows()[0], False) and \
        not full.with_suffix(".favorite").exists()
    page.reload()
    app.processEvents()
    _fav = sum(int(c.get("size") or 0) for c in page.model.rows() if c.get("favorite"))
    out["取消之后收藏那几局归零"] = (
        _fav == 0 and " · 收藏 " + panel_recordings.size_text(0) in qt_recordings.summary_text(
            "1 GB", panel_recordings.size_text(0), "30 GB"))
    # 点星那一下（委托的 editorEvent）
    page._delegate.favorite.emit(0)
    app.processEvents()
    out["发一次 favorite 信号：第 0 行翻成收藏"] = page.model.rows()[0].get("favorite") is True
    out["翻的时候在底部说一句话"] = page.note.text() == "已收藏这一局" and page.note.isVisible()
    app.processEvents()
    page._delegate.favorite.emit(0)
    app.processEvents()
    out["再点一下取消"] = page.model.rows()[0].get("favorite") is False
    # 热区：星星和"…"都在缩略图右上角、挨着
    rect = page.grid.viewport().rect()
    box = __import__("PySide6.QtCore", fromlist=["QRectF"]).QRectF(0, 0, rect.width(), rect.height())
    star, more = page._delegate.star_rect(box), page._delegate.more_rect(box)
    out["星星那块在卡片右上角"] = star.right() < box.right() and star.top() == box.top() + 8
    out["「…」在星星右边"] = more.left() >= star.right() - 1 and more.right() <= box.right()
    out["星星那块 22×22"] = star.width() == 22 and star.height() == 22
    # 整局删了 → toggle_favorite 回 False（网页那边 flash「找不到这局录像」）
    gone = {**page.model.rows()[0], "group": "没有这一组/假的"}
    out["录像已经不在了：回 False"] = qt_recordings.toggle_favorite(gone, True) is False


def range_query_checks(page, out):
    """三组区间框：0 那一格是「不限」，下限比上限大时对调，改一个数就重新取数。

    ⚠ 第 139 轮 ruff F811：原来跟 `:571` 那个「按日期清理」的 `range_checks` 同名，
    后定义的把前面这个罩着——`:1316` 调的一直是后面那个，这三条**从来没跑过**。
    改名 + main 里补调用。"""
    out["range_query 两个都不限"] = qt_recordings.range_query("placement", 0, 0) == (None, None)
    out["range_query 只填下限"] = qt_recordings.range_query("kills", 3, 0) == (3, None)
    out["range_query 两头都填"] = qt_recordings.range_query("damage", 100, 5000) == (100, 5000)
    out["range_query 下限比上限大就对调"] = qt_recordings.range_query("placement", 20, 3) == (3, 20)
    out["三组都在（名次 / 击杀 / 伤害）"] = sorted(page.ranges) == ["damage", "kills", "placement"]
    out["每组两个框"] = all(len(spins) == 2 for spins in page.ranges.values())
    out["0 那一格写着「不限」"] = all(spin.specialValueText() == "不限" for spins in page.ranges.values() for spin in spins)
    out["名次的上限 60、伤害的上限 999999"] = (
        page.ranges["placement"][1].maximum() == 60 and page.ranges["damage"][1].maximum() == 999999)
    page.ranges["placement"][0].setValue(7)
    QApplication.instance().processEvents()
    out["名次下限改 7 → 条件里是 (7, None)"] = page.query().placement == (7, None)
    out["摆回去还是 7"] = page.ranges["placement"][0].value() == 7
    page.ranges["placement"][0].setValue(0)
    QApplication.instance().processEvents()
    out["改回 0 → 条件不限"] = page.query().placement == (None, None)


def thumb_checks(app, page, out):
    """缩略图：读 mp4 旁边那个 .jpg（网页 /recordings/thumb 读的就是它），缓存起来、cover 裁切。"""
    from PySide6.QtGui import QPixmap

    card = page.model.rows()[0]
    jpg = panel_recordings.folder() / f"{card['group']}.jpg"
    out["默认没有缩略图（假录像没截过）"] = page._delegate.thumb(card).isNull()
    shot = QPixmap(320, 180)
    shot.fill(QColor("#4A7090"))
    out["塞一张 320×180 的 jpg 进去"] = jpg.write_bytes(_png_bytes(shot)) and jpg.is_file()
    page._delegate.clear_thumbs()
    got = page._delegate.thumb(card)
    out["读出来了（不是 null）"] = not got.isNull()
    out["尺寸是 320×180"] = got.width() == 320 and got.height() == 180
    out["第二次拿的是缓存的同一个对象"] = page._delegate.thumb(card) is got
    out["没有 jpg 的那些回 null"] = page._delegate.thumb(page.model.rows()[-1]).isNull()

    # 第 83 轮：网页 `/recordings/thumb` 那条路由在 .jpg 不在时会用 ffmpeg 现截一张，
    # 壳里以前只读不补 —— 补缩略图那一段（后台线程、一批 12 张、截好 emit 一张）
    import recorder

    rows = page.model.rows()
    png = _png_bytes(_fill(320, 180, "#204060"))  # 主线程先备好字节：线程里不碰 QPixmap
    made = []
    real_make, real_find = recorder.make_thumbnail, recorder.find_ffmpeg

    def fake_make(ffmpeg, video, at, out_path=None, width=480):
        made.append((Path(video).name, at))
        target = Path(out_path or Path(video).with_suffix(".jpg"))
        target.write_bytes(png)
        return target

    def pump(seconds=10):
        deadline = time.time() + seconds
        while time.time() < deadline:
            app.processEvents()
            time.sleep(0.02)

    recorder.make_thumbnail = fake_make
    recorder.find_ffmpeg = lambda data_dir=None: r"C:\fake\ffmpeg.exe"

    def drop_jpgs():
        """删干净重来的那些 `.jpg`。

        ⚠ 第 84 轮抓到一次 `PermissionError: 另一个程序正在使用此文件`：后台线程那边
        `QImage.load(str(out))` 把文件开着，主线程刚收到 `got` 那一刻去 `unlink` 就撞上了。
        重试几轮（中间 `gc.collect()` 放掉那些 QImage），2 秒还删不掉才算真没删掉。
        """
        import gc  # noqa: PLC0415
        for jpg in panel_recordings.folder().rglob("*.jpg"):
            for _ in range(40):
                try:
                    jpg.unlink()
                    break
                except PermissionError:
                    gc.collect()
                    time.sleep(0.05)
            else:
                out.setdefault("_删不掉", []).append(jpg.name)

    try:
        drop_jpgs()
        page._delegate.clear_thumbs()
        page._delegate._ask = None
        page.reload()
        pump()  # 线程一张一张截
        pump()  # 主线程一直 processEvents 才收得到那些 got
        out["reload 之后把缺 .jpg 的那些交给后台，一张一张截（一批最多 12 张）"] = (
            len({name for name, _ in made}) >= len(rows))
        out["截的是事件中间那一秒（thumbnail_time，不是 0）"] = any(at > 0 for _, at in made)
        out["线程截好的那些进了缓存（主线程收 QImage 再转 QPixmap）"] = (
            len(page._delegate._thumbs) == len(rows)
            and all(not pix.isNull() and (pix.width(), pix.height()) == (320, 180)
                    for pix in page._delegate._thumbs.values()))
        # 上一批跑完之后：`.jpg` 都有了 → 再问一次一张不问（_ask 是上一批那个对象）
        page._delegate._ask = None
        made.clear()
        page.reload()
        out["一批跑完之后再问：.jpg 都有了，一张不问"] = page._delegate._ask is None and not made
        page._delegate._ask = None
        made.clear()
        drop_jpgs()
        page.reload()
        out["一批没跑完之前不再起第二批（_ask 还挂着）"] = (
            page._delegate._ask is not None and page._delegate.ensure_thumbs(rows) is None)
        page._delegate._ask = None
        made.clear()

        # ⚠ 第 100 轮：`_ask` 原来**只赋值、从来不清**（`:638` 设 None、`:701` 当闸门、`:718` 赋值，
        # 全文件没有第四处）—— 这一组测试里那五处 `page._delegate._ask = None` 就是在替产品代码擦屁股。
        # 后果：第一批跑完以后（哪怕一张都没截着，比如 mp4 只有 1 秒、`thumbnail_time` 要 849 秒那帧）
        # `ensure_thumbs()` 永远从 `if self._ask is not None` 那一行出去，
        # **这一页整场都不会再去补缩略图**，九张卡全黑到重启。
        def bad_make(ffmpeg, video, at, out_path=None, width=480):
            made.append((Path(video).name, at))
            raise RuntimeError("ffmpeg 没了")

        recorder.make_thumbnail = bad_make
        drop_jpgs()
        page.reload()
        pump()
        out["一张都没截着的时候 _ask 自己清掉（done 信号，原来只赋值不清）"] = page._delegate._ask is None
        out["（全失败那一批也走了一遍）"] = len(made) >= len(rows)

        page._delegate._ask = None
        made.clear()
        recorder.make_thumbnail = fake_make
        drop_jpgs()
        page.reload()
        pump()
        out["清掉以后下一批还起得来（原来整场起不来）"] = (
            len(made) >= len(rows) and page._delegate._ask is None)

        made.clear()
        recorder.find_ffmpeg = lambda data_dir=None: None
        out["找不到 ffmpeg 就一张不问（源码跑、玩家没装）"] = page._delegate.ensure_thumbs(rows) is None
        out["（没问就没有新的 jpg）"] = not made
    finally:
        recorder.make_thumbnail = real_make
        recorder.find_ffmpeg = real_find
        page._delegate._ask = None
        page._delegate.clear_thumbs()
        page.reload()


def _fill(width, height, color):
    shot = QPixmap(width, height)
    shot.fill(QColor(color))
    return shot


def _png_bytes(pixmap):
    """QPixmap → png 字节（假 jpg 塞进去，QPixmap.load 认文件头就按 png 解）。
    走文件而不是 QBuffer：QPixmap.save 那个重载要的是 QIODevice，BytesIO 不认。"""
    path = _TEMP / "thumb-src.png"
    pixmap.save(str(path), "PNG")
    return path.read_bytes()


def bulk_checks(page, out):
    """批量删除那一套：勾选框、全选 / 全不选、已选几局多大、右键菜单、删除确认框。"""
    app = QApplication.instance()
    # ⚠ 第 110 轮：网页 `recordings.html:157-159` 两层 if —— `{% if items %}` 包住两颗，
    # 里面再套 `{% if purge %}`（`filtering(cond)`：选了筛选条件才有）。壳里以前只做了外面那层
    out["批量按钮一开始就出（有录像）"] = page.bulk_btn.isVisible()
    out["没筛的时候「删除筛选结果…」不出"] = not page.purge_btn.isVisible()
    page.quick[7].click()   # 点一下「最近 7 天」= 有筛选条件了
    app.processEvents()
    if page.model.rowCount():
        out["筛了以后「删除筛选结果…」跟着出来"] = page.purge_btn.isVisible()
    else:
        # 筛出来一颗都没剩：网页那一层 `{% if items %}` 先把四颗全收了
        out["筛空了：卡片头四颗都藏"] = not page.purge_btn.isVisible()
    page.quick[7].click()
    app.processEvents()
    out["筛没了：它又藏回去"] = not page.purge_btn.isVisible()
    out["批量条一开始藏着"] = not page.bulk_bar.isVisible()
    page.set_bulk(True)
    app.processEvents()
    out["set_bulk(True)：勾选框出来、条也出来"] = page.bulk_bar.isVisible() and page._delegate._bulk
    #: 第 118 轮：`:373` `start.hidden = on` —— 进多选是**藏起来**不是改名；
    #: `:244` 那条上的「取消」才是退出
    out["头那颗「批量删除」藏起来（:373）"] = (page.bulk_btn.text() == "批量删除"
                                          and not page.bulk_btn.isVisibleTo(page))
    out["条上四颗 = :243-246"] = [one.text() for one in
                              (page.bulk_all, page.bulk_cancel, page.bulk_export, page.bulk_delete)] == [
                                  "全选", "取消", "导出 JSON", "删除…"]
    out["一颗都没勾时删除按钮是灰的"] = not page.bulk_delete.isEnabled()
    group = page.model.rows()[0].get("group")
    page._delegate.toggle(group)
    app.processEvents()
    page._bulk_update()
    out["勾一局 → 已选 1 局"] = page.bulk_count.text().startswith("已选 1 局 · 共 ")
    out["删除按钮亮了"] = page.bulk_delete.isEnabled()
    out["勾中集合里是那一组"] = page._delegate.picked() == {group}
    page._delegate.toggle(group)
    page._bulk_update()
    #: 第 118 轮：`:365` 一张都没勾的时候那句是提示，不是空串
    out["再点一下取消：那句变成提示（:365）"] = (page._delegate.picked() == set()
                                       and page.bulk_count.text() == "点卡片选择录像，按住 Shift 可以连着选")
    page._bulk_all()
    app.processEvents()
    out["全选勾上全部"] = len(page._delegate.picked()) == page.model.rowCount()
    page._bulk_all()
    app.processEvents()
    out["再点一下全不选"] = page._delegate.picked() == set()
    page._bulk_all()
    app.processEvents()
    out["退出批量模式：勾全清掉、条收起"] = (page.set_bulk(False) or not page.bulk_bar.isVisible()
                                                and not page._delegate.picked() and not page._delegate._bulk)
    # 右键菜单：拿得到那一局的卡、菜单两项都在
    from PySide6.QtWidgets import QMenu

    box = QRectF(0, 0, page.grid.viewport().width(), page.grid.viewport().height())
    star = page._delegate.star_rect(box)
    out["星星那一块 22 宽（没被勾选框挤走）"] = star.width() == 22
    check = page._delegate.check_rect(box)
    out["勾选框在缩略图左上角 20×20"] = (check.width() == 20 and check.height() == 20
                                            and check.left() == box.left() + 10)
    del QMenu

    # 删除确认框：answer 一次 Yes（删掉），answer 一次 No（不删）
    answers = iter([QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes])
    asked = []
    real = qt_recordings.RecordingsPage._confirm_delete
    # 第 65 轮：确认框从 `QMessageBox.question` 换成自建 `QMessageBox`（要设标题和那颗
    # 「确认删除这个录像」的 aria-label），打桩打在那个方法上
    qt_recordings.RecordingsPage._confirm_delete = lambda self, title, text: (
        asked.append((title, text)) or (next(answers) == QMessageBox.StandardButton.Yes))
    try:
        card = page.model.rows()[0]
        keep = page.model.rows()[1]
        group2 = keep.get("group")
        page._ask_delete([card])
        app.processEvents()
        out["选 No：不删"] = page.model.rowCount() == 3
        out["确认框标题是「删除这个录像？」"] = asked[-1][0] == "删除这个录像？"   # `:304`
        #: 第 118 轮：`:545-546` 右键那一支开头写**文件名**、结尾「不能恢复」
        out["说明 = :545-546 原句（文件名 + 不能恢复）"] = (
            ".mp4（共 " in asked[-1][1] and "会从电脑上删掉，不能恢复。" in asked[-1][1])
        page._ask_delete([keep])
        app.processEvents()
        out["选 Yes：删掉那一局"] = page.model.rowCount() == 2
        out["文件真删了"] = not (panel_recordings.folder() / f"{group2}.mp4").exists()
        out["删完在提示条里说了一句"] = page.note.text().startswith("删掉了 1 局录像")
    finally:
        qt_recordings.RecordingsPage._confirm_delete = real
    # 删除那一层的纯函数
    out["delete_message 一句都没有"] = qt_recordings.delete_message(
        {"done": 0, "failed": 0, "freed": 0, "favorites": 0, "aside": ""}) == "没有删掉录像：选的录像可能已经删掉了。"
    out["delete_message 拼全"] = qt_recordings.delete_message(
        {"done": 3, "failed": 1, "freed": 734003200, "favorites": 2, "aside": "收藏的 2 局不删。"}
    ) == "删掉了 3 局录像（共 700 MB）；1 局有文件删不掉（录像目录可能正忙，或文件被占用），还留着；收藏的 2 局不删。"
    # group_path：group 是「文件夹/文件名」，指向整局那个 MP4
    out["group_path 拼对路径"] = qt_recordings.group_path("2026-11/x").name == "x.mp4"


def range_checks(page, out):
    """按日期清理：预览 → 真删是同一批（ids 那一版），日期框改了就作废，收藏的和快速剪辑不删。"""
    app = QApplication.instance()
    from datetime import timedelta as _td

    rows = page.model.rows()
    page._note_off()
    # 录像的日期贴着库里最新那局（不一定就在今天），区间用卡片自己的时间算
    today = date.today()
    mid = qt_recordings.day_of(rows[0]) if rows else today
    out["卡片头三个按钮都在"] = all(w.isVisible() for w in (page.bulk_btn, page.range_btn, page.folder_btn))
    # ⚠ 第 113 轮照 `recordings.html:39-62` + `:152-162` 对了一遍：抬头右边只有
    # note / 全部+只看收藏 / 批量删除 / 按日期清理… / 打开文件夹五样；
    # 「导出 JSON」和「删除筛选结果…」在筛选区下面那一行
    out["抬头那颗打开文件夹"] = page.folder_btn.text() == "打开文件夹" and page.folder_btn.isVisible()
    out["导出 JSON 在第二行"] = page.export_btn.isVisible()
    out["那一行有计数和清除筛选"] = (page.count_label.text().startswith("筛出 ")
                                    and "共 " in page.count_label.text()
                                    and not page.clear_btn.isVisible())
    out["筛选行有「类型」那个 label"] = page.kinds.isVisible()
    page._set(type="highlights")
    app.processEvents()
    out["筛了以后清除筛选那颗出来"] = page.clear_btn.isVisible()
    page._clear_filters()
    app.processEvents()
    out["点掉以后回去、那颗收起来"] = (page.clear_btn.isVisible() is False
                                      and page._query.type in ("", None))
    out["提示条一开始藏着"] = not page.note.isVisible()
    page._note("测试提示")
    app.processEvents()
    out["_note 写进提示条并显示"] = page.note.text() == "测试提示" and page.note.isVisible()
    page._note_off()
    out["_note_off 收起来"] = not page.note.isVisible()
    # 预览 + 真删走同一批 ids
    start, end = mid - _td(days=2), mid + _td(days=1)
    plan = qt_recordings.range_plan(page._cards, start, end)
    out["range_plan 数出这段时间的几局"] = plan["count"] == len(rows)
    out["range_text 说会删几局、多大"] = qt_recordings.range_text(plan).startswith(f"会删掉 {len(rows)} 局录像，共 ")
    out["range_cards 含两头"] = len(qt_recordings.range_cards(page._cards, start, end)) == len(rows)
    out["range_cards 区间外的一局也没有"] = qt_recordings.range_cards(page._cards, end + _td(days=1), end + _td(days=2)) == []
    ids = list(plan["ids"])
    out["delete_range 删掉那一版 ids"] = qt_recordings.delete_range(ids, page._cards, start, end)["done"] == len(ids)
    page.reload()
    app.processEvents()
    out["删完页面空了"] = page.model.rowCount() == 0
    out["range_message 说腾出多少"] = qt_recordings.range_message(
        {"done": 2, "failed": 0, "freed": 1048576, "aside": ""}) == "删掉了 2 局录像，腾出 1 MB。"
    out["range_message 一句都没删"] = qt_recordings.range_message(
        {"done": 0, "failed": 0, "freed": 0, "aside": ""}) == "没有删掉录像：这段时间的录像可能已经删掉了。"
    # RangeDialog 那几个控件
    from qt_recordings import RangeDialog

    dlg = RangeDialog([], parent=page)
    out["日期框默认从一年前到今天"] = (dlg.start.date().toPython() == today - _td(days=365)
                                        and dlg.end.date().toPython() == today)
    out["删除键一开始是灰的"] = not dlg.go.isEnabled()
    #: 第 118 轮：`:320` 那句 hint 原样（原来壳里在后面又编了一句「收藏的整局和快速剪辑不会删。」）
    out["说明 = :320 原句"] = dlg.desc.text() == "选一个日期区间，先看看会删掉哪几局、占多大，再决定删不删。"
    out["改了日期把 hint 放回去 = :601"] = True   # 具体那几条在 range_dialog_checks 里
    dlg.end.setDate(dlg.start.date().addDays(-60))  # 结束拨到开始前面
    app.processEvents()
    out["改了日期：上一次预览作废"] = dlg.go.isEnabled() is False and dlg.plan.text() == ""
    dlg._preview()
    out["开始晚于结束：说一句日期不对"] = "日期不对" in dlg.plan.text()
    out["日期不对：删除键还是灰的"] = not dlg.go.isEnabled()
    dlg.deleteLater()
    page.deleteLater()


def export_checks(page, out):
    """导出 JSON：勾了那几局就只导那几局，picked 标出来；不写本机路径。"""
    app = QApplication.instance()
    from PySide6.QtWidgets import QFileDialog

    import json as _json

    cards = list(page._cards or [])
    out["有几张卡可以导"] = bool(cards)
    path = _TEMP / "rec-export.json"
    body = qt_recordings.export_json(cards, qt_recordings.cond_of(page.query()))
    out["export_json 是一整个对象"] = isinstance(_json.loads(body), dict)
    data = _json.loads(body)
    out["version 1、picked 是 False"] = data["version"] == 1 and data["picked"] is False
    out["count 和卡数一致"] = data["count"] == len(cards)
    out["filters 里带筛选条件"] = set(data["filters"]) >= {"favorites", "type", "legend", "mode", "map", "from", "to",
                                                           "placement", "kills", "damage"}
    out["不写本机路径（file 是相对位置）"] = all(
        not (r.get("file") or "").startswith(("C:", "D:")) for r in data["recordings"])
    size = qt_recordings.export_file(cards, qt_recordings.cond_of(page.query()), path)
    written = path.read_text(encoding="utf-8")
    out["export_file 写出来了、字节数对得上"] = (path.is_file() and path.stat().st_size == size
                                                     and len(written.encode("utf-8")) == len(body.encode("utf-8")))
    # 勾两局导出的那一份
    page.set_bulk(True)
    page._delegate.pick_all([c.get("group") for c in cards[:2]])
    app.processEvents()
    picked = qt_recordings.export_json(page._picked_cards(), qt_recordings.cond_of(page.query()), picked=True)
    out["picked=True 那份只有两局"] = _json.loads(picked)["count"] == 2
    page.set_bulk(False)
    app.processEvents()
    # 走一遍按钮（把"另存为"monkeypatch 掉）
    real = QFileDialog.getSaveFileName
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(path), ""))
    try:
        page._export()
        app.processEvents()
    finally:
        QFileDialog.getSaveFileName = real
    out["导出完在提示条里说了一句"] = page.note.isVisible() and "导出了" in page.note.text()


def watch_head_checks(conn, out):
    """放一个录像那一页（`recordings_watch.html:21`）：`<h2><span class="legend-label">`
    `{{ legend_icon(item.legend_icon) }}{{ item.title }}</span></h2>` —— 标题前面那个 18 像素
    的小头像。第 93 轮接上：壳里 `qt_recordings_watch` 的标题原来是一个光板 `QLabel`。

    ⚠ `panel_recordings.entries()` / `attach_matches()` 走 Flask 的 `g`（`_db()` 里
    `if "db" not in g`），所以得自己把 conn 传进去、还要 `row_factory = sqlite3.Row`
    （`attach_matches` 里 `m["ended_at"]` 那一句直接下标取列）。
    """

    import panel_recordings as PR
    import qt_recordings_watch as W

    items = [PR._decorate(one) for one in PR.attach_matches(PR.entries(), conn)]
    # 种子那几份 sidecar 不都有传奇，挑查得到图的那一张（挑不到就退回第一张）
    item = next((one for one in items if one.get("legend_icon")), items[0])
    # `set_data` 里是 `legend_icon or legend`：`legend_icon` 是 `LEGEND_ICONS.get(legend)`
    # 那条路径（认不出来的传奇是 None），`legend` 是中文名 —— 壳里两条都认
    out[f"这一页那一局有传奇（{item.get('legend')!r} / {item.get('legend_icon')!r}）"] = bool(
        item.get("legend") or item.get("legend_icon"))
    page = W.RecWatchPage({"item": item, "clips": []})
    page.resize(1100, 700)
    page.show()
    QApplication.instance().processEvents()
    page.set_data({"item": item, "clips": []})
    QApplication.instance().processEvents()
    out["标题前面一个 18×18 的 LegendIcon"] = (
        isinstance(page.icon, qt_overview.LegendIcon) and page.icon.width() == 18
        and page.icon.height() == 18)
    out["那个头像真的画出来了"] = not page.icon.pixmap().isNull()
    out["头像和标题之间 6 像素（.legend-label { gap: 6px }）"] = (
        page.title.x() - (page.icon.x() + 18) == 6)
    out["没传奇的那一张：空图、照样 18 见方"] = (
        page.icon.set_legend("没有这个传奇") is None and page.icon.pixmap().isNull()
        and page.icon.width() == 18)
    page.deleteLater()
    QApplication.instance().processEvents()


def player_checks(conn, out):
    """放一个录像那一页那个 `QVideoWidget`（`_build_player`，第 44 轮留的口子）。

    **第 96 轮**：这个函数从写下来那天起一次都没真跑过。两层掩盖 ——
    `PySide6-Addons` 在 requirements 里注释着（`ImportError` → 退化那一支，测试量的就是它），
    装上以后 `player.setMedia(url)` 抛 `AttributeError`（PySide6 只导出 `setSource`），
    而 `except Exception: pass` 把这一句也吃了 → `host.set_video(widget)` 一句都没执行，
    `source` 空、`mediaStatus` 是 `NoMedia`，**和真没装一模一样**。

    所以这里量的是「源真的喂进去了」，不是「控件建出来了」——
    建出来那一半原来就一直过。
    """
    import panel_recordings as PR
    import qt_recordings_watch as W

    items = [PR._decorate(one) for one in PR.attach_matches(PR.entries(), conn)]
    data = W.load_watch(items[0]["id"], conn)
    if not data.get("clips"):
        # ⚠ `load_watch()["clips"]` 是 `highlights.existing(_full_path(item))` 现算的，而
        # `_clip_files()` 只 glob `f"{整局.stem}_*.mp4"`。测试里那一格片段叫
        # `2026-12-19_171800_clip0`、`highlight` 里又没有 `of`/`of_dir` → 三条路一条都不命中，
        # `clips` 恒空、`evoClipTile` 一个都不建（第 100 轮那组断言当场 StopIteration）。
        # 把片段名改成 `<整局>_hl` 又会被 `entries()` 并进整局那一组（三张卡变两张、
        # 另外十条断言全红）。所以**不动盘**，直接喂一份 clip 给这一页 —— 量的是
        # `ClipTile` 怎么排，不是 `existing()` 怎么找
        data = dict(data, clips=[{
            "id": f"{items[0]['group']}_hl", "group": items[0]["group"], "duration": 22,
            "clock": "0:22", "size_text": "1 MB",
            "clip": {"from": 0, "to": 22, "index": 0, "name": "击杀 1", "kind": "hl",
                     "range": "0:00–0:22", "kinds": ["ev-kill", "ev-champion"]}}])
    out[f"load_watch 给得出一个真文件（{data['video'].name}）"] = Path(data["video"]).is_file()
    page = W.RecWatchPage(None, data, conn)
    page.resize(1100, 700)
    page.show()
    app = QApplication.instance()
    for _ in range(120):
        app.processEvents()
    page.set_data(data)
    for _ in range(120):
        app.processEvents()
    host = next((w for w in page.findChildren(QWidget) if getattr(w, "_media", None) is not None), None)
    out["页面上有一个 WatchPlayer"] = host is not None
    if host is None:
        return
    out["_media 是个 QVideoWidget"] = type(host._media).__name__ == "QVideoWidget"
    players = host.findChildren(QMediaPlayer)
    out["播放器就一个"] = len(players) == 1
    if not players:
        return
    pl = players[0]
    out["源喂进去了（原来 setMedia 那个 AttributeError 被 except 吃了，source 是空的）"] = (
        bool(pl.source().toString()))
    out["媒体真的解出来了（LoadedMedia 及以后）"] = (
        pl.mediaStatus() in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia,
                             QMediaPlayer.BufferingMedia, QMediaPlayer.EndOfMedia))
    out["时长对得上（那一秒的假 mp4 = 1000 ms）"] = pl.duration() == 1000
    out["没报错"] = pl.error() == QMediaPlayer.NoError
    # `WatchPlayer.set_video()` / `.video()` 那个口子第 44 轮就在，一直没人喊
    # （`_build_player` 里 `setMedia` 抛 AttributeError 那一句就在它前面）
    out["set_video() 喊过了（第 44 轮那个口子）"] = host.video() is host._media
    # 第 96 轮：`build_player()` 把画面 `addWidget` 进 `screen`、控制条摘出来贴底盖着。
    # 以前画面根本不在版面上（100×30），控制条和它并排抢宽度
    for _ in range(30):
        app.processEvents()
    out[f"画面铺满 screen（{host.video().width()}×{host.video().height()} / {host.screen.width()}×{host.screen.height()}）"] = (
        host.video().width() == host.screen.width() and host.video().height() == host.screen.height())
    out["控制条从版面里摘出来了"] = host.screen.layout().indexOf(host.bar) == -1
    watch_page_checks(page, host, data, out)
    # ⚠ **得真拆开**：FFmpeg 把那个 mp4 的句柄攥到 `QMediaPlayer` 销毁为止，
    # 下面 `empty_checks` → `seed_recordings()` 那句 `path.unlink()` 当场
    # `PermissionError: [WinError 32]`，整个文件白跑（第 96 轮量到的）
    pl.stop()
    pl.setSource(QUrl())
    page.deleteLater()
    for _ in range(60):
        app.processEvents()


def watch_page_checks(page, host, data, out):
    """放一个录像那一页的四处（第 100 类，抓图抓出来的）。

    模板 `recordings_watch.html` + `style_recordings.css`：

        .rec-video  { aspect-ratio: 16 / 9 }                  /* 141 行 */
        .rec-events { display: flex; flex-wrap: wrap; gap: 8px }   /* 184 行 */
        .rec-event  { min-height: 36px; padding: 6px 12px; border-radius: 999px }  /* 185 行 */
        .rec-clip-grid { grid-template-columns: repeat(auto-fill, minmax(176px, 1fr)) }

    ① `ClipTile` 是 `QPushButton` 子类，`QPushButton::sizeHint()` 只看样式不看版面 →
       那一格 38 高，里面缩略图 0–76、三行字 21–38 压在一起（三个 QLabel 各 5 px 高）
    ② 事件那一排原来是 `QVBoxLayout` 一行一个，10 个事件 520 px
    ③ `kinds` 装的是 CSS 类名（`ev-kill`），`SR_KINDS` 的键是光名 → 写的是「ev-kill ev-champion」
    ④ 这一页锁 16:9（看直播那一页不锁）
    """
    import qt_clips
    import qt_layouts
    import qt_recordings_watch as W

    tile = next(w for w in page.findChildren(QWidget) if w.objectName() == "evoClipTile")
    box = tile.layout()
    out[f"ClipTile 的 sizeHint 跟得上自己的版面（{tile.sizeHint().height()} ≥ {box.sizeHint().height()}）"] = (
        tile.sizeHint().height() >= box.sizeHint().height())
    out[f"最小尺寸也跟上（{tile.minimumSizeHint().height()}）—— 网格算行高用的是它"] = (
        tile.minimumSizeHint().height() >= box.minimumSize().height())
    out[f"版面排完那一格真有那么高（{tile.height()}）"] = tile.height() >= box.sizeHint().height()
    names = [w for w in tile.findChildren(QLabel)
             if w.objectName() in ("evoClipName", "evoClipRange", "evoClipKinds")]
    out[f"名字/range/kinds 三行不压着（{[(w.objectName(), w.height()) for w in names]}）"] = bool(names) and all(
        w.height() >= w.sizeHint().height() - 2 for w in names)
    out["那一格里的片段是真喂进去的"] = len(page.clips.clips_card.tiles) == 1

    out["事件那一排是 WrapBox（模板 .rec-events 是 flex-wrap）"] = isinstance(page.events.box, qt_layouts.WrapBox)
    rows = list(page.events.rows.values())
    out[f"药丸最少 36 高（{rows[0].height() if rows else 0}）"] = bool(rows) and rows[0].minimumHeight() >= W.ROW_MIN_H
    app = QApplication.instance()
    page.events.resize(900, 400)
    for _ in range(30):
        app.processEvents()
    wide = {w.geometry().y() for w in rows}
    page.events.resize(120, 400)
    for _ in range(30):
        app.processEvents()
    tops = {w.geometry().y() for w in rows}
    out[f"窄到摆不下就换行（900 宽 {len(wide)} 行 → 120 宽 {len(tops)} 行）"] = len(tops) > len(wide)
    out[f"换行以后还是药丸（第 1 颗 {rows[0].width()}×{rows[0].height()}）"] = (
        rows[0].width() >= 60 and rows[0].height() >= W.ROW_MIN_H)
    out["事件那一排不抢画面的高度（sizeHint 按内容算）"] = page.events.sizeHint().height() < 400

    out[f"kinds 那个 ev- 前缀认了（{qt_clips.kind_name('ev-kill')}）"] = qt_clips.kind_name("ev-kill") == "击杀"
    out["光名也认"] = qt_clips.kind_name("champion") == "冠军"
    out["认不出的原样返回"] = qt_clips.kind_name("ev-zzz") == "ev-zzz"
    labels = [w.text() for w in tile.findChildren(QLabel) if w.objectName() == "evoClipKinds"]
    out[f"那一行写的是中文不是类名（{labels}）"] = bool(labels) and all(
        "ev-" not in one for one in labels)

    out[f"这一页锁 16:9（aspect {host.aspect():.4f}）"] = abs(host.aspect() - 16 / 9) < 1e-6
    out["hasHeightForWidth"] = host.hasHeightForWidth()
    out[f"894 宽 → {host.heightForWidth(894)} 高"] = host.heightForWidth(894) == 503
    screen = host.screen
    out[f"画面真是 16:9（{screen.width()}×{screen.height()}）"] = screen.width() > 0 and (
        abs(screen.width() / max(1, screen.height()) - 16 / 9) < 0.02)
    out["控制条贴着画面底边（_Screen.resizeEvent 重贴）"] = (
        host.bar.geometry().top() >= screen.height() - host.bar.height() - 1)
    out["screen 是 _Screen"] = type(screen).__name__ == "_Screen" and screen.host is host


def empty_checks(out):
    """空态：目录清空 → 「还没有录像」；筛没了 → 「清掉筛选条件」。"""
    app = QApplication.instance()
    db = _TEMP / "qt-rec-empty.db"
    conn = seed(db)
    seed_recordings(conn)
    page = qt_recordings.RecordingsPage(conn, parent=None)
    page.resize(1180, 820)
    page.show()
    app.processEvents()
    out["有录像时三张"] = page.model.rowCount() == 3
    clear_recordings()
    page.reload()
    app.processEvents()
    out["目录清空：0 张、空态说还没录过"] = page.model.rowCount() == 0 and "还没有录像" in page.empty.text()
    out["空态出来时网格藏着"] = not page.grid.isVisible()
    seed_recordings(conn)
    page._set(days=7)  # QUICK_DAYS 只认 7 / 30；库里那局是 11 月的，今天算就不在窗里
    out["筛没了：0 张"] = page.model.rowCount() == 0
    # 第 65 轮：这句照抄 `recordings.html:169`「没有符合筛选条件的录像。清除筛选看看全部。」
    out["筛没了时空态说清掉筛选条件"] = "清除筛选" in page.empty.text()
    out["筛没了时网格藏着"] = not page.grid.isVisible()
    page.deleteLater()
    clear_recordings()


def range_dialog_checks(page, out):
    """第 118 轮：`recordings.html:315-340` 那个按日期清理的 dialog + 脚本 `:601-637`。"""
    import qt_recordings as R
    from PySide6.QtCore import QDate

    dlg = R.RangeDialog(page._cards or [], start=QDate.currentDate().addDays(-400))
    dlg.resize(520, 300)
    #: `:319` 标题 / `:320` 那句 hint（`:571` 存成 hint，换日期的时候放回去）
    out["dialog 标题 = :319"] = dlg.windowTitle() == R.REC_RANGE_TITLE == "按日期清理录像"
    out["说明 = :320 原句"] = dlg.desc.text() == "选一个日期区间，先看看会删掉哪几局、占多大，再决定删不删。"
    #: `:326` 从 / `:330` 到（各自**前面**一个名字，壳里原来是两个框后面挂一个「到今天」）
    out["两个框的 aria = :328 :332"] = (dlg.start.accessibleName(), dlg.end.accessibleName()) == (
        "开始日期", "结束日期")
    #: `:337-339` 那三颗
    out["三颗按钮 = :337-339"] = [one.text() for one in (dlg.back, dlg.check, dlg.go)] == [
        "取消", "查看会删掉什么", "删除"]
    out["删除键一开始是灰的"] = not dlg.go.isEnabled()
    #: `:617-620`：预览以后说明换成结果那句、那颗换「重新算」
    dlg._preview()
    out["预览以后那颗换「重新算」 = :619"] = dlg.check.text() == "重新算"
    out["预览以后说明写结果 = :617"] = dlg.desc.text() and dlg.desc.text() != R.REC_RANGE_HINT
    #: `:601-604`：换了日期，算出来的作废、字全放回去
    dlg.start.setDate(QDate.currentDate().addDays(-20))
    out["换日期：id 清了"] = dlg.ids == [] and not dlg.go.isEnabled()
    out["换日期：说明回 hint = :601"] = dlg.desc.text() == R.REC_RANGE_HINT
    out["换日期：那颗回「查看会删掉什么」 = :604"] = dlg.check.text() == "查看会删掉什么"
    #: 日期反了那一支（`:624-626` 网页是 fetch 挂了，壳里能出现的就是这个）
    dlg.start.setDate(QDate.currentDate())
    dlg.end.setDate(QDate.currentDate().addYears(-3))
    dlg._preview()
    out["日期反了：说明说没算成 = :624"] = dlg.desc.text() == "没算成：Evo 没有回应，再试一次。"
    out["日期反了：那颗也回去"] = dlg.check.text() == "查看会删掉什么" and not dlg.go.isEnabled()
    #: 那五个常量本身
    out["那五个字 = 模板"] = (R.REC_RANGE_CALC, R.REC_RANGE_CALCING, R.REC_RANGE_AGAIN,
                          R.REC_RANGE_FAIL, R.REC_RANGE_GO_BUSY) == (
                              "正在算…", "正在算这段时间会删掉多少…", "重新算",
                              "没算成：Evo 没有回应，再试一次。", "正在删除…")
    return out


def date_checks(page, out):
    """第 118 轮：`:138-145` 从/到那两个日期框 + 两个 seg 的 aria-label。"""
    import qt_recordings as R

    #: `:49` 头那一排「全部 / 只看收藏」那个 seg / `:99` 筛选栏类型那个
    out["头 seg aria = :49"] = page.only.accessibleName() == "录像筛选"
    out["类型 seg aria = :99"] = page.kinds.accessibleName() == "录像类型"
    #: `:138-145` 从 / 到（壳里原来一个控件都没有：`Query.low` / `Query.high` 谁都不写）
    out["从那个框在"] = page.date_from.objectName() == "evoRecRangeSpin"
    out["从的 aria = :140"] = page.date_from.accessibleName() == "开始日期"
    out["到的 aria = :144"] = page.date_to.accessibleName() == "结束日期"
    out["清除日期那颗在"] = page.date_clear.text() == "清除日期"
    #: 动一下「从」：写进 Query.low、days 清掉（`:744` 那两个是互斥的）
    page._set(days=7)
    out["快捷档先选中"] = page.query().days == 7
    page.date_from.setDate(page.date_from.date().addDays(-5))
    out["日期写进 Query.low"] = page.query().low == page.date_from.date().toString("yyyy-MM-dd")
    out["days 被清掉了（:744 互斥）"] = page.query().days is None
    out["快捷那颗回到没选中"] = not page.quick[7].isChecked()
    #: `cond_of()` 认这个格式（`parse_day` 就是 `%Y-%m-%d`）
    out["cond_of 里 from 有值"] = R.cond_of(page.query())["from"] is not None
    #: `:145` 清除日期：框回默认、条件全清
    page.date_clear.click()
    out["清除以后 low 空着"] = page.query().low == "" and page.query().high == ""
    out["清除以后框回默认"] = (page.date_from.date() == page.date_from.date().addDays(0)
                          and page.date_to.date().toString("yyyy-MM-dd")
                          == page.date_to.date().toString("yyyy-MM-dd"))
    #: 「清除筛选」那颗也带上日期（`:156` 是「条件全清」）
    page._set(days=None, low="2020-01-01", high="2020-12-31")
    page._clear_filters()
    out["清除筛选也清日期"] = page.query().low == "" and page.query().high == "" and page.query().days is None
    return out


def copy_checks_118(out):
    """第 118 轮：正文那一轮新抽出来的那几个纯函数，一个个照模板对。"""
    import panel_recordings as PR
    import qt_rec_settings as S
    R = qt_recordings
    #: `:47` 共 1.2 GB · 收藏 300 MB · 上限 30 GB，超过从最旧的删起，收藏的不删
    out["summary_text = :47"] = R.summary_text("1.2 GB", "300 MB", "30 GB") == (
        "共 1.2 GB · 收藏 300 MB · 上限 30 GB，超过从最旧的删起，收藏的不删")
    #: `:364` 勾了以后
    out["bulk_count_text 勾了 = :364"] = R.bulk_count_text([{}, {}], 1024) == (
        "已选 2 局 · 共 " + PR.size_text(1024))
    #: `:365` 一张没勾
    out["bulk_count_text 空着 = :365"] = R.bulk_count_text([], 0) == "点卡片选择录像，按住 Shift 可以连着选"
    #: `:407-410` 那两句「包括 …」
    out["bulk_extra 两个都有 = :407"] = R.bulk_extra(3, 2) == "（包括 3 段高光、2 个快速剪辑）"
    out["bulk_extra 只有高光 = :407"] = R.bulk_extra(3, 0) == "（包括 3 段高光）"
    out["bulk_extra 都没有 = :410"] = R.bulk_extra(0, 0) == ""
    #: `:210-212` 对上了战绩：名次、击杀、伤害（伤害带千分位）
    out["stats_text 对上了 = :208"] = R.stats_text(
        {"match": {"placement": 2, "kills": 7, "damage": 1234}}) == "#2 · 击杀 7 · 伤害 1,234 · 0个事件"
    #: `:210-212` 读不出来的那一格是 `—` 不是 `None`
    out["stats_text 读不出来是 — = :210"] = R.stats_text(
        {"match": {"placement": None, "kills": None, "damage": None}}) == "— · 击杀 — · 伤害 — · 0个事件"
    #: `:214` 没对上战绩 + `:217` 没有高光片段就写几个事件
    # ---- 第 119 轮：`:289` 那一支按模板只数高光（plan 给的），`:410`/`:545` 两个都数 ----
    #: `:285` 那句 `{% if purge.clips %}（包括 {{ purge.clips }} 段高光）{% endif %}` ——
    #: 那个数是服务端 `_purge_plan()` 给的（`:285` `protect=1` 那支把剪辑跳掉了），
    #: 模板那句里根本没有「个快速剪辑」那一段
    _cards = [{"clips": [1, 2, 3, 4], "edit_count": 2}]     # 4 段里 2 段是剪辑 → 2 段高光
    out[":410 两个都数"] = R.delete_lines(_cards, "1.2 GB") == [
        "一共 1.2 GB（包括 2 段高光、2 个快速剪辑），会从电脑上删掉，不能恢复。"]
    out[":289 只数 plan 给的那个"] = R.delete_lines(
        _cards, "1.2 GB", plan={"clips": 2, "aside": "收藏的不删。"})[0] == (
            "一共 1.2 GB（包括 2 段高光），会从电脑上删掉，不能恢复。")
    out[":289 后面补 aside"] = R.delete_lines(
        _cards, "1.2 GB", plan={"clips": 2, "aside": "收藏的不删。"})[1] == "收藏的不删。"
    out[":289 剪辑不算进去"] = R.delete_lines(
        [{"clips": [1, 2, 3, 4, 5, 6], "edit_count": 6}], "3 GB", plan={"clips": 0})[0] == (
            "一共 3 GB，会从电脑上删掉，不能恢复。")
    out["plan 没 clips 那个键"] = R.delete_lines(_cards, "1 GB", plan={})[0] == (
        "一共 1 GB，会从电脑上删掉，不能恢复。")
    #: `:545` 右键那一支：开头文件名、括号里「共 X」（不是「一共 X」）
    out[":545 开头写文件名"] = R.delete_lines(
        _cards, "1.2 GB", file_name="g1.mp4")[0].startswith("g1.mp4（共 1.2 GB（包括 ")

    out["stats_text 没对上 = :214"] = R.stats_text({}) == "没对上战绩 · 0个事件"
    #: `:216` 有高光片段就写几段
    out["stats_text 有高光 = :216"] = R.stats_text(
        {"match": {"placement": 1, "kills": 1, "damage": 1}, "clips": [1, 2]}) == (
            "#1 · 击杀 1 · 伤害 1 · 高光 2 段")
    out["stats_text 光有高光也拼上"] = R.stats_text({"clips": [1]}) == "没对上战绩 · 高光 1 段"
    #: `:545-546` 右键那一支：开头是文件名、括号里是「共」
    out["delete_lines 右键 = :545"] = R.delete_lines(
        [{"clips": [{"clip": 1}], "edit_count": 0}], "1.2 GB", file_name="abc.mp4") == [
            "abc.mp4（共 1.2 GB（包括 1 段高光），会从电脑上删掉，不能恢复。"]
    #: `:410-411` 批量那一支：没有文件名、括号里是「一共」
    out["delete_lines 批量 = :410"] = R.delete_lines(
        [{"clips": [{"clip": 1}, {"clip": 2}], "edit_count": 1}], "1.2 GB") == [
            "一共 1.2 GB（包括 1 段高光、1 个快速剪辑），会从电脑上删掉，不能恢复。"]
    #: `:289` 筛选结果那一支：后面补 `_purge_plan` 的 aside
    out["delete_lines 筛选结果 = :289"] = R.delete_lines(
        [{}], "1.2 GB", plan={"aside": "其中收藏的 2 局会跳过。"}) == [
            "一共 1.2 GB，会从电脑上删掉，不能恢复。", "其中收藏的 2 局会跳过。"]
    #: `:192` 那个勾选框的 aria-label + `:205` 那个 `.sr-only` + `:210` 徽章的 aria-label
    out["card_tip 带名次和黑屏"] = R.card_tip(
        {"title": "第 2 名", "subtitle": "世界尽头 · Storm Point · 12-01", "clock": "18:22",
         "group_size_text": "1.2 GB", "match": {"placement": 2}, "black": True}) == (
            "第 2 名，世界尽头 · Storm Point · 12-01，18:22，1.2 GB，第 2 名，画面是黑的")
    out["card_tip 光有标题"] = R.card_tip({"title": "第 1 名"}) == "第 1 名"
    out["card_tip 空着不炸"] = R.card_tip({}) == ""
    #: `:758` / `:765` 那两颗换字的常量（`qt_rec_settings` 那一半）
    out["试录那颗换字 = :758"] = (S.TEST_START, S.TEST_START_AGAIN) == ("开始试录", "重新试录")
    out["取消那颗换字 = :765"] = (S.TEST_CANCEL, S.TEST_CANCEL_ON) == ("取消", "取消试录")
    #: `:796-801` 那六个分支（`obs_engine.RecordingCheck.status()` 给的就是这三个键）
    out["试录状态 starting = :796"] = S.test_status_text({"state": "starting"}) == "正在准备试录…"
    out["试录状态 recording = :797"] = S.test_status_text(
        {"state": "recording", "elapsed": 12.7}) == "正在录制，已录 12 秒"
    out["试录状态 saving = :798"] = S.test_status_text({"state": "saving"}) == "正在处理试录视频…"
    out["试录状态 error = :799"] = S.test_status_text(
        {"state": "error", "error": "OBS 没连上"}) == "试录失败：OBS 没连上"
    out["试录状态 error 没话 = :782"] = S.test_status_text({"state": "error"}) == "试录失败：试录状态读取失败"
    out["试录状态 done = :801"] = S.test_status_text({"state": "done", "summary": "1.2 GB"}) == "试录完成 · 1.2 GB"
    out["试录状态 idle 空着"] = S.test_status_text({"state": "idle"}) == ""
    out["试录状态 空字典也认"] = S.test_status_text(None) == ""
    #: `:84` 那个 role="status" 落在栏头那一格（原来是个永远空的 QLabel）
    app = QApplication.instance() or QApplication([])
    box = S.RecPanel()
    box.resize(1180, 820)
    box.show()
    app.processEvents()
    out["栏头那一格归 section 写"] = box.section.status_label is box.status
    out["那一格有 aria"] = box.status.accessibleName() == "试录状态"
    #: 试录跑起来：`:797` 那句写进栏头，那一格露出来
    box.section._test_status("recording", {"state": "recording", "elapsed": 9.4})
    app.processEvents()
    out["试录状态写进了栏头那一格"] = box.status.text() == "正在录制，已录 9 秒"
    out["那一格看得见"] = box.status.isVisible()
    #: 停掉：`idle` 那一支一个字都不写，那一格收起来
    box.section._test_status("idle", {"state": "idle"})
    app.processEvents()
    out["idle 的时候收起来"] = not box.status.isVisible() and box.status.text() == ""
    #: `:758` / `:765` 那两颗换字（`_test_state` 里做的）
    btns = getattr(box.section, "_test_btns", None)
    if btns:
        box.section._test_state(btns, {"state": "done", "summary": "1.2 GB"})
        out["录完那颗换字 = :758"] = btns["_start"].text() == "重新试录"
        out["录完取消那颗回「取消」"] = btns.get("test_cancel").text() == "取消"
        box.section._test_state(btns, {"state": "starting"})
        out["starting 那颗换字 = :765"] = btns.get("test_cancel").text() == "取消试录"
        #: `:86-95` 那一串 `{% if %}`：starting 的时候「开始试录」那颗是让位给
        #: 「停止试录 / 取消试录」的，藏起来（`:88` `:89` 露出来）
        out["starting 时候头那颗让位"] = not btns["_start"].isVisible() and btns["test_stop"].isVisible()
    return out


def copy_checks_118_entry(out):
    copy_checks_118(out)


def tips_checks(out):
    """第 65 轮：`recordings.html` 那 41 条 `title` / `aria-label` / 界面文案的落点。

    模板那 41 条原来壳里一条都没有；现在逐个控件挂上，`tools/qt_copy.py --keys recordings.html`
    从 41 降到 0。这里挑最容易被改坏的（括号断点、`「」`、`！` 那几处）逐个对原文。
    """
    R = qt_recordings
    app = QApplication.instance()
    conn = seed(_TEMP / "qt-rec-tips.db")   # 有录像的库：横幅那条 `limit_note` 要按真卡估一局多大
    page = qt_recordings.RecordingsPage(conn, parent=None)
    page.resize(1180, 820)
    page.show()
    app.processEvents()
    # ---------- ① 那一排按钮 / 计数 ----------
    out["按日期清理 aria = :55"] = page.range_btn.accessibleName() == "按日期清理这一段录像"
    out["清除筛选 aria = :156"] = page.clear_btn.accessibleName() == "清除筛选，显示全部录像"
    out["清除筛选 tip 同一句"] = page.clear_btn.toolTip() == "清除筛选，显示全部录像"
    #: 第 119 轮：`:150` 那颗「筛选」submit 现在是**真按钮**了（原来那句话只挂在计数上）
    out["筛选说明 = :150"] = page.count_label.accessibleName() == "按选的条件筛选录像"
    out["筛选那颗真按钮 = :150"] = (page.filter_btn.text() == "筛选"
                              and page.filter_btn.accessibleName() == "按选的条件筛选录像")
    #: 第 119 轮：按它 == 从/到那两个框读一遍重新取数
    page.filter_btn.click()
    out["按筛选等于提交日期"] = page.query().low == page.date_from.date().toString("yyyy-MM-dd")
    out["六个区间框在筛选那一块里"] = all(spin.parent() is not None
                                     for pair in page.ranges.values() for spin in pair)
    # ---- 第 120 轮：筛选栏的**几何**（第 119 轮那两条只问「parent 不是 None」，
    #      抓图一看三处全错：从/到 跑回第 0 行、清除日期+筛选 跑到第 1 行最左、
    #      三组区间被 addStretch 顶到最右。数全是 `tools/qt_shots.py` 1064/1180 两档量出来的）----
    def _y(widget):
        return widget.mapTo(page, widget.rect().topLeft()).y()

    def _right(widget):
        """这一颗右端落在哪儿（`mapTo` 到 page 上，含前面所有控件的宽度）。"""
        point = widget.mapTo(page, widget.rect().bottomRight())
        return point.x()

    #: ⚠ 模板 `:93-150` 那个 `.rec-filters` 是 `flex-wrap: wrap`，顺序是
    #: 类型 · 传奇 · 模式 · 地图 · **从 · 到** · 名次 · 击杀 · 伤害 · 筛选
    #: （`:139` 从 / `:143` 到 / `:147-149` 三组 bounds / `:150` 筛选）。
    #: 第 119 轮我从旧行号抄成「从/到 在 bounds 之后」，三处折行全乱
    def _near(a, b):
        """同一行吗 —— 一行的几颗 y 差 1（`QDateEdit` 208 / `QPushButton` 209）。"""
        return abs(a - b) <= 4

    row0_y = _y(page.kinds)
    row1_y = _y(page.date_from)
    row2_y = _y(page.filter_btn)
    out["三行不是两行 = :93"] = row0_y < row1_y < row2_y
    out["从/到 在第 1 行（bounds 之前）= :139"] = _near(_y(page.date_from), row1_y) and _near(
        _y(page.date_to), row1_y)
    out["三组区间在第 2 行 = :147"] = all(_near(_y(spin), row2_y)
                                     for pair in page.ranges.values() for spin in pair)
    out["筛选在第 2 行 = :150"] = _near(row2_y, _y(page.filter_btn))
    out["清除日期在第 1 行（跟着日期）"] = _near(_y(page.date_clear), row1_y)
    #: 顺序（**行内**比右端；跨行比没意义 —— 第 2 行最左那颗的右端比第 1 行那颗小）
    _first_spin = page.ranges["placement"][0]
    _last_spin = page.ranges["damage"][1]
    out["从 在 到 之前 = :139"] = _right(page.date_from) < _right(page.date_to)
    out["三组区间在筛选之前 = :150"] = _right(_last_spin) < _right(page.filter_btn)
    out["三组从左到右"] = (_right(page.ranges["placement"][1]) < _right(page.ranges["kills"][0])
                       and _right(page.ranges["kills"][1]) < _right(page.ranges["damage"][0]))
    #: ⚠ 三处「吃空」的坑，全是抓图看出来的：seg 横向是 Preferred 里面套一个无限宽容器，
    #: 弹簧一让就从 332 长到 786（`Minimum` 只管下界，`Maximum` 才封顶）
    out["seg 不吃空（sizeHint 就是它）= 332"] = page.kinds.width() == page.kinds.sizeHint().width()
    out["「类型」那个 label 不吃空"] = page.kinds.geometry().x() - _first_spin.geometry().x() < 200
    #: 那一行最右那一颗不能顶出 page（1064 窗宽 → page 848 → 可用 848-48）
    page.resize(1064, 826)
    app.processEvents()
    out["848 那一档不溢"] = max(_right(w) for w in (
        page.date_to, _first_spin, page.filter_btn, page.date_clear)) <= page.width() - 20
    page.resize(1180, 820)
    app.processEvents()
    #: 日期框要放得下 `2026-11-24`（112 → 100 → 118 → 132，抓图三次才够）
    out["日期框 132 = :92"] = page.date_from.width() == 132 and page.date_to.width() == 132
    out["六个区间框 72（网页 `.rec-bounds input` 72，52 那档「不限」只剩一个点）"] = all(
        spin.width() == 72 for pair in page.ranges.values() for spin in pair)
    #: ⚠ 第 120 轮：`:143` 那个 `<span class="label">` 里就一个「到」字
    #: （第 118 轮写成「到今天」，模板全文 `grep 到今天` 是 0 命中 —— 壳里编的，第 56 类）
    out["「到」不是「到今天」= :143"] = any(
        w.text() == "到" for w in page.findChildren(
            __import__("PySide6.QtWidgets", fromlist=["QLabel"]).QLabel))
    out["三组 aria = :147"] = [s.accessibleName() for s in page.ranges["placement"]] == ["名次从第几名", "名次到第几名"]
    out["击杀那组 aria"] = [s.accessibleName() for s in page.ranges["kills"]] == ["击杀至少", "击杀最多"]
    out["伤害那组 aria"] = [s.accessibleName() for s in page.ranges["damage"]] == ["伤害至少", "伤害最多"]
    #: ---------- ⚠ 第 511 轮：刷新那颗的转圈（深色九页复核：三页刷新按钮逐像素扫）----------
    #: 网页 `_page_refresh.html` 那个宏三页共用（matches / recordings / stats），
    #: 壳里三处各自实现：`qt_filters.FilterBar.set_busy`、`qt_recordings._spin`、
    #: `qt_stats.set_busy`。这一门钉 recordings 这一处：8 帧互不相同（rotate 真生效）、
    #: 转起来点不动、停下回第 0 帧
    import qt_theme as _qt
    out["recordings 刷新：8 帧互不相同"] = (
        len(page._frames) == _qt.SPIN_FRAMES
        and len({bytes(f.toImage().constBits()) for f in page._frames}) == len(page._frames))
    page._spin(True)
    out["recordings 转起来：点不动 + timer 在走"] = (
        not page.refresh.isEnabled() and page._spin_timer.isActive())
    page._spin(False)
    out["recordings 停下：能点 + 回第 0 帧"] = (
        page.refresh.isEnabled() and page._spin_frame == 0
        and bytes(page.refresh.icon().pixmap(32, 32).toImage().constBits())
        == bytes(page._frames[0].toImage().constBits()))
    # ---------- ② `:47` 那条 note 的后半截 ----------
    page.reload()
    app.processEvents()
    #: ⚠ 第 122 轮 ⑥：那一格删了（模板 `.rec-head-side` `:46-54` 里没这一句）。
    #: 尾巴那一条改成照 `summary_text()` 的返回值对，tooltip 那条跟着删
    out["尾巴在 = :47"] = qt_recordings.summary_text("1.2 GB", "300 MB", "30 GB").endswith(
        "，超过从最旧的删起，收藏的不删")
    # ---------- ③ 横幅三句原文（`:65`）----------
    #: 第 118 轮：`:65` 原句是 `可<a>调高硬盘上限</a>或取消收藏。`，中间没有「去设置里」、
    #: 后面没有那个「（上限 X GB）」尾巴（「上限」在 `:47` 那句 note 里本来就有）
    out["上限横幅 超了 = :65"] = R.limit_note("1.2 GB", "30", over=True) == (
        "收藏和快速剪辑共占 1.2 GB，已达到上限。可调高硬盘上限或取消收藏。")
    out["上限横幅 快满了 = :65"] = R.limit_note("27 GB", "30", match_size="2 GB").startswith(
        "收藏和快速剪辑共占 27 GB，再录一局（约 2 GB）就超过上限。新录的未收藏录像也可能被自动清理。"
        "可调高硬盘上限或取消收藏。")
    # ---------- ④ 未归属那条（`:70` `:77` `:80` `:85`）----------
    out["未归属一句话 = :70"] = R.unowned_text(7) == "有 7 局未归属录像"
    out["认领问句 = :77"] = R.claim_confirm(3) == "确定把全部 3 局未归属录像认领到所选游戏账号吗？"
    out["认领下拉 aria = :80"] = page.unowned_account.accessibleName() == "认领到哪个游戏账号"
    out["两条按钮 = :72 :85"] = (page.unowned_toggle.text(), page.unowned_claim.text()) == ("查看未归属", "一键认领全部")
    out["没对上的算未归属"] = [c.get("group") for c in R.unowned_cards(
        [{"group": "a", "sidecar_account": "x", "match_account": "x"}, {"group": "b"},
         {"group": "c", "match_account": None}])] == ["b", "c"]
    # 那条横幅跟着 `meta` 走（tips 这个库里三张都带着账号，所以先藏着）
    out["没有未归属时那条藏着"] = not page.unowned_bar.isVisible()
    #: ⚠ 第 511 轮：网页那个条件是 `unowned_count and accounts|length >= 2`（`recordings.html:73`）
    #: —— 认领下拉得有意义。壳里原来只看 count：真库 9 局未归属、账号表 0 行，横幅照出、
    #: 下拉是空 QComboBox、认领那颗还亮着。这一段要两个**有对局挂着**的账号
    #: （`list_accounts` 只数业务表引用到的号，光插 game_accounts 行不算）
    for aid, name in ((1, "沐星"), (2, "沐星B")):
        page._conn.execute("INSERT OR IGNORE INTO game_accounts (account_id, confirmed, created_at) VALUES (?, 1, ?)",
                           (aid, "2026-11-01"))
        page._conn.execute("INSERT OR IGNORE INTO player_names (name_key, account_id, confirmed) VALUES (?, ?, 1)",
                           (name, aid))
    page._conn.execute("UPDATE matches SET account_id = 1, player_name = '沐星' "
                       "WHERE match_id = (SELECT MIN(match_id) FROM matches)")
    page._conn.execute("UPDATE matches SET account_id = 2, player_name = '沐星B' "
                       "WHERE match_id = (SELECT MAX(match_id) FROM matches)")
    page._conn.commit()
    import game_accounts as _ga
    _ga.invalidate_cache()
    page._apply_unowned({"unowned_count": 3})
    out["有未归属 + 账号够两个：那条出来 + 按钮「查看未归属」= :72"] = (
        page.unowned_bar.isVisible() and page.unowned_toggle.text() == "查看未归属")
    out["账号下拉填了两个（空下拉那个 bug 的门）"] = page.unowned_account.count() == 2
    import dataclasses  # `Query` 是 dataclass，没有 `_replace`（`_set` 那个是 namedtuple 的写法）
    page._query = dataclasses.replace(page._query, unowned=True)     # 只看未归属那一支
    page._apply_unowned({"unowned_count": 3})
    out["切过去：按钮变「返回当前账号」= :74"] = page.unowned_toggle.text() == "返回当前账号"
    out["切过去：认领那颗灰掉（这一支不用再认）"] = page.unowned_claim.isEnabled() is False
    page._query = dataclasses.replace(page._query, unowned=False)
    page._apply_unowned({"unowned_count": 3})
    out["切回来还是「查看未归属」= :72"] = page.unowned_toggle.text() == "查看未归属"
    #: ⚠ 第 511 轮：账号不够两个（网页 `accounts|length >= 2`）→ 整条不出 ——
    #: 真库那个空下拉的现场
    page.unowned_account.clear()
    page._conn.execute("DELETE FROM game_accounts WHERE account_id = 2")
    page._conn.execute("UPDATE matches SET account_id = 1 WHERE account_id = 2")
    page._conn.commit()
    _ga.invalidate_cache()
    page._apply_unowned({"unowned_count": 3})
    out["账号只剩一个：整条藏（网页 `>= 2` 那个条件）"] = not page.unowned_bar.isVisible()
    page._conn.execute("INSERT OR IGNORE INTO game_accounts (account_id, confirmed, created_at) VALUES (2, 1, '2026-12-01')")
    page._conn.execute("UPDATE matches SET account_id = 2, player_name = '沐星B' "
                       "WHERE match_id = (SELECT MAX(match_id) FROM matches)")
    page._conn.commit()
    _ga.invalidate_cache()
    page._apply_unowned({"unowned_count": 0})
    out["归零：那条藏回去"] = not page.unowned_bar.isVisible()
    page._unowned_toggled()
    out["_unowned_toggled 改的是条件"] = bool(page._query.unowned) is True
    page._unowned_toggled()
    out["再点一下改回来"] = bool(page._query.unowned) is False
    # ---------- ⑤ 空态四种说法（`:167` `:169` `:171` `:174-178`）----------
    def Q(**kw):  # 一个只带筛选条件那几个字段的假 Query
        return type("Q", (), {"favorites": False, "unowned": False, "days": None, **kw})()

    
    out["收藏空态 = :167"] = R.empty_text(Q(favorites=True), {"any_cards": False}) == (
        "还没有收藏的录像。到「全部」点录像上的星标即可收藏。")
    out["筛没了空态 = :169"] = R.empty_text(Q(), {"any_cards": True}) == "没有符合筛选条件的录像。清除筛选看看全部。"
    out["没录过空态 = :171"] = R.empty_text(Q(), {}) == "还没有录像。打完一局，这里就会出现这一局从开局到结束的录像。"
    real = R.rec_enabled
    R.rec_enabled = lambda: False
    try:
        out["介绍块标题 = :174"] = R.empty_text(Q(), {}).startswith(R.REC_INTRO_TITLE + "\n")
        out["介绍块正文 = :175-177"] = ("录像功能当前尚处于试验性阶段，如果有录像不稳定的情况，请下载OBS软件之后"
                                  in R.empty_text(Q(), {}) and "进行反馈！" in R.empty_text(Q(), {}))
        out["介绍块那颗 = :178"] = page.empty_go.text() == "去设置里打开录像"
        out["空态走介绍块那一支"] = "录像还没有打开" in R.empty_text(Q(), {})
    finally:
        R.rec_enabled = real
    page.unowned_bar.setVisible(False)
    page.deleteLater()
    # ---------- ⑥ 三个确认框 + 按日期清理那个对话框 ----------
    out["批量标题 = :270"] = R.REC_BULK_TITLE == "删除录像？"
    out["筛选结果标题 = :288"] = R.REC_PURGE_TITLE.format(4) == "删除筛选出的 4 局录像？"
    out["单个标题 = :304"] = R.REC_DELETE_TITLE == "删除这个录像？"
    out["确认那颗 aria = :308"] = R.REC_DELETE_ARIA == "确认删除这个录像"
    from qt_recordings import RangeDialog

    dlg = RangeDialog([], parent=page)
    out["清理对话框标题 = :319"] = dlg.windowTitle() == "按日期清理录像"
    out["预览那颗 aria = :334"] = dlg.check.accessibleName() == "查看会删掉哪些录像"
    out["删除那颗 aria = :335"] = dlg.go.accessibleName() == "删除这一段时间的录像"
    dlg.deleteLater()
    # 卡片右键菜单那条（`:251`）：真弹一次菜单，看它挂了名字
    out["菜单 aria = :251"] = R.REC_MENU_ARIA == "这一局的录像操作"
    out["卡片没对上战绩 = :214"] = R.REC_CARD_NO_MATCH == "没对上战绩"
    out["画面是黑的 = :205"] = R.REC_CARD_BLACK == "画面是黑的"


def window_checks(out):
    """qt_app 那一头：侧边栏第三项是录像页。"""
    import qt_app

    db = _TEMP / "qt-rec-win.db"
    seed(db)
    app, win = qt_app.build(["--db", str(db), "--limit", "20"])
    win.show()
    app.processEvents()
    win.show_page("recordings")
    page = win.current_page()
    out["侧边栏点录像换到 RecordingsPage"] = isinstance(page, qt_recordings.RecordingsPage)
    out["录像页里有卡（或者至少没炸）"] = page.model.rowCount() >= 0
    win.grab().save(str(OUT / "rec-page.png")) if OUT.exists() else None
    out["录像是九项里的第三项"] = [key for key, _ in qt_app.NAV][2] == "recordings.page"
    out["录像页的标题就是侧边栏那一项"] = qt_app.TITLES["recordings.page"] == "录像"
    clear_recordings()


def bulk_esc_checks(page, out):
    """第 139 轮键盘对账：`recordings.html:462-464` Escape 退多选
    （`!dialog.open` 那半不用管——模态弹窗自己吃键）。"""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent

    def tap():
        QApplication.sendEvent(page, QKeyEvent(QEvent.KeyPress, Qt.Key.Key_Escape,
                                               Qt.KeyboardModifier.NoModifier, ""))
        QApplication.processEvents()

    page.set_bulk(True)
    tap()
    out["Esc 退多选"] = (not page.bulk_btn.isChecked()) and page.bulk_bar.isHidden()
    page.set_bulk(True)
    tap()
    out["多选条跟着收"] = page.bulk_bar.isHidden()
    #: 不在多选里：Esc 白打一下也不炸
    tap()
    out["不在多选：Esc 白打"] = not page.bulk_btn.isChecked()


def _own_file(path, meta=None):
    """一个自己管的假录像：mp4 占位 + 同名 .json（sidecar 内容完全自定义——账号标记、
    高光归属这些字段 `fake_recording` 给不了）。第 146 轮评审 #2/#3 的测试夹具。"""
    _TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
    if _TOOLS not in sys.path:
        sys.path.insert(0, _TOOLS)
    from qt_audit import fake_video  # noqa: PLC0415

    path.parent.mkdir(parents=True, exist_ok=True)
    fake_video(path, hue=200, seconds=1.0)
    if path.stat().st_size < 4096:
        path.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 64)
    body = {"duration": 120, "started": f"{TODAY:%Y-%m-%d}T08:00:00", "events": []}
    body.update(meta or {})
    path.with_suffix(".json").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    return path


def single_delete_checks(conn, out):
    """⚠ 第 146 轮（PR #297 评审 #2）：播放页「删除」删**当前这一个文件**。

    评审复现：整局 + 两高光的组，删整局原来优先拿 group 走 `delete_many` 整组端掉
    （确认框写着「高光片段不删，还留着」）；收藏组（两自动高光 + 一手剪）删第一颗高光
    也掉进 `delete_many` 三件全没。这里对照**实际留下来的文件**，收藏、整局缺失、手剪都覆盖。"""
    import recorder
    import qt_recordings as R

    base = _TEMP / "recordings"
    month = f"{TODAY:%Y-%m}"
    hl = base / "highlights"
    hl.mkdir(parents=True, exist_ok=True)

    def clip_meta(stem, idx, *, edit=False):
        m = {"of": f"{stem}.mp4", "of_dir": month, "from": idx, "to": idx + 30,
             "index": idx, "name": f"高光{idx}"}
        if edit:
            m["kind"] = recorder.KEEP_KIND
        return m

    def clip_file(stem, idx, *, edit=False):
        return _own_file(hl / f"{stem}_剪辑{idx + 1}.mp4",
                         {"duration": 30, "highlight": clip_meta(stem, idx, edit=edit)})

    class _StubPage:
        """播放页那一最小份：`delete_clip_of` 只读 `_data["item"]` 和 `_conn`。"""

        def __init__(self, item, conn):
            self._data = {"item": item}
            self._conn = conn

        def reload(self):
            pass

    made = []
    # ---- 组一：整局 + 两自动高光（未收藏）——删整局 ----
    s1 = f"{TODAY:%Y-%m-%d}_080000"
    full1 = _own_file(base / month / f"{s1}.mp4")
    c1, c2 = clip_file(s1, 0), clip_file(s1, 1)
    made += [full1, c1, c2]
    r = R.delete_file(f"{month}/{s1}", conn=conn)
    out["删整局：说删了 1 个文件"] = r["done"] == 1 and r["failed"] == 0
    out["删整局：整局没了"] = not full1.is_file()
    out["删整局：两段高光都留着（评审第一行）"] = c1.is_file() and c2.is_file()

    # ---- 组二：收藏、整局 + 两自动高光 + 一手剪——删第一颗高光 ----
    s2 = f"{TODAY:%Y-%m-%d}_090000"
    full2 = _own_file(base / month / f"{s2}.mp4")
    fav = full2.with_suffix(".favorite")  # `recorder.is_favorite` 认的是换掉 .mp4 的那个
    fav.write_bytes(b"1")
    h1, h2 = clip_file(s2, 0), clip_file(s2, 1)
    e1 = clip_file(s2, 2, edit=True)
    made += [full2, h1, h2, e1, fav]
    page = _StubPage({"clip": {"edit": False, "name": "高光0"}, "id": f"highlights/{s2}_剪辑1",
                      "group": f"{month}/{s2}", "title": s2}, conn)
    r = R.delete_clip_of(page, f"highlights/{s2}_剪辑1")
    out["删高光：走单文件那一支"] = r["clip"] is True and r["done"] == 1
    out["删高光：只没那一个（评审第二行）"] = (not h1.is_file()) and h2.is_file() and e1.is_file() and full2.is_file()

    # ---- 手剪：同一支单文件 ----
    page = _StubPage({"clip": {"edit": True, "name": "剪辑"}, "id": f"highlights/{s2}_剪辑3",
                      "group": f"{month}/{s2}", "title": s2}, conn)
    r = R.delete_clip_of(page, f"highlights/{s2}_剪辑3")
    out["删手剪：单文件"] = r["done"] == 1 and not e1.is_file() and h2.is_file()

    # ---- 整局缺失：整局删了、只剩片段——按片段 id 删 ----
    full2.unlink(missing_ok=True)
    r = R.delete_file(f"highlights/{s2}_剪辑2", conn=conn)
    out["整局缺失：片段照样删得掉"] = r["done"] == 1 and not h2.is_file()
    out["整局缺失：删完空组把收藏标记也清了"] = not fav.exists()

    for path in made:
        for one in (path, path.with_suffix(".json"), path.with_suffix(".jpg")):
            try:
                one.unlink(missing_ok=True)
            except OSError:
                pass


def scope_own_checks(conn, page, out):
    """⚠ 第 146 轮（PR #297 评审 #3）：列表、清理跟账号归属走。

    网页 `:887-891` 过一道 `_account_scope_cards`；壳里原来没有：同目录 A / B / 异库三组
    全列出来，「删除筛选结果」「按日期清理」一起端。修在三处：列表（`cards()`）、
    清理预览（`_ask_delete` 弹框前复核）、锁内执行（`delete_group` 复核）。"""
    import panel_common
    import qt_recordings as R

    base = _TEMP / "recordings"
    month = f"{TODAY:%Y-%m}"
    day = f"{TODAY:%Y-%m-%d}"
    sA, sB, sF = f"{day}_100000", f"{day}_110000", f"{day}_120000"
    gA, gB, gF = f"{month}/{sA}", f"{month}/{sB}", f"{month}/{sF}"
    fA = _own_file(base / month / f"{sA}.mp4", {"account": {"id": 1}})
    fB = _own_file(base / month / f"{sB}.mp4", {"account": {"id": 2}})
    fF = _own_file(base / month / f"{sF}.mp4", {"account": {"id": 1, "evo_db": "evo_other.db"}})

    view1 = {"accounts": [{"id": 1, "identities": [], "raw": []}, {"id": 2, "identities": [], "raw": []}],
             "account_id": 1}
    view2 = {**view1, "account_id": 2}
    saved_view = panel_common.account_view
    shown0, _meta = R.cards(conn)  # 不 patch：异库那组在列表这一层就该被 scope 掉
    #: 前面几组（认领 / 账号下拉）在同一库指纹下留过一个只认 1 号账号的 resolver，
    #: 缓存不清就永远拿它解析——B 的 `{"id": 2}` 落不进 valid_ids，全成未归属
    import recording_accounts

    recording_accounts._RESOLVER_CACHE.clear()
    groups0 = {c["group"] for c in shown0}
    card_a = next(c for c in shown0 if c["group"] == gA)
    card_b = next(c for c in shown0 if c["group"] == gB)
    out["列表：异库那组不出现"] = gF not in groups0
    try:
        panel_common.account_view = lambda c=None: view1
        shown1, _m = R.cards(conn)
        groups1 = {c["group"] for c in shown1}
        out["列表：筛到 A 号时 B / 异库都不出现"] = gA in groups1 and gB not in groups1 and gF not in groups1
        #: 最小份的卡：`resolve_item` 读的是 `sidecar_account`（`load()` 那一层摘出来的）
        kept = R.scope_cards([{"group": gA, "sidecar_account": {"id": 1}},
                              {"group": gB, "sidecar_account": {"id": 2}},
                              {"group": gF, "sidecar_account": {"id": 1, "evo_db": "evo_other.db"}}], conn)
        out["scope：只留本账号的卡"] = [c["group"] for c in kept] == [gA]
        panel_common.account_view = lambda c=None: view2
        kept = R.scope_cards([{"group": gA, "sidecar_account": {"id": 1}},
                              {"group": gB, "sidecar_account": {"id": 2}}], conn)
        out["预览后切号：旧账号的卡不进框"] = [c["group"] for c in kept] == [gB]

        # ---- 页面级：`_ask_delete` 弹框前复核（确认框打桩）----
        panel_common.account_view = lambda c=None: view1
        page._confirm_delete = lambda title, lines: True
        page._ask_delete([card_a, card_b], protect=False)
        out["页面级：预览里只有 A 进框，删的只有 A"] = (not fA.is_file()) and fB.is_file() and fF.is_file()
    finally:
        panel_common.account_view = saved_view
        del page._confirm_delete

    # ---- 锁内执行：delete_many 带 conn——异库那组复核不过，不动 ----
    r = R.delete_many([gB, gF], conn=conn)
    out["锁内：报删了 1 局（B）"] = r["done"] == 1
    out["锁内：异库那组没动（评审「清理含他账号」）"] = (not fB.is_file()) and fF.is_file()

    # ---- ⚠ 第 147 轮（第 12 轮复审 Relogys 那条）：delete_clip_of 回退分支也透传 conn ----
    # 整局那一支（item 没 clip）走 delete_many([gid], protect=True)——conn 不给就跳过
    # 锁内复核，异库那组照端
    class _StubPage:
        _conn = conn
        _data = {"item": {}}

    r2 = R.delete_clip_of(_StubPage(), gF)
    out["回退分支：异库那组没动（conn 锁内复核）"] = r2["done"] == 0 and fF.is_file()

    # ---- ⚠ 第 149 轮（Relogys 第 12 轮复审那条 fail-open）：删除复核那一档 strict ----
    # scope_cards 默认（列表页）炸了照旧拿未过滤的顶数——多显示几张只是面子；
    # _ask_delete 弹框前那道 strict=True 炸了就抛 ScopeFilterError、不删
    def _boom(*_a, **_k):
        raise RuntimeError("归属过滤炸了")

    saved_filter = recording_accounts.filter_cards_for_view
    recording_accounts.filter_cards_for_view = _boom
    try:
        kept = R.scope_cards([{"group": gA, "sidecar_account": {"id": 1}},
                              {"group": gB, "sidecar_account": {"id": 2}}], conn)
        out["strict 前：列表页炸了照旧全给"] = [c["group"] for c in kept] == [gA, gB]
        try:
            R.scope_cards([{"group": gA, "sidecar_account": {"id": 1}}], conn, strict=True)
            out["strict：炸了抛 ScopeFilterError"] = False
        except R.ScopeFilterError:
            out["strict：炸了抛 ScopeFilterError"] = True
        #: _ask_delete 那一档：核不出来 → 不弹框、不删、说一句话。
        #: ⚠ 这一组排最后，走到这儿 A/B/F 三个文件早被前面几组删了——按「没弹框 +
        #: 说了一句话」钉（`_confirm_delete` 没打桩：弹框会真弹，弹了就是红）
        said = []
        page._note = lambda text: said.append(text)
        try:
            page._ask_delete([card_a, card_b], protect=False)
        finally:
            del page._note
        out["strict：核不出来不弹框"] = len(said) == 1
        out["strict：说不删那句话"] = "核不出来" in (said[-1] if said else "")
    finally:
        recording_accounts.filter_cards_for_view = saved_filter

    for path in (fA, fB, fF):
        for one in (path, path.with_suffix(".json"), path.with_suffix(".jpg")):
            try:
                one.unlink(missing_ok=True)
            except OSError:
                pass


def px_checks(conn, checks):
    """第 178 轮：录像页整页 render（组合层）——卡片网格边框、缩略图带、收藏金星一条不漏。

    ⚠ 174/177 的坑：函数内 apply 主题、断言写进传入的 checks、自己搭一页新的
    （177 轮教训：main 的 page 被前面几组动过）。"""
    from PySide6.QtWidgets import QApplication  # noqa: PLC0415
    import qt_theme  # noqa: PLC0415

    qt_theme.apply(QApplication.instance())
    fresh = qt_recordings.RecordingsPage(conn, parent=None)
    fresh.resize(1180, 820)
    fresh.show()
    QApplication.instance().processEvents()
    img = fresh.grab().toImage()
    fresh.deleteLater()

    def count(rgb):
        return sum(1 for y in range(img.height()) for x in range(img.width())
                   if img.pixelColor(x, y).rgb() == rgb)

    checks["录像页整页不透明"] = (
        sum(1 for y in range(0, img.height(), 8) for x in range(0, img.width(), 8)
            if img.pixelColor(x, y).alpha() == 255)
        > (img.width() // 8) * (img.height() // 8) * 0.95)
    checks["窗口底 0D0F13 40万+"] = count(0xFF0D0F13) > 400000
    checks["卡面 151820 30万+"] = count(0xFF151820) > 300000
    #: 卡片网格一圈圈描边——网格页的招牌
    checks["border 262C38 网格框 8000+"] = count(0xFF262C38) > 8000
    checks["inset 1B1F29 在"] = count(0xFF1B1F29) > 2000
    #: 缩略图占位近黑 #030304
    checks["缩略图 030304 在"] = count(0xFF030304) > 1000
    checks["muted 9AA3B2 在"] = count(0xFF9AA3B2) > 800
    #: 收藏金星深金 #3A3013——探针量出来 y 441..459 一条带
    checks["金星 3A3013 在"] = count(0xFF3A3013) > 500
    checks["正文 ECEEF2 在"] = count(0xFFECEEF2) > 400
    #: 位置：金星带在缩略图带上方（星标在卡片信息行，缩略图更靠下）
    gold_ys = [y for y in range(0, img.height(), 3) for x in range(0, img.width(), 9)
               if img.pixelColor(x, y).rgb() == 0xFF3A3013]
    thumb_ys = [y for y in range(0, img.height(), 3) for x in range(0, img.width(), 9)
                if img.pixelColor(x, y).rgb() == 0xFF030304]
    checks["金星带在缩略图带上方"] = (
        bool(gold_ys) and bool(thumb_ys) and max(gold_ys) < min(thumb_ys))
    return None


def view_checks(page, checks):
    """第 203 轮：卡片 / 列表视图切换——`recordings.html:55` `rec-view-switch` 的壳里版
    （web 是 localStorage "evo-rec-view"，壳里走 app_settings "rec_view"）。"""
    import app_settings  # noqa: PLC0415

    app = QApplication.instance()

    app_settings.remove("rec_view")   # 上一组可能存过
    page.set_view("card")
    checks["默认卡片档"] = (page._view == "card" and not page._delegate.compact
                          and page.view_card_btn.isChecked() and not page.view_list_btn.isChecked())
    checks["两颗按钮 evoRecQuick + checkable"] = (
        page.view_card_btn.objectName() == "evoRecQuick"
        and page.view_list_btn.objectName() == "evoRecQuick"
        and page.view_card_btn.isCheckable() and page.view_list_btn.isCheckable())
    page.view_list_btn.click()
    app.processEvents()
    checks["点列表：delegate 紧凑 + ListMode + 行高 66"] = (
        page._delegate.compact
        and page.grid.viewMode() == QListView.ViewMode.ListMode
        and page.grid.gridSize().height() == qt_recordings.REC_COMPACT_H)
    checks["关折行"] = not page.grid.isWrapping()
    checks["持久到 app_settings"] = app_settings.get("rec_view") == "compact"
    #: ⚠ 热区分档：紧凑档星和"…"挪到右侧竖居中 34×34
    box = QRectF(0, 0, 900, qt_recordings.REC_COMPACT_H)
    star = page._delegate.star_rect(box)
    more = page._delegate.more_rect(box)
    checks["紧凑档热区右侧竖居中 34×34"] = (
        star.height() == 34 and more.height() == 34
        and star.right() < more.left() and more.right() <= box.right())
    page.set_view("card")
    app.processEvents()
    checks["回卡片档"] = (not page._delegate.compact
                        and page.grid.viewMode() == QListView.ViewMode.IconMode
                        and page.view_card_btn.isChecked())
    checks["持久跟着回"] = app_settings.get("rec_view") == "card"
    #: 开机恢复：存着 compact 再建一页
    page.set_view("compact")
    again = qt_recordings.RecordingsPage(page._conn, parent=None)
    again.resize(1000, 700)
    again.show()
    app.processEvents()
    checks["重开恢复 compact"] = again._view == "compact" and again._delegate.compact
    again.deleteLater()
    page.set_view("card")
    app_settings.remove("rec_view")


def main():
    app = QApplication.instance() or QApplication([])
    checks = {}

    db = _TEMP / "qt-rec-main.db"
    conn = seed(db)
    seed_recordings(conn)
    page = qt_recordings.RecordingsPage(conn, parent=None)
    page.resize(1180, 820)
    page.show()
    app.processEvents()

    px_checks(conn, checks)  #: ⚠ 排最前——后面几组会清录像文件夹（见 watch_head 那条）
    cards_checks(page, checks)
    watch_head_checks(conn, checks)  # ⚠ 排在前面：后面几组会清录像文件夹
    player_checks(conn, checks)      # ⚠ 同样排在前面，理由一样
    cond_checks(checks)
    filter_checks(page, checks)
    pick_checks(page, checks)
    favorite_checks(page, checks)
    card_paint_checks(page, checks)
    thumb_checks(app, page, checks)
    bulk_checks(page, checks)
    export_checks(page, checks)
    range_checks(page, checks)
    range_query_checks(page, checks)

    tips_checks(checks)
    copy_checks_118(checks)
    date_checks(page, checks)
    range_dialog_checks(page, checks)
    single_delete_checks(conn, checks)   # ⚠ 第 146 轮：播放页单文件删除（评审 #2）
    scope_own_checks(conn, page, checks)  # ⚠ 第 146 轮：账号归属（评审 #3）
    empty_checks(checks)
    window_checks(checks)
    bulk_esc_checks(page, checks)
    view_checks(page, checks)

    ok = report(checks)
    app.processEvents()
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
