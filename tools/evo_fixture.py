# -*- coding: utf-8 -*-
"""验收库（`%TEMP%\\evo-audit`）造一遍、查一遍。

`tools/qt_audit.py` 抓九页的图、`tools/qt_complete.py` 数六本账，两个都吃这个文件夹。
以前它一直是「谁先跑谁造」：`qt_audit` 里那句 `if not (tmp / "evo.db").exists()` 造库，
`else` 那一支**每次**重造录像和反馈缓存。第 83 轮 00:13 那一趟以后库就残了 ——
`data/` 里只剩 6 个文件、`settings.json` 变 41 字节空壳、反馈 367 条变 8 条 ——
总账当场从「236 种活着 / 73 万 widget、六本账全 0」掉到「228 / 55.7 万、7 个类报没挂上」。
拿老代码跑一遍验证过是**一样的 228**，所以是夹具的账，不是代码的账。

这个脚本把它一次补齐，并且**能查**：

    python tools/evo_fixture.py --check      # 逐项报状态，有缺 exit 1（给 run_all / CI 用）
    python tools/evo_fixture.py --seed       # 缺什么补什么（已有的不覆盖）
    python tools/evo_fixture.py --seed --force   # 联网那两样（反馈 369 条、全服汇总）强制重下

九样东西，每样都是「少了以后审计会假报警」的那一种：

| 东西 | 谁吃它 | 少了以后 |
|---|---|---|
| `evo.db`（20 局、2 个账号、开箱 6 批、队友 76 条） | 九页 | 战绩页/总览页/开箱页全是空态 |
| `feedback_cache.json`（369 条） | 反馈页 | 反馈页 8 条，widget 数少 15 万 |
| `recordings/`（9 个整局 + 片段） | 录像页、**播放页 + 快速剪辑** | 第 8 本入口打不开，`qt_rec_edit` 6 个类没挂上 |
| `data/map_rotation.json` | 总览页轮换卡 | 那一格空着 |
| `data/global_stats.json`（295 KB） | 数据页雷达、全员页 | 雷达 `RadarLabel`、`Podium` 没挂上 |
| `settings.json`（18 项，含 3 条公告） | 公告中心、设置页 | `NoticeRow`、`MessageItem` 没挂上 |
| `data/messages.db`（4 条） | 消息页 | `MessageItem` 没挂上 |
| `data/esports.json` / `scrims.json` | 电竞页 | 主播名单没了 |
| `shots/` | 人看 | 没图可对 |

⚠ 段位列必须落在 `config/ranks.json` 的 `DIVISIONS`（`IV/III/II/I`）里：写 `"4"` 这种
数字 `ranks.score()` 回 None → 段位铭牌空着（第 42 类坑）。

⚠ 录像 sidecar 的 `highlight` 键是**片段**的标记不是整局的：`panel_recordings.load()`
里 `clip` = 「`highlights.is_clip(meta)` 且 `meta["highlight"]` 是字典」才置，
整局的 sidecar 上加了它反而变成片段、`edit_view` 回 None、剪辑面板不建（第 83 轮踩过）。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

# ⚠ 顺序反了会压住一个模块（2026-12-22 第 96 轮）。原来是「先把 tools/ 插到第 0 位、
# 再 import code_path」，而 `code_path` 只在「code/ 不在 sys.path 里」时才插 ——
# 当脚本跑的时候 `sys.path[0]` 已经是 tools/ 了、`code/` 在别的位置，那句 if 不成立，
# 于是 **tools/ 永远压在 code/ 上面**。`code/` 和 `tools/` 唯一的同名模块 `qt_shots`
# 就此被压住：`qt_settings.attach_shots()` 里 `import qt_shots` 拿到 `tools/qt_shots.py`
# （九页截图那个工具）而不是 `code/qt_shots.py`（设置页那块截图统计）→
# `AttributeError: module 'qt_shots' has no attribute 'attach_block'`。
# 改成：先 `code_path`（它管把 code/ 顶到最前），tools/ 只在真不在路径里的时候才加
import code_path  # noqa: E402,F401  仓库根进 sys.path、code/ 顶到最前

_TOOLS = str(Path(__file__).resolve().parent)
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)


def accept_dir(arg: str = "") -> Path:
    """验收库在哪儿（和 `qt_audit.py` 那一句同一个规矩）。"""
    raw = arg or os.environ.get("EVO_AUDIT_DIR") or f"{Path.home().resolve()}/AppData/Local/Temp/evo-audit"
    path = Path(raw)
    path.mkdir(parents=True, exist_ok=True)
    return path


#: settings.json：公告中心那三条 + 一批开关。**必须在 import 项目代码之前**把
#: `EVO_DATA_DIR` 设好（`paths.DATA_DIR` 是模块级常量，只读一次），所以 env 在 `main()` 里先设。
NOTICES = {
    "list": [
        {"id": "087-pool", "level": "important", "text": "Evo Pool 上线了：排位分曲线现在能看全服分布。",
         "link": "https://evotracker.cn/pool"},
        {"id": "087-scrims", "level": "info", "text": "训练赛积分表加了周总结。", "until": "2027-01-31"},
        {"id": "086-legacy", "level": "info", "text": "老版本的一条，已经标过看了。"},
    ]
}
#: `--force` 那趟连这些也一起洗掉：探针按录像那一栏按出来的（值长成 `行键=值` 那种形状，
#: 比如 `recording_source: "source=desktop"`），夹具的 `SETTINGS` 里没有 → 洗掉就是「没设过」
RESET_KEYS = ("recording_enabled", "recording_strategy", "recording_start", "recording_source",
              "recording_modes", "recording_mode", "recording_highlights", "recording_keep_rules",
              "recording_size", "recording_fps", "recording_quality", "recording_codec",
              "recording_kbps", "recording_audio_source", "recording_audio_device",
              "recording_mic", "recording_mic_device", "recording_mic_volume",
              "recording_limit_gb", "recording_dir")

SETTINGS = {
    "notice_center_log_seen": "0.8.6",   # ⚠ 要比 APP_VERSION 旧，公告中心才切日志那一栏
    "notice_changelog_seen": "0.8.7",
    "notice": NOTICES,
    "update_auto": True,                 # `notice_check.enabled()` 只认这一项
    "telemetry_consent": True,
    "telemetry_since": "2026-11-01 00:00:00",
    "show_maps": True,
    "sidebar_auto": True,
    "sidebar_auto_seconds": 3,
    "keep_shots": False,
    "follow_notify": False,
    # ⚠ 第 113 轮：电竞页「我关注的」那一块（`follows.KEY = "esports_follows"`）。
    # 三位都在下面那份主播名单里（douyu-1667826 / bilibili-500173 / twitch-31963），
    # 没有这一项时 `follows.ids()` 是空的 → `FollowSection.setVisible(False)`
    # 整块不显示，抓图上「我关注的」那一块永远只有一个标题
    "esports_follows": ["douyu-1667826", "bilibili-500173", "twitch-31963"],
    "esports_proxy_enabled": False,
    "update_dismissed": "",
    "channel": "cn",
    "sounds": False,
    "sound_pack": "default",
    "sound_volume": 60,
}


def write_json(path: Path, data) -> None:
    """写 JSON。⚠ 这个目录下原地 `write_text` 有时报 `PermissionError`（上一趟的进程还占着），
    写 `.tmp` 再 `os.replace` 换过去就没事。"""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def report(root: Path) -> list:
    """九样东西现在的样子。返回 `[(名字, 状态, 缺不缺)]`，缺的排最后。"""
    import sqlite3

    rows = []

    def add(name, note, missing):
        rows.append((name, note, bool(missing)))

    db = root / "evo.db"
    if db.is_file():
        conn = sqlite3.connect(str(db))
        conn.row_factory = sqlite3.Row
        try:
            tables = {one[0] for one in conn.execute("select name from sqlite_master where type='table'")}
            matches = conn.execute("select count(*) from matches").fetchone()[0] if "matches" in tables else 0
            divisions = [str(one[0]) for one in conn.execute("select distinct rank_division from matches")] \
                if "matches" in tables else []
            accounts = conn.execute("select count(*) from game_accounts").fetchone()[0] if "game_accounts" in tables else 0
            packs = conn.execute("select count(*) from pack_batches").fetchone()[0] if "pack_batches" in tables else 0
            bad = [d for d in divisions if d and d not in ("IV", "III", "II", "I")]
            add("evo.db", f"{matches} 局 / {accounts} 账号 / {packs} 批开箱"
                          + (f" / 段位 {divisions[:4]}" if divisions else "")
                          + (f"  ⚠ {len(bad)} 个不在 DIVISIONS 里" if bad else ""), matches < 1)
        finally:
            conn.close()
    else:
        add("evo.db", "没有", True)

    fb = root / "feedback_cache.json"
    if fb.is_file():
        try:
            posts = json.loads(fb.read_text(encoding="utf-8")).get("posts") or []
        except Exception:  # noqa: BLE001
            posts = []
        # ⚠ 「缺」只认 0 条：`qt_audit` 复用文件夹那一支自己会 `make_feedback` 写 8 条，
        #   阈值写 100 的话每趟审计完都报「缺 1 样」，那句话就没人在看了（8 条那个数照写在括号里）
        add("feedback_cache.json", f"{len(posts)} 条 / {fb.stat().st_size} B"
                                   + ("" if len(posts) >= 100 else "（`make_feedback` 那 8 条，偏少）"),
            len(posts) < 1)
    else:
        add("feedback_cache.json", "没有", True)

    rec = root / "recordings"
    mp4 = sorted(rec.rglob("*.mp4")) if rec.is_dir() else []
    js = sorted(rec.rglob("*.json")) if rec.is_dir() else []
    add("recordings/", f"{len(mp4)} 个 mp4 + {len(js)} 个 sidecar", len(mp4) < 3)

    rotation = root / "data" / "map_rotation.json"
    add("data/map_rotation.json", f"{rotation.stat().st_size} B" if rotation.is_file() else "没有",
        not rotation.is_file())

    stats = root / "data" / "global_stats.json"
    add("data/global_stats.json", f"{stats.stat().st_size} B" if stats.is_file() else "没有", not stats.is_file())

    for name in ("esports.json", "scrims.json", "scrims_weekly.json"):
        path = root / "data" / name
        add(f"data/{name}", f"{path.stat().st_size} B" if path.is_file() else "没有", not path.is_file())

    msgs = root / "data" / "messages.db"
    if msgs.is_file():
        import sqlite3 as s3

        conn = s3.connect(str(msgs))
        try:
            n = conn.execute("select count(*) from messages").fetchone()[0]
        except Exception:  # noqa: BLE001
            n = 0
        finally:
            conn.close()
        add("data/messages.db", f"{n} 条", n < 1)
    else:
        add("data/messages.db", "没有", True)

    settings = root / "settings.json"
    if settings.is_file():
        try:
            data = json.loads(settings.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            data = {}
        notices = len(((data.get("notice") or {}).get("list")) or [])
        # ⚠ 「缺」不看项数、看**那几样关键的在不在**（`seed()` 那一处的注释同一条）：
        # 22 项那份被冲成 1 项的时候 `len(data) < 5` 成立，可 `notice_center._first_time()`
        # 立刻又 `set_value` 写回一项 —— 项数一直是 1、`notices < 1` 也成立，
        # 两把尺子都会报「缺」，看着对；真正翻车的是**反过来的那一趟**：坏掉的那份
        # 少了 `telemetry_consent`，六维图整块走 locked，`qt_complete` 报 4 个孤儿
        needed = ("telemetry_consent", "update_auto", "show_maps", "sidebar_auto")
        missing = [k for k in needed if k not in data]
        add("settings.json", f"{len(data)} 项 / 公告 {notices} 条"
                             + (f"  ⚠ 缺 {missing}" if missing else ""),
            bool(notices < 1 or missing))
    else:
        add("settings.json", "没有", True)

    return rows


def seed(root: Path, force: bool = False) -> list:
    """缺什么补什么。返回动过的事。"""
    import qt_audit  # noqa: PLC0415  tools/ 在 sys.path 里

    done = []
    # 1) 库：有就不动（20 局那个是 `qt_audit.make_db` 造的）
    db = root / "evo.db"
    if not db.is_file():
        made = qt_audit.make_db(db)
        done.append(f"evo.db：{made['rows']} 局")
    # 2) 录像：没有才造（`make_recordings` 每次跑会重造，别老跑）
    rec = root / "recordings"
    if not (rec.is_dir() and any(rec.rglob("*.mp4"))):
        made = qt_audit.make_recordings(root)
        done.append(f"recordings/：{made['整局']} 整局 + {made['片段']} 片段")
    # 3) 反馈：能联网就下全的（369 条），下不动退回 qt_audit 那 8 条
    fb = root / "feedback_cache.json"
    posts = 0
    try:
        posts = json.loads(fb.read_text(encoding="utf-8")).get("posts") or [] if fb.is_file() else []
    except Exception:  # noqa: BLE001
        posts = []
    if force or len(posts) < 100:
        try:
            import feedback  # noqa: PLC0415

            got = feedback.posts(force=True)
            done.append(f"feedback_cache.json：联网下了 {len(got)} 条")
            posts = got
        except Exception as exc:  # noqa: BLE001  没网就退回 8 条那份
            made = qt_audit.make_feedback(fb)
            done.append(f"feedback_cache.json：{made['posts']} 条（联网没成：{type(exc).__name__}）")
    # 4) map_rotation.json：仓库那份是真的
    rotation = root / "data" / "map_rotation.json"
    if not rotation.is_file():
        src = code_path.ROOT / "data" / "map_rotation.json"
        if src.is_file():
            rotation.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, rotation)
            done.append(f"data/map_rotation.json：从仓库那份拷 {src.stat().st_size} B")
    # ⚠ `settings.json` 要排在联网那几样**前面**：`global_stats.allowed()` 就是
    # `telemetry.consent() is True`（读 `telemetry_consent`），settings 还没写就下 →
    # `fetch()` 直接回 `{"ok": False, "error": "没有开启匿名统计"}`，文件一个字节都没有
    # （实测「联网下了 0 B」，`--check` 报「没有」）。
    # 5) settings.json：18 项 + 3 条公告
    settings = root / "settings.json"
    try:
        current = json.loads(settings.read_text(encoding="utf-8")) if settings.is_file() else {}
    except Exception:  # noqa: BLE001
        current = {}
    # ⚠ ⚠ 第 85 轮：条件从「项数 < 5」改成「**那几样关键的在不在**」。原来那一条会被
    # 冲掉：`settings.json` 只剩一项 `{"notice_center_log_seen": "0.8.7"}`（22 项 → 1 项），
    # 而 `len(current) < 5` 成立、本该重灌 —— 可 `qt_complete` 那一趟里
    # `notice_center._first_time()` 又 `set_value(LOG_SEEN_KEY, …)` 写回去，
    # 项数一直是 1，`--check` 报「22 项」的那一份早没了。
    # 后果是 `telemetry_consent` 没了 → `global_stats.allowed()` 假 →
    # `radar.card()` 回 `{"state": "locked"}` → 六维图那张卡整块走 locked 那一支，
    # `RadarPlot.set_axes()` 一次都没调 → **`RadarLabel` 六个标签一个都没建**，
    # `qt_complete` 那本账里报成孤儿（同一条链还带塌 `ScheduleGrid` / `Podium` /
    # `NoticeRow` / `MessageItem`：`settings.json` 一坏，总览页的当前地图那颗按钮
    # `isVisible()` 就是 False，`sched_open` 发出去也不建对话框）
    needed = ("telemetry_consent", "notice", "update_auto", "show_maps", "sidebar_auto")
    # ⚠ `--force` 那趟**无条件重灌**：上面那个「关键的在不在」条件 `--force` 也走的话，
    # 一份被探针灌过、五样关键的都在的 settings.json 就永远洗不掉
    # `--force` 那趟无条件重灌
    if force or not all(key in current for key in needed if key != "notice") or \
            not ((current.get("notice") or {}).get("list")):
        # ⚠ 第 112 轮：值长成 `键=值` 那种形状的（`{"recording_source": "source=desktop"}`）
        # 是**探针按出来的**：`SettingRow` 把下拉的 `currentIndexChanged` 接到 `pressed`，
        # 发的是 `f"{key}=值"` 文本。壳里那一支修了（`_line()` 里 select 不再走 pressed），
        # 夹具这份 settings.json 得跟着洗一遍，不然量的一直是那份垃圾
        junk = {k for k in current if k in RESET_KEYS}
        merged = {**SETTINGS, **{k: v for k, v in current.items()
                                 if k not in ("notice", "notice_center_log_seen") and k not in junk}}
        merged["notice"] = NOTICES
        merged["notice_center_log_seen"] = SETTINGS["notice_center_log_seen"]
        write_json(settings, merged)
        done.append(f"settings.json：{len(merged)} 项 + 公告 3 条")
    # 6) 四份联网缓存：全服汇总、赛程、训练赛积分、每周总结。
    #    `global_stats.fetch()` 自己会写盘（295 KB）；**赛程那份不会** ——
    #    `esports_data.fetch()` 只 `return _fetch_routed(...)[0]`，写盘是 `_write_cache()`
    #    干的、由页面那条路调。光 `fetch()` 一次文件都不留（实测「联网下了 0 B」）。
    #    训练赛那两个走 `scrims_data.get(force=True, kind=…)`。
    for name, mod, call in (
        ("data/global_stats.json", "global_stats", lambda m: m.fetch()),
        ("data/scrims.json", "scrims_data", lambda m: m.get(force=True, kind="scrims")),
        ("data/scrims_weekly.json", "scrims_data", lambda m: m.get(force=True, kind="weekly")),
    ):
        path = root / "data" / Path(name).name
        if force or not path.is_file():
            try:
                import importlib  # noqa: PLC0415

                module = importlib.import_module(mod)
                call(module)
                size = path.stat().st_size if path.is_file() else 0
                done.append(f"{name}：联网下了 {size} B")
            except Exception as exc:  # noqa: BLE001
                done.append(f"{name}：没下成（{type(exc).__name__}）")
    stats = root / "data" / "esports.json"
    if force or not stats.is_file():
        try:
            import esports_data  # noqa: PLC0415
            import time  # noqa: PLC0415

            data, via = esports_data._fetch_routed()
            esports_data._write_cache(time.time(), data, via)
            done.append(f"data/esports.json：联网下了 {stats.stat().st_size} B（{via}）")
        except Exception as exc:  # noqa: BLE001
            done.append(f"data/esports.json：没下成（{type(exc).__name__}）—— 电竞页主播名单会空")
    # 7) messages.db：4 条
    import messages  # noqa: PLC0415

    if not (messages.recent()):
        made = 0
        for kind, title, body in (("notice", "新版本 0.8.7", "这次更新写了什么，点开看。"),
                                  ("live", "老搭档开播了", "正在打排位。"),
                                  ("update", "检查更新", "已经是最新版本。"),
                                  ("pc", "换了电脑", "数据文件夹搬到 D 盘了。")):
            if messages.add(kind, title, body) is not False:
                made += 1
        done.append(f"data/messages.db：{made} 条")
    (root / "shots").mkdir(parents=True, exist_ok=True)
    return done


def main(argv=None) -> bool:
    parser = argparse.ArgumentParser(description="验收库造一遍 / 查一遍")
    parser.add_argument("--dir", default="", help="验收库目录（缺省 %TEMP%\\evo-audit）")
    parser.add_argument("--check", action="store_true", help="只查不造，有缺 exit 1")
    parser.add_argument("--seed", action="store_true", help="缺什么补什么")
    parser.add_argument("--force", action="store_true", help="联网那两样强制重下")
    parser.add_argument("--json", action="store_true", help="机器读")
    args = parser.parse_args(argv)

    root = accept_dir(args.dir)
    # ⚠ 必须在 import 项目代码之前（`paths.DATA_DIR` 是模块级常量）
    os.environ["EVO_DATA_DIR"] = str(root)
    os.environ.setdefault("EVO_HOME", str(root))
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, str(code_path.ROOT / "code"))

    out = {"dir": str(root)}
    if args.seed:
        out["seeded"] = seed(root, args.force)
        for line in out["seeded"]:
            print(f"  + {line}")
        if not out["seeded"]:
            print("  一样都没动（九样都在）")
    rows = report(root)
    out["items"] = [{"name": name, "state": note, "missing": missing} for name, note, missing in rows]
    missing = [one for one in rows if one[2]]

    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print(f"验收库：{root}")
        for name, note, is_missing in rows:
            print(f"  {'✗' if is_missing else '✓'} {name}：{note}")
        print(f"  {len(rows) - len(missing)} / {len(rows)} 齐"
              + (f"，缺 {[one[0] for one in missing]}" if missing and not args.seed else ""))
        if args.seed and missing:
            print("  ⚠ 补完还缺：" + "、".join(one[0] for one in missing) + "（联网那两样可能没下成）")

    if args.check and missing and not args.seed:
        print("  → 跑 `python tools/evo_fixture.py --seed`")
        return False
    return not missing


if __name__ == "__main__":
    sys.exit(0 if main() else 1)