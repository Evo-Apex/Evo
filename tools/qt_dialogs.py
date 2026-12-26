"""壳里那些对话框逐个截一张真窗口图（第 108 轮）。

`qt_shots.py` 管九页、`qt_place.py` 管几何、`qt_squeeze.py` 量压着/溢出 ——
**对话框一个都不在里面**：它们不在 `_pages` 里，`show_page()` 走不到，
`qt_complete` 的孤儿扫描只看「类在不在窗口里」（看得见几个控件），
`qt_assets` 只看素材。于是「浅色主题下对话框的标题是白字白底」这种毛病
能一路活到抓图为止（第 108 轮一次抓出六个）。

    python tools/qt_dialogs.py                  # 14 个 → %TEMP%\\evo-dlg\\light
    python tools/qt_dialogs.py --theme dark     # 深色那套
    python tools/qt_dialogs.py --keys 云绑定 支持我

不点按钮、不抢鼠标、不 `SetForegroundWindow`：建一个真窗口（只为了 `paths` 那套），
对话框逐个 `show()` + `grab()`，`--theme` 决定窗口先贴哪一套。

⚠ `_Themed` 那些对话框的 `inherited()` 是**顺着父控件往上找**的，
  所以传 `parent=win`（真代码就是这么传）才认得出主题；`parent=None` 那三个
  （`qt_login.LoginDialog` / `qt_overview.RangePickDialog`）走 `qt_theme.current()` 那一档
⚠ 有些对话框要数据才画得全（`FinanceDialog.set_data()`、`ScheduleDialog` 要
  `map_rotation.schedule_view()` 那张表、`LoginDialog` 要 `cfg` 的六个键）——
  下面给的是够画的最小那张，不是线上那份
⚠ `sizeHint()` 小的那个是塌了（第 108 轮那个 200×415 的绑定微信），不是截错了
"""

from __future__ import annotations

import os
import sys
import time
import traceback

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "code"),
                os.path.join(os.path.dirname(os.path.abspath(__file__)))]

import code_path  # noqa: E402,F401  把 code/ 和仓库根塞进 sys.path

FINANCE = {"items": [{"no": 1, "at": "2026-12-08 10:00", "kind": "收款", "amount": "50.00", "note": "微信"}],
           "income": "1,395.81", "expense": "1,385.72", "updated": "2026-12-08", "level": 0.72,
           "deficit": False, "share": 0.7, "balance": "10.09", "state": "ready"}

LOGIN_CFG = {"name": "evo", "page": "https://evotracker.cn/login", "url": "https://evotracker.cn/login",
             "token": "", "domains": ["evotracker.cn"], "signals": ["evotracker_session"],
             "user_agent": "Evo"}

DIFF = {"videoconfig.txt": {"VideoConfig": {"mode": "独占全屏", "分辨率": "1920x1080"}},
        "settings.cfg": {"video_lastUserRequestedResolution_w": "1920"}}


def _schedule(now=None):
    """`map_rotation.schedule_view()` 那张表：三个模式各 20 张、每档 90 分钟，从四小时前起。"""
    import time as _t

    import map_rotation  # noqa: PLC0415
    cache = {"offset": 0.0, "schedule": {}}
    start = int(_t.time()) // 3600 * 3600 - 4 * 3600
    for key, maps in (("battle_pass", ["world_edge", "storm_point"]),
                      ("pubs", ["olympus", "world_edge", "storm_point"]),
                      ("triops", ["world_edge"])):
        cache["schedule"][key] = [{"map": m, "start": start + i * 5400, "end": start + (i + 1) * 5400}
                                  for i, m in enumerate(maps * 7)]
    return map_rotation.schedule_view(cache, now)


def build_all(win):
    """15 个：名字 → 建它的函数。数据都在 `_cloud.html` / `_finance.html` / `style_settings.css` 那几处。

    ⚠ 「公告中心」是第 110 轮补的第 15 个：它不挂在任何页面的按钮上（侧边栏那个铃铛、
    托盘菜单都能开），所以前 14 个那一版**从来没量过它** —— 量出来 `resize(820, 560)`
    对不上网页 `.dialog.nc-dialog` 的 `880×600`（`style_base.css:322`）。
    """
    import qt_cloud  # noqa: PLC0415
    import qt_notice  # noqa: PLC0415
    import qt_finance  # noqa: PLC0415
    import qt_launch  # noqa: PLC0415
    import qt_login  # noqa: PLC0415
    import qt_matches  # noqa: PLC0415
    import qt_messages  # noqa: PLC0415
    import qt_notices_small  # noqa: PLC0415
    import qt_overview  # noqa: PLC0415
    import qt_recommend  # noqa: PLC0415
    import qt_settings  # noqa: PLC0415

    def finance():
        dlg = qt_finance.FinanceDialog(parent=win, data=None)
        dlg.set_data(FINANCE)
        return dlg

    return [
        ("48小时时间表", lambda: qt_overview.ScheduleDialog(_schedule(), parent=win)),
        ("云绑定", lambda: qt_cloud.BindDialog(parent=win, view={"bound": False}, svg="")),
        ("云解绑", lambda: qt_cloud.UnbindDialog(parent=win)),
        ("分享战绩", lambda: qt_launch.ShareDialog(parent=win, items=[
            {"key": "总览", "on": True}, {"key": "战绩", "on": True}, {"key": "录像", "on": False},
            {"key": "数据", "on": True}, {"key": "开箱", "on": False}], nickname="Relogys")),
        ("取消收藏", lambda: qt_matches.UnfavDialog(video_id=123, parent=win)),
        ("启动项提示", lambda: qt_launch.TipDialog(parent=win)),
        ("登录", lambda: qt_login.LoginDialog(cfg=LOGIN_CFG, url=LOGIN_CFG["url"], token="", parent=win)),
        ("清空消息", lambda: qt_messages.ClearDialog(parent=win, count=7)),
        ("手机传文件", lambda: qt_notices_small.PhoneTransferDialog(
            parent=win, adapters=[], url="https://evotracker.cn/t/abc")),
        ("游戏设置方案确认", lambda: qt_notices_small.ApexConfigDialog(parent=win, diff=DIFF)),
        ("推荐主播", lambda: qt_recommend.RecommendDialog(parent=win, cfg={"on": True})),
        ("图片", lambda: qt_settings.ImageDialog(parent=win, kicker="微信", title="支持我", desc="扫码")),
        ("支持我", lambda: qt_settings.SupportDialog(parent=win)),
        ("财务明细", finance),
        ("公告中心", lambda: qt_notice.NoticeCenter(parent=win, data=qt_notice.view())),
    ]


def main(argv=None):
    import argparse  # noqa: PLC0415

    parser = argparse.ArgumentParser(description="对话框逐个截一张")
    parser.add_argument("--theme", default="light", choices=("dark", "light"))
    parser.add_argument("--db", default="")
    parser.add_argument("--out", default=os.path.expandvars(r"%TEMP%\evo-dlg"))
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=860)
    parser.add_argument("--keys", nargs="*", default=None, help="只截这几个（按名字）")
    args = parser.parse_args(argv)

    os.environ.pop("QT_QPA_PLATFORM", None)  # 真窗口：离屏那条路中文是豆腐
    sys.stdout.reconfigure(encoding="utf-8")

    import qt_app  # noqa: PLC0415
    import qt_audit  # noqa: PLC0415

    data = args.db and os.path.dirname(os.path.abspath(args.db)) or os.environ.get("EVO_DATA_DIR")
    if data and os.path.isdir(data):
        qt_audit.set_data_dir(data)
    db = args.db or os.path.join(data or os.path.expandvars(r"%LOCALAPPDATA%\Evo"), "evo.db")

    out = os.path.join(args.out, args.theme)
    os.makedirs(out, exist_ok=True)

    app, win = qt_app.build(["--db", db, "--theme", args.theme])
    win.resize(args.width, args.height)
    win.show()
    for _ in range(300):
        app.processEvents()
        time.sleep(0.003)

    made, bad = [], []
    for name, make in build_all(win):
        if args.keys and name not in args.keys:
            continue
        try:
            dlg = make()
            hint = dlg.sizeHint()
            dlg.show()
            for _ in range(80):
                app.processEvents()
                time.sleep(0.002)
            dlg.adjustSize()
            for _ in range(30):
                app.processEvents()
            # ⚠ 第 109 轮：宽度这一条按**真宽**判断，不按 `sizeHint()`。
            # 网页那边 `.dialog { width: min(520px, …) }` 是 CSS 写死的，壳里靠
            # `DIALOG_WIDTH` + `setMinimumWidth()`（第一次显示时摆上）—— 摆上以后
            # `sizeHint()` 还是那个按内容算的小数（「清空消息」178），真宽已经是 520 了
            wide = max(hint.width(), dlg.width(), dlg.minimumWidth())
            if wide < 240:
                print(f"⚠ {name} 只有 {wide}×{dlg.height()}（塌了）")
            pm = dlg.grab()
            pm.save(os.path.join(out, name + ".png"))
            print(f"  {name:<16} {pm.width()}×{pm.height()}   → {os.path.join(out, name + '.png')}")
            made.append(name)
            dlg.close()
            for _ in range(6):
                app.processEvents()
        except Exception:  # noqa: BLE001  一个画不出来别把后面十三个带走
            print(f"  ❌ {name}：\n{traceback.format_exc(limit=4)}")
            bad.append(name)
    win.close()
    print(f"\n{len(made)} 张" + (f"、{len(bad)} 个炸了：{'、'.join(bad)}" if bad else "") + f" → {out}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())