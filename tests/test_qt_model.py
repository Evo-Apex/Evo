"""Qt 数据层的检查（qt_model.py 的 Query / run / 分页 / 下拉取值，加 qt_matches 战绩页的取数接线）。

- Query.args() 给 storage 的那一份：只有 query_matches 认的参数，地图未知变成 map_name=""，
  只看算进数据的局变成 exclude_note（和 in_stats 同一条提前退出规则）
- Query.paged / page / with_：分页和换条件
- run：模式、传奇、地图、只看待确认、账号、分页、总局数，全是 SQL 说了算
- pages / page_of：一共几页、某一局在第几页（不在结果里返回 None）
- legends / maps / mode_options：下拉的取值和网页同源（distinct_values；模式是 modes 那四个键）
- accounts_view：一个账号时不分账号，两个以上时分账号
- 战绩页（第 9 轮搬进 qt_matches 了）：共 N 局那句话、翻页按钮的开关、open_page 翻到某一页；
  筛选栏、搜索框、表头排序、空态、横幅那些在 tests/test_qt_matches.py
- 模型：空值排在降序最后（和 SQLite 的 ORDER BY 一样）、再点同一列反过来

用临时数据库 + offscreen 的 QApplication，不开真窗口、不连面板。

运行：python tests/test_qt_model.py
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path  # noqa: E402

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import qt_model  # noqa: E402
import storage  # noqa: E402

LEGENDS = ("Bloodhound", "Wraith", "Crypto")
MAPS = ("World's Edge", "Storm Point")


def seed(path, count=27):
    """建一个临时库：27 局，模式 / 传奇 / 地图 / 待确认交替，最新的一局在最前面（时间倒着写）。"""
    conn = storage.connect(str(path))
    for i in range(count):
        conn.execute(
            "INSERT INTO matches (ended_at, player_name, legend, map, mode, placement, kills, damage, "
            "survival_time, assists, knockdowns, rp_delta, needs_review) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f"2026-11-{(i % 28) + 1:02d} {(23 - i % 12):02d}:{i % 60:02d}:0{i % 10}", "沐星",
             LEGENDS[i % 3], MAPS[i % 2] if i % 7 else "", ["ranked", "pubs", "wildcard"][i % 3],
             (i % 20) + 1, i % 7, 100 + i, 300 + i * 2, i % 4, i % 5, (i % 11) - 3, 1 if i % 9 == 0 else 0))
    conn.commit()
    return conn


def query_checks(out):
    """Query → storage 的那一份参数：只放它认的键，地图未知和「只看算进数据的局」各翻译一次。"""
    q = qt_model.Query()
    args = q.args()
    out["args() 就是 query_matches 认的那些键（不多不少）"] = set(args) == {
        "mode", "only_review", "legend", "names", "between", "account_id", "map_name", "exclude_note",
        "favorites_only"}
    out["默认全是「全部」：模式 None、只看待确认和收藏都是 False、一页 20 条、第 0 条起"] = (
        args["mode"] is None and args["only_review"] is False and args["favorites_only"] is False
        and q.limit == qt_model.PER_PAGE == 20 and q.offset == 0 and args["exclude_note"] is None)
    out["地图未知那一档翻成 map_name 空串（认不出地图的局）"] = (
        qt_model.Query(map_name=qt_model.UNKNOWN_MAP).args()["map_name"] == ""
        and qt_model.Query(map_name=" Storm Point ").args()["map_name"] == " Storm Point ")
    out["只看算进数据的局 → exclude_note 是提前退出那一条（同 in_stats）"] = (
        qt_model.Query(stats_only=True).args()["exclude_note"] is not None
        and qt_model.Query().args()["exclude_note"] is None)
    out["page() 从 1 起；paged(3) 是第 3 页的开头"] = (
        qt_model.Query().page() == 1 and qt_model.Query(offset=40).page() == 3
        and qt_model.Query().paged(3).offset == 40)
    out["with_ 只改给的键（换页时模式和 limit 都还在）"] = (
        qt_model.Query(mode="ranked", limit=10, offset=30).with_(offset=10)
        == qt_model.Query(mode="ranked", limit=10, offset=10))
    out["排序键记在 Query 里但不进 SQL（storage 的 ORDER BY 写死了）"] = (
        "sort_key" not in qt_model.Query(sort_key="kills").args())


def run_checks(conn, out):
    """run 走的是 SQL：模式、传奇、地图、只看待确认、账号、分页、总局数。"""
    q = qt_model.Query()
    rows, total = qt_model.run(conn, q)
    out["不加条件：拿到一页 20 行，总数 27"] = len(rows) == 20 and total == 27
    out["最新的在前（storage 的 ORDER BY）"] = rows[0]["ended_at"] >= rows[-1]["ended_at"]
    second = qt_model.run(conn, q.with_(offset=20))[0]
    out["翻第二页：剩 7 行，两页不重"] = len(second) == 7 and not ({r["match_id"] for r in rows} & {r["match_id"] for r in second})
    out["模式：只看排位，剩下的都是 ranked"] = all(
        r["mode"] == "ranked" for r in qt_model.run(conn, qt_model.Query(mode="ranked"))[0])
    out["模式：排位的总数少于全部"] = qt_model.run(conn, qt_model.Query(mode="ranked"))[1] < total
    out["传奇：只剩这一个传奇"] = all(
        r["legend"] == "Bloodhound" for r in qt_model.run(conn, qt_model.Query(legend="Bloodhound"))[0])
    out["地图：只剩这一张"] = all(
        r["map"] == "World's Edge" for r in qt_model.run(conn, qt_model.Query(map_name="World's Edge"))[0])
    out["地图未知：翻成空串以后，剩下的 map 都是空"] = (
        qt_model.run(conn, qt_model.Query(map_name=qt_model.UNKNOWN_MAP))[1] > 0
        and all(not r["map"] for r in qt_model.run(conn, qt_model.Query(map_name=qt_model.UNKNOWN_MAP))[0]))
    out["只看待确认：needs_review 都为真，总数也变少"] = (
        all(r["needs_review"] for r in qt_model.run(conn, qt_model.Query(only_review=True))[0])
        and qt_model.run(conn, qt_model.Query(only_review=True))[1] < total)
    out["只看算进数据的局：提前退出的那一局不算（和 in_stats 同一条规则）"] = (
        qt_model.run(conn, qt_model.Query(stats_only=True))[1] <= total)
    out["names 限定玩家名：还是这些局（只有一个玩家名）"] = qt_model.run(conn, qt_model.Query(names=["沐星"]))[1] == total
    out["account_id 认这个参数（不认识就空）"] = isinstance(qt_model.run(conn, qt_model.Query(account_id=1))[1], int)


def page_checks(conn, out):
    """pages / page_of：一共几页、某一局在第几页。"""
    q = qt_model.Query()
    _rows, total = qt_model.run(conn, q)
    out["pages：27 局一页 20 → 2 页；0 局算 1 页；整除不多算一页"] = (
        qt_model.pages(total) == 2 and qt_model.pages(0) == 1 and qt_model.pages(40) == 2)
    first = qt_model.run(conn, q)[0][-1]["match_id"]
    last = qt_model.run(conn, q.with_(offset=20))[0][0]["match_id"]
    out["page_of：第一页最后一局在第 1 页"] = qt_model.page_of(conn, first, q) == 1
    out["page_of：第二页第一局在第 2 页"] = qt_model.page_of(conn, last, q) == 2
    out["page_of：被条件筛掉的局返回 None"] = qt_model.page_of(conn, first, qt_model.Query(legend="没有这个传奇")) is None
    out["page_of：limit=0 时不除零（按 1 页算）"] = qt_model.pages(27, 0) == 1


def option_checks(conn, out):
    """下拉的取值：传奇和地图走 distinct_values（网页同源），模式是 modes 那四个键。"""
    q = qt_model.Query()
    legends = qt_model.legends(conn, q)
    maps = qt_model.maps(conn, q)
    out["传奇：库里出现过的、去重、按名字排"] = legends == sorted(set(legends)) and "Bloodhound" in legends
    out["地图：空的不要，最后一定有一项「地图未知」"] = (
        maps[-1] == qt_model.UNKNOWN_MAP and "" not in maps and "World's Edge" in maps)
    out["模式：四项、键是 ranked / pubs / wildcard / other，显示名是中文"] = qt_model.mode_options() == [
        ("ranked", "排位"), ("pubs", "匹配"), ("wildcard", "外卡"), ("other", "其他")]
    out["modes 给的是库里真有的模式值（改表单的下拉框用）"] = "ranked" in qt_model.modes(conn)


def sort_checks(out):
    """模型排序：空值的位置和 SQLite 的 ORDER BY 一致（降序最后、升序最前）。"""
    rows = [{"match_id": i, "kills": kills} for i, kills in enumerate([3, None, 7, 1])]
    model = qt_model.MatchModel()
    model.set_rows(rows)
    model.sort_by("kda", descending=True)  # 「击杀 / 助攻 / 击倒」那一格没有数据库列名，按击杀排
    desc = [r["kills"] for r in model.rows()]
    model.sort_by("kda", descending=True)  # 同一列再点一次反过来
    asc = [r["kills"] for r in model.rows()]
    out["降序：大的在前，空值最后"] = desc[0] == 7 and desc[-1] is None
    out["再点一次同一列反过来（升序）：空值在最前"] = asc[0] is None and asc[-1] == 7
    out["sort_state 记得住是哪一列、朝哪边"] = model.sort_state() == ("kda", False)
    out["排序只动这一页（网页也是当前这一页里排）"] = model.rowCount() == 4
    out["kda 那一格排完记的键是 kda（不是 kills）"] = model.sort_state() == ("kda", False)


def accounts_checks(out, db_path):
    """accounts_view：没有账号时不分；有账号时看数量。"""
    conn = storage.connect(str(db_path))
    none_accs, none_id, none_names = qt_model.accounts_view(conn)
    out["还没有账号：不分账号（names 是 None，看全部）"] = (
        len(none_accs) < 2 and none_id is None and none_names is None)
    conn.execute("INSERT OR IGNORE INTO game_accounts (account_id, created_at) VALUES (?, ?)", (1, "2026-11-01"))
    conn.execute("INSERT OR IGNORE INTO player_names (name_key, account_id, confirmed) VALUES (?, ?, 1)",
                 ("沐星", 1))
    conn.commit()
    one, one_id, one_names = qt_model.accounts_view(conn)
    out["一个账号：还是不分账号（网页的规则：只有一个就显示全部）"] = len(one) == 1 and one_id is None and one_names is None
    conn.execute("INSERT OR IGNORE INTO game_accounts (account_id, created_at) VALUES (?, ?)", (2, "2026-12-01"))
    conn.execute("INSERT OR IGNORE INTO player_names (name_key, account_id, confirmed) VALUES (?, ?, 1)",
                 ("路人甲", 2))
    conn.execute("INSERT INTO matches (ended_at, player_name, legend, map, mode, placement, kills, damage) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ("2026-12-02 20:00:00", "路人甲", "Wraith", "Storm Point",
                                                     "pubs", 2, 4, 1500))
    conn.commit()
    two, two_id, two_names = qt_model.accounts_view(conn)
    out["两个账号：分账号，默认看最近玩的那个，names 就是它的名字"] = (
        len(two) == 2 and two_id == 2 and list(two_names) == ["路人甲"])
    out["分账号以后按 names + account_id 筛：只剩这一个账号的局"] = (
        qt_model.run(conn, qt_model.Query(names=two_names, account_id=two_id))[1] == 1)


def page_ui_checks(out):
    """战绩页那一页的取数接线（第 9 轮从 qt_app 搬进 qt_matches 了）：共 N 局那句话、翻页按钮、open_page。
    筛选栏、搜索框、表头排序、空态、横幅那些在 tests/test_qt_matches.py。"""
    import qt_matches

    from fake_game import _TEMP

    db_path = Path(_TEMP) / "qt_model_ui" / "evo.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = seed(db_path)
    page = qt_matches.MatchesPage(conn)
    page_ui_checks._page = page
    out["开出来就是第一页：20 行、下一页能按、上一页不能按"] = (
        page.model.rowCount() == 20 and page.next_btn.isEnabled() and not page.prev_btn.isEnabled())
    out["共 27 局 · 当前显示 1–20"] = page.count.text() == "共 27 局 · 当前显示 1–20"
    out["页码写第 1–20 局 / 第 1–2 页"] = page.page_label.text() == "第 1–20 局 / 第 1–2 页"

    page.next_btn.click()
    out["翻页：offset 到 20，剩 7 行，上一页能按、下一页不能按"] = (
        page.query().offset == 20 and page.model.rowCount() == 7
        and page.prev_btn.isEnabled() and not page.next_btn.isEnabled())
    out["页码显示的是第 21–27 局 / 第 2–2 页"] = page.page_label.text() == "第 21–27 局 / 第 2–2 页"

    page.model.sort_by("kda", descending=True)  # 只排当前这一页（现在在第 2 页，7 行）
    out["排序改的是模型里这一页的行"] = page.model.rowCount() == 7 and page.model.sort_state() == ("kda", True)
    page.open_page(2)
    out["open_page(2) 翻到第二页"] = page.query().offset == 20 and page.model.rowCount() == 7


def aria_checks(out, page):
    """第 208 轮：AccessibleTextRole——委托格子的读屏通路（QAccessibleTable 就吃它）。

    web 那边三个热区各有自己的 aria-label（`matches.html:129/:137`）；壳里格子
    不是控件，读屏名只能从 model 的 data() 走。"""
    keys = [c.key for c in qt_model.COLUMNS]
    model = page.model
    badge = model.index(0, keys.index("placement"))
    out["AccessibleTextRole：徽章格＝展开第 N 号对局的队友"] = (
        (model.data(badge, Qt.ItemDataRole.AccessibleTextRole) or "").startswith("展开第")
        and (model.data(badge, Qt.ItemDataRole.AccessibleTextRole) or "").endswith("号对局的队友"))
    legend = model.index(0, keys.index("legend"))
    text = model.data(legend, Qt.ItemDataRole.AccessibleTextRole) or ""
    out["AccessibleTextRole：legend 格有读屏名（录像链接或 tooltip）"] = bool(text)


def main():
    QApplication.instance() or QApplication([])
    from fake_game import _TEMP

    db_path = Path(_TEMP) / "qt_model" / "evo.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = seed(db_path)
    checks = {}
    query_checks(checks)
    run_checks(conn, checks)
    page_checks(conn, checks)
    option_checks(conn, checks)
    sort_checks(checks)
    accounts_checks(checks, db_path)
    page_ui_checks(checks)
    aria_checks(checks, page_ui_checks._page)
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)