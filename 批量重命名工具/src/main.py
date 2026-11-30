# -*- coding: utf-8 -*-
"""
批量重命名工具 — 主界面
支持按序号命名、添加序号、自定义命名粘贴、拖拽添加文件，并实时预览。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from tkinter import filedialog, messagebox
from tkinter import ttk

import customtkinter as ctk
from PIL import Image
from tkinterdnd2 import DND_FILES, TkinterDnD

import renamer
from renamer import (
    APP_NAME,
    APP_VERSION,
    FileItem,
    NumberPosition,
    RenameMode,
    RenameOptions,
    apply_renames,
    generate_preview,
    parse_custom_names,
)


# ---------------------------------------------------------------------------
# 路径 / 资源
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

# 主题色
# (亮色, 暗色) — 跟随系统浅/深色，保证底色与字体对比清晰
COLOR_BG = ("#F1F5F9", "#0B1220")
COLOR_CARD = ("#FFFFFF", "#111827")
# 次级按钮/块：亮色略加深，避免与白底糊成一片
COLOR_CARD2 = ("#E2E8F0", "#1F2937")
COLOR_ACCENT = ("#0284C7", "#0EA5E9")
COLOR_OK = ("#16A34A", "#22C55E")
COLOR_WARN = ("#D97706", "#F59E0B")
COLOR_DANGER = ("#DC2626", "#EF4444")
COLOR_TEXT = ("#0F172A", "#F8FAFC")
COLOR_MUTED = ("#475569", "#94A3B8")
COLOR_BORDER = ("#CBD5E1", "#334155")
COLOR_ROW_ALT = ("#F8FAFC", "#0F172A")
COLOR_HOVER_SEC = ("#CBD5E1", "#374151")
COLOR_ACCENT_HOVER = ("#0369A1", "#0284C7")
# 彩色主按钮上的字：始终浅色，保证对比
COLOR_ON_ACCENT = ("#FFFFFF", "#FFFFFF")

FONT = "Microsoft YaHei UI"


def theme_color(value):
    """把 (light, dark) 解析为当前系统外观下的单色（供 ttk/原生 tk 使用）。"""
    if isinstance(value, (tuple, list)) and len(value) >= 2:
        return value[0] if str(ctk.get_appearance_mode()).lower() == "light" else value[1]
    return value


def apply_readable_ctk_theme() -> None:
    """覆盖 CTk 默认浅灰按钮字（#DCE4EE），避免亮色模式下次级按钮文字几乎不可见。"""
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
    if "CTkSegmentedButton" in t:
        t["CTkSegmentedButton"]["selected_text_color"] = ["#FFFFFF", "#FFFFFF"]
    if "CTkButton" in t:
        t["CTkButton"]["text_color_disabled"] = list(disabled)

MODE_LABELS = {
    RenameMode.SEQUENCE: "按序号命名",
    RenameMode.ADD_NUMBER: "添加序号",
    RenameMode.CUSTOM_PASTE: "自定义粘贴",
}

STATUS_TEXT = {
    "ok": "可重命名",
    "same": "无变化",
    "conflict": "冲突",
    "invalid": "非法名",
    "missing": "缺名称",
}

STATUS_COLOR = {
    "ok": COLOR_OK,
    "same": COLOR_MUTED,
    "conflict": COLOR_DANGER,
    "invalid": COLOR_WARN,
    "missing": COLOR_WARN,
}


class App(ctk.CTk, TkinterDnD.DnDWrapper):
    """CustomTkinter 窗口 + 系统文件拖放。"""

    def __init__(self):
        super().__init__()
        # 启用 tkdnd
        self.TkdndVersion = TkinterDnD._require(self)

        self.title(f"{APP_NAME} v{APP_VERSION}")
        self.geometry("1080x740")
        self.minsize(960, 660)
        self.configure(fg_color=COLOR_BG)

        try:
            if LOGO_ICO.exists():
                self.iconbitmap(str(LOGO_ICO))
        except Exception:
            pass

        ctk.set_appearance_mode("System")
        ctk.set_default_color_theme("blue")
        apply_readable_ctk_theme()

        self.files: list[FileItem] = []
        self.preview_rows = []
        self._logo_image = None
        self._mode = ctk.StringVar(value=RenameMode.SEQUENCE.value)
        self._num_pos = ctk.StringVar(value=NumberPosition.SUFFIX.value)
        self._keep_ext = ctk.BooleanVar(value=True)
        self._preview_job = None
        self._busy = False
        self._drop_targets: list = []

        self._build_ui()
        self._bind_traces()
        self._setup_drag_drop()
        self._update_mode_panels()
        self.refresh_preview()
        self._update_action_buttons()

        # 快捷键：F5 刷新，Ctrl+Enter 执行
        self.bind("<F5>", lambda e: self.refresh_preview())
        self.bind("<Control-Return>", lambda e: self.do_rename())
        self.bind("<Control-o>", lambda e: self.add_files())

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        self._build_header()

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=16, pady=(12, 8))
        body.grid_columnconfigure(0, weight=2, minsize=280)
        body.grid_columnconfigure(1, weight=5, minsize=480)
        body.grid_rowconfigure(0, weight=1)

        self._build_left_panel(body)
        self._build_right_panel(body)
        self._build_footer()

    def _build_header(self):
        header = ctk.CTkFrame(self, fg_color=COLOR_CARD, corner_radius=0, height=84)
        header.pack(fill="x")
        header.pack_propagate(False)

        left = ctk.CTkFrame(header, fg_color="transparent")
        left.pack(side="left", padx=20, pady=12)

        if LOGO_PNG.exists():
            try:
                img = Image.open(LOGO_PNG)
                self._logo_image = ctk.CTkImage(
                    light_image=img, dark_image=img, size=(52, 52)
                )
                ctk.CTkLabel(left, image=self._logo_image, text="").pack(
                    side="left", padx=(0, 14)
                )
            except Exception:
                pass

        titles = ctk.CTkFrame(left, fg_color="transparent")
        titles.pack(side="left")
        ctk.CTkLabel(
            titles,
            text=APP_NAME,
            font=ctk.CTkFont(family=FONT, size=22, weight="bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w")
        ctk.CTkLabel(
            titles,
            text="按序号 · 添加序号 · 自定义粘贴 · 实时预览 · 安全批量重命名",
            font=ctk.CTkFont(family=FONT, size=12),
            text_color=COLOR_MUTED,
        ).pack(anchor="w", pady=(2, 0))

        right = ctk.CTkFrame(header, fg_color="transparent")
        right.pack(side="right", padx=20)
        self.count_badge = ctk.CTkLabel(
            right,
            text="已选 0 个文件",
            font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
            corner_radius=8,
            fg_color=COLOR_CARD2,
            text_color=COLOR_TEXT,
            padx=14,
            pady=8,
        )
        self.count_badge.pack()

    def _build_left_panel(self, parent):
        left = ctk.CTkFrame(parent, fg_color=COLOR_CARD, corner_radius=12)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        # 文件操作
        tools = ctk.CTkFrame(left, fg_color="transparent")
        tools.pack(fill="x", padx=14, pady=(14, 8))

        title_row = ctk.CTkFrame(tools, fg_color="transparent")
        title_row.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(
            title_row,
            text="文件列表",
            font=ctk.CTkFont(family=FONT, size=15, weight="bold"),
            text_color=COLOR_TEXT,
        ).pack(side="left")
        ctk.CTkLabel(
            title_row,
            text="可拖入文件/文件夹",
            font=ctk.CTkFont(family=FONT, size=11),
            text_color=COLOR_ACCENT,
        ).pack(side="right")

        btn_row = ctk.CTkFrame(tools, fg_color="transparent")
        btn_row.pack(fill="x")
        for text, cmd, color in [
            ("添加文件", self.add_files, COLOR_ACCENT),
            ("添加文件夹", self.add_folder, COLOR_CARD2),
        ]:
            ctk.CTkButton(
                btn_row,
                text=text,
                command=cmd,
                width=100,
                height=32,
                font=ctk.CTkFont(family=FONT, size=12),
                fg_color=color,
                hover_color=COLOR_ACCENT_HOVER if color == COLOR_ACCENT else COLOR_HOVER_SEC,
                text_color=COLOR_ON_ACCENT if color == COLOR_ACCENT else COLOR_TEXT,
            ).pack(side="left", padx=(0, 6))

        btn_row2 = ctk.CTkFrame(tools, fg_color="transparent")
        btn_row2.pack(fill="x", pady=(6, 0))
        for text, cmd in [
            ("上移", self.move_up),
            ("下移", self.move_down),
            ("移除", self.remove_selected),
            ("清空", self.clear_files),
        ]:
            ctk.CTkButton(
                btn_row2,
                text=text,
                command=cmd,
                width=62,
                height=30,
                font=ctk.CTkFont(family=FONT, size=11),
                fg_color=COLOR_CARD2,
                hover_color=COLOR_HOVER_SEC,
                text_color=COLOR_TEXT,
            ).pack(side="left", padx=(0, 4))

        # 列表 + 拖放区
        self.list_frame = ctk.CTkFrame(
            left, fg_color=COLOR_CARD2, corner_radius=8, border_width=1, border_color=COLOR_BORDER
        )
        self.list_frame.pack(fill="both", expand=True, padx=14, pady=(8, 4))

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "File.Treeview",
            background=theme_color(COLOR_CARD2),
            foreground=theme_color(COLOR_TEXT),
            fieldbackground=theme_color(COLOR_CARD2),
            borderwidth=0,
            rowheight=26,
            font=(FONT, 10),
        )
        style.configure(
            "File.Treeview.Heading",
            background=theme_color(COLOR_CARD),
            foreground=theme_color(COLOR_MUTED),
            relief="flat",
            font=(FONT, 10, "bold"),
        )
        style.map(
            "File.Treeview",
            background=[("selected", theme_color(COLOR_ACCENT))],
            foreground=[("selected", "#FFFFFF")],
        )

        self.file_tree = ttk.Treeview(
            self.list_frame,
            columns=("name",),
            show="headings",
            selectmode="extended",
            style="File.Treeview",
        )
        self.file_tree.heading("name", text="原文件名（顺序 = 命名顺序）")
        self.file_tree.column("name", width=240, anchor="w")
        sb = ttk.Scrollbar(self.list_frame, orient="vertical", command=self.file_tree.yview)
        self.file_tree.configure(yscrollcommand=sb.set)
        self.file_tree.pack(side="left", fill="both", expand=True, padx=(4, 0), pady=4)
        sb.pack(side="right", fill="y", pady=4, padx=(0, 4))

        self.drop_hint = ctk.CTkLabel(
            left,
            text="将文件或文件夹拖到上方列表即可添加",
            font=ctk.CTkFont(family=FONT, size=11),
            text_color=COLOR_MUTED,
        )
        self.drop_hint.pack(fill="x", padx=14, pady=(0, 6))

        # 命名模式
        mode_box = ctk.CTkFrame(left, fg_color="transparent")
        mode_box.pack(fill="x", padx=14, pady=(4, 6))
        ctk.CTkLabel(
            mode_box,
            text="命名模式",
            font=ctk.CTkFont(family=FONT, size=14, weight="bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w", pady=(0, 6))

        modes = ctk.CTkFrame(mode_box, fg_color="transparent")
        modes.pack(fill="x")
        for mode, label in MODE_LABELS.items():
            ctk.CTkRadioButton(
                modes,
                text=label,
                variable=self._mode,
                value=mode.value,
                font=ctk.CTkFont(family=FONT, size=12),
                text_color=COLOR_TEXT,
                fg_color=COLOR_ACCENT,
                hover_color=COLOR_ACCENT_HOVER,
                command=self._on_mode_change,
            ).pack(anchor="w", pady=2)

        # 参数区
        self.params_frame = ctk.CTkFrame(left, fg_color=COLOR_CARD2, corner_radius=8)
        self.params_frame.pack(fill="x", padx=14, pady=(4, 14))

        self._build_params_widgets()

    def _build_params_widgets(self):
        f = self.params_frame
        for w in f.winfo_children():
            w.destroy()

        pad = {"padx": 10, "pady": 4}

        # 通用：起始 / 位数 / 步长 / 保留扩展名
        self.common_params = ctk.CTkFrame(f, fg_color="transparent")
        self.common_params.pack(fill="x", **pad)

        row1 = ctk.CTkFrame(self.common_params, fg_color="transparent")
        row1.pack(fill="x", pady=2)
        self._labeled_entry(row1, "起始序号", "start_var", "1", 70).pack(
            side="left", padx=(0, 8)
        )
        self._labeled_entry(row1, "位数", "digits_var", "2", 50).pack(
            side="left", padx=(0, 8)
        )
        self._labeled_entry(row1, "步长", "step_var", "1", 50).pack(side="left")

        row2 = ctk.CTkFrame(self.common_params, fg_color="transparent")
        row2.pack(fill="x", pady=(6, 2))
        ctk.CTkCheckBox(
            row2,
            text="保留原扩展名",
            variable=self._keep_ext,
            font=ctk.CTkFont(family=FONT, size=12),
            text_color=COLOR_TEXT,
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            command=self.schedule_preview,
        ).pack(anchor="w")

        # 按序号命名参数
        self.seq_params = ctk.CTkFrame(f, fg_color="transparent")
        self.seq_params.pack(fill="x", **pad)
        ctk.CTkLabel(
            self.seq_params,
            text="前缀 + 序号 + 后缀（例：照片_01.jpg）",
            font=ctk.CTkFont(family=FONT, size=11),
            text_color=COLOR_MUTED,
        ).pack(anchor="w")
        r = ctk.CTkFrame(self.seq_params, fg_color="transparent")
        r.pack(fill="x", pady=4)
        self._labeled_entry(r, "前缀", "prefix_var", "文件_", 100).pack(
            side="left", padx=(0, 8)
        )
        self._labeled_entry(r, "后缀", "suffix_var", "", 80).pack(side="left")

        # 添加序号参数
        self.add_params = ctk.CTkFrame(f, fg_color="transparent")
        self.add_params.pack(fill="x", **pad)
        ctk.CTkLabel(
            self.add_params,
            text="在原文件名前后插入序号",
            font=ctk.CTkFont(family=FONT, size=11),
            text_color=COLOR_MUTED,
        ).pack(anchor="w")
        r = ctk.CTkFrame(self.add_params, fg_color="transparent")
        r.pack(fill="x", pady=4)
        self._labeled_entry(r, "分隔符", "sep_var", "_", 50).pack(
            side="left", padx=(0, 10)
        )
        ctk.CTkLabel(
            r, text="位置:", font=ctk.CTkFont(family=FONT, size=12), text_color=COLOR_MUTED
        ).pack(side="left", padx=(0, 6))
        ctk.CTkRadioButton(
            r,
            text="在后",
            variable=self._num_pos,
            value=NumberPosition.SUFFIX.value,
            font=ctk.CTkFont(family=FONT, size=12),
            text_color=COLOR_TEXT,
            fg_color=COLOR_ACCENT,
            command=self.schedule_preview,
        ).pack(side="left", padx=(0, 8))
        ctk.CTkRadioButton(
            r,
            text="在前",
            variable=self._num_pos,
            value=NumberPosition.PREFIX.value,
            font=ctk.CTkFont(family=FONT, size=12),
            text_color=COLOR_TEXT,
            fg_color=COLOR_ACCENT,
            command=self.schedule_preview,
        ).pack(side="left")
        r2 = ctk.CTkFrame(self.add_params, fg_color="transparent")
        r2.pack(fill="x", pady=2)
        self._labeled_entry(r2, "额外前缀", "add_prefix_var", "", 90).pack(
            side="left", padx=(0, 8)
        )
        self._labeled_entry(r2, "额外后缀", "add_suffix_var", "", 90).pack(side="left")

        # 自定义粘贴
        self.custom_params = ctk.CTkFrame(f, fg_color="transparent")
        self.custom_params.pack(fill="x", **pad)
        ctk.CTkLabel(
            self.custom_params,
            text="每行一个新文件名（可从 Excel / 记事本粘贴）",
            font=ctk.CTkFont(family=FONT, size=11),
            text_color=COLOR_MUTED,
        ).pack(anchor="w")
        self.custom_text = ctk.CTkTextbox(
            self.custom_params,
            height=110,
            font=ctk.CTkFont(family="Consolas", size=12),
            fg_color=COLOR_BG,
            text_color=COLOR_TEXT,
            border_width=1,
            border_color=COLOR_BORDER,
        )
        self.custom_text.pack(fill="x", pady=6)
        self.custom_text.bind("<KeyRelease>", lambda e: self.schedule_preview())
        btn_row = ctk.CTkFrame(self.custom_params, fg_color="transparent")
        btn_row.pack(fill="x")
        ctk.CTkButton(
            btn_row,
            text="从剪贴板粘贴",
            width=110,
            height=28,
            font=ctk.CTkFont(family=FONT, size=11),
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            text_color=COLOR_ON_ACCENT,
            command=self.paste_custom_names,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            btn_row,
            text="清空名称",
            width=80,
            height=28,
            font=ctk.CTkFont(family=FONT, size=11),
            fg_color=COLOR_CARD,
            hover_color=COLOR_HOVER_SEC,
            text_color=COLOR_TEXT,
            border_width=1,
            border_color=COLOR_BORDER,
            command=self.clear_custom_names,
        ).pack(side="left")
        self.custom_hint = ctk.CTkLabel(
            self.custom_params,
            text="",
            font=ctk.CTkFont(family=FONT, size=11),
            text_color=COLOR_MUTED,
        )
        self.custom_hint.pack(anchor="w", pady=(4, 0))

    def _labeled_entry(self, parent, label, attr, default, width):
        box = ctk.CTkFrame(parent, fg_color="transparent")
        ctk.CTkLabel(
            box,
            text=label,
            font=ctk.CTkFont(family=FONT, size=11),
            text_color=COLOR_MUTED,
        ).pack(anchor="w")
        var = ctk.StringVar(value=default)
        setattr(self, attr, var)
        entry = ctk.CTkEntry(
            box,
            textvariable=var,
            width=width,
            height=28,
            font=ctk.CTkFont(family=FONT, size=12),
            fg_color=COLOR_BG,
            border_color=COLOR_BORDER,
            text_color=COLOR_TEXT,
        )
        entry.pack(anchor="w")
        return box

    def _build_right_panel(self, parent):
        right = ctk.CTkFrame(parent, fg_color=COLOR_CARD, corner_radius=12)
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        head = ctk.CTkFrame(right, fg_color="transparent")
        head.pack(fill="x", padx=14, pady=(14, 6))
        ctk.CTkLabel(
            head,
            text="重命名预览",
            font=ctk.CTkFont(family=FONT, size=15, weight="bold"),
            text_color=COLOR_TEXT,
        ).pack(side="left")
        self.preview_summary = ctk.CTkLabel(
            head,
            text="",
            font=ctk.CTkFont(family=FONT, size=12),
            text_color=COLOR_MUTED,
        )
        self.preview_summary.pack(side="left", padx=(12, 0))

        # 预览区旁的执行按钮（与底部按钮同步状态）
        self.rename_btn_top = ctk.CTkButton(
            head,
            text="▶  执行重命名",
            width=140,
            height=34,
            font=ctk.CTkFont(family=FONT, size=13, weight="bold"),
            fg_color=COLOR_OK,
            hover_color=("#15803D", "#16A34A"),
            text_color=("#052E16", "#052E16"),
            command=self.do_rename,
        )
        self.rename_btn_top.pack(side="right")
        ctk.CTkButton(
            head,
            text="刷新预览",
            width=90,
            height=34,
            font=ctk.CTkFont(family=FONT, size=12),
            fg_color=COLOR_CARD2,
            hover_color=COLOR_HOVER_SEC,
            text_color=COLOR_TEXT,
            command=self.refresh_preview,
        ).pack(side="right", padx=(0, 8))

        table_frame = ctk.CTkFrame(right, fg_color=COLOR_CARD2, corner_radius=8)
        table_frame.pack(fill="both", expand=True, padx=14, pady=(4, 14))

        style = ttk.Style()
        style.configure(
            "Preview.Treeview",
            background=theme_color(COLOR_CARD2),
            foreground=theme_color(COLOR_TEXT),
            fieldbackground=theme_color(COLOR_CARD2),
            borderwidth=0,
            rowheight=28,
            font=(FONT, 10),
        )
        style.configure(
            "Preview.Treeview.Heading",
            background=theme_color(COLOR_CARD),
            foreground=theme_color(COLOR_MUTED),
            relief="flat",
            font=(FONT, 10, "bold"),
        )
        style.map(
            "Preview.Treeview",
            background=[("selected", theme_color(COLOR_ACCENT_HOVER))],
            foreground=[("selected", "#FFFFFF")],
        )

        cols = ("idx", "old", "arrow", "new", "status")
        self.preview_tree = ttk.Treeview(
            table_frame,
            columns=cols,
            show="headings",
            selectmode="browse",
            style="Preview.Treeview",
        )
        self.preview_tree.heading("idx", text="#")
        self.preview_tree.heading("old", text="原名称")
        self.preview_tree.heading("arrow", text="")
        self.preview_tree.heading("new", text="新名称")
        self.preview_tree.heading("status", text="状态")
        self.preview_tree.column("idx", width=40, anchor="center", stretch=False)
        self.preview_tree.column("old", width=220, anchor="w")
        self.preview_tree.column("arrow", width=36, anchor="center", stretch=False)
        self.preview_tree.column("new", width=220, anchor="w")
        self.preview_tree.column("status", width=90, anchor="center", stretch=False)

        vsb = ttk.Scrollbar(
            table_frame, orient="vertical", command=self.preview_tree.yview
        )
        hsb = ttk.Scrollbar(
            table_frame, orient="horizontal", command=self.preview_tree.xview
        )
        self.preview_tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.preview_tree.grid(row=0, column=0, sticky="nsew", padx=(4, 0), pady=(4, 0))
        vsb.grid(row=0, column=1, sticky="ns", pady=4, padx=(0, 4))
        hsb.grid(row=1, column=0, sticky="ew", padx=4, pady=(0, 4))
        table_frame.grid_rowconfigure(0, weight=1)
        table_frame.grid_columnconfigure(0, weight=1)

        # tag 颜色（ttk 需要解析后的单色）
        self.preview_tree.tag_configure("ok", foreground=theme_color(COLOR_OK))
        self.preview_tree.tag_configure("same", foreground=theme_color(COLOR_MUTED))
        self.preview_tree.tag_configure("conflict", foreground=theme_color(COLOR_DANGER))
        self.preview_tree.tag_configure("invalid", foreground=theme_color(COLOR_WARN))
        self.preview_tree.tag_configure("missing", foreground=theme_color(COLOR_WARN))

    def _build_footer(self):
        foot = ctk.CTkFrame(self, fg_color=COLOR_CARD, corner_radius=0, height=72)
        foot.pack(fill="x", side="bottom")
        foot.pack_propagate(False)

        inner = ctk.CTkFrame(foot, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=20, pady=12)

        left_info = ctk.CTkFrame(inner, fg_color="transparent")
        left_info.pack(side="left", fill="x", expand=True)
        self.status_label = ctk.CTkLabel(
            left_info,
            text="拖入或添加文件 → 设置规则 → 预览 → 执行重命名（Ctrl+Enter）",
            font=ctk.CTkFont(family=FONT, size=12),
            text_color=COLOR_MUTED,
            anchor="w",
        )
        self.status_label.pack(anchor="w")
        self.action_hint = ctk.CTkLabel(
            left_info,
            text="快捷键：Ctrl+O 添加文件 · F5 刷新预览 · Ctrl+Enter 执行",
            font=ctk.CTkFont(family=FONT, size=11),
            text_color="#64748B",
            anchor="w",
        )
        self.action_hint.pack(anchor="w", pady=(2, 0))

        ctk.CTkButton(
            inner,
            text="刷新预览 (F5)",
            width=120,
            height=40,
            font=ctk.CTkFont(family=FONT, size=13),
            fg_color=COLOR_CARD2,
            hover_color=COLOR_HOVER_SEC,
            text_color=COLOR_TEXT,
            command=self.refresh_preview,
        ).pack(side="right", padx=(8, 0))

        self.rename_btn = ctk.CTkButton(
            inner,
            text="▶  执行重命名",
            width=160,
            height=40,
            font=ctk.CTkFont(family=FONT, size=14, weight="bold"),
            fg_color=COLOR_OK,
            hover_color=("#15803D", "#16A34A"),
            text_color=("#052E16", "#052E16"),
            command=self.do_rename,
        )
        self.rename_btn.pack(side="right")

    # -------------------------------------------------------------- bindings
    def _bind_traces(self):
        for name in (
            "start_var",
            "digits_var",
            "step_var",
            "prefix_var",
            "suffix_var",
            "sep_var",
            "add_prefix_var",
            "add_suffix_var",
        ):
            var = getattr(self, name, None)
            if var is not None:
                var.trace_add("write", lambda *_: self.schedule_preview())

    def _on_mode_change(self):
        self._update_mode_panels()
        self.schedule_preview()

    def _update_mode_panels(self):
        mode = self._mode.get()
        self.seq_params.pack_forget()
        self.add_params.pack_forget()
        self.custom_params.pack_forget()
        self.common_params.pack_forget()

        children = self.common_params.winfo_children()
        row_nums = children[0] if children else None
        row_ext = children[1] if len(children) > 1 else None
        if row_nums is not None:
            row_nums.pack_forget()
        if row_ext is not None:
            row_ext.pack_forget()

        pad = {"padx": 10, "pady": 4}
        self.common_params.pack(fill="x", **pad)

        if mode == RenameMode.CUSTOM_PASTE.value:
            if row_ext is not None:
                row_ext.pack(fill="x", pady=(2, 2))
            self.custom_params.pack(fill="x", **pad)
        else:
            if row_nums is not None:
                row_nums.pack(fill="x", pady=2)
            if row_ext is not None:
                row_ext.pack(fill="x", pady=(6, 2))
            if mode == RenameMode.SEQUENCE.value:
                self.seq_params.pack(fill="x", **pad)
            else:
                self.add_params.pack(fill="x", **pad)

    # ----------------------------------------------------------- drag & drop
    def _setup_drag_drop(self):
        """注册窗口与列表区域的拖放目标。"""
        targets = [self, self.list_frame, self.file_tree]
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
            self.list_frame.configure(border_color=COLOR_ACCENT, border_width=2)
            self.drop_hint.configure(
                text="松开鼠标即可添加文件…", text_color=COLOR_ACCENT
            )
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
            self.list_frame.configure(border_color=COLOR_BORDER, border_width=1)
            n = len(self.files)
            if n:
                self.drop_hint.configure(
                    text=f"列表中共 {n} 个文件 · 可继续拖入添加",
                    text_color=COLOR_MUTED,
                )
            else:
                self.drop_hint.configure(
                    text="将文件或文件夹拖到上方列表即可添加",
                    text_color=COLOR_MUTED,
                )
        except Exception:
            pass

    def _on_drop(self, event):
        self._reset_drop_visual()
        paths = self._parse_drop_data(event.data)
        if not paths:
            self.status_label.configure(text="未识别到可添加的文件。")
            return event.action
        self._append_paths(paths, from_drop=True)
        return event.action

    @staticmethod
    def _parse_drop_data(data) -> list[Path]:
        """解析拖放数据（支持含空格路径、花括号包裹）。"""
        if data is None:
            return []
        if isinstance(data, (list, tuple)):
            raw_items = [str(x) for x in data]
        else:
            text = str(data).strip()
            if not text:
                return []
            # Tcl 列表：{C:/a b/c.txt} D:/x.txt
            try:
                # 使用正则拆分 {..} 或 无空格 token
                raw_items = re.findall(r"\{([^{}]+)\}|(\S+)", text)
                raw_items = [a or b for a, b in raw_items]
            except Exception:
                raw_items = text.split()

        paths: list[Path] = []
        for item in raw_items:
            s = str(item).strip().strip('"').strip("'")
            if not s:
                continue
            # 部分环境路径为 file:/// 或 反斜杠
            if s.lower().startswith("file:"):
                s = re.sub(r"^file:/+", "", s, flags=re.I)
                # Windows: /C:/...
                if re.match(r"^/[A-Za-z]:", s):
                    s = s[1:]
            paths.append(Path(s))
        return paths

    def _expand_paths(self, paths: list[Path]) -> list[Path]:
        """文件直接加入；文件夹展开为一层文件（按名称排序）。"""
        result: list[Path] = []
        for p in paths:
            try:
                if p.is_file():
                    result.append(p)
                elif p.is_dir():
                    children = sorted(
                        [c for c in p.iterdir() if c.is_file()],
                        key=lambda x: x.name.lower(),
                    )
                    result.extend(children)
            except OSError:
                continue
        return result

    # ----------------------------------------------------------- file ops
    def add_files(self):
        paths = filedialog.askopenfilenames(title="选择要重命名的文件")
        if not paths:
            return
        self._append_paths([Path(p) for p in paths])

    def add_folder(self):
        folder = filedialog.askdirectory(title="选择文件夹（添加其中文件）")
        if not folder:
            return
        root = Path(folder)
        paths = sorted(
            [p for p in root.iterdir() if p.is_file()],
            key=lambda p: p.name.lower(),
        )
        if not paths:
            messagebox.showinfo(APP_NAME, "该文件夹中没有文件。")
            return
        self._append_paths(paths)

    def _append_paths(self, paths: list[Path], from_drop: bool = False):
        expanded = self._expand_paths(paths)
        existing = set()
        for f in self.files:
            try:
                existing.add(str(f.path.resolve()).lower())
            except OSError:
                existing.add(str(f.path).lower())

        added = 0
        skipped_dup = 0
        for p in expanded:
            try:
                key = str(p.resolve()).lower()
            except OSError:
                key = str(p).lower()
            if key in existing:
                skipped_dup += 1
                continue
            if not p.is_file():
                continue
            self.files.append(FileItem(path=p))
            existing.add(key)
            added += 1

        self._reload_file_tree()
        self.refresh_preview()
        self._update_action_buttons()

        if added:
            src = "拖入" if from_drop else "添加"
            msg = f"已{src} {added} 个文件。"
            if skipped_dup:
                msg += f"（跳过重复 {skipped_dup} 个）"
            self.status_label.configure(text=msg)
        elif expanded and skipped_dup:
            self.status_label.configure(text="文件已在列表中，未重复添加。")
        elif paths and not expanded:
            self.status_label.configure(text="未找到可添加的文件（文件夹可能为空）。")

    def _selected_file_indices(self) -> list[int]:
        sel = self.file_tree.selection()
        idxs = []
        for iid in sel:
            try:
                idxs.append(int(iid))
            except ValueError:
                pass
        return sorted(idxs)

    def remove_selected(self):
        idxs = self._selected_file_indices()
        if not idxs:
            return
        for i in reversed(idxs):
            if 0 <= i < len(self.files):
                del self.files[i]
        self._reload_file_tree()
        self.refresh_preview()

    def clear_files(self):
        if not self.files:
            return
        if not messagebox.askyesno(APP_NAME, "确定清空全部文件列表？"):
            return
        self.files.clear()
        self._reload_file_tree()
        self.refresh_preview()

    def move_up(self):
        idxs = self._selected_file_indices()
        if not idxs:
            return
        for i in idxs:
            if i <= 0:
                continue
            if i - 1 in idxs:
                continue
            self.files[i - 1], self.files[i] = self.files[i], self.files[i - 1]
        self._reload_file_tree()
        # 重新选中
        self.file_tree.selection_set([str(max(0, i - 1)) for i in idxs])
        self.refresh_preview()

    def move_down(self):
        idxs = self._selected_file_indices()
        if not idxs:
            return
        for i in reversed(idxs):
            if i >= len(self.files) - 1:
                continue
            if i + 1 in idxs:
                continue
            self.files[i + 1], self.files[i] = self.files[i], self.files[i + 1]
        self._reload_file_tree()
        self.file_tree.selection_set(
            [str(min(len(self.files) - 1, i + 1)) for i in idxs]
        )
        self.refresh_preview()

    def _reload_file_tree(self):
        self.file_tree.delete(*self.file_tree.get_children())
        for i, item in enumerate(self.files):
            self.file_tree.insert("", "end", iid=str(i), values=(item.original_name,))
        n = len(self.files)
        self.count_badge.configure(text=f"已选 {n} 个文件")
        if n:
            self.drop_hint.configure(
                text=f"列表中共 {n} 个文件 · 可继续拖入添加",
                text_color=COLOR_MUTED,
            )
        else:
            self.drop_hint.configure(
                text="将文件或文件夹拖到上方列表即可添加",
                text_color=COLOR_MUTED,
            )
        self._update_action_buttons()

    def _update_action_buttons(self):
        """根据列表与预览结果启用/禁用执行按钮。"""
        has_files = bool(self.files)
        ok_count = sum(1 for r in self.preview_rows if r.status == "ok") if self.preview_rows else 0
        # 有文件即可点；真正执行时再校验。无文件时禁用。
        state = "normal" if has_files and not self._busy else "disabled"
        label = "▶  执行重命名"
        if has_files and ok_count:
            label = f"▶  执行重命名（{ok_count}）"
        elif has_files:
            label = "▶  执行重命名"

        for btn in (getattr(self, "rename_btn", None), getattr(self, "rename_btn_top", None)):
            if btn is None:
                continue
            try:
                btn.configure(state=state, text=label)
                if has_files and ok_count:
                    btn.configure(
                        fg_color=COLOR_OK,
                        hover_color=("#15803D", "#16A34A"),
                        text_color=("#052E16", "#052E16"),
                    )
                elif has_files:
                    btn.configure(
                        fg_color=COLOR_WARN,
                        hover_color=("#B45309", "#D97706"),
                        text_color=("#1C1917", "#1C1917"),
                    )
                else:
                    btn.configure(
                        fg_color=("#E2E8F0", "#365314"),
                        hover_color=("#E2E8F0", "#365314"),
                        text_color=("#64748B", "#A3E635"),
                    )
            except Exception:
                pass

    # ----------------------------------------------------------- custom paste
    def paste_custom_names(self):
        try:
            text = self.clipboard_get()
        except Exception:
            messagebox.showwarning(APP_NAME, "剪贴板为空或无法读取。")
            return
        self.custom_text.delete("1.0", "end")
        self.custom_text.insert("1.0", text)
        self.schedule_preview()

    def clear_custom_names(self):
        self.custom_text.delete("1.0", "end")
        self.schedule_preview()

    # -------------------------------------------------------------- options
    def _int_or(self, var: ctk.StringVar, default: int) -> int:
        try:
            return int(var.get().strip())
        except Exception:
            return default

    def collect_options(self) -> RenameOptions:
        mode = RenameMode(self._mode.get())
        digits = max(0, self._int_or(self.digits_var, 2))
        start = self._int_or(self.start_var, 1)
        step = self._int_or(self.step_var, 1)
        if step == 0:
            step = 1

        custom = parse_custom_names(self.custom_text.get("1.0", "end"))
        if mode == RenameMode.SEQUENCE:
            prefix = self.prefix_var.get()
            suffix = self.suffix_var.get()
        elif mode == RenameMode.ADD_NUMBER:
            prefix = self.add_prefix_var.get()
            suffix = self.add_suffix_var.get()
        else:
            prefix = ""
            suffix = ""

        return RenameOptions(
            mode=mode,
            prefix=prefix,
            suffix=suffix,
            start=start,
            step=step,
            digits=digits,
            separator=self.sep_var.get(),
            number_position=NumberPosition(self._num_pos.get()),
            keep_extension=bool(self._keep_ext.get()),
            custom_names=custom,
        )

    # -------------------------------------------------------------- preview
    def schedule_preview(self):
        if self._preview_job is not None:
            try:
                self.after_cancel(self._preview_job)
            except Exception:
                pass
        self._preview_job = self.after(180, self.refresh_preview)

    def refresh_preview(self):
        self._preview_job = None
        options = self.collect_options()

        if options.mode == RenameMode.CUSTOM_PASTE:
            n = len(options.custom_names)
            need = len(self.files)
            if need:
                self.custom_hint.configure(
                    text=f"已粘贴 {n} 个名称 / 需要 {need} 个"
                    + ("  ✓" if n >= need else "  （名称数量不足）")
                )
            else:
                self.custom_hint.configure(text=f"已粘贴 {n} 个名称")

        self.preview_rows = generate_preview(self.files, options)
        self.preview_tree.delete(*self.preview_tree.get_children())

        ok = same = bad = 0
        for row in self.preview_rows:
            st = row.status
            if st == "ok":
                ok += 1
            elif st == "same":
                same += 1
            else:
                bad += 1
            label = STATUS_TEXT.get(st, st)
            if row.message and st != "ok":
                label = row.message
            self.preview_tree.insert(
                "",
                "end",
                values=(row.index, row.old_name, "→", row.new_name, label),
                tags=(st,),
            )

        if not self.files:
            self.preview_summary.configure(text="暂无文件")
            self.status_label.configure(
                text="拖入或添加文件 → 设置规则 → 预览 → 执行重命名（Ctrl+Enter）"
            )
        else:
            self.preview_summary.configure(
                text=f"可改 {ok} · 无变化 {same} · 异常 {bad}"
            )
            self.status_label.configure(
                text=f"预览已更新：共 {len(self.files)} 个文件，其中 {ok} 个可安全重命名。"
            )
        self._update_action_buttons()

    # --------------------------------------------------------------- rename
    def do_rename(self):
        if self._busy:
            return
        if not self.files:
            messagebox.showinfo(APP_NAME, "请先添加或拖入文件。")
            return

        self.refresh_preview()
        ok_rows = [r for r in self.preview_rows if r.status == "ok"]
        if not ok_rows:
            messagebox.showwarning(
                APP_NAME,
                "没有可执行的重命名项。\n请检查冲突、非法名称或自定义名称数量。",
            )
            self._update_action_buttons()
            return

        bad = [r for r in self.preview_rows if r.status not in ("ok", "same")]
        msg = f"即将重命名 {len(ok_rows)} 个文件。"
        if bad:
            msg += f"\n另有 {len(bad)} 个异常项将被跳过。"
        msg += "\n\n此操作不可自动撤销，是否继续？"
        if not messagebox.askyesno(APP_NAME, msg):
            return

        self._busy = True
        self._update_action_buttons()
        self.status_label.configure(text="正在执行重命名…")
        self.update_idletasks()

        try:
            result = apply_renames(self.preview_rows)
        finally:
            self._busy = False

        # 更新列表中的路径与显示名
        new_files: list[FileItem] = []
        for row in self.preview_rows:
            if row.status == "ok":
                final = row.old_path.with_name(row.new_name)
                if final.exists():
                    new_files.append(FileItem(path=final))
                elif row.old_path.exists():
                    new_files.append(FileItem(path=row.old_path))
            else:
                if row.old_path.exists():
                    new_files.append(FileItem(path=row.old_path))
        self.files = new_files
        self._reload_file_tree()
        self.refresh_preview()

        summary = (
            f"完成：成功 {result.success}，跳过 {result.skipped}，失败 {result.failed}"
        )
        self.status_label.configure(text=summary)
        if result.errors:
            detail = "\n".join(result.errors[:12])
            if len(result.errors) > 12:
                detail += f"\n… 另有 {len(result.errors) - 12} 条"
            messagebox.showwarning(APP_NAME, summary + "\n\n" + detail)
        else:
            messagebox.showinfo(APP_NAME, summary)


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
