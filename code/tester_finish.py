"""测试工具第 4 步“收尾”页：对局战绩逐局核对、总结页缩略图、赛季数据核对与触发打包。

仅依赖 tester_ui 与 tester_answers，不回导 tester_window。
"""

import threading
import tkinter as tk

from tester_answers import FIELDS, MODE_LABELS, evidence_file, parse_time, rank_text
from tester_ui import ACCENT, BG, BORDER, CARD, INSET, MUTED, TEXT, WARN_BORDER, WARN_TEXT, show_value


class TesterFinishMixin:
    """收尾确认页（第 4 步）的视图构建与答案采集逻辑。"""

    def show_finish(self, reason):
        self.clear(3)
        self.state = "finishing"
        rec = self.session.recorder
        if rec is None or self.session.info is None:  # 还没开始截屏就出错了：没有东西可打包
            self.state = "done"
            self.title(self.body, "没录成", f"{reason}。请把这个文件夹里的 tool_log.txt 发给开发者：\n{self.session.folder}")
            bar = tk.Frame(self.body, bg=BG)
            bar.pack(fill="x", side="bottom")
            self.button(bar, "关闭", self.root.destroy).pack(side="right")
            self.button(bar, "返回", self.show_projects).pack(side="right", padx=(0, 8))
            return
        self.title(self.body, "录好了", f"结束的原因：{reason}。存了 {rec.saved} 张，{rec.mb:.0f} MB。")
        bar = tk.Frame(self.body, bg=BG)  # 先放最下面的："打包"一直看得见
        bar.pack(fill="x", side="bottom", pady=(12, 0))
        status = tk.Label(bar, text="", font=self.f_body, fg=MUTED, bg=BG, anchor="w", justify="left")
        status.pack(side="left", fill="x", expand=True)
        area = self.scroll_area(self.body)
        kind = self.project.get("answers")
        collect, missing = (lambda: None), (lambda: [])  # 对答案的项目才有要交给打包的答案、要选的题
        if kind == "matches":
            collect, missing = self.match_answers(area, status)
        elif kind == "season_stats":
            self.season_answers(area)
        box = self.card(area, pady=(10, 0))
        self.label(box, "备注（可以不写）", bold=True)
        self.label(box, "比如哪里不对、大概几点几分，开发者看截图时好找", muted=True)
        note = tk.Text(box, height=4, font=self.f_body, fg=TEXT, bg=INSET, insertbackground=TEXT, relief="flat",
                       highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT, wrap="word",
                       padx=8, pady=6)
        note.pack(fill="x", pady=(4, 0))

        def pack_up():
            # 每局都选了、两题都答了才能打包（2026-11-12 用户定的：11-04 三位测试员 8 局一局都没选，记对的局一张截图没删）
            problems = missing()
            if problems:
                for frame, _name in problems:
                    frame.config(highlightbackground=ACCENT, highlightthickness=2)
                status.config(text=f"还没选：{'、'.join(name for _f, name in problems)}", fg=ACCENT)
                area.scroll_to(problems[0][0])
                return
            button.config(text="正在打包……", state="disabled")
            status.config(text="截图多时要一会儿，别关窗口", fg=MUTED)
            text, answers = note.get("1.0", "end").strip(), collect()
            threading.Thread(target=lambda: self.queue.put(("packed", self.session.finish(text, answers))),
                             daemon=True).start()

        button = self.button(bar, "打包", pack_up, primary=True)
        button.pack(side="right")

    def thumbnail(self, parent, path):
        """Evo 存的总结页截图，缩成小图；点一下用 Windows 的看图程序打开大图。打不开返回 None（照旧只显示数字）。"""
        try:
            from PIL import Image, ImageTk

            with Image.open(path) as img:
                img.thumbnail((self.px(176), self.px(99)))
                photo = ImageTk.PhotoImage(img)
        except Exception:  # 图坏了、PIL 用不了：不显示就是了
            return None
        self._photos.append(photo)  # tkinter 的图片要留着引用，不然会被回收、显示成空白
        frame = tk.Frame(parent, bg=CARD)
        pic = tk.Label(frame, image=photo, bg=CARD, cursor="hand2", highlightthickness=1, highlightbackground=BORDER)
        pic.pack()
        tip = tk.Label(frame, text="总结页截图 · 点开看大图", font=self.f_small, fg=MUTED, bg=CARD, cursor="hand2")
        tip.pack(pady=(2, 0))
        for widget in (pic, tip):
            widget.bind("<Button-1>", lambda _e: self.open_image(path))
        return frame

    def match_answers(self, area, status):
        """正常对局：一局一局确认 Evo 记下的战绩，再问漏记、大厅（2026-11-12 用户定的改法）：
        - 每局旁边放 Evo 存的总结页截图（matches.evidence_path），测试员对着截图核对，不用凭记忆；找不到就只显示数字
        - 每局三个选项：对 / 不对 / 记不清（记不清 = 没确认，截图照样带上）；选了"不对"才出现改数字的格子，改过的标黄
        - 每局都选了、两题都答了才能打包：返回 (collect, missing)，missing() = 还没选的 [(那一块, 名字)]，打包时检查
        status：最下面那行字，显示选了几项。"""
        record = self.session.evo_record()
        matches, db = record["局"], record["数据库"]
        self._photos = []
        if db is None:
            self.warn(area, "没找到 Evo 的战绩（这台电脑上没装 Evo，或者没打开过）。截图会全部带上")
        elif not matches:
            self.warn(area, "这段时间 Evo 一局都没记下，截图会全部带上。请在下面的备注里写一下打了几局、大概几点、第几名")
        else:
            self.label(area, f"这段时间 Evo 记下了 {len(matches)} 局。请对照每局的总结页截图，一局一局选「对」「不对」"
                             "或「记不清」。选「对」的局不带截图，压缩包会小很多", bg=BG)
        asks = []  # [(变量, 那一块, 名字)]：要选的题，按顺序

        def progress(*_a):
            if not asks:
                return
            done = sum(1 for var, _f, _n in asks if var.get())
            left = len(asks) - done
            status.config(text=f"已选 {done} / {len(asks)} 项" + ("，都选好了，可以打包" if left == 0 else ""), fg=MUTED)

        def ask(var, frame, name):
            asks.append((var, frame, name))
            # 选了就去掉红框（打包时没选的会标红框）
            var.trace_add("write", lambda *_a: (frame.config(highlightbackground=BORDER, highlightthickness=1),
                                                progress()))

        judged = {}
        for i, match in enumerate(matches, 1):
            box = self.card(area, pady=(10, 0))
            head = tk.Frame(box, bg=CARD)
            head.pack(fill="x")
            facts = [f"第 {i} 局", f"{match['last_read']:%H:%M} 读完"]
            facts += [MODE_LABELS.get(match.get("mode"), match.get("mode")), match.get("map"), match.get("legend")]
            tk.Label(head, text=" · ".join(str(f) for f in facts if f), font=self.f_bold, fg=TEXT, bg=CARD,
                     anchor="w").pack(side="left")
            if match.get("needs_review"):
                tk.Label(head, text="Evo 标了待确认", font=self.f_small, fg=WARN_TEXT, bg=CARD).pack(side="right")
                self.label(box, match.get("review_note") or "读得不确定", muted=True)
            row = tk.Frame(box, bg=CARD)
            row.pack(fill="x", pady=(8, 0))
            shot = evidence_file(db, match.get("evidence_path"))
            thumb = self.thumbnail(row, shot) if shot is not None else None
            if thumb is not None:
                thumb.pack(side="left", anchor="n", padx=(0, 14))
            right = tk.Frame(row, bg=CARD)
            right.pack(side="left", fill="x", expand=True, anchor="n")
            grid = tk.Frame(right, bg=CARD)
            grid.pack(fill="x")
            for col, (key, name) in enumerate(FIELDS):
                tk.Label(grid, text=name, font=self.f_small, fg=MUTED, bg=CARD, anchor="w").grid(
                    row=0, column=col, sticky="w", padx=(0, 18))
                tk.Label(grid, text=show_value(key, match[key]), font=self.f_bold, fg=TEXT, bg=CARD, anchor="w").grid(
                    row=1, column=col, sticky="w", padx=(0, 18))
            verdict = tk.StringVar(value="")
            fix = tk.Frame(right, bg=CARD)  # 选了"不对"才出现：改成正确的
            values = self.fix_fields(fix, match)
            self.choices(right, [("对", "对"), ("不对", "不对"), ("记不清", "记不清")], verdict,
                         on_pick=lambda v, f=fix: f.pack(fill="x", pady=(8, 0)) if v == "不对" else f.pack_forget())
            ask(verdict, box, f"第 {i} 局")
            judged[match["match_id"]] = (match, values, verdict)

        missed = tk.StringVar(value="")
        lobby_verdict, lobby_fix = tk.StringVar(value=""), tk.StringVar(value="")
        keep_all = tk.BooleanVar(value=False)
        if db is not None:
            box = self.card(area, pady=(10, 0))
            self.label(box, "这段时间还有 Evo 没记下的局吗？", bold=True)
            hint = tk.Label(box, text="在下面的备注里写一下大概几点、第几名", font=self.f_small, fg=MUTED, bg=CARD, anchor="w")
            self.choices(box, [("没有", "没有"), ("有", "有")], missed,
                         on_pick=lambda v, h=hint: h.pack(fill="x", pady=(6, 0)) if v == "有" else h.pack_forget())
            ask(missed, box, "有没有漏记的局")
        lobby = record["大厅"][-1] if record["大厅"] else None
        # 最后一局之后 Evo 还没读过大厅（打完没回大厅，或者回了马上点结束）：问的会是开局前的段位，这一项不用判断
        # （2026-11-04 一位测试员因此判了"不对"，其实 Evo 一分钟后回到大厅读对了）
        read_at = parse_time(lobby["read_at"]) if lobby is not None else None
        stale = bool(matches) and read_at is not None and read_at < matches[-1]["last_read"]
        if stale:
            box = self.card(area, pady=(10, 0))
            self.label(box, f"大厅：Evo 最后读到的「{rank_text(lobby)}」是最后一局开始前的，这局打完还没回到大厅读，"
                            "这一项不用判断。下次打完回到大厅、停几秒再点结束", muted=True)
        elif lobby is not None:
            box = self.card(area, pady=(10, 0))
            self.label(box, f"大厅现在显示的段位和分数是「{rank_text(lobby)}」吗？", bold=True)
            fix_row = tk.Frame(box, bg=CARD)
            tk.Label(fix_row, text="正确的是", font=self.f_body, fg=MUTED, bg=CARD).pack(side="left", padx=(0, 8))
            self.entry(fix_row, side="left", pady=0)[1].config(textvariable=lobby_fix, width=18)
            self.choices(box, [("对", "对"), ("不对", "不对")], lobby_verdict,
                         on_pick=lambda v, r=fix_row: r.pack(fill="x", pady=(8, 0)) if v == "不对" else r.pack_forget())
            ask(lobby_verdict, box, "大厅的段位和分数")
        tk.Checkbutton(area, text="这次的截图全部带上（开发者要样本时勾）", variable=keep_all, font=self.f_body, fg=TEXT,
                       bg=BG, selectcolor=INSET, activebackground=BG, activeforeground=TEXT, highlightthickness=0,
                       anchor="w").pack(fill="x", pady=(10, 0))
        progress()

        def collect():
            out = {"局": {}, "漏记": missed.get() or None, "大厅": None, "全部带上": keep_all.get()}
            for match_id, (match, values, verdict) in judged.items():
                fixed = {}
                if verdict.get() == "不对":
                    for key, var in values.items():
                        text = var.get().strip()
                        if text != ("" if match[key] is None else str(match[key])):
                            fixed[key] = int(text) if text.lstrip("+-").isdigit() else text
                out["局"][match_id] = {"判断": verdict.get() or None, "正确的": fixed}
            if lobby is not None:
                out["大厅"] = {"Evo 读的": rank_text(lobby),
                             "判断": "还没读到最后一局之后的大厅" if stale else (lobby_verdict.get() or None),
                             "正确的": "" if stale or lobby_verdict.get() != "不对" else lobby_fix.get().strip()}
            return out

        def missing():
            return [(frame, name) for var, frame, name in asks if not var.get()]

        return collect, missing

    def fix_fields(self, parent, match):
        """选了"不对"以后改数字的格子：每项一个，先填着 Evo 读的；改过的标黄。返回 {项: 变量}。"""
        self.label(parent, "把不对的改成正确的（改过的会标黄）", muted=True)
        grid = tk.Frame(parent, bg=CARD)
        grid.pack(fill="x", pady=(4, 0))
        values = {}
        for col, (key, name) in enumerate(FIELDS):
            tk.Label(grid, text=name, font=self.f_small, fg=MUTED, bg=CARD, anchor="w").grid(
                row=0, column=col, sticky="w", padx=(0, 10))
            old = "" if match[key] is None else str(match[key])
            var = tk.StringVar(value=old)
            box = tk.Entry(grid, textvariable=var, width=7, font=self.f_body, fg=TEXT, bg=INSET, insertbackground=TEXT,
                           relief="flat", highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT)
            box.grid(row=1, column=col, sticky="we", padx=(0, 10), ipady=3)
            var.trace_add("write", lambda *_a, v=var, b=box, o=old: b.config(
                fg=WARN_TEXT if v.get().strip() != o else TEXT,
                highlightbackground=WARN_BORDER if v.get().strip() != o else BORDER))
            values[key] = var
        return values

    def season_answers(self, area):
        """赛季数据页：Evo 读到了几项、核对保存了几项（没核对的提醒先去 Evo 的"赛季"页核对）。"""
        frame = tk.Frame(area, bg=BG)
        frame.pack(fill="x")

        def fill():
            for child in frame.winfo_children():
                child.destroy()
            record = self.session.evo_record()
            rows = record["赛季"]
            if record["数据库"] is None:
                self.warn(frame, "没找到 Evo 的数据（这台电脑上没装 Evo，或者没打开过）。截图照样带上")
                return
            if not rows:
                self.warn(frame, "这段时间 Evo 一页数据页都没读到（可能没点“开始录入”，或者还认不出这种画面）。截图照样带上")
                return
            pending = sum(1 for r in rows if r.get("status") == "pending")
            box = self.card(frame)
            self.label(box, f"Evo 读到了 {len(rows)} 项：核对保存了 {len(rows) - pending} 项，还有 {pending} 项没核对",
                       bold=True)
            if pending:
                self.label(box, "最好先到 Evo 的“赛季”页核对、保存（改成游戏里显示的数），再点“重新看一下”。不核对也能打包",
                           muted=True)
                self.button(box, "重新看一下", fill).pack(anchor="w", pady=(8, 0))

        fill()
