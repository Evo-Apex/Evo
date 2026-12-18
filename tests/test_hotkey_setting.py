"""设置页「常规」栏全局快捷键配置契约（code/panel_settings.py、panel/templates/settings.html）。

覆盖：
- /settings 渲染「打开面板快捷键」表单、回显 settings.json 的 open_hotkey，以及 EVO_HOTKEY 非空/置空覆盖提示
- /settings/hotkey 口令校验、合法组合键经 hotkey.parse/label 规整持久化、空值与 clear=1 关闭、
  非法组合键（单键/仅 Shift/未知按键）返回 400 与 HotkeyError 原文且不覆盖原配置，以及无脚本降级重定向

运行：python tests/test_hotkey_setting.py
"""

import os
import re

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import app_settings  # noqa: E402
import hotkey  # noqa: E402
import panel_app  # noqa: E402
import storage  # noqa: E402


def _expected_error(combo):
    try:
        hotkey.parse(combo)
    except hotkey.HotkeyError as e:
        return str(e)
    raise AssertionError(f"expected HotkeyError for {combo!r}")


def main():
    print("设置页「常规」栏全局快捷键配置")
    db = storage.DB_PATH.parent / "hotkey-setting-test.db"
    storage.connect(db).close()
    panel_app.app.config["DB"] = str(db)

    real_env = os.environ.pop("EVO_HOTKEY", None)
    real_saved = app_settings.get("open_hotkey")
    client = panel_app.app.test_client()
    token = panel_app.app.config["TOKEN"]
    out = {}

    try:
        # 1. /settings 常规栏渲染、持久化回显与 EVO_HOTKEY 环境变量覆盖提示
        app_settings.set_value("open_hotkey", "")
        html_empty = client.get("/settings").get_data(as_text=True)
        general_empty = html_empty.split('id="h-general"')[1].split('id="h-sounds"')[0]

        app_settings.set_value("open_hotkey", "Ctrl+Alt+E")
        html_saved = client.get("/settings").get_data(as_text=True)
        general_saved = html_saved.split('id="h-general"')[1].split('id="h-sounds"')[0]

        os.environ["EVO_HOTKEY"] = "Alt+Win+E"
        html_env = client.get("/settings").get_data(as_text=True)
        general_env = html_env.split('id="h-general"')[1].split('id="h-sounds"')[0]

        os.environ["EVO_HOTKEY"] = "   "
        html_env_blank = client.get("/settings").get_data(as_text=True)
        general_env_blank = html_env_blank.split('id="h-general"')[1].split('id="h-sounds"')[0]
        os.environ.pop("EVO_HOTKEY", None)

        out["设置页常规栏展示全局快捷键配置、回显 open_hotkey 并准确区分 EVO_HOTKEY 覆盖提示"] = (
            hotkey.SETTING_KEY == "open_hotkey"
            and hotkey.ENV_NAME == "EVO_HOTKEY"
            and "打开面板快捷键" in general_empty
            and 'action="/settings/hotkey"' in general_empty
            and "data-autosave" in general_empty
            and "data-autosave-status" in general_empty
            and f'placeholder="{hotkey.DEFAULT_COMBO}"' in general_empty
            and "重启 Evo 生效" in general_empty
            and "EVO_HOTKEY" not in general_empty
            and re.search(r'name="combo"[^>]*value="Ctrl\+Alt\+E"', general_saved) is not None
            and "EVO_HOTKEY" in general_env and "Alt+Win+E" in general_env
            and re.search(r'name="combo"[^>]*value="Ctrl\+Alt\+E"', general_env) is not None
            and "EVO_HOTKEY" in general_env_blank and "置空" in general_env_blank
        )

        # 2. /settings/hotkey 保存规范化、非法拦截、空值/关闭清空与无脚本降级
        app_settings.set_value("open_hotkey", "")
        no_tok = client.post("/settings/hotkey", data={"combo": "Ctrl+Alt+E"}, headers={"X-Evo-Fetch": "1"})

        save_ok = client.post(
            "/settings/hotkey",
            data={"token": token, "combo": "ctrl + alt + e"},
            headers={"X-Evo-Fetch": "1"},
        )
        save_json = save_ok.get_json() or {}
        after_save = app_settings.get("open_hotkey")

        bad_cases = ("E", "Shift+E", "Ctrl+Alt+中文")
        bad_results = []
        for raw_bad in bad_cases:
            resp = client.post(
                "/settings/hotkey",
                data={"token": token, "combo": raw_bad},
                headers={"X-Evo-Fetch": "1"},
            )
            body = resp.get_json() or {}
            bad_results.append(
                resp.status_code == 400
                and body.get("ok") is False
                and body.get("text") == _expected_error(raw_bad)
            )
        after_bad = app_settings.get("open_hotkey")

        clear_empty = client.post(
            "/settings/hotkey",
            data={"token": token, "combo": "   "},
            headers={"X-Evo-Fetch": "1"},
        )
        clear_empty_json = clear_empty.get_json() or {}
        after_empty = app_settings.get("open_hotkey")

        app_settings.set_value("open_hotkey", "Ctrl+Shift+F1")
        clear_btn = client.post(
            "/settings/hotkey",
            data={"token": token, "combo": "Ctrl+Shift+F1", "clear": "1"},
            headers={"X-Evo-Fetch": "1"},
        )
        clear_btn_json = clear_btn.get_json() or {}
        after_clear_btn = app_settings.get("open_hotkey")

        fallback = client.post(
            "/settings/hotkey",
            data={"token": token, "combo": "alt + ctrl + f2"},
        )
        after_fallback = app_settings.get("open_hotkey")

        out["/settings/hotkey 校验口令、规整写入 open_hotkey、拦截非法组合键返回 400、支持空值/关闭清空及降级重定向"] = (
            no_tok.status_code == 403
            and save_ok.status_code == 200
            and save_json.get("ok") is True
            and save_json.get("combo") == "Ctrl+Alt+E"
            and "已保存，重启 Evo 后生效" in save_json.get("text", "")
            and after_save == "Ctrl+Alt+E"
            and all(bad_results)
            and after_bad == "Ctrl+Alt+E"
            and clear_empty.status_code == 200
            and clear_empty_json.get("ok") is True
            and clear_empty_json.get("combo") == ""
            and "已关闭，重启 Evo 后生效" in clear_empty_json.get("text", "")
            and after_empty == ""
            and clear_btn.status_code == 200
            and clear_btn_json.get("ok") is True
            and clear_btn_json.get("combo") == ""
            and "已关闭，重启 Evo 后生效" in clear_btn_json.get("text", "")
            and after_clear_btn == ""
            and fallback.status_code == 302
            and fallback.headers.get("Location", "").endswith("/settings")
            and after_fallback == "Ctrl+Alt+F2"
        )
    finally:
        os.environ.pop("EVO_HOTKEY", None)
        if real_env is not None:
            os.environ["EVO_HOTKEY"] = real_env
        app_settings.set_value("open_hotkey", real_saved)

    return report(out)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
