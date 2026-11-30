# -*- coding: utf-8 -*-
"""
凑数大师 — 主界面
给定目标值与「序号-数值」数据域，多策略搜索可凑成目标的序号组合。
"""

from __future__ import annotations

import multiprocessing as mp
import queue
import re
import sys
import threading
import time
import traceback
from dataclasses import asdict
from pathlib import Path
from tkinter import filedialog, messagebox
from tkinter import ttk

import customtkinter as ctk
from PIL import Image

from solver import (
    APP_NAME,
    APP_VERSION,
    MAX_DISPLAY_HINT,
    MAX_SAFE_ITEMS,
    MAX_SAFE_SOLUTIONS,
    Item,
    SolveConfig,
    SolveProgress,
    SolveResult,
    Solution,
    export_solutions_csv,
    load_data_file,
    parse_combo_document,
    parse_data_text,
    parse_number,
)
from worker_job import run_solve_job


# ---------------------------------------------------------------------------
# 路径 / 主题
# ---------------------------------------------------------------------------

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
# 次级按钮/块：亮色略加深，避免浅字浅底
COLOR_CARD2 = ("#E2E8F0", "#1F2937")
COLOR_ACCENT = ("#7C3AED", "#8B5CF6")
COLOR_ACCENT2 = ("#6D28D9", "#A78BFA")
COLOR_OK = ("#16A34A", "#22C55E")
COLOR_WARN = ("#D97706", "#F59E0B")
COLOR_DANGER = ("#DC2626", "#EF4444")
COLOR_TEXT = ("#0F172A", "#F8FAFC")
COLOR_MUTED = ("#475569", "#94A3B8")
COLOR_BORDER = ("#CBD5E1", "#334155")
COLOR_ROW_ALT = ("#F8FAFC", "#0F172A")
COLOR_INPUT = ("#FFFFFF", "#0F172A")
COLOR_ON_ACCENT = ("#FFFFFF", "#FFFFFF")
COLOR_HOVER_SEC = ("#CBD5E1", "#374151")

FONT = "Microsoft YaHei UI"


def theme_color(value):
    """把 (light, dark) 解析为当前系统外观下的单色（供 ttk/原生 tk 使用）。"""
    if isinstance(value, (tuple, list)) and len(value) >= 2:
        return value[0] if str(ctk.get_appearance_mode()).lower() == "light" else value[1]
    return value


def apply_readable_ctk_theme() -> None:
    """覆盖 CTk 默认浅灰按钮字（#DCE4EE），避免亮色模式下筛选/清除/导出等字不可见。"""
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
        "CTkSegmentedButton",
    ):
        if key in t and isinstance(t[key], dict):
            t[key]["text_color"] = list(readable)
            if "text_color_disabled" in t[key]:
                t[key]["text_color_disabled"] = list(disabled)
            if "placeholder_text_color" in t[key]:
                t[key]["placeholder_text_color"] = list(muted)
    if "CTkButton" in t:
        t["CTkButton"]["text_color_disabled"] = list(disabled)
    if "CTkSegmentedButton" in t:
        t["CTkSegmentedButton"]["selected_text_color"] = ["#FFFFFF", "#FFFFFF"]


class App(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title(f"{APP_NAME} v{APP_VERSION}")
        self.geometry("1280x820")
        self.minsize(1100, 720)
        self.configure(fg_color=COLOR_BG)

        try:
            if LOGO_ICO.exists():
                self.iconbitmap(str(LOGO_ICO))
        except Exception:
            pass

        ctk.set_appearance_mode("System")
        ctk.set_default_color_theme("blue")
        apply_readable_ctk_theme()

        self.items: list[Item] = []
        self.result: SolveResult | None = None
        # 大文件完整数据备份（编辑框可能只显示前 5000 行）
        self._full_items_backup: list[Item] | None = None
        self._editor_fingerprint: str = ""
        self._worker: threading.Thread | None = None
        self._proc: mp.Process | None = None
        self._progress_q: mp.Queue | None = None
        self._result_q: mp.Queue | None = None
        self._cancel_event: mp.Event | None = None
        self._busy = False
        self._solve_t0: float = 0.0
        self._time_limit: float = 30.0
        self._timer_job = None
        self._filter_job = None
        # 进度状态：子进程 → 队列 → UI 定时器（完全不共享 GIL）
        self._prog_lock = threading.Lock()
        self._prog_stage = "等待开始"
        self._prog_message = ""
        self._prog_found = 0
        self._prog_checked = 0
        self._prog_algo_pct = 0.0
        self._all_solutions: list = []
        self._shown_solutions: list = []

        self._build_ui()
        self._set_status("就绪 — 请导入数据并设置目标值（求解在独立进程，界面不卡）")

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._build_header()
        self._build_body()
        self._build_footer()

    def _build_header(self):
        header = ctk.CTkFrame(self, fg_color=COLOR_CARD, corner_radius=0, height=72)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(1, weight=1)
        header.grid_propagate(False)

        # logo
        logo_lbl = ctk.CTkLabel(header, text="", width=48, height=48)
        logo_lbl.grid(row=0, column=0, padx=(18, 12), pady=12)
        if LOGO_PNG.exists():
            try:
                img = Image.open(LOGO_PNG)
                self._logo_img = ctk.CTkImage(
                    light_image=img, dark_image=img, size=(48, 48)
                )
                logo_lbl.configure(image=self._logo_img)
            except Exception:
                logo_lbl.configure(text="∑", font=(FONT, 28, "bold"), text_color=COLOR_ACCENT)
        else:
            logo_lbl.configure(text="∑", font=(FONT, 28, "bold"), text_color=COLOR_ACCENT)

        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.grid(row=0, column=1, sticky="w")
        ctk.CTkLabel(
            title_box,
            text=APP_NAME,
            font=(FONT, 22, "bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w")
        ctk.CTkLabel(
            title_box,
            text="超强子集和凑数 · 万级数据多策略求解 · 可调精度与误差",
            font=(FONT, 12),
            text_color=COLOR_MUTED,
        ).pack(anchor="w")

        btn_box = ctk.CTkFrame(header, fg_color="transparent")
        btn_box.grid(row=0, column=2, padx=16)
        ctk.CTkButton(
            btn_box,
            text="使用说明",
            width=90,
            height=34,
            fg_color=COLOR_CARD2,
            hover_color=COLOR_HOVER_SEC,
            text_color=COLOR_TEXT,
            font=(FONT, 12),
            command=self._show_help,
        ).pack(side="left", padx=4)

    def _build_body(self):
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew", padx=14, pady=(10, 4))
        body.grid_columnconfigure(0, weight=2)
        body.grid_columnconfigure(1, weight=3)
        body.grid_rowconfigure(0, weight=1)

        self._build_left(body)
        self._build_right(body)

    def _build_left(self, parent):
        left = ctk.CTkFrame(parent, fg_color=COLOR_CARD, corner_radius=12)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(3, weight=1)

        # 目标与参数
        param = ctk.CTkFrame(left, fg_color=COLOR_CARD2, corner_radius=10)
        param.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 8))
        param.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            param, text="求解参数", font=(FONT, 14, "bold"), text_color=COLOR_ACCENT2
        ).grid(row=0, column=0, columnspan=4, sticky="w", padx=12, pady=(10, 6))

        def add_row(r, label, widget):
            ctk.CTkLabel(
                param, text=label, font=(FONT, 12), text_color=COLOR_MUTED, width=72, anchor="e"
            ).grid(row=r, column=0, padx=(12, 6), pady=4, sticky="e")
            widget.grid(row=r, column=1, columnspan=3, sticky="ew", padx=(0, 12), pady=4)

        self.var_target = ctk.StringVar(value="100.00")
        self.ent_target = ctk.CTkEntry(
            param,
            textvariable=self.var_target,
            font=(FONT, 16, "bold"),
            height=36,
            fg_color=COLOR_INPUT,
            border_color=COLOR_ACCENT,
            text_color=COLOR_TEXT,
        )
        add_row(1, "目标值", self.ent_target)

        row2 = ctk.CTkFrame(param, fg_color="transparent")
        row2.grid(row=2, column=0, columnspan=4, sticky="ew", padx=12, pady=4)
        row2.grid_columnconfigure((1, 3, 5), weight=1)

        ctk.CTkLabel(row2, text="精度", font=(FONT, 12), text_color=COLOR_MUTED).grid(
            row=0, column=0, padx=(0, 4)
        )
        self.var_precision = ctk.StringVar(value="2")
        ctk.CTkOptionMenu(
            row2,
            variable=self.var_precision,
            values=["0", "1", "2", "3", "4"],
            width=70,
            fg_color=COLOR_INPUT,
            button_color=COLOR_ACCENT,
            font=(FONT, 12),
        ).grid(row=0, column=1, sticky="w", padx=(0, 12))

        ctk.CTkLabel(row2, text="误差±", font=(FONT, 12), text_color=COLOR_MUTED).grid(
            row=0, column=2, padx=(0, 4)
        )
        self.var_tolerance = ctk.StringVar(value="0.00")
        ctk.CTkEntry(
            row2,
            textvariable=self.var_tolerance,
            width=90,
            fg_color=COLOR_INPUT,
            font=(FONT, 12),
        ).grid(row=0, column=3, sticky="w", padx=(0, 12))

        ctk.CTkLabel(row2, text="最大项数", font=(FONT, 12), text_color=COLOR_MUTED).grid(
            row=0, column=4, padx=(0, 4)
        )
        self.var_max_k = ctk.StringVar(value="12")
        ctk.CTkEntry(
            row2,
            textvariable=self.var_max_k,
            width=60,
            fg_color=COLOR_INPUT,
            font=(FONT, 12),
        ).grid(row=0, column=5, sticky="w")

        row3 = ctk.CTkFrame(param, fg_color="transparent")
        row3.grid(row=3, column=0, columnspan=4, sticky="ew", padx=12, pady=(0, 4))

        ctk.CTkLabel(row3, text="最少项数", font=(FONT, 12), text_color=COLOR_MUTED).pack(
            side="left", padx=(0, 4)
        )
        self.var_min_k = ctk.StringVar(value="1")
        ctk.CTkEntry(
            row3, textvariable=self.var_min_k, width=50, fg_color=COLOR_INPUT, font=(FONT, 12)
        ).pack(side="left", padx=(0, 12))

        ctk.CTkLabel(row3, text="最多解数", font=(FONT, 12), text_color=COLOR_MUTED).pack(
            side="left", padx=(0, 4)
        )
        self.var_max_sol = ctk.StringVar(value="200")
        ctk.CTkEntry(
            row3, textvariable=self.var_max_sol, width=60, fg_color=COLOR_INPUT, font=(FONT, 12)
        ).pack(side="left", padx=(0, 12))

        self.var_neg = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            row3,
            text="允许负数",
            variable=self.var_neg,
            font=(FONT, 12),
            text_color=COLOR_MUTED,
            fg_color=COLOR_ACCENT,
        ).pack(side="left")

        # —— 运行时限（独立一行，更醒目）——
        time_row = ctk.CTkFrame(param, fg_color=COLOR_INPUT, corner_radius=8)
        time_row.grid(row=4, column=0, columnspan=4, sticky="ew", padx=12, pady=(4, 8))
        time_row.grid_columnconfigure(2, weight=1)

        ctk.CTkLabel(
            time_row,
            text="⏱ 运行时限",
            font=(FONT, 13, "bold"),
            text_color=COLOR_ACCENT2,
        ).grid(row=0, column=0, padx=(10, 6), pady=8, sticky="w")

        self.var_time = ctk.StringVar(value="30")
        self.ent_time = ctk.CTkEntry(
            time_row,
            textvariable=self.var_time,
            width=80,
            height=32,
            fg_color=COLOR_CARD2,
            border_color=COLOR_ACCENT,
            font=(FONT, 14, "bold"),
            justify="center",
        )
        self.ent_time.grid(row=0, column=1, padx=(0, 4), pady=8)
        ctk.CTkLabel(
            time_row, text="秒", font=(FONT, 12), text_color=COLOR_MUTED
        ).grid(row=0, column=2, sticky="w", padx=(0, 8))

        preset_box = ctk.CTkFrame(time_row, fg_color="transparent")
        preset_box.grid(row=0, column=3, padx=(0, 10), pady=6)
        for sec in (10, 30, 60, 120, 300):
            ctk.CTkButton(
                preset_box,
                text=f"{sec}s",
                width=44,
                height=26,
                fg_color=COLOR_CARD2,
                hover_color=COLOR_ACCENT,
                text_color=COLOR_TEXT,
                font=(FONT, 11),
                command=lambda s=sec: self.var_time.set(str(s)),
            ).pack(side="left", padx=2)

        ctk.CTkLabel(
            time_row,
            text="超时自动停止并返回已找到的解",
            font=(FONT, 11),
            text_color=COLOR_MUTED,
        ).grid(row=1, column=0, columnspan=4, sticky="w", padx=10, pady=(0, 8))

        # 策略开关
        strat = ctk.CTkFrame(param, fg_color="transparent")
        strat.grid(row=5, column=0, columnspan=4, sticky="ew", padx=12, pady=(2, 10))
        ctk.CTkLabel(strat, text="策略", font=(FONT, 12), text_color=COLOR_MUTED).pack(
            side="left", padx=(0, 8)
        )
        self.var_ksum = ctk.BooleanVar(value=True)
        self.var_mitm = ctk.BooleanVar(value=True)
        self.var_dp = ctk.BooleanVar(value=True)
        self.var_dfs = ctk.BooleanVar(value=True)
        for text, var in (
            ("k-sum", self.var_ksum),
            ("折半", self.var_mitm),
            ("DP", self.var_dp),
            ("DFS", self.var_dfs),
        ):
            ctk.CTkCheckBox(
                strat,
                text=text,
                variable=var,
                font=(FONT, 11),
                text_color=COLOR_MUTED,
                fg_color=COLOR_ACCENT,
                width=70,
            ).pack(side="left", padx=2)

        # 数据导入工具条
        tools = ctk.CTkFrame(left, fg_color="transparent")
        tools.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 6))

        ctk.CTkButton(
            tools,
            text="打开文件",
            width=88,
            height=32,
            fg_color=COLOR_ACCENT,
            hover_color=("#6D28D9", "#7C3AED"),
            text_color=COLOR_ON_ACCENT,
            font=(FONT, 12),
            command=self._open_file,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            tools,
            text="解析粘贴",
            width=88,
            height=32,
            fg_color=COLOR_CARD2,
            hover_color=COLOR_HOVER_SEC,
            text_color=COLOR_TEXT,
            font=(FONT, 12),
            command=self._parse_paste,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            tools,
            text="示例数据",
            width=88,
            height=32,
            fg_color=COLOR_CARD2,
            hover_color=COLOR_HOVER_SEC,
            text_color=COLOR_TEXT,
            font=(FONT, 12),
            command=self._load_sample,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            tools,
            text="清空",
            width=64,
            height=32,
            fg_color=COLOR_CARD2,
            hover_color=COLOR_DANGER,
            text_color=COLOR_TEXT,
            font=(FONT, 12),
            command=self._clear_data,
        ).pack(side="left")

        self.lbl_data_info = ctk.CTkLabel(
            left,
            text="数据域：0 条",
            font=(FONT, 12),
            text_color=COLOR_MUTED,
            anchor="w",
        )
        self.lbl_data_info.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 4))

        # 数据预览 + 粘贴区
        data_card = ctk.CTkFrame(left, fg_color=COLOR_CARD2, corner_radius=10)
        data_card.grid(row=3, column=0, sticky="nsew", padx=12, pady=(0, 12))
        data_card.grid_columnconfigure(0, weight=1)
        data_card.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            data_card,
            text="数据域（序号 + 数值，可粘贴 / 每行一条）",
            font=(FONT, 12, "bold"),
            text_color=COLOR_TEXT,
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 4))

        self.txt_data = ctk.CTkTextbox(
            data_card,
            font=(FONT, 12),
            fg_color=COLOR_INPUT,
            text_color=COLOR_TEXT,
            border_width=1,
            border_color=COLOR_BORDER,
            wrap="none",
        )
        self.txt_data.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
        # 关闭撤销栈，避免大数据粘贴卡死 / 内存暴涨
        try:
            self.txt_data._textbox.configure(undo=False, maxundo=0)
        except Exception:
            pass
        self.txt_data.insert(
            "1.0",
            "# 格式示例（可删）\n"
            "序号\t金额\n"
            "A001\t12.50\n"
            "A002\t37.50\n"
            "A003\t50.00\n"
            "A004\t8.20\n"
            "A005\t41.80\n",
        )

        # 底部操作
        action = ctk.CTkFrame(left, fg_color="transparent")
        action.grid(row=4, column=0, sticky="ew", padx=12, pady=(0, 12))
        action.grid_columnconfigure(0, weight=1)

        self.btn_solve = ctk.CTkButton(
            action,
            text="开始凑数",
            height=44,
            font=(FONT, 16, "bold"),
            fg_color=COLOR_ACCENT,
            hover_color=("#6D28D9", "#7C3AED"),
            text_color=COLOR_ON_ACCENT,
            command=self._start_solve,
        )
        self.btn_solve.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        self.btn_cancel = ctk.CTkButton(
            action,
            text="停止",
            width=80,
            height=44,
            font=(FONT, 14),
            fg_color=COLOR_CARD2,
            hover_color=COLOR_DANGER,
            text_color=COLOR_TEXT,
            state="disabled",
            command=self._cancel_solve,
        )
        self.btn_cancel.grid(row=0, column=1)

    def _build_right(self, parent):
        right = ctk.CTkFrame(parent, fg_color=COLOR_CARD, corner_radius=12)
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(3, weight=1)

        head = ctk.CTkFrame(right, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 4))
        head.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            head,
            text="匹配结果",
            font=(FONT, 14, "bold"),
            text_color=COLOR_ACCENT2,
        ).grid(row=0, column=0, sticky="w")

        self.lbl_result_info = ctk.CTkLabel(
            head, text="尚未求解", font=(FONT, 12), text_color=COLOR_MUTED
        )
        self.lbl_result_info.grid(row=0, column=1, sticky="e", padx=(0, 8))

        self.btn_export = ctk.CTkButton(
            head,
            text="导出 CSV",
            width=90,
            height=30,
            fg_color=COLOR_CARD2,
            hover_color=COLOR_HOVER_SEC,
            text_color=COLOR_TEXT,
            font=(FONT, 12),
            command=self._export_csv,
        )
        self.btn_export.grid(row=0, column=2)

        filter_row = ctk.CTkFrame(right, fg_color="transparent")
        filter_row.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 4))
        ctk.CTkLabel(
            filter_row, text="含序号", font=(FONT, 12), text_color=COLOR_MUTED
        ).pack(side="left")
        self.var_filter_seq = ctk.StringVar(value="")
        ent_f = ctk.CTkEntry(
            filter_row,
            textvariable=self.var_filter_seq,
            width=160,
            height=28,
            fg_color=COLOR_INPUT,
            placeholder_text="如 19 或 19,36",
            font=(FONT, 12),
        )
        ent_f.pack(side="left", padx=6)
        ent_f.bind("<KeyRelease>", lambda _e: self._schedule_filter())
        ctk.CTkButton(
            filter_row,
            text="筛选",
            width=60,
            height=28,
            fg_color=COLOR_CARD2,
            hover_color=COLOR_HOVER_SEC,
            text_color=COLOR_TEXT,
            font=(FONT, 12),
            command=self._apply_filter,
        ).pack(side="left", padx=2)
        ctk.CTkButton(
            filter_row,
            text="清除",
            width=60,
            height=28,
            fg_color=COLOR_CARD2,
            hover_color=COLOR_HOVER_SEC,
            text_color=COLOR_TEXT,
            font=(FONT, 12),
            command=self._clear_filter,
        ).pack(side="left", padx=2)

        # 进度面板：固定高度，避免求解时标签变长导致整页“错位”
        prog = ctk.CTkFrame(right, fg_color=COLOR_CARD2, corner_radius=8, height=118)
        prog.grid(row=2, column=0, sticky="ew", padx=12, pady=6)
        prog.grid_columnconfigure(0, weight=1)
        prog.grid_propagate(False)

        head_p = ctk.CTkFrame(prog, fg_color="transparent", height=28)
        head_p.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 0))
        head_p.grid_columnconfigure(0, weight=1)
        head_p.grid_propagate(False)

        self.lbl_stage = ctk.CTkLabel(
            head_p,
            text="等待开始",
            font=(FONT, 12),
            text_color=COLOR_MUTED,
            anchor="w",
            width=520,
            height=22,
        )
        self.lbl_stage.grid(row=0, column=0, sticky="w")

        self.lbl_time_info = ctk.CTkLabel(
            head_p,
            text="时限 —",
            font=(FONT, 12),
            text_color=COLOR_MUTED,
            anchor="e",
            width=200,
            height=22,
        )
        self.lbl_time_info.grid(row=0, column=1, sticky="e", padx=(8, 0))

        ctk.CTkLabel(
            prog, text="算法进度", font=(FONT, 11), text_color=COLOR_MUTED, anchor="w"
        ).grid(row=1, column=0, sticky="w", padx=10, pady=(2, 0))

        bar_row1 = ctk.CTkFrame(prog, fg_color="transparent", height=18)
        bar_row1.grid(row=2, column=0, sticky="ew", padx=10, pady=(0, 0))
        bar_row1.grid_columnconfigure(0, weight=1)
        bar_row1.grid_propagate(False)
        self.progress = ctk.CTkProgressBar(
            bar_row1,
            height=12,
            progress_color=COLOR_ACCENT,
            fg_color=COLOR_INPUT,
            mode="determinate",
        )
        self.progress.grid(row=0, column=0, sticky="ew")
        self.progress.set(0)
        self.lbl_algo_pct = ctk.CTkLabel(
            bar_row1, text="0%", font=(FONT, 11), text_color=COLOR_MUTED, width=44
        )
        self.lbl_algo_pct.grid(row=0, column=1, padx=(8, 0))

        ctk.CTkLabel(
            prog,
            text="时限进度（已用 / 时限）",
            font=(FONT, 11),
            text_color=COLOR_MUTED,
            anchor="w",
        ).grid(row=3, column=0, sticky="w", padx=10, pady=(2, 0))

        bar_row2 = ctk.CTkFrame(prog, fg_color="transparent", height=18)
        bar_row2.grid(row=4, column=0, sticky="ew", padx=10, pady=(0, 6))
        bar_row2.grid_columnconfigure(0, weight=1)
        bar_row2.grid_propagate(False)
        self.progress_time = ctk.CTkProgressBar(
            bar_row2,
            height=12,
            progress_color=COLOR_WARN,
            fg_color=COLOR_INPUT,
            mode="determinate",
        )
        self.progress_time.grid(row=0, column=0, sticky="ew")
        self.progress_time.set(0)
        self.lbl_time_pct = ctk.CTkLabel(
            bar_row2, text="0%", font=(FONT, 11), text_color=COLOR_MUTED, width=44
        )
        self.lbl_time_pct.grid(row=0, column=1, padx=(8, 0))

        # 结果表
        right.grid_rowconfigure(3, weight=1)
        table_wrap = ctk.CTkFrame(right, fg_color=COLOR_CARD2, corner_radius=10)
        table_wrap.grid(row=3, column=0, sticky="nsew", padx=12, pady=(0, 8))
        table_wrap.grid_columnconfigure(0, weight=1)
        table_wrap.grid_rowconfigure(0, weight=1)

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Result.Treeview",
            background=theme_color(COLOR_INPUT),
            foreground=theme_color(COLOR_TEXT),
            fieldbackground=theme_color(COLOR_INPUT),
            borderwidth=0,
            font=(FONT, 11),
            rowheight=28,
        )
        style.configure(
            "Result.Treeview.Heading",
            background=theme_color(COLOR_CARD2),
            foreground=theme_color(COLOR_ACCENT2),
            font=(FONT, 11, "bold"),
            relief="flat",
        )
        style.map(
            "Result.Treeview",
            background=[("selected", theme_color(COLOR_ACCENT))],
            foreground=[("selected", theme_color(COLOR_TEXT))],
        )

        cols = ("idx", "seqs", "values", "count", "total", "diff", "strategy")
        self.tree = ttk.Treeview(
            table_wrap,
            columns=cols,
            show="headings",
            style="Result.Treeview",
            selectmode="browse",
        )
        headings = {
            "idx": ("#", 44),
            "seqs": ("序号组合", 220),
            "values": ("数值组合", 220),
            "count": ("项数", 50),
            "total": ("合计", 90),
            "diff": ("差额", 80),
            "strategy": ("策略", 90),
        }
        for c, (text, w) in headings.items():
            self.tree.heading(c, text=text)
            anchor = "center" if c in {"idx", "count", "total", "diff", "strategy"} else "w"
            self.tree.column(c, width=w, anchor=anchor, stretch=(c in {"seqs", "values"}))

        sy = ttk.Scrollbar(table_wrap, orient="vertical", command=self.tree.yview)
        sx = ttk.Scrollbar(table_wrap, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")

        self.tree.bind("<<TreeviewSelect>>", self._on_select_result)

        # 详情
        detail = ctk.CTkFrame(right, fg_color=COLOR_CARD2, corner_radius=10)
        detail.grid(row=4, column=0, sticky="ew", padx=12, pady=(0, 12))
        ctk.CTkLabel(
            detail,
            text="选中解详情",
            font=(FONT, 12, "bold"),
            text_color=COLOR_TEXT,
            anchor="w",
        ).pack(fill="x", padx=10, pady=(8, 2))
        self.txt_detail = ctk.CTkTextbox(
            detail,
            height=100,
            font=(FONT, 12),
            fg_color=COLOR_INPUT,
            text_color=COLOR_TEXT,
        )
        self.txt_detail.pack(fill="x", padx=10, pady=(0, 10))
        self.txt_detail.insert("1.0", "点击上方结果行查看明细…")
        self.txt_detail.configure(state="disabled")

    def _build_footer(self):
        foot = ctk.CTkFrame(self, fg_color=COLOR_CARD, corner_radius=0, height=32)
        foot.grid(row=2, column=0, sticky="ew")
        foot.grid_propagate(False)
        self.lbl_status = ctk.CTkLabel(
            foot,
            text="",
            font=(FONT, 11),
            text_color=COLOR_MUTED,
            anchor="w",
        )
        self.lbl_status.pack(side="left", padx=14, pady=4)
        ctk.CTkLabel(
            foot,
            text=f"v{APP_VERSION}  ·  中翰天道 PracticeWorkbench",
            font=(FONT, 11),
            text_color=COLOR_BORDER,
        ).pack(side="right", padx=14)

    # ------------------------------------------------------------------ 数据
    def _set_status(self, text: str):
        self.lbl_status.configure(text=text)

    def _on_close(self):
        """关闭窗口时清理子进程，避免残留占 CPU。"""
        try:
            if self._cancel_event is not None:
                self._cancel_event.set()
            self._cleanup_process(force=True)
        except Exception:
            pass
        self.destroy()

    def _load_sample(self):
        # 内置可精确凑出 2000.00 的组合（便于演示）
        # 注意：会清空「完整数据备份」，之后以编辑框内容为准
        self._full_items_backup = None
        sample = (
            "序号\t金额\n"
            "INV-001\t1250.00\n"
            "INV-002\t880.50\n"
            "INV-003\t320.00\n"
            "INV-004\t1500.00\n"
            "INV-005\t79.50\n"
            "INV-006\t640.00\n"
            "INV-007\t210.00\n"
            "INV-008\t990.00\n"
            "INV-009\t110.50\n"
            "INV-010\t450.00\n"
            "INV-011\t2300.00\n"
            "INV-012\t75.00\n"
            "INV-013\t1880.00\n"
            "INV-014\t55.50\n"
            "INV-015\t670.00\n"
            "INV-016\t500.00\n"
            "INV-017\t120.00\n"
            "INV-018\t30.00\n"
        )
        self.txt_data.delete("1.0", "end")
        self.txt_data.insert("1.0", sample)
        self.var_target.set("2000.00")
        self.var_tolerance.set("0.00")
        self._parse_paste(rewrite_editor=False)
        self._set_status(
            "已载入示例：目标 2000.00。可改目标/数据后直接点「开始凑数」（始终以当前界面为准）"
        )

    def _clear_data(self):
        self.txt_data.delete("1.0", "end")
        self.items = []
        self._full_items_backup = None
        self._editor_fingerprint = ""
        self.lbl_data_info.configure(text="数据域：0 条")
        self._set_status("已清空数据")

    def _editor_text(self) -> str:
        return self.txt_data.get("1.0", "end")

    @staticmethod
    def _is_truncated_preview(text: str) -> bool:
        return "另有" in text and "未显示" in text

    def _update_data_info(self, items: list[Item], target_hint: float | None = None):
        if not items:
            self.lbl_data_info.configure(text="数据域：0 条（未解析到有效行）")
            return
        total = sum(it.value for it in items)
        tgt = f"  ·  目标 {target_hint}" if target_hint is not None else ""
        self.lbl_data_info.configure(
            text=(
                f"数据域：{len(items)} 条{tgt}  ·  合计 {total:,.2f}  ·  "
                f"最小 {min(it.value for it in items):.2f}  ·  "
                f"最大 {max(it.value for it in items):.2f}"
            )
        )

    def _apply_document(
        self,
        doc,
        source: str = "",
        *,
        rewrite_editor: bool = True,
        apply_target: bool = True,
        keep_full_backup: bool = False,
    ):
        """应用 ParsedDocument：数据域；可选回填目标值/重写编辑框。"""
        items = list(doc.items)
        self.items = items
        if not keep_full_backup:
            self._full_items_backup = None

        if not items:
            self.lbl_data_info.configure(text="数据域：0 条（未解析到有效行）")
            self._set_status("解析失败：请检查「目标值 + 序号/金额」格式")
            return False

        if apply_target and doc.target is not None:
            self.var_target.set(
                doc.target_text.strip() if doc.target_text else f"{doc.target:.2f}"
            )

        if rewrite_editor:
            lines: list[str] = []
            if doc.target is not None:
                lines.append(f"目标值：{doc.target_text or doc.target}")
                lines.append("数据域如下：")
            lines.append("序号\t金额")
            prec = int(self.var_precision.get() or 2)
            # 编辑框最多展示 3000 行，防止 Text 控件卡死
            preview_n = min(len(items), 3000)
            for it in items[:preview_n]:
                lines.append(f"{it.seq}\t{it.value:.{prec}f}")
            if len(items) > preview_n:
                lines.append(f"# … 另有 {len(items) - preview_n} 条未显示（已载入内存）")
                self._full_items_backup = items
            elif keep_full_backup and len(items) > 3000:
                self._full_items_backup = items
            self.txt_data.delete("1.0", "end")
            self.txt_data.insert("1.0", "\n".join(lines))
            self._editor_fingerprint = self._editor_text().strip()
        else:
            self._editor_fingerprint = self._editor_text().strip()

        self._update_data_info(items, doc.target)
        extra = f" · {source}" if source else ""
        self._set_status(f"已解析 {len(items)} 条数据{extra}")
        return True

    def _sync_items_for_solve(self) -> bool:
        """
        每次求解前同步数据域：始终以当前编辑框重新解析。
        目标值始终以顶部「目标值」输入框为准（不因示例/旧文本覆盖手填目标）。
        仅当编辑框仍是「大文件截断预览」且未改动时，才使用完整备份。
        """
        text = self._editor_text()
        text_stripped = text.strip()
        doc = parse_combo_document(text)
        # 保留用户当前在目标框填的值
        ui_target = parse_number(self.var_target.get())

        # 大文件预览未改动 → 用完整备份
        if (
            self._full_items_backup
            and self._is_truncated_preview(text_stripped)
            and text_stripped == self._editor_fingerprint
        ):
            self.items = list(self._full_items_backup)
            self._update_data_info(self.items, ui_target)
            self._set_status(f"使用已载入完整数据 {len(self.items)} 条（预览未修改）")
            return True

        # 编辑框已改 / 普通数据 → 完全以当前文本解析数据域
        self._full_items_backup = None
        self.items = list(doc.items)
        if not self.items:
            self.lbl_data_info.configure(text="数据域：0 条（未解析到有效行）")
            self._set_status("解析失败：编辑框中没有有效「序号 + 数值」")
            return False

        self._editor_fingerprint = text_stripped
        self._update_data_info(self.items, ui_target)
        self._set_status(
            f"已按当前编辑框解析 {len(self.items)} 条，目标={ui_target}，准备求解"
        )
        return True

    def _open_file(self):
        path = filedialog.askopenfilename(
            title="打开数据文件",
            filetypes=[
                ("表格/文本", "*.xlsx;*.csv;*.txt;*.tsv"),
                ("Excel", "*.xlsx"),
                ("CSV/TXT", "*.csv;*.txt;*.tsv"),
                ("全部", "*.*"),
            ],
        )
        if not path:
            return
        try:
            doc = load_data_file(path)
            if not self._apply_document(
                doc,
                source=Path(path).name,
                rewrite_editor=True,
                apply_target=True,
                keep_full_backup=True,
            ):
                messagebox.showwarning(APP_NAME, "文件中未解析到有效数据。")
                return
            if len(doc.items) > 3000:
                self._full_items_backup = list(doc.items)
            if doc.target is not None:
                messagebox.showinfo(
                    APP_NAME,
                    f"已识别目标值：{doc.target}\n有效数据：{len(doc.items)} 条\n\n可直接点「开始凑数」。",
                )
        except Exception as e:
            messagebox.showerror(APP_NAME, f"读取失败：\n{e}")

    def _parse_paste(self, rewrite_editor: bool = True):
        """解析编辑框。rewrite_editor=False 时不重写文本，避免打乱用户排版。"""
        text = self._editor_text()
        doc = parse_combo_document(text)
        self._full_items_backup = None
        self._apply_document(
            doc,
            source="粘贴解析",
            rewrite_editor=rewrite_editor,
            apply_target=True,
            keep_full_backup=False,
        )

    # ------------------------------------------------------------------ 求解
    def _read_config(self) -> SolveConfig | None:
        target = parse_number(self.var_target.get())
        tol = parse_number(self.var_tolerance.get() or "0")
        if target is None:
            messagebox.showerror(
                APP_NAME,
                "目标值无法识别。\n支持：2008.3 / 2,008.3 / 2，008.3",
            )
            return None
        if tol is None:
            tol = 0.0
        try:
            prec = int(self.var_precision.get().strip() or "2")
            max_k = int(self.var_max_k.get().strip() or "12")
            min_k = int(self.var_min_k.get().strip() or "1")
            max_sol = int(self.var_max_sol.get().strip() or "200")
            tlim_raw = parse_number(self.var_time.get() or "30")
            if tlim_raw is None:
                raise ValueError("时限")
            tlim = float(tlim_raw)
        except ValueError:
            messagebox.showerror(APP_NAME, "参数格式错误，请检查精度/项数/时限等。")
            return None
        if prec < 0 or prec > 6:
            messagebox.showerror(APP_NAME, "精度建议 0–6 位小数。")
            return None
        if min_k < 1 or max_k < min_k:
            messagebox.showerror(APP_NAME, "项数范围不合法（需 1 ≤ 最少 ≤ 最大）。")
            return None
        if tol < 0:
            messagebox.showerror(APP_NAME, "误差不能为负。")
            return None
        if tlim <= 0:
            messagebox.showerror(APP_NAME, "运行时限必须大于 0 秒。")
            return None
        if tlim > 3600:
            if not messagebox.askyesno(
                APP_NAME, f"时限设置为 {tlim:.0f} 秒（超过 1 小时），确认继续？"
            ):
                return None
        # 规范化显示
        self.var_target.set(f"{target:.{prec}f}")
        self.var_time.set(str(int(tlim)) if tlim == int(tlim) else f"{tlim:g}")
        return SolveConfig(
            target=target,
            tolerance=tol,
            precision=prec,
            max_k=max_k,
            min_k=min_k,
            max_solutions=max(1, min(max_sol, MAX_SAFE_SOLUTIONS)),
            time_limit_sec=max(0.5, tlim),
            allow_negative=bool(self.var_neg.get()),
            enable_ksum=bool(self.var_ksum.get()),
            enable_mitm=bool(self.var_mitm.get()),
            enable_dp=bool(self.var_dp.get()),
            enable_dfs=bool(self.var_dfs.get()),
        )

    def _start_solve(self):
        if self._busy:
            return
        cfg = self._read_config()
        if cfg is None:
            return

        text_snapshot = self._editor_text()
        if not text_snapshot.strip():
            messagebox.showwarning(APP_NAME, "请先在左侧编辑框填入数据域。")
            return

        # 大文件截断预览未改动 → 把完整数据打包给子进程，避免再解析
        use_backup = (
            self._full_items_backup
            and self._is_truncated_preview(text_snapshot.strip())
            and text_snapshot.strip() == self._editor_fingerprint
        )

        payload: dict = {"config": asdict(cfg)}
        if use_backup and self._full_items_backup:
            payload["items"] = [
                (it.seq, it.value, it.index) for it in self._full_items_backup
            ]
            self._set_status(f"使用完整数据 {len(self._full_items_backup)} 条，启动子进程…")
        else:
            payload["text"] = text_snapshot
            self._set_status("启动子进程解析并求解（独立 CPU 核心）…")

        self._busy = True
        self.btn_solve.configure(state="disabled")
        self.btn_cancel.configure(state="normal")
        # 不禁用文本框，避免 CTk 重排导致「错位」
        self.progress.set(0)
        self.progress_time.set(0)
        self.lbl_algo_pct.configure(text="0%")
        self.lbl_time_pct.configure(text="0%")
        self._clear_results()
        self._solve_t0 = time.perf_counter()
        self._time_limit = cfg.time_limit_sec
        with self._prog_lock:
            self._prog_stage = "启动进程"
            self._prog_message = "多核独立计算…"
            self._prog_found = 0
            self._prog_checked = 0
            self._prog_algo_pct = 0.0
        self.lbl_stage.configure(text="启动进程 · 多核独立计算…", text_color=COLOR_WARN)
        self.lbl_time_info.configure(
            text=f"0.0/{self._time_limit:.0f}s 剩{self._time_limit:.0f}s",
            text_color=COLOR_WARN,
        )

        # 清理旧进程
        self._cleanup_process(force=True)

        try:
            ctx = mp.get_context("spawn")
            self._progress_q = ctx.Queue(maxsize=256)
            self._result_q = ctx.Queue(maxsize=8)
            self._cancel_event = ctx.Event()
            self._proc = ctx.Process(
                target=run_solve_job,
                args=(payload, self._progress_q, self._result_q, self._cancel_event),
                daemon=True,
                name="SumComboProcess",
            )
            self._proc.start()
        except Exception as e:
            self._busy = False
            self.btn_solve.configure(state="normal")
            self.btn_cancel.configure(state="disabled")
            messagebox.showerror(
                APP_NAME,
                f"无法启动计算进程：\n{e}\n\n请重新安装/以管理员外的普通方式运行。",
            )
            return

        self._start_timer_tick()

    def _cleanup_process(self, force: bool = False):
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                if force and proc.is_alive():
                    proc.terminate()
                proc.join(timeout=0.8)
                if proc.is_alive():
                    proc.kill()
                    proc.join(timeout=0.3)
            except Exception:
                pass
        for qname in ("_progress_q", "_result_q"):
            q = getattr(self, qname, None)
            setattr(self, qname, None)
            if q is not None:
                try:
                    q.close()
                except Exception:
                    pass
        self._cancel_event = None

    def _start_timer_tick(self):
        """UI 线程：收队列消息 + 刷新进度条（主进程几乎零算力）。"""
        self._stop_timer_tick()
        self._timer_tick()

    def _stop_timer_tick(self):
        if self._timer_job is not None:
            try:
                self.after_cancel(self._timer_job)
            except Exception:
                pass
            self._timer_job = None

    def _drain_queues(self) -> SolveResult | str | None:
        """返回 SolveResult / 错误字符串 / None(未完成)。"""
        # 进度
        pq = self._progress_q
        if pq is not None:
            while True:
                try:
                    msg = pq.get_nowait()
                except queue.Empty:
                    break
                except Exception:
                    break
                if not isinstance(msg, dict):
                    continue
                if msg.get("type") == "progress":
                    with self._prog_lock:
                        self._prog_stage = msg.get("stage") or self._prog_stage
                        self._prog_message = (msg.get("message") or "")[:80]
                        self._prog_found = int(msg.get("found") or 0)
                        self._prog_checked = int(msg.get("checked") or 0)
                        pct = float(msg.get("percent") or 0)
                        if pct > self._prog_algo_pct:
                            self._prog_algo_pct = pct

        # 结果
        rq = self._result_q
        if rq is not None:
            try:
                msg = rq.get_nowait()
            except queue.Empty:
                msg = None
            except Exception:
                msg = None
            if isinstance(msg, dict) and msg.get("type") == "done":
                if not msg.get("ok"):
                    return str(msg.get("error") or "求解失败")
                data = msg.get("result") or {}
                sols = []
                for d in data.get("solutions") or []:
                    sols.append(
                        Solution(
                            indices=tuple(d.get("indices") or ()),
                            seqs=tuple(str(x) for x in (d.get("seqs") or ())),
                            values=tuple(float(x) for x in (d.get("values") or ())),
                            total=float(d.get("total") or 0),
                            diff=float(d.get("diff") or 0),
                            strategy=str(d.get("strategy") or ""),
                        )
                    )
                # 同步条数信息
                n_items = int(data.get("item_count") or 0)
                if n_items and not self.items:
                    pass
                return SolveResult(
                    solutions=sols,
                    elapsed_sec=float(data.get("elapsed_sec") or 0),
                    strategies_used=list(data.get("strategies_used") or []),
                    candidates=int(data.get("candidates") or 0),
                    filtered_out=int(data.get("filtered_out") or 0),
                    stopped_reason=str(data.get("stopped_reason") or "done"),
                    notes=list(data.get("notes") or []),
                )

        # 进程意外退出
        proc = self._proc
        if proc is not None and not proc.is_alive():
            # 再试一次结果队列
            if rq is not None:
                try:
                    msg = rq.get_nowait()
                    if isinstance(msg, dict) and msg.get("type") == "done":
                        if not msg.get("ok"):
                            return str(msg.get("error") or "求解失败")
                except Exception:
                    pass
            code = proc.exitcode
            if code not in (0, None):
                return f"计算进程异常退出（code={code}）"
        return None

    def _timer_tick(self):
        if not self._busy:
            self._timer_job = None
            return
        try:
            done = self._drain_queues()
            if isinstance(done, SolveResult):
                self._on_done(done, None)
                return
            if isinstance(done, str):
                self._on_done(None, done)
                return

            elapsed = time.perf_counter() - self._solve_t0
            limit = max(0.001, self._time_limit)
            t_pct = min(100.0, 100.0 * elapsed / limit)
            remain = max(0.0, limit - elapsed)

            with self._prog_lock:
                stage = self._prog_stage
                msg = self._prog_message
                found = self._prog_found
                checked = self._prog_checked
                algo = self._prog_algo_pct
                show_algo = max(algo, min(90.0, t_pct * 0.8))

            # 固定长度文案，防止进度区高度/宽度抖动
            stage_txt = f"{stage} | 解{found} | 查{checked:,}"
            if msg:
                stage_txt = f"{stage_txt} | {msg}"
            stage_txt = (stage_txt + " " * 80)[:70]

            self.progress_time.set(t_pct / 100.0)
            self.lbl_time_pct.configure(text=f"{t_pct:3.0f}%")
            self.lbl_time_info.configure(
                text=f"{elapsed:5.1f}/{limit:.0f}s 剩{remain:4.1f}s",
                text_color=COLOR_DANGER if t_pct >= 90 else COLOR_WARN,
            )
            self.progress.set(min(1.0, show_algo / 100.0))
            self.lbl_algo_pct.configure(text=f"{show_algo:3.0f}%")
            self.lbl_stage.configure(text=stage_txt, text_color=COLOR_WARN)
        except Exception:
            pass
        self._timer_job = self.after(100, self._timer_tick)

    def _cancel_solve(self):
        if self._cancel_event is not None:
            try:
                self._cancel_event.set()
            except Exception:
                pass
        self._set_status("正在停止子进程…")
        # 若 1.5s 内仍不结束则强制终止
        self.after(1500, self._force_kill_if_busy)

    def _force_kill_if_busy(self):
        if self._busy and self._proc is not None and self._proc.is_alive():
            self._cleanup_process(force=True)
            self._on_done(None, "已强制停止计算进程。")

    def _on_done(self, result: SolveResult | None, error: str | None):
        self._busy = False
        self._stop_timer_tick()
        self._cleanup_process(force=False)
        self.btn_solve.configure(state="normal")
        self.btn_cancel.configure(state="disabled")

        if error:
            self.progress.set(0)
            self.progress_time.set(0)
            self.lbl_algo_pct.configure(text="0%")
            self.lbl_time_pct.configure(text="0%")
            self.lbl_stage.configure(text="求解出错", text_color=COLOR_DANGER)
            self.lbl_time_info.configure(text="时限 —", text_color=COLOR_MUTED)
            self._set_status("出错")
            # 短错误用对话框，长 traceback 截断
            msg = str(error)
            if len(msg) > 800:
                msg = msg[:800] + "\n…(已截断)"
            messagebox.showerror(APP_NAME, f"求解失败：\n{msg}")
            return

        assert result is not None
        self.result = result
        self.progress.set(1.0)
        self.lbl_algo_pct.configure(text="100%")
        lim = max(0.001, self._time_limit)
        t_pct = min(100.0, 100.0 * result.elapsed_sec / lim)
        self.progress_time.set(t_pct / 100.0)
        self.lbl_time_pct.configure(text=f"{t_pct:.0f}%")
        self.lbl_time_info.configure(
            text=f"{result.elapsed_sec:.2f}/{lim:.0f}s",
            text_color=COLOR_OK if result.stopped_reason != "timeout" else COLOR_WARN,
        )
        # 分批填充结果，避免一次插入上百行卡 UI
        self._fill_results(result)

        reason_map = {
            "done": "正常完成",
            "limit": "已达解数上限",
            "timeout": "达到时限（已返回已找到的解）",
            "cancelled": "用户停止",
        }
        reason = reason_map.get(result.stopped_reason, result.stopped_reason)
        n = len(result.solutions)
        self.lbl_stage.configure(
            text=(
                f"完成  ·  {n} 组解  ·  候选 {result.candidates}  ·  "
                f"用时 {result.elapsed_sec:.2f}s  ·  {reason}"
            ),
            text_color=COLOR_OK if n else COLOR_WARN,
        )
        strat = "、".join(result.strategies_used) or "-"
        self.lbl_result_info.configure(text=f"{n} 组  |  策略: {strat}")
        self._set_status(
            f"完成：{n} 组解，耗时 {result.elapsed_sec:.2f}s / 时限 {lim:.0f}s，策略 [{strat}]"
        )

        if result.notes:
            # 附加到详情空状态
            pass
        if n == 0:
            tips = (
                "未找到组合。可尝试：\n"
                "· 增大误差容差\n"
                "· 提高最大项数\n"
                "· 延长时限\n"
                "· 确认目标与数据精度一致"
            )
            self._set_detail(tips + "\n\n" + "\n".join(result.notes[:8]))

    def _clear_results(self):
        for i in self.tree.get_children():
            self.tree.delete(i)
        self.result = None
        self.lbl_result_info.configure(text="求解中…")
        self._set_detail("求解中…")

    def _fill_results(self, result: SolveResult):
        # 界面最多展示 MAX_DISPLAY_HINT 条，其余靠导出/筛选
        sols = list(result.solutions)
        if len(sols) > MAX_DISPLAY_HINT:
            self._all_solutions = sols[:MAX_DISPLAY_HINT]
            self._set_status(
                f"共 {len(sols)} 组解，界面显示前 {MAX_DISPLAY_HINT} 组（可导出 CSV 查看全部）"
            )
        else:
            self._all_solutions = sols
        self._apply_filter()

    def _schedule_filter(self):
        """输入过滤防抖，避免每个按键都重建表格。"""
        if self._filter_job is not None:
            try:
                self.after_cancel(self._filter_job)
            except Exception:
                pass
        self._filter_job = self.after(250, self._apply_filter)

    def _clear_filter(self):
        self.var_filter_seq.set("")
        self._apply_filter()

    def _apply_filter(self):
        """按「含序号」筛选结果，支持 19 或 19,36,49,54。"""
        self._filter_job = None
        if not getattr(self, "_all_solutions", None) and not self.result:
            return
        sols = getattr(self, "_all_solutions", None) or (
            list(self.result.solutions) if self.result else []
        )
        raw = (self.var_filter_seq.get() or "").strip()
        keys = []
        if raw:
            for p in re.split(r"[,，\s+]+", raw):
                p = p.strip()
                if p:
                    keys.append(p)

        # 清空表格（批量）
        try:
            self.tree.delete(*self.tree.get_children())
        except Exception:
            for i in self.tree.get_children():
                self.tree.delete(i)

        shown = []
        for s in sols:
            if keys:
                seq_set = set(s.seqs)
                if not all(k in seq_set for k in keys):
                    continue
            shown.append(s)
            if len(shown) >= MAX_DISPLAY_HINT:
                break

        self._shown_solutions = shown
        # 分批插入，每批后让出事件循环，防止界面冻结
        self._insert_tree_batch(shown, 0, 80)

        total = len(sols)
        if keys:
            self.lbl_result_info.configure(
                text=f"显示 {len(shown)}/{total} 组  |  过滤: {','.join(keys)[:24]}"
            )
        else:
            strat = "、".join(self.result.strategies_used) if self.result else "-"
            if len(strat) > 40:
                strat = strat[:37] + "…"
            self.lbl_result_info.configure(text=f"{total} 组  |  策略: {strat}")

        if not shown:
            tip = "无匹配结果" if keys else "无结果"
            notes = "\n".join(self.result.notes[:8]) if self.result else ""
            self._set_detail(tip + ("\n" + notes if notes else ""))

    def _insert_tree_batch(self, shown: list, start: int, batch: int):
        end = min(len(shown), start + batch)
        for i in range(start, end):
            s = shown[i]
            try:
                self.tree.insert(
                    "",
                    "end",
                    iid=str(i),
                    values=(
                        i + 1,
                        s.seq_text()[:80],
                        s.value_text()[:80],
                        s.count,
                        f"{s.total:.2f}",
                        f"{s.diff:+.2f}" if abs(s.diff) > 1e-12 else "0.00",
                        (s.strategy or "")[:20],
                    ),
                )
            except Exception:
                pass
        if end < len(shown):
            self.after(1, lambda: self._insert_tree_batch(shown, end, batch))
        elif shown:
            try:
                self.tree.selection_set("0")
                self.tree.focus("0")
                self._on_select_result()
            except Exception:
                pass

    def _on_select_result(self, _evt=None):
        shown = getattr(self, "_shown_solutions", None)
        if not shown:
            if not self.result:
                return
            shown = self.result.solutions
        sel = self.tree.selection()
        if not sel:
            return
        try:
            idx = int(sel[0])
        except ValueError:
            return
        if idx < 0 or idx >= len(shown):
            return
        s = shown[idx]
        lines = [
            f"策略：{s.strategy}",
            f"项数：{s.count}",
            f"合计：{s.total:.4f}    差额：{s.diff:+.4f}",
            "",
            "明细：",
        ]
        for seq, val in zip(s.seqs, s.values):
            lines.append(f"  [{seq}]  {val:.4f}")
        lines.append("")
        lines.append("序号：" + "、".join(s.seqs))
        self._set_detail("\n".join(lines))

    def _set_detail(self, text: str):
        self.txt_detail.configure(state="normal")
        self.txt_detail.delete("1.0", "end")
        self.txt_detail.insert("1.0", text)
        self.txt_detail.configure(state="disabled")

    def _export_csv(self):
        if not self.result or not self.result.solutions:
            messagebox.showinfo(APP_NAME, "没有可导出的结果。")
            return
        path = filedialog.asksaveasfilename(
            title="导出结果",
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
            initialfile="凑数结果.csv",
        )
        if not path:
            return
        try:
            target = float(self.var_target.get().replace(",", "") or 0)
            export_solutions_csv(Path(path), self.result.solutions, target)
            self._set_status(f"已导出：{path}")
            messagebox.showinfo(APP_NAME, f"已导出 {len(self.result.solutions)} 组解。")
        except Exception as e:
            messagebox.showerror(APP_NAME, f"导出失败：\n{e}")

    def _show_help(self):
        msg = (
            f"{APP_NAME} v{APP_VERSION}\n\n"
            "用途：从「序号-数值」数据域中找出合计等于（或接近）目标值的序号组合。\n\n"
            "数据格式：\n"
            "  · 两列：序号 + 数值（Tab/逗号/空格分隔）\n"
            "  · 或仅一列数值（自动编号）\n"
            "  · 支持 CSV / TXT / Excel 导入\n\n"
            "关键参数：\n"
            "  · 精度：默认 2 位小数（金额）\n"
            "  · 误差：允许 |合计-目标| ≤ 误差\n"
            "  · 最大项数：控制组合大小，是万级数据性能关键\n"
            "  · 运行时限：可填秒数，或点 10s/30s/60s/120s/300s 快捷按钮\n"
            "  · 超时自动停止并返回已找到的解\n"
            "  · 双进度条：算法进度 + 时限进度（已用/剩余）\n\n"
            "算法策略（自动分层）：\n"
            "  1. 单项扫描\n"
            "  2. k-sum（2/3/4… 哈希与剪枝枚举）\n"
            "  3. Meet-in-the-Middle 折半枚举\n"
            "  4. 0-1 背包 DP（容量可控时）\n"
            "  5. 分支限界 DFS + 随机贪心\n\n"
            "开源参考：\n"
            "  · trevphil/subsetsum（Horowitz–Sahni）\n"
            "  · 经典 subset-sum / combination-sum 算法\n\n"
            "提示：数据 >10000 时建议最大项数 3–8，并设合理时限。"
        )
        messagebox.showinfo("使用说明", msg)


def main():
    # Windows / PyInstaller 多进程必须
    mp.freeze_support()
    app = App()
    app.protocol("WM_DELETE_WINDOW", app._on_close)
    app.mainloop()


if __name__ == "__main__":
    main()
