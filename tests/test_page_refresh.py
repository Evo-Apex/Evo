"""刷新按钮（panel/templates/_refresh.html、panel/static/refresh.js、base.html）：战绩、录像、总览、数据页各一个。

用户要的（2026-12-09）：停在战绩页时要切到别的页再切回来才刷新，希望页面上有个刷新按钮。不用截图，不开浏览器。
- 四页的标题行都有"刷新"（图标 + 文字，读屏软件念得出），是 <button type="button">（Enter、空格本来就能点）
- 脚本只引一次（base.html），四个页面都引到了；用的是 location.reload()，网址不动，所以筛选、赛季、页码、range 都保住
- 滚动位置：重新打开前后用 sessionStorage 记/还，key 里带 pathname+search（不同页、同一页不同筛选各记各的）
- 点下去按钮禁用、置 aria-busy、写"刷新中…"（防连点、防重复请求）
- 自动刷新只在战绩页、录像页有（默认关），门槛：前台、没有打开的弹窗/展开的框、光标不在输入框里、
  30 秒没人动、也没有改了还没提交的输入框；开关只记在这一页的会话里（sessionStorage），不写进设置
- 刷新不会把 flash 提示再弹一次（get_flashed_messages 读过就没了）
- 不联网、不加依赖：脚本里没有 fetch / XMLHttpRequest；按钮颜色全走现有的 .btn 和主题变量

运行：python tests/test_page_refresh.py
"""

import re
import sys
import tempfile
from pathlib import Path

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import panel_app
import storage

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "panel" / "static" / "refresh.js"
PAGES = {"/": "总览", "/matches": "战绩", "/stats": "数据", "/recordings": "录像"}
# 各页现有的标题 / 操作区：刷新按钮就放在这一排里
HOLDERS = {"/": 'class="page-tools"', "/matches": '<div class="filters">',
           "/stats": 'class="stats-top"', "/recordings": 'class="rec-head-side"'}


def box_of(page):
    """刷新控件那一段 HTML（<span class="refresh-box">、按钮、有的话还有"自动刷新"的勾）。"""
    found = re.search(r'<span class="refresh-box"[^>]*>.*?</button>(?:\s*<label.*?</label>)?\s*</span>', page, re.S)
    return found.group(0) if found else ""


def make_db():
    folder = Path(tempfile.mkdtemp(prefix="evo-refresh-"))
    path = folder / "evo.db"
    panel_app.app.config["DB"] = str(path)
    conn = storage.connect(path)
    ids = [storage.insert_match(conn, {"player_name": "Me", "ended_at": f"2026-12-09 20:{i:02d}:00",
                                       "placement": 3 + i, "kills": i, "damage": 700 + i,
                                       "mode": "ranked", "legend": "恶灵"}) for i in range(3)]
    conn.close()
    return path, ids


def page_checks(client, js, css):
    out = {}
    pages = {url: client.get(url).get_data(as_text=True) for url in PAGES}

    for url, name in PAGES.items():
        box = box_of(pages[url])
        out[f"{name}页：标题行里有一个\"刷新\"（图标 + 文字，读屏软件念得出；真 <button type=\"button\">，Enter、空格就能点）"] = (
            bool(box) and '<span data-refresh-label>刷新</span>' in box and "refresh-icon" in box
            and 'type="button"' in box and 'aria-busy="false"' in box and 'class="btn refresh-btn"' in box
            and 'stroke="currentColor"' in box)

    out["四个页面都放在自己现有的标题 / 操作区那一排（战绩页在筛选那一排、录像页在卡片标题旁、总览页最上面靠右、数据页和\"我的 / 全体玩家\"同行）"] = (
        all(HOLDERS[url] in pages[url].split(box_of(pages[url]))[0] for url in PAGES))

    out["脚本只引一次、四页都引到了（base.html 里引一次，哪一页放按钮哪一页就能用，逻辑不用每页抄一遍）"] = (
        JS.is_file() and all(pages[url].count('src="/static/refresh.js"') == 1 for url in PAGES))

    out["刷新用 location.reload()：网址不动，筛选、赛季、页码、range 全在网址里，自然保住（脚本不自己拼网址）"] = (
        "location.reload()" in js and "location.href" not in js and "URLSearchParams" not in js
        and "location.search =" not in js)

    out["点下去先禁用、置 aria-busy、写\"刷新中…\"（防连点、防重复请求），等一帧再换页"] = (
        "btn.disabled = true" in js and 'setAttribute("aria-busy", "true")' in js
        and '"刷新中…"' in js and "requestAnimationFrame" in js and "if (busy) return" in js)

    out["滚动位置：重新打开前记、画好以后还，key 里带 pathname+search（不同页、同一页不同筛选各记各的，不串味）"] = (
        'SCROLL_KEY = "evo-refresh-scroll"' in js and "location.pathname + location.search" in js
        and "saved[0] !== here()" in js and "scrollTop" in js and "sessionStorage" in js)

    out["自动刷新只在战绩页、录像页（默认关，勾是空的）；总览页、数据页没有这个开关"] = (
        "data-refresh-auto" in pages["/matches"] and "data-refresh-auto" in pages["/recordings"]
        and "data-refresh-auto" not in pages["/"] and "data-refresh-auto" not in pages["/stats"]
        and 'data-refresh="auto"' in pages["/matches"] and 'data-refresh="manual"' in pages["/"])

    out["自动刷新的门槛：每 60 秒一次；页面在前台、没有打开的弹窗 / 展开的框 / 打开的菜单、光标不在输入框里、30 秒没人动、也没有改了没提交的输入框"] = (
        "EVERY = 60000" in js and "IDLE = 30000" in js and 'document.visibilityState !== "visible"' in js
        and "dialog[open]" in js and "details[open]" in js and 'focused.matches("input, select, textarea")' in js
        and "Date.now() - lastActive < IDLE" in js and "el.value !== el.defaultValue" in js)

    out["自动刷新开关只记在这一页的会话里（sessionStorage、按 pathname 分开），不写进设置、不改识别和录像"] = (
        'AUTO_PREFIX = "evo-refresh-auto:"' in js and "sessionStorage.setItem(autoKey()" in js
        and "localStorage" not in js and "app_settings" not in js and '"/settings' not in js)

    out["不联网、不加依赖：脚本里没有 fetch / XMLHttpRequest / import（只是重新打开这一页）"] = (
        "fetch(" not in js and "XMLHttpRequest" not in js and "import " not in js and "require(" not in js)

    out["按钮、勾都沿用现有的 .btn / .check 和主题变量（深浅两套都不用另写颜色）"] = (
        ".refresh-box" in css and ".refresh-icon" in css and ".page-tools" in css
        and not re.search(r"\.refresh-[^{]*\{[^}]*(#[0-9a-fA-F]{3,6}|rgb\()", css))
    return out


def flash_checks(client, token, match_id):
    """刷新（= 重新 GET 这一页）不会再弹一次"已删除……"：flash 是 get_flashed_messages 取的，读过就没了。"""
    client.post(f"/matches/{match_id}/delete", data={"token": token})
    first = client.get("/matches").get_data(as_text=True)
    again = client.get("/matches").get_data(as_text=True)  # 面板上的"刷新"就是这个 GET
    return {"刷新不会把 flash 提示重复弹出来：刚删完的那条只出现一次": (
        f"已删除第 {match_id} 号对局" in first and f"已删除第 {match_id} 号对局" not in again)}


def fresh_checks(client, path, match_id):
    """刷新后看到的是最新的数据：数据库现读，没有服务端缓存（删掉的那一局再 GET 就不在页面上）。"""
    conn = storage.connect(path)
    left = conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
    conn.close()
    page = client.get("/matches").get_data(as_text=True)
    return {f"刷新后看到的是最新的数据：删掉一局以后再 GET 那一局就不在页面上（数据库现读、没有服务端缓存；还剩 {left} 局）": (
        left == 2 and f'id="m{match_id}"' not in page)}


def main():
    path, ids = make_db()
    client = panel_app.app.test_client()
    token = panel_app.app.config["TOKEN"]
    js = JS.read_text(encoding="utf-8")
    css = (ROOT / "panel" / "static" / "style.css").read_text(encoding="utf-8")
    out = {}
    out.update(page_checks(client, js, css))
    out.update(flash_checks(client, token, ids[2]))
    out.update(fresh_checks(client, path, ids[2]))
    return report(out)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
