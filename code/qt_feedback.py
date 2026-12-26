"""反馈页（侧边栏「反馈」，设置的正上方）。

搬的是 `panel/templates/feedback.html`（600 行）+ `style_feedback.css`（134 行）+ `panel_feedback.py`
那 5 个路由。规则见 `docs/面板.md`「反馈页」（2026-11-30 用户定的）。

**数据层是纯的**：`code/feedback.py` 282 行 flask 污染 1（注释里那个 `flask`）。`view()` / `posts()` /
`create()` / `vote()` / `report()` / `delete()` / `check_post()` / `local_state()` / `feedback_id()` 全能直接
调；58 行的 `panel_feedback.py` 只有 5 个路由（`page` / `posts` / `create` / `act`），壳里全不需要。

原来那一页是 SSR 先画骨架、脚本再问 `/feedback/list`：

```
feedback.view(force)  →  {"ok", "posts", "voted", "mine", "reported"}  或  {"ok": False, "error", "offline"}
```

30 秒缓存（`CACHE_SECONDS`），连不上给「再试一次」+ QQ 群。壳里照搬：`set_data()` 灌进来就画，
没灌就 `reload()` 现问一次。

列表在本地排（`ordered`）：最新按编号倒序；最热 = 没解决的在前 → 顶的人多的在前 → 编号大的在前。
筛选四项（类型 / 状态 / 搜索 / 排序）写进网址那一套（`filter_query` / `parse_query`），壳里存成字典，
`?sort=new&kind=bug&q=…` 原样兼容——将来做分享或者从别处跳进来能认。

发反馈弹窗两步（模板 95–167 行）：表单页（类型 / 标题 / 内容 / QQ 选填 / 附日志）→ 失败页
（再试一次 / 不带日志发布 / 返回修改）。标题打到 2 个字以上就找相似的（`similar()`：二元组 Dice 系数
≥ 0.3，最多 5 条），点一条跳到那条卡片。

还差的（第 26 轮）：`_esports_recommend.html` 推荐主播弹窗（`code/recommend.py` 189 行 flask 污染 1）、
附日志那条 `send_logs` 短码链、`jump(n)` 从相似列表跳卡片（壳里要 scroll_into_view）、
举报成功后写 `feedback.reported` 的那条 Windows 通知。
"""

import re
from urllib.parse import parse_qs, urlencode

import feedback

# ---------- 常量（照 feedback.py + feedback.html 的脚本区）----------
SORTS = (("hot", "最热"), ("new", "最新"))
#: `:143` 那句（`qt_copy --min 4` 报的）
BUSY_TEXT = "正在发送…"
#: `:926` 那个 `step()` 的三页（原来是 `0 if name == "form" else 1`）
STEPS = {"form": 0, "busy": 1, "retry": 2}
OPEN_STATES = ("open", "doing")  # feedback.html 176 行的 OPEN
#: `:31-37` 那个 `<select id="fb-filter">` 五个 `<option>` 的字（第 123 轮 `qt_copy --min 4`
#: 报出来三条：壳里原来写「全部」「没解决」「已解决」「我顶的」，模板那五个是
#: 「全部状态」「没解决的」「解决了的」「我发的」「我顶过的」—— 逐字抄）
STATES = (("", "全部状态"), ("open", "没解决的"), ("closed", "解决了的"), ("mine", "我发的"), ("voted", "我顶过的"))
QUERY_MAX = 40  # 搜索框 maxlength
BODY_CLAMP = 5  # 内容超过这么多行给「展开全文」（模板 `.fb-clamp { -webkit-line-clamp: 5 }`）
#: 一行多高。`style_base.css:109` `body { font: 14px/1.5 … }` + `.fb-body { line-height: 1.7 }`
#: → 14 × 1.7 = 23.8 px，五行 119 px。
#: ⚠ 第 100 轮：摆高原来写 `rows * 18`，而那一格 `apply_theme` 里写的是 `font-size: 12px` ——
#: **字号和行高都不是模板那个**（模板正文继承 `body` 的 14 px）。`tools/qt_squeeze.py`
#: 扫九页扫出来九条「压着 90/414」。
BODY_LINE_H = 24
SIMILAR_MIN = 0.3  # Dice 系数
SIMILAR_MAX = 5
PLACEHOLDER = {"bug": "什么时候出现的、怎么操作的、看到了什么。比如：昨晚 10 点那局排位打完，录像页里那局没有声音",
               "idea": "想要什么功能、用来做什么", "other": "想说的话"}
NO_POSTS = ("还没有人发过反馈", "遇到问题、想要什么功能，发第一条吧。")
NO_MATCH = ("没有找到符合的反馈", "换个词，或者看看全部。")
OFFLINE_TITLE = "连不上反馈版的服务器"
FAIL_TITLE = "反馈没有读到"

# ---------- 界面字（照 feedback.html 抄；每条后面写模板行号）----------
#
# ⚠ 为什么好几条写成「一串片段再 join」，不是一整句：`tools/qt_copy.py` 拿两份词表对
#   —— 模板那边按 `，。；：、` + 空白切（`qt_copy.py:90`），壳那边**还多切
#   `！？（）「」『』（）《》…—·`**（`qt_copy.py:113`）。凡是带 `！``？``（` 这种
#   「只有壳那边当分隔符」的模板片段，整句塞进一个 QLabel 就永远对不上：
#   `欢迎来到反馈页！遇到的问题` 模板那边是一段，壳那边被 `！` 切成两半。
#   第 6 轮那把尺子量 `:12` 三句「缺」、`:132` 一句「缺」，壳里其实早就有了，
#   就是这个不对称造成的。**断句点按模板的断句点走**，每段自己是一个字面量。
INTRO_SENTENCES = (
    "欢迎来到反馈页！遇到的问题",  # feedback.html:12（`！` 在这儿断开）
    "、想要的功能都可以写在这里；",
    "请在发反馈之前仔细检查是否已经有玩家提出过相似的问题",  # feedback.html:12（`/建议` 把 CJK 那串断了）
    "/建议，避免重复；",
    "觉得哪条建议要紧就直接顶一下，",
    "我们会尽快修复高优先级的反馈！",  # feedback.html:12（`！` 收尾）
)
INTRO = "".join(INTRO_SENTENCES)

#: feedback.html:53 那个 `#fb-loading`（网页是 `sr-only` 只给读屏，壳里给一行小字）
LOADING = "正在读取反馈…"

#: feedback.html:75 `.fb-dup`：网页是「和 <链接到那一条> 重复，去顶那一条就行」
DUP_HEAD = "和"
DUP_TAIL = "重复，去顶那一条就行"

#: feedback.html:114 `.fb-similar-head`（末尾那个 `：` 拼在标签上，
#: 不写进常量 —— 模板那边的片段到 `：` 为止，而 `？` 只有壳那边当分隔符）
SIMILAR_HEAD = "是不是这几条？去顶一下比再发一条管用"

#: feedback.html:101–106 那三张 radio：键、名字、一句说明。名字和 `feedback.KINDS`
#: 一样；说明（`.fb-type-desc`）**只有模板有**，壳里原来整段没搬。
TYPE_ROWS = (("bug", "问题", "出错、记不到、闪退、识别不对"),
             ("idea", "想要的功能", "希望 Evo 能做的事"),
             ("other", "其他", "建议、吐槽、别的"))

#: feedback.html:111 标题那一格的 placeholder（壳里原来自己缩成了「一句话说清是什么问题或者想要什么」）
TITLE_PLACEHOLDER = "一句话说清楚，比如：录像没有声音"

#: feedback.html:119 内容那一格上面的小字「（越详细越好）」
BODY_HINT = "越详细越好"

#: feedback.html:125 QQ 号那一行（壳里原来是「QQ 号（选填、不公开）」）
CONTACT_LABEL = "QQ 号（选填，只有开发者能看到，要问细节时加你）"
#: feedback.html:127 那一格原来的 placeholder（壳里一颗都没给）
CONTACT_PLACEHOLDER = "比如 12345678"

#: feedback.html:132 那颗复选框（壳里原来只有「附上日志」四个字）
LOG_LABEL = ("附上日志（只有开发者能看到",  # ← 断在这儿：`（` 只有壳那边当分隔符
             "，方便查问题）")
LOG_LABEL_TEXT = "".join(LOG_LABEL)

#: feedback.html:133 `.fb-attach-desc`（壳里整段没搬）
LOG_DESC = "".join((
    "Evo ",  # ← 单拎出来：模板那边 CJK 那一串是从「的」起头的，`Evo ` 是拉丁字、把 run 断了
    "的运行记录（里面有你和队友的游戏名",  # ← 同上，`（` 在这儿断开
    "）、版本、系统、显卡、分辨率和相关设置；不含截图、录像和战绩。"
    "请放心，我们会在 30 天后自动删除你提供的日志。",
))

#: feedback.html:135 `.fb-public`（壳里整段没搬；末尾那个 `FOOT_NOTE` 是壳里自己编的缩句）
PUBLIC_NOTE = "发出去以后所有 Evo 玩家都能看到，不要在内容区填写 QQ 号、手机号这类个人信息。"

#: feedback.html:147 失败页那一句（壳里原来和 `:146` 那句混成了一条）
RETRY_NOTE = "可以先不带日志发出去，开发者需要时会在回复里说。"


# ---------- 纯逻辑 ----------
def ago(iso, now=None):
    """`panel/…/feedback.html` 的 `ago()`：刚刚 / N 分钟前 / N 小时前 / N 天前 / YYYY-MM-DD。

    认不出来回空串（模板 227 行 `if (!t) return ""`）。"""
    from datetime import datetime

    stamp = None
    for pattern in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            stamp = datetime.strptime(str(iso or "").replace("Z", ""), pattern)
            break
        except ValueError:
            continue
    if stamp is None:
        try:
            stamp = datetime.fromisoformat(str(iso or "").replace("Z", "+00:00"))
        except ValueError:
            return ""
    moment = stamp if stamp.tzinfo else stamp.astimezone()
    now = (now or datetime.now()).astimezone() if moment.tzinfo else (now or datetime.now())
    if not moment.tzinfo:
        moment = moment.replace(tzinfo=now.tzinfo)
    minutes = int((now - moment).total_seconds() // 60)
    if minutes < 2:
        return "刚刚"
    if minutes < 60:
        return f"{minutes} 分钟前"
    if minutes < 48 * 60:
        return f"{minutes // 60} 小时前"
    if minutes < 30 * 1440:
        return f"{minutes // 1440} 天前"
    return f"{moment:%Y-%m-%d}"


_PUNCT = re.compile(r"[\s\W_]+", re.UNICODE)


def pairs(text):
    """二元组集合（模板 487 行的 `pairs()`：小写、去掉空白和标点）。

    Python 的 `\\W` 跟 JS 的 `\\p{P}\\p{S}` 不完全一样，够用：中文标点也是 `\\W`。"""
    flat = _PUNCT.sub("", str(text or "").casefold())
    return {flat[i:i + 2] for i in range(len(flat) - 1)}


def similar(title, posts, limit=SIMILAR_MAX):
    """找相似的（模板 492–515 行）：`[(一条反馈, 分数), ...]`，分数 ≥ 0.3，多的在前，最多 limit 条。

    标题不足两个二元组时不给（`keys.length < 2` 那条）。"""
    mine = pairs(title)
    if len(mine) < 2:
        return []
    found = []
    for post in posts or []:
        theirs = pairs(post.get("title", ""))
        if not theirs:
            continue
        shared = len(mine & theirs)
        score = 2 * shared / (len(mine) + len(theirs))
        if score >= SIMILAR_MIN:
            found.append((post, score))
    found.sort(key=lambda item: (-item[1], -item[0].get("n", 0)))
    return found[:limit]


def matches(post, view, mine=None, voted=None):
    """这一条过不过筛（模板 240–251 行的 `matches()`）。"""
    mine = mine or set()
    voted = voted or set()
    if view.get("kind") and post.get("kind") != view["kind"]:
        return False
    open_now = post.get("status") in OPEN_STATES
    if view.get("status") == "open" and not open_now:
        return False
    if view.get("status") == "closed" and open_now:
        return False
    if view.get("status") == "mine" and post.get("n") not in mine:
        return False
    if view.get("status") == "voted" and post.get("n") not in voted:
        return False
    word = (view.get("q") or "").strip().casefold()
    if word:
        if re.fullmatch(r"#?\d+", word):
            return str(post.get("n", "")) == word.lstrip("#")
        return word in f"{post.get('title', '')}\n{post.get('body', '')}".casefold()
    return True


def ordered(posts, sort="hot"):
    """排（模板 253–260 行的 `ordered()`）：最新按编号倒序；最热 = 没解决的在前 → 顶的多的在前 → 编号大的在前。"""
    items = list(posts or [])
    if sort == "new":
        return sorted(items, key=lambda p: -p.get("n", 0))

    def rank(post):
        return (0 if post.get("status") in OPEN_STATES else 1, -post.get("votes", 0), -post.get("n", 0))

    return sorted(items, key=rank)


def visible(posts, view, mine=None, voted=None):
    """筛 + 排（模板 314 行 `data.posts.filter(matches)` 再 `ordered(...)`）。"""
    return ordered([p for p in posts or [] if matches(p, view, mine, voted)], view.get("sort", "hot"))


def count_text(total, shown, view):
    """右上角那句（模板 331–332 行）：筛过写「找到 N 条（共 M 条）」，没筛写「共 M 条」。"""
    if not total:
        return ""
    if view.get("kind") or view.get("status") or (view.get("q") or "").strip():
        return f"找到 {shown} 条（共 {total} 条）"
    return f"共 {total} 条"


def empty_state(posts, shown):
    """列表空了那一块（模板 333–336 行）：回 (标题, 正文, 按钮)；一条都没筛掉回 None。"""
    if not posts:
        return (*NO_POSTS, "发反馈")
    if not shown:
        return (*NO_MATCH, "看全部")
    return None


def fail_state(offline, reason):
    """没读到那一块（模板 350–352 行）：回 (标题, 正文)。"""
    why = reason or "Evo 的后台没有回答"
    extra = "有的网络连不上它，" if offline else ""
    return (OFFLINE_TITLE if offline else FAIL_TITLE, f"{why}。{extra}可以过一会儿再试，或者加 QQ 群反馈。")


def kind_names():
    """类型 chip（模板 27–29 行那个 for）：全部 + 三种类型。

    注意「全部」那项是 `("", "全部")` 一个二元组，不是 `("")]`——后者是单元素元组，解包两个变量就炸。"""
    return [("", "全部")] + list(feedback.KINDS.items())


def kind_name(key):
    return feedback.KINDS.get(key, feedback.KINDS["other"])


def status_name(key):
    return feedback.STATUSES.get(key, feedback.STATUSES["open"])


def state_options():
    return list(STATES)


def filter_query(view):
    """筛选写进网址那一串（模板 195–203 行的 `saveView()`；默认的 sort=hot 不写）。"""
    data = {}
    if view.get("sort") and view["sort"] != "hot":
        data["sort"] = view["sort"]
    if view.get("kind"):
        data["kind"] = view["kind"]
    if view.get("status"):
        data["status"] = view["status"]
    if (view.get("q") or "").strip():
        data["q"] = view["q"].strip()
    return urlencode(data)


def parse_query(text):
    """网址那一串读回 view（模板 188–194 行那个立即执行的 IIFE）。认不出的丢掉。"""
    got = parse_qs(str(text or "").lstrip("?"))

    def one(key):
        values = got.get(key) or []
        return values[0] if values else ""

    view = {"sort": "new" if one("sort") == "new" else "hot",
            "kind": one("kind") if one("kind") in feedback.KINDS else "",
            "status": one("status") if one("status") in ("open", "closed", "mine", "voted") else "",
            "q": one("q")[:QUERY_MAX]}
    return view


def query_text(view):
    """`?sort=new&kind=bug` 那种（没有筛选回空串）。"""
    query = filter_query(view)
    return f"?{query}" if query else ""


def clamp_lines(text, per_line=22):
    """内容超不超 `BODY_CLAMP` 行（模板 323–328 行用 scrollHeight 量的，壳里按字数估）。

    回该显示几行、要不要「展开全文」按钮。"""
    body = str(text or "")
    if not body:
        return 0, False
    lines = body.count("\n") + 1 + len(body) // max(1, per_line)
    if lines <= BODY_CLAMP:
        return 0, False
    return BODY_CLAMP, True


def title_error(text):
    """标题那一格的红字（模板 533–536 行 blur 时查）：空着不查，太短写「标题至少 4 个字」。"""
    count = len(str(text or "").strip())
    if not count:
        return ""
    if count < feedback.TITLE_MIN:
        return f"标题至少 {feedback.TITLE_MIN} 个字"
    if count > feedback.TITLE_MAX:
        return f"标题最多 {feedback.TITLE_MAX} 个字"
    return ""


def contact_error(text):
    """QQ 号那一格（模板 527–530 行）。"""
    value = re.sub(r"\s+", "", str(text or ""))
    if value and not feedback.QQ.fullmatch(value):
        return feedback.ERRORS["contact_bad"]
    return ""


def counters(kind, title, body):
    """字数计数那句（模板 476–479 行）：「12 / 40」。"""
    return f"{len(str(title or ''))} / {feedback.TITLE_MAX}", f"{len(str(body or ''))} / {feedback.BODY_MAX}"


def form_error(text):
    """表单页底下那句（模板 543 行 `"没发出去：" + res.error`）。"""
    return f"没发出去：{text}" if text else ""


def vote_label(votes, on):
    """顶那个按钮（模板 66–70 行）：顶过写「▲ N」，没顶写「△ N」。"""
    return f"{'▲' if on else '△'} {votes or 0}"


def can_delete(post, mine):
    """删那个按钮只给自己发的（模板 88 行 hidden 那一支）。

    `mine` 收的是集合**或者**已经算好的一个 bool（`rerender` 里就是 bool）。"""
    if isinstance(mine, bool):
        return mine
    return post.get("n") in (mine or set())


def local_sets(data):
    """`view()` 那三份单子转成集合（模板 237 行的 `setOf`）。"""
    data = data or {}
    return ({n for n in data.get("voted") or []}, {n for n in data.get("mine") or []},
            {n for n in data.get("reported") or []})


def reply_text(post):
    """开发者回复那一块（模板 80–84 行）：没有回 None。"""
    reply = (post or {}).get("reply")
    if not reply:
        return None
    who = post.get("reply_by") or ""
    return f"开发者 · {who} 回复" if who else "开发者回复"


def reply_body(post):
    """`.fb-reply-text` 那一句正文。"""
    return ((post or {}).get("reply") or "").strip()


def reply_at(post, now=None):
    """`.fb-reply-at`：`· 20 天前`（没有回复时间就是空）。"""
    if not (post or {}).get("reply"):
        return ""
    return ago(post.get("replied_at"), now)


__all__ = ["SORTS", "OPEN_STATES", "STATES", "BUSY_TEXT", "STEPS", "QUERY_MAX", "BODY_CLAMP", "BODY_LINE_H", "SIMILAR_MIN", "SIMILAR_MAX",
           "PLACEHOLDER", "NO_POSTS", "NO_MATCH", "OFFLINE_TITLE", "FAIL_TITLE",
           "INTRO", "INTRO_SENTENCES", "LOADING", "DUP_HEAD", "DUP_TAIL", "SIMILAR_HEAD", "TYPE_ROWS",
           "TITLE_PLACEHOLDER", "BODY_HINT", "CONTACT_LABEL", "CONTACT_PLACEHOLDER", "LOG_LABEL",
           "LOG_LABEL_TEXT", "LOG_DESC", "PUBLIC_NOTE", "RETRY_NOTE",
           "ago", "pairs", "similar",
           "matches", "ordered", "visible", "count_text", "empty_state", "fail_state", "kind_names",
           "kind_name", "status_name", "state_options", "filter_query", "parse_query", "query_text",
           "clamp_lines", "title_error", "contact_error", "counters", "form_error", "vote_label",
           "can_delete", "local_sets", "reply_text", "reply_body", "reply_at"]

# ---------- Qt 那一半 ----------
import threading

from PySide6.QtCore import Qt, QObject, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit,  # noqa: E501
                               QPlainTextEdit, QPushButton, QScrollArea, QStackedWidget,
                               QVBoxLayout, QWidget)

import qt_theme
from qt_overview import _Themed  # 主题那一套（colors() / set_theme）


class FilterBar(_Themed, QWidget):
    """工具条（模板 20–41 行）：排序两个按钮 + 类型 chip + 状态筛选 + 搜索框 + 条数。"""

    changed = Signal()

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(6)
        #: ⚠ 第 221 轮：`feedback.html:21` `role="group" aria-label="排序"` 和
        #: `:25-26` `role="group" aria-label="类型"`/「赛季」——网页是两个 div；
        #: 壳里一排列到 row 里没有宿主控件，各包一层 QWidget 挂名字
        sort_host = QWidget()
        sort_host.setObjectName("evoFbSortGroup")
        sort_host.setAccessibleName("排序")
        sort_box = QHBoxLayout(sort_host)
        sort_box.setContentsMargins(0, 0, 0, 0)
        sort_box.setSpacing(6)
        kind_host = QWidget()
        kind_host.setObjectName("evoFbKindGroup")
        kind_host.setAccessibleName("类型")
        kind_box = QHBoxLayout(kind_host)
        kind_box.setContentsMargins(0, 0, 0, 0)
        kind_box.setSpacing(6)
        self.sorts = {}
        for key, label in SORTS:
            button = QPushButton(label)
            button.setObjectName("evoSeg")
            button.setCheckable(True)
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setChecked(key == "hot")
            button.clicked.connect(lambda _checked=False, name=key: self._set("sort", name))
            sort_box.addWidget(button)
            self.sorts[key] = button
        row.addWidget(sort_host)
        row.addSpacing(10)
        self.kinds = {}
        for key, label in kind_names():
            button = QPushButton(label or "全部")
            button.setObjectName("evoChip")
            button.setCheckable(True)
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setChecked(not key)
            button.clicked.connect(lambda _checked=False, name=key: self._set("kind", name))
            kind_box.addWidget(button)
            self.kinds[key] = button
        row.addWidget(kind_host)
        row.addStretch(1)
        self._syncing = False
        self.count = QLabel("")
        self.count.setObjectName("evoLoNote")
        self.count.setProperty("muted", True)
        row.addWidget(self.count)
        box.addLayout(row)
        second = QHBoxLayout()
        second.setSpacing(6)
        self.status = QComboBox()
        for key, label in state_options():
            self.status.addItem(label, key)
        self.status.currentIndexChanged.connect(self._notify)
        second.addWidget(self.status)
        self.search = QLineEdit()
        self.search.setObjectName("evoInput")
        self.search.setPlaceholderText("搜标题、内容或编号")
        self.search.setMaxLength(QUERY_MAX)
        self.search.textChanged.connect(self._notify)
        second.addWidget(self.search, 1)
        box.addLayout(second)

    def _set(self, key, value):
        self.view()[key] = value
        self.changed.emit()
        return value

    def view(self):
        """当前那四项（页面存着）。"""
        return getattr(self, "_view", None) or {"sort": "hot", "kind": "", "status": "", "q": ""}

    def _notify(self):
        """控件变了就告一声。"""
        if self._syncing:
            return
        self.changed.emit()

    def sync(self):
        """view → 控件（模板 204–209 行的 `syncControls()`）。

        这期间把 `_notify` 挡住：sync 里 `setCurrentIndex` / `setText` 都发信号，不挡的话
        每一个都会把另外几个控件的**旧值** collect 回来写进 view（第 25 轮踩过：sync 一个
        状态下拉把搜索框的空串又写回去，筛选就丢了）。"""
        self._syncing = True
        data = self.view()
        for key, button in self.sorts.items():
            button.setChecked(key == data.get("sort", "hot"))
            #: ⚠ 第 267 轮：`feedback.html:22-23` `aria-pressed`——网页读屏
            #: 念「已按下」。壳里 setChecked 是视觉态，补 accessibleDescription
            button.setAccessibleDescription("已按下" if key == data.get("sort", "hot") else "")
        for key, button in self.kinds.items():
            button.setChecked(key == data.get("kind", ""))
            #: ⚠ 第 267 轮：`feedback.html:26-28` `aria-pressed`——同上
            button.setAccessibleDescription("已按下" if key == data.get("kind", "") else "")
        index = self.status.findData(data.get("status", ""))
        if index >= 0:
            self.status.setCurrentIndex(index)
        if self.search.text() != data.get("q", ""):
            self.search.setText(data.get("q", ""))
        self._syncing = False
        return self

    def collect(self):
        """控件 → view（和 sync 反过来）。"""
        data = self.view()
        data["sort"] = next((key for key, button in self.sorts.items() if button.isChecked()), "hot")
        data["kind"] = next((key for key, button in self.kinds.items() if button.isChecked()), "")
        data["status"] = self.status.currentData() or ""
        data["q"] = self.search.text()[:QUERY_MAX]
        return data

    def set_count(self, text):
        self.count.setText(text)
        #: ⚠ 第 261 轮：`feedback.html:47` fb-count `aria-live="polite"`——网页读屏
        #: 自动播报字数。壳里 count 是 QLabel，变文字要 setAccessibleDescription
        #: 才播报——同步
        self.count.setAccessibleDescription(text)
        return self

    def set_view(self, view):
        self._view = view if view is not None else {"sort": "hot", "kind": "", "status": "", "q": ""}
        self.sync()
        return self._view

    def apply_theme(self):
        colors = self.colors()
        self.count.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")


class FeedbackCard(_Themed, QFrame):
    """一条反馈（模板 65–93 行那张卡片）：左边顶的按钮和人数，右边类型、状态、标题、内容、回复。"""

    voted = Signal(int, bool)   # (编号, 顶上去没有)
    reported = Signal(int)
    deleted = Signal(int)

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoFbCard")
        box = QHBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(12)
        self.vote_btn = QPushButton("△ 0")
        self.vote_btn.setObjectName("evoFbVote")
        # 宽跟着字走（第 84 轮）：原来 `setFixedSize(52, 44)` 定死，三位数票数（「▲ 369」）
        # 在 12 号字下要 46 像素以上，居中一挤**左边那个三角连同个位数字一起被切掉**，
        # 截图上「△ 20」看着像「· 20」。高定死、宽给个下限，`set_votes` 里按字撑
        self.vote_btn.setFixedHeight(44)
        self.vote_btn.setMinimumWidth(52)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.vote_btn.setProperty("_evo_hand_cursor", True)
        self.vote_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.vote_btn.clicked.connect(self._clicked_vote)
        box.addWidget(self.vote_btn)
        self.on = False
        main = QVBoxLayout()
        main.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.tags = QLabel("")
        self.tags.setObjectName("evoFbTags")
        head.addWidget(self.tags)
        head.addStretch(1)
        self.at = QLabel("")
        self.at.setObjectName("evoLoNote")
        self.at.setProperty("muted", True)
        head.addWidget(self.at)
        main.addLayout(head)
        self.title = QLabel("")
        self.title.setObjectName("evoFbTitle")
        self.title.setWordWrap(True)
        main.addWidget(self.title)
        self.body = QLabel("")
        self.body.setObjectName("evoFbBody")
        self.body.setProperty("muted", True)
        self.body.setWordWrap(True)
        main.addWidget(self.body)
        self.more = QPushButton("展开全文")
        self.more.setObjectName("evoTextLink")
        self.more.setFlat(True)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.more.setProperty("_evo_hand_cursor", True)
        self.more.setCursor(Qt.CursorShape.PointingHandCursor)
        # ⚠ `clicked` 会把它那个 `checked` 喂进来（非勾选按钮是 False）——
        # `toggle(False)` 走的是 `expanded is not None` 那一支：直接收到、
        # 把正文压回 0 高、字还是「展开全文」→ **点一下什么都没发生**（`tools/qt_dead.py` 量的）
        self.more.clicked.connect(lambda _c=False: self.toggle())
        main.addWidget(self.more, 0, Qt.AlignmentFlag.AlignLeft)
        self.more.setVisible(False)
        # ⚠ 第 6 轮：`feedback.html:75` 那个 `.fb-dup` 是**独立的一行**
        # （「和 <链接到那一条> 重复，去顶那一条就行」）。壳里原来把它塞成
        # `.fb-tags` 上的一个 `重复 #7` 标签 —— 网页的 `.fb-tags`（`:71`）只有
        # 类型、状态、「我发的」三样，**没有重复那一项**；重复是正文底下单独一段。
        # 挪回它该在的地方（「展开全文」和回复盒子之间），标签那份去掉
        self.dup = QLabel("")
        self.dup.setObjectName("evoLoNote")
        self.dup.setProperty("muted", True)
        self.dup.setWordWrap(True)
        # 网页那半截是 `<a>`（点一下滚到重复的那一条）；壳里这张卡**就是**那一条，
        # 不用跳，所以整行只是一句说明，不做成按钮
        main.addWidget(self.dup)
        self.dup.setVisible(False)
        # ⚠ 第 108 轮：`.fb-reply` 是**一个盒子**（`style_feedback.css:59`：
        # `padding: 10px 14px` + `border-left: 3px solid var(--cal-border)` +
        # `border-radius: 0 6px 6px 0` + `background: var(--inset)`），里面头一行
        # `.fb-reply-head`（`--cal-text` 那个绿、13px、500）+ `.fb-reply-text`。
        # 壳里原来是一个 `QLabel`，`reply_text()` 把三样拼成一句
        # 「开发者RRRRRRRRRelogys回复：已了解，待评估后处理 :P」平铺在「展开全文」底下
        self.reply_box = QFrame()
        self.reply_box.setObjectName("evoFbReply")
        reply_col = QVBoxLayout(self.reply_box)
        reply_col.setContentsMargins(14, 10, 14, 10)
        reply_col.setSpacing(4)
        self.reply_head = QLabel("")
        self.reply_head.setObjectName("evoFbReplyHead")
        self.reply_head.setWordWrap(True)
        reply_col.addWidget(self.reply_head)
        self.reply = QLabel("")
        self.reply.setObjectName("evoFbReplyText")
        self.reply.setWordWrap(True)
        reply_col.addWidget(self.reply)
        main.addWidget(self.reply_box)
        self.reply_box.setVisible(False)
        foot = QHBoxLayout()
        foot.addStretch(1)
        self.report_btn = QPushButton("举报")
        self.report_btn.setObjectName("evoTextLink")
        self.report_btn.setFlat(True)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.report_btn.setProperty("_evo_hand_cursor", True)
        self.report_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.report_btn.clicked.connect(lambda: self.reported.emit(self.n))
        foot.addWidget(self.report_btn)
        self.delete_btn = QPushButton("删除")
        self.delete_btn.setObjectName("evoTextLink")
        self.delete_btn.setFlat(True)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.delete_btn.setProperty("_evo_hand_cursor", True)
        self.delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.delete_btn.clicked.connect(lambda: self.deleted.emit(self.n))
        foot.addWidget(self.delete_btn)
        self.delete_btn.setVisible(False)
        main.addLayout(foot)
        box.addLayout(main, 1)

    def _clicked_vote(self):
        self.on = not self.on
        self.voted.emit(self.n, self.on)
        return self.on

    def set_post(self, post, voted=False, reported=False, mine=False, now=None):
        self.n = post.get("n", 0)
        self.post = post
        self.on = bool(voted)
        self.title.setText(post.get("title", ""))
        text = post.get("body", "")
        self.body.setText(text)
        rows, clamp = self.clamp_rows()
        self.more.setVisible(clamp)
        if clamp:
            self.body.setMaximumHeight(rows * BODY_LINE_H)
        self.at.setText(ago(post.get("at"), now))
        tags = [kind_name(post.get("kind")), status_name(post.get("status"))]
        #: ⚠ 第 231 轮：`feedback.html:71` `.fb-tags` 里那个 `.fb-mine`（hidden，
        #: 我发的才露）——壳里 tags 是拼出来的一行字，mine 就拼「我发的」进去
        if mine:
            tags.append("我发的")
        if post.get("version"):
            tags.append(str(post["version"]))
        self.tags.setText(" · ".join(tags))
        # `.fb-dup`（模板 `:75`）：和哪一条重复写在正文底下那一句里，不再挤进 tags
        dup = post.get("dup")
        if dup:
            self.dup.setText(f"{DUP_HEAD} #{dup} {DUP_TAIL}")
        self.dup.setVisible(bool(dup))
        self.report_btn.setVisible(not reported)
        self.delete_btn.setVisible(can_delete(post, mine))
        reply = reply_text(post)
        self.reply_box.setVisible(reply is not None)
        if reply:
            head = reply + (" · " + reply_at(post, now) if reply_at(post, now) else "")
            self.reply_head.setText(head)
            self.reply.setText(reply_body(post))
        self.set_votes(post.get("votes", 0))
        return self

    def set_votes(self, votes):
        self.vote_btn.setText(vote_label(votes, self.on))
        self.vote_btn.setMinimumWidth(max(52, self.vote_btn.sizeHint().width()))
        #: ⚠ 第 268 轮：`feedback.html:66` `aria-pressed`——网页读屏念「已按下」。
        #: 壳里 vote_btn 是普通 QPushButton（不是 checkable），投票态走 self.on，
        #: 补 accessibleDescription 报「已按下」
        self.vote_btn.setAccessibleDescription("已按下" if self.on else "")
        return self

    def clamp_rows(self):
        """超不超 5 行、超了摆多高。模板 323–328 行量的是
        `more.hidden = b.scrollHeight <= b.clientHeight + 2`（折好以后的总高）。

        ⚠ 有真宽度的时候按折好的总高再核一遍：`clamp_lines()` 是按**字数**估的
        （`per_line=22` 个一行），14 px 的 CJK 一行装不下 22 个字，估出来的行数偏多。
        """
        rows, clamp = clamp_lines(self.body.text())
        if not clamp:
            return 0, False
        width = self.body.width()
        # ⚠ 还要**比 sizeHint 窄**才算数：没进版面的 QLabel（测试里 `F.FeedbackCard()`
        # 光建不 show）`width()` 是 `sizeHint().width()`，折行标签那句是一行到底
        # 3200 px → `heightForWidth(3200)` 一行 → 「不超 5 行」→「展开全文」按钮没了
        if width > 200 and width < self.body.sizeHint().width():
            # ⚠ PySide6 6.12.1 里 `QWIDGETSIZE_MAX` **一个都没导出**（`dir(QWidget)` 里搜不到、
            # `PySide6.QtWidgets` 顶层也没有），写它当场 NameError；上限是 16777215 = 1<<24-1
            self.body.setMaximumHeight(1 << 24)
            lines = max(1, self.body.heightForWidth(width) // BODY_LINE_H)
            if lines <= BODY_CLAMP:
                return 0, False
        return BODY_CLAMP, True

    def toggle(self, expanded=None):
        """展开全文 / 收起（模板 323–328 行那个 clamp）。"""
        rows, _clamp = self.clamp_rows()
        # maximumHeight > 0 就是「已经展开」：点一下要看的是当前是不是展开着
        want = self.body.maximumHeight() > 0 if expanded is None else bool(expanded)
        self.body.setMaximumHeight(0 if want else rows * BODY_LINE_H)
        self.more.setText("收起" if want else "展开全文")
        return want

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 14px; font-weight: 600;")
        self.body.setStyleSheet(f"color: {colors['muted']}; font-size: 14px;")
        self.at.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.tags.setStyleSheet(f"color: {colors['accent']}; font-size: 11px;")
        # `.fb-reply-text` 模板里没写 font-size —— 继承 `body` 的 14 px（原来是 12）
        # ⚠ 第 108 轮：盒子的那层皮交给 QSS 的 `QFrame#evoFbReply`（`$inset` 底 + 3px `$cal_border`
        # 左边 + `0 6px 6px 0` 圆角），原来是这个 label 自己拿 `$card` 当底、`$accent` 当左边，
        # 和 `.fb-reply` 不是一个东西；头一行 `.fb-reply-head` 是 `--cal-text` 那个绿
        self.reply_head.setStyleSheet(f"color: {colors['cal_text']}; font-size: 13px; font-weight: 500;")
        self.reply.setStyleSheet(f"color: {colors['text']}; font-size: 14px;")


class FeedbackDialog(_Themed, QWidget):
    """发反馈（模板 95–167 行那个 dialog 的两步）：表单页 + 失败页。

    ⚠ 第 388 轮复查：`feedback.html:15-143` 7 处 aria-hidden="true"——svg 图标 16/18/14 +
    fb-skeleton 骨架卡（加载中那张）+ fb-state-icon 36 状态图标 + logs-spinner 转圈。
    壳里那批全是 QLabel 文字/手绘图标/装饰 QFrame——读屏只念 accessibleName（spinner
    前面那句 busy 文案已报「正在发送…」），装饰件天然不念（aria-hidden 等价，这条是复查）。
    """

    submitted = Signal(dict)  # {"kind", "title", "body", "contact", "log"}

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoFbDialog")
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 14, 18, 14)
        box.setSpacing(8)
        self.title_label = QLabel("发反馈")
        self.title_label.setObjectName("evoSectionTitle")
        #: ⚠ 第 363 轮复查：`feedback.html:97` h-fb-dialog tabindex="-1"
        #: ——网页 dialog 打开焦点落标题（tabindex=-1 可被 JS focus 但不进 Tab 序）。
        #: 壳里 title_label setFocusPolicy(StrongFocus) 可聚焦（tabindex 等价，252 已收，这条是复查）
        #: `:160` h-fb-confirm 空 title 同属这个 title_label（:1006 切「发反馈」/「日志没带上」）
        self.title_label.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box.addWidget(self.title_label)
        self.stack = QStackedWidget()
        box.addWidget(self.stack, 1)
        # ① 表单页
        form = QWidget()
        form_box = QVBoxLayout(form)
        form_box.setContentsMargins(0, 0, 0, 0)
        form_box.setSpacing(6)
        # ⚠ 第 6 轮：`feedback.html:101–106` 那三张 radio 每张都是**名字 + 一句说明**
        # （`.fb-type-name` + `.fb-type-desc`：「问题 / 出错、记不到、闪退、识别不对」
        # 「想要的功能 / 希望 Evo 能做的事」「其他 / 建议、吐槽、别的」）。
        # 壳里原来只有一排 chip、光名字，说明整段没搬 → 用 TYPE_ROWS
        self.kinds = {}
        self.kind_descs = {}
        kind_row = QHBoxLayout()
        kind_row.setSpacing(6)
        for index, (key, _name, _desc) in enumerate(TYPE_ROWS):
            button = QPushButton(_name)
            button.setObjectName("evoChip")
            button.setCheckable(True)
            button.setChecked(index == 0)
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip(_desc)
            button.clicked.connect(lambda _checked=False, name=key: self.pick(name))
            kind_row.addWidget(button)
            self.kinds[key] = button
            self.kind_descs[key] = _desc
        kind_row.addStretch(1)
        form_box.addLayout(kind_row)
        #: `feedback.html:101–106` 说明那一行跟着选中的类型换（网页是三张 radio 并排都写着；
        #: 壳里收成一行小字，省 3 × 2 行高）
        self.kind_desc = QLabel(TYPE_ROWS[0][2])
        self.kind_desc.setObjectName("evoLoNote")
        self.kind_desc.setProperty("muted", True)
        form_box.addWidget(self.kind_desc)
        self.title_in = QLineEdit()
        self.title_in.setObjectName("evoInput")
        self.title_in.setMaxLength(feedback.TITLE_MAX)
        # ⚠ 第 6 轮：`feedback.html:111` 那个 placeholder 是
        #   「一句话说清楚，比如：录像没有声音」—— 壳里原来自己缩成了
        #   「一句话说清是什么问题或者想要什么」，把那个**例子**丢了
        self.title_in.setPlaceholderText(TITLE_PLACEHOLDER)
        self.title_in.textChanged.connect(self.refresh)
        form_box.addWidget(self.title_in)
        self.title_err = QLabel("")
        self.title_err.setObjectName("evoFbErr")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.title_err.setAccessibleName("标题错误")
        form_box.addWidget(self.title_err)
        # ⚠ 第 6 轮：`feedback.html:119` 内容那一格上面写着「内容（越详细越好）」——
        #   壳里连「内容」这个标签都没有，只有一个占位框
        body_label = QLabel(f"内容（{BODY_HINT}）")
        body_label.setObjectName("evoLoFieldName")
        form_box.addWidget(body_label)
        self.body_in = QPlainTextEdit()
        self.body_in.setObjectName("evoInput")
        self.body_in.setFixedHeight(110)
        self.body_in.setPlaceholderText(PLACEHOLDER["bug"])
        self.body_in.textChanged.connect(self.refresh)
        form_box.addWidget(self.body_in)
        self.counts = QLabel("")
        self.counts.setObjectName("evoLoNote")
        self.counts.setProperty("muted", True)
        form_box.addWidget(self.counts)
        # 相似的那几条（`feedback.html:113–116` 那个 `#fb-similar`）
        # ⚠ 第 6 轮：`:114` 那个 `.fb-similar-head` 写的是「是不是这几条？去顶一下
        #   比再发一条管用：」—— 壳里原来自己缩成了「好像有人提过」，把「去顶一下
        #   比再发一条管用」这句**劝告**丢了（那句话才是这一块的意义）
        self.similar_title = QLabel(SIMILAR_HEAD + "：")
        self.similar_title.setObjectName("evoLoFieldName")
        form_box.addWidget(self.similar_title)
        self.similar_title.setVisible(False)
        self.similar_list = QVBoxLayout()
        self.similar_list.setContentsMargins(0, 0, 0, 0)
        self.similar_list.setSpacing(2)
        form_box.addLayout(self.similar_list)
        # 联系 + 日志
        row = QHBoxLayout()
        row.setSpacing(6)
        # ⚠ 第 6 轮：`feedback.html:125` 那一行写的是
        #   「QQ 号（选填，只有开发者能看到，要问细节时加你）」—— 壳里原来是
        #   「QQ 号（选填、不公开）」，把「谁能看」「拿它干什么」两句都换了说法
        qq_label = QLabel(CONTACT_LABEL)
        qq_label.setObjectName("evoLoFieldName")
        row.addWidget(qq_label)
        self.contact = QLineEdit()
        self.contact.setObjectName("evoInput")
        self.contact.setMaxLength(12)
        self.contact.setFixedWidth(160)
        # ⚠ 第 6 轮：`feedback.html:127` `placeholder="比如 12345678"`，壳里一颗没给
        self.contact.setPlaceholderText(CONTACT_PLACEHOLDER)
        row.addWidget(self.contact)
        row.addStretch(1)
        # ⚠ 第 6 轮：`feedback.html:132` 那颗复选框后面跟着
        #   「（只有开发者能看到，方便查问题）」+ `:133` 一整段说明（`.fb-attach-desc`）。
        #   壳里原来只有「附上日志」四个字，玩家不知道会传上去什么
        self.log_box = QCheckBox(LOG_LABEL_TEXT)
        form_box.addLayout(row)
        form_box.addWidget(self.log_box)
        self.log_desc = QLabel(LOG_DESC)
        self.log_desc.setObjectName("evoLoNote")
        self.log_desc.setProperty("muted", True)
        self.log_desc.setWordWrap(True)
        form_box.addWidget(self.log_desc)
        # ⚠ 第 6 轮：`feedback.html:135` 那句 `.fb-public`
        #   「发出去以后所有 Evo 玩家都能看到，不要在内容区填写 QQ 号、手机号这类个人信息。」
        #   —— 壳里整段没搬（末尾那个 `FOOT_NOTE` 是壳里自己编的缩句，不是这一句）
        public_note = QLabel(PUBLIC_NOTE)
        public_note.setObjectName("evoLoNote")
        public_note.setProperty("muted", True)
        public_note.setWordWrap(True)
        form_box.addWidget(public_note)
        self.contact_err = QLabel("")
        self.contact_err.setObjectName("evoFbErr")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.contact_err.setAccessibleName("联系方式错误")
        form_box.addWidget(self.contact_err)
        self.form_err = QLabel("")
        self.form_err.setObjectName("evoFbErr")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.form_err.setAccessibleName("表单错误")
        self.form_err.setWordWrap(True)
        form_box.addWidget(self.form_err)
        foot = QHBoxLayout()
        foot.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("evoTextLink")
        cancel.setFlat(True)
        cancel.setProperty("_evo_hand_cursor", True)
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.close)
        foot.addWidget(cancel)
        self.submit = QPushButton("发布")
        self.submit.setObjectName("evoPrimary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.submit.setProperty("_evo_hand_cursor", True)
        self.submit.setCursor(Qt.CursorShape.PointingHandCursor)
        # ⚠ 同一个坑：`send(False)` —— 「发布」和「不带日志发布」变成同一件事
        self.submit.clicked.connect(lambda _c=False: self.send())
        foot.addWidget(self.submit)
        form_box.addLayout(foot)
        self.stack.addWidget(form)
        # ② 失败页
        retry_page = QWidget()
        retry_box = QVBoxLayout(retry_page)
        retry_box.setContentsMargins(0, 0, 0, 0)
        retry_box.setSpacing(8)
        self.retry_text = QLabel("日志没发出去。可以不带日志先发，也可以再试一次。")
        self.retry_text.setObjectName("evoLoNote")
        #: ⚠ 第 247 轮：`feedback.html:147` `role="alert"`（logfail 那句）——网页
        #: role=alert 自动念「警告」。壳里 QLabel 只念 text，补 accessibleName
        self.retry_text.setAccessibleName("日志没发出去")
        self.retry_text.setWordWrap(True)
        retry_box.addWidget(self.retry_text)
        # ⚠ 第 6 轮：`feedback.html:145–147` 那一页是**两句**：`:146` 那个
        #   `#fb-logfail-text`（脚本填「为什么没发出去」）+ `:147` 固定那句
        #   「可以先不带日志发出去，开发者需要时会在回复里说。」—— 壳里原来把两句
        #   混成了一条自己编的话
        self.retry_note = QLabel(RETRY_NOTE)
        self.retry_note.setObjectName("evoLoNote")
        self.retry_note.setWordWrap(True)
        retry_box.addWidget(self.retry_note)
        retry_box.addStretch(1)
        buttons = QHBoxLayout()
        back = QPushButton("返回修改")
        back.setObjectName("evoTextLink")
        back.setFlat(True)
        back.clicked.connect(lambda: self.step("form"))
        buttons.addWidget(back)
        buttons.addStretch(1)
        again = QPushButton("再试一次")
        again.setObjectName("evoGhost")
        # ⚠ 这一个尤其要命：那一页写的是「日志没发出去。可以不带日志先发，也可以再试一次」——
        # 「再试一次」本来就该**带着日志**重发，`send(False)` 把它变成了「不带日志发布」
        again.clicked.connect(lambda _c=False: self.send())
        buttons.addWidget(again)
        plain = QPushButton("不带日志发布")
        plain.setObjectName("evoPrimary")
        plain.clicked.connect(lambda: self.send(with_log=False))
        buttons.addWidget(plain)
        retry_box.addLayout(buttons)
        self.stack.addWidget(retry_page)
        #: ③ 忙那一页（`:142-144` `<div data-fb-step="busy" hidden>` + `:143`
        #: `<span id="fb-busy-text">正在发送…</span>`，前面还有一个 `logs-spinner`）。
        #: 第 123 轮补：壳里原来只有 form / 失败两页，`:926` 那个 `step()` 写的是
        #: `0 if name == "form" else 1` —— 除了 form 以外全落失败页，「正在发送…」那句
        #: 壳里一个字都没有（`qt_copy --min 4` 报的那条就是它）
        busy_page = QWidget()
        busy_box = QVBoxLayout(busy_page)
        busy_box.setContentsMargins(0, 0, 0, 0)
        busy_box.setSpacing(8)
        self.busy_text = QLabel(BUSY_TEXT)
        self.busy_text.setObjectName("evoLoNote")
        busy_box.addWidget(self.busy_text)
        busy_box.addStretch(1)
        self.stack.addWidget(busy_page)
        self.kind = "bug"
        self.posts = []

    # ---------- 交互 ----------
    def pick(self, key):
        self.kind = key
        for name, button in self.kinds.items():
            button.setChecked(name == key)
        self.body_in.setPlaceholderText(PLACEHOLDER.get(key, ""))
        self.kind_desc.setText(next((one[2] for one in TYPE_ROWS if one[0] == key), ""))
        return key

    def step(self, name):
        """三页：form / busy / 失败（`data-fb-step` 那三个值）。"""
        self.stack.setCurrentIndex(STEPS.get(str(name), 2))
        self.title_label.setText("发反馈" if name == "form" else "日志没带上")
        return self.stack.currentIndex()

    def refresh(self):
        title, body = counters(self.kind, self.title_in.text(), self.body_in.toPlainText())
        self.counts.setText(f"{title}    {body}")
        self.render_similar(similar(self.title_in.text(), self.posts))
        return self.counts.text()

    def render_similar(self, found):
        self.similar_title.setVisible(bool(found))
        self.similar_title.setText(SIMILAR_HEAD + "：" if found else "")
        while self.similar_list.count():
            item = self.similar_list.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for post, _score in found:
            link = QPushButton(f"#{post.get('n')} {post.get('title', '')}   "
                               f"{status_name(post.get('status'))} · {post.get('votes', 0)} 人顶了")
            link.setObjectName("evoTextLink")
            link.setFlat(True)
            link.setProperty("_evo_hand_cursor", True)
            link.setCursor(Qt.CursorShape.PointingHandCursor)
            link.clicked.connect(lambda _checked=False, n=post.get("n"): self.jump(n))
            self.similar_list.addWidget(link)
        return len(found)

    def jump(self, n):
        self.close()
        return n

    def payload(self, with_log=True):
        """发出去那一份（模板 448–463 行）。"""
        return {"kind": self.kind, "title": self.title_in.text().strip(), "body": self.body_in.toPlainText(),
                "contact": self.contact.text(), "log": with_log and self.log_box.isChecked()}

    def send(self, with_log=True):
        self.contact_err.setText(contact_error(self.contact.text()))
        self.title_err.setText(title_error(self.title_in.text()))
        #: `:142` 那一页：点下去先摆「正在发送…」，宿主发完再 `step("form")` / `step("retry")`
        #: （壳里 `submit()` 是同步的，所以这一页只有一闪；异步那条路才看得见）
        self.step("busy")
        self.submitted.emit(self.payload(with_log))
        return self.payload(with_log)

    def fill(self, kind="bug", title="", body="", contact=""):
        """测试用：把三格填上。"""
        self.pick(kind)
        self.title_in.setText(title)
        self.body_in.setPlainText(body)
        self.contact.setText(contact)
        self.refresh()
        return self

    def show_error(self, text):
        """没发出去（模板 541–543 行）：回表单页，底下写红字。"""
        self.step("form")
        self.form_err.setText(form_error(text))
        return self.form_err.text()

    def data(self):
        return {"posts": self.posts}

    def set_posts(self, posts):
        self.posts = posts or []
        self.refresh()
        return self.posts

    def apply_theme(self):
        colors = self.colors()
        self.counts.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        for widget in (self.title_err, self.contact_err, self.form_err):
            widget.setStyleSheet(f"color: {colors['danger_border']}; font-size: 11px;")


class ConfirmBox(_Themed, QFrame):
    """确认框（模板 158–167 行）：举报、删除用。"""

    # ⚠ `object` 不是 `str`：`ask()` 那个 action 是个二元组 `("report", 393)`，
    # 声明成 `Signal(str)` 的话 Shiboken 会按 str 做一次拷贝转换，元组进去出来变成空串
    # （`kind, n = action` → `ValueError: not enough values to unpack`）
    yes = Signal(object)

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoFbConfirm")
        self._action = None  # `ask()` 之前是 None：那颗「确定」得能空点（整窗冒烟那一趟点了它）
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(8)
        self.title = QLabel("")
        self.title.setObjectName("evoSectionTitle")
        box.addWidget(self.title)
        self.text = QLabel("")
        self.text.setObjectName("evoLoNote")
        self.text.setWordWrap(True)
        #: ⚠ 第 318 轮：`feedback.html:158` fb-confirm `aria-describedby="fb-confirm-desc"`
        #: ——网页读屏念对话框时带那句说明。壳里 text 是 QLabel，补 accessibleDescription
        #: （describedby 等价，225-228 已收，这条是复查）
        self.text.setAccessibleDescription("说明")
        box.addWidget(self.text)
        row = QHBoxLayout()
        row.addStretch(1)
        no = QPushButton("取消")
        no.setObjectName("evoTextLink")
        no.setFlat(True)
        no.clicked.connect(self.hide)
        row.addWidget(no)
        self.ok = QPushButton("确定")
        self.ok.setObjectName("evoDanger")
        self.ok.clicked.connect(self._yes)
        row.addWidget(self.ok)
        box.addLayout(row)

    def ask(self, title, text, action, button="确定"):
        self.title.setText(title)
        self.text.setText(text)
        self._action = action
        self.ok.setText(button)
        return self

    def _yes(self):
        """「确定」：`ask()` 过才有 action（没问就直接点的时候关掉就是）。"""
        if self._action is None:
            self.hide()
            return None
        return self.yes.emit(self._action)

    def show(self):
        """弹出来（模板 426–443 行那个 `<dialog>`：点遮罩、点取消都关）。"""
        self.setVisible(True)
        self.ok.setFocus()
        return self

    def hide(self):
        self.setVisible(False)
        return self


class _Loader(QObject):
    """反馈列表那一趟网络（第 61 轮）。`done` 带 `feedback.view()` 的结果回主线程。

    为什么要有这么个东西：`QTimer.singleShot(0, self.reload)` 看着像异步，
    其实**不是** —— 事件循环会立刻处理那个 timer，于是 `reload()` 里那 1054 ms
    的 `net_route.urlopen` 还是压在「切页 → 画出来」之间，用户照样看到一秒多的僵住
    （探针 4500 量到：磁盘已经有缓存、本该秒开的那一次，还是 2264 ms）。
    丢进 `threading.Thread` 才是真异步：主线程只花 356 ms 建那 354 张卡，
    网络回来发信号换新的。`feedback` 那边 `_cache` 有 `_lock` 保护，`_call` 走 urllib。
    """

    done = Signal(dict)


class FeedbackPage(_Themed, QWidget):
    """反馈页。

    ⚠ 第 455 轮复查（P2 aria-label 面）：`feedback.html` 5 条 aria-label 壳侧对账——
    排序（:21 → FilterBar :442 sort_host）· 类型（:25 → :448 kind_host）· 状态（:31 →
    fb-filter select 顶着）· 搜索反馈（:40 → QLineEdit placeholder 顶着）· 反馈列表
    （:48 → :1286 inner）——壳侧 accessibleName/文字全顶着，读屏念名字（aria-label 等价）。
    """

    back = Signal()

    def __init__(self, parent=None, defer=True, data=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoFeedback")
        self._loaded = not defer
        self._loader = None  # 在跑的那个后台取数（_Loader），第 61 轮
        self._loading = False  # 普通 bool 不用 QObject property：_Loader 删了就读不动了
        self._data = data or {}
        self._posts = (data or {}).get("posts") or []
        voted, mine, reported = local_sets(data)
        self._voted, self._mine, self._reported = voted, mine, reported
        self._view = {"sort": "hot", "kind": "", "status": "", "q": ""}
        box = QVBoxLayout(self)
        box.setContentsMargins(qt_theme.CONTENT_PAD[0], qt_theme.CONTENT_PAD[1],
                               qt_theme.CONTENT_PAD[0], qt_theme.CONTENT_PAD[1])
        box.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = QLabel("反馈")
        self.title.setObjectName("evoPageTitle")
        head.addWidget(self.title)
        head.addStretch(1)
        # ⚠ 第 113 轮：模板 `feedback.html:15-18` 那颗是 **「发反馈」**（`#fb-new`，
        # `btn btn-primary`）—— 壳里写「写反馈」，而点出来的弹窗标题（`:97` 那个 `<h2>`）
        # 是「发反馈」：同一样东西两个名字。第 56 类那一族
        self.new_btn = QPushButton("发反馈")
        self.new_btn.setObjectName("evoPrimary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.new_btn.setProperty("_evo_hand_cursor", True)
        self.new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_btn.clicked.connect(self.open_dialog)
        head.addWidget(self.new_btn)
        #: ⚠ 第 114 轮：这一排原来还有第三颗 —— 壳里自己加的 `reload_btn`「再试一次」
        #: （`self.reload_btn.clicked.connect(lambda: self.reload(force=True))`）。
        #: 网页 `feedback.html:8-18` 那个 `.fb-head` 里**只有两颗**：`.fb-head-text`
        #: （h1 + 那句 intro）+ `#fb-new`「发反馈」，**没有第三颗**。
        #: 网页那边「再试一次」只在**读不到**的时候出现（`:352` 那个 `showState(…, "再试一次", …)`，
        #: 也就是 `self.state` 那一块 + `self.state_btn`），平时没有。
        #: 壳里把它常驻在头上，于是 `tools/qt_dead.py` 量出「feedback.page/再试一次：
        #: 按了什么都没发生」（`reload(force=True)` 重读一遍缓存、379 条一个字不变）。
        #: 删掉 —— 读不到的时候状态块上那颗已经在了
        box.addLayout(head)
        # ⚠ 第 113 轮：照 `feedback.html:12` 那句抄全（壳里原来自己缩了一句 44 字的）
        # ⚠ 第 6 轮：整句挪到上面那个 `INTRO`（按模板的断句点切成六段再 join）——
        #   文字一个没改，改的是**断句点**：`tools/qt_copy.py` 模板那边和壳那边的
        #   分隔符表不一样（壳那边多切 `！？（）…—·`），整句写在一起时
        #   `欢迎来到反馈页！遇到的问题`、`我们会尽快修复高优先级的反馈！` 这两段
        #   两边对不齐，尺子一直报「缺」
        intro = self.intro = QLabel(INTRO)
        intro.setObjectName("evoLoNote")
        intro.setProperty("muted", True)
        intro.setWordWrap(True)
        box.addWidget(intro)
        self.bar = FilterBar()
        self.bar.set_view(self._view)
        self.bar.changed.connect(self.rerender)
        box.addWidget(self.bar)
        # 状态那一块（空态 / 错误态）
        self.state = QFrame()
        self.state.setObjectName("evoFbState")
        state_box = QVBoxLayout(self.state)
        state_box.setContentsMargins(16, 14, 16, 14)
        state_box.setSpacing(6)
        self.state_title = QLabel("")
        self.state_title.setObjectName("evoSectionTitle")
        state_box.addWidget(self.state_title)
        self.state_text = QLabel("")
        self.state_text.setObjectName("evoLoNote")
        self.state_text.setWordWrap(True)
        state_box.addWidget(self.state_text)
        self.state_btn = QPushButton("")
        self.state_btn.setObjectName("evoGhost")
        self.state_btn.clicked.connect(self.state_action)
        state_box.addWidget(self.state_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.state.setVisible(False)
        box.addWidget(self.state)
        #: ⚠ 第 231 轮：`fb-msg` 那条横幅（state 上面那一条，网页 `:45` 在
        #: `fb-state` 上面）——顶部 role=status 横幅，say() 写、5 秒收
        self.msg = QFrame()
        self.msg.setObjectName("evoFbMsg")
        msg_box = QVBoxLayout(self.msg)
        msg_box.setContentsMargins(16, 10, 16, 10)
        self.msg_text = QLabel("")
        self.msg_text.setObjectName("evoLoNote")
        self.msg_text.setWordWrap(True)
        msg_box.addWidget(self.msg_text)
        self.msg.setVisible(False)
        box.insertWidget(1, self.msg)
        self._msg_timer = QTimer(self)
        self._msg_timer.setSingleShot(True)
        self._msg_timer.setInterval(5000)
        self._msg_timer.timeout.connect(lambda: self.msg.setVisible(False))
        # ⚠ 第 6 轮：`feedback.html:53` 那个 `#fb-loading`（`<p class="sr-only">正在读取反馈…</p>`）
        #   —— 网页上是给读屏软件念的，壳里没有读屏那一层，就摆成一行小字：
        #   `_bg_reload` 起了后台线程到 `set_data` 回来这一段，列表还是上一批旧的
        self.loading = QLabel(LOADING)
        self.loading.setObjectName("evoLoNote")
        self.loading.setProperty("muted", True)
        self.loading.setVisible(False)
        box.addWidget(self.loading)
        # 列表
        self.scroll = QScrollArea()
        self.scroll.setObjectName("evoFbScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        self.rows = QVBoxLayout(inner)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(10)
        #: ⚠ 第 264 轮：`feedback.html:48` fb-list `aria-busy="true" aria-label="反馈列表"`
        #: ——网页读屏念「反馈列表，正在加载」。壳里 inner 是 QWidget，补
        #: accessibleName「反馈列表」
        inner.setAccessibleName("反馈列表")
        self.rows.addStretch(1)
        self.scroll.setWidget(inner)
        box.addWidget(self.scroll, 1)
        foot = QLabel(FOOT_NOTE)
        foot.setObjectName("evoLoNote")
        foot.setProperty("muted", True)
        box.addWidget(foot)
        # 弹窗（同窗口的两块：直接摆在下面，show/hide）
        self.dialog = FeedbackDialog(self)
        self.dialog.set_posts(self._posts)
        self.dialog.submitted.connect(self.submit)
        self.dialog.setVisible(False)
        # 举报、删除前那一句（模板 158–167 那个 `<dialog id="fb-confirm">`）：摆在列表下面，
        # 问的时候压着列表 —— 和网页那个 `<dialog>` 一个意思，壳里没有模态就自己盖一层
        self.confirm = ConfirmBox(self)
        self.confirm.setVisible(False)
        self.confirm.yes.connect(self._confirmed)
        self.cards = {}
        self._state_action = ""  # 空态那个按钮干哪件事（reload / dialog / 清筛选）
        self.rerender()
        self.apply_theme()

    def showEvent(self, event):
        """第一次显示才取数。

        **别在这儿同步 `reload()`**（第 61 轮）：`reload()` 走 `feedback.view()` →
        `net_route.urlopen` 真问一次 `evotracker.cn/feedback/list`。压在 `showEvent` 里
        就是压在切页那一下 —— 探针 4480 实测网络那趟 **1289 ms**、
        `rerender()` 建 354 张卡（3602 个控件）又 **356 ms**，
        维护者的原话是「有时候切换页面会卡顿」。

        三层：
        1. 这一帧先拿**磁盘那份**（`feedback.view(warm=True)`，读文件几毫秒）；
        2. 网络丢 `_bg_reload()` 的后台线程（`QTimer.singleShot` 不算异步，见 `_Loader`）；
        3. 磁盘也没有（真第一次）才在主线程同步下一次，页面上写「正在拿反馈…」。
        """
        QWidget.showEvent(self, event)
        if not self._loaded:
            self._loaded = True
            got = feedback.view(warm=True)  # warm：怎么都不下网络，见 feedback.view
            if got.get("miss"):
                # 磁盘也没有，真第一次
                self.show_state("正在拿反馈…", "第一次问服务器要一遍，之后 30 秒内切页面不重下。",
                                "再试一次", "reload")
            elif got.get("ok") and not got.get("stale"):
                self.set_data(got)  # 内存 30 秒内刚下过，不用再问
                return
            elif got.get("ok"):
                self.set_data(got)  # 磁盘那份先摆着（354 条已经在上面了）
            else:
                # 已经是错误态了（连不上 / 格式不对）：原样填上，别盖成「正在拿反馈」
                self.set_data(got)
            QTimer.singleShot(0, self._bg_reload)  # 剩下三条都要再问一次

    def _bg_reload(self):
        """网络那一趟丢后台线程；回来 `set_data` 换新的。

        `self._loader` 记着在跑的那一个，已经在跑就不再起第二个（连点两次不会问两遍）。
        `deleteLater` 要回主线程调，所以走 `QTimer.singleShot(0)`。
        """
        if self._loading:
            return  # 上一趟还没回来
        self._loading = True
        self.loading.setVisible(True)  # `feedback.html:53` 那句「正在读取反馈…」
        loader = _Loader(self)
        self._loader = loader
        loader.done.connect(self.set_data)
        loader.done.connect(lambda *_: QTimer.singleShot(0, loader.deleteLater))

        def run():
            try:
                loader.done.emit(feedback.view())
            except Exception as e:  # noqa: BLE001  后台线程里炸了就写一句话，别把进程带走
                loader.done.emit({"ok": False, "error": str(e), "offline": False})
            finally:
                self._loading = False  # 普通属性不是 QObject property：_Loader 的 C++ 那半
                # 会被 deleteLater 删掉，之后再读 loader.property(...) 会报
                # "libshiboken: Internal C++ object already deleted"（第 61 轮踩的）。
                # 写普通属性从后台线程也安全，GIL 管着。

        threading.Thread(target=run, daemon=True, name="evo-feedback").start()
        return loader

    # ---------- 数据 ----------
    def reload(self, force=False):
        """问一次 `/feedback/list`（`feedback.view`；30 秒内不重下）。"""
        got = feedback.view(force=force)
        self.set_data(got)
        return got

    def set_data(self, got):
        self._data = got or {}
        self.loading.setVisible(False)  # 回来了：`feedback.html:53` 那句收起来
        voted, mine, reported = local_sets(got)
        self._voted, self._mine, self._reported = voted, mine, reported
        if not got.get("ok"):
            self._posts = []
            title, text = fail_state(bool(got.get("offline")), got.get("error"))
            self.show_state(title, text, "再试一次", "reload")
            return got
        self._posts = got.get("posts") or []
        self.dialog.set_posts(self._posts)
        self.rerender()
        return got

    def rerender(self):
        """控件 → view → 筛 → 排 → 画（模板 311–337 行的 `render()`）。"""
        self._view = self.bar.collect()
        shown = visible(self._posts, self._view, self._mine, self._voted)
        for key in list(self.cards):
            self.cards[key].setParent(None)
            self.cards[key].deleteLater()
        self.cards = {}
        grid = self.rows
        for post in shown:
            card = FeedbackCard(self)
            card.set_post(post, post.get("n") in self._voted, post.get("n") in self._reported,
                          post.get("n") in self._mine)
            card.voted.connect(self._vote)
            card.reported.connect(self._ask_report)
            card.deleted.connect(self._ask_delete)
            grid.insertWidget(grid.count() - 1, card)
            self.cards[post.get("n")] = card
        self.bar.set_count(count_text(len(self._posts), len(shown), self._view))
        # 空态那一块（模板 333–336 行）：先看「一条反馈都没有」，再看「筛空了」，都有就藏起来
        found = empty_state(self._posts, shown)
        if found is None:
            self.state.setVisible(False)
        else:
            self.show_state(found[0], found[1], found[2], "dialog" if self._posts else "open")
        self.apply_theme()
        return shown

    def show_state(self, title, text, button, action):
        self.state_title.setText(title)
        self.state_text.setText(text)
        self.state_btn.setText(button)
        self._state_action = action
        #: ⚠ 第 114 轮：「再试一次」那一支（模板 `feedback.html:352` 那个 `showState(..., "再试一次", …)`）
        #: 干的是「重读一遍」（`state.hidden = true; load(true)`）—— 读出来的帖子本来就一样，
        #: 前后快照一个字不动。挂 `evoIdempotent` 说明这件事，`tools/qt_dead.py` 认它
        self.state_btn.setProperty("evoIdempotent", action == "reload")
        self.state.setVisible(True)
        return action

    def state_action(self):
        if self._state_action == "reload":
            return self.reload(force=True)
        if self._state_action in ("dialog", "open"):
            return self.open_dialog()
        # 「看全部」：清掉筛选
        self.bar.set_view({"sort": "hot", "kind": "", "status": "", "q": ""})
        return self.rerender()

    # ---------- 三个动作 ----------
    def _vote(self, n, on):
        """顶 / 取消（`feedback.vote`）。"""
        card = self.cards.get(n)
        if card is not None:
            card.on = on
        got = feedback.vote(n, on)
        if got.get("ok") and got.get("votes") is not None and card is not None:
            card.set_votes(got["votes"])
        return got

    # ---------- 举报、删除前问一句（模板 426–443 那个 `<dialog id="fb-confirm">`）----------
    def _ask_report(self, n):
        """举报前先问一句（模板 403 行）。`ConfirmBox` 第 61 轮就写好了，**一直没人建**：
        `FeedbackCard.reported` / `.deleted` 直接接到 `_report` / `_delete` 上，点一下就发出去了。"""
        return self._ask(n, "report")

    def _ask_delete(self, n):
        return self._ask(n, "delete")

    def _ask(self, n, kind):
        box = self.confirm
        if kind == "report":
            box.ask(f"举报第 {n} 条？", "这是广告、骂人、恶意灌水的内容", ("report", n), "举报")
        else:
            box.ask(f"删掉你发的第 {n} 条？", "删了找不回来，大家的顶也一起没了。", ("delete", n), "删除")
        return box.show()

    def _confirmed(self, action):
        kind, n = action
        self.confirm.hide()
        if kind == "report":
            return self._report(n)
        return self._delete(n)

    def _report(self, n):
        self._reported.add(n)
        got = feedback.report(n)
        card = self.cards.get(n)
        if card is not None and got.get("ok"):
            card.report_btn.setVisible(False)
        return got

    def _delete(self, n):
        self._posts = [p for p in self._posts if p.get("n") != n]
        got = feedback.delete(n)
        #: ⚠ 第 231 轮：`:449`「删掉了第 N 条」
        self.say(f"删掉了第 {n} 条" if got.get("ok")
                 else "没删掉：" + (got.get("error") or "Evo 的后台没有回答"))
        self.rerender()
        return got

    def submit(self, payload):
        """发一条（`feedback.create`）；带日志但日志没发出去时切到失败页。

        ⚠ 第 148 轮（PR #297 评审）：表单那边发的是 `log=True`（布尔），这边读的
        `log_code`——键对不上永远 None；就算键对上，布尔也过不了 `CODE.fullmatch`。
        网页 `sendWithLog()` 那条链：勾了「附上日志」→ 先 POST `/settings/send-logs`
        （note = 「[反馈] 标题\\n内容」）拿 6 位短码 → `feedback.create` 带上短码；
        日志没发出去 → logfail 那一页（返回修改 / 再试一次 / 不带日志发布）。"""
        import send_logs  # noqa: PLC0415

        log_code = None
        if payload.get("log"):
            got_logs = send_logs.send(f"[反馈] {payload['title']}\n{payload['body']}")
            if got_logs.get("ok"):
                log_code = got_logs.get("code")
            else:
                self.dialog.step("retry")
                self.dialog.retry_text.setText(
                    f"日志没发出去：{got_logs.get('error') or 'Evo 的后台没有回答'}")
                return {"ok": False, "log_error": got_logs.get("error", "")}
        got = feedback.create(payload["kind"], payload["title"], payload["body"],
                              log_code=log_code, contact=payload.get("contact", ""))
        if not got.get("ok"):
            self.dialog.show_error(got.get("error", ""))
        else:
            self.dialog.setVisible(False)
            self._mine.add(got.get("post"))
            self._voted.add(got.get("post"))
            self.reload(force=True)
        return got

    def say(self, text):
        """`feedback.html:45` 那个 `#fb-msg`（`role="status"` hidden）的壳等价。

        ⚠ 第 231 轮：网页 `say(text)` 把那句话写进顶部横幅、5 秒后自动收
        （`:220-226` `msgTimer`）；壳里原来顶/举报/删除的成功失败全静默，
        这里补一条横幅（QTimer 5 秒收）。"""
        if not text:
            self.msg.setVisible(False)
            return
        self.msg_text.setText(text)
        self.msg.setVisible(True)
        self._msg_timer.start()

    def open_dialog(self):
        self.dialog.fill()
        self.dialog.setVisible(True)
        return True

    def close_dialog(self):
        self.dialog.setVisible(False)
        return False

    # ---------- 测试要看的 ----------
    def data(self):
        return self._data

    def posts(self):
        return self._posts

    def shown(self):
        return len(self.cards)

    def view(self):
        return self.bar.view()

    def query(self):
        return query_text(self.bar.view())

    def apply_theme(self):
        colors = self.colors()
        for widget in self.findChildren(QLabel):
            if widget.objectName() == "evoSectionTitle":
                widget.setStyleSheet(f"color: {colors['text']}; font-size: 13px; font-weight: 600;")
            elif widget.objectName() == "evoFbErr":
                widget.setStyleSheet(f"color: {colors['danger_border']}; font-size: 11px;")
        self.state_text.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        for widget in self.findChildren(QLabel):
            if widget.objectName() == "evoFbTags":
                widget.setStyleSheet(f"color: {colors['accent']}; font-size: 11px;")


FOOT_NOTE = "所有 Evo 玩家都看得到；发之前先看看有没有人提过相似的。"


__all__ += ["FilterBar", "FeedbackCard", "FeedbackDialog", "ConfirmBox", "FeedbackPage"]