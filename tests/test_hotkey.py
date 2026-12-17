"""打开 Evo 的全局快捷键（code/hotkey.py；2026-12-08 用户要的：打游戏时按一个键把面板叫出来）。

用 Windows 自己的 RegisterHotKey / UnregisterHotKey（不是键盘钩子，见 hotkey.py 开头的说明）：
- 写法：'Ctrl+Alt+E' 解析成修饰键 + VK，显示时统一写成 Ctrl+Alt+E；大小写、空格、全角＋都认；字母、数字、
  F1–F24、几个常用的名字键（Space、Tab、Enter、Esc、Insert、Delete、Home、End、PageUp、PageDown、方向键）
- 写法不对时给一句人话：只有一个键、没有 Ctrl/Alt/Win、修饰键写错、主键不支持、空字符串
- 真的注册：注册上了能按（给自己的消息窗口发一条 WM_HOTKEY，不模拟真的按键输入）；同一个组合键再注册一次
  失败（错误码 1409），原因写成"这个组合键已经被别的软件占用了"；注销以后又能注册上
- 消息线程：要做的动作出错不能把消息线程弄死；start 两次只注册一次；stop 可以重复调、没 start 也能调；
  start 后立刻 stop 不挂起也不泄漏快捷键
- evo_app 真实入口契约：默认关闭（""）、EVO_HOTKEY="" 显式覆盖 settings.json 关闭、open_hotkey="Ctrl+Alt+E" 开启、
  非阻塞防重入派发、wait 超时不误弹失败通知，配合 Hotkey + PanelServer.open(window=False) 拉起真实面板服务并干净退出

运行：python tests/test_hotkey.py
"""

import os
import threading
import time
from urllib.request import urlopen

from fake_game import report

import app_settings  # noqa: E402
import evo_app  # noqa: E402
import hotkey  # noqa: E402


def parse_checks():
    out = {}
    out["默认快捷键是 Ctrl+Alt+E；写法规整成 Ctrl+Alt+E（大小写、空格、全角＋都认，修饰键顺序固定）"] = (
        hotkey.DEFAULT_COMBO == "Ctrl+Alt+E"
        and hotkey.normalize(hotkey.DEFAULT_COMBO) == "Ctrl+Alt+E"
        and hotkey.normalize("ctrl + alt + e") == "Ctrl+Alt+E"
        and hotkey.normalize("CTRL＋ALT＋E") == "Ctrl+Alt+E"
        and hotkey.normalize("Alt+Ctrl+E") == "Ctrl+Alt+E"
        and hotkey.normalize("Shift+Win+f1") == "Shift+Win+F1"
        and hotkey.normalize("Win+Alt+Tab") == "Alt+Win+Tab"
    )
    out["字母、数字、F1–F24、几个名字键都认得（VK 对得上）"] = (
        hotkey.parse("Ctrl+Alt+E") == (hotkey.MOD_CONTROL | hotkey.MOD_ALT, 0x45)
        and hotkey.parse("Ctrl+Shift+5") == (hotkey.MOD_CONTROL | hotkey.MOD_SHIFT, 0x35)
        and hotkey.parse("Ctrl+F1")[1] == 0x70 and hotkey.parse("Ctrl+F12")[1] == 0x7B
        and hotkey.parse("Alt+F24")[1] == 0x87
        and hotkey.parse("Ctrl+Alt+Space")[1] == 0x20
        and hotkey.normalize("Ctrl+Alt+Space") == "Ctrl+Alt+Space"
        and hotkey.normalize("ctrl+alt+enter") == "Ctrl+Alt+Enter"
        and hotkey.normalize("Ctrl+Alt+PageUp") == "Ctrl+Alt+PageUp"
    )

    def bad(combo):
        try:
            hotkey.normalize(combo)
        except hotkey.HotkeyError as e:
            return str(e)
        return None

    single, no_mod, unknown_mod, unknown_key, empty = (
        bad("E"), bad("Shift+E"), bad("Hyper+E"), bad("Ctrl+Alt+中文"), bad("")
    )
    out[
        f"写法不对时给一句人话，不抛别的异常：只有一个键（{single}）；没有 Ctrl/Alt/Win（{no_mod}）；"
        f"修饰键不认识（{unknown_mod}）；主键不支持（{unknown_key}）；空的（{empty}）"
    ] = (
        all(isinstance(x, str) and 0 < len(x) < 120 and "\n" not in x
            for x in (single, no_mod, unknown_mod, unknown_key, empty))
        and "Ctrl" in no_mod and "Alt" in no_mod and "Hyper" in unknown_mod
        and "F1–F24" in unknown_key and "Ctrl" in single
    )
    out["Ctrl+Shift+F1 这种（有 Ctrl）算合法；Ctrl+F25 不支持（只有 F1–F24）"] = (
        hotkey.normalize("Ctrl+Shift+F1") == "Ctrl+Shift+F1" and bad("Ctrl+F25") is not None
    )
    return out


def pick_test_combo():
    """优先用默认组合键；若本机已被别的软件占着，就换一个测试用组合键，确保真实 Win32 注册契约能跑通。"""
    candidates = (hotkey.DEFAULT_COMBO, "Ctrl+Alt+Shift+F24", "Ctrl+Alt+Shift+F23", "Ctrl+Shift+F22")
    for combo in candidates:
        probe = hotkey.Hotkey(combo, lambda: None)
        probe.start()
        ok = probe.wait(5)
        err = probe.error
        probe.stop()
        if ok:
            if combo != hotkey.DEFAULT_COMBO:
                print(f"  （本机 {hotkey.DEFAULT_COMBO} 已被别的软件占用，改用 {combo} 验证真实注册）")
            return combo
        if err != "这个组合键已经被别的软件占用了":
            break
    return hotkey.DEFAULT_COMBO


def register_checks(combo):
    """真的问 Windows 注册：注册上了能按；同一个键再注册一次失败；注销以后又能注册上。"""
    out = {}
    fired, said = [], []
    key = hotkey.Hotkey(combo, lambda: fired.append(time.time()), log=said.append)
    key.start()
    ok = key.wait(5)
    out[f"真的注册 {combo}：注册上了，叫法中写着 {key.text}"] = ok and key.text == combo and key.error is None
    if ok:
        out["按下去会调用要做的那个动作（给自己的消息窗口发 WM_HOTKEY，不模拟真的按键）"] = (
            key.press() and len(fired) == 1
        )
        other = hotkey.Hotkey(combo, lambda: None)
        other.start()
        out["同一个组合键被别的软件占着时注册不上，原因写'这个组合键已经被别的软件占用了'"] = (
            other.wait(5) is False and other.error == "这个组合键已经被别的软件占用了"
        )
        other.stop()
        key.stop()
        back = hotkey.Hotkey(combo, lambda: None)
        back.start()
        out["退出时注销了：注销以后这个组合键又能注册上（不会一直占着）"] = back.wait(5) is True
        back.stop()
        out["注册成功 / 失败都只留一句人话（不留 traceback），stop 之后线程退出了"] = (
            "\n" not in (key.error or "") and key.handle is None
            and key._thread is not None and not key._thread.is_alive()
        )
    else:
        for name in (
            "按下去会调用要做的那个动作（给自己的消息窗口发 WM_HOTKEY，不模拟真的按键）",
            "同一个组合键被别的软件占着时注册不上，原因写'这个组合键已经被别的软件占用了'",
            "退出时注销了：注销以后这个组合键又能注册上（不会一直占着）",
        ):
            out[name] = False
        print(f"  （这个组合键在这台电脑上注册不上：{key.error}）")
    return out


def fallback_checks(combo):
    """写法不对 / 要做的动作出错时不抛异常：error 一句人话，Evo 照常能用（双击图标还能打开面板）。"""
    out = {}
    bad = hotkey.Hotkey("Hyper+E", lambda: None)
    bad.start()
    out[f"写法不对（Hyper+E）不抛异常：wait 回 False，error 是一句人话（{bad.error}）"] = (
        bad.wait(2) is False and isinstance(bad.error, str) and "Hyper" in bad.error
    )
    bad.stop()
    empty = hotkey.Hotkey("", lambda: None)
    empty.start()
    out["没写快捷键也不抛异常"] = empty.wait(2) is False and isinstance(empty.error, str) and bool(empty.error)
    empty.stop()

    hits, said = [], []

    def boom():
        hits.append(1)
        raise RuntimeError("打不开窗口")

    key = hotkey.Hotkey(combo, boom, log=said.append)
    key.start()
    if key.wait(5):
        key.press()
        again = key.press()
        out["按下要做的动作出错只记一行日志，消息线程照旧活着（再按还有反应）"] = (
            again and len(hits) == 2 and any("打不开窗口" in x for x in said)
        )
    else:
        out["按下要做的动作出错只记一行日志，消息线程照旧活着（再按还有反应）"] = False
        print(f"  （这个组合键在这台电脑上注册不上，跳过「动作出错」那一项：{key.error}）")
    key.stop()
    return out


def life_checks(combo):
    """启停：start 两次不会注册两遍；stop 能重复调；没 start 就 stop 也不出错；刚 start 就 stop 不挂起也不占着键。"""
    out = {}
    key = hotkey.Hotkey(combo, lambda: None)
    key.start()
    key.start()
    ok = key.wait(5)
    key.stop()
    key.stop()
    out["start 调两次只注册一次、stop 能重复调（handle 都清掉了）"] = ok and key.handle is None
    idle = hotkey.Hotkey(combo, lambda: None)
    idle.stop()
    out["没 start 就 stop 也不出错"] = idle.handle is None and idle.error is None

    race = hotkey.Hotkey(combo, lambda: None)
    race.start()
    race.stop()
    rebind = hotkey.Hotkey(combo, lambda: None)
    rebind.start()
    rebind_ok = rebind.wait(5)
    rebind.stop()
    out["start 后立刻 stop 不卡线程且不泄漏快捷键（可立即重新注册）"] = (
        race.handle is None
        and (race._thread is None or not race._thread.is_alive())
        and rebind_ok is True
    )
    return out


def combo_env_and_panel_checks(combo):
    """真实入口契约：默认关闭、EVO_HOTKEY="" 覆盖关闭、显式开启、非阻塞派发、wait 超时不误报、PanelServer 唤醒。"""
    out = {}
    real_env = os.environ.pop(evo_app.HOTKEY_ENV, None)
    real_set = app_settings.get(evo_app.HOTKEY_SETTING)
    panel = None
    key = None
    release_action = threading.Event()
    try:
        app_settings.set_value(evo_app.HOTKEY_SETTING, None)
        out["默认未配置时关闭快捷键（返回空串）且托盘菜单保持打开 Evo"] = (
            evo_app.hotkey_combo() == "" and evo_app._panel_menu_text(None) == "打开 Evo"
        )
        app_settings.set_value(evo_app.HOTKEY_SETTING, "Ctrl+Alt+E")
        out["settings.json 设 open_hotkey='Ctrl+Alt+E' 可显式开启"] = evo_app.hotkey_combo() == "Ctrl+Alt+E"
        app_settings.set_value(evo_app.HOTKEY_SETTING, "Ctrl+Shift+F1")
        out["settings.json 的 open_hotkey 能换成别的组合键"] = evo_app.hotkey_combo() == "Ctrl+Shift+F1"
        os.environ[evo_app.HOTKEY_ENV] = ""
        out["EVO_HOTKEY='' 显式置空可关闭快捷键，覆盖非空的 open_hotkey"] = evo_app.hotkey_combo() == ""
        os.environ[evo_app.HOTKEY_ENV] = "   "
        out["EVO_HOTKEY 为空白也显式关闭快捷键"] = evo_app.hotkey_combo() == ""
        os.environ[evo_app.HOTKEY_ENV] = "Alt+Win+E"
        out["环境变量 EVO_HOTKEY 非空时优先于 settings.json"] = evo_app.hotkey_combo() == "Alt+Win+E"
        os.environ.pop(evo_app.HOTKEY_ENV, None)
        app_settings.set_value(evo_app.HOTKEY_SETTING, 123)
        out["settings.json 里写坏了（不是字符串）时关闭快捷键"] = evo_app.hotkey_combo() == ""

        # 非阻塞与防重入契约：on_press 阻塞时不卡住 Win32 消息循环和 stop()，连按合并且不堆积线程
        entered = threading.Event()
        second_done = threading.Event()
        calls = []
        async_logs = []

        def slow_show():
            calls.append(threading.get_ident())
            entered.set()
            if len(calls) == 1:
                release_action.wait(timeout=3)
            else:
                second_done.set()

        async_key = hotkey.Hotkey(
            combo,
            evo_app._async_hotkey_action(slow_show, log=async_logs.append),
            log=async_logs.append,
        )
        async_key.start()
        async_ready = async_key.wait(5)
        press1 = async_ready and async_key.press(wait=2.0)
        got_first = entered.wait(timeout=2)
        press2 = async_ready and async_key.press(wait=1.0)
        press3 = async_ready and async_key.press(wait=1.0)
        t_stop0 = time.monotonic()
        async_key.stop()
        stop_elapsed = time.monotonic() - t_stop0
        release_action.set()
        got_second = second_done.wait(timeout=2)
        out["按下后异步派发不阻塞 Win32 消息循环与 stop()，连按合并防重入"] = (
            async_ready
            and press1
            and got_first
            and press2
            and press3
            and stop_elapsed < 1.0
            and got_second
            and len(calls) == 2
            and async_key.handle is None
        )

        # wait 超时仍在启动时只写日志不误弹托盘通知，明确失败才弹通知
        class _PendingKey:
            text = "Ctrl+Alt+E"
            error = None

            def wait(self, _timeout):
                return False

        class _FailedKey:
            text = "Ctrl+Alt+E"
            error = "这个组合键已经被别的软件占用了"

            def wait(self, _timeout):
                return False

        timeout_logs, timeout_notes, timeout_menus = [], [], []
        evo_app._wait_and_report_hotkey(
            _PendingKey(),
            3,
            timeout_logs.append,
            lambda b, t: timeout_notes.append((b, t)),
            lambda: timeout_menus.append(True),
            threading.Event(),
        )
        fail_logs, fail_notes, fail_menus = [], [], []
        evo_app._wait_and_report_hotkey(
            _FailedKey(),
            3,
            fail_logs.append,
            lambda b, t: fail_notes.append((b, t)),
            lambda: fail_menus.append(True),
            threading.Event(),
        )
        out["wait 超时仍在启动时只记日志不误弹通知，明确失败才弹通知并更新菜单"] = (
            len(timeout_logs) == 1
            and not timeout_notes
            and not timeout_menus
            and len(fail_logs) == 1
            and len(fail_notes) == 1
            and len(fail_menus) == 1
        )

        os.environ[evo_app.HOTKEY_ENV] = combo
        logs = []
        panel = evo_app.PanelServer(logs.append)
        opened = threading.Event()
        opened_urls = []

        def open_panel():
            opened_urls.append(panel.open(window=False))
            opened.set()

        key = hotkey.Hotkey(
            evo_app.hotkey_combo(),
            evo_app._async_hotkey_action(open_panel, log=logs.append),
            log=logs.append,
        )
        key.start()
        reg_ok = key.wait(5)
        menu_ok = evo_app._panel_menu_text(key) == f"打开面板 {key.text}"
        pressed = reg_ok and key.press(wait=5.0)
        got_open = opened.wait(timeout=5)
        status = 0
        if got_open and opened_urls and opened_urls[0]:
            with urlopen(opened_urls[0], timeout=3) as resp:
                status = resp.status
        key.stop()
        panel.close()
        out["按真实入口配置开启快捷键并经异步派发拉起 PanelServer 面板后干净注销"] = (
            reg_ok and menu_ok and pressed and got_open and status == 200 and key.handle is None
        )
    finally:
        release_action.set()
        if key is not None:
            key.stop()
        if panel is not None:
            panel.close()
        os.environ.pop(evo_app.HOTKEY_ENV, None)
        if real_env is not None:
            os.environ[evo_app.HOTKEY_ENV] = real_env
        app_settings.set_value(evo_app.HOTKEY_SETTING, real_set)
    return out


def main():
    print("打开 Evo 的全局快捷键（RegisterHotKey，不是键盘钩子）")
    combo = pick_test_combo()
    checks = {}
    checks.update(parse_checks())
    checks.update(register_checks(combo))
    checks.update(fallback_checks(combo))
    checks.update(life_checks(combo))
    checks.update(combo_env_and_panel_checks(combo))
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
