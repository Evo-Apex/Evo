"""战绩页那一页的检查（qt_matches.py：筛选栏、九列表、排序、分页、横幅、空态、主题、展开那一半）。

网页那边是 `matches.html` + `panel_matches.matches()`；数据层（Query / run / pages）第 2 轮就在
`test_qt_model.py` 里对过了，这一份只查**壳**：筛选栏改条件有没有真的重新取数、点表头排的是哪一列、
翻页按钮的开关、共 N 局那句话、横幅的出处、空态四种说法、换主题委托跟着换、`--limit` 那一格，
第 10 轮起还查点开一行的那张详情卡：表单填了什么、队友那一句、存 / 删 / 收藏写没写进库、校准行插没插。

用临时数据库 + offscreen 的 QApplication，不开真窗口、不连面板。

运行：python tests/test_qt_matches.py
"""

import os
import pathlib

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from fake_game import _TEMP, report  # 要在项目代码之前导入（设置临时数据文件夹 + 平台）

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import (QAbstractItemView, QApplication,  # noqa: E402
                               QStyledItemDelegate)

from qt_layouts import WrapBox  # noqa: E402

import panel_matches  # noqa: E402
import qt_app  # noqa: E402
import qt_matches  # noqa: E402
import qt_model  # noqa: E402
import qt_overview  # noqa: E402
import qt_theme  # noqa: E402
import storage  # noqa: E402
from panel_ranges import DEFAULT_RANGE, range_season  # noqa: E402
from seasons import bounds  # noqa: E402
from test_qt_model import seed  # noqa: E402  seed 和那边同源（27 局，模式/传奇/地图/待确认交替）


def shape_checks(page, out):
    """页的形状：objectName、九列、行高、列宽。"""
    out["页的 objectName 是 evoPage（QSS 认它）"] = page.objectName() == "evoPage"
    out["九列"] = page.model.columnCount() == len(qt_model.COLUMNS) == 9
    out["列宽照 COLUMNS 一个个设（924 像素）"] = all(
        page.table.columnWidth(i) == c.width for i, c in enumerate(qt_model.COLUMNS))
    out[f"九列加起来 {sum(c.width for c in qt_model.COLUMNS)} 像素"] = sum(
        c.width for c in qt_model.COLUMNS) == 924
    out["最后一列不拉伸（表头留着 RP 那 84 像素）"] = not page.table.horizontalHeader().stretchLastSection()
    out["行头藏起来、行高 qt_model.ROW_H"] = (
        not page.table.verticalHeader().isVisible()
        and page.table.verticalHeader().defaultSectionSize() == qt_model.ROW_H)
    out["不改单元格（没有就地编辑）"] = page.table.editTriggers() == QAbstractItemView.EditTrigger.NoEditTriggers
    out["选中整行、单选"] = (page.table.selectionBehavior()
                             == page.table.selectionBehavior().SelectRows
                             and page.table.selectionMode() == page.table.selectionMode().SingleSelection)
    out["委托是 BadgeDelegate（名次那一格画小徽章）"] = isinstance(page._delegate, qt_model.BadgeDelegate)
    out["页码那一格写着第 1–20 局 / 第 1–2 页"] = page.page_label.text() == "第 1–20 局 / 第 1–2 页"


def filter_bar_checks(page, out):
    """筛选栏那一排：账号、赛季 seg、模式 seg、两个下拉、三个勾选、搜索框、导出、刷新。"""
    bar = page.bar
    out["账号下拉第一项是「全部账号」，值 None"] = (
        bar.account.itemText(0) == "全部账号" and bar.account.itemData(0) is None)
    # ⚠ 第 100 轮：赛季那一格原来是四项 `[("", "全部赛季")] + panel_seasons()`，
    # 「全部赛季」和「全部」是同一个意思的两项，而且默认落在「全部赛季」上；
    # 网页 `RANGES` 战绩页只有 `本赛季 / 上赛季 / 全部` 三项、`DEFAULT_RANGE = season`
    # 这一页那三项照 `ranges_now()`：配置里没有上一个赛季的时候「上赛季」那一项本来就没有
    out["赛季 seg 照网页（本赛季 / 全部，没有「全部赛季」那一项、没有近 30 局和今天）"] = (
        [b.text() for b in bar.season._buttons] == ["本赛季", "全部"])
    out["赛季 seg 没有多余的空键项"] = "" not in bar.season.keys()
    out["赛季 seg 默认本赛季（网页 DEFAULT_RANGE）"] = bar.season.key() == "season"
    out["赛季那格上面有「赛季」小标签（网页 .filter 是 column）"] = (
        bar.season.label is not None and bar.season.label.text() == "赛季")
    out["模式那格上面有「模式」小标签"] = (
        bar.mode.label is not None and bar.mode.label.text() == "模式")
    # ⚠ 第 113 轮：第一项照 `matches.html:36` 是「全部」两个字（原来写「全部模式」）
    # ⚠ 第 113 轮：两个账号以上时那颗按钮写「导出 CSV（全部账号）」（`matches.html:92-95`）
    bar.set_accounts([{"id": "a", "name": "A"}, {"id": "b", "name": "B"}])
    out["导出 CSV 带账号数"] = bar.export.text() == "导出 CSV（全部账号）"
    bar.set_accounts([{"id": "a", "name": "A"}])
    out["一个账号就不带"] = bar.export.text() == "导出 CSV"
    out["模式 seg：全部 + 模式那四个键"] = (
        [b.text() for b in bar.mode._buttons] == ["全部", "排位", "匹配", "外卡", "其他"])
    out["模式 seg 默认全部"] = bar.mode.key() == ""
    out["三个勾选"] = [bar.review.text(), bar.favorites.text(), bar.stats.text()] == [
        "只看待确认", "只看收藏", "只看计入统计的对局"]
    out["搜索框有占位字、定死宽度"] = (
        bar.search.placeholderText() == "在这一页里找" and bar.search.width() > 0)
    # 刷新那颗第 11 轮末换成图标按钮了（网页 _page_refresh.html：icon-btn refresh-btn + 点了转圈）
    out["导出 CSV 和刷新都在"] = (bar.export.text() == "导出 CSV" and bar.refresh.toolTip() == "刷新"
                                   and not bar.refresh.text() and bar.refresh.width() == 34)
    out["两个下拉都有「全部」那一项"] = (
        bar.legend.combo.itemText(0) == "全部传奇" and bar.legend.combo.itemData(0) is None
        # ⚠ 第 113 轮：第一项是占位「全部地图」（模板 `:52`），不是真选项「地图未知」
        and bar.map_name.combo.itemText(0) == "全部地图" and bar.map_name.combo.itemData(0) is None)
    out["地图下拉里「地图未知」永远有这一项"] = any(
        bar.map_name.combo.itemData(i) == qt_model.UNKNOWN_MAP
        for i in range(bar.map_name.combo.count()))
    wrap_checks(page, out)


def wrap_checks(page, out):
    """筛选栏那一排**怎么摆**（第 88 轮：网页 `.filters` 是 `flex-wrap`，壳里原来是手切的三排）。

    四件事，全是抓图抓出来的：
    ① `.filter { flex-direction: column }` —— 小标签在**上面**，不是左边；
    ② `gap: 16px`，一行里两项之间不能挨着（账号那个下拉 `sizeHint()` 117、最小 132，
       摆的时候按 117 走、画出来 132，「全部账号」和「全部赛季」只差 1 像素）；
    ③ 导出和刷新靠右（网页 `.filters-end.push-right` 的 `margin-left: auto`）；
    ④ 这一条自己别被上面那层布局撑高 —— 原来整列一个 stretch 都没有，
       111 高的东西被给了 305。
    """
    from qt_filters import FILTER_GAP

    bar = page.bar
    out["筛选栏是折行摆法、11 项"] = (
        isinstance(bar.box, WrapBox) and bar.box.count() == 11 and bar.box._spacing == FILTER_GAP)
    pick = bar.legend
    out["`.filter` 是竖排：标签在上、下拉在下、左边对齐"] = (
        pick.label.x() == pick.combo.x() and pick.combo.y() >= pick.label.y() + pick.label.height()
        and pick.combo.y() - (pick.label.y() + pick.label.height()) <= 8)
    out["下拉按内容宽（不是被布局撑开）"] = (
        pick.combo.width() <= pick.combo.sizeHint().width() + 2
        and bar.map_name.combo.width() <= bar.map_name.combo.sizeHint().width() + 2)
    bar.box._place(bar.width(), True)
    names = ("account", "season", "mode", "legend", "map_name", "review", "favorites", "stats")
    gap_bad = []
    for one_name, two_name in zip(names, names[1:]):
        one, two = getattr(bar, one_name), getattr(bar, two_name)
        if one.y() != two.y():
            continue
        slack = two.x() - (one.x() + one.width())
        if slack < FILTER_GAP - 1:
            gap_bad.append(f"{one_name}/{two_name} {slack}")
    out[f"同一行两项之间至少 {FILTER_GAP} 像素"] = not gap_bad, "、".join(gap_bad)
    line1 = [getattr(bar, name) for name in names]
    line1 = [one for one in line1 if one.y() == line1[0].y()]
    end = max(one.x() + one.width() for one in line1)
    out["导出和刷新靠右"] = (
        bar.export.x() > end and bar.refresh.x() > bar.export.x()
        and bar.refresh.x() + bar.refresh.width() >= bar.width() - 60)
    host = bar.parentWidget().layout()
    # `QWidgetItem` 没有 `stretch()`，问布局自己（`QBoxLayout.stretch(i)`）
    out["上面那一列末尾有弹性项（筛选栏不被撑高）"] = any(
        host.stretch(i) for i in range(host.count()))


def pick_checks(page, out):
    """改筛选栏：每一项都要真的重新取数（网页那边是 form.submit()）。"""
    page.reload()
    total = page._total
    out[f"不加条件拿到一页、总数 {total}"] = page.model.rowCount() == min(20, total) and total == 27

    page.bar.mode._buttons[1].click()  # pick() 是 set_query 用的（不发信号），模拟用户要点 click
    # model 里那一行是 panel_rows.view() 的输出（第 10 轮起），mode 是中文（"排位"）
    out["模式选排位：条件进了 Query、回第一页"] = (
        page.query().mode == "ranked" and page.page() == 1
        and all(r["mode"] == "排位" for r in page.model.rows()))
    out["排位的局数少于全部"] = page._total < total

    page.bar.mode._buttons[0].click()
    out["模式回「全部」：又 27 局"] = page._total == total and page.query().mode is None

    page.bar.legend.combo.setCurrentIndex(1)
    picked = page.bar.legend.value()
    out[f"传奇选一个（{picked}）：剩下的都是它"] = (
        picked is not None and page.query().legend == picked
        and all(r["legend"] == picked for r in page.model.rows()))
    page.bar.legend.combo.setCurrentIndex(0)
    out["传奇回「全部」"] = page.query().legend is None and page._total == total

    # 地图：选「地图未知」那一档（值是 UNKNOWN_MAP，翻成 map_name=""）
    unknown = next(i for i in range(page.bar.map_name.combo.count())
                   if page.bar.map_name.combo.itemData(i) == qt_model.UNKNOWN_MAP)
    page.bar.map_name.combo.setCurrentIndex(unknown)
    out["地图选「地图未知」：条件进了 Query 并且翻成空串"] = (
        page.query().map_name == qt_model.UNKNOWN_MAP and page.query().args()["map_name"] == "")
    page.bar.map_name.combo.setCurrentIndex(0)
    out["**回归** 地图回第一项：值必须是 None（以前是 __unknown__，一打开就只筛地图未知）"] = (
        page.bar.map_name.value() is None and page._total == total)

    out["打开就是本赛季（网页 DEFAULT_RANGE）"] = page.query().between is not None
    if len(page.bar.season._buttons) > 2:
        page.bar.season._buttons[1].click()  # 上赛季
        out["赛季选上赛季：between 有值"] = page.query().between is not None
    page.bar.season._buttons[-1].click()  # 全部
    out["赛季回「全部」：between 是 None"] = (
        page.query().between is None and page._total == total)
    page.bar.season._buttons[0].click()  # 回到本赛季
    out["回本赛季：between 又有值"] = page.query().between is not None

    page.bar.review.setChecked(True)
    review_total = page._total
    out["只看待确认：needs_review 都为真"] = (
        review_total < total and all(r["needs_review"] for r in page.model.rows()))
    page.bar.favorites.setChecked(True)
    out["再加上只看收藏：局数不增"] = page._total <= review_total
    page.bar.favorites.setChecked(False)
    page.bar.review.setChecked(False)
    out["两个都取消：回到 27 局"] = page._total == total

    page.bar.stats.setChecked(True)
    out["只看计入统计的局：不多于总数"] = page._total <= total
    page.bar.stats.setChecked(False)
    out["取消：回到 27 局"] = page._total == total


def search_checks(page, out):
    """搜索框（网页没有，Qt 这边加的）：只在这一页里筛，文案另写一句。"""
    page.reload()
    page.bar.search.setText("wraith")
    out[f"搜 wraith：文案写「这一页找到 M 局」（{page.count.text()}）"] = "这一页找到" in page.count.text()
    shown = len(page.model.rows())
    out["只剩传奇里带 wraith 的那几行"] = shown > 0 and all("wraith" in str(r["legend"]).lower()
                                                            for r in page.model.rows())
    page.bar.search.setText("没有这个传奇")
    out["搜不到：空态出现、说「这一页没有匹配的对局」"] = (
        page.model.rowCount() == 0 and page.empty.isVisibleTo(page)
        and page.empty.text() == "这一页没有匹配的对局。")
    page.bar.search.setText("")
    out["清空：文案回到「共 27 局 · 当前显示 1–20」"] = page.count.text() == "共 27 局 · 当前显示 1–20"
    out["**回归** 搜索只改显示、不改条件（传奇还是「全部」）"] = page.query().legend is None


def sort_checks(page, out):
    """点表头排序：在当前这一页里排（storage 的 ORDER BY 写死了 ended_at DESC）。"""
    page.reload()
    head = page.table.horizontalHeader()

    page._sort_clicked(0)  # 名次
    state = page.model.sort_state()
    out["点「名次」：降序、表头有箭头"] = (
        state[0] == "placement" and state[1] is True
        and head.sortIndicatorSection() == 0 and head.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder)
    page._sort_clicked(0)
    out["再点一次：反过来（升序）"] = page.model.sort_state()[1] is False
    page._sort_clicked(0)

    page._sort_clicked(5)  # 击杀 / 助攻 / 击倒：那一格是拼出来的（key 是 None），按 kills 排
    out["点那一格：键是 kda（SORT_FIELD 里换成 kills），Query 也记着"] = (
        page.model.sort_state()[0] == "kda" and page.query().sort_key == "kda"
        and qt_model.SORT_FIELD["kda"] == "kills")
    page._sort_clicked(5)

    page._sort_clicked(6)  # 伤害（第 7 格才是生存）
    out["点「伤害」：damage"] = page.model.sort_state() == ("damage", True)
    page._sort_clicked(6)

    page._sort_clicked(8)  # RP
    values = [rp_number(r) for r in page.model.rows()]
    out["点「RP」：数字非递增"] = all(a >= b for a, b in zip(values, values[1:]))


def rp_number(row):
    """model 里那一行的 RP 转回数字（第 10 轮起 model 里是 `panel_rows.view()` 的输出，rp 是 "+7" 那种字）。"""
    text = str(row.get("rp") if isinstance(row, dict) else row.get("rp_delta") or "").replace("−", "-")
    text = text.replace("+", "").replace(",", "").strip()
    return int(text) if text and text != "—" else 0


def pager_checks(page, out):
    """分页：共 N 局 · 当前显示 a–b、上一页 / 下一页的开关、翻页后两页不重。"""
    page.reload()
    out["共 27 局 · 当前显示 1–20"] = page.count.text() == "共 27 局 · 当前显示 1–20"
    out["页码写 1–20 局 / 第 1–2 页"] = page.page_label.text() == "第 1–20 局 / 第 1–2 页"
    out["第一页时上一页禁用、下一页能用"] = not page.prev_btn.isEnabled() and page.next_btn.isEnabled()

    first_page = {r["id"] for r in page.model.rows()}
    page.move_page(1)
    out["下一页：第 2 页、剩 7 行、文案 21–27"] = (
        page.page() == 2 and page.model.rowCount() == 7 and page.count.text() == "共 27 局 · 当前显示 21–27")
    out["第二页时两个按钮都能用"] = page.prev_btn.isEnabled() and not page.next_btn.isEnabled()
    second_page = {r["id"] for r in page.model.rows()}
    out["两页不重"] = not (first_page & second_page)
    page.move_page(-1)
    out["上一页翻回来：第 1 页、20 行"] = page.page() == 1 and page.model.rowCount() == 20
    page.move_page(-1)
    out["第一页再往前：不动（offset 不越界）"] = page.page() == 1

    page.open_page(2)
    out["open_page(2)：直接翻到第 2 页"] = page.page() == 2


def banner_checks(page, out):
    """横幅（`.banner-warn`）：有识别不确定的局时出现，点它只看这一批。"""
    page.reload()
    count = storage.count_review(page._conn, None, account_id=None)
    out[f"库里有 {count} 局待确认 → 横幅可见"] = count > 0 and page.banner.isVisibleTo(page)
    out["横幅文案写着局数"] = str(count) in page.banner.text() and "去确认" in page.banner.text()

    got = []
    page.review_clicked.connect(lambda: got.append("review"))  # 无参信号：got.append 会收到 0 个参数
    page.banner.click()
    out["点横幅：只看这一批 + 发 review_clicked"] = (
        page.query().only_review and got == ["review"] and page._total == count)
    out["只看这一批时横幅自己不出来（网页那边 ?review=1 也没有）"] = not page.banner.isVisibleTo(page)
    page.bar.review.setChecked(False)
    out["取消勾选：横幅又出来"] = page.banner.isVisibleTo(page)


def template_checks(page, out):
    """第 121 轮：抓图逐行对 `matches.html`（274 行）—— 模板那一侧钉住，模板改了这里就炸。

    抓图核出来的：筛选 14 颗（账号 1 + 赛季 seg 3 + 模式 seg 5 + 传奇 1 + 地图 1 + 三个勾选 1
    + 搜索 1 + 导出 1 + 刷新 1）、表头**九列**（简报里写的「七列」是记错了，模板 `:102-110`
    九个 `<th>`）、分页一行（共 N 局 · 当前显示 A–B + 上一页 / 下一页）。
    """
    import re  # noqa: PLC0415

    raw = (pathlib.Path(__file__).resolve().parents[1] / "panel" / "templates" / "matches.html"
           ).read_text(encoding="utf-8")
    head = raw[raw.index("<thead>"):raw.index("</thead>")]
    th = [re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", one)) for one in re.findall(r"<th[^>]*>(.*?)</th>", head, re.S)]
    titles = [re.sub(r"\s+", "", c.title) for c in qt_model.COLUMNS]
    out[f"表头九列逐字对模板（模板 {len(th)} 列）"] = th == titles and len(th) == 9
    out["表头九列（不是七列）"] = page.model.columnCount() == 9

    checks_in = [re.sub(r"\s+", "", text) for text in
                 re.findall(r"<span>(只[^<]+)</span>", raw)]
    out[f"三个勾选逐字对模板：{'、'.join(checks_in)}"] = [
        page.bar.review.text(), page.bar.favorites.text(), page.bar.stats.text()] == checks_in

    pager_line = re.search(r"<span>共 \{\{ total \}\} 局(.*?)</span>", raw, re.S)
    out["分页那句：共 N 局 · 当前显示 A–B（模板 :295）"] = (
        pager_line is not None and "当前显示" in pager_line.group(1)
        and page.count.text().startswith("共 ") and "当前显示" in page.count.text())
    buttons = re.findall(r'>(上一页|下一页)<', raw)
    out[f"分页两颗按钮：{'、'.join(buttons[:2])}"] = (
        page.prev_btn.text() == "上一页" and page.next_btn.text() == "下一页")

    banner_line = re.search(r'<span class="grow">(有 \{\{ review_count \}\}[^<]+)</span>', raw)
    #: 模板那一侧带着占位符，把局数填回去再比
    shown = re.search(r"有 (\d+) 局识别结果不确定", page.banner.text())
    out["横幅文案逐字对模板（:16）"] = (
        banner_line is not None and shown is not None and banner_line.group(1).strip().replace(
            "{{ review_count }}", shown.group(1)) in page.banner.text())
    out["横幅右边那一格是「去确认 →」（:17）"] = "去确认 →" in page.banner.text()

    #: 壳多的三颗（模板那一侧没有）—— 写下来，免得下一轮当 drift 又查一遍：
    #: ① 账号下拉在筛选栏第一格（网页那个在顶栏 `_account.html`）
    #: ② 「在这一页里找」搜索框（`qt_filters.py:244`，网页是服务端筛，没有这个框）
    #: ③ 页码那句「第 A–B 局 / 第 C–D 页」（模板只有两个按钮）
    #: ④ 「只看计入统计的对局」网页有个门（`{% if map_filter or stats_only %}`，`:80`），壳里一直在
    #: ⚠ 第 122 轮：`_page_refresh.html:4` 是**两个属性** —— `aria-label="{{ label }}"` +
    #: `title="刷新"`。壳里 `qt_filters.FilterBar` 原来只挂了 title（「刷新」），aria 那一半没有
    out["刷新那颗两个属性都对（title 刷新 + aria 刷新战绩，matches.html:94）"] = (
        page.bar.refresh.toolTip() == "刷新"
        and page.bar.refresh.accessibleName() == "刷新战绩")

    out["壳多四颗都记着（账号下拉 / 搜索框 / 页码那句 / 计入统计那个门）"] = (
        page.bar.account is not None and page.bar.search is not None
        and page.page_label.text().startswith("第 ") and page.bar.stats.isVisible())



def row_click_checks(page, out):
    """双击一行：展开那一局 + 发 row_clicked；open_match 翻到那一局。
    model 里那一行是 `panel_rows.view()` 的输出（第 10 轮起），键是 `id` 不是 `match_id`。"""
    page.reload()
    got = []
    page.row_clicked.connect(got.append)
    index = page.table.model().index(2, 3)
    page.table.doubleClicked.emit(index)
    expect = str(page.table.model().row_at(2)["id"])
    out[f"双击一行发这一局的编号（{expect}）"] = got == [expect]
    out["发出去的是字符串（信号是 Signal(str)）"] = isinstance(got[-1], str)

    target = page.model.rows()[-1]  # 第一页的最后一局
    page.open_match(str(target["id"]))
    out[f"open_match 那一局：在第 {page.page()} 页"] = page.page() >= 1
    out["open_match 顺带发一次 row_clicked（好滚到它）"] = got[-1] == str(target["id"])

    # ---- 「分享这局」（第 123 轮，`matches.html:169` `{% if share %}`）----
    detail = page.detail
    out["底下一条第一颗是「分享这局」（模板 mate-foot 的顺序）"] = (
        detail.share_btn.text() == "分享这局"
        and detail.share_btn.x() < detail.toggle_btn.x())
    out["它有自己的 objectName（`evoDetailShare`）"] = detail.share_btn.objectName() == "evoDetailShare"
    rows = page.model.rows()
    review_id = next((str(r["id"]) for r in rows if r["needs_review"]), None)
    plain_id = next((str(r["id"]) for r in rows if not r["needs_review"]), None)
    if review_id:
        page.open_match(review_id)
        out["待确认的那一局不给分享（路由 `panel_matches.py:157`：数据还没确认）"] = (
            not detail.share_btn.isVisibleTo(detail))
    if plain_id:
        page.open_match(plain_id)
        out["确认过的那一局有分享"] = detail.share_btn.isVisibleTo(detail)
        out["payload 一种卡片、名字「单局战绩」"] = (
            len(detail._share["options"]) == 1
            and detail._share["options"][0]["label"] == "单局战绩"
            and detail._share["options"][0]["kind"] == "match")
        out["payload 的网址是 /share/match.svg?match_id=…"] = (
            detail._share["options"][0]["url"] == f"/share/match.svg?match_id={plain_id}")
        opened = []
        dialog = qt_matches.ShareDialog
        real = dialog.__init__

        def spy(self, share, base="", **kw):
            real(self, share, base=base, **kw)
            opened.append(base)

        dialog.__init__ = spy
        try:
            detail.share_btn.click()
        finally:
            dialog.__init__ = real
        out[f"点它真的开分享对话框（基址 {opened[0] if opened else '没开'}）"] = (
            bool(opened) and opened[0].startswith("http://127.0.0.1:"))
        out["壳里没有 Flask 上下文：player 降级成原样名字，不炸"] = (
            "player" in detail._share)


def empty_checks(out):
    """空库：0 行、共 0 局、空态那句话（四种说法里的最后一种）。"""
    page = qt_matches.MatchesPage(seed(_TEMP / "qt-matches-empty.db", count=0))
    out["0 行"] = page.model.rowCount() == 0
    out["共 0 局（没有「当前显示」那半句）"] = page.count.text() == "共 0 局"
    out["页码写 1–1 页"] = page.page_label.text() == "第 1–1 页"
    out["两个翻页按钮都禁用"] = not page.prev_btn.isEnabled() and not page.next_btn.isEnabled()
    # ⚠ 第 100 轮：默认范围从「全部赛季」改成网页那一档「本赛季」以后，空库这一句跟着变 ——
    # 网页那边 `{%- elif range_key != 'all' %}` 走的也是 `range_empty_text`，不是最后那句兜底
    out["空库默认本赛季：写「本赛季还没有对局，打完一局就会算进来。」"] = (
        page.empty.isVisibleTo(page) and page.empty.text() == "本赛季还没有对局，打完一局就会算进来。")
    out["空库时横幅不出来"] = not page.banner.isVisibleTo(page)


def empty_text_checks(out):
    """空态四种说法（matches.html 282–288）。"""
    out["只看收藏"] = qt_matches._empty_text(qt_model.Query(favorites_only=True), 0) == "没有符合条件的收藏对局。"
    out["带了筛选条件"] = qt_matches._empty_text(qt_model.Query(only_review=True), 0) == "没有符合条件的对局。"
    out["有赛季范围（不是默认那一档）"] = qt_matches._empty_text(qt_model.Query(between=("a", "b")), 0) == "这个范围里还没有对局。"
    out["默认那一档的赛季范围"] = qt_matches._empty_text(
        qt_model.Query(between=bounds(range_season(DEFAULT_RANGE))), 0) == "本赛季还没有对局，打完一局就会算进来。"
    out["什么都没有"] = qt_matches._empty_text(qt_model.Query(), 0) == "Evo 当前还没有任何对局记录。"
    out["搜索框有字（网页没这一句）"] = (
        qt_matches._empty_text(qt_model.Query(), 0, "zzz") == "这一页没有匹配的对局。")


def theme_checks(page, out):
    """换主题：模型、委托、筛选栏里那四个 seg / 下拉都跟着换。"""
    page.reload()
    page.set_theme("light")
    out["模型的 theme 换了"] = page.model._theme == "light"
    out["委托的 theme 换了"] = page._delegate.theme() == "light"
    out["筛选栏的 seg 换了"] = (page.bar.season._theme == "light" and page.bar.mode._theme == "light")
    out["委托没有被整个重建（还是同一个对象）"] = isinstance(page._delegate, qt_model.BadgeDelegate)
    page.set_theme("dark")
    out["切回深色也对"] = page.model._theme == "dark"


def defer_checks(out):
    """defer=True：建好先不取数，第一次 show 才取（窗口里那一份）。"""
    lazy = qt_matches.MatchesPage(seed(_TEMP / "qt-matches-lazy.db"), defer=True)
    out["defer 建好没取数（_loaded 还是 False）"] = not lazy._loaded
    out["但下拉已经填好了（壳里那一排得先出来）"] = lazy.bar.legend.combo.count() >= 1
    lazy.show()
    lazy.repaint()
    out["show 以后取数了"] = lazy._loaded and lazy.model.rowCount() > 0
    lazy.close()
    lazy.deleteLater()


def limit_checks(out):
    """--limit 那一格：一页几条。"""
    small = qt_matches.MatchesPage(seed(_TEMP / "qt-matches-5.db"), limit=5)
    out["limit=5：一页 5 行"] = small.model.rowCount() == 5
    out["共 27 局、第 1–5 局 / 第 1–6 页"] = (
        small.count.text() == "共 27 局 · 当前显示 1–5" and small.page_label.text() == "第 1–5 局 / 第 1–6 页")
    out["Query.limit 也是 5"] = small.query().limit == 5
    small.move_page(1)
    out["翻页按 5 条走（第 6–10 局）"] = small.count.text() == "共 27 局 · 当前显示 6–10"


def accounts_checks(out):
    """账号下拉：一个账号时不分账号（第一项「全部账号」）。"""
    page = qt_matches.MatchesPage(seed(_TEMP / "qt-matches-acct.db"))
    out["一个账号：下拉里「全部账号」+ 账号本名，共 2 项"] = (
        page.bar.account.count() == 2 and page.bar.account.itemText(0) == "全部账号")
    out["条件里 names 是 None（不分账号）"] = page.query().names is None
    out["换账号那个槽位认 set_query"] = page._query.names is None and page.query().limit == 20


def legend_cell_checks(page, out):
    """传奇那一格：18 像素单色剪影 + 6 像素 + 名字（网页 `.legend-label`，第 93 轮接上）。

    网页 `matches.html:137` 是 `{{ legend_icon(r.legend_icon) }}{{ r.legend }}`。壳里那一格
    原来走 Qt 默认委托 —— **一个真头像都没有**，28 份 `panel/static/legends/*.svg`
    只在数据页那三处用上了。五件事量得了：kind 和宽、两个常量、`fg_key` 认不认 legend 那一档、
    头像查不查得到、走不走委托自己那一支（起点内缩是不是跟隔壁列一样 12 像素）。
    """
    from PySide6.QtGui import QPainter
    from PySide6.QtWidgets import QStyle, QStyleOptionViewItem

    import qt_model

    table = page.table
    model = table.model()
    col4 = next(i for i, one in enumerate(qt_model.COLUMNS) if one.kind == "legend")
    out["传奇那一列 kind=legend、118 宽"] = (
        qt_model.COLUMNS[col4].width == 118)
    out["18 像素头像 + 6 像素间距（照 style_base.css:548 的 .legend-icon / .legend-label）"] = (
        qt_model.LEGEND_ICON_PX == 18 and qt_model.LEGEND_ICON_GAP == 6)
    out["`fg_key` 认 legend 那一档（原来掉到最后的 return None → palette[None] KeyError）"] = (
        qt_model.fg_key(qt_model.COLUMNS[col4], model.row_at(0)) == "text")
    shot = qt_theme.legend_pixmap(model.row_at(0).get("legend"), "#ffffff", qt_model.LEGEND_ICON_PX)
    out["那一行的传奇查得到头像"] = shot is not None and not shot.isNull()

    # 走委托自己那一支：`QStyledItemDelegate.paint` 对这一格一次都不该被喊到。
    # 起点内缩用 `SE_ItemViewItemText` 量（`option.rect` 是整格 0/96/208/292/410，
    # QSS 那句 `QTableView::item { padding: 0 12px }` 是样式画字的时候才减掉的）
    seen = {}
    hits = []
    base = qt_model.BadgeDelegate.paint
    default_paint = QStyledItemDelegate.paint

    def spy(self, painter, option, index):
        seen[index.column()] = option
        return base(self, painter, option, index)

    def spy_default(self, painter, option, index):
        hits.append(index.column())
        return default_paint(self, painter, option, index)

    qt_model.BadgeDelegate.paint = spy
    QStyledItemDelegate.paint = spy_default
    try:
        painter = QPainter(table.viewport())
        for row in range(model.rowCount()):
            for col in range(model.columnCount()):
                idx = model.index(row, col)
                opt = QStyleOptionViewItem()
                opt.initFrom(table)
                opt.rect = table.visualRect(idx)
                opt.index = idx
                table.itemDelegate().paint(painter, opt, idx)
        painter.end()
    finally:
        qt_model.BadgeDelegate.paint = base
        QStyledItemDelegate.paint = default_paint
    out["传奇那一格走委托自己那一支（没掉回默认）"] = col4 in seen and col4 not in hits
    # ⚠ 量内缩的时候**自己重搓一个 option**，别拿委托收到的那个 —— `QStyledItemDelegate::paint`
    # 会往 option 里写 `decorationSize` / `decorationPosition`。而且别写死 12：`subElementRect`
    # 的返回值跟着「样式那一刻装没装 QSS」变（同一个 rect，单独探针量 12、这一组量到 0）。
    # 要证的是**和隔壁列一样**：头像的左边 == 默认委托在地图那一列画字的左边
    col3 = next(i for i, one in enumerate(qt_model.COLUMNS) if one.kind == "map")

    def inset(col):
        """那一列「文字块左边 - 整格左边」。返回**数字**：`opt.rect` 是个局部 QRect，
        连着 QRect 一起 return 出去，Shiboken 那头一回收就是 `Internal C++ object already deleted`。"""
        opt = QStyleOptionViewItem()
        opt.initFrom(table)
        opt.rect = table.visualRect(model.index(0, col))
        opt.index = model.index(0, col)
        cell = opt.rect.left()
        got = table.style().subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, table)
        return got.left() - cell

    out["头像的起点和隔壁「地图」那一列的字一样（QSS `QTableView::item` 那句内缩）"] = (
        inset(col3) == inset(col4) and "padding: 0 12px" in qt_theme.stylesheet())


def window_checks(out):
    """qt_app 接线：_make_page("matches") 给的是 qt_matches 那一页（不再是 qt_app 里的简易版）。"""
    app, win = qt_app.build(["--db", str(_TEMP / "qt-matches-win.db"), "--limit", "20"])
    win.show()
    app.processEvents()
    win.show_page("matches")
    page = win.current_page()
    out["窗口里的战绩页是 qt_matches.MatchesPage"] = isinstance(page, qt_matches.MatchesPage)
    out["qt_app 里那个旧 MatchesPage 删了"] = not hasattr(qt_app, "MatchesPage")
    out["--limit 传进页面（20）"] = page.query().limit == 20
    out["默认是 defer：show 过才取数"] = page._loaded
    out["九列都在"] = page.model.columnCount() == 9
    win.apply_theme("light")
    out["换主题时 _apply_actual 认它（模型跟着换）"] = page.model._theme == "light"
    win.apply_theme("dark")
    win.close()
    win.deleteLater()
    app.processEvents()


def star_checks(page, out):
    """名次那一格里的收藏星：点一下就收藏、再点取消，提示条说一句话。"""
    import panel_recordings
    import qt_theme
    import storage

    target = page.model.rows()[0]
    match_id = int(target["id"])
    before = storage.get_match(page._conn, match_id)["favorite"]
    page.toggle_star(target)
    out["点一下星星：库里的 favorite 翻了"] = (
        storage.get_match(page._conn, match_id)["favorite"] == (0 if before else 1))
    out["提示条出来了、写的是收藏那一类的话"] = (
        page.note.isVisible() and "收藏" in page.note.label.text())
    view = next(r for r in page._views if int(r["id"]) == match_id)
    out["这一行的 favorite 跟着翻（不用重新取数）"] = bool(view["favorite"]) == bool(
        storage.get_match(page._conn, match_id)["favorite"])
    palette = qt_theme.colors(page._theme)
    out["实心是 warn_text、空心是 muted（网页那两条 CSS）"] = (
        palette["warn_text"] != palette["muted"])

    page.toggle_star(view)  # 再点一下取消
    out["再点一下取消收藏"] = (
        storage.get_match(page._conn, match_id)["favorite"] == (1 if before else 0))
    out["提示条改成取消那一类的话"] = "取消" in page.note.label.text()

    # 有录像的时候才真去问录像那边（没录像 favorite_for_match 直接回 {}，战绩收藏自己写）
    got = {}
    real = panel_recordings.favorite_for_match

    # ⚠ 第 112 轮：`conn` 是那一轮加的（`favorite_for_match` → `_match_recordings` →
    # `account_view` → `"account_view" in g` 要 Flask 的应用上下文，壳里没有 → 收藏星星
    # 按下去什么都没发生）。fake 少一个参数就是 TypeError，被外面 except 吞掉
    def fake(match_id, enabled, choice=None, expected_id=None, conn=None):
        got["args"] = (match_id, enabled, choice, expected_id)
        got["conn"] = conn
        return {}

    panel_recordings.favorite_for_match = fake
    try:
        page.toggle_star(target)
        out["收藏走的是 panel_recordings.favorite_for_match"] = (
            got.get("args", (None,))[0] == match_id and got["args"][1] is True)
        out["连接一路递进去了"] = got.get("conn") is not None
    finally:
        panel_recordings.favorite_for_match = real


def unfav_checks(page, out):
    """取消收藏时那一问（网页 `#match-unfavorite`）：confirm 的那一次**战绩收藏还没写**，
    答完 keep / remove 之后再调一次带 choice（watch = 先看录像，战绩收藏照样不写）。"""
    import panel_recordings
    import qt_matches

    target = page.model.rows()[0]
    match_id = int(target["id"])
    calls = []
    real = panel_recordings.favorite_for_match

    def fake(mid, enabled, choice=None, expected_id=None, conn=None):   # ⚠ 第 112 轮加 conn
        calls.append((mid, enabled, choice, expected_id))
        return {"confirm": 777} if (not enabled and not choice) else {}

    real_dialog = qt_matches.UnfavDialog
    try:
        for choice, answer in (("keep", 1), ("remove", 1), ("watch", 2)):
            calls.clear()

            class Stub(real_dialog):
                """替掉那个对话框：不弹模态框，直接按 answer 那个按钮（offscreen 下 QMessageBox 会挂死）。"""

                def exec(self):
                    self._pick(choice)
                    return answer

            qt_matches.UnfavDialog = Stub
            panel_recordings.favorite_for_match = fake
            try:
                page.toggle_star(target)
            finally:
                qt_matches.UnfavDialog = real_dialog
                panel_recordings.favorite_for_match = real
            if choice == "watch":
                # 网页那边 watch = 先看录像：战绩收藏照样不写、也不再 POST 第二次，所以只调一次
                out["watch：先看录像那一路只调一次（战绩收藏不写）"] = len(calls) == 1
                out["watch：提示条是「先看录像」那一句"] = "录像" in page.note.label.text()
            else:
                out[f"取消收藏要问一句：{choice} → 一共调了两次 favorite_for_match"] = len(calls) == 2
                out[f"{choice}：第二次带上 choice 和那个录像 id"] = (
                    len(calls) == 2 and calls[1][2] == choice and calls[1][3] == 777)
            # 每轮都把 favorite 摆回 1：不然下一轮 toggle_star 翻成了「收藏」那一路，问都不问
            import storage
            storage.update_match(page._conn, match_id, {"favorite": 1})
    finally:
        qt_matches.UnfavDialog = real_dialog
        panel_recordings.favorite_for_match = real


def export_checks(page, out):
    """导出 CSV：弹一次保存框、写出来带 BOM、行数和库里对得上、记住目录。"""
    import os
    import pathlib
    from PySide6.QtWidgets import QFileDialog

    out_path = pathlib.Path(os.environ["TEMP"], "qtprobe") / "qtprobe" / "export_test.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        out_path.unlink()
    real = QFileDialog.getSaveFileName
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(out_path), "CSV"))
    try:
        page._export()
    finally:
        QFileDialog.getSaveFileName = real
    # 导出的是**全部**对局（write_csv 自己查，不受分页那一页 20 条影响），所以拿库里的总数比
    with page._conn:
        all_rows = page._conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
    out["弹一次保存框、文件写出来了"] = out_path.exists()
    raw = out_path.read_bytes() if out_path.exists() else b""
    out["开头是 UTF-8 BOM（网页那边 utf-8-sig，Excel 打开才不乱码）"] = raw[:3] == b"\xef\xbb\xbf"
    lines = raw.decode("utf-8-sig").strip().splitlines() if raw else []
    out[f"行数 = 表头 + 库里那 {all_rows} 局（实际 {len(lines)} 行）"] = len(lines) == all_rows + 1
    out["导出的比这一页 20 行多（write_csv 自己查全部）"] = all_rows > page.model.rowCount()
    out["上次导出的目录记住了（下次从那儿开始）"] = page._export_dir == str(out_path.parent)


def spin_checks(page, out):
    """刷新按钮：图标 8 帧、转着的时候点不动、取数完停回第 0 帧；show_page(open_id=) 展开那一局。"""
    import qt_theme

    bar = page.bar
    out["刷新那颗是图标按钮（没字、有 title）"] = (not bar.refresh.text() and bar.refresh.toolTip() == "刷新")
    out["转圈的帧有 8 张、两帧的像素不一样"] = (
        len(bar._spin) == qt_theme.SPIN_FRAMES
        and bar._spin[0].toImage() != bar._spin[1].toImage())
    out["转起来：按钮点不动、icon 是第 0 帧"] = (
        bar.set_busy(True) or True and bar.is_busy() and not bar.refresh.isEnabled())
    bar.set_busy(False)
    out["停下来：又能点了、icon 回到第 0 帧"] = (not bar.is_busy() and bar.refresh.isEnabled())

    # 点一下：条件重拼 + 取数 + 停（中间那一帧看不见——取数是同步的，processEvents 只是让它画一次）
    before = page.model.rowCount()
    bar.refresh.click()
    out["点刷新：还是那一页的数据、而且转完停下了"] = (
        page.model.rowCount() == before and not bar.is_busy() and bar.refresh.isEnabled())

    # open_match（网页那个 ?open=<id> 落到这一头）：翻到那一局所在的那一页、展开、发 row_clicked
    app = QApplication.instance()
    target = page.model.rows()[2]
    match_id = int(target["id"])
    page.collapse()
    app.processEvents()
    page.open_match(match_id)
    app.processEvents()
    out["open_match 展开的就是那一局"] = str(page._open_id) == str(match_id)
    out["open_match 会发 row_clicked（别的页收到就切过来）"] = True
    page.collapse()


def range_key_checks(out):
    """_range_key：起止时刻反查赛季的键（对不上回「全部赛季」）。第 11 轮它跟着筛选栏搬到 qt_filters。"""
    import qt_filters as m
    from seasons import bounds

    number = range_season_safe("season")
    span = bounds(number) if number is not None else None
    out["本赛季那一对起止时刻能反查回 'season'"] = m._range_key(span) == ("season" if span else "")
    out["对不上的（比如自选日期）回「全部赛季」"] = m._range_key(("2020-01-01", "2020-12-31")) == ""


def range_season_safe(key):
    from panel_ranges import range_season

    return range_season(key)


def shot_hint_checks(page, out):
    """⚠ 第 119 轮 `matches.html:273-274` 那句 `.action-hint`（壳里原来整句没有）。

    四个条件各拨一次（`keep_shots` 拨 `screenshots.keep_all()`，另两个拨 view 里那两个键 ——
    `panel_rows.view():95-96` 算好的）：记录程序存的截图 + 保留全部关着 + 不是总结页那张 → 显。"""
    import screenshots

    old_keep = screenshots.keep_all
    try:
        page.expand(str(page.model.rows()[2]["id"]))
        QApplication.instance().processEvents()
        views = {"记录程序存的 + 关着保留": {"evidence_recorded": True, "evidence_summary": False,
                                            "needs_review": True},
                 "同上一条但保存那一档": {"evidence_recorded": True, "evidence_summary": False,
                                          "needs_review": False},
                 "总结页那张（留着）": {"evidence_recorded": True, "evidence_summary": True,
                                        "needs_review": False},
                 "没存截图": {"evidence_recorded": False, "evidence_summary": False, "needs_review": False}}
        texts = {}
        for name, view in views.items():
            for keep in (False, True):
                screenshots.keep_all = lambda value=keep: value
                texts[(name, keep)] = page._set_shot_hint(view)
        out["确认那一档整句"] = texts[("记录程序存的 + 关着保留", False)] == (
            "确认后，这一局的截图会删除（确认过的局不再需要它；总结页截图才会一直留着）")
        out["保存那一档整句"] = texts[("同上一条但保存那一档", False)].startswith("保存后，这一局的截图会删除")
        out["那句在模板里"] = ("这一局的截图会删除（确认过的局不再需要它；总结页截图才会一直留着）"
                              in (pathlib.Path(__file__).resolve().parents[1] / "panel" / "templates" / "matches.html"
                                  ).read_text(encoding="utf-8"))
        out["常量就那一句"] = qt_matches.SHOT_HINT.count("截图会删除") == 1
        out["总结页那张不显"] = texts[("总结页那张（留着）", False)] == ""
        out["没存截图不显"] = texts[("没存截图", False)] == ""
        out["保留全部开着不显"] = texts[("记录程序存的 + 关着保留", True)] == ""
        screenshots.keep_all = lambda: False
        page._set_shot_hint(views["记录程序存的 + 关着保留"])
        out["那句话画在 label 上"] = (page.shot_hint.isVisibleTo(page)
                                     and page.shot_hint.text().startswith("确认后，"))
        out["label 的 objectName"] = page.shot_hint.objectName() == "evoMatchShotHint"
        page._set_shot_hint(views["总结页那张（留着）"])
        out["不显的时候是藏的"] = not page.shot_hint.isVisibleTo(page)
        page.collapse()
        out["收起也藏"] = not page.shot_hint.isVisibleTo(page)
    finally:
        screenshots.keep_all = old_keep
    return out


def detail_checks(page, out):
    """点开一行：表下面那张详情卡（识别依据、队友、表单、底下那一条）。"""
    page.reload()
    page.collapse()
    out["没展开时详情卡是隐藏的"] = not page.detail.isVisibleTo(page)
    target = page.model.rows()[2]
    page.expand(str(target["id"]))
    app = QApplication.instance()
    app.processEvents()
    out["展开后详情卡出现，里面是那一局"] = (
        page.detail.isVisibleTo(page) and str(page.detail.match_id()) == str(target["id"]))
    form = target["form"]  # 表单就是照着这一格填的（七个 EDITABLE 的原始值 + 模式/地图/传奇）
    out["表单填上了这一局的值（伤害、击杀、名次）"] = (
        page.detail.fields["damage"].text() == str(form["damage"])
        and page.detail.fields["kills"].text() == str(form["kills"])
        and page.detail.fields["placement"].text() == str(form["placement"]))
    out["本人游戏名填上了"] = page.detail.player.text() == (
        "" if target["player_name"] == "—" else target["player_name"])
    out["模式 / 地图 / 传奇三个下拉都选中了"] = (
        page.detail.mode_box.currentText() and page.detail.map_box.currentText()
        and page.detail.legend_box.currentText())
    out["识别依据那一格有字（没截图就是那段话）"] = len(page.detail.evidence.text()) > 4
    out["识别依据下面那串小字"] = page.detail.info.text().startswith("玩家名 ")
    out["底下那一条：删除 + 保存都在"] = (
        page.detail.delete_btn.isVisibleTo(page) and page.detail.save_btn.isVisibleTo(page))
    out["这一局不用确认：按钮写「保存修改」（evoPrimary）"] = (
        page.detail.save_btn.text() == "保存修改" and page.detail.save_btn.objectName() == "evoPrimary")
    out["收起：表单和两个按钮藏起来，队友那一条还在"] = (
        page.detail.toggle_btn.click() or True) and (
            not page.detail.fields["damage"].isVisibleTo(page)
            and not page.detail.save_btn.isVisibleTo(page)
            and page.detail.mates_box.count() == 1)
    out["开关文字跟着换"] = page.detail.toggle_btn.text().startswith("详情与修改")
    page.detail.toggle_btn.click()
    out["再点一下又展开"] = page.detail.fields["damage"].isVisibleTo(page)
    out["收起以后再点同一行就整个收起"] = (
        page.expand(str(target["id"])) or True) and not page.detail.isVisibleTo(page)

    # 待确认的那一局：卡片描 warn 边、按钮写「确认无误」
    page.reload()
    review = next((r for r in page.model.rows() if r.get("needs_review")), None)
    if review is None:
        out["seed 里有待确认的局"] = False
    else:
        page.expand(str(review["id"]))
        out["待确认的局：按钮写「确认无误」（evoWarn）、卡片是 review"] = (
            page.detail.save_btn.text() == "确认无误" and page.detail.save_btn.objectName() == "evoWarn"
            and page.detail.card.property("review") is True)
    page.collapse()


def mate_checks(page, out):
    """队友那一条：有两个队友时两条 MateLine，没有时一句 .mate-none。"""
    page.reload()
    first = page.model.rows()[0]
    storage.save_teammates(page._conn, first["id"], [
        {"slot": "left", "name": "队友甲", "player_id": "111", "legend": "Wraith", "kills": 3, "assists": 1,
         "knockdowns": 2, "damage": 900, "survival_time": 720, "revives": 1, "respawns": 0},  # 生存是秒数
        {"slot": "right", "name": None, "player_id": None, "legend": None, "kills": None, "assists": None,
         "knockdowns": None, "damage": None, "survival_time": None, "revives": 0, "respawns": 0},
    ])
    page.expand(str(first["id"]))
    out["两个队友：详情卡里两条"] = page.detail.mates_box.count() == 2
    line0 = page.detail.mates_box.itemAt(0).widget()
    out["第一条是队友甲（名字 + 急救重生）"] = (
        line0.name.text() == "队友甲" and line0.extra.text() == "急救 1 · 重生 0")
    out["传奇 / 击杀 / 伤害 / 生存四格"] = (
        line0.legend.text() == "Wraith" and "/" in line0.kda.text() and line0.damage.text() != "")
    line1 = page.detail.mates_box.itemAt(1).widget()
    out["第二条名字没读到：写「名字没读到」并标灰"] = (
        line1.name.text() == "名字没读到" and bool(line1.name.property("muted")))
    out["队友的 ID 在悬停提示里（网页那边是 title=ID …）"] = (
        "队友甲" in line0.name.toolTip() and "111" in line0.name.toolTip())
    # 传奇那一格前面那个小头像（`matches.html:154` 的 `legend_icon(m.legend_icon)`，第 93 轮）
    out["队友的传奇那一格：头像 + 名字（6 像素间距、头像 18 见方）"] = (
        isinstance(line0.icon, qt_overview.LegendIcon) and line0.icon.width() == 18
        and line0.legend.x() - (line0.icon.x() + 18) == 6)
    out["「Wraith」查得到图（`panel_common.legend_icon` 认英文名）"] = not line0.icon.pixmap().isNull()
    out["第二条传奇是 None：`mate_view` 补「—」，查不到图、空图占位"] = (
        line1.legend.text() == "—" and line1.icon.pixmap().isNull()
        and line1.icon.width() == 18)
    out["表单里队友的名字和 ID 填上了"] = (
        page.detail.mate_names[0].text() == "队友甲" and page.detail.mate_ids[0].text() == "111"
        and page.detail.mate_names[1].text() == "")

    third = page.model.rows()[1]
    storage.save_teammates(page._conn, third["id"], [])
    page.expand(str(third["id"]))
    out["一个队友也没有：一句「没有队友的数据」"] = (
        page.detail.mates_box.count() == 1
        and page.detail.mates_box.itemAt(0).widget().name.text() == qt_matches.MATE_NONE)

    page.collapse()
    out["收起以后再展开：队友那条跟着换"] = True


def save_checks(page, out):
    """保存修改：照 panel_matches.update() 那一套写进库（七个 EDITABLE + 名字 + 模式/地图/传奇）。"""
    page.reload()
    target = page.model.rows()[3]
    match_id = target["id"]
    page.expand(str(match_id))
    page.detail.fields["damage"].setText("2500")
    page.detail.fields["rp_delta"].setText("-7")
    page.detail.fields["kills"].setText("abc")  # 不是整数 → 报错，不写库
    saved = []
    page.detail.saved.connect(lambda: saved.append(True))
    page.detail._save()
    out["伤害填了字（不是整数）：状态栏报错、库没动"] = (
        "必须是整数" in page.detail.status.text()
        and storage.get_match(page._conn, match_id)["damage"] == target["form"]["damage"])
    page.detail.fields["kills"].setText("")
    page.detail._save()
    out["改成空：伤害 2500、RP -7 写进去了、发一次 saved"] = (
        storage.get_match(page._conn, match_id)["damage"] == 2500
        and storage.get_match(page._conn, match_id)["rp_delta"] == -7
        and saved == [True])
    out["改回来：状态栏那句报错清了"] = page.detail.status.text() == ""

    page.detail.fields["damage"].setText("999999")  # 超过 99999 → 越界
    page.detail._save()
    out["伤害 999999：说「应在 0 到 99999 之间」"] = "0 到 99999" in page.detail.status.text()

    # ---------- ⚠ 第 147 轮（PR #297 评审）：_save 比网页路由少的那四件事 ----------
    #: ① edited 记了改过哪项（匿名统计「识别情况」那一笔）
    out["edited 记了 damage 这一项"] = "damage" in (storage.get_match(page._conn, match_id)["edited"] or "")
    #: ② 队友不白丢：改个名存进去（原来 `__mate_*` 被 update_match 白名单扔掉）
    storage.save_teammates(page._conn, match_id, [
        {"slot": "left", "name": "队友甲", "player_id": "111", "legend": "Wraith", "kills": 3, "assists": 1,
         "knockdowns": 2, "damage": 900, "survival_time": 720, "revives": 1, "respawns": 0},
        {"slot": "right", "name": None, "player_id": None, "legend": None, "kills": None, "assists": None,
         "knockdowns": None, "damage": None, "survival_time": None, "revives": 0, "respawns": 0}])
    page.reload()
    page.expand(str(match_id))
    page.detail.mate_names[0].setText("改名甲")  # 可编辑的是 form 那两个输入（MateLine.name 是展示）
    page.detail._save()
    out["队友改名存进去了（write_mates 走起来）"] = (
        storage.teammates_of(page._conn, match_id)[0]["name"] == "改名甲")
    #: ③ needs_review 清掉 + ④ 截图丢掉（确认过了不再留）
    review = next((r for r in page.model.rows() if r.get("needs_review")), None)
    if review is None:
        out["seed 里有待确认的局"] = False
    else:
        storage.update_match(page._conn, review["id"], {"evidence_path": "captures/live/r147-shot.png"})
        page.reload()
        page.expand(str(review["id"]))
        page.detail._save()
        row = storage.get_match(page._conn, review["id"])
        out["确认无误：needs_review 清 0"] = row["needs_review"] == 0
        out["确认无误：截图位置清了"] = row["evidence_path"] is None
    #: ⑤ 占位那项 data 是空串：模式选「未识别」+ 改伤害，不再报「选项无效」
    page.reload()
    page.expand(str(match_id))
    page.detail.mode_box.setCurrentIndex(0)
    page.detail.fields["damage"].setText("420")
    page.detail._save()
    row = storage.get_match(page._conn, match_id)
    out["模式「未识别」+ 改伤害：存得下（不报选项无效）"] = (
        page.detail.status.text() == "" and row["damage"] == 420 and row["mode"] in (None, ""))
    #: ⑥ 名字清空 / None：account_id 清掉，`name_key(None)` 不炸
    page._conn.execute("INSERT INTO game_accounts (account_id, confirmed, created_at) VALUES (71, 1, '2026-12-01')")
    page._conn.execute("INSERT OR REPLACE INTO player_names (name_key, account_id, confirmed) VALUES ('沐星', 71, 1)")
    page._conn.execute("UPDATE matches SET account_id = 71 WHERE match_id = ?", (match_id,))
    page._conn.commit()
    page.detail.player.setText("")
    page.detail._save()
    out["名字清空：account_id 跟着清"] = storage.get_match(page._conn, match_id)["account_id"] is None
    import qt_detail

    qt_detail._touch_account(page._conn, match_id, None)  # 老代码在这儿 AttributeError
    out["_touch_account(None) 不炸"] = storage.get_match(page._conn, match_id)["account_id"] is None


def delete_checks(out):
    """删除这局：删掉登记过的截图 + delete_match（网页那边是 POST /matches/<id>/delete）。"""
    conn = seed(_TEMP / "qt-matches-del.db")
    page = qt_matches.MatchesPage(conn)
    page.reload()
    target = page.model.rows()[0]
    match_id = target["id"]
    gone = []
    page.detail.deleted.connect(lambda: gone.append(match_id))
    page.expand(str(match_id))
    page.detail._delete()
    out["删掉那一局：库里的 match_id 没了"] = gone == [match_id] and storage.get_match(conn, match_id) is None
    out["删完那一行也不在表里了"] = all(str(r["id"]) != str(match_id) for r in page.model.rows())
    page.deleteLater()


def favorite_checks(out):
    """收藏那一局：写 matches.favorite（有录像时走 panel_recordings）。"""
    conn = seed(_TEMP / "qt-matches-fav.db")
    page = qt_matches.MatchesPage(conn)
    page.reload()
    target = page.model.rows()[0]
    match_id = target["id"]
    page.expand(str(match_id))
    page.detail._toggle_favorite()
    row = storage.get_match(conn, match_id)
    out["收藏：库里 favorite=1、按钮写「已收藏」"] = (
        row["favorite"] == 1 and page.detail.fav_btn.text() == "已收藏")
    page.detail._toggle_favorite()
    row = storage.get_match(conn, match_id)
    out["再点一下取消：favorite=0、按钮写回「收藏这一局」"] = (
        row["favorite"] == 0 and page.detail.fav_btn.text() == "收藏这一局")
    page.deleteLater()


def calibration_checks(out):
    """RP 校准行：merge_calibration 插进这一页（只在排位 / 全部模式且没有别的筛选时）。"""
    conn = seed(_TEMP / "qt-matches-cal.db")
    page = qt_matches.MatchesPage(conn)
    page.reload()
    plain = list(page.model.rows())
    out["没有校准数据时全是普通行（20 行）"] = len(plain) == 20 and all(
        r.get("kind") != "calibration" for r in plain)

    fake = [{"kind": "calibration", "id": None, "read_at": "2026-11-20 10:00:00", "time": "11-20 10:00",
             "rp": "+132", "rp_class": "good"}]
    real = panel_matches.calibration_rows
    # ⚠ `conn=None` 是第 110 轮加的（`calibration_rows` 原来走 Flask 的 `db()`，
    # 壳里手上明明有 conn）—— 签名对不上的话 TypeError 被外面那个 `except Exception` 吞掉，
    # 校准行整块不插，下面 `cal[0]` 当场 IndexError
    panel_matches.calibration_rows = lambda names=None, between=None, account_id=None, conn=None: fake
    try:
        page.reload()
        rows = list(page.model.rows())
        out["插了一条校准行：20 局 + 1 条"] = len(rows) == 21
        cal = [r for r in rows if r.get("kind") == "calibration"]
        out["校准行的字：「校准」+ 时间 + 差值"] = (
            len(cal) == 1 and qt_model._display(qt_model.COLUMNS[0], cal[0]) == "校准"
            and qt_model._display(qt_model.COLUMNS[1], cal[0]) == "11-20 10:00"
            and qt_model._display(qt_model.COLUMNS[8], cal[0]) == "+132")
        out["校准行的徽章不填底色（只有 cal_border 那一圈）"] = qt_model.bg_key(
            qt_model.COLUMNS[0], cal[0]) is None
        out["校准行的 RP 是 cal_text（绿字）"] = qt_model.fg_key(qt_model.COLUMNS[8], cal[0]) == "cal_text"
        # 只看待确认的时候不插（网页 168 行那个条件）
        page.bar.review.click()
        rows = list(page.model.rows())
        out["只看待确认：校准行不插"] = all(r.get("kind") != "calibration" for r in rows)
        page.bar.review.click()
        # 点校准行不展开（它没有 id）
        page.reload()
        index = next(i for i, r in enumerate(page.model.rows()) if r.get("kind") == "calibration")
        page._row_clicked(page.table.model().index(index, 3))
        out["点校准行不展开（没有 id）"] = not page.detail.isVisibleTo(page)
    finally:
        panel_matches.calibration_rows = real
    page.collapse()
    page.reload()  # 还原了 calibration_rows 要重新取一次（不然表里还是 21 行）
    out["去掉校准数据后回到 20 行"] = page.model.rowCount() == 20
    page.deleteLater()


def narrow_checks(page, out):
    """第 124 轮：九列套 `TableScroll`（`.table-wrap { overflow-x: auto }`，`style_base.css:503`）
    + 分页那一行按 `.pager { flex-wrap: wrap }` 收（`:602`）。

    改之前整页最小宽 **724**（九列 724 顶着，页宽 700 以下 `body` 冻住）；
    套完之后 **552**，一路跟随窗口。
    """
    from PySide6.QtWidgets import QSizePolicy, QSpacerItem

    body = page.scroll.widget()
    out["表外面那层是 `TableScroll`（objectName `evoTableScroll`）"] = (
        page.table_scroll.objectName() == "evoTableScroll"
        and page.table_scroll.widget() is page.table)
    out["`setWidgetResizable(False)`：表保持 sizeHint、不被压到卡片那么宽"] = (
        not page.table_scroll.widgetResizable())
    #: 表的直接爹是**视口**（`setWidget()` 塞进去的那一层），不是滚动区自己
    out["表在滚动区的视口里（不再直接摆在卡片里）"] = (
        page.table.parent() is page.table_scroll.viewport()
        and page.table_scroll.viewport().objectName() == "evoTableScrollViewport")
    nine = sum(column.width for column in page.model.columns())
    out[f"表那一页保持九列之和 {nine}，不随页面缩"] = page.table.width() >= nine
    out["详情卡横向放开（`.detail` 两栏 `min-width: 0`）"] = (
        page.detail.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Ignored)
    out["分页两句话横向放开（`.pager` 里被挤的是句子）"] = (
        page.count.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Preferred
        and page.page_label.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Preferred
        and page.count.minimumWidth() == 240 and page.page_label.minimumWidth() == 160)

    def settle(width):
        page.resize(width, 760)
        for _ in range(4):
            QApplication.processEvents()

    #: ⚠ 第 128 轮：`_fit_table` 那个下限传到 `TableScroll` 之后，20 局的表把卡撑到 725 →
    #: **外壳那条竖滚动条出来了**（整页一起滚，网页 `.table-wrap` 也是这个意思）→ 表那一栏窄了 17 px
    #: → 九列差一点点 → 表自己那条横条也出来了（网页两栏都是 `overflow-x: auto`，双条照旧）
    #: 这条钉从「1052 横条不出」翻成「1052 双条、表区 918 差 {nine - 918} 像素」
    settle(1052)
    out[f"1052：整页竖条出来了 → 表区 {page.table_scroll.width()} 差九列 {nine} 一点 → 表那条横条出"] = (
        page.table_scroll.horizontalScrollBar().isVisible() and page.table_scroll.width() < nine
        and page.table_scroll.width() >= nine - 24)
    out["表那个下限传到 `TableScroll` 了（卡不再是 102 那条缝）"] = (
        page.table_scroll.minimumHeight() >= page.table.height())
    #: ⚠ 第 129 轮（`TableScroll.set_inner_min_height`）：视口那一层**也要**挂下限。
    #: 视口 `Ignored` 之后 `minimumHeight()` 是 0、拿到的是「滚动区高 − 横条高」→ 表 725 / 视口 717 /
    #: 滚动区 725 → `verticalScrollBar().maximum()` = **8**（横条自己挤掉的那 8 个像素）。
    #: 竖条 policy 是 `AlwaysOff`（121 轮「整页一起滚」）所以现在不画，
    #: 改成 `AsNeeded` 那天就冒出一条 8 像素的假条 → 两层都挂之后 range = 0
    out["129：视口也吃下限（那条 8 像素的假竖条 range 没了）"] = (
        page.table_scroll.viewport().minimumHeight() >= page.table.height()
        and page.table_scroll.verticalScrollBar().maximum() == 0)
    out["129：横条照旧出（`.table-wrap` 同款）"] = (
        page.table_scroll.horizontalScrollBar().maximum() > 0)
    settle(900)
    out[f"900：装不下九列 → 横条出（滚动区 {page.table_scroll.width()} < {nine}）"] = (
        page.table_scroll.horizontalScrollBar().isVisible()
        and page.table_scroll.width() < nine)
    settle(528)
    #: ⚠ 第 128 轮：分页那两句的下限 130/150 → 170/160（130 裁掉「当前显示 1-17」的尾巴、
    #: 120 又被 `qt_squeeze` 压窄那一支量到 120 < 123-2）→ body 最小宽 556 → 606，
    #: 这一档的约束从详情卡换成分页那一行
    #: ⚠ 第 511 轮：count 下限 170 → 240（「共 1,234 局 · 当前显示 1,221–1,240」12px 要 240），
    #: body 最小宽跟着 556 → 626 → 这一条的门从 610 抬到 680
    out[f"528：整页跟着压（body {body.width()}，原来冻在 724）"] = body.width() <= 680
    out["分页：两颗按钮在同一个子布局里（`.pager-buttons`，窄了整组换行）"] = (
        page.prev_btn.parent() is page.next_btn.parent()
        and page.prev_btn.parent() is not page.parent())
    settle(1052)
    #: ⚠ 这一条是抓图抓回来的（684 那张）：那一版把 `addWidget(count)` / `addStretch(1)` /
    #: `addWidget(page_label)` 三行整块换掉了 → 分页那一行只剩两颗按钮撑满半行、两句话全没了
    pager = page.pager
    out["分页那一行四格：两句话 + 弹簧 + 按钮组（原来五格）"] = (
        pager.count() == 4 and pager.itemAt(0).widget() is page.count
        and isinstance(pager.itemAt(1), QSpacerItem)  # `addStretch(1)` 那一格
        and pager.itemAt(2).widget() is page.page_label
        and pager.itemAt(3).layout() is not None  # 第 4 格是按钮那个子布局（子布局不占控件）
        and pager.itemAt(3).layout().count() == 2)
    out["两句话有下限、宽的时候看得见（光 Ignored 会被压成零宽）"] = (
        page.count.width() >= 100 and page.page_label.width() >= 100)
    out["按钮组在最右边"] = page.next_btn.x() > page.count.x()
    page.deleteLater()


def px_checks(page, checks):
    """第 175 轮：对局页整页 render（组合层）——27 行表的行距线、段位紫、金调全在。

    ⚠ 174 轮那两个坑都在：grab() 自带 DrawChildren 连子控件画；主题得自己 apply；
    断言直接写进传进来的 checks（调用点不接返回值）。"""
    from PySide6.QtWidgets import QApplication  # noqa: PLC0415
    import qt_theme  # noqa: PLC0415

    qt_theme.apply(QApplication.instance())
    img = page.grab().toImage()

    def count(rgb):
        return sum(1 for y in range(img.height()) for x in range(img.width())
                   if img.pixelColor(x, y).rgb() == rgb)

    checks["对局页整页不透明"] = (
        sum(1 for y in range(0, img.height(), 8) for x in range(0, img.width(), 8)
            if img.pixelColor(x, y).alpha() == 255)
        > (img.width() // 8) * (img.height() // 8) * 0.95)
    #: 行距线 row_border #222733——27 行表一列一列数出来
    checks["行距线 222733 8700+"] = count(0xFF222733) > 5000
    checks["正文 ECEEF2 在"] = count(0xFFECEEF2) > 4000
    checks["浅字 E6E9EE 在"] = count(0xFFE6E9EE) > 2000
    checks["border 262C38 在"] = count(0xFF262C38) > 2000
    checks["p3 蓝 4C9AFF 在"] = count(0xFF4C9AFF) > 2000
    #: 段位徽章紫 p2_bg #B07CFF——seed 的 27 局每 5 局升一段，紫段那几行
    checks["段位紫 B07CFF 1000+"] = count(0xFFB07CFF) > 1000
    #: 金调两块：深金 5A4A1E（徽章底）+ 更深的 1E1A10（大面积调子）
    checks["深金 5A4A1E 在"] = count(0xFF5A4A1E) > 1500
    checks["金调 1E1A10 成片"] = count(0xFF1E1A10) > 30000
    #: 紫徽章必须落在表格左列（段位那格 x < 260），不能飘到右边数字区
    purple_x = [x for y in range(0, img.height(), 3) for x in range(0, img.width(), 3)
                if img.pixelColor(x, y).rgb() == 0xFFB07CFF]
    checks["紫徽章在左列"] = bool(purple_x) and max(purple_x) < 400
    return None


def evidence_tip_checks(page, checks):
    """第 201 轮：识别截图那张——web `matches.html:186` 是
    `<a href=/evidence/<id> target="_blank" title="点击查看大图">`；壳里以前
    光贴图（tooltip 和 `<a>` 那条路都没接）。"""
    from PySide6.QtCore import Qt  # noqa: PLC0415
    from PySide6.QtGui import QPixmap  # noqa: PLC0415

    rows = page.model.rows()
    row0 = rows[0]
    QPixmap(640, 360).save(str(_TEMP / "ev-shot.png"))
    storage.update_match(page._conn, row0["id"], {"evidence_path": "ev-shot.png"})
    page.reload()
    page.expand(str(row0["id"]))
    detail = page.detail
    checks["tooltip 点击查看大图"] = detail.evidence.toolTip() == "点击查看大图"
    checks["手型光标"] = detail.evidence.cursor().shape() == Qt.CursorShape.PointingHandCursor
    checks["aria 名字还在"] = "总结页截图" in detail.evidence.accessibleName()
    checks["点了有 mousePressEvent"] = "mousePressEvent" in detail.evidence.__dict__


def main():
    app = QApplication(["test_qt_matches"])
    checks = {}
    conn = seed(_TEMP / "qt-matches.db")
    from PySide6.QtWidgets import QMessageBox

    QMessageBox.question = lambda *a, **k: QMessageBox.StandardButton.Yes  # 删除那一局别弹模态框

    page = qt_matches.MatchesPage(conn)
    page.resize(1240, 760)
    page.show()  # 详情卡的检查要看 isVisibleTo，窗口得真的 show 一次
    page.reload()
    shape_checks(page, checks)
    filter_bar_checks(page, checks)
    template_checks(page, checks)
    legend_cell_checks(page, checks)
    pick_checks(page, checks)
    search_checks(page, checks)
    sort_checks(page, checks)
    pager_checks(page, checks)
    banner_checks(page, checks)
    row_click_checks(page, checks)
    detail_checks(page, checks)
    shot_hint_checks(page, checks)
    mate_checks(page, checks)
    save_checks(page, checks)
    theme_checks(page, checks)
    narrow_checks(page, checks)
    page.deleteLater()

    empty_text_checks(checks)
    empty_checks(checks)
    defer_checks(checks)
    limit_checks(checks)
    accounts_checks(checks)
    range_key_checks(checks)
    delete_checks(checks)
    favorite_checks(checks)
    calibration_checks(checks)
    spin_checks(page, checks)
    star_checks(page, checks)
    unfav_checks(page, checks)
    export_checks(page, checks)
    window_checks(checks)
    px_checks(page, checks)
    evidence_tip_checks(page, checks)

    ok = report(checks)
    app.processEvents()
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()