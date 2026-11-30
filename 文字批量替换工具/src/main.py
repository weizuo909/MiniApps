# -*- coding: utf-8 -*-
"""
文字批量替换工具 — 主界面 v1.3

布局：
- 左侧：目标选择（紧凑）+ 多规则查找替换编辑区 + 选项 + 执行
- 右侧：全高运行日志（独立滚动）
"""

from __future__ import annotations

import re
import sys
import threading
import traceback
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image
from tkinterdnd2 import DND_FILES, TkinterDnD

from replacer import (
    APP_NAME,
    APP_VERSION,
    EXCEL_SUFFIXES,
    WORD_SUFFIXES,
    ReplaceOptions,
    ReplacePair,
    process_folder,
    process_paths,
)


def resource_path(*parts: str) -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base = Path(sys._MEIPASS)
    else:
        base = Path(__file__).resolve().parent
    return base.joinpath(*parts)


ASSETS = resource_path("assets")
LOGO_PNG = ASSETS / "logo.png"
LOGO_ICO = ASSETS / "logo.ico"

# (亮色, 暗色) — 跟随系统浅/深色，保证底色与字体对比清晰
COLOR_BG = ("#F1F5F9", "#0B1220")
COLOR_CARD = ("#FFFFFF", "#111827")
COLOR_CARD2 = ("#E2E8F0", "#1F2937")
COLOR_ACCENT = ("#0284C7", "#0EA5E9")
COLOR_ACCENT_HOVER = ("#0369A1", "#0284C7")
COLOR_OK = ("#16A34A", "#22C55E")
COLOR_OK_HOVER = ("#15803D", "#16A34A")
COLOR_WARN = ("#D97706", "#F59E0B")
COLOR_DANGER = ("#DC2626", "#EF4444")
COLOR_TEXT = ("#0F172A", "#F8FAFC")
COLOR_MUTED = ("#475569", "#94A3B8")
COLOR_BORDER = ("#CBD5E1", "#334155")
COLOR_INPUT = ("#FFFFFF", "#0F172A")
COLOR_DROP = ("#E0F2FE", "#0C4A6E")
# 日志区跟随系统：亮底深字 / 暗底浅字
COLOR_LOG_BG = ("#F8FAFC", "#0F172A")
COLOR_LOG_FG = ("#0F172A", "#E2E8F0")
COLOR_LOG_SELECT = ("#BAE6FD", "#1E3A5F")
COLOR_DANGER_HOVER = ("#FECACA", "#7F1D1D")
COLOR_ON_ACCENT = ("#FFFFFF", "#FFFFFF")

FONT = "Microsoft YaHei UI"


def theme_color(value):
    """把 (light, dark) 解析为当前系统外观下的单色（供原生 tk 使用）。"""
    if isinstance(value, (tuple, list)) and len(value) >= 2:
        return value[0] if str(ctk.get_appearance_mode()).lower() == "light" else value[1]
    return value


def apply_readable_ctk_theme() -> None:
    """覆盖 CTk 默认浅灰按钮字，保证亮色模式下次级按钮可读。"""
    t = ctk.ThemeManager.theme
    readable = ["#0F172A", "#F8FAFC"]
    muted = ["#475569", "#94A3B8"]
    disabled = ["#94A3B8", "#64748B"]
    for key in (
        "CTkButton",
        "CTkLabel",
        "CTkEntry",
        "CTkTextbox",
        "CTkCheckBox",
        "CTkRadioButton",
        "CTkSwitch",
        "CTkOptionMenu",
        "CTkComboBox",
    ):
        if key in t and isinstance(t[key], dict):
            t[key]["text_color"] = list(readable)
            if "text_color_disabled" in t[key]:
                t[key]["text_color_disabled"] = list(disabled)
            if "placeholder_text_color" in t[key]:
                t[key]["placeholder_text_color"] = list(muted)
    if "CTkButton" in t:
        t["CTkButton"]["text_color_disabled"] = list(disabled)
SUPPORTED_SUFFIXES = EXCEL_SUFFIXES | WORD_SUFFIXES


class PairRow:
    """单条查找替换规则行。"""

    def __init__(self, parent: ctk.CTkFrame, on_delete, find: str = "", replace: str = ""):
        self.frame = ctk.CTkFrame(parent, fg_color=COLOR_CARD2, corner_radius=8)
        self.find_var = ctk.StringVar(value=find)
        self.replace_var = ctk.StringVar(value=replace)

        self.find_entry = ctk.CTkEntry(
            self.frame,
            textvariable=self.find_var,
            placeholder_text="查找内容",
            font=ctk.CTkFont(family=FONT, size=12),
            height=32,
            fg_color=COLOR_INPUT,
            border_color=COLOR_BORDER,
            text_color=COLOR_TEXT,
        )
        self.find_entry.pack(side="left", fill="x", expand=True, padx=(8, 4), pady=6)

        ctk.CTkLabel(
            self.frame,
            text="→",
            font=ctk.CTkFont(family=FONT, size=14, weight="bold"),
            text_color=COLOR_ACCENT,
            width=24,
        ).pack(side="left")

        self.replace_entry = ctk.CTkEntry(
            self.frame,
            textvariable=self.replace_var,
            placeholder_text="替换为",
            font=ctk.CTkFont(family=FONT, size=12),
            height=32,
            fg_color=COLOR_INPUT,
            border_color=COLOR_BORDER,
            text_color=COLOR_TEXT,
        )
        self.replace_entry.pack(side="left", fill="x", expand=True, padx=(4, 4), pady=6)

        ctk.CTkButton(
            self.frame,
            text="×",
            width=32,
            height=32,
            font=ctk.CTkFont(family=FONT, size=16, weight="bold"),
            fg_color=COLOR_CARD,
            hover_color=COLOR_DANGER_HOVER,
            text_color=COLOR_DANGER,
            command=lambda: on_delete(self),
        ).pack(side="left", padx=(0, 8), pady=6)

    def pack(self, **kw):
        self.frame.pack(**kw)

    def destroy(self):
        self.frame.destroy()

    def to_pair(self) -> ReplacePair:
        return ReplacePair(find=self.find_var.get(), replace=self.replace_var.get())


class App(ctk.CTk, TkinterDnD.DnDWrapper):
    def __init__(self):
        super().__init__()
        self.TkdndVersion = TkinterDnD._require(self)

        self.title(f"{APP_NAME} v{APP_VERSION}")
        self.geometry("1180x760")
        self.minsize(1000, 640)
        self.configure(fg_color=COLOR_BG)

        try:
            if LOGO_ICO.exists():
                self.iconbitmap(str(LOGO_ICO))
        except Exception:
            pass

        ctk.set_appearance_mode("System")
        ctk.set_default_color_theme("blue")
        apply_readable_ctk_theme()

        self._logo_image = None
        self._busy = False
        self._stop_flag = False
        self._worker: threading.Thread | None = None
        self._drop_targets: list = []
        self._extra_files: list[Path] = []
        self._pair_rows: list[PairRow] = []

        self.folder_var = ctk.StringVar(value="")
        self.case_var = ctk.BooleanVar(value=True)
        self.subfolder_var = ctk.BooleanVar(value=True)
        self.excel_var = ctk.BooleanVar(value=True)
        self.word_var = ctk.BooleanVar(value=True)
        self.sheet_name_var = ctk.BooleanVar(value=False)
        self.formula_var = ctk.BooleanVar(value=False)
        self.status_var = ctk.StringVar(value="就绪 — 左侧配置规则，右侧查看日志")
        self.selection_var = ctk.StringVar(value="未选择目标")
        self.pair_count_var = ctk.StringVar(value="0 条规则")

        self._build_ui()
        self._setup_drag_drop()
        self._add_pair_row()
        self._add_pair_row()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Control-Return>", lambda e: self.start_work())
        self.bind("<Control-o>", lambda e: self.choose_folder())

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        self._build_header()

        # 主体：左配置 / 右日志 — 高度铺满
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=12, pady=(8, 4))
        body.grid_columnconfigure(0, weight=5, minsize=420)
        body.grid_columnconfigure(1, weight=6, minsize=360)
        body.grid_rowconfigure(0, weight=1)

        left = ctk.CTkFrame(body, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        left.grid_rowconfigure(1, weight=1)
        left.grid_columnconfigure(0, weight=1)

        right = ctk.CTkFrame(body, fg_color=COLOR_CARD, corner_radius=12)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_rowconfigure(1, weight=1)
        right.grid_columnconfigure(0, weight=1)

        self._build_left_panel(left)
        self._build_right_log(right)
        self._build_footer()

    def _build_header(self):
        header = ctk.CTkFrame(self, fg_color=COLOR_CARD, corner_radius=0, height=72)
        header.pack(fill="x")
        header.pack_propagate(False)

        left = ctk.CTkFrame(header, fg_color="transparent")
        left.pack(side="left", padx=16, pady=10)

        if LOGO_PNG.exists():
            try:
                img = Image.open(LOGO_PNG)
                self._logo_image = ctk.CTkImage(
                    light_image=img, dark_image=img, size=(42, 42)
                )
                ctk.CTkLabel(left, image=self._logo_image, text="").pack(
                    side="left", padx=(0, 12)
                )
            except Exception:
                pass

        titles = ctk.CTkFrame(left, fg_color="transparent")
        titles.pack(side="left")
        ctk.CTkLabel(
            titles,
            text=APP_NAME,
            font=ctk.CTkFont(family=FONT, size=20, weight="bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w")
        ctk.CTkLabel(
            titles,
            text="多规则替换 · 左配置右日志 · 兼容 xls/xlsx/doc/docx",
            font=ctk.CTkFont(family=FONT, size=11),
            text_color=COLOR_MUTED,
        ).pack(anchor="w")

        right = ctk.CTkFrame(header, fg_color="transparent")
        right.pack(side="right", padx=16)
        ctk.CTkLabel(
            right,
            textvariable=self.pair_count_var,
            font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
            corner_radius=8,
            fg_color=COLOR_CARD2,
            text_color=COLOR_ACCENT,
            padx=12,
            pady=6,
        ).pack()

    def _build_left_panel(self, parent):
        # 1. 目标选择（紧凑）
        target = ctk.CTkFrame(parent, fg_color=COLOR_CARD, corner_radius=12)
        target.grid(row=0, column=0, sticky="ew", pady=(0, 8))

        head = ctk.CTkFrame(target, fg_color="transparent")
        head.pack(fill="x", padx=12, pady=(10, 4))
        ctk.CTkLabel(
            head,
            text="① 选择目标",
            font=ctk.CTkFont(family=FONT, size=13, weight="bold"),
            text_color=COLOR_TEXT,
        ).pack(side="left")
        ctk.CTkLabel(
            head,
            textvariable=self.selection_var,
            font=ctk.CTkFont(family=FONT, size=11),
            text_color=COLOR_MUTED,
        ).pack(side="right")

        self.drop_zone = ctk.CTkFrame(
            target,
            fg_color=COLOR_INPUT,
            corner_radius=8,
            border_width=1,
            border_color=COLOR_BORDER,
            height=52,
        )
        self.drop_zone.pack(fill="x", padx=12, pady=(0, 6))
        self.drop_zone.pack_propagate(False)
        self.drop_hint = ctk.CTkLabel(
            self.drop_zone,
            text="拖入文件夹 / Excel / Word 到此处",
            font=ctk.CTkFont(family=FONT, size=12),
            text_color=COLOR_MUTED,
        )
        self.drop_hint.pack(expand=True)

        row = ctk.CTkFrame(target, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=(0, 10))
        self.folder_entry = ctk.CTkEntry(
            row,
            textvariable=self.folder_var,
            font=ctk.CTkFont(family=FONT, size=12),
            height=32,
            fg_color=COLOR_INPUT,
            border_color=COLOR_BORDER,
            text_color=COLOR_TEXT,
            placeholder_text="文件夹路径…",
        )
        self.folder_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(
            row,
            text="文件夹",
            width=64,
            height=32,
            font=ctk.CTkFont(family=FONT, size=12),
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            text_color=COLOR_ON_ACCENT,
            command=self.choose_folder,
        ).pack(side="left", padx=(0, 4))
        ctk.CTkButton(
            row,
            text="文件",
            width=52,
            height=32,
            font=ctk.CTkFont(family=FONT, size=12),
            fg_color=COLOR_CARD2,
            hover_color=COLOR_BORDER,
            text_color=COLOR_TEXT,
            command=self.choose_files,
        ).pack(side="left", padx=(0, 4))
        ctk.CTkButton(
            row,
            text="清空",
            width=48,
            height=32,
            font=ctk.CTkFont(family=FONT, size=12),
            fg_color=COLOR_CARD2,
            hover_color=COLOR_BORDER,
            text_color=COLOR_WARN,
            command=self.clear_selection,
        ).pack(side="left")

        # 2. 多规则编辑区（可伸展）
        rules = ctk.CTkFrame(parent, fg_color=COLOR_CARD, corner_radius=12)
        rules.grid(row=1, column=0, sticky="nsew", pady=(0, 8))
        rules.grid_rowconfigure(1, weight=1)
        rules.grid_columnconfigure(0, weight=1)

        rh = ctk.CTkFrame(rules, fg_color="transparent")
        rh.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 4))
        ctk.CTkLabel(
            rh,
            text="② 查找与替换（多规则）",
            font=ctk.CTkFont(family=FONT, size=13, weight="bold"),
            text_color=COLOR_TEXT,
        ).pack(side="left")
        ctk.CTkButton(
            rh,
            text="+ 添加规则",
            width=90,
            height=28,
            font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            text_color=COLOR_ON_ACCENT,
            command=self._add_pair_row,
        ).pack(side="right", padx=(4, 0))
        ctk.CTkButton(
            rh,
            text="从文本导入",
            width=90,
            height=28,
            font=ctk.CTkFont(family=FONT, size=12),
            fg_color=COLOR_CARD2,
            hover_color=COLOR_BORDER,
            text_color=COLOR_TEXT,
            command=self._import_pairs_dialog,
        ).pack(side="right")

        # 可滚动规则列表
        self.pairs_scroll = ctk.CTkScrollableFrame(
            rules,
            fg_color=COLOR_INPUT,
            corner_radius=8,
            border_width=1,
            border_color=COLOR_BORDER,
        )
        self.pairs_scroll.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 6))

        tip = ctk.CTkLabel(
            rules,
            text="按顺序执行：A→B，再 C→D…　导入格式：每行「查找 => 替换」或「查找\\t替换」",
            font=ctk.CTkFont(family=FONT, size=10),
            text_color=COLOR_MUTED,
            anchor="w",
        )
        tip.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 10))

        # 3. 选项 + 执行
        bottom = ctk.CTkFrame(parent, fg_color=COLOR_CARD, corner_radius=12)
        bottom.grid(row=2, column=0, sticky="ew")

        ctk.CTkLabel(
            bottom,
            text="③ 选项与执行",
            font=ctk.CTkFont(family=FONT, size=13, weight="bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w", padx=12, pady=(10, 4))

        opts = ctk.CTkFrame(bottom, fg_color="transparent")
        opts.pack(fill="x", padx=8, pady=(0, 6))
        checks = [
            (self.subfolder_var, "子文件夹"),
            (self.excel_var, "Excel"),
            (self.word_var, "Word"),
            (self.case_var, "区分大小写"),
            (self.sheet_name_var, "工作表名"),
            (self.formula_var, "公式内文字"),
        ]
        for i, (var, text) in enumerate(checks):
            ctk.CTkCheckBox(
                opts,
                text=text,
                variable=var,
                font=ctk.CTkFont(family=FONT, size=11),
                text_color=COLOR_TEXT,
                fg_color=COLOR_ACCENT,
                hover_color=COLOR_ACCENT_HOVER,
                border_color=COLOR_BORDER,
                checkbox_width=18,
                checkbox_height=18,
            ).grid(row=i // 3, column=i % 3, sticky="w", padx=8, pady=3)

        act = ctk.CTkFrame(bottom, fg_color="transparent")
        act.pack(fill="x", padx=12, pady=(6, 12))

        self.progress = ctk.CTkProgressBar(
            act, height=6, progress_color=COLOR_ACCENT, fg_color=COLOR_CARD2
        )
        self.progress.pack(fill="x", pady=(0, 8))
        self.progress.set(0)

        btns = ctk.CTkFrame(act, fg_color="transparent")
        btns.pack(fill="x")
        self.stop_btn = ctk.CTkButton(
            btns,
            text="停止",
            width=80,
            height=40,
            font=ctk.CTkFont(family=FONT, size=13, weight="bold"),
            fg_color=COLOR_CARD2,
            hover_color=COLOR_BORDER,
            text_color=COLOR_WARN,
            state="disabled",
            command=self.stop_work,
        )
        self.stop_btn.pack(side="left")
        self.start_btn = ctk.CTkButton(
            btns,
            text="▶  开始执行",
            height=40,
            font=ctk.CTkFont(family=FONT, size=15, weight="bold"),
            fg_color=COLOR_OK,
            hover_color=COLOR_OK_HOVER,
            text_color=COLOR_ON_ACCENT,
            command=self.start_work,
        )
        self.start_btn.pack(side="left", fill="x", expand=True, padx=(10, 0))

    def _build_right_log(self, parent):
        top = ctk.CTkFrame(parent, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 6))
        ctk.CTkLabel(
            top,
            text="运行日志",
            font=ctk.CTkFont(family=FONT, size=14, weight="bold"),
            text_color=COLOR_TEXT,
        ).pack(side="left")
        ctk.CTkButton(
            top,
            text="清空",
            width=60,
            height=26,
            font=ctk.CTkFont(family=FONT, size=11),
            fg_color=COLOR_CARD2,
            hover_color=COLOR_BORDER,
            text_color=COLOR_TEXT,
            command=self.clear_log,
        ).pack(side="right")

        # 原生 Text + 滚动条：日志区跟随系统亮/暗色，字体与底色保持对比
        log_wrap = tk.Frame(
            parent,
            bg=theme_color(COLOR_LOG_BG),
            highlightbackground=theme_color(COLOR_BORDER),
            highlightthickness=1,
        )
        log_wrap.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        log_wrap.grid_columnconfigure(0, weight=1)
        log_wrap.grid_rowconfigure(0, weight=1)

        self.log_scroll = tk.Scrollbar(log_wrap, orient="vertical")
        self.log_scroll.grid(row=0, column=1, sticky="ns")
        self.log_hscroll = tk.Scrollbar(log_wrap, orient="horizontal")
        self.log_hscroll.grid(row=1, column=0, sticky="ew")

        self.log_box = tk.Text(
            log_wrap,
            wrap="none",
            font=("Consolas", 11),
            bg=theme_color(COLOR_LOG_BG),
            fg=theme_color(COLOR_LOG_FG),
            insertbackground=theme_color(COLOR_LOG_FG),
            selectbackground=theme_color(COLOR_LOG_SELECT),
            relief="flat",
            borderwidth=0,
            padx=10,
            pady=8,
            yscrollcommand=self.log_scroll.set,
            xscrollcommand=self.log_hscroll.set,
            state="disabled",
        )
        self.log_box.grid(row=0, column=0, sticky="nsew")
        self.log_scroll.config(command=self.log_box.yview)
        self.log_hscroll.config(command=self.log_box.xview)
        self.log_box.bind("<MouseWheel>", self._on_log_mousewheel)
        log_wrap.bind("<MouseWheel>", self._on_log_mousewheel)

    def _build_footer(self):
        footer = ctk.CTkFrame(self, fg_color=COLOR_CARD, corner_radius=0, height=40)
        footer.pack(fill="x", side="bottom")
        footer.pack_propagate(False)
        ctk.CTkLabel(
            footer,
            textvariable=self.status_var,
            font=ctk.CTkFont(family=FONT, size=11),
            text_color=COLOR_MUTED,
            anchor="w",
        ).pack(side="left", padx=16, fill="x", expand=True)

    def _on_log_mousewheel(self, event):
        try:
            self.log_box.yview_scroll(int(-1 * (event.delta / 120)), "units")
        except Exception:
            pass
        return "break"

    # ----------------------------------------------------------- pairs editor
    def _add_pair_row(self, find: str = "", replace: str = ""):
        row = PairRow(self.pairs_scroll, on_delete=self._remove_pair_row, find=find, replace=replace)
        row.pack(fill="x", padx=6, pady=4)
        self._pair_rows.append(row)
        self._refresh_pair_count()

    def _remove_pair_row(self, row: PairRow):
        if len(self._pair_rows) <= 1:
            # 至少保留一行
            row.find_var.set("")
            row.replace_var.set("")
            return
        if row in self._pair_rows:
            self._pair_rows.remove(row)
        row.destroy()
        self._refresh_pair_count()

    def _refresh_pair_count(self):
        n = sum(1 for r in self._pair_rows if r.find_var.get() != "")
        self.pair_count_var.set(f"{n} 条有效规则 / 共 {len(self._pair_rows)} 行")

    def _collect_pairs(self) -> list[ReplacePair]:
        pairs = []
        for r in self._pair_rows:
            p = r.to_pair()
            if p.find != "":
                pairs.append(p)
        return pairs

    def _import_pairs_dialog(self):
        win = ctk.CTkToplevel(self)
        win.title("从文本导入替换规则")
        win.geometry("520x420")
        win.transient(self)
        win.grab_set()
        ctk.CTkLabel(
            win,
            text="每行一条：查找 => 替换　或　查找[Tab]替换",
            font=ctk.CTkFont(family=FONT, size=12),
            text_color=COLOR_MUTED,
        ).pack(anchor="w", padx=14, pady=(12, 6))
        box = ctk.CTkTextbox(win, font=ctk.CTkFont(family="Consolas", size=12))
        box.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        box.insert(
            "1.0",
            "旧公司名 => 新品牌\n"
            "ABC公司 => XYZ公司\n",
        )

        def do_import():
            text = box.get("1.0", "end")
            parsed = self._parse_pair_text(text)
            if not parsed:
                messagebox.showwarning(APP_NAME, "未解析到有效规则。", parent=win)
                return
            # 清空现有空行，追加
            for r in list(self._pair_rows):
                if r.find_var.get() == "" and r.replace_var.get() == "":
                    self._remove_pair_row(r)
            for find, repl in parsed:
                self._add_pair_row(find, repl)
            self._refresh_pair_count()
            win.destroy()
            self.log(f"已导入 {len(parsed)} 条规则。")

        ctk.CTkButton(
            win,
            text="导入",
            height=36,
            font=ctk.CTkFont(family=FONT, size=13, weight="bold"),
            fg_color=COLOR_OK,
            hover_color=COLOR_OK_HOVER,
            text_color=COLOR_ON_ACCENT,
            command=do_import,
        ).pack(fill="x", padx=14, pady=(0, 14))

    @staticmethod
    def _parse_pair_text(text: str) -> list[tuple[str, str]]:
        result: list[tuple[str, str]] = []
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if "=>" in line:
                a, b = line.split("=>", 1)
            elif "→" in line:
                a, b = line.split("→", 1)
            elif "\t" in line:
                a, b = line.split("\t", 1)
            elif "," in line and line.count(",") == 1:
                a, b = line.split(",", 1)
            else:
                continue
            find = a.strip()
            repl = b.strip()
            if find:
                result.append((find, repl))
        return result

    # ----------------------------------------------------------- drag & drop
    def _setup_drag_drop(self):
        targets = [self, self.drop_zone, self.drop_hint, self.folder_entry]
        for widget in targets:
            try:
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<DropEnter>>", self._on_drop_enter)
                widget.dnd_bind("<<DropPosition>>", self._on_drop_position)
                widget.dnd_bind("<<DropLeave>>", self._on_drop_leave)
                widget.dnd_bind("<<Drop>>", self._on_drop)
                self._drop_targets.append(widget)
            except Exception:
                pass

    def _on_drop_enter(self, event):
        try:
            self.drop_zone.configure(border_color=COLOR_ACCENT, fg_color=COLOR_DROP)
            self.drop_hint.configure(text="松开即可添加…", text_color=COLOR_TEXT)
        except Exception:
            pass
        return event.action

    def _on_drop_position(self, event):
        return event.action

    def _on_drop_leave(self, event):
        self._reset_drop_visual()
        return event.action

    def _reset_drop_visual(self):
        try:
            self.drop_zone.configure(border_color=COLOR_BORDER, fg_color=COLOR_INPUT)
            self.drop_hint.configure(
                text="拖入文件夹 / Excel / Word 到此处", text_color=COLOR_MUTED
            )
        except Exception:
            pass

    def _on_drop(self, event):
        self._reset_drop_visual()
        paths = self._parse_drop_data(event.data)
        if paths:
            self._apply_paths(paths, from_drop=True)
        return event.action

    @staticmethod
    def _parse_drop_data(data) -> list[Path]:
        if data is None:
            return []
        if isinstance(data, (list, tuple)):
            raw_items = [str(x) for x in data]
        else:
            text = str(data).strip()
            if not text:
                return []
            try:
                raw_items = re.findall(r"\{([^{}]+)\}|(\S+)", text)
                raw_items = [a or b for a, b in raw_items]
            except Exception:
                raw_items = text.split()
        paths: list[Path] = []
        for item in raw_items:
            s = str(item).strip().strip('"').strip("'")
            if not s:
                continue
            if s.lower().startswith("file:"):
                s = re.sub(r"^file:/+", "", s, flags=re.I)
                if re.match(r"^/[A-Za-z]:", s):
                    s = s[1:]
            paths.append(Path(s))
        return paths

    def _apply_paths(self, paths: list[Path], from_drop: bool = False):
        valid = []
        for p in paths:
            try:
                if p.exists():
                    valid.append(p.resolve())
            except Exception:
                continue
        if not valid:
            messagebox.showwarning(APP_NAME, "路径无效或不存在。")
            return

        src = "拖入" if from_drop else "选择"
        dirs = [p for p in valid if p.is_dir()]
        files = [p for p in valid if p.is_file()]
        good_files = [
            f
            for f in files
            if not f.name.startswith("~$") and f.suffix.lower() in SUPPORTED_SUFFIXES
        ]
        skipped = len(files) - len(good_files)

        if len(dirs) == 1 and not good_files and len(valid) == 1:
            self.folder_var.set(str(dirs[0]))
            self._extra_files.clear()
            self._update_selection_label()
            self.log(f"{src}文件夹：{dirs[0]}")
            self.set_status(f"已{src}文件夹：{dirs[0].name}")
            return

        combined = list(good_files) + list(dirs)
        if not combined:
            messagebox.showwarning(APP_NAME, "未找到可处理的 Excel/Word 文件。")
            return

        existing = {str(p).lower() for p in self._extra_files}
        added = 0
        for p in combined:
            key = str(p).lower()
            if key in existing:
                continue
            self._extra_files.append(p)
            existing.add(key)
            added += 1

        if not self.folder_var.get().strip() and self._extra_files:
            first = self._extra_files[0]
            self.folder_var.set(str(first if first.is_dir() else first.parent))

        self._update_selection_label()
        self.log(
            f"{src} {added} 项"
            + (f"（跳过 {skipped}）" if skipped else "")
            + f"，当前共 {len(self._extra_files)} 项。"
        )
        self.set_status(f"已{src}，当前 {len(self._extra_files)} 项")

    def _update_selection_label(self):
        if self._extra_files:
            n_file = sum(1 for p in self._extra_files if p.is_file())
            n_dir = sum(1 for p in self._extra_files if p.is_dir())
            parts = []
            if n_file:
                parts.append(f"{n_file}文件")
            if n_dir:
                parts.append(f"{n_dir}文件夹")
            self.selection_var.set(" · ".join(parts) + "（列表）")
        elif self.folder_var.get().strip():
            self.selection_var.set(Path(self.folder_var.get().strip()).name)
        else:
            self.selection_var.set("未选择目标")

    def clear_selection(self):
        self._extra_files.clear()
        self.folder_var.set("")
        self._update_selection_label()
        self.log("已清空选择。")
        self.set_status("已清空选择")

    def choose_folder(self):
        path = filedialog.askdirectory(title="选择要处理的文件夹")
        if path:
            self.folder_var.set(path)
            self._extra_files.clear()
            self._update_selection_label()
            self.log(f"已选择文件夹：{path}")
            self.set_status(f"已选择：{Path(path).name}")

    def choose_files(self):
        paths = filedialog.askopenfilenames(
            title="选择 Excel / Word 文件",
            filetypes=[
                (
                    "Office 文档",
                    "*.xlsx;*.xlsm;*.xltx;*.xltm;*.xls;*.xlsb;*.docx;*.dotx;*.docm;*.doc;*.dot",
                ),
                ("Excel", "*.xlsx;*.xlsm;*.xltx;*.xltm;*.xls;*.xlsb"),
                ("Word", "*.docx;*.dotx;*.docm;*.doc;*.dot"),
                ("全部", "*.*"),
            ],
        )
        if paths:
            self._apply_paths([Path(p) for p in paths], from_drop=False)

    # ------------------------------------------------------------------ log
    def clear_log(self):
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    def log(self, msg: str):
        def _append():
            self.log_box.configure(state="normal")
            self.log_box.insert("end", msg + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")

        self.after(0, _append)

    def set_status(self, text: str):
        self.after(0, lambda: self.status_var.set(text))

    def set_progress(self, ratio: float):
        self.after(0, lambda: self.progress.set(max(0.0, min(1.0, ratio))))

    def _set_busy_ui(self, busy: bool):
        self.start_btn.configure(state="disabled" if busy else "normal")
        self.stop_btn.configure(state="normal" if busy else "disabled")

    # ------------------------------------------------------------------ work
    def _collect_options(self) -> ReplaceOptions | None:
        pairs = self._collect_pairs()
        self._refresh_pair_count()
        if not pairs:
            messagebox.showwarning(APP_NAME, "请至少填写一组「查找内容」。")
            return None
        if not self.excel_var.get() and not self.word_var.get():
            messagebox.showwarning(APP_NAME, "请至少勾选 Excel 或 Word。")
            return None
        return ReplaceOptions(
            pairs=pairs,
            case_sensitive=self.case_var.get(),
            include_subfolders=self.subfolder_var.get(),
            process_excel=self.excel_var.get(),
            process_word=self.word_var.get(),
            backup=False,
            replace_sheet_names=self.sheet_name_var.get(),
            replace_in_formulas=self.formula_var.get(),
        )

    def start_work(self):
        if self._busy:
            return
        opts = self._collect_options()
        if opts is None:
            return

        folder = self.folder_var.get().strip()
        extra = list(self._extra_files)
        if extra:
            targets_mode = "files"
        elif folder:
            if not Path(folder).is_dir():
                messagebox.showerror(APP_NAME, "文件夹不存在。")
                return
            targets_mode = "folder"
        else:
            messagebox.showwarning(APP_NAME, "请先选择或拖入目标文件夹/文件。")
            return

        rules = "\n".join(opts.summary_lines())
        if not messagebox.askyesno(
            APP_NAME,
            f"将按以下 {len(opts.active_pairs())} 条规则依次替换：\n\n"
            f"{rules}\n\n"
            "直接修改原文件，不生成多余文件。目标文件请先关闭。\n是否开始执行？",
        ):
            return

        self._busy = True
        self._stop_flag = False
        self._set_busy_ui(True)
        self.progress.set(0)
        self.set_status("正在执行…")
        self.log("=" * 48)
        self.log("开始执行批量替换…")
        for line in opts.summary_lines():
            self.log(f"  规则 {line}")

        def worker():
            try:
                def on_log(m: str):
                    self.log(m)

                def on_progress(i: int, n: int, p: str):
                    self.set_progress((i / n) if n else 0)
                    self.set_status(f"执行中 {i}/{n}：{Path(p).name}")

                def should_stop():
                    return self._stop_flag

                if targets_mode == "files":
                    result = process_paths(
                        extra, opts, log=on_log, progress=on_progress, should_stop=should_stop
                    )
                else:
                    result = process_folder(
                        Path(folder),
                        opts,
                        log=on_log,
                        progress=on_progress,
                        should_stop=should_stop,
                    )

                def done():
                    self._busy = False
                    self._set_busy_ui(False)
                    self.set_progress(1.0 if result.processed or result.failed else 0)
                    self.set_status(
                        f"完成 — 成功 {result.processed}，失败 {result.failed}，"
                        f"跳过 {result.skipped}，替换 {result.total_replacements} 处"
                    )
                    messagebox.showinfo(
                        APP_NAME,
                        f"执行完成！\n\n成功：{result.processed}\n失败：{result.failed}\n"
                        f"跳过：{result.skipped}\n合计替换：{result.total_replacements} 处",
                    )

                self.after(0, done)
            except Exception:
                self.log(traceback.format_exc())

                def fail():
                    self._busy = False
                    self._set_busy_ui(False)
                    self.set_status("发生错误")
                    messagebox.showerror(APP_NAME, "执行出错，请查看右侧日志。")

                self.after(0, fail)

        self._worker = threading.Thread(target=worker, daemon=True)
        self._worker.start()

    def stop_work(self):
        if self._busy:
            self._stop_flag = True
            self.set_status("正在停止…")
            self.log("正在请求停止…")

    def _on_close(self):
        if self._busy:
            if not messagebox.askyesno(APP_NAME, "正在执行中，确定退出？"):
                return
            self._stop_flag = True
        self.destroy()


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
