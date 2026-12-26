"""禁用面：`:disabled` 的光标回落（第 209 轮）。

网页那边 disabled 按钮的光标全是 `default`——`style_recordings.css:370/:420/:439`
（rec-zoom-step / rec-nudge-btn / rec-edit-icon）、`style_base.css:592`
（`.btn.disabled`）、`style_esports.css:57/:96/:98`（fav-star / es-st-tool /
es-st-refresh）。壳里的对价：widget 级 `setCursor(PointingHandCursor)` 是
控件自己的属性，`setEnabled(False)` 之后**不自己收**——按钮灰了，光标还是
小手指着它点， affordance 撒谎。

约定：要手型的按钮在 setCursor 的同时把 `"_evo_hand_cursor"` 属性立起来
（第 209 轮普查 11 个文件 24 处补的）。这个过滤器盯 `EnabledChange`：
启用 → 手型放回；禁用 → 箭头。`qt_app` 启动时 `install()` 一次。

不加这层也能活——只是那 24 处的 disabled 面上光标会一直伸着手指。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt

#: 立手型的地方顺手立这个属性；过滤器只认它
HAND_PROPERTY = "_evo_hand_cursor"


class DisabledCursorFilter(QObject):
    """`EnabledChange` → 按 enabled 状态摆回手型或箭头。只认立了属性的控件。"""

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.Type.EnabledChange
                and obj.property(HAND_PROPERTY)):
            obj.setCursor(Qt.CursorShape.PointingHandCursor if obj.isEnabled()
                          else Qt.CursorShape.ArrowCursor)
        return False


def install(app):
    """装一次（重复装返回同一个）。返回过滤器本身（测试用）。"""
    got = app.property("_evo_cursor_filter")
    if got is None:
        got = DisabledCursorFilter()
        got.setParent(app)  # 别被回收
        app.setProperty("_evo_cursor_filter", got)
        app.installEventFilter(got)
    return got