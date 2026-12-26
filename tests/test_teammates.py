"""队友：读总结页左右两张卡片（teammates.py）、队友表（storage.py）、战绩页展开两行（panel_app.py + matches.html）。

- 截图（找不到就跳过）：captures/live/ 里每一张总结页都读出两名队友，除了名字只有一个字的那位，名字、ID、各项数字全读到；
  三人击杀加起来等于小队总击杀（小队总击杀读到时）；同一个 ID 读出的名字都一样（不管空格；被弹出框挡住的前半截也算）。
  每张按当时的游戏画面比例读（live_aspects.py：记录程序记在文件夹里的，以前的文件夹查表）
  记录程序整条流程（存一局时读队友）在 test_replay.py 里逐项对答案
- 补全过的局（截图找不到就跳过）：先读补全时那一帧，没读准的项再拿先前那一帧补（read_teammates 的 fallback，2026-12-06）。
  用一位玩家 12-05 那局的总结页（captures/界面适配/2026-12-05，16:10 拉伸铺满 16:9）：把左边卡片击杀那一栏涂黑当成
  "没读准的那一帧"，模拟他那局左边队友的击杀/助攻/击倒留空；原图为主时一项也不用补、不多读
- 队友表（不用截图）：版本 3 的旧数据库升级后有队友表、原来的局不变；存、覆盖、删一局、清空都会带上队友
- 战绩页（不用截图，Flask 测试客户端）：点开一局只展开两名队友（名字、击杀/助攻/击倒、伤害、生存、急救、重生，悬停显示 ID），
  截图和修改表单要再点"详情与修改"；换一局时详情收起；待确认的局直接全部展开；
  只有经验值页的局、没有队友数据的局各有说明；名字没读到时写"名字没读到"；
  修改表单能改模式、地图、传奇（下拉框，传奇按职业分组；原来的值不在名单里也列出来，改别的项时不清空）；
  截图事先按宽高留好位置；字体让窗口用缓存

运行：python tests/test_teammates.py
"""

import json
import re
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fake_game import SHOTS, report  # 要在项目代码之前导入（设置临时数据文件夹）
import live_aspects  # 每个截图文件夹当时的游戏画面比例

from PIL import Image  # noqa: E402

import panel_app
import panel_matches
import panel_rows
import storage
from post_match import XP_ONLY_NOTE

FOLDER = Path(tempfile.mkdtemp(prefix="evo-mates-", dir=storage.DB_PATH.parent.parent))  # 在测试的临时数据文件夹里


def screenshot_checks():
    """返回检查结果；没有截图返回 None。"""
    # 总结页截图：以前平铺在每次记录的文件夹里，现在在它的 summary/ 里（screenshots.path_for），两种都找
    files = sorted(p for p in [*SHOTS.glob("live/*/*.png"), *SHOTS.glob("live/*/*/*.png")]
                   if re.fullmatch(r"\d{2,}_\d{6}\.png", p.name))
    if not files:
        return None
    from ocr import SMALL_CROP_PARAMS, create_engine, load_config, load_image  # 用到截图才加载识别引擎
    from summary_page import CONFIG_NAME, read_summary
    from teammates import read_teammates

    cfg, engine = load_config(CONFIG_NAME), create_engine(SMALL_CROP_PARAMS)
    two, complete, sums, sums_ok, names_by_id, one_letter = 0, 0, 0, 0, {}, 0
    for path in files:
        live_aspects.use(path)  # 按当时的游戏画面比例读（11-30 那局 16:10 以前没登记，按 16:9 读不出名字、ID）
        img = load_image(path)
        own, _ = read_summary(engine, img, cfg)
        mates = read_teammates(engine, img, cfg)
        two += len(mates) == 2
        for m in mates:
            # 传奇不在总结页上（对局中左下角认的，见 in_match.py），这里不算
            numbers = all(m[k] is not None for k in storage.MATE_COLUMNS if k not in ("name", "player_id", "legend"))
            complete += numbers and m["player_id"] is not None and m["name"] is not None
            one_letter += numbers and m["player_id"] is not None and m["name"] is None
            if m["player_id"] and m["name"]:
                names_by_id.setdefault(m["player_id"], set()).add(storage.name_key(m["name"]))
        kills = [own["kda"]["value"][0] if own["kda"]["value"] else None] + [m["kills"] for m in mates]
        if own["squad_kills"]["value"] is not None and None not in kills:
            sums += 1
            sums_ok += sum(kills) == own["squad_kills"]["value"]
    live_aspects.done()
    people = 2 * len(files)
    return {
        f"{len(files)} 张总结页都读出两名队友（{two} 张）": two == len(files),
        f"{people} 人次里 {complete} 人次名字、ID、各项数字全读到；"
        f"其余 {one_letter} 人次是名字只有一个字（规则要求至少 2 个字，宁可留空）": complete + one_letter == people and one_letter <= 1,
        f"三人击杀加起来 = 小队总击杀（能核对的 {sums} 张里 {sums_ok} 张对得上）": sums >= 10 and sums_ok == sums,
        # 一个是另一个的开头也算一样：11-29 那晚第 6 局鼠标停在右边那张卡片上，弹出的"查看个人档案"挡住了名字后半截，
        # 屏幕上本来就只剩前几个字（同 hud.py 对局中名字逐字出来时的规矩：一个是另一个的开头算同一个人）
        f"同一个 ID 读出的名字都一样，或者是被挡住的前半截（{len(names_by_id)} 个 ID）":
            all(all(max(v, key=len).startswith(n) for n in v) for v in names_by_id.values()),
    }


STRETCHED = SHOTS / "界面适配" / "2026-12-05" / "16比10拉伸到16比9简中排位总结页.jpg"  # 一位玩家 12-05 那局


def fallback_checks():
    """补全过的局读队友：新的一帧没读准的项拿先前那一帧补。没有截图返回 None。
    答案只写数字（2/3/3），名字、ID 拿原图读的结果比：别的玩家的名字和 ID 不写进仓库。"""
    if not STRETCHED.is_file():
        return None
    import layout
    from ocr import SMALL_CROP_PARAMS, create_engine, load_config, load_image
    from summary_page import CONFIG_NAME
    from teammates import read_teammates, shift

    cfg, engine = load_config(CONFIG_NAME), create_engine(SMALL_CROP_PARAMS)
    calls = []

    def counting(piece):  # 数一数识别了几次
        calls.append(1)
        return engine(piece)

    def read(img, fallback=None):
        calls.clear()
        mates = {m["slot"]: m for m in read_teammates(counting, img, cfg, fallback=fallback)}
        return mates, len(calls)

    layout.set_game_aspect(16 / 10)  # 他的游戏是 2304×1440 全屏，铺在 2560×1440 的屏幕上（日志里的自动检测）
    try:
        whole = load_image(STRETCHED)
        covered = whole.copy()  # 左边卡片击杀/助攻/击倒那一栏涂黑：这一帧上这一项读不出来
        x0, y0, x1, y1 = layout.Mapping(whole.shape, cfg["base_resolution"], cfg["anchor"]).box(
            shift(cfg["fields"]["kda"]["roi"], cfg["teammates"]["offsets"]["left"]))
        covered[y0:y1, x0:x1] = 0
        plain, plain_calls = read(whole)
        alone, _ = read(covered)
        patched, _ = read(covered, fallback=whole)
        kept, kept_calls = read(whole, fallback=covered)
    finally:
        layout.set_game_aspect(None)

    def same(a, b):
        return all(a[k] == b[k] for k in ("name", "player_id", *storage.MATE_COLUMNS) if k != "legend")

    left = plain.get("left", {})
    return {
        f"原图（16:10）：左边队友 2/3/3，名字、ID 都读到（{[left.get(k) for k in ('kills', 'assists', 'knockdowns')]}）":
            (left.get("kills"), left.get("assists"), left.get("knockdowns")) == (2, 3, 3)
            and bool(left.get("name")) and bool(left.get("player_id")) and len(plain) == 2,
        "涂掉左边击杀那一栏、没有先前那一帧：这一栏留空（和他那局一样），别的项照常":
            alone["left"]["kills"] is None and "击杀/助攻/击倒" in alone["left"]["problems"]
            and alone["left"]["damage"] == left.get("damage") and same(alone["right"], plain["right"]),
        "涂掉的那一帧为主、原图为先前那一帧：2/3/3 补上了，日志写着是补的，两人其余各项和直接读原图一样":
            all(same(patched[slot], plain[slot]) for slot in plain)
            and patched["left"]["patched"] == ["击杀/助攻/击倒"] and not patched["right"]["patched"],
        f"原图为主：一项也不用补，识别次数和只读原图一样（{kept_calls} / {plain_calls} 次），不多读":
            all(same(kept[slot], plain[slot]) for slot in plain)
            and not any(m["patched"] for m in kept.values()) and kept_calls == plain_calls,
    }


def storage_checks():
    path = FOLDER / "v3.db"  # 版本 3 的数据库：有对照表，没有队友表
    path.unlink(missing_ok=True)
    old = sqlite3.connect(path)
    old.execute(f"CREATE TABLE matches ({', '.join(f'{k} {v}' for k, v in storage.COLUMNS.items())})")
    old.execute(storage.NAME_TABLE)
    old.execute("INSERT INTO matches (ended_at, kills, damage) VALUES ('2026-10-16 21:00:00', 3, 688)")
    old.execute("PRAGMA user_version = 3")
    old.commit()
    old.close()

    conn = storage.connect(path)
    upgraded = (conn.execute("PRAGMA user_version").fetchone()[0], tuple(conn.execute("SELECT kills, damage FROM matches").fetchone()))
    a = storage.insert_match(conn, {"ended_at": "2026-10-16 22:00:00"})
    b = storage.insert_match(conn, {"ended_at": "2026-10-16 23:00:00"})
    storage.save_teammates(conn, a, [{"slot": "right", "name": "B", "player_id": "016000000000000000002"},
                                     {"slot": "left", "name": "A", "kills": 2, "survival_time": 850}])
    saved = [(m["slot"], m["name"], m["player_id"], m["kills"], m["survival_time"]) for m in storage.teammates_of(conn, a)]
    storage.save_teammates(conn, a, [{"slot": "left", "name": "A2"}])
    overwritten = [(m["slot"], m["name"]) for m in storage.teammates_of(conn, a)]
    storage.save_teammates(conn, b, [{"slot": "left", "name": "C"}])
    storage.delete_match(conn, a)
    after_delete = (storage.teammates_of(conn, a), len(storage.teammates_of(conn, b)))
    storage.delete_all_matches(conn)
    left = conn.execute("SELECT COUNT(*) FROM teammates").fetchone()[0]
    conn.close()
    return {
        f"版本 3 的旧数据库升级到 {storage.SCHEMA_VERSION}，原来的局不变（{upgraded}）": upgraded == (storage.SCHEMA_VERSION, (3, 688)),
        "存两名队友，左边的在前，ID 开头的 0 留着": saved == [("left", "A", None, 2, 850), ("right", "B", "016000000000000000002", None, None)],
        "再存一次是覆盖，不会越存越多": overwritten == [("left", "A2")],
        "删掉一局，它的队友一起删，别的局不动": after_delete == ([], 1),
        "清空所有战绩，队友表也清空": left == 0,
    }


def panel_checks():
    path = FOLDER / "panel.db"
    path.unlink(missing_ok=True)
    conn = storage.connect(path)

    def add(**match):
        return storage.insert_match(conn, {"ended_at": "2026-10-17 12:00:00", "placement": 8, "kills": 3, **match})

    normal = add()
    storage.save_teammates(conn, normal, [
        {"slot": "left", "name": "Teammate A", "player_id": "016000000000000000001", "kills": 0, "assists": 3,
         "knockdowns": 1, "damage": 613, "survival_time": 562, "revives": 0, "respawns": 1},
        {"slot": "right", "name": None, "player_id": "016000000000000000002", "kills": 0, "assists": 2,
         "knockdowns": 0, "damage": 1548, "survival_time": None, "revives": 2, "respawns": 0}])
    review = add(needs_review=1, review_note="名次：没读到")
    storage.save_teammates(conn, review, [{"slot": "left", "name": "Mate"}])
    xp_only = add(review_note=XP_ONLY_NOTE)
    bare = add()
    old_map = add(mode="ranked", map="旧地图")  # 地图名单里没有的（比如以后从名单里去掉了的地图）
    old_legend = add(legend="旧传奇名")  # 传奇名单里没有的（比如以后官方改了中文名）
    shot = FOLDER / "01_120000.png"
    Image.new("RGB", (160, 90)).save(shot)
    with_shot = add(needs_review=1, evidence_path=str(shot))
    panel_app.app.config.update(DB=path, TESTING=True)
    client, token = panel_app.app.test_client(), panel_app.app.config["TOKEN"]

    def get(url):
        return client.get(url).get_data(as_text=True)

    closed = get("/matches")
    opened = get(f"/matches?open={normal}")
    detail = get(f"/matches?open={normal}&detail=1")
    edit_form = re.search(rf'<form\b[^>]*\sid="upd-{normal}"[^>]*>(.*?)</form>', detail, re.S)
    edit_fields = re.findall(r'<(input|select)\b[^>]*\sname="(rp_delta|mode|map)"', edit_form[1] if edit_form else "")
    other_links = re.findall(r'href="([^"]*open=(\d+)[^"]*)"', detail)
    review_page = get(f"/matches?open={review}")
    xp_page = get(f"/matches?open={xp_only}")
    bare_page = get(f"/matches?open={bare}")
    old_page = get(f"/matches?open={old_map}&detail=1")
    old_form = {k: "" if storage.get_match(conn, old_map)[k] is None else str(storage.get_match(conn, old_map)[k])
                for k in panel_rows.EDITABLE}
    client.post(f"/matches/{old_map}/update", data={"token": token, **old_form, "kills": "4", "mode": "ranked",
                                                     "map": "旧地图", "next": "/matches"})
    kept_old = storage.get_match(conn, old_map)
    shot_page = get(f"/matches?open={with_shot}")
    font = client.get("/static/fonts/ChakraPetch-500.woff2")
    font_cache = font.headers.get("Cache-Control", "")
    font.close()
    form = {k: "" if storage.get_match(conn, normal)[k] is None else str(storage.get_match(conn, normal)[k])
            for k in panel_rows.EDITABLE}
    client.post(f"/matches/{normal}/update", data={"token": token, **form, "mode": "ranked",
                                                    "map": "奥林匹斯", "next": "/matches"})
    updated = storage.get_match(conn, normal)
    invalid = client.post(f"/matches/{normal}/update", data={"token": token, "mode": "unknown",
                                                               "map": "不存在的地图", "next": "/matches"},
                          follow_redirects=True)
    after_invalid = storage.get_match(conn, normal)
    # 传奇：没认出的局手动补上；名单外的值不收；原来的值不在名单里时，改别的项不清空、不算改过传奇
    legend_form = {k: "" if storage.get_match(conn, bare)[k] is None else str(storage.get_match(conn, bare)[k])
                   for k in panel_rows.EDITABLE}
    def legend_select(page):  # 修改表单里传奇下拉框那一段（模式、地图的下拉框也有"未识别"；列表上面筛选用的带 onchange，不算）
        start = page.find('<select name="legend">')
        return page[start:page.find("</select>", start)] if start >= 0 else ""

    bare_detail = get(f"/matches?open={bare}&detail=1")
    client.post(f"/matches/{bare}/update", data={"token": token, **legend_form, "legend": "恶灵", "next": "/matches"})
    legend_set = storage.get_match(conn, bare)
    legend_set_page = get(f"/matches?open={bare}&detail=1")
    bad_legend = client.post(f"/matches/{bare}/update", data={"token": token, **legend_form, "legend": "不存在的传奇",
                                                              "next": "/matches"}, follow_redirects=True)
    after_bad_legend = storage.get_match(conn, bare)
    old_legend_page = get(f"/matches?open={old_legend}&detail=1")
    old_legend_form = {k: "" if storage.get_match(conn, old_legend)[k] is None
                       else str(storage.get_match(conn, old_legend)[k]) for k in panel_rows.EDITABLE}
    client.post(f"/matches/{old_legend}/update", data={"token": token, **old_legend_form, "kills": "6",
                                                        "legend": "旧传奇名", "next": "/matches"})
    kept_legend = storage.get_match(conn, old_legend)
    # 按"恶灵"筛（只有补好的那一局），把它改成别的传奇：回到全部传奇、展开这一局；不改传奇时筛选照旧
    moved = client.post(f"/matches/{bare}/update", data={"token": token, **legend_form, "legend": "幻象",
                                                         "next": f"/matches?legend=恶灵&page=1&open={bare}"})
    moved_args = parse_qs(urlsplit(moved.headers.get("Location", "")).query)
    moved_legend = storage.get_match(conn, bare)["legend"]
    stayed = client.post(f"/matches/{old_legend}/update", data={"token": token, **old_legend_form, "kills": "6",
                                                                "legend": "旧传奇名", "next": "/matches?legend=旧传奇名"})
    stayed_args = parse_qs(urlsplit(stayed.headers.get("Location", "")).query)
    empty_filter_page = get("/matches?legend=恶灵")  # 已经没有恶灵的局了
    # 双击保存：第二次请求里传奇已经是新的了，也要回到全部传奇（按保存后的传奇判断，不按这次改没改）
    twice = client.post(f"/matches/{bare}/update", data={"token": token, **legend_form, "legend": "幻象",
                                                         "next": f"/matches?legend=恶灵&open={bare}"})
    twice_args = parse_qs(urlsplit(twice.headers.get("Location", "")).query)
    # 几个筛选叠着：传奇、地图都改了，两项筛选都去掉；只改地图也一样；只看待确认、只看"地图未知"时留着筛选，接着改下一局
    def jump(query, **changed):
        place = client.post(f"/matches/{bare}/update", data={"token": token, **legend_form, "next": f"/matches?{query}&open={bare}", **changed})
        return parse_qs(urlsplit(place.headers.get("Location", "")).query)

    storage.update_match(conn, bare, {"legend": "恶灵", "map": "残月", "mode": "ranked"})
    both_args = jump("legend=恶灵&map=残月&stats=1&page=1", legend="幻象", map="风暴点", mode="ranked")
    map_args = jump("legend=幻象&map=风暴点&page=1", legend="幻象", map="残月", mode="ranked")
    mode_args = jump("mode=ranked&map=残月", legend="幻象", map="残月", mode="pubs")
    storage.update_match(conn, bare, {"legend": "恶灵", "map": None})
    todo_args = [jump("review=1&legend=恶灵", legend="幻象", map="", mode="pubs"),
                 jump(f"map={panel_matches.UNKNOWN_MAP_FILTER}", legend="幻象", map="残月", mode="pubs")]
    storage.update_match(conn, bare, {"map": None})
    unknown_args = jump(f"legend=恶灵&map={panel_matches.UNKNOWN_MAP_FILTER}", legend="幻象", map="", mode="pubs")
    # 过期的表单：打开表单时传奇还没认出来，记录程序回大厅时才认出；玩家只改了击杀，表单里的"未识别"不能把它清掉
    late = add()
    late_page = get(f"/matches?open={late}&detail=1")
    late_form = {k: "" if storage.get_match(conn, late)[k] is None else str(storage.get_match(conn, late)[k])
                 for k in panel_rows.EDITABLE}
    storage.update_match(conn, late, {"legend": "恶灵"})
    client.post(f"/matches/{late}/update", data={"token": token, **late_form, "kills": "9", "legend": "",
                                                 "legend_was": "", "next": "/matches"})
    late_row = storage.get_match(conn, late)
    # 别的窗口里删掉了的局：保存时说清楚没保存
    gone_page = client.post("/matches/999999/update", data={"token": token, "legend": "恶灵", "next": "/matches"},
                            follow_redirects=True).get_data(as_text=True)
    # 传奇名单里有一项写坏了（没有中文名）：只跳过它
    legends_cfg = json.loads((panel_matches.CONFIG_DIR / "legends.json").read_text(encoding="utf-8"))
    legends_cfg["legends"]["wraith"] = {"en": "Wraith", "class": "skirmisher"}
    with patch.object(Path, "read_text", return_value=json.dumps(legends_cfg)):
        broken_groups = panel_matches.load_legend_groups()

    def filter_select(page):  # 列表上面筛选用的传奇下拉框那一段
        start = page.find('<select name="legend" onchange=')
        return page[start:page.find("</select>", start)] if start >= 0 else ""
    client.post(f"/matches/{normal}/delete", data={"token": token, "next": "/matches"})
    conn2 = storage.connect(path)
    gone = storage.teammates_of(conn2, normal)
    conn2.close()
    conn.close()
    return {
        "没点开时不显示队友": 'class="mate-row' not in closed,
        "点开一局：两行队友，名字、击杀/助攻/击倒、伤害、生存、急救、重生都在": opened.count('class="mate-row') == 2
        and "Teammate A" in opened and "0 / 3 / 1" in opened and "1,548" in opened and "9:22" in opened
        and "急救 2 · 重生 0" in opened,
        "名字悬停显示 ID；名字没读到时写\"名字没读到\"，ID 照样有": 'title="ID 016000000000000000001"' in opened
        and "名字没读到" in opened and 'title="ID 016000000000000000002"' in opened,
        "点开时截图和修改表单先不出来，有\"详情与修改\"按钮": f'id="upd-{normal}"' not in opened and "详情与修改" in opened
        and f"open={normal}&amp;detail=1" in opened,
        "点\"详情与修改\"后：修改表单出来，按钮变成\"收起详情\"": f'id="upd-{normal}"' in detail and "收起详情" in detail,
        "修改表单有模式和地图下拉框，保存后写入数据库并记下手动修改项":
            edit_fields == [("input", "rp_delta"), ("select", "mode"), ("select", "map")]
            and (updated["mode"], updated["map"], updated["edited"]) == ("ranked", "奥林匹斯", "map,mode"),
        "无效的模式和地图不会覆盖已保存的值，表单显示错误":
            (after_invalid["mode"], after_invalid["map"]) == ("ranked", "奥林匹斯")
            and "选项无效" in invalid.get_data(as_text=True),
        "原来的地图不在名单里：下拉框照样选中它，改别的项保存时不清空、不算改过地图":
            '<option value="旧地图" selected>' in old_page and (kept_old["map"], kept_old["kills"]) == ("旧地图", 4)
            and kept_old["edited"] == "kills",
        "修改表单有传奇下拉框（在地图后面，按职业分组），没认出的局补上传奇后写入数据库并记下改过传奇":
            '<select name="legend">' in bare_detail  # 列表上面筛选用的传奇下拉框带 onchange，不是这个
            and bare_detail.index('<select name="map">') < bare_detail.index('<select name="legend">')
            and '<optgroup label="突击">' in legend_select(bare_detail)
            and '<option value="" selected>未识别</option>' in legend_select(bare_detail)
            and (legend_set["legend"], legend_set["edited"]) == ("恶灵", "legend")
            and '<option value="恶灵" selected>恶灵</option>' in legend_select(legend_set_page),
        "无效的传奇不会覆盖已保存的值，表单显示错误":
            after_bad_legend["legend"] == "恶灵" and "传奇选项无效" in bad_legend.get_data(as_text=True),
        "原来的传奇不在名单里：下拉框照样选中它，改别的项保存时不清空、不算改过传奇":
            '<option value="旧传奇名" selected>' in legend_select(old_legend_page)
            and (kept_legend["legend"], kept_legend["kills"], kept_legend["edited"]) == ("旧传奇名", 6, "kills"),
        "按某个传奇筛选时把这一局改成别的传奇：保存后回到全部传奇、展开这一局（不带页码）；没改传奇时筛选照旧":
            moved_legend == "幻象"
            and "legend" not in moved_args and "page" not in moved_args and moved_args.get("open") == [str(bare)]
            and stayed_args.get("legend") == ["旧传奇名"],
        "筛的传奇已经没有对局了：筛选框照样选中它（不显示成\"全部传奇\"），列表写没有符合条件的对局":
            '<option value="恶灵" selected>恶灵</option>' in filter_select(empty_filter_page)
            and "没有符合条件的对局" in empty_filter_page,
        "双击保存（第二次请求时传奇已经改好了）：也回到全部传奇、展开这一局":
            "legend" not in twice_args and twice_args.get("open") == [str(bare)],
        "传奇、地图、模式几个筛选叠着，改了哪几项就去掉哪几项、展开这一局（不带页码），没改的筛选留着":
            (both_args, map_args, mode_args) == ({"stats": ["1"], "open": [str(bare)]},
                                                 {"legend": ["幻象"], "open": [str(bare)]},
                                                 {"map": ["残月"], "open": [str(bare)]})
            and unknown_args == {"map": [panel_matches.UNKNOWN_MAP_FILTER], "open": [str(bare)]},
        "只看待确认、只看\"地图未知\"时改好一局：筛选留着，接着改下一局":
            todo_args == [{"review": ["1"], "legend": ["恶灵"], "open": [str(bare)]},
                          {"map": [panel_matches.UNKNOWN_MAP_FILTER], "open": [str(bare)]}],
        "修改表单记着打开时的传奇；没动传奇时不写，打开表单后记录程序才认出的传奇不会被\"未识别\"清掉":
            f'name="legend_was" value=""' in late_page
            and (late_row["legend"], late_row["kills"], late_row["edited"]) == ("恶灵", 9, "kills"),
        "改一局已经被删掉的：提示没有保存，不说\"已保存\"":
            "已经不在了" in gone_page and "已保存第 999999 号对局" not in gone_page,
        "传奇名单里有一项写坏了（没有中文名）：只跳过它，别的照样能选":
            sum(len(names) for _, names in broken_groups) == len(legends_cfg["legends"]) - 1
            and all("恶灵" not in names for _, names in broken_groups),
        "截图事先留好位置：<img> 上写着截图的宽高": 'width="160" height="90"' in shot_page,
        "字体让窗口直接用缓存，不用每打开一页都问一遍（不然文字会跳一下）": "max-age=31536000" in font_cache,
        "详情打开时，点别的局（展开别的局）详情收起": bool(other_links)
        and all("detail=" not in href for href, mid in other_links if int(mid) != normal),
        "待确认的局点开就全部展开（队友 + 修改表单），没有\"详情与修改\"按钮": "Mate" in review_page
        and f'id="upd-{review}"' in review_page and "detail-toggle" not in review_page,
        "只有经验值页的局：写明没有总结页、读不到队友": "这局没有总结页" in xp_page,
        "没有队友数据的局：写\"没有队友的数据\"": "没有队友的数据" in bare_page,
        "删除一局：它的队友一起删掉": gone == [],
    }


def kda_retry_checks():
    """原框置信度低时，只有不同缩放的高置信度一致读数才可用于队友卡片。"""
    from types import SimpleNamespace

    import game_lang
    import numpy as np
    import summary_page
    import teammates

    cfg = game_lang.load("summary.json", "zh-CN")
    cfg["teammates"]["offsets"] = {"right": cfg["teammates"]["offsets"]["right"]}
    img = np.zeros((1080, 1920, 3), dtype=np.uint8)
    width = cfg["fields"]["kda"]["roi"][2]

    def read(first, second=None):
        calls = []

        def engine(piece):
            calls.append(piece.shape[1])
            text, score = first if len(calls) == 1 else second
            return SimpleNamespace(txts=[text], scores=[score])

        def field(engine, img, name, *args, **kwargs):
            if name == "kda":
                return summary_page.read_field(engine, img, name, *args, **kwargs)
            return {"status": "not_found", "value": None}

        with (patch.object(teammates, "read_field", side_effect=field),
              patch.object(teammates, "read_name", return_value="TestMate"),
              patch.object(teammates, "read_player_id", return_value=None)):
            mate, = teammates.read_teammates(engine, img, cfg)
        return tuple(mate[k] for k in ("kills", "assists", "knockdowns")), calls

    low = ("3/3/3", 0.84131)
    high = ("3/3/3", 0.92892)
    empty = (None, None, None)
    return {
        "队友 KDA 同框换缩放再读，置信度达标且三项一致才采用":
            read(low, high) == ((3, 3, 3), [width * cfg["upscale"], width]),
        "队友 KDA 补读只有一项不一致也全部留空": read(low, ("3/3/8", 0.99))[0] == empty,
        "队友 KDA 两次读数一致但都低于阈值仍留空": read(low, low)[0] == empty,
        "队友 KDA 正常时只读一次": read(high) == ((3, 3, 3), [width * cfg["upscale"]]),
        "队友 KDA 原图格式不符时不换缩放猜数字": read(("3/33", 0.99)) == (empty, [width * cfg["upscale"]]),
    }


def calibration_checks():
    import game_lang
    import layout
    import numpy as np
    import teammates
    from ui_calibration.geometry import image_to_normalized, normalized_to_image
    from ui_calibration.models import CalibrationProfile, FieldCalibration
    from ui_calibration.resolver import official_summary_boxes, unmap_box, with_derived_teammates
    from ui_calibration.teammates_roi import TEAMMATE_FIELD_NAMES, derive_teammate_rois

    size = (2560, 1440)
    img = np.zeros((*size[::-1], 3), dtype=np.uint8)
    cfg = game_lang.load("summary.json", "zh-CN")
    own = {"kda": (997, 593, 240, 47), "damage": (997, 669, 240, 52), "survival_time": (997, 749, 240, 51),
           "revives": (997, 828, 240, 45), "respawns": (997, 907, 240, 45), "player_name": (997, 476, 296, 38)}
    exact = {"teammate_right_id": [1720, 1140, 420, 55], "teammate_left_damage": [284, 658, 218, 55]}
    overrides = {**own, **exact}
    boxes = derive_teammate_rois(overrides, size, cfg)
    calls = []

    def number(_engine, _img, name, _spec, _cfg, _save, *, pixel_roi, strict):
        calls.append((name, pixel_roi, strict))
        return {"status": "ok", "value": {"kda": (7, 1, 10), "damage": 2788, "survival_time": "6:40"}[name]}

    with (patch.object(layout, "game_aspect", return_value=4 / 3),
          patch.object(teammates, "read_field", side_effect=number),
          patch.object(teammates, "read_name", return_value="TestMate") as names,
          patch.object(teammates, "read_player_id", return_value="0" * 21) as ids):
        mates = teammates.read_teammates(None, img, cfg, mode="wildcard", roi_overrides=overrides)

    stretched_4k_own = {"kda": (1496, 856, 360, 68), "respawns": (1496, 1302, 360, 63)}
    stretched_4k_boxes = derive_teammate_rois(stretched_4k_own, (3840, 2160), cfg)
    custom_cfg = {**cfg, "teammates": {**cfg["teammates"], "player_id": {**cfg["teammates"]["player_id"],
                                                                         "roi": [736, 940, 300, 38]}}}
    custom_boxes = derive_teammate_rois(own, size, custom_cfg)

    def make_profile(pid, res, rois, transform):
        items = {name: FieldCalibration(name, image_to_normalized(roi, res), unmap_box(roi, transform),
                                        source="manual", verified=True)
                 for name, roi in rois.items()}
        return CalibrationProfile(pid, res, (0, 0, *res), items, "2026-12-25T00:00:00Z", "2026-12-25T00:00:00Z",
                                  verified=True)

    size_1080 = (1920, 1080)
    img_1080 = np.zeros((*size_1080[::-1], 3), dtype=np.uint8)
    transform_1080 = official_summary_boxes(size_1080, "zh-CN", cfg=cfg)["kda"]["base_transform"]
    full_1080 = {name: tuple(cfg["fields"][name]["roi"])
                 for name in ("kda", "damage", "survival_time", "revives", "respawns")}
    kda_width_stable = True
    for kda_w in (120, 240):
        edited_full = {**full_1080, "kda": (748, 404, kda_w, 42)}
        direct_1080 = derive_teammate_rois(edited_full, size_1080, cfg)
        partial_1080 = {"kda": (748, 404, kda_w, 42), "damage": full_1080["damage"]}
        derived_profile = with_derived_teammates(
            make_profile(f"kda-{kda_w}", size_1080, partial_1080, transform_1080), cfg, transform_1080)
        prof_left = tuple(round(v) for v in normalized_to_image(
            derived_profile.fields["teammate_left_damage"].normalized_roi, size_1080))
        prof_right = tuple(round(v) for v in normalized_to_image(
            derived_profile.fields["teammate_right_damage"].normalized_roi, size_1080))
        read_damage_boxes = []

        def capture_damage(_engine, _img, name, _spec, _cfg, _save, *, pixel_roi=None, strict=False):
            if name == "damage":
                read_damage_boxes.append(pixel_roi)
            return {"status": "ok", "value": (1, 0, 1) if name == "kda" else 500 if name == "damage" else None}

        with (patch.object(teammates, "read_field", side_effect=capture_damage),
              patch.object(teammates, "read_name", return_value="TestMate"),
              patch.object(teammates, "read_player_id", return_value=None)):
            teammates.read_teammates(None, img_1080, cfg, roi_overrides=partial_1080)
        expected_pair = ((218, 472, 180, 46), (1278, 472, 180, 46))
        kda_width_stable &= (
            (direct_1080["teammate_left_damage"], direct_1080["teammate_right_damage"]) == expected_pair
            and (prof_left, prof_right) == expected_pair
            and tuple(read_damage_boxes) == expected_pair
        )

    uw_size = (3440, 1440)
    uw_official = official_summary_boxes(uw_size, "zh-CN", cfg=cfg)
    uw_transform = uw_official["kda"]["base_transform"]
    uw_damage = uw_official["damage"]["pixel_roi"]
    uw_partial = {"damage": uw_damage}
    uw_direct = derive_teammate_rois(uw_partial, uw_size, cfg)
    uw_derived = with_derived_teammates(make_profile("uw-partial", uw_size, uw_partial, uw_transform), cfg, uw_transform)
    uw_prof_left = tuple(round(v) for v in normalized_to_image(
        uw_derived.fields["teammate_left_damage"].normalized_roi, uw_size))
    uw_prof_right = tuple(round(v) for v in normalized_to_image(
        uw_derived.fields["teammate_right_damage"].normalized_roi, uw_size))
    uw_dx_ok = (
        uw_direct["teammate_left_damage"][0] - uw_damage[0] == -707
        and uw_direct["teammate_right_damage"][0] - uw_damage[0] == 707
        and uw_prof_left[0] - uw_damage[0] == -707
        and uw_prof_right[0] - uw_damage[0] == 707
    )

    return {
        "左右卡片按中卡宽度平移，ID 按配置偏移与行距缩放，显式框优先":
            set(boxes) == set(TEAMMATE_FIELD_NAMES) and boxes["teammate_left_kda"] == (290, 593, 240, 47)
            and boxes["teammate_right_kda"] == (1704, 593, 240, 47)
            and boxes["teammate_left_id"] == (274, 1176, 400, 43)
            and boxes["teammate_right_id"] == tuple(exact["teammate_right_id"])
            and custom_boxes["teammate_left_id"][1] == boxes["teammate_left_id"][1] + round(18 * (314 / 279))
            and stretched_4k_boxes["teammate_left_id"] == (412, 1684, 600, 61)
            and stretched_4k_boxes["teammate_right_id"] == (2532, 1684, 600, 61),
        "裁掉越过有效画面左边的队友框":
            derive_teammate_rois(own, size, cfg, (300, 0, 2260, 1440))["teammate_left_kda"] == (300, 593, 230, 47),
        "外卡补读使用队友像素框且跳过最后两项":
            calls == [(name, boxes[f"teammate_{slot}_{name}"], True) for slot in ("left", "right")
                      for name in ("kda", "damage", "survival_time")]
            and [c.kwargs["pixel_roi"] for c in ids.call_args_list] ==
            [boxes["teammate_left_id"], boxes["teammate_right_id"]]
            and [c.kwargs["pixel_roi"] for c in names.call_args_list] ==
            [boxes["teammate_left_name"], boxes["teammate_right_name"]]
            and len(mates) == 2 and all(m["revives"] is m["respawns"] is None for m in mates),
        "1920x1080 单字段调整 kda 框宽不导致队友框水平漂移": kda_width_stable,
        "3440x1440 超宽屏缺省 kda 部分校准按居中高度缩放推导 ±707px 偏移": uw_dx_ok,
    }


def main():
    print("队友（总结页左右两张卡片）")
    ok = report(storage_checks())
    ok &= report(panel_checks())
    ok &= report(kda_retry_checks())
    ok &= report(calibration_checks())
    shots = screenshot_checks()
    if shots is None:
        print("  ⏭ 截图那几项跳过：找不到总结页截图（截图只在开发者电脑上，不在仓库里）")
    else:
        ok &= report(shots)
    patched = fallback_checks()
    if patched is None:
        print(f"  ⏭ 补全过的局那几项跳过：找不到 {STRETCHED.relative_to(SHOTS)}（截图只在开发者电脑上）")
    else:
        ok &= report(patched)
    return ok


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
