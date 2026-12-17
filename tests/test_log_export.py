"""导出文本按整条记录倒序，保留毫秒、崩溃栈和分析工具需要的写入顺序。"""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from _bootstrap import CODE, TOOLS, ensure_path

ensure_path(CODE)
import log_export


class ExportTest(unittest.TestCase):
    def test_traceback_and_day_break(self):
        trace = ('Traceback (most recent call last):\r\n  File "app.py", line 3\r\n'
                 '    raise ValueError()\r\nValueError: failed')
        raw = ("2026-12-16 23:59:59 旧消息\r\n"
               f"2026-12-17 00:00:00 发生错误\r\n{trace}\r\n"
               "2026-12-17 00:00:00 重试")
        self.assertEqual(log_export.newest_first(raw),
                         "2026-12-17 00:00:00  │  重试\r\n"
                         f"2026-12-17 00:00:00  │  发生错误\r\n{trace}\r\n\r\n"
                         "2026-12-16 23:59:59  │  旧消息")

    def test_pack_milliseconds_and_clock_change(self):
        raw = ("\ufeff2026-12-17 10:01:00.100 选择页\n"
               "2026-12-17 10:01:00.105 开箱\n"
               "2026-12-17 10:00:59.998 已记账\n")
        expected = ("\ufeff2026-12-17 10:00:59.998  │  已记账\n"
                    "2026-12-17 10:01:00.105  │  开箱\n"
                    "2026-12-17 10:01:00.100  │  选择页\n")
        self.assertEqual(log_export.newest_first(raw), expected)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "packs.log.1"
            for text in (raw, expected):
                path.write_bytes(text.encode())
                self.assertEqual(list(log_export.chronological_entries(path)), [
                    ("2026-12-17 10:01:00.100", "选择页"), ("2026-12-17 10:01:00.105", "开箱"),
                    ("2026-12-17 10:00:59.998", "已记账")])

    def test_native_crash_and_partial_start(self):
        for label in ("Fatal Python error: Aborted", "Windows fatal exception: access violation"):
            trace = f'{label}\n\nCurrent thread 0x123:\n  File "main.py", line 5'
            raw = f"一段续行\r\n2026-12-17 10:00:00 运行中\r\n{trace}\n"
            expected = f"{trace}\r\n2026-12-17 10:00:00  │  运行中\r\n一段续行\r\n"
            self.assertEqual(log_export.newest_first(raw), expected)

    def test_log_speed(self):
        raw = ("2026-12-17 08:00:01 提示音：对局结束\n"
               "2026-12-17 08:00:02 [08:00:00] 第 1 局（编号 1）\n"
               "2026-12-17 08:00:05 [08:00:00] 提示音：总结页读完了\n")
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "evo.log"
            reports = []
            for text in (raw, log_export.newest_first(raw)):
                path.write_bytes(text.encode())
                reports.append(subprocess.check_output(
                    [sys.executable, str(TOOLS / "log_speed.py"), str(path)], encoding="utf-8"))
            self.assertEqual(reports[0], reports[1])
            self.assertIn("中位 3 秒", reports[1])
            self.assertIn("中位 4 秒", reports[1])

    def test_untimed_text(self):
        for raw in ("", "普通文本\n  保留缩进\n", "时间在正文 2026-12-17 10:00:00 不切开", "\ufeff\n"):
            self.assertEqual(log_export.newest_first(raw), raw)


def main():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ExportTest)
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    unittest.main()
