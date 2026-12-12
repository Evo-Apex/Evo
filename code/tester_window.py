"""测试工具的窗口（tkinter，Python 自带；2026-11-02 用户定的：小窗口，不用命令行）。

一步一步走（窗口上面写着第几步）：档案 → 选项目 → 录制 → 收尾 → 完成。
- 欢迎页：每次打开先看到（2026-11-12 用户要的），不算在 5 步里；文字在 config/tester.json 的 welcome，点"继续"到档案
- 档案：昵称、游戏语言、启动项（必填，没设过的勾"无"），存在 exe 旁边。每次打开都先到这一步（2026-11-12 用户定的）：
  第一次是填写的样子；以后列出上次的档案，问"要直接用上次的档案吗？"（用上次的 → 选项目；修改档案 → 填写的样子）。
  选项目页上也可以点"改"
- 选项目：config/tester.json 里的几项，选一项看它的步骤；"正常对局"要 Evo 开着，没看到就提醒（照样能开始）
- 录制：截屏在另一个线程里跑（evo_tester.Session），窗口每 0.2 秒刷新一次：录了多久、游戏开没开、存了多少；
  提醒（"截图够了，可以结束了"，黄色框）；这一项的步骤；工具的提示（最近几行）。"靶场：武器"原来有一份武器名单
  可以打勾，2026-11-12 用户说一把一把勾太麻烦，去掉了（存好了几把照样显示在上面）
- 收尾："正常对局"一局一局确认 Evo 记下的战绩（对 / 不对，不对就改成正确的），再问有没有漏记的局、大厅的段位和分数对不对，
  可以勾"全部带上"（开发者要样本时）；"赛季数据页"看 Evo 读到了几项、核对了没有。备注（可以不写）→ 打包（也在另一个
  线程里，窗口不卡；确认对了的局的截图打包前删掉，见 tester_answers.py）
- 完成：压缩包在哪、多大，"打开文件夹""再测一项"
关窗口时还在录、还没打包，先问一句，不悄悄丢掉。只用本窗口的按钮，不注册全局键盘钩子（原则 1）。

样子和 Evo 的窗口一样（颜色取自 panel/static/style.css 的深色）；数字用 Windows 自带的 Bahnschrift（tkinter 用不了
Evo 面板的 Chakra Petch 网页字体），中文用微软雅黑。

职责拆分（纯结构拆分，行为与公开接口不变）：
- tester_ui.py：主题常量、Win32 辅助与通用 tkinter 组件（纯标准库，不回导业务模块）
- tester_finish.py：第 4 步“收尾”页（对局核对、缩略图、赛季核对与打包触发）
- 本模块（tester_window.py）：主窗口壳、欢迎/档案/选项目/录制/完成步骤与事件循环
"""

import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from tester_finish import TesterFinishMixin
from tester_projects import NO_LAUNCH_OPTIONS, welcome
from tester_ui import (
    ACCENT,
    ACCENT_TEXT,
    BG,
    BORDER,
    CARD,
    GOOD,
    INSET,
    LOG_LINES,
    MUTED,
    NAV_ON,
    REFRESH_MS,
    STEPS,
    TEXT,
    WARN_BG,
    WARN_BORDER,
    WARN_TEXT,
    TesterUiMixin,
    _font_family,
    dark_title_bar,
    make_dpi_aware,
    open_folder,
    show_value,
)

__all__ = [
    "ACCENT",
    "ACCENT_TEXT",
    "BG",
    "BORDER",
    "CARD",
    "GOOD",
    "INSET",
    "LOG_LINES",
    "MUTED",
    "NAV_ON",
    "REFRESH_MS",
    "STEPS",
    "TEXT",
    "WARN_BG",
    "WARN_BORDER",
    "WARN_TEXT",
    "TesterApp",
    "dark_title_bar",
    "icon_path",
    "make_dpi_aware",
    "open_folder",
    "run",
    "show_value",
]


class TesterApp(TesterUiMixin, TesterFinishMixin):
    """整个窗口。projects：tester_projects.load_projects()；profile：测试员档案（{} = 还没填）；
    new_session(项目, 档案, 写提示)：建一个 evo_tester.Session；evo_running()：Evo 开着没有；
    open_folder(压缩包)：打开文件夹选中它（测试时换掉）。"""

    def __init__(self, root, projects, profile, languages, save_profile, new_session, evo_running,
                 version, icon=None, open_folder=open_folder):
        self.root, self.projects, self.profile = root, projects, dict(profile)
        self.languages, self.save_profile = languages, save_profile
        self.new_session, self.evo_running, self.version = new_session, evo_running, version
        self.open_folder = open_folder
        self.queue = queue.Queue()
        self.session = self.stop = None
        self.state = "idle"  # idle / starting / recording / stopping / finishing / done
        self.project = None
        self.started_at = None
        self.zip_path = None

        root.title(f"Evo 测试工具 {version}")
        root.configure(bg=BG)
        self.scale = max(1.0, root.winfo_fpixels("1i") / 96)  # 屏幕缩放（150% = 1.5）：窗口大小跟着放大
        height = min(self.px(720), root.winfo_screenheight() - self.px(90))  # 1366×768 的笔记本上也放得下
        root.minsize(self.px(700), min(self.px(520), height))
        root.geometry(f"{self.px(780)}x{height}")
        if icon is not None:
            try:
                root.iconphoto(True, tk.PhotoImage(file=str(icon)))
            except tk.TclError:
                pass
        dark_title_bar(root)
        ui = _font_family(root, "Microsoft YaHei UI", "Microsoft YaHei")
        num = _font_family(root, "Bahnschrift", "Segoe UI")
        self.f_body = (ui, 10)
        self.f_small = (ui, 9)
        self.f_bold = (ui, 10, "bold")
        self.f_title = (ui, 14, "bold")
        self.f_num = (num, 20)
        self.f_brand = (num, 13, "bold")
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        style = ttk.Style(root)
        style.theme_use("clam")  # Windows 自带的滚动条不能改颜色；clam 的可以
        style.configure("Evo.Vertical.TScrollbar", background=CARD, troughcolor=BG, bordercolor=BG,
                        arrowcolor=MUTED, lightcolor=CARD, darkcolor=CARD, gripcount=0)
        style.map("Evo.Vertical.TScrollbar", background=[("active", NAV_ON)])

        top = tk.Frame(root, bg=BG)
        top.pack(fill="x", padx=24, pady=(16, 0))
        tk.Label(top, text="EVO", font=self.f_brand, fg=ACCENT, bg=BG).pack(side="left")
        tk.Label(top, text=f"  测试工具 {version}", font=self.f_body, fg=MUTED, bg=BG).pack(side="left")
        self.step_bar = tk.Frame(top, bg=BG)
        self.step_bar.pack(side="right")
        tk.Frame(root, bg=BORDER, height=1).pack(fill="x", padx=24, pady=(12, 0))
        self.body = tk.Frame(root, bg=BG)
        self.body.pack(fill="both", expand=True, padx=24, pady=16)

        self.show_welcome()  # 每次打开先是欢迎页，再到档案页（有上次填全的档案就问还用不用）
        self._tick_id = root.after(REFRESH_MS, self.tick)
        # 窗口关掉时取消下一次刷新（不然测试里一个接一个开窗口时，关掉的窗口还排着刷新，报 invalid command name）
        root.bind("<Destroy>", lambda e: root.after_cancel(self._tick_id) if e.widget is root else None, add="+")

    # ---------- 欢迎页 ----------

    def show_welcome(self):
        """每次打开先看到的（2026-11-12 用户要的）：这个工具是做什么的、怎么用，最后是黄指导的感谢。文字在 config/tester.json
        的 welcome 里。不算在 5 步里（右上角不显示第几步），点"继续"到档案页。"""
        text = welcome()
        self.clear(None)
        tk.Label(self.body, text=text["title"], font=self.f_title, fg=TEXT, bg=BG, anchor="w").pack(fill="x")
        bar = tk.Frame(self.body, bg=BG)  # 先放最下面的：窗口再矮，"继续"也看得见
        bar.pack(fill="x", side="bottom", pady=(12, 0))
        self.button(bar, "继续", self.show_profile, primary=True).pack(side="right")
        area = self.scroll_area(self.body)
        self.label(area, text["intro"], bg=BG).pack_configure(pady=(0, 2))

        grid = tk.Frame(area, bg=BG)
        grid.pack(fill="x", pady=(8, 0))
        for i, (name, about) in enumerate(text["purposes"]):
            box = tk.Frame(grid, bg=CARD, highlightthickness=1, highlightbackground=BORDER, padx=14, pady=10)
            box.grid(row=0, column=i, sticky="nsew", padx=(0, 6) if i == 0 else (6, 0))
            tk.Label(box, text=name, font=self.f_bold, fg=ACCENT, bg=CARD, anchor="w").pack(fill="x")
            self.label(box, about).pack_configure(pady=(4, 0))
            grid.columnconfigure(i, weight=1, uniform="p")

        box = self.card(area, pady=(12, 0))
        for i, (name, about) in enumerate(text["notes"]):
            self.label(box, name, bold=True).pack_configure(pady=(0 if i == 0 else 10, 0))
            self.label(box, about).pack_configure(pady=(2, 0))

        sign = tk.Frame(area, bg=BG)
        sign.pack(fill="x", pady=(16, 4))
        tk.Label(sign, text=text["thanks"], font=self.f_bold, fg=TEXT, bg=BG, anchor="e").pack(fill="x")
        tk.Label(sign, text=text["signature"], font=self.f_body, fg=MUTED, bg=BG, anchor="e").pack(fill="x",
                                                                                                 pady=(2, 0))

    # ---------- 1 档案 ----------

    def profile_complete(self):
        """档案三项都填了（今天以前存的档案可能没填启动项：要重新填）。"""
        return all(self.profile.get(key) for key in ("nickname", "game_language", "launch_options"))

    def show_profile(self, reuse=True):
        """档案页。每次打开都先到这里（2026-11-12 用户定的）：有上次填全的档案，先问这次还用不用（show_last_profile）；
        点"修改档案"、选项目页点"改"（reuse=False）、档案没填全时，是填写的样子（填过的都在框里）。"""
        if reuse and self.profile_complete():
            self.show_last_profile()
            return
        self.clear(0)
        self.title(self.body, "先填一下你的情况", "存在这个程序旁边，下次打开可以直接用。会跟着压缩包一起发给开发者，"
                                          "方便知道是谁、在什么设置下测的。")
        box = self.card(self.body, pady=(14, 0))
        self.label(box, "昵称（群里的名字）", bold=True)
        nickname, _ = self.entry(box, self.profile.get("nickname", ""))
        self.label(box, "游戏语言", bold=True).pack_configure(pady=(14, 0))
        lang = tk.StringVar(value=self.profile.get("game_language", ""))
        row = tk.Frame(box, bg=CARD)
        row.pack(fill="x", pady=(4, 0))
        for name in self.languages:
            tk.Radiobutton(row, text=name, value=name, variable=lang, font=self.f_body, fg=TEXT, bg=CARD,
                           selectcolor=INSET, tristatevalue="-",  # 还没选时不画成半选
                           activebackground=CARD, activeforeground=TEXT,
                           highlightthickness=0).pack(side="left", padx=(0, 16))
        self.label(box, "启动项", bold=True).pack_configure(pady=(14, 0))
        self.label(box, "Steam 或 EA App 里给 Apex 填的启动选项，比如 -w 2560 -h 1600 +cl_is_softened_locale 1", muted=True)
        # 必填（2026-11-12 用户定的）：没设过启动项的勾右边的"无"，输入框变灰
        old = self.profile.get("launch_options", "")
        row = tk.Frame(box, bg=CARD)
        row.pack(fill="x", pady=(4, 0))
        none = tk.BooleanVar(value=old == NO_LAUNCH_OPTIONS)
        tk.Checkbutton(row, text="无（没设过启动项）", variable=none, font=self.f_body, fg=TEXT, bg=CARD,
                       selectcolor=INSET, activebackground=CARD, activeforeground=TEXT, highlightthickness=0,
                       command=lambda: launch_box.config(state="disabled" if none.get() else "normal")).pack(
            side="right", padx=(16, 0))
        launch, launch_box = self.entry(row, "" if old == NO_LAUNCH_OPTIONS else old, side="left", expand=True,
                                        pady=0)
        launch_box.config(state="disabled" if none.get() else "normal")
        error = tk.Label(self.body, text="", font=self.f_body, fg=ACCENT, bg=BG, anchor="w")
        error.pack(fill="x", pady=(8, 0))

        def done():
            if not nickname.get().strip():
                error.config(text="请填一下昵称")
                return
            if not lang.get():
                error.config(text="请选一下游戏语言")
                return
            if not none.get() and not launch.get().strip():
                error.config(text="请填一下启动项；没设过就勾“无”")
                return
            self.profile = {"nickname": nickname.get().strip(), "game_language": lang.get(),
                            "launch_options": NO_LAUNCH_OPTIONS if none.get() else launch.get().strip()}
            self.save_profile(self.profile)
            self.show_projects()

        bar = tk.Frame(self.body, bg=BG)
        bar.pack(fill="x", side="bottom")
        self.button(bar, "下一步", done, primary=True).pack(side="right")

    def show_last_profile(self):
        """再次打开：列出上次的档案，问这次还用不用。"用上次的档案"直接到选项目（不重新存），"修改档案"到填写的样子。"""
        self.clear(0)
        self.title(self.body, "要直接用上次的档案吗？", "档案会跟着压缩包一起发给开发者，方便知道是谁、在什么设置下测的。")
        box = self.card(self.body, pady=(14, 0))
        self.label(box, "上次的档案", bold=True)
        grid = tk.Frame(box, bg=CARD)
        grid.pack(fill="x", pady=(6, 0))
        grid.columnconfigure(0, minsize=self.px(84))
        grid.columnconfigure(1, weight=1)
        rows = (("昵称", self.profile["nickname"]), ("游戏语言", self.profile["game_language"]),
                ("启动项", self.profile["launch_options"]))
        for i, (name, value) in enumerate(rows):
            tk.Label(grid, text=name, font=self.f_body, fg=MUTED, bg=CARD, anchor="nw").grid(
                row=i, column=0, sticky="nw", pady=(0 if i == 0 else 6, 0))
            self.autowrap(tk.Label(grid, text=value, font=self.f_body, fg=TEXT, bg=CARD, anchor="w",
                                   justify="left")).grid(row=i, column=1, sticky="we", pady=(0 if i == 0 else 6, 0))
        self.label(box, "换了游戏语言、启动项，或者换了人来测，请点“修改档案”", muted=True).pack_configure(pady=(12, 0))
        bar = tk.Frame(self.body, bg=BG)
        bar.pack(fill="x", side="bottom")
        self.button(bar, "用上次的档案", self.show_projects, primary=True).pack(side="right")
        self.button(bar, "修改档案", lambda: self.show_profile(reuse=False)).pack(side="right", padx=(0, 8))

    # ---------- 2 选项目 ----------

    def show_projects(self):
        self.clear(1)
        head = tk.Frame(self.body, bg=BG)
        head.pack(fill="x")
        tk.Label(head, text="选择测试项目", font=self.f_title, fg=TEXT, bg=BG).pack(side="left")
        who = f"{self.profile.get('nickname')} · {self.profile.get('game_language')}"
        tk.Button(head, text="改", command=lambda: self.show_profile(reuse=False), font=self.f_small, fg=MUTED, bg=BG, relief="flat", bd=0,
                  activebackground=BG, activeforeground=TEXT, cursor="hand2").pack(side="right")
        tk.Label(head, text=who, font=self.f_small, fg=MUTED, bg=BG).pack(side="right", padx=(0, 4))

        choice = tk.StringVar(value=self.project["key"] if self.project else next(iter(self.projects)))
        cards = {}
        grid = tk.Frame(self.body, bg=BG)
        grid.pack(fill="x", pady=(12, 0))
        bar = tk.Frame(self.body, bg=BG)  # 先放最下面的：窗口再矮，"开始"也看得见
        bar.pack(fill="x", side="bottom", pady=(12, 0))
        detail = self.scroll_area(self.body)

        def pick(*_):
            for key, frame in cards.items():
                frame.config(highlightbackground=ACCENT if key == choice.get() else BORDER)
            for child in detail.winfo_children():
                child.destroy()
            project = self.projects[choice.get()]
            if project.get("evo") == "required" and not self.evo_running():
                self.warn(detail, "没看到 Evo 在运行。这一项打完要对 Evo 记下的战绩，请先打开 Evo。"
                                  "不开也能录，但截图会全部带上，压缩包很大", pady=(0, 10))
            self.steps_card(detail, project)

        for i, (key, project) in enumerate(self.projects.items()):
            frame = tk.Frame(grid, bg=CARD, highlightthickness=2, highlightbackground=BORDER, padx=12, pady=10,
                             cursor="hand2")
            frame.grid(row=i // 2, column=i % 2, sticky="nsew", padx=(0 if i % 2 == 0 else 6, 0 if i % 2 else 6),
                       pady=6)
            tk.Radiobutton(frame, text=project["name"], value=key, variable=choice, command=pick, font=self.f_bold,
                           fg=TEXT, bg=CARD, selectcolor=INSET, activebackground=CARD, activeforeground=TEXT,
                           highlightthickness=0, anchor="w").pack(fill="x")
            summary = tk.Label(frame, text=project["summary"], font=self.f_small, fg=MUTED, bg=CARD, anchor="w",
                               justify="left")
            self.autowrap(summary)
            summary.pack(fill="x", padx=(22, 0))
            for widget in (frame, summary):
                widget.bind("<Button-1>", lambda _e, k=key: (choice.set(k), pick()))
            cards[key] = frame
        grid.columnconfigure(0, weight=1, uniform="c")
        grid.columnconfigure(1, weight=1, uniform="c")
        pick()
        self.button(bar, "开始", lambda: self.start(self.projects[choice.get()]), primary=True).pack(side="right")

    # ---------- 3 录制 ----------

    def start(self, project):
        self.project = project
        self.stop = threading.Event()
        self.session = self.new_session(project, self.profile, lambda text: self.queue.put(("log", text)),
                                        lambda text: self.queue.put(("notice", text)))
        self.state = "starting"
        self.started_at = time.monotonic()
        self.show_recording()
        threading.Thread(target=self._record, daemon=True).start()

    def _record(self):
        try:
            self.session.start()
            self.queue.put(("started", None))
            self.queue.put(("ended", self.session.run(self.stop)))
        except Exception as e:  # 截屏对象、诊断信息出了意外：告诉测试员，截到的照样能打包
            self.queue.put(("log", f"⚠ 出错了：{type(e).__name__}: {e}"))
            self.queue.put(("ended", f"出错了：{e}"))

    def show_recording(self):
        self.clear(2)
        project = self.project
        head = self.card(self.body)
        row = tk.Frame(head, bg=CARD)
        row.pack(fill="x")
        self.v_state = tk.Label(row, text="正在准备……", font=self.f_bold, fg=TEXT, bg=CARD, anchor="w")
        self.v_state.pack(side="left")
        self.v_time = tk.Label(row, text="0:00", font=self.f_num, fg=TEXT, bg=CARD)
        self.v_time.pack(side="right")
        self.v_count = tk.Label(head, text="", font=self.f_body, fg=MUTED, bg=CARD, anchor="w")
        self.v_count.pack(fill="x")
        self.notice = tk.Frame(self.body, bg=BG)  # 提醒（时间、大小快到了等）
        self.notice.pack(fill="x")

        bar = tk.Frame(self.body, bg=BG)  # 先放最下面的：窗口再矮，"结束"也看得见
        bar.pack(fill="x", side="bottom", pady=(12, 0))
        self.b_end = self.button(bar, "结束", self.end, primary=True)
        self.b_end.pack(side="right")
        tk.Label(bar, text="打完回到这里点“结束”。关掉游戏也会自动结束。", font=self.f_small, fg=MUTED,
                 bg=BG).pack(side="left")
        self.v_log = tk.Text(self.body, height=4, font=self.f_small, fg=MUTED, bg=INSET, relief="flat",
                             highlightthickness=1, highlightbackground=BORDER, wrap="word", padx=8, pady=6)
        self.v_log.pack(fill="x", side="bottom")
        self.v_log.config(state="disabled")
        tk.Label(self.body, text="提示", font=self.f_small, fg=MUTED, bg=BG, anchor="w").pack(fill="x", side="bottom",
                                                                                         pady=(10, 2))

        middle = self.scroll_area(self.body)
        self.steps_card(middle, project)

    def end(self):
        if self.state in ("starting", "recording"):
            self.stop.set()
            self.state = "stopping"
            self.b_end.config(text="正在停下……", state="disabled")

    def _append_log(self, text):
        if not hasattr(self, "v_log") or not self.v_log.winfo_exists():
            return
        self.v_log.config(state="normal")
        self.v_log.insert("end", text.strip() + "\n")
        lines = int(self.v_log.index("end-1c").split(".")[0])
        if lines > LOG_LINES:
            self.v_log.delete("1.0", f"{lines - LOG_LINES}.0")
        self.v_log.see("end")
        self.v_log.config(state="disabled")

    def _show_notice(self, text):
        """录的时候的提醒：黄色框放在状态下面（最多留 3 条），提示区也写一行。"""
        self._append_log(f"提醒：{text}")
        if not hasattr(self, "notice") or not self.notice.winfo_exists():
            return
        boxes = self.notice.winfo_children()
        if len(boxes) >= 3:
            boxes[0].destroy()
        self.warn(self.notice, f"{time.strftime('%H:%M')}  {text}", pady=(10, 0))

    def _refresh_recording(self):
        rec = self.session.recorder if self.session else None
        if not hasattr(self, "v_time") or not self.v_time.winfo_exists():
            return
        seconds = int(time.monotonic() - self.started_at)
        self.v_time.config(text=f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}" if seconds >= 3600
                           else f"{seconds // 60}:{seconds % 60:02d}")
        if rec is None:
            return
        if self.state == "stopping":
            self.v_state.config(text="正在停下……", fg=MUTED)
        elif rec.game_on:
            self.v_state.config(text="● 正在录（游戏开着）", fg=GOOD)
        else:
            self.v_state.config(text="等游戏打开（打开 Apex 后自动开始录）", fg=WARN_TEXT)
        parts = [f"存了 {rec.saved} 张", f"{rec.mb:.0f} MB"]
        if hasattr(rec, "pages"):
            parts.insert(0, f"存好了 {rec.pages} 页")
        if hasattr(rec, "done"):
            parts.insert(0, f"存好了 {len(rec.done)} 把")
        self.v_count.config(text="  ·  ".join(parts))

    # ---------- 5 完成 ----------

    def show_done(self, zip_path):
        self.clear(4)
        self.state = "done"
        self.zip_path = zip_path
        if zip_path is None:
            self.title(self.body, "打包没成功", f"截图都在这个文件夹里，可以自己压缩后发给开发者：\n{self.session.folder}")
        else:
            size = zip_path.stat().st_size / 2 ** 20
            self.title(self.body, "好了，谢谢！", "把这个压缩包发给 Evo 开发者就行（QQ 群或者网盘都可以）。")
            box = self.card(self.body, pady=(14, 0))
            self.label(box, zip_path.name, bold=True)
            self.label(box, f"{size:.0f} MB · 在 {zip_path.parent}", muted=True)
        bar = tk.Frame(self.body, bg=BG)
        bar.pack(fill="x", side="bottom")
        self.button(bar, "关闭", self.root.destroy).pack(side="right")
        self.button(bar, "再测一项", self.show_projects).pack(side="right", padx=(0, 8))
        if zip_path is not None:
            self.button(bar, "打开文件夹", lambda: self.open_folder(zip_path), primary=True).pack(side="left")
            self.open_folder(zip_path)

    # ---------- 刷新、关窗口 ----------

    def tick(self):
        while True:
            try:
                kind, value = self.queue.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                self._append_log(value)
            elif kind == "notice":
                self._show_notice(value)
            elif kind == "started" and self.state == "starting":
                self.state = "recording"
            elif kind == "ended":
                self.show_finish(value)
            elif kind == "packed":
                self.show_done(value)
        if self.state in ("starting", "recording", "stopping"):
            self._refresh_recording()
        self._tick_id = self.root.after(REFRESH_MS, self.tick)

    def on_close(self):
        if self.state in ("starting", "recording"):
            if messagebox.askyesno("还在录", "还在录。现在结束，去打包吗？\n（选“否”接着录）", parent=self.root):
                self.end()
            return
        if self.state in ("stopping", "finishing"):
            folder = self.session.folder if self.session else ""
            if not messagebox.askyesno("还没打包", f"还没打包。现在关掉的话，截图留在这个文件夹里：\n{folder}\n\n确定关掉吗？",
                                       parent=self.root):
                return
            if self.stop is not None:
                self.stop.set()
        self.root.destroy()


def run(projects, profile, languages, save_profile, new_session, evo_running, version, icon=None):
    """打开窗口，关掉才返回。"""
    make_dpi_aware()
    root = tk.Tk()
    TesterApp(root, projects, profile, languages, save_profile, new_session, evo_running, version, icon)
    root.mainloop()


def icon_path():
    """窗口左上角的图标：Evo 的图标（打包时放进 exe，见 tools/tester.spec）。"""
    base = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
    path = base / "assets" / "icon" / "evo.png"
    return path if path.is_file() else None
