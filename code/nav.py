"""侧边栏的导航项（页面端点名 + 显示名）和它在面板里的网址：网页侧边栏和 Qt 壳共用一份。

2026-12-18 从 `panel_common.py` 拆出来：Qt 壳只要这九项，不该为了读一个元组把 flask、
account_store、calibration 全拉进启动路径（实测省 0.15 秒）。`panel_common` 改成
`from nav import NAV` 再导出去，老代码和测试里的 `panel_common.NAV` 照旧能用。
"""

#: (页面端点名, 显示名)。顺序也决定切换页面时，选中标签的底色从哪边滑过来。
#: 「赛季」页 2026-12-03 并进数据页（数据页最上面的「赛季」标签，地址还是 /seasons；
#: 用户定的，给侧边栏的赞助位腾地方）
NAV = (("overview", "总览"), ("matches", "战绩"), ("recordings.page", "录像"), ("stats", "数据"),
       ("packs.page", "开箱"), ("esports.page", "电竞"), ("tools.page", "工具"), ("feedback.page", "反馈"),
       ("settings.page", "设置"))

#: 端点名 → 面板的网址（Qt 壳的占位页「在浏览器里打开」用；总览是根）
PAGES_URL = {key: ("/" if key == "overview" else "/" + key.split(".")[0]) for key, _ in NAV}

#: 端点名 → 显示名
TITLES = dict(NAV)

# 侧边栏每一项的图标：SVG 的 <path> / <rect> / <circle> 片段（不含 <svg> 外壳），
# 外壳的属性在 ICON_SVG 里（24×24 的 viewBox、2 像素的描边、圆头圆角）。
# 2026-12-18 从 panel/templates/_side.html 的 Jinja 字典挪过来，为的是网页和 Qt 壳用同一份：
# 网页那边 panel_app 把它塞进模板全局（app.jinja_env.globals["nav_icons"]），
# Qt 那边 qt_theme.icon_pixmap() 拿它画 QIcon。描边是 currentColor，颜色由外壳替换。
ICON_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 {vb} {vb}" '
            'fill="none" stroke="{color}" stroke-width="{stroke}" stroke-linecap="round" '
            'stroke-linejoin="round">{body}</svg>')

ICONS = {
    "overview": ('<rect x="3.5" y="3.5" width="7" height="7" rx="1.5"></rect>'
                 '<rect x="13.5" y="3.5" width="7" height="7" rx="1.5"></rect>'
                 '<rect x="3.5" y="13.5" width="7" height="7" rx="1.5"></rect>'
                 '<rect x="13.5" y="13.5" width="7" height="7" rx="1.5"></rect>'),
    "matches": ('<path d="M9 6h11"></path><path d="M9 12h11"></path><path d="M9 18h11"></path>'
                '<path d="M4.5 6h.01"></path><path d="M4.5 12h.01"></path><path d="M4.5 18h.01"></path>'),
    "recordings.page": '<rect x="3" y="6" width="13" height="12" rx="2"></rect><path d="M16 10.5 21 7.5v9l-5-3"></path>',
    "stats": ('<path d="M4 20h16"></path><path d="M7.5 16v-4"></path><path d="M12 16V6"></path>'
              '<path d="M16.5 16V9.5"></path>'),
    "packs.page": ('<path d="M12 3 21 7.5v9L12 21l-9-4.5v-9L12 3Z"></path>'
                   '<path d="M3 7.5 12 12l9-4.5M12 12v9M7.5 5.25l9 4.5"></path>'),
    "esports.page": ('<path d="M7.5 4h9v5.5a4.5 4.5 0 0 1 -9 0Z"></path>'
                     '<path d="M7.5 6H4.5v1a3.5 3.5 0 0 0 3.3 3.5"></path>'
                     '<path d="M16.5 6h3v1a3.5 3.5 0 0 1 -3.3 3.5"></path><path d="M12 14v3.5"></path>'
                     '<path d="M8 20.5h8"></path><path d="M9.5 17.5h5v3h-5Z"></path>'),
    "tools.page": ('<rect x="3" y="7.5" width="18" height="12.5" rx="2"></rect>'
                   '<path d="M8.5 7.5V5.5A1.5 1.5 0 0 1 10 4h4a1.5 1.5 0 0 1 1.5 1.5v2"></path>'
                   '<path d="M3 12.5h18"></path><path d="M10.5 12.5v2h3v-2"></path>'),
    "feedback.page": ('<path d="M20 15.5a2 2 0 0 1 -2 2H8.5L4 21V6a2 2 0 0 1 2 -2h12a2 2 0 0 1 2 2Z"></path>'
                      '<path d="M8.5 9h7"></path><path d="M8.5 12.5h4.5"></path>'),
    "settings.page": ('<path d="M4 7h9"></path><path d="M17 7h3"></path><path d="M4 17h3"></path>'
                      '<path d="M11 17h9"></path><circle cx="15" cy="7" r="2"></circle>'
                      '<circle cx="9" cy="17" r="2"></circle>'),
}

#: 侧边栏右上角主题按钮那两个（太阳 / 月亮，网页是 .icon-sun / .icon-moon 二选一显示）
THEME_ICONS = {
    "sun": ('<circle cx="12" cy="12" r="4.5"></circle><path d="M12 2.5v2"></path><path d="M12 19.5v2"></path>'
            '<path d="M4.5 12h-2"></path><path d="M21.5 12h-2"></path><path d="M6 6 4.6 4.6"></path>'
            '<path d="M19.4 19.4 18 18"></path><path d="M6 18 4.6 19.4"></path><path d="M19.4 4.6 18 6"></path>'),
    "moon": '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z"></path>',
}


def icon_svg(name, color="#000000", size=18):
    """一个图标的完整 SVG 文本（外壳 + 片段）。name 是端点名或者 THEME_ICONS 里的键。"""
    body = ICONS.get(name) or THEME_ICONS.get(name) or ""
    return svg(body, color=color, size=size)


def svg(body, color="#000000", size=18, viewbox=24, stroke=2):
    """SVG 外壳：24×24 的导航图标是 2 像素描边，标题栏那三颗 10×10 的是 1 像素。

    描边是 currentColor，画到 QIcon 上之前换成具体颜色（QSvgRenderer 不认 currentColor）。
    """
    return (ICON_SVG.format(size=size, color=color, stroke=stroke, vb=viewbox, body=body))