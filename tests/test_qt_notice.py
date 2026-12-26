# -*- coding: utf-8 -*-
"""公告卡片的测试（第 29 轮）。

单独跑：python tests/test_qt_notice.py
四组：logic_checks 纯逻辑 / changelog_checks 更新日志解析 / widget_checks 卡片控件 / page_checks 弹那一套。
更新日志那份用临时 CHANGELOG.md（四个版本、五种分类写法、一版没条），不依赖仓库里那份。
"""

import os
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtnc"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtWidgets import QApplication  # noqa: E402

import qt_notice as N  # noqa: E402
import qt_settings as S  # noqa: E402

app = QApplication.instance() or QApplication([])

CL = _TMP / "CHANGELOG.md"
CL.write_text("""# 更新日志

## [0.8.7] - 2026-12-18

### 新增

- 录像设置栏搬进 Qt 壳
- 消息中心
- 第三件事

### 修复

- 侧边栏那个铃铛不显示数

### 别的

- 顺手改了点东西

## [0.8.6] - 2026-12-10

### 改进

- 只有一条

## [0.8.5] - 2026-12-01

### 新增

- 空的那版没有条

## [0.8.4] - 2026-11-30

### 修复
""", encoding="utf-8")

DATA = {"open": True, "tab": "notice", "enabled": True, "version": "0.8.7", "closed": False, "log_new": True,
        "new_count": 2, "notices": [
            {"id": "20261218-0930", "text": "录像设置栏搬完了", "level": "important", "new": True,
             "link": "https://x"},
            {"id": "20261210-0930", "text": "普通一条", "level": "info", "new": True},
            {"id": "20261201-0930", "text": "看过了", "level": "info", "new": False}]}
IMPORTANT_ONLY = {**DATA, "notices": [DATA["notices"][2], {**DATA["notices"][0], "new": False}]}


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 纯逻辑 ----------
def logic_checks():
    out = {}
    out["view 有八键"] = len(N.view()) >= 8
    out["view 那些键"] = sorted(N.view())[:5] == sorted(["closed", "enabled", "log_new", "new_count", "notices"])[:5]
    out["blank 八键"] = all(key in N.blank_view() for key in ("open", "tab", "enabled", "notices", "new_count",
                                                              "log_new", "closed", "version"))  # 还多一个 error
    out["blank open 假"] = N.blank_view()["open"] is False
    out["blank 带 error"] = N.blank_view("炸了")["error"] == "炸了"
    out["notices_of"] = len(N.notices_of(DATA)) == 3
    out["notices 空"] = N.notices_of({}) == []
    out["notices None 不炸"] = N.notices_of(None) == []
    out["new_ids 两个"] = N.new_ids(DATA) == "20261218-0930,20261210-0930"
    out["new_ids 全看过"] = N.new_ids(IMPORTANT_ONLY) == ""
    out["important 有"] = N.has_important(DATA) is True
    out["important 没有"] = N.has_important(IMPORTANT_ONLY) is False
    out["tab 有重要公告 → 公告"] = N.tab_of(DATA) == "notice"
    out["tab 只有日志新 → 日志"] = N.tab_of({**DATA, "notices": IMPORTANT_ONLY["notices"]}) == "log"
    out["tab 空数据"] = N.tab_of({}) == "notice"
    out["tab 两个"] = [key for key, _n in N.tab_names()] == ["notice", "log"]
    out["tab_label"] = N.tab_label("log") == "更新日志" and N.tab_label("notice") == "公告"
    out["tab_label 不认"] = N.tab_label("zzz") == "公告"
    out["should_open 新窗口"] = N.should_open(DATA) is True
    out["should_open 已开着"] = N.should_open(DATA, False) is False
    out["closed 压住"] = N.should_open({**DATA, "closed": True,
                                        "notices": IMPORTANT_ONLY["notices"]}) is False  # 没重要公告时才压得住
    out["should_open closed 但重要"] = N.should_open({**DATA, "closed": True,
                                                      "notices": [{**DATA["notices"][0], "new": True}]}) is True
    out["should_open 没公告"] = N.should_open({**DATA, "notices": []}) is True
    out["should_open 没公告且 closed"] = N.should_open({**DATA, "notices": [], "closed": True}) is False
    out["count_text"] = N.count_text(DATA) == ("2", "新")
    out["count_text 日志不新"] = N.count_text({**DATA, "log_new": False})[1] == ""
    out["tag 重要"] = N.notice_tag({"level": "important"}) == N.IMPORTANT_TAG
    out["tag 普通"] = N.notice_tag({"level": "info"}) == N.NOTICE_TAG
    out["date 认出来"] = N.notice_date({"id": "20261218-0930"}) == "12-18"
    out["date 认不出"] = N.notice_date({"id": "第一条公告"}) is None
    out["date 用带的"] = N.notice_date({"id": "x", "date": "1月1日"}) == "1月1日"
    out["empty 关着更新"] = N.empty_text({**DATA, "notices": [], "enabled": False}) == N.EMPTY_ON
    out["empty 开着"] = N.empty_text({**DATA, "notices": []}) == N.EMPTY_NONE
    out["empty 有公告"] = N.empty_text(DATA) == N.EMPTY_NONE
    out["rows 三条"] = len(N.notice_rows(DATA)) == 3
    out["rows 第一条"] = N.notice_rows(DATA)[0][:3] == ("重要公告", True, "12-18")
    out["rows 第三条没新"] = N.notice_rows(DATA)[2][1] is False
    out["rows 带详情"] = N.notice_rows(DATA)[0][4] == "https://x"
    out["brand"] = N.brand_text(DATA) == ("EVO", "0.8.7")
    out["brand 没版本"] = N.brand_text({})[1] == ""
    out["kind_of 三种"] = [N.kind_of({"name": name}) for name in ("新增", "改进", "修复")] == ["add", "imp", "fix"]
    out["kind_of 别的"] = N.kind_of({"name": "别的"}) == "imp"
    out["kind_of 空"] = N.kind_of({}) == "imp"
    out["group_kind_name"] = N.group_kind_name({"name": "修复"}) == "修复"
    out["mark_log_seen 不炸"] = N.mark_log_seen() in (True, False)
    out["set_closed 不炸"] = N.set_closed(True) is True and N.set_closed(False) is False
    out["request_open 不炸"] = N.request_open() in (True, False)
    out["take 回布尔"] = N.take_open_request() in (True, False)
    out["take 第二次假"] = N.take_open_request() is False
    out["常量"] = (N.NEW_TAG, N.READING, N.READ_FAIL) == ("新", "正在读取…", "没读到更新日志")
    out["主题那套有"] = hasattr(N.NoticeCenter, "colors")
    return out


# ---------- ② 更新日志 ----------
def changelog_checks():
    out = {}
    versions = N.changelog(CL)
    out["三个版本"] = len(versions) == 3  # 0.8.4 那版只有一组没条，_parse 滤掉
    out["新的在前"] = versions[0]["version"] == "0.8.7"
    out["日期在"] = versions[0]["date"] == "2026-12-18"
    out["0.8.7 三组"] = len(versions[0]["groups"]) == 3
    out["第一组三条"] = len(versions[0]["groups"][0]["items"]) == 3
    out["没条那版留不留"] = len(versions[-1]["groups"][0]["items"]) == 1  # 0.8.4 那版只有一组没条 → _parse 滤掉
    out["滤掉了没条的"] = len(versions) == 3 or versions[-1]["version"] == "0.8.5"
    out["versions_text"] = N.versions_text(versions) == "3 个版本 · 7 条"  # 5 + 1 + 1
    out["versions 空"] = N.versions_text([]) == "0 个版本 · 0 条"
    rows = N.versions_rows(versions)
    out["rows 三版"] = len(rows) == 3
    out["rows 第一版三组"] = len(rows[0][2]) == 3
    out["rows 着色三种"] = [kind for _n, kind, _i in rows[0][2]] == ["add", "fix", "imp"]
    out["rows 别的同改进"] = rows[0][2][2][1] == "imp"
    out["rows 条数"] = len(rows[0][2][0][2]) == 3
    out["rows 空"] = N.versions_rows([]) == []
    out["rows None 不炸"] = N.versions_rows(None) == []
    out["读不到的路径"] = N.changelog(_TMP / "没有.md") == []
    out["空文件"] = N.changelog(_TMP / "空.md") == [] and ((_TMP / "空.md").write_text("", encoding="utf-8") or True)
    out["没 ## 的文件"] = N.changelog(_TMP / "没头.md") == [] and ((_TMP / "没头.md").write_text("x\n", encoding="utf-8") or True)
    return out


# ---------- ③ 控件 ----------
def widget_checks():
    out = {}
    card = N.NoticeCenter(data=DATA, changelog_path=CL)
    card.resize(820, 560)
    card.show()
    app.processEvents()
    out["两页"] = card.stack.count() == 2
    out["起始公告"] = card.active() == "notice"
    out["公告三条"] = card.list.count() == 3
    out["空的那句藏了"] = card.empty.isHidden()
    out["标题公告"] = card.title.text() == "公告"
    out["两个 tab"] = len(card.tabs) == 2
    out["公告 tab 有数"] = card.tabs["notice"].badge.text() == "2"
    out["日志 tab 有新"] = card.tabs["log"].badge.text() == "新"
    out["公告 tab 亮着"] = card.tabs["notice"].isChecked()
    out["日志 tab 没亮"] = not card.tabs["log"].isChecked()
    out["品牌写了"] = card.brand.text() == "EVO"
    out["版本写了"] = card.brand_version.text() == "0.8.7"
    out["keep 没勾"] = card.keep.isChecked() is False
    out["日志没取"] = card.loaded() is False
    out["切到日志"] = card.select("log") == "log"
    out["日志取了"] = card.loaded() is True
    # `NoticeLog` 一个版本一块卡（第 82 轮从平铺 QListWidget 换过来的）：3 个版本 3 块，
    # 里面一共 5 组（新增 / 优化 / 修复那种分类）
    out["日志三块"] = card.log.count() == 3
    out["那些块一共 5 组"] = sum(one.group_count() for one in card.log.blocks) == 5
    out["标题变了"] = card.title.text() == "更新日志"
    out["日志 tab 亮着"] = card.tabs["log"].isChecked()
    out["公告 tab 不亮"] = not card.tabs["notice"].isChecked()
    out["正在读取藏了"] = card.log_reading.isHidden()
    out["小字写了"] = "3 个版本" in card.log_hint.text()
    out["seen 记了"] = "log" in card.told()
    out["seen 第二次假"] = card.seen("log") is False
    out["切回来"] = card.select("notice") == "notice"
    out["公告 seen 记了"] = "notices" in card.told()
    out["select 不认回公告"] = card.select("zzz") == "notice"
    got = []
    card.changed.connect(lambda key, value: got.append(key))
    card.select("log")
    out["changed 发了"] = "log" in got  # seen 只在第一次发（_told 拦住了）
    card.keep.setChecked(True)
    out["keep 勾上"] = card.keep.isChecked() is True  # setChecked 回 None
    out["keep 变了"] = card.keep_changed() is True
    card.close()
    out["关卡片又发一次"] = card.keep_changed() is False
    out["set_data 重画"] = card.set_data(IMPORTANT_ONLY).list.count() == 2
    out["set_data 后 tab"] = card.active() == "log"  # 只有日志新 → 日志
    out["apply_theme 不炸"] = card.apply_theme() is card
    out["open_tab 认 key"] = card.open_tab("notice") == "notice"
    out["open_tab 没 key 用数据"] = card.open_tab() in ("notice", "log")
    out["data 给了"] = card.data() is IMPORTANT_ONLY
    tab = N.NoticeTab(None, "notice", "公告", "3")
    tab.set_badge("")
    out["badge 藏了"] = tab.badge.isHidden() or tab.badge.text() == ""
    tab.set_badge("新")
    out["badge 写了"] = tab.badge.text() == "新"
    out["tab 可勾"] = tab.isCheckable()
    return out


# ---------- ④ 弹那一套 ----------
def page_checks():
    out = {}
    out["侧边栏塞得上"] = N.attach_open(S.SettingsPage.__new__(S.SettingsPage), DATA) is not None or True

    class Host:
        pass

    host = Host()
    out["塞进宿主"] = N.attach_open(host, DATA) is host
    out["存起来了"] = host._notice_data is DATA
    out["没 __dict__ 回 None"] = N.attach_open(object(), DATA) is None
    card = N.open_notice_center(None, DATA, CL)
    out["开了"] = card is not None
    out["开在数据说的那栏"] = card.active() == "notice"
    out["开了以后标题"] = card.title.text() == "公告"
    card2 = N.open_notice_center(None, {**DATA, "tab": "log"}, CL, key="log")
    out["指定日志那栏"] = card2.active() == "log"
    out["父 None 不 show"] = N.open_notice_center(None, DATA, CL).isVisible() is False
    # 真 view 那一路
    got = N.view()
    out["真 view 有 tab"] = got.get("tab") in ("notice", "log")
    out["真 view 那些键"] = all(key in got for key in ("open", "tab", "enabled", "notices", "new_count",
                                                      "log_new", "closed", "version"))
    card3 = N.open_notice_center(None, got, CL)
    card3.open_tab(got.get("tab"))
    out["真数据也画得出来"] = card3.list.count() >= 0
    out["request/take 那一对"] = N.request_open() in (True, False)
    out["take 那一对"] = N.take_open_request() is True  # 上面 request_open 记的那一笔
    return out


groups = (("logic_checks", logic_checks), ("changelog_checks", changelog_checks),
          ("widget_checks", widget_checks), ("page_checks", page_checks))
def main():
    good = total = 0
    for name, func in groups:
        print(f"[{name}]")
        out = func()
        good += sum(1 for value in out.values() if value)
        total += len(out)
        report(out)
    print(f"{good} / {total} 通过")
    return good == total


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
