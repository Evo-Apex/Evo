"""摆放用的自定义 layout（几个页面共用）。

网页那边凡是 `display: flex; flex-wrap: wrap` 的地方，壳里对应的就是这个 `WrapBox`：
`QHBoxLayout` 不折行，一排的 minimum 合计超过视口就把整页撑出横向滚动条。

为什么单独一个文件：第 88 轮战绩页的筛选栏（`qt_filters.FilterBar`）也要折行，
而 `qt_scrims` 反过来 import 它会跟 `qt_overview` 绕成环 —— 摆法只有这一份，放这儿谁都能拿。
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QLayout, QLayoutItem


class _Item(QLayoutItem):
    """只装一个控件的「layout item」—— `WrapBox` 只用到 `widget()` / `sizeHint()` /
    `minimumSize()` 这三个，别的 `QLayout` 会问的方法给个说得过去的实现就行
    （PySide6 那头的 `QLayoutItem` 是 C++ 抽象类，Python 这头实例化不了）。"""

    def __init__(self, widget):
        try:
            QLayoutItem.__init__(self)   # 子类化以后 `QLayout.itemAt` 的返回类型才对得上
        except (TypeError, NotImplementedError):  # pragma: no cover  实例化不了就当鸭子用
            pass
        self._w = widget

    def widget(self):
        return self._w

    def layout(self):
        return None

    def spacerItem(self):
        return None

    def isEmpty(self):
        return False

    def geometry(self):
        return self._w.geometry()

    def setGeometry(self, rect):
        self._w.setGeometry(rect)

    def minimumSize(self):
        return self._w.minimumSizeHint()

    def sizeHint(self):
        # ⚠ 夹一下最小尺寸。`minimumSizeHint()` 是**字体算出来的**那一面，`setMinimumWidth(132)`
        # 那一份要问 `minimumSize()` —— 账号那个下拉 `sizeHint()` 117、最小 132：
        # 摆的时候按 117 走、`resize(117)` 又被最小尺寸顶回 132，下一项就差 1 像素压上去
        # （真窗口里「全部账号」和「全部赛季」挨着，网页那边 `.filters` 的 gap 是 16）。
        # 高度同理：勾选框 `sizeHint()` 20、`setMinimumHeight(38)`，一行按 20 算就互相压
        hint = self._w.sizeHint()
        low = self._w.minimumSize()
        return QSize(max(hint.width(), low.width()), max(hint.height(), low.height()))

    def expandingDirection(self):
        return QLayout.ExpandingDirection.Vertical

    def alignment(self):
        return Qt.Alignment()

    def setAlignment(self, _a):
        pass

    def widgetResizable(self):
        return False

    def smallestWidth(self):
        return self._w.minimumSize().width()


class WrapBox(QLayout):
    """定宽卡片按行摆开、放不下就换行（网页 `display: flex; flex-wrap: wrap`）。

    ⚠ 第 85 轮：那一排场次卡片原来是 `QHBoxLayout`，24 张（3 天 × 8 场）的 minimum
    合计 2400 —— 探针量到 24 张全是 100 宽、整排 3232，`ScrimPage` 的 host 被撑到 3264，
    **整页**多一条横向滚动条（抓图 3216 宽）。网页那边 `.sc-events` 是 flex-wrap、
    卡片 `min-width: 180px`，放满一排就换行。"""

    def __init__(self, parent=None, spacing=8, align="bottom"):
        QLayout.__init__(self, parent)
        self.setContentsMargins(0, 0, 0, 0)
        self._spacing = spacing
        self._items = []
        #: 摆法：`"bottom"` = `.filters` 那个 `align-items: flex-end`（矮的贴底），
        #: `"middle"` = 居中对齐（`.filters-end` 那一支）。缺省 bottom
        self._align = align
        #: 靠右的那几项（网页 `.push-right` 的 `margin-left: auto`）：
        #: 摆的时候先当成普通项算位置，一行摆完再把最后一段的空余全塞到它左边
        self._right = []

    def addItem(self, item):
        # ⚠ `QLayout.addWidget()` 那条路（PySide6）传进来的是**控件本身**不是 item ——
        # `addItem` 是 C++ 那头的虚函数，Python 这头被 `addWidget` 直接喂了个 QWidget
        if not hasattr(item, "widget"):
            item = _Item(item)
        self._items.append(item)
        widget = item.widget()
        if widget is not None:
            widget.setParent(self.parentWidget())
            self.invalidate()

    def addWidget(self, widget):
        """摆一个控件进去（`QLayout.addWidget` 那条路走的是 `addItem`，控件会被当成 item）。"""
        widget.setParent(self.parentWidget())
        self._items.append(_Item(widget))
        self.invalidate()
        return self.count() - 1

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirection(self):
        return QLayout.ExpandingDirection.Horizontal

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._place(width, False)[1]

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def sizeHint(self):
        return self.minimumSize()

    def setGeometry(self, rect):
        self._place(rect.width(), True, rect)

    def push_right(self, widget):
        """这一项靠右（网页 `.push-right` 的 `margin-left: auto`）。"""
        for one in list(self._items):
            if one.widget() is widget:
                if widget not in self._right:
                    self._right.append(widget)
                return True
        return False

    def set_align(self, align):
        self._align = align
        self.invalidate()

    def _place(self, width, do_set, rect=None):
        """摆一遍。分两段：先按内容顺序把普通项一行一行摆满（放不下就折），
        再把靠右那几项整组贴到最后一行的右边界（网页 `.push-right` 的 `margin-left: auto`）。

        ⚠ 第一版是「普通项和靠右项混在一个循环里、靠右的那几项用 `row[-1]` 的右边界」——
        量到 `search` 在 x=0、`export` 在 x=231：`row[-1]` 是**最后一项自己**，
        那一行只有它和 `refresh`，右边界就是它自己的自然位置，等于没靠右。
        """
        m = self.contentsMargins()
        left_edge = m.left()
        usable = max(1, width - m.left() - m.right())
        right_w = [0.0]
        seq = []
        for item in self._items:
            widget = item.widget()
            if widget is not None and widget in self._right:
                right_w[0] += item.sizeHint().width() + self._spacing
                continue
            seq.append(item)
        right_w[0] = max(0.0, right_w[0] - self._spacing)
        seq += [it for it in self._items
                if it.widget() is not None and it.widget() in self._right]

        #: 每一行记下**自己那一行的 y**（`[y, [(item, x, hint), …]]`）。第一版只记了项、
        #: 最后统一用循环结束时的 `y` 画 —— 每一行都画在同一高度上，真窗口里
        #: 三个勾选框和「全部账号」「全部赛季」互相压着（第 88 轮抓图抓出来的）
        rows = [[m.top(), []]]
        x, y, line_h = left_edge, m.top(), 0
        for item in seq[:-len(self._right)] if self._right else seq:
            hint = item.sizeHint()
            if x > left_edge and x + hint.width() > usable + left_edge:
                y += line_h + self._spacing
                line_h = 0
                rows.append([y, []])
                x = left_edge
            rows[-1][1].append((item, x, hint))
            x += hint.width() + self._spacing
            line_h = max(line_h, hint.height())
        if self._right:
            tail = seq[-len(self._right):]
            row = rows[-1][1]
            end = (row[-1][1] + row[-1][2].width()) if row else left_edge
            if not (row and end + self._spacing + right_w[0] <= left_edge + usable):
                y += line_h + self._spacing
                line_h = 0
                rows.append([y, []])
            # 从右边界往左摆：`right_w` 是第一趟拿的 sizeHint 估的，真摆的时候用每一项自己的
            at = left_edge + usable
            for item in reversed(tail):
                hint = item.sizeHint()
                at -= hint.width()
                rows[-1][1].append((item, at, hint))
                at -= self._spacing
                line_h = max(line_h, hint.height())

        for row_y, row in rows:
            if not row:
                continue
            tall = max(hint.height() for _i, _x, hint in row)
            for item, at, hint in row:
                widget = item.widget()
                top = row_y + (tall - hint.height() if self._align == "bottom" else 0)
                if do_set and widget is not None:
                    widget.move(int(at), int(top))
                    widget.resize(hint)
        height = y + line_h + m.bottom()
        if do_set and rect is not None:
            rect.setHeight(height)
        return None, height