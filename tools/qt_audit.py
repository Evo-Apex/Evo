# -*- coding: utf-8 -*-
"""Qt 壳的界面自动审计：自己造数据、自己切页、自己抓图、自己找毛病（2026-12-21 第 64 轮）。

维护者说：「继续进行检查是否还有问题，你可以自己添加相关数据，进行测试，完善。
而不是我进行手动测试。」—— 这个脚本就是把手动那一遍自动化。

    python tools/qt_audit.py                     # 九页全扫，截图 + 报告
    python tools/qt_audit.py --page feedback     # 只扫一页（名字见 nav.NAV）
    python tools/qt_audit.py --click             # 每页把能点的按钮也点一遍
    python tools/qt_audit.py --theme light       # 换主题扫（dark / light / system）
    python tools/qt_audit.py --limit 5           # 一页几局（小一页更容易撞越界）
    python tools/qt_audit.py --keep              # 不删临时文件夹（想拿里面的库接着看）
    python tools/qt_audit.py --json              # 报告出 JSON（给 CI / 别的脚本吃）

## 为什么能不动鼠标

三件事凑起来就够了，一条 Win32 输入都不发：

- **切页**在进程内调 `win.show_page(key)`，跟点侧边栏走的是同一个方法
- **点按钮**用 `QAbstractButton.click()` —— Qt 内部直接调 `animateClick()`，
  不经过 `SendInput`，鼠标指针一动不动
- **抓图**用 `QWidget.grab()`，走 QPaintEngine 自己画一遍，不 BitBlt 屏幕

所以窗口甚至可以**不 show 到前台**：`grab()` 对没显示的控件也画得出来。
`QT_QPA_PLATFORM=offscreen` 是默认，`--live` 换成真平台（会闪一下窗口）。
offscreen 那一档**中文渲染成豆腐块**（QPA 没有 CJK 字体库，`qt_theme.register_fonts()`
救不回来，见 `docs/测试SOP.md`），所以豆腐块只在 `--live` 那一档查；
其余十项审的都是 rect 和 text，跟渲染无关，两档一样准。

## 十项审计

    ① 越界    子控件的 rect 超出父容器（被裁掉一截）
    ② 零宽    有文本但 width() == 0（看不见）
    ③ 重叠    同一父容器下两个可见 QLabel 相交超过三成
    ④ 豆腐块  文本里有 U+FFFD 或 □（只有 --live 查得准）
    ⑤ 省略号  text 只剩 "…" / "…" 开头几个字
    ⑥ 脏值    文本里漏出 None / nan / Infinity / 0.0 —— AGENTS.md 原则 4「读不出来留空」
    ⑦ 空态    这一页有多少条空态文案（只量不判，见下）
    ⑧ 标题    windowTitle() 空的（五个对话框一直是这样）
    ⑨ 控件数  一页多少个控件（超 800 就是虚拟化候选）
    ⑩ 可访问性  按钮既没 objectName 也没 accessibleName（读屏念不出来）
    ⑫ 假按钮    光标是手型但它是 QFrame / QLabel —— 只有鼠标能按

⑦ ⑩ ⑫ **只报 ⚠ 不算不过**：⑦ 是「有数据却摆着空态」和「这一页本来就这样」脚本分不开，
量出来打进表格那一列，占比高得离谱人才值得去看图；⑩ 是纯图标按钮没名字，`click_sweep`
的去重键会退到 `#id`，不影响点，只影响读屏；⑫ 那 21 处手型光标是合法写法，缺的是
键盘和读屏那三样，不是功能坏了。

## 验收数据

`--seed`（默认）造一份临时库，20 局 + 8 条反馈，每一行都带着「这行是来测什么的」：
第一名 / 垫底 / 0 杀 0 伤害 / 全 None / 超长传奇名 / 超长玩家名 / 超长反馈标题 /
跨天跨月跨年 / 收藏 / 待确认 / 各种模式和地图。数据写进临时文件夹，不碰 `data/evo.db`。

退出码：没有 ❌ 是 0，有 1。⑨⑩ 是提示不是错误，不算不过。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
import traceback
from datetime import datetime, timedelta
from pathlib import Path

import code_path  # noqa: F401  先把 code/ 加进搜索路径

REPO = Path(__file__).resolve().parent.parent

# ---------- 审计阈值 ----------
OVERLAP_RATIO = 0.30   # 相交面积 / 小的那个，超过就算重叠


class DIRTY_RE:
    """脏值匹配：`None` / `nan` / `Infinity` 前后不能挨着字母数字。

    `search(bad, text)` 这样调（不用 `re` 是为了不 import）：中文界面上 `nan` 单看太短，
    「Nanako」「Balance」这种真名字里都有，必须卡词边界。"""

    __slots__ = ("_re",)

    def __init__(self):
        import re as _re  # noqa: PLC0415
        self._re = _re

    def search(self, bad: str, text: str) -> bool:
        pat = r"(?<![A-Za-z0-9])" + bad.replace("-", r"\-") + r"(?![A-Za-z0-9])"
        return self._re.search(pat, text) is not None


DIRTY_RE = DIRTY_RE()
EDGE_TOL = 2           # 越界容差（像素，四舍五入和边框）
WIDGET_WARN = 800      # 一页超过这么多控件就提示「虚拟化候选」

#: 超了 800 但**认了不虚拟化**的页：`页 → 为什么`。电竞页 1717 个里 1526 个是 218 张主播卡
#: （每张 `StreamerCard` 6 个子控件 + 1 个 `DotLabel`），网页那边是 `esports.html` 一个光秃秃的
#: `<ul>` 网格、同样一次渲染 218 张 —— 壳里套一层 `QAbstractScrollArea` 回收复用就**破了网页那个形状**：
#: 网格换成视口里的可见窗口、`--click` 扫不到没滚到的那些、①③ 那两条（越界/重叠）量的是
#: 不在树上的控件。218 张卡是主播名单的真实规模，页面又是懒建的（不开电竞页一个都不存在）。
#: 新页超 800 照样报 —— 这张表只免已决的。
VIRTUAL_OK = {
    "esports.page": "218 张主播卡 = 网页那个 <ul> 网格，照搬不虚拟化（第 83 轮定）",
    "feedback.page": "369 条反馈全渲染 = 网页 `render()` 一遍画完，没有分页（第 84 轮量到 3758 个控件）",
    "settings": "八栏一次全建 = 网页九栏锚点滚动一次渲染（`settings.js:59` scrollIntoView），单栏可见 95–212（第 511 轮量）",
    "settings.page": "同上（全跑时 key 是 `settings.page`，`--page settings` 单跑时是 `settings`）",
    "stats": "三 tab 一次全建、表行 = 维度基数不随局数涨、曲线自绘（第 511 轮量：866 控件 0.54 秒 30.8MB）",
}

#: 按钮点了**本来就该换页**的（`按钮换了页` 那一条的白名单，键是 `(页, 按钮上的字)`）。
#: 没有这张表以前，总览页那颗「查看全部 →」每趟报一条 ⚠，和真正走错路的混在一起。
PAGE_SWITCH_OK = {
    ("overview", "查看全部 →"): "网页那个就是 `show_page('matches')`",
    ("overview", "全部战绩 →"): "同上",
    ("overview", "管理记录 →"): "去设置页",
}


# ============================================================ 造数据
def make_db(path: Path) -> dict:
    """一份验收库：20 局 + 2 个账号 + 6 批开箱 + 48 条队友 + 若干边界行。
    返回 {说明: 行数} 方便报告里写。

    段位列写**罗马数字**（`DIVISIONS`）、队友的 `slot` 是 `11`/`12`/`13`、前 14 局传奇是亡灵 ——
    这三样第 83 轮以前是我手在库里塞的，这里补齐以后 `tools/evo_fixture.py --seed`
    从头造出来的库和验收那份一样。

    **表让 `storage.connect()` 建**，不自己 `CREATE TABLE` —— 第一遍自己建了三张，
    `player_names` 写成 `(name, first_seen)`、`teammates` 写成 `(match_id, player_name, slot)`，
    真表是 `player_names(name_key, account_id, confirmed)` 和
    `teammates(match_id, slot, name, player_id, legend, kills, …)`（12 列）。
    于是 `MatchesPage.load_accounts()` → `storage.sync_names()` →
    `SELECT name_key … FROM player_names` 当场 `no such column: name_key`。
    `storage.connect()` 还会注册 `name_key()` 那个 SQL 函数、开箱表的自定义函数、
    跑一遍 `MIGRATIONS` 升到 `SCHEMA_VERSION`，自己建表一样都拿不到。
    """
    import storage  # noqa: PLC0415

    conn = storage.connect(path)

    cols = ("started_at, ended_at, player_name, mode, map, legend, placement, squad_kills, "
            "kills, assists, knockdowns, participation, damage, survival_time, revives, "
            "respawns, rp_delta, rp_source, rank_tier, rank_division, rank_progress, "
            "needs_review, review_note, evidence_path, app_version, edited, account_id, favorite")
    sql = f"INSERT INTO matches ({cols}) VALUES ({','.join(['?'] * 28)})"

    long_name = "EvoPlayerWithAVeryLongName"
    now = datetime(2026, 12, 21, 10, 0, 0)

    def row(ended, mode, mp, legend, place, kills, dmg, rp, note, *, name="EvoPlayer",
            tier="钻石", div="II", prog=62, review=0, fav=0, started=None, revives=None,
            knock=None, assists=None, squad=None):
        # ⚠ `div` 是**罗马数字**不是 1–4：`config/ranks.json` 的 `divisions` 是
        # `["IV","III","II","I"]`，`ranks.score()` 拿 `rank_division` 去里面找，
        # 找到不了回 None → 总览页那张段位铭牌（`panel_charts.rank_card`）整块空着，
        # 第 83 轮审计里 `qt_charts.RankBadge` 就是这么报「有盘无客」的。
        # 真库里那种 `DP27` 是维护者机器上的历史数据，`DIVISIONS` 里也没有。
        return (started or (ended - timedelta(minutes=22)).strftime("%Y-%m-%d %H:%M:%S"),
                ended, name, mode, mp, legend, place,
                squad if squad is not None else (3 if kills else 0),
                kills, assists if assists is not None else max(0, (kills or 0) - 1),
                knock if knock is not None else (kills or 0),
                82 if kills else None, dmg,
                int(1180 - (place or 10) * 48), revives, 0,
                rp, "ocr" if rp is not None else None,
                tier, div, prog, review,
                "名次那一行有点糊" if review else None, None,
                # `edited` 是 TEXT 列名串（改过哪几项），没改过是 None 不是 0
                "0.8.7", "damage" if review else None, 1, fav)

    rows = [
        # (说明, ended_at, mode, map, legend, placement, kills, damage, rp, extra)
        ("今天 + 第一名", now.strftime("%Y-%m-%d %H:%M:%S"), "ranked", "世界尽头", "恶灵", 1, 6, 2143, 421, {}),
        ("同一天 + 垫底 20 名 + 0 杀 0 伤害", now.strftime("%Y-%m-%d %H:%M:%S"), "ranked", "风暴点",
         "寻血猎犬", 20, 0, 0, -65, {}),
        ("跨天边界 23:59", "2026-12-20 23:59:00", "pubs", "奥林匹斯", "恶灵", 3, 2, 412, None, {}),
        ("跨月边界 12-01 00:01", "2026-12-01 00:01:00", "ranked", "诸王峡谷", "地平线", 2, 5, 1786, 380, {}),
        ("跨年 去年 12-31", "2025-12-31 23:00:00", "ranked", "世界尽头", "恶灵", 4, 3, 903, 210, {}),
        ("全 None（原则 4：读不出来留空）", "2026-12-19 15:00:00", "ranked", "风暴点", "恶灵",
         None, None, None, None, {}),
        ("超长传奇名", "2026-12-18 12:00:00", "ranked", "世界尽头", "EvoVeryLongLegendNameHere",
         2, 9, 3412, 505, {}),
        ("超长玩家名", "2026-12-18 10:00:00", "ranked", "风暴点", "恶灵", 5, 4, 1120, 180,
         {"name": long_name}),
        ("收藏 + 双排", "2026-12-17 20:00:00", "duos", "世界尽头", "罗芭", 2, 7, 2680, 462, {"fav": 1}),
        ("收藏 + 三排 + 改过", "2026-12-17 19:00:00", "trios", "残月", "动力小子", 1, 11, 3980, 528,
         {"fav": 1}),
        ("待确认（识别没底）", "2026-12-16 21:00:00", "ranked", "奥林匹斯", "恶灵", 8, 1, 260, 55,
         {"review": 1}),
        ("待确认 + 人工改过", "2026-12-16 20:00:00", "ranked", "世界尽头", "恶灵", 7, 2, 480, 70,
         {"review": 1}),
        ("RP 刚好 0", "2026-12-15 18:00:00", "ranked", "风暴点", "寻血猎犬", 12, 0, 120, 0, {}),
        ("大伤害 6000+", "2026-12-15 12:00:00", "ranked", "诸王峡谷", "地平线", 4, 14, 6120, 495, {}),
        ("生存 0 秒（落地就死）", "2026-12-14 22:00:00", "pubs", "世界尽头", "恶灵", 19, 0, 12, None, {}),
        ("上周同一天", "2026-12-14 10:00:00", "ranked", "风暴点", "恶灵", 6, 3, 780, 145, {}),
        ("上个月", "2026-11-20 14:00:00", "ranked", "世界尽头", "恶灵", 5, 4, 990, 165, {}),
        ("上上个月 + 大师", "2026-10-11 16:00:00", "ranked", "残月", "罗芭", 3, 8, 2905, 470,
         {"tier": "大师", "div": "I", "prog": 41}),
        ("白给一局（0 伤害 20 名）", "2026-10-10 13:00:00", "pubs", "风暴点", "恶灵", 20, 0, 0, None, {}),
        ("一个月前整点", "2026-11-21 10:00:00", "ranked", "世界尽头", "恶灵", 2, 5, 1650, 340, {}),
    ]

    made = {"rows": 0}
    for note, ended, mode, mp, legend, place, kills, dmg, rp, extra in rows:
        when = datetime.strptime(ended, "%Y-%m-%d %H:%M:%S")
        conn.execute(sql, row(when, mode, mp, legend, place, kills, dmg, rp, note, **extra))
        made["rows"] += 1
        if note.startswith(("收藏", "超长玩家名")):
            # 给两局配队友（真表 12 列，`name` 不是 `player_name`）。
            # **`slot` 是 `"left"` / `"right"` 两个词**（`teammates.py:83`「每人一个字典：
            # slot（left / right）」，真库 `SELECT DISTINCT slot` 也就这两个值、一局正好两个 ——
            # 三排小队 = 自己 + 2 个队友），我原来塞的是 `enumerate` 的下标 0 / 1 / 2
            # —— 按 slot 分列的地方全找不到人，第三个还把 tuple 越界炸出来过。
            # **`edited` 是 TEXT**（`storage.py:64`「改过哪几项，列名逗号分隔」），下面 `row()` 里
            # 原来塞 `0` / `1`：整数塞进 TEXT 列，`qt_matches.py:694` 那句
            # `(row["edited"] or "").split(",")` 靠 `0` 是 falsy 才碰巧没炸。
            slots = ("left", "right")
            for i, mate in enumerate(("队友一号很长很长很长很长的名字", "M8")):
                conn.execute("INSERT INTO teammates (match_id, slot, name, player_id, legend, kills) "
                             "VALUES (?, ?, ?, ?, ?, ?)",
                             (made["rows"], slots[i], mate, 1000 + i, "恶灵", i))

    for aid, name in ((1, "EvoPlayer"), (2, long_name), (1, "M8"), (1, "巴德")):
        conn.execute("INSERT OR IGNORE INTO player_names (name_key, account_id, confirmed) VALUES (?, ?, 1)",
                     (storage.name_key(name), aid))

    # ---- 第 83 轮补的三样（以前是我手在库里塞的，`evo_fixture.py --seed` 之前
    #      每次从头造都少，总览页/开箱页/电竞页就有几块审的是空态）----
    # 1. 账号两个：`game_accounts` 空着的话总览页那个账号选择器、战绩页的账号列全空
    conn.execute("INSERT OR REPLACE INTO game_accounts (account_id, confirmed, created_at) VALUES (1, 1, ?)",
                 (now.strftime("%Y-%m-%d %H:%M:%S"),))
    conn.execute("INSERT OR REPLACE INTO game_accounts (account_id, confirmed, created_at) VALUES (2, 1, ?)",
                 ((now - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S"),))
    # 2. 开箱 6 批：`pack_batches` 是「批次号 + 数量 + 类型 + 状态」，`1000` 那批 pending
    #    （开箱页「待确认」横幅要它），其余 confirmed，数量递增好认
    for i in range(6):
        conn.execute("INSERT OR REPLACE INTO pack_batches (batch_id, recorded_at, player_name, account_id, "
                     "quantity, pack_type, status, source, reason, qty_shot, reward_shot, edited, app_version, "
                     "heirloom) VALUES (?, ?, '恶灵', 1, ?, ?, ?, ?, NULL, '0', '0', 0, '0.8.7', 0)",
                     (1000 + i, (now - timedelta(days=i)).strftime("%Y-%m-%d 19:30:00"), 3 + i,
                      "epic" if i % 2 else "common", "pending" if i == 0 else "confirmed",
                      "manual" if i % 2 else "auto"))
    # ⚠ 第 85 轮：`pack_type_counts` 是**物化表**，由 `pack_storage._add_pack_count()` 在写入时维护 ——
    # 直接 INSERT `pack_batches` 不会填它，于是开箱页「累计开箱 0」「全部箱型 0」
    # （抓图上就是这样：那张表 0 行、`pack_batches` 6 行）。照 upsert 那句补上
    for _type, _spark in (("common", 0), ("epic", 1)):
        _total = conn.execute("SELECT COALESCE(SUM(quantity), 0) FROM pack_batches "
                              "WHERE pack_type = ? AND status = 'confirmed'", (_type,)).fetchone()[0]
        conn.execute("INSERT INTO pack_type_counts (pack_type, total, counts_for_spark) VALUES (?, ?, ?) "
                     "ON CONFLICT(pack_type) DO UPDATE SET total = excluded.total, "
                     "counts_for_spark = excluded.counts_for_spark", (_type, _total, _spark))
    # 3. 队友 48 条：slot 是 `11` / `12` / `13`（三排：自己 + 两个），
    #    14 局亡灵 + 那两局有队友的，每局两个名字。电竞页「谁在播」按名字对，
    #    开箱页和战绩页的队友列也都吃它
    mates = (("11", "老搭档", "恶灵"), ("12", "M8", "地平线"), ("13", "老铁", "命脉"))
    for match_id in list(range(1, 15)):
        for slot, mate, legend in mates:
            conn.execute("INSERT OR REPLACE INTO teammates (match_id, slot, name, legend) VALUES (?, ?, ?, ?)",
                         (match_id, slot, mate, legend))
    for slot, mate, legend in mates:
        conn.execute("INSERT OR REPLACE INTO teammates (match_id, slot, name, legend) VALUES (?, ?, ?, ?)",
                     (made["rows"], slot, mate, legend))
    # 4. 亡灵 14 局：电竞页和总览页的「常用传奇」按 legend 排；前 14 行改成亡灵
    conn.execute("UPDATE matches SET legend = '亡灵' WHERE match_id <= 14")
    made["账号"] = 2
    made["开箱"] = 6
    made["队友"] = conn.execute("select count(*) from teammates").fetchone()[0]
    conn.commit()
    conn.close()
    made["notes"] = [r[0] for r in rows]
    return made


def make_feedback(path: Path) -> dict:
    """`data/feedback_cache.json` —— `feedback.view(warm=True)` 读的就是它。8 条，带边界。"""
    def post(n, kind, title, body, status, votes, **extra):
        d = {"n": n, "kind": kind, "title": title, "body": body, "version": "0.8.7",
             "at": extra.pop("at", "2026-12-20T10:00:00"), "status": status, "dup": None,
             "votes": votes, "reply": None, "reply_by": None, "replied_at": None}
        d.update(extra)
        return d

    posts = [
        post(1, "bug", "录像页没声音", "打完那局没声音", "open", 5),
        post(2, "bug", "设置里那个 FOV 保存了下次打开就没了", "每次重启都回到 110", "open", 12,
             at="2026-12-21T09:30:00"),
        post(3, "idea", "想把战绩导成 CSV", "Excel 打开能看就行", "done", 8,
             reply="下一版加", reply_by="沐星", replied_at="2026-12-20T12:00:00"),
        post(4, "bug", "长标题那条",
             "很长很长的一条正文" * 24, "open", 0),   # 200+ 字正文，测折行和越界
        post(5, "bug", "标题超长" * 40, "短", "open", 3),   # 160 字标题，测 elide
        post(6, "other", "问一句", "OBS 那个要自己装吗", "open", 1),
        post(7, "bug", "重复的那条", "跟第 1 条一样", "open", 2, dup=1),
        post(8, "idea", "已回复的", "能不能加暗色", "doing", 6,
             reply="已经在做了", reply_by="沐星", replied_at="2026-12-19T08:00:00"),
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"at": time.time(), "posts": posts}, ensure_ascii=False), encoding="utf-8")
    return {"posts": len(posts)}


#: 录像事件的九种（`panel_recordings.EVENTS`）：倒地 / 被扶起 / 成盒 / 被复活 / 击倒 /
#: 助攻击倒 / 冠军 / 击杀 / 助攻。假录像的时间轴上全摆一遍， delegate 那条时间轴才审得到。
REC_EVENTS = ("knocked", "revived", "dead", "respawned", "knock", "assist_knock",
              "champion", "kill", "assist")


def set_data_dir(root) -> Path:
    """把 `paths` 那一套（`DATA_DIR` / `app_settings` / `messages` / 各份缓存）**指到 `--db` 旁边那个
    数据文件夹**，返回它。

    ⚠ ⚠ 第 88 轮踩的坑：`tests/run_all.py --one <组>` 在导入测试模块**之前**先
    `import fake_game`，而 `fake_game` 干两件事 —— `tempfile.tempdir` 指到自己新建的
    `evo-test-*/`、`os.environ["EVO_DATA_DIR"] = str(_TEMP)`（注释写着「必须在导入项目
    代码之前设置」）。于是每一个测试组的数据文件夹都是**自己那个空的临时目录**。

    三个工具（`qt_audit` / `qt_complete` / `qt_shots`）都是 `--db %TEMP%/evo-audit/evo.db`
    这种用法：库是验收库、满的，可 `paths.DATA_DIR` 已经是 `evo-test-*/` 了 —— 两边一岔开：

    | 谁读 | 读到哪 |
    |---|---|
    | `--db`（战绩） | 验收库，20 局 |
    | `app_settings`（`settings.json`） | 空的 → `telemetry_consent` 没了 |
    | `messages.PATH`（`data/messages.db`） | 空的 → 消息 0 条 |
    | `global_stats.cached()`（`data/*.json`） | 全没有 |

    `settings.json` 一空，`telemetry.consent()` 回 None → `global_stats.allowed()` 假 →
    `radar.card()` 回 `{"state": "locked"}` → 六维图整块走 locked 那一支 →
    `RadarPlot.set_axes()` 一次都不调 → `RadarLabel` 六个标签一个都没建。同一条链带塌
    `ScheduleGrid` / `ScheduleDialog` / `Podium` / `NoticeRow` / `MessageItem`，
    `qt_complete` 那本账报「没挂 5 个内联、1 个对话框」。

    单跑 `tests/test_qt_complete.py` 过、`run_all.py --one test_qt_complete` 挂、
    `run_all.py --quick` 挂 —— 差的就是 `fake_game` 那一句 `EVO_DATA_DIR`。

    ⚠ 第 96 轮补的：**指过去以后还要查一遍数据文件夹齐不齐**（`evo_fixture.report()` +
    `seed()`）。随手一个探针开过验收库，壳启动时写的那一份 `settings.json` 只有 1 项
    （`notice_center_log_seen`），`global_stats.json` / `map_rotation.json` 没了 ——
    同一条链再塌一次，`qt_complete` 又报 5 个内联 + 1 个对话框。

    做法：`paths` 一导入就定下 `DATA_DIR`（模块常量），别处又都是 `from paths import …`
    抄走的，所以只能在**项目代码还没被导入**的时候改环境变量；已经导入了就 `reload`
    （`qt_complete.audit()` / `qt_align.build_window()` 都在 `import qt_app` 之前调，
    这一刻 `paths` 通常还没进来；`fake_game` 自己只导 `cv2`）。
    """
    import importlib

    root = Path(root).resolve()
    same = os.environ.get("EVO_DATA_DIR") and Path(os.environ["EVO_DATA_DIR"]).resolve() == root
    if not same:
        os.environ["EVO_DATA_DIR"] = str(root)
        os.environ.pop("EVO_CAPTURES_DIR", None)  # 截图跟着数据文件夹走（`fake_game` 也这么干）
    # 先 `paths`（`DATA_DIR` / `DB_PATH` / `CONFIG_DIR` 都从它来），再那些 `from paths import …`
    # 抄走常量的。**清单不够**：第 88 轮量到 `map_rotation.CACHE_PATH` 还指着
    # `evo-test-*/data/`（它 `from paths import CONFIG_DIR, DB_PATH`，导入那一刻就定死了），
    # 总览页「当前地图」那张卡拿不到 `schedule`，`ScheduleDialog` + `ScheduleGrid` 照样报孤儿。
    # 所以最后再扫一遍：`code/` 底下**已经导入过**的模块全 reload（`set_data_dir` 是在
    # `import qt_app` 之前调的，这一刻只进来 `code_path` / `qt_audit` 自己，扫起来便宜）
    first = ("paths",)
    rest = ("app_settings", "messages", "global_stats", "telemetry",
            "scrims_data", "esports_data", "recorder", "panel_recordings", "map_rotation")
    todo = [sys.modules[name] for name in first if name in sys.modules]
    todo += [sys.modules[name] for name in rest if name in sys.modules]
    try:
        here = str(Path(__file__).resolve().parent)
        for name, mod in list(sys.modules.items()):
            file = getattr(mod, "__file__", None)
            if not file or name in ("paths",) or name in rest or name == "code_path":
                continue
            if str(Path(file).resolve()).startswith(here):
                todo.append(mod)
    except OSError:
        pass
    for mod in todo:
        try:
            importlib.reload(mod)
        except Exception:  # noqa: BLE001  改不动就算了，下面的 env 至少管住还没导入的
            pass
    # 指过去以后**再查一遍数据文件夹齐不齐**，缺的当场补（2026-12-22 第 96 轮）。
    # `qt_audit` 自己本来就有这一步（「当场补」那一块），可 `qt_complete` / `qt_shots` /
    # `qt_align` 只指不查 —— 于是：
    #
    # 1. 随手一个探针 `qt_app.build(["--db", …%TEMP%/evo-audit/evo.db])` + `show_page(…)`
    #    → 壳启动时写一次 `settings.json`，只写它当时知道的那一项
    # 2. 验收库的 `settings.json` 从 17 项变成 **1 项**（只剩 `notice_center_log_seen`），
    #    `data/global_stats.json`、`data/map_rotation.json` 没了、`data/messages.db` 4 条变 0 条
    # 3. 下一趟 `qt_complete` 就报「没挂 5 个内联（MessageItem / NoticeRow / Podium /
    #    RadarLabel / ScheduleGrid）、1 个对话框（ScheduleDialog）」——
    #    跟第 92 类那条链一模一样，只是这回是**探针冲的**、不是 `fake_game`
    #
    # `evo_fixture.report()` 十项全查，缺一样就 `seed()` 补。查不动不该带走工具
    heal_fixture(root)
    return root


def heal_fixture(root: Path) -> list:
    """验收库缺东西就补一遍，返回补了哪几样。**`seed()` 放在子进程里跑**。

    ⚠ 为什么不在本进程里 `import evo_fixture; evo_fixture.seed(root)`：
    `seed()` 会拖一大串 `code/` 里的模块进来（`account` / `cloud_sync` / `evo_usage` /
    `game_accounts` / `feedback` / `global_stats` …），其中一条链在导入过程中把
    **`sys.modules["qt_shots"]` 留在 `None`** 上（导入中断的那个哨兵）。
    `code/qt_shots.py`（设置页那块截图统计，`attach_block` 在这里）和
    **`tools/qt_shots.py`**（九页截图那个工具）**同名**，而 `tools/` 在 `sys.path` 里排前面
    —— 于是后面 `qt_settings.attach_shots()` 那句 `import qt_shots` 拿到的是没有
    `attach_block` 的那一份：

        qt_app._make_page → page.attach_shots(None, …)
          → qt_settings.attach_shots → import qt_shots → qt_shots.attach_block(…)
        AttributeError: module 'qt_shots' has no attribute 'attach_block'

    被 `qt_app.py:748` 那个 `except Exception` 吃掉、退成 `page.attach_shots()`，
    `ShotsBlock` + `SeasonImport` 两个类报成孤儿。**只在验收库真缺东西的时候**才犯
    —— 所以「平时 0 个孤儿、随手一个探针冲一把 `settings.json` 以后 2 个」。

    子进程跑完就完事，本进程的 `sys.modules` 一个字节都不动。
    """
    # ⚠ `evo_fixture` 那个模块会动 `sys.path`（它自己那套 import 的写法）。
    # 查完**原样复原**：路径一翻，`import qt_shots` 就从 `code/qt_shots.py`
    # （设置页那块截图统计，`attach_block` 在这）翻到 `tools/qt_shots.py`（九页截图那个
    # 工具），`qt_settings.attach_shots()` 当场 AttributeError
    keep = list(sys.path)
    try:
        import evo_fixture  # noqa: PLC0415  report() 只读文件，不拖模块

        missing = [one[0] for one in evo_fixture.report(root) if one[2]]
    except Exception as exc:  # noqa: BLE001  查不了就不补
        sys.path[:] = keep
        print(f"  ⚠ 验收库没查成：{type(exc).__name__}: {exc}")
        return []
    sys.path[:] = keep
    if not missing:
        return []
    import subprocess  # noqa: PLC0415

    tool = Path(__file__).resolve().parent / "evo_fixture.py"
    print(f"  验收库缺 {len(missing)} 样：{'、'.join(missing)} → 子进程补一遍")
    try:
        done = subprocess.run([sys.executable, str(tool), "--dir", str(root), "--seed"],
                              capture_output=True, text=True, timeout=600, check=False)
        for line in (done.stdout or "").splitlines():
            if line.strip().startswith(("✓", "✗", "  ✓", "  ✗", "data/", "settings", "recordings", "evo.db",
                                        "feedback")):
                print(f"    {line.strip()[:120]}")
        left = [one[0] for one in evo_fixture.report(root) if one[2]]
        print(f"  补完还缺 {len(left)} 样" + (f"：{'、'.join(left)}" if left else "（全齐）"))
        return missing
    except Exception as exc:  # noqa: BLE001  跑不动就报一句
        print(f"  ⚠ 补的时候没跑成：{type(exc).__name__}: {exc}")
        return missing


def fake_video(path: Path, hue: int = 200, seconds: float = 1.0, fps: int = 25) -> int:
    """往 `path` 写一个**真能播的** mp4（一秒的渐变色块 + 一条会动的横条），返回字节数。

    原来写 2 KB 零字节就够 —— `recorder.mp4_duration()` 找不到 `moov` box 返回 `None`，
    `load()` 接着用 meta 里的 `duration`，**列表页**一切正常。可第 44 轮那个
    `QVideoWidget` 一接上就露馅：`_build_player()` 把文件塞给 `QMediaPlayer`，
    FFmpeg 解不出帧 → 画面那块**全黑**，缩略图（`QVideoFrame` 抓第一帧）也是黑的。
    2026-12-22 第 96 轮装上 `PySide6-Addons` 以后那一支第一次真的跑起来，才看见。

    编码器用 OpenCV（`cv2` 本来就是依赖，OCR 要它）。四个 fourcc 实测：

    | fourcc | 结果 |
    |---|---|
    | `mp4v` | ✅ 15 KB / 25 帧，FFmpeg 读 MPEG-4 Part 2 没问题 |
    | `MJPG` | OpenCV 自己降级成 `mp4v`（mp4 容器不收 MJPG） |
    | `H264` / `avc1` | ❌ 要 `openh264-2.5.0-win64.dll`，没带 |

    写不动（没装 cv2、没编码器）就退回那 2 KB 零字节 —— 列表页照样审得到，
    只是那一页的画面是黑的。
    """
    try:
        import cv2  # noqa: PLC0415
        import numpy as np  # noqa: PLC0415
    except ImportError:
        path.write_bytes(b"\x00" * 2048)
        return 2048
    size = (320, 180)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), float(fps), size)
    if not writer.isOpened():
        path.write_bytes(b"\x00" * 2048)
        return 2048
    frames = max(1, int(seconds * fps))
    for i in range(frames):
        frame = np.zeros((size[1], size[0], 3), dtype=np.uint8)
        frame[:, :] = (30, 70, hue)
        # 一条会动的横条 + 一个方块：肉眼能看出「帧在走」，缩略图也不会是一片纯色
        y = int(20 + (size[1] - 60) * i / frames)
        frame[y:y + 14, 20:300] = (210, 190, 150)
        frame[30:80, 220 + (i % 5) * 8:260 + (i % 5) * 8] = (90, 160, 220)
        writer.write(frame)
    writer.release()
    return path.stat().st_size if path.is_file() else 0


def make_recordings(root: Path, n: int = 9) -> dict:
    """录像页的数据源不是数据库，是**文件夹**：`panel_recordings.folder()`
    （`app_settings.get("recording_dir")` 或者 `DATA_DIR / "recordings"`）→
    `recorder.video_files()` 扫「一层子文件夹里的 `*.mp4`」（`年-月` 那些 + `highlights`）
    → `panel_recordings.load()` 逐个读旁边的同名 `.json`。

    第一遍没造，录像页一直「共 0 局」，等于整页没审。

    文件名前 17 位是 `YYYY-MM-DD_HHMMSS`，meta 里没有 `started` 时
    `panel_recordings._started()` 拿它解析。

    mp4 本身走 `fake_video()`（第 96 轮）：真能播的一秒色块。以前是 2 KB 零字节 ——
    列表页够用（`mp4_duration()` 回 `None`、`load()` 用 meta 里的 `duration`），
    可 `QVideoWidget` 一接上画面就是全黑、缩略图也是黑的。
    """
    import json as _json

    # **整个删掉重造**：`--keep` 复用文件夹时，上一轮的 `.json` 常常写不进去
    # （`PermissionError: [Errno 13]`，索引服务或者杀软正拿着句柄），
    # 而 `write_text` 是覆盖打开、必须先拿到独占句柄。删掉重建就绕过了。
    shutil.rmtree(root / "recordings", ignore_errors=True)
    rec = root / "recordings"
    made = {"整局": 0, "片段": 0}
    base = datetime(2026, 12, 21, 10, 0, 0)
    for i in range(n):
        when = base - timedelta(hours=i * 7, days=i // 3)
        month = rec / f"{when:%Y-%m}"
        month.mkdir(parents=True, exist_ok=True)
        video = month / f"{when:%Y-%m-%d_%H%M%S}.mp4"
        fake_video(video, hue=200 - i * 12)
        duration = 900 + i * 137
        events = []
        for j, kind in enumerate(REC_EVENTS):
            events.append({"kind": kind, "t": int(duration * (j + 0.5) / len(REC_EVENTS))})
        if i == 0:
            events.append({"kind": "kill", "count": 3, "t": int(duration * 0.2)})  # 「击杀 ×3」那一支
        meta = {"started": when.isoformat(), "duration": duration, "events": events}
        if i == 1:
            meta["match"] = {"legend": "恶灵", "placement": 1}
        video.with_suffix(".json").write_text(_json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        made["整局"] += 1

    # 高光片段（`is_clip` 认 `.json` 里的 `highlight` 字典）
    clip = rec / "highlights"
    clip.mkdir(parents=True, exist_ok=True)
    for i in range(3):
        when = base - timedelta(days=i)
        video = clip / f"{when:%Y-%m-%d_%H%M%S}_hl.mp4"
        fake_video(video, hue=60, seconds=0.6)
        video.with_suffix(".json").write_text(_json.dumps({
            "started": when.isoformat(), "duration": 45 + i * 12,
            "events": [{"kind": "kill", "t": 10}, {"kind": "champion", "t": 40}],
            # `of` 是**整局的文件名**（`highlights.py:543` 写的是 `video.name`）。原来写成
            # `"2026-12_210000.mp4"` 少一段日期，真文件是 `2026-12-21_100000.mp4`
            # （`f"{when:%Y-%m-%d_%H%M%S}.mp4"`）—— `source_video()` 找不到就返回空 Path，
            # 片段那一栏「播放源」永远是空的。
            "highlight": {"of": f"{base:%Y-%m-%d_%H%M%S}.mp4", "of_dir": "2026-12",
                          "name": video.name, "kind": "hl"},
        }, ensure_ascii=False), encoding="utf-8")
        made["片段"] += 1
    return made


# ============================================================ 审计
class Item:
    """一条审计发现。"""

    __slots__ = ("kind", "page", "where", "detail", "text", "level")

    def __init__(self, kind, page, where, detail, text="", level="❌"):
        self.kind = kind
        self.page = page
        self.where = where
        self.detail = detail
        self.text = text
        self.level = level  # ❌ 错误  ⚠ 提示

    def as_dict(self):
        return {"kind": self.kind, "page": self.page, "where": self.where,
                "detail": self.detail, "text": self.text, "level": self.level}


def visible(w) -> bool:
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415
    if not isinstance(w, QWidget):
        return False
    if not w.isVisible():
        return False
    if w.width() <= 0 or w.height() <= 0:
        return False
    return True


def text_of(w) -> str:
    """一个控件上写的字。

    **`text` 不一定是个方法** —— `qt_overview.py:554`、`qt_notice.py:267`、`qt_side.py:277`
    那一堆小卡片都有 `self.text = QLabel(...)` 这个**属性**，`getattr(w, "text")()` 当场
    `'QLabel' object is not callable`（第一遍 overview 整页炸在这上面）。所以每一处都
    先 `callable()` 再调、外面包 try。
    """
    from PySide6.QtWidgets import QAbstractButton  # noqa: PLC0415
    for meth in ("text", "toolTip", "accessibleName"):
        try:
            attr = getattr(w, meth, None)
            if callable(attr):
                v = attr()
                if isinstance(v, str) and v.strip():
                    return v
        except Exception:  # noqa: BLE001
            pass
    if isinstance(w, QAbstractButton):
        try:
            return (w.text() or "").strip()
        except Exception:  # noqa: BLE001
            return ""
    return ""


BASE_W, BASE_H = 1280, 860


class Noise:
    """Qt 往 stderr 刷的 `Unable to set geometry` 收一份（第 96 轮加的）。

    **为什么值得单收一类**：一个没有 parent 的 `QLabel`，在 `addWidget` 之前被
    `setVisible(True)` 了 —— 那一瞬它是个「没有 parent 的可见控件」，Qt 当顶层窗口处理，
    给它开一个原生 `QWidgetWindow`；`addWidget` 再 reparent 回来、窗口销毁。
    min == max 的那几个（28×28 的队徽方块）Windows 收不下 44×67 的框（8 像素的边 + 31 的标题栏），
    于是**每行刷一条**：

        QWindowsWindow::setGeometry: Unable to set geometry 28x28+960+456
        (frame: 44x67+952+425) on QWidgetWindow/"evoWkLogoWindow" …

    每周总结 37 行 → 每次换榜 / 换地图 / 换赛区刷 37 条。`offscreen` 平台**一条都没有**
    （没有 Windows 窗口），所以只有真平台才量得到。
    """

    def __init__(self):
        self.hits: list[str] = []
        self._prev = None

    def __enter__(self):
        from PySide6.QtCore import qInstallMessageHandler  # noqa: PLC0415

        def handler(kind, ctx, msg):
            text = str(msg)
            if "Unable to set geometry" in text or "QWidgetWindow/" in text:
                self.hits.append(text)
        self._prev = handler
        qInstallMessageHandler(handler)
        return self

    def __exit__(self, *exc):
        from PySide6.QtCore import qInstallMessageHandler  # noqa: PLC0415

        qInstallMessageHandler(self._prev)
        return False

    def by_widget(self) -> dict:
        """按那个原生窗口的 objectName 分组（`QWidgetWindow/"evoWkLogoWindow"`）。"""
        out: dict = {}
        for one in self.hits:
            head = one.split("on QWidgetWindow/\"")[1].split('"')[0] if 'on QWidgetWindow/"' in one else "?"
            out[head] = out.get(head, 0) + 1
        return out


def audit_page(key: str, win, app, shots: Path, live: bool) -> tuple[list[Item], dict]:
    """切到一页 + 排干骨架 + 兜住异常。真正的审计在 `_audit_one`。

    **每页切之前先 `resize(1280, 860)`** —— 不然第一页把窗口顶宽以后，后面每一页
    都量到那个撑出来的宽度，「谁顶宽的」这条就废了。第 64 轮就是这么发现
    `RecordingsPage` 一次把窗口从 1280 顶到 1522、之后七页全缩不回来的。
    """
    win.resize(BASE_W, BASE_H)
    app.processEvents()
    win.show_page(key)
    for _ in range(80):  # 骨架换真页要两轮 singleShot
        app.processEvents()
        if key not in getattr(win, "_stubs", {}):
            break
    # **布局要几轮才收敛**：骨架换掉只要 2 轮，但 grid 的 minimumSize 一层层传上去、
    # 窗口被顶宽或者卡片塌下去，都是在那之后才发生。审计的排干原来只多跑 1 轮就抓图，
    # 抓到的是布局中途的样子 —— 218 张 StreamerCard 报「父容器高 0 px」就是这么来的
    # （探针 4570：多跑 12 轮窗口自己长到 2433 px 宽、卡片 516×54 全正常）。
    for _ in range(30):
        app.processEvents()
    try:
        return _audit_one(key, win, app, shots, live)
    except Exception as exc:  # noqa: BLE001  一页炸了别拦全场
        return [Item("这一页炸了", key, type(exc).__name__, str(exc)[:120],
                     traceback.format_exc(limit=4).splitlines()[-2].strip())], {"widgets": 0}


def _audit_one(key: str, win, app, shots: Path, live: bool) -> tuple[list[Item], dict]:
    from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractScrollArea,  # noqa: PLC0415
                                    QLabel, QWidget)

    found: list[Item] = []

    page = win.pages.currentWidget()
    if page is None:
        return [Item("没有页", key, "-", "currentWidget() 是空的")], {"widgets": 0}

    # ---- ⑪ 窗口被顶宽 ----
    # 单页的 `minimumSizeHint()` 会经 `QStackedWidget` 变成整窗的最小宽度。
    # 一个 QLabel 写满一行字就能把 1280 的窗口顶到 1522，**而且缩不回来**。
    if win.width() > BASE_W + 4:
        wide = []
        for c in page.findChildren(QWidget):
            if c.isVisible():
                try:
                    m = c.minimumSizeHint().width()
                except Exception:  # noqa: BLE001
                    continue
                if m > 200:
                    wide.append((m, c.objectName() or type(c).__name__))
        wide.sort(reverse=True)
        found.append(Item("窗口被顶宽", key, "(窗口)",
                          f"{win.width()} px（要 {BASE_W}），超出 {win.width() - BASE_W} px。"
                          f"最宽的三个：{', '.join(f'{n} {m}px' for m, n in wide[:3])}"))

    import qt_app  # noqa: PLC0415
    if isinstance(page, qt_app.ComingPage) and type(page) is qt_app.ComingPage:
        # 骨架没换掉 —— 记下来（`_stubs` 空了但 currentWidget 还是骨架，说明 _swap_in 出问题）
        found.append(Item("骨架没换掉", key, type(page).__name__,
                          f"排干之后 currentWidget 还是骨架（_stubs={'有' if key in getattr(win, '_stubs', {}) else '空'}"
                          f" _building={'有' if key in getattr(win, '_building', set()) else '空'}）"))

    # ---- 抓图 ----
    try:
        win.grab().save(str(shots / f"{key}.png"))
    except Exception as exc:  # noqa: BLE001
        found.append(Item("抓图失败", key, "-", str(exc)[:80]))

    # ---- 收集 ----
    widgets = []

    def rec(w, depth):
        for c in w.children():
            if c.isWidgetType() and isinstance(c, QWidget) and depth < 14:
                rec(c, depth + 1)
        widgets.append((w, depth))

    rec(page, 0)
    vis = [(w, d) for w, d in widgets if visible(w)]

    # 有文字的那些控件先收集一份，⑪ 和 ② 都要用
    labels = []
    for w, _d in vis:
        _t = text_of(w)
        if _t:
            labels.append((w, w.objectName() or type(w).__name__, _t))

    # ---- ⑪ 文字比控件宽（被裁）----
    # 前十项全绿的那次 `--live` 抓图，反馈页左边那颗投票按钮写着 `↓ 8↑`、
    # 框只有 50 px 宽，数字 `8` 被右边那条线切掉一半。**rect 是够的**（按钮 sizeHint
    # 就是 60），是**文字**比控件宽 —— 第②项只查 `width() == 0`，查不出这种。
    # `--live` 那一档才查得准：offscreen 没有 CJK 字体库，量出来的宽度是豆腐块的。
    from PySide6.QtWidgets import QAbstractButton as _AB, QLabel as _QL  # noqa: PLC0415
    for w, name, t in labels:
        if not live or w.width() < 8 or len(t) < 2:
            continue
        # **只看控件自己那一行字**：`text_of()` 会把 `toolTip` 也算进来，
        # `qt_stats` 那颗 34×34 的刷新按钮 tooltip 写着「刷新我的数据」（92 px），
        # 报成「文字被裁」。按钮只看 `.text()`，标签只看 `.text()`，别的跳过。
        own = None
        if isinstance(w, _AB) or isinstance(w, _QL):
            try:
                own = w.text() or None
            except Exception:  # noqa: BLE001
                own = None
        if own is None or own != t:
            continue
        # **折行的不算**：反馈正文 `evoFbBody` 4815 px 装在 910 px 的框里、开箱公告
        # 1061 px 装在 850 px 里 —— 那是 `wordWrap` 折成五行，不是被裁。
        # `horizontalAdvance()` 量的是**单行**宽度，折行的控件必然「超宽」。
        try:
            if w.wordWrap():
                continue
        except Exception:  # noqa: BLE001
            pass
        try:
            fm = w.fontMetrics()
            need = fm.horizontalAdvance(t)
        except Exception:  # noqa: BLE001
            continue
        pad = 8 if isinstance(w, _AB) else 0
        if need + pad > w.width() + 2 and not (t.endswith("…") or "\n" in t):
            # **差一点和差很多不是一回事**：主播那块 4 列 grid，每格减掉头像 36 + 星星 30
            # + 边距 20 只剩 146 px 给文字，而「Peterseng6974」93 +「（Black Hole）」86 = 179 ——
            # 4 列物理上就装不下，网页模板那边同样会裁。差 40 px 以内的是这种情况，算提示；
            # 差几百 px 的（工具卡说明 564 装 310、总览段位提示 924 装 216）才是真裁了。
            gap = need + pad - w.width()
            level = "❌" if gap > 40 else "⚠"
            found.append(Item("文字被裁" if level == "❌" else "文字略窄", key, name,
                              f"文字要 {need + pad} px，控件只有 {w.width()} px（差 {gap}）", t, level))

    # ---- ② 零宽  ⑤ 省略号  ⑥ 脏值  ④ 豆腐块 ----
    # `labels` 收的是所有**有文本的控件**（含按钮），⑤ 那一项只对 QLabel 成立（见下面注释）。
    for w, name, t in labels:
        is_label = isinstance(w, QLabel)
        if w.width() == 0:
            found.append(Item("零宽", key, name, f"有文本 {t[:20]!r} 但 width()==0", t))
        # elide 出来的省略号一定是「文字…」那个样子。**两种合法的 `…` 要放过**：
        #   ① 光秃秃一个 `…` —— `StreamerCard.state` 初始就是它，等 `set_statuses()` 回来才换成
        #      「在播 / 没在」；审计的 offscreen 窗口没有 `qt_shell` 那个后台线程，218 张卡都还是占位。
        #   ② 「正在获取…」这种**加载态文案** —— `evoMapsNext` 等地图统计回来才换。
        #      原来判据是 `len(t) < 6`，「正在获取…」正好 5 个字符，overview 每页报 3 条 ❌ 全是假阳性。
        #   ③ **按钮文案自带的那个 `…`** —— `evoRecQuick`「删除筛选结果…」是「点开会问一句」
        #      的 UI 约定（Word 的「另存为…」），字面上就该有省略号。
        # **结论：⑤ 只查 QLabel。** elide（`Qt::ElideRight`）只会发生在 QLabel 上，
        # `QAbstractButton` 的 `text()` 是原样绘制、永远不会被 elide 掉，
        # 所以按钮上出现 `…` 一定是人写的。②③ 两种白名单因此都不需要了 ——
        # 只剩 ① 那个光秃秃的占位还得认（`StreamerCard.state` 的初始值）。
        # 中间写过一版 `LOADING_WORDS` 白名单（正在获取 / 加载中 / …），只查 QLabel 之后
        # 就成了死变量，删掉。**下次想加白名单之前先问：这一格能不能靠控件类型区分。**
        if is_label and len(t) > 1 and t.rstrip("… .") == "" and t.endswith(("…", "...")):
            found.append(Item("只剩省略号", key, name, f"文本只有 {t!r}", t))
        if live:
            if "\ufffd" in t or "□" in t:
                found.append(Item("豆腐块", key, name, "渲染出来是 U+FFFD 或 □", t))
        # **原来三个条件与**：`bad in t and f" {bad}" not in t and "None " in t`。
        # 第三个要求文本里有「None 」（带尾空格）—— 中文界面上没人那么写，这一项
        # 从加上那天起就没报过一条。改成词边界匹配（`DIRTY_RE`），免得把
        # 「Nanako」「Balance」这种真名字里的 nan 当成脏值。
        for bad in ("None", "nan", "Infinity", "-Infinity"):
            if DIRTY_RE.search(bad, t):
                found.append(Item("脏值", key, name, f"文本里漏出 {bad}", t, "⚠"))
                break

    # ---- ① 越界（同一个父容器里比）----
    by_parent = {}
    for w, _d in vis:
        by_parent.setdefault(w.parent(), []).append(w)
    for parent, kids in by_parent.items():
        if not isinstance(parent, QWidget):
            continue
        # **滚动区的视口不算**：表格横向滚动、卡片网格纵向排，子控件本来就该超出
        # viewport 的 rect —— 那是滚动条的活。第一遍 matches 那条「超右边界 88 px」
        # 是 QTableView 的横向滚动，esports 那 437 条同理，全是假阳性。
        if isinstance(parent, QAbstractScrollArea) or parent.parent() and \
                isinstance(parent.parent(), QAbstractScrollArea):
            continue
        pb = parent.rect()  # 父容器自己的坐标
        for w in kids:
            if w is parent:
                continue
            off = w.mapTo(parent, w.rect().topLeft())
            x2, y2 = off.x() + w.width(), off.y() + w.height()
            over_r = x2 - pb.width()
            over_b = y2 - pb.height()
            if over_r > EDGE_TOL and w.width() > 24:
                found.append(Item("越界·右", key, w.objectName() or type(w).__name__,
                                  f"超右边界 {over_r} px（父 {type(parent).__name__} {pb.width()}px）",
                                  text_of(w), "⚠" if over_r < 24 else "❌"))
            if over_b > 40 and w.height() > 16:
                found.append(Item("越界·下", key, w.objectName() or type(w).__name__,
                                  f"超下边界 {over_b} px（父 {type(parent).__name__} "
                                  f"{pb.height()}px，控件 y={off.y()} h={w.height()}）",
                                  text_of(w), "⚠" if over_b < 120 else "❌"))

    # ---- ③ 重叠（同一父容器下两个 QLabel）----
    # **`w.rect()` 是控件自己坐标系**，任何控件的 `rect()` 都是 `(0, 0, width, height)` ——
    # 直接比等于「全叠在原点」。第一遍报出 66 条 92%–97% 的「重叠」，抓图一看一个都没叠。
    # 必须先 `mapTo(parent, …)` 转到父容器坐标再比。
    for parent, kids in by_parent.items():
        ls = [w for w in kids if isinstance(w, QLabel) and visible(w) and text_of(w)]
        boxes = []
        for w in ls:
            tl = w.mapTo(parent, w.rect().topLeft())
            boxes.append((w, tl.x(), tl.y(), tl.x() + w.width(), tl.y() + w.height()))
        for i in range(len(boxes)):
            for j in range(i + 1, min(i + 40, len(boxes))):
                a, b = boxes[i], boxes[j]
                ix = max(0, min(a[3], b[3]) - max(a[1], b[1]))
                iy = max(0, min(a[4], b[4]) - max(a[2], b[2]))
                inter = ix * iy
                if inter <= 0:
                    continue
                # **分母是「两个面积里小的那个」**，第 64 轮复查抓的：原来两个乘数都用
                # `vheight`，`min(wa * vheight, wb * vheight)` 等于 `min(wa, wb) * vheight` ——
                # 两个面积都按 b 的高算。两个控件高差得远的时候分母偏小，`inter / small` 偏大，
                # 真重叠被 OVERLAP_RATIO 卡掉不报；反过来 b 很矮的时候分母偏大，真重叠漏掉。
                wa, ha = a[3] - a[1], a[4] - a[2]
                wb, hb = b[3] - b[1], b[4] - b[2]
                small = max(1, min(wa * ha, wb * hb))
                if inter / small > OVERLAP_RATIO:
                    found.append(Item("重叠", key,
                                      f"{a[0].objectName() or type(a[0]).__name__} × "
                                      f"{b[0].objectName() or type(b[0]).__name__}",
                                      f"相交 {inter} px²（占小的 {inter / small:.0%}）",
                                      f"{text_of(a[0])[:14]} / {text_of(b[0])[:14]}"))

    # ---- ⑩ 可访问性：按钮既没 objectName 也没 accessibleName ----
    # 文档里写了这一项，代码里原来只有编号没有实现。
    # **只报 ⚠**：`click_sweep` 的去重键就是 `objectName() or text() or #id()`，
    # 没名字的纯图标按钮只能退到 `#id`；读屏的话一颗名字都没有就念不出来。
    for w, _d in vis:
        if not isinstance(w, QAbstractButton):
            continue
        if not (w.objectName() or "").strip() and not (w.accessibleName() or "").strip():
            found.append(Item("没名字", key, f"{type(w).__name__}#{id(w) % 100000}",
                              f"既没 objectName 也没 accessibleName，文本只有 {text_of(w)[:12]!r}",
                              text_of(w), "⚠"))

    # ---- ⑫ 假按钮：光标是手型、但它不是 QAbstractButton ----
    # **2026-12-21 第 64 轮完整复查加的一项**，起因是工具页审计报「245 控件 33 可见 0 按钮」——
    # 四张 `ToolCard` 是那一页**全部**入口，却全是 `QFrame` + `mousePressEvent`：
    # Tab 走不到、读屏念不出、`QAbstractButton` 扫描点不着。全仓库这种有 21 处
    # （`grep 'def mousePressEvent|\.mousePressEvent *=' code/qt_*.py`），
    # 所以这一项要**持续盯着**，不能只修一处。
    # 排除项：`QAbstractItemView`（表格单元格本来就不是按钮）、太小的（40×16 以下多半是
    # 色块或者拖手柄）、`QScrollArea` 的视口。
    # **只报 ⚠**：手型光标 + `mousePressEvent` 是合法写法，缺的是 focusPolicy /
    # accessibleName 那三样，不是功能坏了。
    from PySide6.QtCore import Qt  # noqa: PLC0415
    for w, _d in vis:
        if isinstance(w, QAbstractButton) or isinstance(w, QAbstractItemView):
            continue
        if w.width() < 40 or w.height() < 16:
            continue
        if w.cursor().shape() != Qt.CursorShape.PointingHandCursor:
            continue
        # **键盘能走到就不算假按钮** —— 这才是「假按钮」的定义：手型光标告诉玩家
        # 「这儿能点」，可它是 `QFrame`，Tab 跳不过来、空格没反应、读屏什么都念不出。
        # 设了 `StrongFocus` 的那些（`ToolCard`、`SwitchBox`、`ReviewBanner`）跳过。
        if w.focusPolicy() & Qt.FocusPolicy.StrongFocus:
            continue
        # **只报最外层那个**：Qt 的 cursor 沿父子链继承，`ToolCard` 设了手型之后
        # 里面的 `evoToolName` / `evoToolBlurb` / `evoToolText` 也都是手型。
        # 第一版把 4 张卡的 13 个控件全报了一遍；第二版的去重条件写成了三层嵌套的
        # `up is not w.parentWidget() and …`，绕了半天还是 25 条 —— **父链上任何一个是
        # 手型光标就跳过**，一句话的事。
        up = w.parentWidget()
        while up is not None:
            if up.cursor().shape() == Qt.CursorShape.PointingHandCursor:
                up = None
                break
            up = up.parentWidget()
        if up is None:
            continue
        # **第一版这里包了一层 `try: … except Exception: continue`**，结果 `Qt` 忘了 import、
        # `NameError` 被那个 except 吞掉，整项静默失效 —— 跑出来 0 条，看着像「没有假按钮」。
        # **宽 except 兜住的不只是 Qt 的怪毛病，还有自己写错的名字。** 去掉 try，
        # 让 NameError 当场炸出来（`audit_page` 那层的 try 会报成「这一页炸了」，看得见）。
        found.append(Item("假按钮", key, w.objectName() or type(w).__name__,
                          f"光标是手型但它是 {type(w).__name__} —— Tab 走不到、读屏念不出、"
                          f"click_sweep 点不着（缺 focusPolicy + accessibleName）",
                          text_of(w), "⚠"))

    # ---- ⑦ 空态：只量不判 ----
    # 原来 `empty_like` 算完就扔了 —— 没进 stats、没进报告、没进 found，纯浪费。
    # **这一项自动判不了对错**：「有数据却摆着空态」和「这一页本来就这样」脚本分不开。
    # 所以改成量出来打进报告：某一页空态文案在可见文本里占比高得离谱，人才值得去看图。
    n_text = len(labels)
    empty_like = [w for w, n, t in labels
                  if any(k in t for k in ("还没有", "一条都", "没有一局", "暂无", "空的"))]
    stats = {"widgets": len(widgets), "visible": len(vis), "labels": n_text,
             "empty": len(empty_like),
             "buttons": sum(1 for w, _ in vis if isinstance(w, QAbstractButton))}
    return found, stats


def audit_titles(win, out) -> None:
    """⑧ 标题：九页 + 侧边栏。"""
    if not (win.windowTitle() or "").strip():
        out.append(Item("标题空", "(窗口)", "EvoWindow", "windowTitle() 是空的"))


def _own_signal(cls, name: str) -> bool:
    """这个类**自己**（不是 PySide6 基类）定了 `clicked` 信号没有。

    `hasattr(w, "clicked")` 太宽：`QTableView.clicked`（点某一格）、`QHeaderView` 那些
    Qt 自带的信号也算进来 —— 第一版就是这么把 5 个 Qt 控件当卡片扫进去的，
    `b.click()` 当场 `AttributeError`。只认自己 MRO 里非 PySide 那一层定义的。
    """
    for klass in getattr(cls, "__mro__", ()):
        module = getattr(klass, "__module__", "") or ""
        if module.startswith("PySide6") or module.startswith("shiboken"):
            continue
        if name in vars(klass):
            return True
    return False


def _emit_clicked(widget) -> None:
    """卡片那一族没有 `click()`：直接 emit 它那个 `clicked`（带参数的那种给个空串）。"""
    signal = widget.clicked
    try:
        signal.emit()
    except TypeError:
        widget = getattr(widget, "_card", widget)
        arg = ""
        for name in ("endpoint", "row_id"):
            fn = getattr(widget, name, None)
            if callable(fn):
                arg = str(fn())
                break
        signal.emit(arg)


def scan_clickable(page, deep: bool = True) -> list:
    """这一页能点的：`QAbstractButton` 那些 + 整张卡是按钮的那一族（自己定了 `clicked` 信号）。"""
    from PySide6.QtWidgets import QAbstractButton, QWidget  # noqa: PLC0415

    if page is None:
        return []
    out = list(page.findChildren(QAbstractButton))
    for w in page.findChildren(QWidget):
        if isinstance(w, QAbstractButton) or not _own_signal(type(w), "clicked"):
            continue
        if visible(w) and w.isEnabled():
            out.append(w)
    return out


def click_sweep(win, app, key: str, found: list[Item], log: list, deep: bool = False) -> int:
    """①把这一页能点的按钮点一遍（`click()` 不抢鼠标）。返回点了几个。

    去重键原来是 `objectName() or text() or #id()`，而**同一页的纯图标按钮 `objectName()`
    全是 `evoGhost`**（`evoGhost` 是「假按钮那一族」共用的一个名字）→ 一页 17 颗只点 6 颗、
    同名跳过 10 颗，设置页 784 个控件 55 个按钮只点 1 颗。`--click-deep` 换成
    `type + 父链 + 第几颗` 当键，一颗都不跳。

    `--click-deep` 还做两件事：点完 `restoreGeometry()`（「查看全部 →」那种会
    `show_page` 换页，不复位的话后面全是新页的按钮）、最后 `set_data` 复原。"""
    from PySide6.QtGui import QDesktopServices  # noqa: PLC0415  （在 QtGui 不在 QtWidgets）
    from PySide6.QtWidgets import QAbstractButton, QFileDialog, QMessageBox, QWidget  # noqa: PLC0415
    import webbrowser  # noqa: PLC0415

    opened, browser = [], []
    real = (QDesktopServices.openUrl, webbrowser.open)
    QDesktopServices.openUrl = staticmethod(lambda url: opened.append(str(url)) or True)
    webbrowser.open = lambda *a, **k: browser.append(a) or True

    # **自定义对话框的 `exec()` 一定要挡**：`_fake_exec` 定义完没装上，某颗按钮
    # （录像页「按日期清理…」那个 `RangeDialog`）一进 `exec()` 就等 Win32 消息循环，
    # 整个审计挂在那儿 —— 跑 600 秒没出来。`QMessageBox` 那三个是静态方法好挡，
    # 自己写的 `QDialog` 子类只有 `exec()` 这一个入口。
    from PySide6.QtWidgets import QDialog  # noqa: PLC0415

    def _fake_exec(self):
        opened.append(f"dialog:{type(self).__name__}")
        return 0

    real_exec = QDialog.exec
    QDialog.exec = _fake_exec
    # 名字照着 Qt 实际的来：有 `getSaveFileName`，**没有** `getSaveFileNames`
    # （只有 `getOpenFileNames`）。第一遍照着 `test_qt_smoke.py` 抄了个不存在的，
    # `getattr` 当场 AttributeError。
    names = ("getExistingDirectory", "getOpenFileName", "getSaveFileName",
             "getOpenFileNames", "getDirectory")
    saved = {m: getattr(QFileDialog, m) for m in names if hasattr(QFileDialog, m)}
    QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: "")
    QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: ("", ""))
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: ("", ""))
    QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: ([], ""))
    if hasattr(QFileDialog, "getDirectory"):
        QFileDialog.getDirectory = staticmethod(lambda *a, **k: "")
    # 这三个也要存旧值 —— 原来只 stub 没还原，从第一颗按钮开始到脚本结束，
    # 九页的「确认删除吗」全被 Yes 掉。单跑一次没事，**同一进程里先审计工具再跑
    # test_qt_*.py** 就会看到某个确认框自己答了 Yes。
    saved_box = {m: getattr(QMessageBox, m) for m in ("question", "information", "warning")}
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    QMessageBox.information = staticmethod(lambda *a, **k: None)
    QMessageBox.warning = staticmethod(lambda *a, **k: None)

    # **会真删东西的那三颗**（第 83 轮）：设置页「清空战绩」那颗的确认框刚被上面 stub 成
    # `Yes`，点下去就是 `storage.backup_db()` + `delete_all_matches()` —— 验收库 20 局当场
    # 变 0 局，后面八页全审的是空态，而且**不报任何错**。同理「在资源管理器里打开」那颗
    # `os.startfile(DATA_DIR)` 会真弹一个资源管理器窗口出来。
    import os as _os  # noqa: PLC0415
    import storage as _storage  # noqa: PLC0415

    saved_del = (_storage.delete_all_matches, _storage.backup_db, _os.startfile)
    deleted = []
    _storage.delete_all_matches = lambda *a, **k: deleted.append("matches") or 0
    _storage.backup_db = lambda *a, **k: deleted.append("backup") or ""
    _os.startfile = lambda *a, **k: deleted.append(f"startfile:{_os.path.basename(str(a[0]))[:20]}")

    seen = set()
    n = dup = expected = 0
    page = win.pages.currentWidget()
    # **整张卡是按钮但不是 QAbstractButton 的那些**（`qt_tools.ToolCard`、`qt_launch.QPushButton2`
    # 那一族：网页那边是 `<a href>` 或者一个带字的 div，壳里做成 QFrame + `clicked` 信号）：
    # `findChildren(QAbstractButton)` 一个也扫不到 —— 工具页 329 个控件、0 颗按钮就是这么来的，
    # 而那四张卡是这一页**全部**入口
    btns = scan_clickable(page)
    pos = 0
    # **下标走、不用 for**：点一颗卡会换页，换回来是另一棵树 —— 换完重扫一份接着走
    # （`for b in btns` 拿的是旧那个列表对象，重新赋值 `btns` 也改不动它）
    while pos < len(btns):
        b = btns[pos]
        pos += 1
        if not visible(b) or not b.isEnabled():
            continue
        # 218 张主播卡的星星 objectName 全是 `evoGhost`，照 objectName 去重会点 1 颗
        # 报「1 颗」—— 数出来吓人，其实另外 217 颗行为一模一样（都 emit `starred`）。
        # 去重照旧，但把跳过的数报出来，人才知道这一页总共多少颗。
        if deep:
            # `type + 父链 + 在父级的同类兄弟里第几个`：`evoGhost` 那一族全靠这个分开。
            # 第一版写成「往上走几层就 +1」—— 那是**祖先层数**不是兄弟序号，同层的两颗
            # 照样算出同一个键，8 颗照跳。
            chain, node = [], b.parentWidget()
            while node is not None and node is not page:
                chain.append(type(node).__name__)
                node = node.parentWidget()
            parent = b.parentWidget()
            # 兄弟序号要在**所有** QWidget 里数，不只 QAbstractButton：工具页那四张
            # `ToolCard` 是 QFrame，按按钮数全是第 0 个 → 四张一个键，扫进去三张「同名跳过」
            sibs = [c for c in (parent.children() if parent is not None else []) if isinstance(c, QWidget)]
            sig = f"{type(b).__name__}:{'/'.join(reversed(chain))}#{sibs.index(b) if b in sibs else 0}"
        else:
            sig = b.objectName() or b.text() or f"#{id(b)}"
        if sig in seen:
            dup += 1
            continue
        seen.add(sig)
        n += 1
        before = win.pages.currentWidget()
        try:
            if isinstance(b, QAbstractButton):
                b.click()
            else:  # 整张卡是按钮那一族：emit 它自己那个 `clicked`
                _emit_clicked(b)
            if deep and win.pages.currentWidget() is not before:
                win.pages.setCurrentWidget(before)  # 不复位的话这一页剩下的按钮全找不到了
            for _ in range(6):
                app.processEvents()
            now = win.pages.currentWidget()
            if now is not before:
                if not isinstance(b, QAbstractButton) or (key, (b.text() or "").strip()) in PAGE_SWITCH_OK:
                    expected += 1  # 「查看全部 →」那种本来就去别的页；整张卡是按钮的那一族同理
                else:
                    found.append(Item("按钮换了页", key, sig,
                                      f"{type(before).__name__} → {type(now).__name__}",
                                      b.text(), "⚠"))
                # **切回来**：不然第一颗换页的按钮之后，这一页剩下的按钮全找不到了
                win.show_page(key)
                for _ in range(80):
                    app.processEvents()
                    if key not in getattr(win, "_stubs", {}):
                        break
                for _ in range(30):
                    app.processEvents()
        except Exception as exc:  # noqa: BLE001
            found.append(Item("按钮炸了", key, sig,
                              f"{type(exc).__name__}: {exc}"[:110],
                              traceback.format_exc(limit=3).splitlines()[-2].strip()))
            win.show_page(key)
            for _ in range(30):
                app.processEvents()
        finally:
            app.processEvents()
        # **每点一颗都重扫、回到 0**（第 84 轮量到的）：工具页那四张 `ToolCard` 点下去是
        # `ToolsRoot` 自己**换子页**，`win.pages.currentWidget()` 前后是同一个对象 ——
        # 光在「换了页」那条路上重扫根本不会触发，剩下三颗当场 `visible()` 全 False，
        # 四张卡只点得到第一张（「点 1 颗、同名跳过 0 颗」）。回到 0 靠 `seen` 收口：
        # 全都点过之后这一趟不再有任何点击，走到底就退出了
        btns = scan_clickable(win.pages.currentWidget())
        pos = 0

    for u in browser:
        found.append(Item("弹浏览器", key, str(u)[-46:], "按钮点出了 webbrowser.open", str(u)))
    log.append((key, n, len(seen), len(opened), len(browser), expected))

    for m, f in saved.items():
        setattr(QFileDialog, m, f)
    for m, f in saved_box.items():
        setattr(QMessageBox, m, f)
    _storage.delete_all_matches, _storage.backup_db, _os.startfile = saved_del
    QDesktopServices.openUrl = real[0]
    webbrowser.open = real[1]
    QDialog.exec = real_exec
    return n


# ============================================================ 报告
def main() -> int:
    ap = argparse.ArgumentParser(description="Qt 壳界面自动审计")
    ap.add_argument("--page", action="append", help="只扫这几页（默认九页全扫）")
    ap.add_argument("--click", action="store_true", help="每页把能点的按钮也点一遍")
    ap.add_argument("--click-deep", action="store_true",
                    help="一颗都不跳（`evoGhost` 那一族按父链分开），点完复位")
    ap.add_argument("--theme", default="dark", choices=("dark", "light", "system"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--live", action="store_true", help="真平台 show + grab（查豆腐块）")
    ap.add_argument("--no-seed", action="store_true", help="不造验收数据，用 EVO_DATA_DIR 指的库")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    import os  # noqa: PLC0415
    tmp = Path(os.environ.get("EVO_AUDIT_DIR") or f"{Path.home().resolve()}/AppData/Local/Temp/evo-audit")
    tmp.mkdir(parents=True, exist_ok=True)

    # **必须在任何项目代码 import 之前设**（2026-12-21 第 64 轮完整复查抓的，最要命的一条）。
    # `code/paths.py:218` 是 `DATA_DIR, DATA_SOURCE = resolve_data_dir()` —— **模块级常量**，
    # `resolve_data_dir()` 只在 import 那一刻读一次 `os.environ["EVO_DATA_DIR"]`。
    # 而 `make_db()` 第一行就是 `import storage` → `paths` 在这一步进来 → 读的是**当时的** env。
    # 原来 env 设在 `make_db` / `make_recordings` **之后**，于是：
    #     paths.DATA_DIR           = <仓库根>        ← 不是 tmp
    #     panel_recordings.folder() = <仓库根>\recordings   （空的，0 局）
    #     feedback._disk_path()     = <仓库根>\feedback_cache.json
    # 造出来的 9 个整局 + 3 个片段 + 8 条反馈全摆在没人看的地方，审计的录像页和反馈页
    # 审的是**维护者的真文件夹**。库那五页没事，因为 `--db` 是显式传的。
    # 实测命令：先 `import storage` 再设 env，`paths.DATA_DIR` 就是仓库根而不是 tmp。
    os.environ["EVO_DATA_DIR"] = str(tmp)
    os.environ.setdefault("EVO_HOME", str(tmp))

    # `feedback_cache.json` 是 `data` 的**兄弟**不是儿子：`paths.py:221` 是 `DB_DIR = DATA_DIR / "data"`，
    # `data_move_fs.py:23` 的 ITEMS 里 `"data"` 和 `"feedback_cache.json"` 并列，
    # `feedback._disk_path()` 读的也是 `DATA_DIR / "feedback_cache.json"`。原来写成 `tmp / "data" / ...`
    # 深了一层，白造。
    if not args.no_seed and not (tmp / "evo.db").exists():
        made = make_db(tmp / "evo.db")
        fb = make_feedback(tmp / "feedback_cache.json")
        rec = make_recordings(tmp)
        print(f"验收库：{made['rows']} 局 + {fb['posts']} 条反馈 + {rec['整局']} 个整局 + "
              f"{rec['片段']} 个片段 → {tmp}")
    else:
        make_feedback(tmp / "feedback_cache.json")
        make_recordings(tmp)
        print(f"验收库：复用 {tmp}（录像重造一遍）")
        # ⚠ 上面那两句**每趟都重造**（`.json` 原地写会 PermissionError，删掉重建才写得进去），
        # 反馈缓存也跟着从 369 条掉回 8 条。第 83 轮 00:13 那趟之后 `data/` 里还剩什么、
        # `settings.json` 有没有被别的探针冲掉，这一趟不查，总账就要靠人肉对。
        # 报一句缺什么，`tools/evo_fixture.py --seed` 一次补齐。
        # 缺了就**当场补**（第 84 轮）：以前只报一句「缺 7 样 → evo_fixture.py --seed」，
        # 于是每一趟审计审的都是半空的库 —— 地图轮换、全局统计、电竞、约战、消息中心
        # 全走空态那一支，页面那些「有数据才建」的控件一个都扫不到
        try:
            import evo_fixture  # noqa: PLC0415

            missing = [one[0] for one in evo_fixture.report(tmp) if one[2]]
            if missing:
                print(f"  验收库缺 {len(missing)} 样：{'、'.join(missing)} → evo_fixture.seed()")
                done = evo_fixture.seed(tmp)
                left = [one[0] for one in evo_fixture.report(tmp) if one[2]]
                print(f"  补好 {len(done)} 样" + (f"；还缺 {len(left)}：{'、'.join(left)}" if left else "（全齐）"))
        except Exception as exc:  # noqa: BLE001  查不了不该带走审计
            print(f"  ⚠ 验收库没查成：{type(exc).__name__}: {exc}")

    if not args.live:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"

    shots = tmp / "shots"
    shots.mkdir(parents=True, exist_ok=True)

    import nav  # noqa: PLC0415
    import qt_app  # noqa: PLC0415
    import qt_theme  # noqa: PLC0415
    from PySide6.QtWidgets import QAbstractButton, QWidget  # noqa: PLC0415

    argv = ["--db", str(tmp / "evo.db"), "--theme", args.theme]
    if args.limit:
        argv += ["--limit", str(args.limit)]
    t0 = time.perf_counter()
    app, win = qt_app.build(argv)
    win.resize(1280, 860)
    # **一定要 show**：`isVisible()` 看的是整条祖先链，窗口没 show 的话每个控件都是
    # False，审计里 `vis` 直接空掉（第一遍九页「可见 0 / 文本 0」就是这个）。
    # offscreen 平台上 show() 不建真窗口、不抢焦点、不动鼠标；--live 那一档会真的
    # 出现在屏幕上，但鼠标位置是维护者自己的 —— `show()` 不改指针。
    win.show()
    app.processEvents()
    boot = (time.perf_counter() - t0) * 1000
    qt_theme.register_fonts()

    # `nav.NAV` 是 **tuple 的 tuple**（`(("overview","总览"), …)`），不是 dict ——
    # `dict(NAV)` 才是端点名→显示名那份。第一遍写成 `list(nav.NAV)`，拿到的全是二元组，
    # `show_page` 里 `key.split(".")` 当场 AttributeError（2026-12-21 踩的）。
    keys = args.page or [key for key, _ in nav.NAV]
    all_found: list[Item] = []
    stats: dict = {}
    log: list = []
    noise = Noise()
    with noise:
        for key in keys:
            f, s = audit_page(key, win, app, shots, args.live)
            if args.click:
                click_sweep(win, app, key, f, log, deep=args.click_deep)
            all_found += f
            stats[key] = s
        # 建的时候 0 条不算过：**重建**才暴露（每次换榜 / 换地图 / 换赛区都把行全部
        # `setParent(None)` 重造一遍）。电竞两个子页各切三遍
        for round_no in range(3):
            for tab in ("训练赛积分", "每周总结", "赛事和直播"):
                btn = next((b for b in win.findChildren(QAbstractButton) if b.text() == tab), None)
                if btn is not None:
                    btn.click()
                    for _ in range(120):
                        app.processEvents()
            weekly = [w for w in win.findChildren(QWidget) if type(w).__name__ == "WeeklyPage"]
            for page in weekly:
                for board in [x for x in page.findChildren(QWidget) if type(x).__name__ == "WkBoard"]:
                    view = dict(board._view)
                    view["board"] = dict(view.get("board") or {},
                                         key="legends" if round_no % 2 else "teams")
                    board.set_view(view)
                    for _ in range(120):
                        app.processEvents()

    audit_titles(win, all_found)
    elapsed = (time.perf_counter() - t0) * 1000

    by_widget = noise.by_widget()
    if args.json:
        print(json.dumps({"found": [x.as_dict() for x in all_found], "stats": stats,
                          "noise": by_widget, "ms": round(elapsed, 1)}, ensure_ascii=False, indent=1))
    else:
        print()
        # 「空态」那一列是 ⑦ 项量出来的（原来算了扔掉）。**它不是错误** ——
        # 某一页可见文本里大半是「还没有…」「暂无…」的时候，值得切过去看一眼截图，
        # 判断是「有数据却摆着空态」还是「这一页本来就这样」。
        print(f"{'页':<12} {'控件':>6} {'可见':>6} {'文本':>6} {'按钮':>6} {'空态':>4}  发现")
        for key, s in stats.items():
            n = sum(1 for x in all_found if x.page == key)
            over = s.get("widgets", 0) > WIDGET_WARN
            warn = "  ⚠ 虚拟化候选" if over else ""
            if over and key in VIRTUAL_OK:
                warn = f"  · 已知 {s['widgets']} 个（{VIRTUAL_OK[key]}）"
            emp = s.get("empty", 0)
            emp_s = f"{emp:>4}" + ("❗" if s.get("labels", 0) > 8 and emp * 2 >= s["labels"] else "  ")
            print(f"{key:<12} {s.get('widgets', 0):>6} {s.get('visible', 0):>6} "
                  f"{s.get('labels', 0):>6} {s.get('buttons', 0):>6}  {emp_s}  {n} 条{warn}")
        print(f"\n合计 {len(all_found)} 条发现，{elapsed:.0f} ms（建窗 {boot:.0f} ms）")
        print(f"截图 → {shots}")

        errs = [x for x in all_found if x.level == "❌"]
        warns = [x for x in all_found if x.level == "⚠"]
        by_kind: dict = {}
        for x in errs + warns:
            by_kind.setdefault(x.kind, []).append(x)
        # **同一个毛病 218 张卡各报一条太吵**：按 (kind, page, where) 归一堆，
        # 报一条 + 「×N」。436 条报成 2 条，人才看得见真正不同的那几种。
        print("\n" + "=" * 78)
        for kind, items in sorted(by_kind.items(), key=lambda kv: -len(kv[1])):
            mark = "❌" if items[0].level == "❌" else "⚠ "
            grouped: dict = {}
            for x in items:
                grouped.setdefault((x.page, x.where, x.kind), []).append(x)
            print(f"\n{mark} {kind}  {len(items)} 条 → 归成 {len(grouped)} 种")
            for (page, where, _k), xs in sorted(grouped.items(), key=lambda kv: -len(kv[1])):
                head = xs[0]
                times = f"  ×{len(xs)}" if len(xs) > 1 else ""
                print(f"   [{page:<11}] {where:<26} {head.detail}{times}")
                if head.text:
                    print(f"      {head.text[:70]!r}")
        if log:
            print("\n点按钮（`click()` 在进程内走，不碰 Win32 输入队列，鼠标一动不动）：")
            for log_row in log:
                key, n, kinds, od, br = log_row[0], log_row[1], log_row[2], log_row[3], log_row[4]
                # 「同名跳过」换成「键 m 种」：每点一颗都重扫一遍，重扫那一趟里全算跳过，
                # 反馈页那种 3758 个控件的会报出 2959 颗「跳过」，全是噪音
                extra = f"   去重键 {kinds} 种" if kinds != n else ""
                keep = f"   本来就该换页 {exp} 颗" if len(log_row) > 5 and (exp := log_row[5]) else ""
                print(f"   {key:<16} 点 {n:>3} 颗{extra}{keep}   开链接/对话框 {od}   浏览器 {br}")

    print("\n重建那一趟 Qt 往 stderr 刷的条数（`Unable to set geometry`，第 96 类）：")
    if by_widget:
        for name, n in sorted(by_widget.items(), key=lambda x: -x[1])[:8]:
            print(f"   ❗ {name:<28} {n} 条")
        print("      → 那个小件是**没有 parent** 建的，`setVisible` 排在 `addWidget` 前面："
              "中间那一瞬它是顶层窗口。把 `setVisible` 挪到 `addWidget` 后面")
    else:
        print("   ✅ 0 条")

    if not args.keep:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0 if not [x for x in all_found if x.level == "❌"] else 1


if __name__ == "__main__":
    raise SystemExit(main())