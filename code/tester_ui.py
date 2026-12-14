"""测试工具窗口的主题常量、Win32 辅助函数与通用 tkinter 组件。

纯标准库 + tkinter 叶子模块，不导入任何业务模块，供 tester_window.py 与 tester_finish.py 复用。
"""

import ctypes
import os
import subprocess
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

# 颜色：同 panel/static/style.css 的深色
BG, CARD, INSET = "#0D0F13", "#151820", "#0D0F13"
TEXT, MUTED, BORDER = "#ECEEF2", "#9AA3B2", "#262C38"
ACCENT, ACCENT_TEXT, GOOD = "#FF5A5A", "#2A0A0A", "#7CE8B8"
WARN_TEXT, WARN_BG, WARN_BORDER = "#F4D68A", "#1E1A10", "#5A4A1E"
NAV_ON = "#1B1F29"

STEPS = ["档案", "选项目", "录制", "收尾", "完成"]
REFRESH_MS = 200
LOG_LINES = 200  # 提示区最多留几行


def _font_family(root, wanted, fallback):
    return wanted if wanted in tkfont.families(root) else fallback


def make_dpi_aware():
    """认得清屏幕缩放（不然 150% 缩放时整个窗口是糊的）。dxcam 之后也会设一次，设过了就不管。"""
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except (OSError, AttributeError):
        try:
            ctypes.WinDLL("user32").SetProcessDPIAware()
        except (OSError, AttributeError):
            pass


def dark_title_bar(root):
    """Windows 10 / 11 的深色标题栏（和窗口一样深）；系统不支持就算了。"""
    try:
        root.update_idletasks()
        hwnd = ctypes.WinDLL("user32").GetParent(root.winfo_id())
        value = ctypes.c_int(1)
        ctypes.WinDLL("dwmapi").DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
    except (OSError, AttributeError):
        pass


def show_value(key, value):
    """确认页上显示的数：读不出来的写"—"，RP 变化带正负号。"""
    if value is None or value == "":
        return "—"
    if key == "rp_delta" and isinstance(value, int):
        return f"{value:+d}"
    return str(value)


def open_folder(path):
    """打开文件夹并选中这个文件（explorer 要这种引号写法）。"""
    subprocess.Popen(f'explorer /select,"{path}"')


def open_image(path):
    """用 Windows 默认的看图程序打开（大图）。"""
    try:
        os.startfile(path)
    except OSError:
        pass


class TesterUiMixin:
    """测试工具窗口的通用布局、排版与交互小零件。"""

    def px(self, n):
        return round(n * self.scale)

    @staticmethod
    def autowrap(label, margin=4):
        """文字按标签实际的宽度换行（窗口拉宽、卡片变宽时跟着变）。空格换成不断行的空格：tkinter 有空格时只在空格处
        断行，"看 Evo 记得对不对"会在 Evo 前后断开、右边空一大块；中文本来就可以在任何字之间断。"""
        label.config(text=label.cget("text").replace(" ", "\u00a0"))
        label.bind("<Configure>", lambda e: label.config(wraplength=max(50, e.width - margin)), add="+")
        return label

    def clear(self, step):
        """清空，换下一页。step：第几步（从 0 数；None = 欢迎页，不算在步骤里，右上角不显示步骤）。"""
        for child in self.body.winfo_children():
            child.destroy()
        for child in self.step_bar.winfo_children():
            child.destroy()
        if step is None:
            return
        for i, name in enumerate(STEPS):
            on = i == step
            tk.Label(self.step_bar, text=f"{i + 1} {name}", font=self.f_bold if on else self.f_small,
                     fg=TEXT if on else MUTED, bg=NAV_ON if on else BG, padx=8, pady=3).pack(side="left", padx=1)
        tk.Label(self.step_bar, text=f"  第 {step + 1} 步，共 {len(STEPS)} 步", font=self.f_small, fg=MUTED,
                 bg=BG).pack(side="left")

    def title(self, parent, text, sub=None):
        tk.Label(parent, text=text, font=self.f_title, fg=TEXT, bg=BG, anchor="w").pack(fill="x")
        if sub:
            self.autowrap(tk.Label(parent, text=sub, font=self.f_body, fg=MUTED, bg=BG, anchor="w",
                                   justify="left")).pack(fill="x", pady=(2, 0))

    def button(self, parent, text, command, primary=False):
        return tk.Button(parent, text=text, command=command, font=self.f_bold if primary else self.f_body,
                         fg=ACCENT_TEXT if primary else TEXT, bg=ACCENT if primary else CARD,
                         activeforeground=ACCENT_TEXT if primary else TEXT,
                         activebackground="#FF7A7A" if primary else NAV_ON, relief="flat", bd=0,
                         padx=18, pady=7, cursor="hand2", highlightthickness=1, highlightbackground=BORDER,
                         highlightcolor=TEXT, disabledforeground=MUTED)

    def scroll_area(self, parent):
        """能上下滚动的一块（放得下时不出滚动条），返回里面放东西的框。窗口矮时"结束"等按钮照样看得见。"""
        outer = tk.Frame(parent, bg=BG)
        outer.pack(fill="both", expand=True, pady=(10, 0))
        canvas = tk.Canvas(outer, bg=BG, highlightthickness=0, bd=0)
        bar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview, style="Evo.Vertical.TScrollbar")
        inner = tk.Frame(canvas, bg=BG)
        item = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side="left", fill="both", expand=True)

        def fit(_event=None):
            canvas.configure(scrollregion=(0, 0, inner.winfo_reqwidth(), inner.winfo_reqheight()))
            if inner.winfo_reqheight() > canvas.winfo_height() > 1:
                bar.pack(side="right", fill="y")
            else:
                bar.pack_forget()
                canvas.yview_moveto(0)

        def wheel(event):
            if bar.winfo_ismapped():
                canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

        inner.bind("<Configure>", fit)
        # 等空闲时再看要不要滚动条：在这里直接放上 / 拿掉滚动条，里面那层不会跟着变窄（2026-11-02 试出来的）
        canvas.bind("<Configure>", lambda e: (canvas.itemconfigure(item, width=e.width), canvas.after_idle(fit)))
        canvas.bind("<Enter>", lambda _e: canvas.bind_all("<MouseWheel>", wheel))
        canvas.bind("<Leave>", lambda _e: canvas.unbind_all("<MouseWheel>"))

        def scroll_to(widget):
            """滚到这一块（打包时还有没选的：滚到第一处）。"""
            canvas.update_idletasks()
            total = inner.winfo_reqheight()
            if total > 0:
                canvas.yview_moveto(max(0.0, (widget.winfo_rooty() - inner.winfo_rooty() - 10) / total))

        inner.scroll_to = scroll_to
        return inner

    def card(self, parent, **pack):
        frame = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=BORDER, padx=14, pady=10)
        frame.pack(fill="x", **pack)
        return frame

    def label(self, parent, text, muted=False, bold=False, bg=CARD):
        widget = tk.Label(parent, text=text, font=self.f_bold if bold else (self.f_small if muted else self.f_body),
                          fg=MUTED if muted else TEXT, bg=bg, anchor="w", justify="left")
        widget.pack(fill="x")
        self.autowrap(widget)
        return widget

    def warn(self, parent, text, **pack):
        box = tk.Frame(parent, bg=WARN_BG, highlightthickness=1, highlightbackground=WARN_BORDER, padx=12, pady=8)
        box.pack(fill="x", **pack)
        self.autowrap(tk.Label(box, text=text, font=self.f_body, fg=WARN_TEXT, bg=WARN_BG, anchor="w",
                               justify="left")).pack(fill="x")
        return box

    def entry(self, parent, value="", **pack):
        """输入框，返回 (文字, 输入框)。pack：换掉默认的摆法（独占一行）。"""
        var = tk.StringVar(value=value)
        widget = tk.Entry(parent, textvariable=var, font=self.f_body, fg=TEXT, bg=INSET, insertbackground=TEXT,
                          relief="flat", highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT,
                          disabledbackground=CARD, disabledforeground=MUTED)
        widget.pack(**({"fill": "x", "ipady": 5, "pady": (4, 0)} | pack))
        return var, widget

    def steps_card(self, parent, project, **pack):
        box = self.card(parent, **pack)
        self.label(box, "怎么做", bold=True)
        for i, step in enumerate(project["steps"], 1):
            self.label(box, f"{i}. {step}").pack_configure(pady=(4, 0))
        return box

    def choices(self, parent, options, variable, on_pick=None, bg=CARD):
        """一排几个选项按钮（对 / 不对 / 记不清……），选中的那个填成红色（同"打包"等主按钮；Windows 上按钮的边框颜色
        改不了，只加粗看不出来）。还没选时都不选中。比原来的小圆圈显眼（2026-11-12）。
        on_pick(值)：选了以后（显示改数字的格子等）。返回这一排。"""
        row = tk.Frame(parent, bg=bg)
        row.pack(fill="x", pady=(8, 0))
        buttons = {}
        for text, value in options:
            buttons[value] = tk.Button(row, text=text, command=lambda v=value: variable.set(v), font=self.f_body,
                                       relief="flat", bd=0, padx=16, pady=4, cursor="hand2", highlightthickness=0)
            buttons[value].pack(side="left", padx=(0, 8))

        def paint(*_a):
            for value, b in buttons.items():
                on = value == variable.get()
                b.config(font=self.f_bold if on else self.f_body, fg=ACCENT_TEXT if on else TEXT,
                         bg=ACCENT if on else NAV_ON, activeforeground=ACCENT_TEXT if on else TEXT,
                         activebackground="#FF7A7A" if on else BORDER)
            if on_pick is not None:
                on_pick(variable.get())

        variable.trace_add("write", paint)
        paint()
        return row

    @staticmethod
    def open_image(path):
        """用 Windows 默认的看图程序打开（大图）。"""
        open_image(path)
