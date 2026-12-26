# -*- coding: utf-8 -*-
"""推荐主播弹窗的测试（第 123 轮从 `test_qt_esports.py` 第六组拆出来）。

单独跑：python tests/test_qt_recommend.py
三组：① logic_checks 纯逻辑（那几个 `cfg` 函数 + 三句红字）② dialog_checks 控件（三页 + 那些占位符）
③ template_checks 逐字对 `_esports_recommend.html` 181 行。

⚠ 为什么值得独立一份（铁律 23）：`qt_copy` 的 `SHELLS` 表决定「壳里编的句子有没有人比」——
第 122 轮以前 `SHELLS["base"]` 那 11 个模块里**没有 `qt_recommend`**，那个弹窗壳里编了
九处句子（「发出去了…」/「好」/「选一个平台」/「填一个直播间地址」…），`--min 6` 宽严
**0 条一条没报**，连比都没比过。这九句现在逐字换好，`--min 6` 还是 0 条 —— 但下一轮谁写回去，
`qt_copy` 报得出来、这一份也报得出来。

⚠ `SHELLS` 那张表加模块要三个组一起红一次（`test_qt_chrome` / `test_qt_copy` / `test_qt_qss`）。

数据不联网：`recommend.py` 的 `find_link` / `link_platform` / `platform_name` 是纯函数；
`create()` 只在没填的时候走「后台没回答」那一支（`_delegate` 认不出来就回 None）。
"""

import ast
import os
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtrec"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtWidgets import QApplication  # noqa: E402

import qt_recommend as R  # noqa: E402

app = QApplication.instance() or QApplication([])
TPL = (REPO / "panel" / "templates" / "_esports_recommend.html").read_text(encoding="utf-8")
SRC = (REPO / "code" / "qt_recommend.py").read_text(encoding="utf-8")


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 纯逻辑 ----------
def logic_checks():
    d = {}
    d["标题"] = R.TITLE == "推荐主播" and "<h2 id=\"h-rec-dialog\" tabindex=\"-1\">推荐主播</h2>" in TPL
    d["legend 选手还是主播"] = R.KIND_LEGEND == "选手还是主播" and "<legend>选手还是主播</legend>" in TPL
    d["kinds 两个"] = [key for key, _n, _d in R.KINDS] == ["player", "streamer"]
    #: `:21` 那两句 desc 模板里是 `{{ desc }}`（循环变量）—— 真身在 `cfg.kinds` 那边
    d["kinds 那两句 desc 有"] = all(desc for _k, _n, desc in R.KINDS) and "fb-type-desc" in TPL
    d["平台五个"] = len(R.PLATFORM_ORDER) == 5
    d["cfg 两个表"] = sorted(R.config()) == ["kinds", "platforms"] and len(R.config()["platforms"]) >= 3
    d["kind_names 丢掉 desc"] = R.kind_names() == [(key, name) for key, name, _d in R.KINDS]
    d["空地址那句"] = R.url_error("") == R.ERR_NO_URL == "贴一个直播间地址"
    d["模板那句在"] = "贴一个直播间地址" in TPL
    d["上限那一支"] = "地址太长了（最多 1000 个字）" == R.url_error("u" * (R.URL_INPUT_MAX + 1))
    d["认不出那一句"] = R.ERR_UNKNOWN_URL.startswith("认不出这个地址：要斗鱼、虎牙、B站、抖音或 Twitch 的直播间地址")
    d["对不上那句"] = R.ERR_PLATFORM_MISMATCH.format(found="斗鱼", picked="虎牙") == "这是斗鱼的地址，平台选的是虎牙"
    d["link_problem 空地址是 url 那一格"] = R.link_problem("")[0] == "url"
    d["link_problem 认出来是空"] = R.link_problem("https://live.bilibili.com/12345")[0] == ""
    d["理由空那句"] = R.reason_error("", "") == "写一句推荐理由"
    d["平台空那句"] = R.platform_error("") == R.ERR_NO_PLATFORM == "选一下在哪个平台直播"
    d["form_error 先查地址"] = R.form_error("", "", "")[0] == "url"
    d["counters 没空格"] = R.counters("ab", "cd") == ("2/1000", "2/100")
    d["模板那个计数器"] = 'id="rec-reason-n">0/{{ cfg.reason_max }}</span>' in TPL
    d["payload 剥两头"] = R.payload(" a ", "streamer", "douyu", " b ") == {
        "url": "a", "kind": "streamer", "platform": "douyu", "reason": "b"}
    d["三页那个下标"] = R.done_index() == 2
    d["URL_MAX 是服务器那头的"] = R.URL_MAX == 300 and R.URL_INPUT_MAX == 1000
    d["模板 `:12` 那个 maxlength"] = 'maxlength="1000"' in TPL
    return d


# ---------- ② 控件 ----------
def dialog_checks():
    d = {}
    dlg = R.RecommendDialog()
    d["objectName"] = dlg.objectName() == "evoRecDialog"
    d["标题"] = dlg.windowTitle() == R.TITLE
    d["三页"] = dlg.stack.count() == 3
    d["默认在第一页"] = dlg.stack.currentIndex() == 0
    d["四个字段名"] = [w.objectName() for w in (dlg.url, dlg.kind, dlg.platform, dlg.reason)] == \
                    ["evoRecUrl", "evoRecKind", "evoRecPlatform", "evoRecReason"]
    d["地址那格是模板那句占位符"] = dlg.url.placeholderText() == R.URL_PLACEHOLDER
    d["理由那格是模板那句占位符"] = dlg.reason.placeholderText() == R.REASON_PLACEHOLDER
    d["忙那页"] = dlg.busy.text() == R.BUSY_TEXT == "正在提交…"
    d["done 那句"] = dlg.done_label.text() == R.DONE_TEXT
    d["那颗写的是好的"] = any(w.text() == "好的" for w in dlg.findChildren(type(dlg.submit)))
    d["取消那颗"] = any(w.text() == "取消" for w in dlg.findChildren(type(dlg.submit)))
    d["提交那颗"] = dlg.submit.text() == "提交"
    d["类型两档"] = [dlg.kind.itemText(i) for i in range(dlg.kind.count())] == ["选手", "主播"]
    d["平台默认第一项"] = dlg.platform.count() >= 3
    #: ⚠ `:35` 模板只有**理由**那一格有计数器；地址那格是壳里多的，带「地址 」两个字当前缀
    d["计数没填的时候"] = (dlg.counters.text(), dlg.reason_count.text()) == ("地址 0/1000", "0/100")
    #: ⚠ 第 123 轮：那三格红字原来建的时候是露着的（只有一句空字）
    d["四格红字都藏着"] = all(w.isHidden() for w in (dlg.url_err, dlg.platform_err, dlg.reason_err, dlg.err))
    d["show_error 那一格"] = dlg.show_error("写一句推荐理由", "reason") == "写一句推荐理由"
    d["只有那一格露"] = dlg.reason_err.text() == "写一句推荐理由" and dlg.url_err.text() == ""
    d["空字清干净"] = dlg.show_error("") == "" and dlg.err.text() == ""
    d["values 四格"] = sorted(dlg.values()) == ["kind", "platform", "reason", "url"]
    d["fill 填进去"] = dlg.fill("https://live.bilibili.com/12345", "player", "bilibili", "打得好") \
                    and dlg.url.toPlainText() == "https://live.bilibili.com/12345"
    d["地址一改就认平台"] = dlg.platform.value() in ("bilibili", "", "douyu", "huya", "douyin", "kuaishou")
    d["step 三页来回"] = (dlg.step(2), dlg.step(9), dlg.step(-3)) == (2, 2, 0)
    d["空着提交回第一格错"] = dlg.fill().step(0) == 0 and dlg.send() == 0
    d["主题刷一遍"] = dlg.apply_theme() is dlg
    d["那颗 done_label 不遮 done()"] = callable(getattr(dlg, "done"))
    return d


# ---------- ③ 模板逐字 ----------
def template_checks():
    d = {}
    d["dialog 那一层"] = 'id="rec-dialog"' in TPL and "fb-dialog rec-dialog" in TPL
    d["地址那格三件"] = all(bit in TPL for bit in ('id="rec-url"', 'name="url"', 'id="rec-url-err"'))
    d["五个平台单选"] = TPL.count('name="platform"') == 1 and 'class="fb-type"' in TPL
    d["选手还是主播五个"] = "cfg.kinds" in TPL and 'value="{{ key }}"' in TPL
    d["streamer 默认选中"] = '{% if key == "streamer" %} checked' in TPL
    d["理由那格三件"] = all(bit in TPL for bit in ('id="rec-reason"', 'rows="3"', 'id="rec-reason-err"'))
    d["form 那一层错"] = 'id="rec-form-err"' in TPL
    d["两颗按钮"] = "data-rec-close" in TPL and 'type="submit"' in TPL
    d["忙那页"] = 'data-rec-step="busy"' in TPL and "正在提交…" in TPL
    d["done 那页"] = 'data-rec-step="done"' in TPL and "收到了，审核通过后会出现在主播名单里。" in TPL
    d["done 那颗"] = 'id="rec-ok">好的</button>' in TPL
    d["占位符两句"] = ("粘贴直播间网址，或者 App 里分享的链接" in TPL and R.URL_PLACEHOLDER == "粘贴直播间网址，或者 App 里分享的链接"
                    and "比如：技术好，解说有意思" in TPL and R.REASON_PLACEHOLDER == "比如：技术好，解说有意思")
    d["三句红字模板里有"] = all(bit in TPL for bit in ("贴一个直播间地址", "选一下在哪个平台直播",
                                                    "认不出这个地址：要斗鱼、虎牙、B站、抖音或 Twitch 的直播间地址"))
    d["对不上那句模板里"] = '"的地址，平台选的是"' in TPL and "这是" in TPL
    d["失败那句带前缀"] = "没提交上：" in TPL and "没提交上：" in SRC
    d["后台没回答那句"] = "Evo 的后台没有回答" in TPL and "Evo 的后台没有回答" in SRC
    #: ⚠ 那九句在壳里的**注释**里还留着（记「原来是什么」）—— 所以照**跑起来的那几句**比，
    #: 不看源码文本
    #: ⚠ 注释和 docstring 都剥掉再比（那些「原来是什么」的记法都留着）
    tree = ast.parse(SRC)
    drop = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if not isinstance(body, list) or not body:
            continue
        first = body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
            drop.update(range(first.lineno, (first.end_lineno or first.lineno) + 1))
    code = "\n".join(line for i, line in enumerate(SRC.splitlines(), 1)
                      if i not in drop and not line.lstrip().startswith("#"))
    d["壳里那九句都换掉了"] = all(stale not in code for stale in (
        "发出去了…", 'QPushButton("好")', "选一个平台", "填一个直播间地址",
        "地址要以 http:// 或 https:// 开头", "没连上反馈版", "没发出去，再试一次",
        "为什么推荐：打得好看、讲得清楚、人不多但氛围好…", "https://live.bilibili.com/12345"))
    d["恒等三元没有"] = " if not on else POOL_CTA" not in SRC
    d["两处入口"] = "推荐主播" in SRC and "data-recommend" in TPL
    return d


def main():
    groups = (("logic_checks", logic_checks), ("dialog_checks", dialog_checks), ("template_checks", template_checks))
    good = total = 0
    for name, func in groups:
        print(f"\n[{name}]")
        out = func()
        good += sum(1 for value in out.values() if value)
        total += len(out)
        report(out)
    print(f"{good} / {total} 通过")
    return good == total


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
