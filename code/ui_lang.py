"""软件界面显示语言（简体中文 / 繁體中文 / English / 日本語）：从 config/ui_lang/*.json 读词条，把面板网页、JSON 提示和托盘文字按设置翻成对应语言。

和游戏语言（game_lang.py）分开：这里只管 Evo 自己的界面，不影响截图识别；默认简体中文（zh-CN），默认时不改写任何响应内容。
只用标准库，不加载识别引擎（托盘程序和面板都会导入它，见 tests/test_light.py）。
"""

from html import escape
from html.parser import HTMLParser
import json
import logging
import re
import time

import app_settings
import paths

log = logging.getLogger("evo")

SETTING_KEY = "ui_lang"
DEFAULT = "zh-CN"
LANGS = ("zh-CN", "zh-TW", "en", "ja")
NAMES = {
    "zh-CN": "简体中文",
    "zh-TW": "繁體中文",
    "en": "English",
    "ja": "日本語",
}
CONFIG_DIR = paths.CONFIG_DIR / "ui_lang"

VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
})
RAW_TAGS = frozenset({"script", "style"})
SKIP_TEXT_TAGS = frozenset({"textarea"})
SKIP_CLASSES = frozenset({
    "move-path",
    "setting-path",
    "screen-alert-path",
    "credit-dev-name",
    "contrib-name",
    "thanks-list",
    "acct-menu-mail",
    "sound-file-name",
    "partner-author",
    "stats-name",
    "name-new",
    "es-row-name",
    "es-st-name",
    "es-st-team",
    "sc-event-top",
    "sc-player-name",
    "watch-p-name",
})
TRANSLATABLE_ATTRS = frozenset({
    "title",
    "placeholder",
    "aria-label",
    "aria-valuetext",
    "data-tip",
    "data-label",
    "data-busy",
    "data-confirm",
    "data-autosave-busy",
    "alt",
})
# 这几个键只能放界面文案；玩家写的内容（名字、备注、帖子）不要放在这些键里返回
JSON_TEXT_KEYS = frozenset({
    "text",
    "error",
    "message",
    "why",
    "label",
    "hint",
    "windowed_hint",
    "status_text",
})

_PLACEHOLDER_RE = re.compile(r"\{(\d+)(:t)?\}")
_CJK_OR_FULLWIDTH_RE = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")

_PACK_CACHE = {}
_PACK_CHECKED = {}
_PACK_STAT_INTERVAL = 2.0
_T_CACHE = {}
_T_CACHE_LIMIT = 5000
_CHANGE_HOOKS = []


def current():
    """当前设置的软件界面语言；没设或不认识时返回简体中文（zh-CN）。"""
    value = app_settings.get(SETTING_KEY)
    return value if value in LANGS else DEFAULT


def options():
    """设置页下拉框用的选项列表（名字一律用各语言自己的写法，方便随时切回）。"""
    return [{"value": code, "name": NAMES[code]} for code in LANGS]


def on_change(callback):
    """注册语言切换时的回调（如托盘菜单和悬停提示立即刷新）。"""
    if callback not in _CHANGE_HOOKS:
        _CHANGE_HOOKS.append(callback)


def set_language(lang):
    """保存软件界面语言设置并通知已注册的监听者。"""
    if lang not in LANGS:
        raise ValueError(f"unsupported ui language: {lang}")
    app_settings.set_value(SETTING_KEY, lang)
    for hook in list(_CHANGE_HOOKS):
        try:
            hook()
        except Exception:  # noqa: BLE001  单个监听者出错不影响保存语言设置
            log.exception("切换软件语言后刷新界面出错：%r", hook)
    return lang


def clear_cache():
    """清空语言包和翻译结果缓存（测试用）。"""
    _PACK_CACHE.clear()
    _PACK_CHECKED.clear()
    _T_CACHE.clear()


def load_pack(lang):
    """读取并缓存 config/ui_lang/<lang>.json；简体中文或缺少文件时返回 None。"""
    if lang == DEFAULT or lang not in LANGS:
        return None
    now = time.monotonic()
    cached = _PACK_CACHE.get(lang)
    if cached and (now - _PACK_CHECKED.get(lang, 0.0)) < _PACK_STAT_INTERVAL:
        return cached[1]
    path = CONFIG_DIR / f"{lang}.json"
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        _PACK_CHECKED.pop(lang, None)
        return None
    _PACK_CHECKED[lang] = now
    if cached and cached[0] == mtime:
        return cached[1]
    raw = json.loads(path.read_text(encoding="utf-8"))
    exact = raw.get("exact") or {}
    patterns = [(re.compile(pat), tmpl) for pat, tmpl in (raw.get("patterns") or ())]
    phrases = list(raw.get("phrases") or ())
    chars = raw.get("chars") or {}
    char_table = str.maketrans(chars) if chars else None
    pack = {
        "exact": exact,
        "patterns": patterns,
        "phrases": phrases,
        "char_table": char_table,
    }
    _PACK_CACHE[lang] = (mtime, pack)
    _T_CACHE.clear()
    return pack


def _expand(template, match, pack, lang, depth):
    def repl(ph):
        idx = int(ph.group(1))
        val = match.group(idx)
        if val is None:
            return ""
        if ph.group(2):
            return _translate_core(val, pack, lang, depth + 1)
        return val

    return _PLACEHOLDER_RE.sub(repl, template)


def _apply_phrases_and_chars(text, pack):
    out = text
    for src, dst in pack["phrases"]:
        if src in out:
            out = out.replace(src, dst)
    if pack["char_table"] is not None:
        out = out.translate(pack["char_table"])
    return out


def _translate_core(text, pack, lang, depth=0):
    if not text or depth > 4:
        return text
    exact = pack["exact"]
    hit = exact.get(text)
    if hit is not None:
        return hit
    if not _CJK_OR_FULLWIDTH_RE.search(text):
        return text
    for regex, tmpl in pack["patterns"]:
        m = regex.fullmatch(text)
        if m is not None:
            return _expand(tmpl, m, pack, lang, depth)
    if "\n" in text:
        lines = text.split("\n")
        translated = [_translate_core(line, pack, lang, depth + 1) for line in lines]
        if translated != lines:
            return "\n".join(translated)
        compact = re.sub(r"\s+", " ", text)
        if compact != text:
            res = _translate_core(compact, pack, lang, depth + 1)
            if res != compact:
                return res
    if " · " in text:
        parts = text.split(" · ")
        translated = [_translate_core(part, pack, lang, depth + 1) for part in parts]
        if translated != parts:
            return " · ".join(translated)
    return _apply_phrases_and_chars(text, pack)


def t(text, lang=None):
    """把一段界面文案翻成当前（或指定的）显示语言；默认简体中文原样返回。"""
    if not text or not isinstance(text, str):
        return text
    target = current() if lang is None else lang
    if target == DEFAULT or target not in LANGS:
        return text
    pack = load_pack(target)
    if pack is None:
        return text
    stripped = text.strip()
    if not stripped:
        return text
    lead = text[:len(text) - len(text.lstrip())]
    trail = text[len(text.rstrip()):]
    cache_key = (target, stripped)
    translated = _T_CACHE.get(cache_key)
    if translated is None:
        translated = _translate_core(stripped, pack, target)
        if len(_T_CACHE) > _T_CACHE_LIMIT:
            _T_CACHE.clear()
        _T_CACHE[cache_key] = translated
    return lead + translated + trail


class _HtmlTranslator(HTMLParser):
    def __init__(self, lang):
        super().__init__(convert_charrefs=True)
        self.lang = lang
        self.out = []
        self._stack = []  # (tag, no_i18n, raw, skip_text)
        self._no_i18n_depth = 0
        self._raw_depth = 0
        self._skip_text_depth = 0

    def _has_no_i18n(self, attrs):
        for k, v in attrs:
            if k == "data-no-i18n":
                return True
            if k == "class" and v:
                if any(cls in SKIP_CLASSES for cls in v.split()):
                    return True
        return False

    def _format_attrs(self, attrs, translate_attrs):
        parts = []
        for k, v in attrs:
            if v is None:
                parts.append(f" {k}")
            else:
                val = t(v, self.lang) if (translate_attrs and k in TRANSLATABLE_ATTRS) else v
                parts.append(f' {k}="{escape(val, quote=True)}"')
        return "".join(parts)

    def handle_decl(self, decl):
        self.out.append(f"<!{decl}>")

    def handle_comment(self, data):
        self.out.append(f"<!--{data}-->")

    def handle_pi(self, data):
        self.out.append(f"<?{data}>")

    def handle_starttag(self, tag, attrs):
        lower = tag.lower()
        is_void = lower in VOID_TAGS
        is_raw = lower in RAW_TAGS
        is_skip_text = lower in SKIP_TEXT_TAGS
        no_i18n = self._has_no_i18n(attrs)
        translate_attrs = (self._no_i18n_depth == 0 and self._raw_depth == 0 and not no_i18n and not is_raw)
        self.out.append(f"<{tag}{self._format_attrs(attrs, translate_attrs)}>")
        if not is_void:
            self._stack.append((lower, no_i18n, is_raw, is_skip_text))
            if no_i18n:
                self._no_i18n_depth += 1
            if is_raw:
                self._raw_depth += 1
            if is_skip_text:
                self._skip_text_depth += 1

    def handle_startendtag(self, tag, attrs):
        lower = tag.lower()
        is_raw = lower in RAW_TAGS
        no_i18n = self._has_no_i18n(attrs)
        translate_attrs = (self._no_i18n_depth == 0 and self._raw_depth == 0 and not no_i18n and not is_raw)
        self.out.append(f"<{tag}{self._format_attrs(attrs, translate_attrs)}/>")

    def handle_endtag(self, tag):
        lower = tag.lower()
        self.out.append(f"</{tag}>")
        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx][0] == lower:
                while len(self._stack) > idx:
                    _, no_i18n, is_raw, is_skip_text = self._stack.pop()
                    if no_i18n:
                        self._no_i18n_depth -= 1
                    if is_raw:
                        self._raw_depth -= 1
                    if is_skip_text:
                        self._skip_text_depth -= 1
                break

    def handle_data(self, data):
        if self._raw_depth > 0:
            self.out.append(data)
            return
        if self._no_i18n_depth > 0 or self._skip_text_depth > 0:
            self.out.append(escape(data, quote=False))
            return
        self.out.append(escape(t(data, self.lang), quote=False))


def translate_html(html_text, lang=None):
    """翻译一段 HTML 里的可见文本和界面属性（跳过脚本、样式、data-no-i18n 和文件路径/人名）。"""
    if not html_text or not _CJK_OR_FULLWIDTH_RE.search(html_text):
        return html_text
    target = current() if lang is None else lang
    if target == DEFAULT or target not in LANGS:
        return html_text
    if load_pack(target) is None:
        return html_text
    parser = _HtmlTranslator(target)
    parser.feed(html_text)
    parser.close()
    return "".join(parser.out)


def translate_json(data, lang=None):
    """递归翻译 JSON 响应里给用户看的提示字段（text、error、message、why 等），不动数据键和路径。"""
    target = current() if lang is None else lang
    if target == DEFAULT or target not in LANGS:
        return data
    if load_pack(target) is None:
        return data

    def walk(obj):
        if isinstance(obj, dict):
            out = {}
            for k, v in obj.items():
                if isinstance(v, str) and k in JSON_TEXT_KEYS:
                    out[k] = t(v, target)
                else:
                    out[k] = walk(v)
            return out
        if isinstance(obj, list):
            return [walk(item) for item in obj]
        return obj

    return walk(data)


def translate_response(response):
    """Flask after_request 钩子：按当前软件语言翻译 HTML / JSON 响应；简体中文直接原样返回。"""
    lang = current()
    if lang == DEFAULT or getattr(response, "direct_passthrough", False):
        return response
    mime = response.mimetype
    if mime == "text/html":
        body = response.get_data(as_text=True)
        response.set_data(translate_html(body, lang))
    elif mime == "application/json":
        try:
            payload = json.loads(response.get_data(as_text=True))
        except (ValueError, TypeError):
            return response
        translated = translate_json(payload, lang)
        response.set_data(json.dumps(translated, ensure_ascii=False))
    return response
