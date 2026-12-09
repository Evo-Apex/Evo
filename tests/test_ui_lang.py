"""测试软件界面显示语言（code/ui_lang.py、config/ui_lang/*.json、设置页「软件语言」和面板 HTML/JSON 翻译）。"""

from html.parser import HTMLParser
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "code"))

import app_settings
import panel_app
import storage
import ui_lang


class _VisibleTextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.skip_depth = 0
        self.raw_depth = 0
        self.texts = []
        self.attrs = []

    def handle_starttag(self, tag, attrs):
        lower = tag.lower()
        is_void = lower in ui_lang.VOID_TAGS
        is_raw = lower in ui_lang.RAW_TAGS
        no_i18n = any(
            k == "data-no-i18n" or (k == "class" and v and any(c in ui_lang.SKIP_CLASSES for c in v.split()))
            for k, v in attrs
        )
        if self.skip_depth == 0 and self.raw_depth == 0 and not no_i18n and not is_raw:
            for k, v in attrs:
                if k in ui_lang.TRANSLATABLE_ATTRS and v:
                    self.attrs.append((k, v.strip()))
        if not is_void:
            self.stack.append((lower, no_i18n, is_raw))
            if no_i18n:
                self.skip_depth += 1
            if is_raw:
                self.raw_depth += 1

    def handle_endtag(self, tag):
        lower = tag.lower()
        for idx in range(len(self.stack) - 1, -1, -1):
            if self.stack[idx][0] == lower:
                while len(self.stack) > idx:
                    _, no_i18n, is_raw = self.stack.pop()
                    if no_i18n:
                        self.skip_depth -= 1
                    if is_raw:
                        self.raw_depth -= 1
                break

    def handle_data(self, data):
        if self.skip_depth == 0 and self.raw_depth == 0:
            s = " ".join(data.split())
            if s:
                self.texts.append(s)


class TestUiLangUnit(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_settings = app_settings.SETTINGS_PATH
        app_settings.SETTINGS_PATH = Path(self._tmp.name) / "settings.json"
        self._orig_hooks = list(ui_lang._CHANGE_HOOKS)
        ui_lang._CHANGE_HOOKS.clear()

    def tearDown(self):
        ui_lang._CHANGE_HOOKS[:] = self._orig_hooks
        app_settings.SETTINGS_PATH = self._orig_settings
        self._tmp.cleanup()

    def test_default_and_set_language(self):
        self.assertEqual(ui_lang.current(), "zh-CN")
        called = []
        ui_lang.on_change(lambda: called.append(ui_lang.current()))
        ui_lang.set_language("ja")
        self.assertEqual(ui_lang.current(), "ja")
        self.assertEqual(called, ["ja"])
        with self.assertRaises(ValueError):
            ui_lang.set_language("fr")
        # 配置里写坏了兜底回简体中文
        app_settings.set_value(ui_lang.SETTING_KEY, "bad-code")
        self.assertEqual(ui_lang.current(), "zh-CN")

    def test_translate_exact_patterns_and_compounds(self):
        # 简体中文原样返回
        self.assertEqual(ui_lang.t("总览 · Evo", "zh-CN"), "总览 · Evo")

        # 繁體中文（含 Apex 繁中官方译名与台湾软件术语）
        self.assertEqual(ui_lang.t("总览 · Evo", "zh-TW"), "總覽 · Evo")
        self.assertEqual(ui_lang.t("动力小子", "zh-TW"), "辛烷")
        self.assertEqual(ui_lang.t("诸王峡谷", "zh-TW"), "王者峽谷")
        self.assertEqual(ui_lang.t("设置", "zh-TW"), "設定")
        self.assertEqual(ui_lang.t("软件语言", "zh-TW"), "軟體語言")
        self.assertEqual(ui_lang.t("（已记 3 局）", "zh-TW"), "（已記 3 場）")

        # English
        self.assertEqual(ui_lang.t("总览 · Evo", "en"), "Overview · Evo")
        self.assertEqual(ui_lang.t("白金 II", "en"), "Platinum II")
        self.assertEqual(ui_lang.t("恶灵", "en"), "Wraith")
        self.assertEqual(ui_lang.t("残月", "en"), "Broken Moon")
        self.assertEqual(ui_lang.t("排位 · 残月 · 今天 18:14", "en"), "Ranked · Broken Moon · Today 18:14")
        self.assertEqual(ui_lang.t("共 12 局 · 当前显示 1–12", "en"), "12 matches · Showing 1–12")
        self.assertEqual(ui_lang.t("托盘 37 MB · 没在记录", "en"), "Tray 37 MB · Idle")
        self.assertEqual(ui_lang.t("有 2 局识别结果不确定，需要你确认", "en"), "2 match(es) need review")
        self.assertEqual(ui_lang.t("打开 Evo", "en"), "Open Evo")
        self.assertEqual(ui_lang.t("（已记 5 局）", "en"), " (5 saved)")

        # 日本語
        self.assertEqual(ui_lang.t("总览 · Evo", "ja"), "概要 · Evo")
        self.assertEqual(ui_lang.t("白金 II", "ja"), "プラチナ II")
        self.assertEqual(ui_lang.t("恶灵", "ja"), "レイス")
        self.assertEqual(ui_lang.t("动力小子", "ja"), "オクタン")
        self.assertEqual(ui_lang.t("诸王峡谷", "ja"), "キングスキャニオン")
        self.assertEqual(ui_lang.t("排位 · 残月 · 今天 18:14", "ja"), "ランク · ブロークンムーン · 今日 18:14")
        self.assertEqual(ui_lang.t("打开 Evo", "ja"), "Evo を開く")
        self.assertEqual(ui_lang.t("暂停记录", "ja"), "記録を一時停止")
        self.assertEqual(ui_lang.t("（已记 5 局）", "ja"), "（5 試合記録済み）")

    def test_translate_html_preserves_scripts_paths_and_no_i18n(self):
        sample = (
            '<!DOCTYPE html><html lang="en"><body>'
            '<a href="/matches" title="战绩">战绩</a>'
            '<input type="hidden" name="token" value="总览">'
            '<input type="text" placeholder="比如 D:\\Games" value="设置">'
            '<span class="move-path">C:\\战绩\\设置</span>'
            '<option value="zh-CN" data-no-i18n>简体中文</option>'
            '<textarea placeholder="内容">用户写的总览文字</textarea>'
            '<script>if (a < b && c > 0) { var s = "总览"; }</script>'
            '</body></html>'
        )
        out = ui_lang.translate_html(sample, "en")
        self.assertIn('<a href="/matches" title="Matches">Matches</a>', out)
        # value / token 不动
        self.assertIn('value="总览"', out)
        self.assertIn('value="设置"', out)
        # placeholder 翻译
        self.assertIn('placeholder="e.g. D:\\Games"', out)
        # 路径和 data-no-i18n 不动
        self.assertIn('<span class="move-path">C:\\战绩\\设置</span>', out)
        self.assertIn('<option value="zh-CN" data-no-i18n>简体中文</option>', out)
        # 用户数据 SKIP_CLASSES 不翻，旁边界面词照常翻
        user_html = (
            '<span class="stats-name">设置大师</span>'
            '<span class="es-row-name">设置杯</span>'
            '<span class="es-st-name">总览选手</span>'
            '<span class="es-st-team">战绩队</span>'
            '<span class="watch-p-name">数据君</span>'
            '<span class="name-new">设置新号</span>'
            '<span>设置</span>'
        )
        user_out = ui_lang.translate_html(user_html, "en")
        for kept in ("设置大师", "设置杯", "总览选手", "战绩队", "数据君", "设置新号"):
            self.assertIn(kept, user_out)
        self.assertIn("<span>Settings</span>", user_out)
        # textarea 翻译 placeholder 但不改正文
        self.assertIn('<textarea placeholder="Details">用户写的总览文字</textarea>', out)
        # script 保持原样且不被 HTML 转义
        self.assertIn('<script>if (a < b && c > 0) { var s = "总览"; }</script>', out)

    def test_set_language_hook_error_logged(self):
        def broken():
            raise RuntimeError("tray boom")

        ui_lang.on_change(broken)
        with self.assertLogs("evo", level="ERROR") as cm:
            ui_lang.set_language("en")
        self.assertEqual(ui_lang.current(), "en")
        self.assertTrue(any("tray boom" in msg for msg in cm.output))

    def test_t_cache_populated_and_cleared(self):
        ui_lang.clear_cache()
        self.assertEqual(ui_lang._T_CACHE, {})
        self.assertEqual(ui_lang.t("设置", "en"), "Settings")
        self.assertIn(("en", "设置"), ui_lang._T_CACHE)
        self.assertEqual(ui_lang.t("设置", "en"), "Settings")
        ui_lang.clear_cache()
        self.assertEqual(ui_lang._T_CACHE, {})

    def test_translate_json(self):
        payload = {"ok": True, "text": "已保存", "reload": True, "path": "C:\\设置\\总览"}
        self.assertEqual(ui_lang.translate_json(payload, "en"), {
            "ok": True, "text": "Saved", "reload": True, "path": "C:\\设置\\总览",
        })
        self.assertEqual(ui_lang.translate_json(payload, "ja"), {
            "ok": True, "text": "保存しました", "reload": True, "path": "C:\\设置\\总览",
        })
        self.assertEqual(ui_lang.translate_json(payload, "zh-CN"), payload)


class TestUiLangPanel(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_settings = app_settings.SETTINGS_PATH
        self._orig_db = panel_app.app.config.get("DB")
        self._orig_testing = panel_app.app.config.get("TESTING")
        app_settings.SETTINGS_PATH = Path(self._tmp.name) / "settings.json"
        db_path = Path(self._tmp.name) / "test.db"
        conn = storage.connect(db_path)
        storage.insert_match(conn, {
            "mode": "ranked", "map": "残月", "legend": "恶灵", "placement": 3,
            "kills": 4, "assists": 2, "knocks": 5, "damage": 1420, "survival_seconds": 840,
            "rp_delta": 95, "rank_tier": "白金", "rank_division": "II", "rank_progress": 420,
            "started_at": "2026-12-04 18:00:00", "ended_at": "2026-12-04 18:14:00",
            "needs_review": 1, "review_reason": "结算页 RP 未读出",
        })
        conn.close()
        panel_app.app.config["DB"] = str(db_path)
        panel_app.app.config["TESTING"] = True
        self.client = panel_app.app.test_client()
        self.token = panel_app.app.config["TOKEN"]

    def tearDown(self):
        app_settings.SETTINGS_PATH = self._orig_settings
        panel_app.app.config["DB"] = self._orig_db
        panel_app.app.config["TESTING"] = self._orig_testing
        self._tmp.cleanup()

    def test_settings_endpoint_validation_and_autosave(self):
        # 没带口令：403
        r = self.client.post("/settings/ui-lang", data={"lang": "en"})
        self.assertEqual(r.status_code, 403)
        # 非法语言：400
        r = self.client.post("/settings/ui-lang", data={"token": self.token, "lang": "de"})
        self.assertEqual(r.status_code, 400)
        # 自动保存：保存并要求刷新，返回对应语言的提示
        r = self.client.post(
            "/settings/ui-lang",
            data={"token": self.token, "lang": "en"},
            headers={"X-Evo-Fetch": "1"},
        )
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["reload"])
        self.assertEqual(body["text"], "Saved")
        self.assertEqual(ui_lang.current(), "en")
        # 切到日语（非 fetch 提交 → 跳回设置页）
        r = self.client.post("/settings/ui-lang", data={"token": self.token, "lang": "ja"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(ui_lang.current(), "ja")

    def test_all_four_languages_render_cleanly(self):
        expectations = {
            "zh-CN": ("总览 · Evo", "设置", "软件语言"),
            "zh-TW": ("總覽 · Evo", "設定", "軟體語言"),
            "en": ("Overview · Evo", "Settings", "App Language"),
            "ja": ("概要 · Evo", "設定", "表示言語"),
        }
        for code, (ov_title, nav_settings, lang_label) in expectations.items():
            ui_lang.set_language(code)
            ov = self.client.get("/")
            self.assertEqual(ov.status_code, 200)
            ov_html = ov.get_data(as_text=True)
            self.assertIn(f'<html lang="{code}"', ov_html)
            self.assertIn(f"<title>{ov_title}</title>", ov_html)
            self.assertIn(nav_settings, ov_html)

            st = self.client.get("/settings")
            self.assertEqual(st.status_code, 200)
            st_html = st.get_data(as_text=True)
            self.assertIn(f'<html lang="{code}"', st_html)
            self.assertIn(lang_label, st_html)
            # 四个语言的原名无论在什么语言下都保留，方便随时切回
            for native in ("简体中文", "繁體中文", "English", "日本語"):
                self.assertIn(native, st_html)
            # 表单口令和路由未被改写
            self.assertIn(f'value="{self.token}"', st_html)
            self.assertIn('action="/settings/ui-lang"', st_html)

    def test_zh_tw_has_no_simplified_leaks_across_pages(self):
        ui_lang.set_language("zh-TW")
        pack = ui_lang.load_pack("zh-TW")
        simp_chars = set(chr(k) for k in pack["char_table"].keys())
        for route in ("/", "/matches", "/recordings", "/stats", "/seasons", "/tools", "/tools/launch-options", "/tools/apex-help", "/feedback", "/account", "/settings"):
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 200, route)
            parser = _VisibleTextParser()
            parser.feed(resp.get_data(as_text=True))
            for text in parser.texts + [v for _, v in parser.attrs]:
                leaks = sorted(set(text) & simp_chars)
                self.assertEqual(leaks, [], f"{route} leaked simplified chars {leaks} in {text!r}")

    def test_english_and_japanese_pages_render_without_errors(self):
        routes = ("/", "/matches", "/matches?open=1", "/recordings", "/stats", "/seasons",
                  "/esports", "/tools", "/tools/launch-options", "/tools/apex-help", "/feedback", "/account", "/settings")
        for code in ("en", "ja"):
            ui_lang.set_language(code)
            for route in routes:
                resp = self.client.get(route)
                self.assertEqual(resp.status_code, 200, (code, route))
                html = resp.get_data(as_text=True)
                self.assertIn(f'<html lang="{code}"', html)

    def test_user_names_preserved_across_languages(self):
        conn = storage.connect(Path(panel_app.app.config["DB"]))
        try:
            mid = storage.insert_match(conn, {
                "mode": "ranked", "map": "残月", "legend": "恶灵", "placement": 2,
                "kills": 3, "assists": 1, "knocks": 3, "damage": 980, "survival_seconds": 700,
                "rp_delta": 80, "rank_tier": "白金", "rank_division": "II", "rank_progress": 500,
                "player_name": "设置大师", "started_at": "2026-12-04 19:00:00", "ended_at": "2026-12-04 19:12:00",
            })
            storage.save_teammates(conn, mid, [{
                "slot": "left", "name": "设置大师", "legend": "寻血猎犬", "kills": 2, "assists": 1,
                "knockdowns": 2, "damage": 650, "revives": 0, "respawns": 0, "survival_time": 700,
                "player_id": "123456",
            }])
            storage.insert_match(conn, {
                "mode": "ranked", "map": "残月", "legend": "恶灵", "placement": 5,
                "kills": 1, "assists": 0, "knocks": 1, "damage": 400, "survival_seconds": 500,
                "rp_delta": 20, "rank_tier": "白金", "rank_division": "II", "rank_progress": 520,
                "player_name": "总览选手", "started_at": "2026-12-04 19:20:00", "ended_at": "2026-12-04 19:28:00",
            })
            storage.sync_names(conn)
        finally:
            conn.close()

        for code in ("en", "zh-TW", "ja"):
            ui_lang.set_language(code)
            matches_html = self.client.get(f"/matches?open={mid}&detail=1").get_data(as_text=True)
            self.assertIn("设置大师", matches_html, (code, "matches"))
            account_html = self.client.get("/account").get_data(as_text=True)
            self.assertIn("设置大师", account_html, (code, "account"))
            self.assertIn("总览选手", account_html, (code, "account"))

    def test_launch_voice_note_and_apex_help_translations(self):
        voice_note_html = (
            '<p class="lo-set-note">只换配音，界面文字不变。日语要先下好语音包，步骤见「'
            '<a class="text-link" href="/tools/apex-help">语音包与启动排查</a>」；加了以后进不了游戏，先把这项删掉</p>'
        )
        steam_help_html = (
            '<section><h2>Steam 语音包</h2><ol>'
            '<li>下载完后，从「属性 → 已安装文件 → 浏览」打开游戏文件夹，把 <code>audio\\ship</code> 里对应语言的 '
            '<code>.mstr</code> 语音文件复制到别处备份（比如日语是 <code>general_japanese</code> 开头的几个 '
            '<code>.mstr</code>）。</li>'
            '<li>切回平时用的界面语言。切回语言后 Steam 会删掉刚下的语音文件，等 Steam 下载完再把备份的文件复制回 '
            '<code>audio\\ship</code>。</li>'
            '</ol><p class="muted">游戏更新后如果进不了游戏，先删掉配音启动项，再按上面的步骤重新弄一遍。</p></section>'
        )
        en_note = ui_lang.translate_html(voice_note_html, "en")
        self.assertIn('<a class="text-link" href="/tools/apex-help">Voice Packs &amp; Launch Troubleshooting</a>', en_note)
        self.assertIn("Changes voiceover only", en_note)
        self.assertIn("remove it first.", en_note)
        ja_note = ui_lang.translate_html(voice_note_html, "ja")
        self.assertIn('<a class="text-link" href="/tools/apex-help">音声パックと起動トラブルシューティング</a>', ja_note)
        self.assertIn("この項目を外してください", ja_note)
        tw_note = ui_lang.translate_html(voice_note_html, "zh-TW")
        self.assertIn("語音包與啟動排查", tw_note)
        self.assertIn("先把這項刪掉", tw_note)
        self.assertNotIn("项", tw_note)

        en_help = ui_lang.translate_html(steam_help_html, "en")
        self.assertIn("Steam Voice Packs", en_help)
        self.assertIn("<code>audio\\ship</code>", en_help)
        self.assertIn("<code>general_japanese</code>", en_help)
        self.assertIn("Steam will delete the newly downloaded voice files", en_help)
        self.assertIn("remove the voiceover launch option first", en_help)
        ja_help = ui_lang.translate_html(steam_help_html, "ja")
        self.assertIn("Steam 音声パック", ja_help)
        self.assertIn("<code>general_japanese</code>", ja_help)
        self.assertIn("音声ファイルを削除するため", ja_help)
        self.assertIn("ボイス指定の起動オプションを削除し", ja_help)
        tw_help = ui_lang.translate_html(steam_help_html, "zh-TW")
        self.assertIn("Steam 語音包", tw_help)
        self.assertIn("從「屬性", tw_help)
        self.assertIn("配音啟動項", tw_help)
        self.assertNotIn("从", tw_help)
        self.assertNotIn("项", tw_help)


if __name__ == "__main__":
    unittest.main()
