# -*- coding: utf-8 -*-
"""手跑 `tests/test_qt_*.py` 的时候也别弹浏览器（2026-12-19 第 63 轮）。

`tests/fake_game.py` 那圈闸管的是走 `run_all.py` 的所有组 —— `run_all.py:415` 的
`run_one` 本来就 `import fake_game`，所以 93 组一套全堵。

但那 23 个 `test_qt_*.py` 自己管临时目录（`_TMP = tempfile.mkdtemp(prefix="qt…")`）、
不 import `fake_game`，`python tests/test_qt_feedback.py` 手跑时没人堵。
维护者的任务栏上那排 `http://127.0.0.1:5000/recordings?v=777` 就是这么来的 ——
`tests/test_qt_matches.py` 的 `page_checks` 在**裸 `MatchesPage()`** 上测收藏那一路
（没有窗口、没接 `watch_video`），点「先看录像」走到 `qt_matches._watch_video` 的兜底
`webbrowser.open`。产品侧没毛病，窗口里 `qt_app._wire` 一定接了信号；
是测试没堵，跑几遍全套就攒几个标签页。

这一份只做一件事：堵 `webbrowser.open`，把网址记进 `BROWSER_OPENED`。
**零副作用** —— 不碰 `tempfile`、不碰 `EVO_DATA_DIR`、不 import 任何项目代码，
所以能安全插在那些文件「设好环境变量、还没 import 项目代码」的位置。

想数自己那一组弹了几次，看 `BROWSER_OPENED`。想临时用真的照样盖得住：
`mock.patch("evo_app.webbrowser.open")` 换的是同一个模块属性。
"""
import webbrowser

BROWSER_OPENED = []


def _open(url, *a, **k):
    BROWSER_OPENED.append(str(url))
    return True


webbrowser.open = _open