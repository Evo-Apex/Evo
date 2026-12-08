"""打开 Evo 的全局快捷键（code/hotkey.py；2026-12-08 用户要的：打游戏时按一个键把面板叫出来）。

用 Windows 自己的 RegisterHotKey / UnregisterHotKey（不是键盘钩子，见 hotkey.py 开头的说明）：
- 写法：'Ctrl+Alt+E' 解析成修饰键 + VK，显示时统一写成 Ctrl+Alt+E；大小写、空格、全角＋都认；字母、数字、
  F1–F24、几个常用的名字键（Space、Tab、Enter、Esc、Insert、Delete、Home、End、PageUp、PageDown、方向键）
- 写法不对时给一句人话：只有一个键、没有 Ctrl/Alt/Win、修饰键写错、主键不支持、空字符串
- 真的注册：注册上了能按（给自己的消息窗口发一条 WM_HOTKEY，不模拟真的按键输入）；同一个组合键再注册一次
  失败（错误码 1409），原因写成"这个组合键已经被别的软件占用了"；注销以后又能注册上
- 消息线程：要做的动作出错不能把消息线程弄死；start 两次只注册一次；stop 可以重复调、没 start 也能调
- evo_app 怎么挑快捷键：环境变量 EVO_HOTKEY > settings.json 的 open_hotkey > 默认 Ctrl+Alt+E

运行：python tests/test_hotkey.py
"""

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))

import hotkey  # noqa: E402

from fake_game import report  # noqa: E402


def parse_checks():
    out = {}
    out["默认快捷键是 Ctrl+Alt+E；写法规整成 Ctrl+Alt+E（大小写、空格、全角＋都认，修饰键顺序固定）"] = (
        hotkey.DEFAULT_COMBO == "Ctrl+Alt+E"
        and hotkey.normalize(hotkey.DEFAULT_COMBO) == "Ctrl+Alt+E"
        and hotkey.normalize("ctrl + alt + e") == "Ctrl+Alt+E"
        and hotkey.normalize("CTRL＋ALT＋E") == "Ctrl+Alt+E"
        and hotkey.normalize("Alt+Ctrl+E") == "Ctrl+Alt+E"
        and hotkey.normalize("Shift+Win+f1") == "Shift+Win+F1"
        and hotkey.normalize("Win+Alt+Tab") == "Alt+Win+Tab")
    out["字母、数字、F1–F24、几个名字键都认得（VK 对得上）"] = (
        hotkey.parse("Ctrl+Alt+E") == (hotkey.MOD_CONTROL | hotkey.MOD_ALT, 0x45)
        and hotkey.parse("Ctrl+Shift+5") == (hotkey.MOD_CONTROL | hotkey.MOD_SHIFT, 0x35)
        and hotkey.parse("Ctrl+F1")[1] == 0x70 and hotkey.parse("Ctrl+F12")[1] == 0x7B
        and hotkey.parse("Alt+F24")[1] == 0x87
        and hotkey.parse("Ctrl+Alt+Space")[1] == 0x20
        and hotkey.normalize("Ctrl+Alt+Space") == "Ctrl+Alt+Space"
        and hotkey.normalize("ctrl+alt+enter") == "Ctrl+Alt+Enter"
        and hotkey.normalize("Ctrl+Alt+PageUp") == "Ctrl+Alt+PageUp")

    def bad(combo):
        try:
            hotkey.normalize(combo)
        except hotkey.HotkeyError as e:
            return str(e)
        return None

    single, no_mod, unknown_mod, unknown_key, empty = (
        bad("E"), bad("Shift+E"), bad("Hyper+E"), bad("Ctrl+Alt+中文"), bad(""))
    out[f"写法不对时给一句人话，不抛别的异常：只有一个键（{single}）；没有 Ctrl/Alt/Win（{no_mod}）；"
        f"修饰键不认识（{unknown_mod}）；主键不支持（{unknown_key}）；空的（{empty}）"] = (
        all(isinstance(x, str) and 0 < len(x) < 120 and "\n" not in x
            for x in (single, no_mod, unknown_mod, unknown_key, empty))
        and "Ctrl" in no_mod and "Alt" in no_mod and "Hyper" in unknown_mod
        and "F1–F24" in unknown_key and "Ctrl" in single)
    out["Ctrl+Shift+F1 这种（有 Ctrl）算合法；Ctrl+F25 不支持（只有 F1–F24）"] = (
        hotkey.normalize("Ctrl+Shift+F1") == "Ctrl+Shift+F1" and bad("Ctrl+F25") is not None)
    return out


def register_checks():
    """真的问 Windows 注册：注册上了能按；同一个键再注册一次失败；注销以后又能注册上。"""
    out = {}
    fired, said = [], []
    key = hotkey.Hotkey("Ctrl+Alt+E", lambda: fired.append(time.time()), log=said.append)
    key.start()
    ok = key.wait(5)
    out[f"真的注册 Ctrl+Alt+E：注册上了，叫法中写着 {key.text}"] = ok and key.text == "Ctrl+Alt+E" and key.error is None
    if ok:
        out["按下去会调用要做的那个动作（给自己的消息窗口发 WM_HOTKEY，不模拟真的按键）"] = (
            key.press() and len(fired) == 1)
        other = hotkey.Hotkey("Ctrl+Alt+E", lambda: None)  # 相当于另一个软件也想要这个键
        other.start()
        out["同一个组合键被别的软件占着时注册不上，原因写'这个组合键已经被别的软件占用了'"] = (
            other.wait(5) is False and other.error == "这个组合键已经被别的软件占用了")
        other.stop()
        key.stop()
        back = hotkey.Hotkey("Ctrl+Alt+E", lambda: None)
        back.start()
        out["退出时注销了：注销以后这个组合键又能注册上（不会一直占着）"] = back.wait(5) is True
        back.stop()
        out["注册成功 / 失败都只留一句人话（不留 traceback），stop 之后线程退出了"] = (
            "\n" not in (key.error or "") and key.handle is None)
    else:
        for name in ("按下去会调用要做的那个动作（给自己的消息窗口发 WM_HOTKEY，不模拟真的按键）",
                     "同一个组合键被别的软件占着时注册不上，原因写'这个组合键已经被别的软件占用了'",
                     "退出时注销了：注销以后这个组合键又能注册上（不会一直占着）"):
            out[name] = False
        print(f"  （这个组合键在这台电脑上注册不上：{key.error}）")
    return out


def fallback_checks():
    """写法不对 / 要做的动作出错时不抛异常：error 一句人话，Evo 照常能用（双击图标还能打开面板）。"""
    out = {}
    bad = hotkey.Hotkey("Hyper+E", lambda: None)
    bad.start()
    out[f"写法不对（Hyper+E）不抛异常：wait 回 False，error 是一句人话（{bad.error}）"] = (
        bad.wait(2) is False and isinstance(bad.error, str) and "Hyper" in bad.error)
    bad.stop()
    empty = hotkey.Hotkey("", lambda: None)
    empty.start()
    out["没写快捷键也不抛异常"] = empty.wait(2) is False and isinstance(empty.error, str) and bool(empty.error)
    empty.stop()

    hits, said = [], []

    def boom():
        hits.append(1)
        raise RuntimeError("打不开窗口")

    key = hotkey.Hotkey("Ctrl+Alt+E", boom, log=said.append)
    key.start()
    if key.wait(5):
        key.press()
        again = key.press()
        out["按下要做的动作出错只记一行日志，消息线程照旧活着（再按还有反应）"] = (
            again and len(hits) == 2 and any("打不开窗口" in x for x in said))
    else:
        out["按下要做的动作出错只记一行日志，消息线程照旧活着（再按还有反应）"] = False
        print(f"  （这个组合键在这台电脑上注册不上，跳过「动作出错」那一项：{key.error}）")
    key.stop()
    return out


def life_checks():
    """启停：start 两次不会注册两遍；stop 能重复调；没 start 就 stop 也不出错。"""
    out = {}
    key = hotkey.Hotkey("Ctrl+Alt+E", lambda: None)
    key.start()
    key.start()
    ok = key.wait(5)
    key.stop()
    key.stop()
    out["start 调两次只注册一次、stop 能重复调（handle 都清掉了）"] = ok and key.handle is None
    idle = hotkey.Hotkey("Ctrl+Alt+E", lambda: None)
    idle.stop()
    out["没 start 就 stop 也不出错"] = idle.handle is None and idle.error is None
    return out


def combo_env_checks():
    """evo_app 怎么挑快捷键：环境变量 > settings.json 的 open_hotkey > 默认。"""
    import app_settings

    import evo_app

    out = {}
    real_env = os.environ.pop(evo_app.HOTKEY_ENV, None)
    real_set = app_settings.get(evo_app.HOTKEY_SETTING)
    try:
        app_settings.set_value(evo_app.HOTKEY_SETTING, None)
        out["没设过时用默认的 Ctrl+Alt+E"] = evo_app.hotkey_combo() == "Ctrl+Alt+E"
        app_settings.set_value(evo_app.HOTKEY_SETTING, "Ctrl+Shift+F1")
        out["settings.json 的 open_hotkey 能改键"] = evo_app.hotkey_combo() == "Ctrl+Shift+F1"
        os.environ[evo_app.HOTKEY_ENV] = "Alt+Win+E"
        out["环境变量 EVO_HOTKEY 比 settings.json 优先（组合键被占用时先顶着用）"] = (
            evo_app.hotkey_combo() == "Alt+Win+E")
        os.environ[evo_app.HOTKEY_ENV] = "   "
        out["环境变量是空的就当没设"] = evo_app.hotkey_combo() == "Ctrl+Shift+F1"
        app_settings.set_value(evo_app.HOTKEY_SETTING, 123)  # 被别的东西改坏了
        out["settings.json 里写坏了（不是字符串）也用默认的"] = evo_app.hotkey_combo() == "Ctrl+Alt+E"
    finally:
        os.environ.pop(evo_app.HOTKEY_ENV, None)
        if real_env is not None:
            os.environ[evo_app.HOTKEY_ENV] = real_env
        app_settings.set_value(evo_app.HOTKEY_SETTING, real_set)
    return out


def main():
    print("打开 Evo 的全局快捷键（RegisterHotKey，不是键盘钩子）")
    checks = {}
    checks.update(parse_checks())
    checks.update(register_checks())
    checks.update(fallback_checks())
    checks.update(life_checks())
    # 这一组要 import 整个托盘程序（拖进 pystray、pywebview）：装的项目依赖不全就不测它
    try:
        checks.update(combo_env_checks())
    except ImportError as e:
        print(f"  （项目依赖不全，跳过 evo_app 挑快捷键那几项：{e}）")
    return report(checks)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
