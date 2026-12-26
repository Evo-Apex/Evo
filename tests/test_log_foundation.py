"""日志底座：三档级别落盘、子进程日志转发、启动环境指纹、写盘限频与新旧格式双兼容。"""

from datetime import datetime
import io
import logging
from pathlib import Path
from queue import Queue
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest import mock

from _bootstrap import CODE, TOOLS, ensure_path

ensure_path(CODE, TOOLS)

import fake_game  # noqa: F401 先切到临时数据目录避免碰正式配置

import evo_app
import fetch_logs
import live_collect
import log_export
import pack_watcher
import system_load
import tester_answers


class _FakeProc:
    def is_alive(self):
        return False


class LogFoundationTest(unittest.TestCase):
    def test_formatter_levels_and_warn_glyph_stripping(self):
        buf = io.StringIO()
        seen_raw_levelnames = []
        logger = logging.getLogger("evo.test.foundation")
        logger.setLevel(logging.INFO)
        logger.propagate = False
        stream_handler = logging.StreamHandler(buf)
        stream_handler.setFormatter(evo_app._EvoFormatter())
        spy_handler = logging.Handler()
        spy_handler.emit = lambda r: seen_raw_levelnames.append(r.levelname)
        logger.addHandler(stream_handler)
        logger.addHandler(spy_handler)
        try:
            emit = evo_app._make_log(logger)
            emit("启动完成")
            emit("[08:02:15] ⚠ 已经 2 分钟没截到新画面")
            emit("⚠ 缺少参照图")
            emit("收尾出错\nTraceback (most recent call last):\n  RuntimeError: boom")
        finally:
            logger.removeHandler(stream_handler)
            logger.removeHandler(spy_handler)

        lines = buf.getvalue().splitlines()
        self.assertEqual(seen_raw_levelnames, ["INFO", "WARNING", "WARNING", "ERROR"])
        self.assertIn("[INFO] 启动完成", lines[0])
        self.assertIn("[WARN] [08:02:15] 已经 2 分钟没截到新画面", lines[1])
        self.assertNotIn("⚠", lines[1])
        self.assertIn("[WARN] 缺少参照图", lines[2])
        self.assertNotIn("⚠", lines[2])
        self.assertIn("[ERROR] 收尾出错", lines[3])

    def test_collect_and_window_child_logger_forwarding(self):
        records = []
        logger = logging.getLogger("evo.test.child")
        logger.setLevel(logging.INFO)
        logger.propagate = False
        catcher = logging.Handler()
        catcher.emit = lambda r: records.append((r.levelno, r.getMessage()))
        logger.addHandler(catcher)
        try:
            emit = evo_app._make_log(logger)
            q = Queue()
            with mock.patch("live_collect.collect", side_effect=lambda **_: logging.getLogger("evo").warning("子进程告警")):
                evo_app.collect_process(None, q)
            rec = evo_app.Recorder(emit)
            rec._read(_FakeProc(), q, {"saved": 0})
            self.assertIn((logging.WARNING, "子进程告警"), records)

            # 窗口以前是子进程：它的日志要过队列、由 _watch_window 转发进文件。同进程以后
            # 窗口的日志直接进 evo logger（转发那半还是 collect 子进程在用），这里验的是
            # 开窗时报给托盘、关窗时报回来，以及窗口打不开时退回浏览器。
            import qt_shell

            closed = []
            written = []  # _write_log 见到没有 _emit_level 的回调就原样单参调用，正好收文本
            panel = evo_app.PanelServer(written.append, on_window_closed=lambda: closed.append(True))
            with mock.patch.object(panel, "_start_server", return_value="http://127.0.0.1:5000/"), \
                 mock.patch.object(qt_shell, "open_window",
                                   side_effect=lambda url=None, on_closed=None: on_closed()), \
                 mock.patch("evo_app.webbrowser.open") as open_browser:
                self.assertEqual(panel.open(), "http://127.0.0.1:5000/")
            self.assertEqual(closed, [True])  # 窗口线程报「用户关掉了」，Evo 还在托盘里
            open_browser.assert_not_called()  # 没出错就别去开浏览器

            # 已经开着：只调到前面，不再开第二个
            with mock.patch.object(panel, "_start_server", return_value="http://127.0.0.1:5000/"), \
                 mock.patch.object(qt_shell, "is_open", return_value=True), \
                 mock.patch.object(qt_shell, "focus_window", return_value=True) as focus, \
                 mock.patch.object(qt_shell, "open_window") as again, \
                 mock.patch("evo_app.webbrowser.open") as open_browser2:
                panel.open()
            focus.assert_called_once()
            again.assert_not_called()
            open_browser2.assert_not_called()

            # 窗口建不起来：记日志 + 用浏览器打开，别把玩家关在门外
            with mock.patch.object(panel, "_start_server", return_value="http://127.0.0.1:5000/"), \
                 mock.patch.object(qt_shell, "open_window", side_effect=RuntimeError("窗口炸了")), \
                 mock.patch("evo_app.webbrowser.open") as open_browser3:
                panel.open()
            open_browser3.assert_called_once_with("http://127.0.0.1:5000/")
            self.assertTrue(any("窗口炸了" in text for text in written), written)

            panel.close()
        finally:
            logger.removeHandler(catcher)

    def test_startup_env_summary_and_system_load_warn(self):
        summary = evo_app._startup_env_summary()
        self.assertTrue(summary.startswith("环境："))
        self.assertIn("截屏 ", summary)
        self.assertIn("录像 ", summary)
        self.assertIn("语言 ", summary)
        self.assertIn("比例 ", summary)

        caught = []
        evo_logger = logging.getLogger("evo")
        old_level = evo_logger.level
        evo_logger.setLevel(logging.INFO)
        handler = logging.Handler()
        handler.emit = lambda r: caught.append((r.levelno, r.getMessage()))
        evo_logger.addHandler(handler)
        try:
            bad = system_load.Watch(root=2, snap=lambda: (_ for _ in ()).throw(OSError("pdh-fail")),
                                    gpu=SimpleNamespace(read=lambda: None, close=lambda: None))
            self.assertEqual(bad.text(), "")
            self.assertTrue(bad.broken)
            self.assertEqual(bad.text(), "")
        finally:
            evo_logger.removeHandler(handler)
            evo_logger.setLevel(old_level)
        warns = [m for lvl, m in caught if lvl == logging.WARNING and "电脑负担监控出错" in m]
        self.assertEqual(len(warns), 1)
        self.assertIn("pdh-fail", warns[0])

    def test_shot_errors_rate_limit(self):
        now = [100.0]
        lines = []
        guard = live_collect.ShotErrors(lines.append, clock=lambda: now[0], repeat_seconds=60)
        with TemporaryDirectory() as tmp:
            # 模拟 Windows 逐帧不同文件名触发 PermissionError 确认仍按错误类别聚合限频且不撑爆缓存
            def fail_encode(_ext, _frame):
                class _Buf:
                    def tofile(self, target_path):
                        raise PermissionError(13, "Permission denied", str(target_path))

                return True, _Buf()

            with mock.patch.object(live_collect.cv2, "imencode", side_effect=fail_encode):
                for i in range(5):
                    target = Path(tmp) / f"xp_08000{i}_still.png"
                    self.assertFalse(live_collect._shot(target, None, lines.append, guard))
                self.assertEqual(len(lines), 1)
                self.assertEqual(len(guard.seen), 1)
                self.assertIn("截图没存下", lines[0])
                now[0] += 61.0
                target = Path(tmp) / "xp_080102_still.png"
                self.assertFalse(live_collect._shot(target, None, lines.append, guard))
        self.assertEqual(len(lines), 2)
        self.assertEqual(len(guard.seen), 1)
        self.assertIn("又出现 4 次", lines[1])

    def test_parsers_compat_with_level_tags_and_packs_levels(self):
        raw_tagged = (
            "2026-12-17 08:00:00 [INFO] [08:00:00] 进入大厅\n"
            "2026-12-17 08:00:01 [INFO] 提示音：对局结束\n"
            "2026-12-17 08:00:02 [INFO] [08:00:00] 第 1 局（编号 1）\n"
            "2026-12-17 08:00:05 [INFO] [08:00:00] 提示音：总结页读完了\n"
            "2026-12-17 08:00:06 [INFO] 试录结果：OBS · 成功 · 5.0 秒\n"
            "2026-12-17 08:00:07 [WARN] [08:00:07] 已经 2 分钟没截到新画面\n"
        )
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            log_path = root / "evo.log"
            for content in (raw_tagged, log_export.newest_first(raw_tagged)):
                log_path.write_text(content, encoding="utf-8")
                trials = []
                start, end = fetch_logs.time_range(log_path, trials)
                self.assertEqual((start, end), ("2026-12-17 08:00:00", "2026-12-17 08:00:07"))
                self.assertEqual(trials, ["2026-12-17 08:00:06 试录结果：OBS · 成功 · 5.0 秒"])
                speed = subprocess.check_output(
                    [sys.executable, str(TOOLS / "log_speed.py"), str(log_path)], encoding="utf-8"
                )
                self.assertIn("中位 3 秒", speed)
                self.assertIn("中位 4 秒", speed)
            log_path.write_text(raw_tagged, encoding="utf-8")
            events = tester_answers.log_events(root, datetime(2026, 12, 17, 7, 59, 0), datetime(2026, 12, 17, 8, 5, 0))
            self.assertEqual(events, [(datetime(2026, 12, 17, 8, 0, 0), "lobby")])

            pack_path = root / "packs.log"
            ts = datetime(2026, 12, 17, 9, 0, 0, 123000)
            pack_watcher._append_pack_log(pack_path, ts, "开箱计数器已启动")
            pack_watcher._append_pack_log(pack_path, ts, "待核对：稀有", level="WARN")
            pack_watcher._append_pack_log(pack_path, ts, "保存开箱记录失败：locked", level="ERROR")
            pack_text = pack_path.read_text(encoding="utf-8")
            self.assertIn("2026-12-17 09:00:00.123 [INFO] 开箱计数器已启动", pack_text)
            self.assertIn("2026-12-17 09:00:00.123 [WARN] 待核对：稀有", pack_text)
            self.assertIn("2026-12-17 09:00:00.123 [ERROR] 保存开箱记录失败：locked", pack_text)


def main():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(LogFoundationTest)
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    unittest.main()
