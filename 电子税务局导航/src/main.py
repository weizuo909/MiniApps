# -*- coding: utf-8 -*-
"""
电子税务局导航 — 轻量版
预创建行 + 显示/隐藏切换，避免反复销毁控件导致卡顿。
"""

from __future__ import annotations

import sys
import webbrowser
from pathlib import Path

import customtkinter as ctk
from PIL import Image

from data import (
    ALL_LINKS,
    APP_NAME,
    APP_SUBTITLE,
    APP_VERSION,
    CATEGORY_LABELS,
    LinkItem,
    TIPS_TEXT,
    filter_links,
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

# (亮色, 暗色) — 跟随系统浅/深色
BG = ("#F1F5F9", "#0F1419")
PANEL = ("#FFFFFF", "#1A2332")
ROW = ("#FFFFFF", "#1E2A3A")
ROW_ALT = ("#F8FAFC", "#182230")
ROW_HOVER = ("#E2E8F0", "#2A3A4F")
ACCENT = ("#E11D48", "#E11D48")
ACCENT_H = ("#F43F5E", "#F43F5E")
TEXT = ("#0F172A", "#F1F5F9")
MUTED = ("#64748B", "#94A3B8")
DIM = ("#94A3B8", "#64748B")
BORDER = ("#E2E8F0", "#2D3A4D")
CHIP = ("#E2E8F0", "#243044")
CHIP_ON = ("#9F1239", "#9F1239")
WARN = ("#D97706", "#FBBF24")

FONT = "Microsoft YaHei UI"
ROW_H = 34
COLS = 2


class RowWidget:
    """单行入口（预创建，切换时只 grid_remove / grid）。"""

    __slots__ = ("item", "frame", "idx_lbl", "name_lbl", "url_lbl", "flag_lbl", "base_color")

    def __init__(self, parent: ctk.CTkFrame, item: LinkItem, app: "App"):
        self.item = item
        self.base_color = ROW_ALT if (item.index or 0) % 2 else ROW

        self.frame = ctk.CTkFrame(
            parent,
            fg_color=self.base_color,
            corner_radius=6,
            height=ROW_H,
            border_width=0,
        )
        self.frame.grid_propagate(False)
        self.frame.grid_columnconfigure(2, weight=1)

        idx = f"{item.index:02d}" if item.index is not None else "★"
        self.idx_lbl = ctk.CTkLabel(
            self.frame,
            text=idx,
            width=28,
            font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
            text_color=ACCENT if item.category != "national" else WARN,
        )
        self.idx_lbl.grid(row=0, column=0, padx=(8, 2), sticky="w")

        self.name_lbl = ctk.CTkLabel(
            self.frame,
            text=item.short,
            width=72,
            anchor="w",
            font=ctk.CTkFont(family=FONT, size=13, weight="bold"),
            text_color=TEXT,
        )
        self.name_lbl.grid(row=0, column=1, padx=(2, 6), sticky="w")

        host = item.host_hint
        if len(host) > 36:
            host = host[:34] + "…"
        self.url_lbl = ctk.CTkLabel(
            self.frame,
            text=host,
            anchor="w",
            font=ctk.CTkFont(family="Consolas", size=11),
            text_color=DIM,
        )
        self.url_lbl.grid(row=0, column=2, sticky="ew", padx=2)

        flag = item.flag
        self.flag_lbl = ctk.CTkLabel(
            self.frame,
            text=flag if flag else "",
            width=36,
            font=ctk.CTkFont(family=FONT, size=10),
            text_color=WARN if flag in ("端口", "单a", "双a") else MUTED,
        )
        self.flag_lbl.grid(row=0, column=3, padx=2)

        open_btn = ctk.CTkButton(
            self.frame,
            text="打开",
            width=48,
            height=24,
            corner_radius=4,
            font=ctk.CTkFont(family=FONT, size=12),
            fg_color=ACCENT,
            hover_color=ACCENT_H,
            text_color="#FFF",
            command=lambda: app.open_link(item),
        )
        open_btn.grid(row=0, column=4, padx=(4, 4))

        copy_btn = ctk.CTkButton(
            self.frame,
            text="复制",
            width=48,
            height=24,
            corner_radius=4,
            font=ctk.CTkFont(family=FONT, size=12),
            fg_color=CHIP,
            hover_color=BORDER,
            text_color=TEXT,
            command=lambda: app.copy_link(item),
        )
        copy_btn.grid(row=0, column=5, padx=(0, 8))

        def enter(_e=None):
            self.frame.configure(fg_color=ROW_HOVER)

        def leave(_e=None):
            self.frame.configure(fg_color=self.base_color)

        def click(_e=None):
            app.open_link(item)

        for w in (self.frame, self.idx_lbl, self.name_lbl, self.url_lbl, self.flag_lbl):
            w.bind("<Enter>", enter)
            w.bind("<Leave>", leave)
            w.bind("<Button-1>", click)
            w.bind("<Double-Button-1>", click)

    def show(self, row: int, col: int):
        self.frame.grid(row=row, column=col, sticky="ew", padx=3, pady=2)

    def hide(self):
        self.frame.grid_remove()


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} v{APP_VERSION}")
        self.geometry("920x640")
        self.minsize(760, 520)
        self.configure(fg_color=BG)

        try:
            if LOGO_ICO.exists():
                self.iconbitmap(str(LOGO_ICO))
        except Exception:
            pass

        ctk.set_appearance_mode("System")
        ctk.set_default_color_theme("blue")

        self._category = "all"
        self._search = ctk.StringVar(value="")
        self._status = ctk.StringVar(value="输入地区名即可筛选 · 单击打开")
        self._logo_image = None
        self._chip_buttons: dict[str, ctk.CTkButton] = {}
        self._search_job = None
        self._rows: list[RowWidget] = []
        self._section_labels: dict[str, ctk.CTkLabel] = {}
        self._tips_built = False

        self._build_ui()
        self._build_rows()  # 只建一次
        self._search.trace_add("write", self._on_search_changed)
        self.apply_filter()

        self.bind("<Control-f>", lambda e: self._focus_search())
        self.bind("<Escape>", lambda e: self._clear_search())
        self.after(80, self._focus_search)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        # 顶栏：标题 + 搜索一体
        top = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=0, height=56)
        top.pack(fill="x")
        top.pack_propagate(False)

        left = ctk.CTkFrame(top, fg_color="transparent")
        left.pack(side="left", padx=12, pady=8)

        if LOGO_PNG.exists():
            try:
                img = Image.open(LOGO_PNG)
                self._logo_image = ctk.CTkImage(light_image=img, dark_image=img, size=(32, 32))
                ctk.CTkLabel(left, image=self._logo_image, text="").pack(side="left", padx=(0, 8))
            except Exception:
                pass

        ctk.CTkLabel(
            left,
            text=APP_NAME,
            font=ctk.CTkFont(family=FONT, size=16, weight="bold"),
            text_color=TEXT,
        ).pack(side="left")
        ctk.CTkLabel(
            left,
            text=f"  {APP_SUBTITLE}",
            font=ctk.CTkFont(family=FONT, size=11),
            text_color=MUTED,
        ).pack(side="left")

        # 搜索框（主交互）
        self.search_entry = ctk.CTkEntry(
            top,
            textvariable=self._search,
            placeholder_text="模糊搜索：北京 / bj / 粤 / beijin…",
            width=320,
            height=32,
            border_width=1,
            border_color=BORDER,
            fg_color=ROW,
            text_color=TEXT,
            placeholder_text_color=DIM,
            font=ctk.CTkFont(family=FONT, size=13),
            corner_radius=8,
        )
        self.search_entry.pack(side="right", padx=(8, 12), pady=12)

        ctk.CTkButton(
            top,
            text="×",
            width=32,
            height=32,
            corner_radius=8,
            fg_color=CHIP,
            hover_color=BORDER,
            text_color=MUTED,
            font=ctk.CTkFont(size=16),
            command=self._clear_search,
        ).pack(side="right", pady=12)

        # 分类条
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", padx=10, pady=(8, 4))

        for key in ("all", "national", "province", "city", "tips"):
            btn = ctk.CTkButton(
                bar,
                text=CATEGORY_LABELS[key],
                width=64,
                height=28,
                corner_radius=6,
                font=ctk.CTkFont(family=FONT, size=12),
                fg_color=CHIP_ON if key == "all" else CHIP,
                hover_color=ACCENT_H,
                text_color=TEXT,
                command=lambda k=key: self.set_category(k),
            )
            btn.pack(side="left", padx=(0, 6))
            self._chip_buttons[key] = btn

        ctk.CTkLabel(
            bar,
            textvariable=self._status,
            font=ctk.CTkFont(family=FONT, size=11),
            text_color=MUTED,
            anchor="e",
        ).pack(side="right", padx=4)

        # 内容区
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=8, pady=(2, 8))

        self.scroll = ctk.CTkScrollableFrame(
            self.body,
            fg_color="transparent",
            scrollbar_button_color=BORDER,
            scrollbar_button_hover_color=ACCENT,
        )
        self.scroll.pack(fill="both", expand=True)
        for c in range(COLS):
            self.scroll.grid_columnconfigure(c, weight=1, uniform="c")

        # 说明页（懒构建一次）
        self.tips_box = ctk.CTkFrame(self.body, fg_color=PANEL, corner_radius=8)

    def _build_rows(self):
        """预创建全部分组标题与行，后续只显隐。"""
        # 分组标题
        for key, title, color in (
            ("national", "全国入口", WARN),
            ("province", "省级（31）", "#38BDF8"),
            ("city", "计划单列市（5）", "#A78BFA"),
        ):
            lab = ctk.CTkLabel(
                self.scroll,
                text=title,
                font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
                text_color=color,
                anchor="w",
            )
            self._section_labels[key] = lab

        for item in ALL_LINKS:
            self._rows.append(RowWidget(self.scroll, item, self))

        # 空状态
        self._empty = ctk.CTkLabel(
            self.scroll,
            text="无匹配 · 试试拼音缩写或简称",
            font=ctk.CTkFont(family=FONT, size=13),
            text_color=MUTED,
        )

    def _ensure_tips(self):
        if self._tips_built:
            return
        self._tips_built = True
        ctk.CTkLabel(
            self.tips_box,
            text="使用说明",
            font=ctk.CTkFont(family=FONT, size=14, weight="bold"),
            text_color=TEXT,
            anchor="w",
        ).pack(anchor="w", padx=16, pady=(14, 6))
        tb = ctk.CTkTextbox(
            self.tips_box,
            height=280,
            fg_color=ROW,
            text_color=TEXT,
            font=ctk.CTkFont(family=FONT, size=12),
            border_width=0,
            wrap="word",
            activate_scrollbars=True,
        )
        tb.pack(fill="both", expand=True, padx=16, pady=(0, 10))
        tb.insert("1.0", TIPS_TEXT)
        tb.configure(state="disabled")

        btns = ctk.CTkFrame(self.tips_box, fg_color="transparent")
        btns.pack(fill="x", padx=16, pady=(0, 14))
        ctk.CTkButton(
            btns,
            text="总局官网",
            width=100,
            height=30,
            fg_color=ACCENT,
            hover_color=ACCENT_H,
            font=ctk.CTkFont(family=FONT, size=12),
            command=lambda: webbrowser.open("https://www.chinatax.gov.cn"),
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            btns,
            text="自然人税局",
            width=100,
            height=30,
            fg_color=CHIP,
            hover_color=BORDER,
            font=ctk.CTkFont(family=FONT, size=12),
            command=lambda: webbrowser.open("https://etax.chinatax.gov.cn"),
        ).pack(side="left")

    # -------------------------------------------------------------- filter
    def set_category(self, key: str):
        if self._category == key:
            return
        self._category = key
        for k, btn in self._chip_buttons.items():
            btn.configure(fg_color=CHIP_ON if k == key else CHIP)
        self.apply_filter()

    def _on_search_changed(self, *_args):
        if self._search_job is not None:
            try:
                self.after_cancel(self._search_job)
            except Exception:
                pass
        # 稍长 debounce，输入更顺
        self._search_job = self.after(80, self.apply_filter)

    def _focus_search(self):
        if self._category == "tips":
            self.set_category("all")
        self.search_entry.focus_set()
        try:
            self.search_entry.select_range(0, "end")
        except Exception:
            pass

    def _clear_search(self):
        if self._search.get():
            self._search.set("")
        else:
            self.apply_filter()

    def apply_filter(self):
        self._search_job = None
        q = self._search.get()

        if self._category == "tips":
            self.scroll.pack_forget()
            self._ensure_tips()
            self.tips_box.pack(fill="both", expand=True)
            self._status.set("使用说明")
            return

        self.tips_box.pack_forget()
        self.scroll.pack(fill="both", expand=True)

        # 隐藏全部
        for lab in self._section_labels.values():
            lab.grid_remove()
        for rw in self._rows:
            rw.hide()
        self._empty.grid_remove()

        items = filter_links(q, self._category)
        if not items:
            self._empty.grid(row=0, column=0, columnspan=COLS, pady=40)
            self._status.set("0 条结果")
            return

        show_set = set(id(it) for it in items)
        # 保持 ALL_LINKS 顺序时分组；有搜索词时按相关度顺序
        ordered = items if q.strip() else [it for it in ALL_LINKS if id(it) in show_set]

        row_i = 0
        col_i = 0
        last_cat = None
        show_sections = (self._category == "all" and not q.strip())

        # map item -> row widget
        row_map = {id(rw.item): rw for rw in self._rows}

        for item in ordered:
            if show_sections and item.category != last_cat:
                if col_i != 0:
                    row_i += 1
                    col_i = 0
                last_cat = item.category
                lab = self._section_labels.get(item.category)
                if lab is not None:
                    lab.grid(row=row_i, column=0, columnspan=COLS, sticky="ew", padx=4, pady=(8 if row_i else 2, 2))
                    row_i += 1
                    col_i = 0

            rw = row_map.get(id(item))
            if rw is None:
                continue
            rw.show(row_i, col_i)
            col_i += 1
            if col_i >= COLS:
                col_i = 0
                row_i += 1

        cat = CATEGORY_LABELS.get(self._category, "")
        mode = "模糊" if q.strip() else "全部"
        self._status.set(f"{len(items)} 条 · {cat} · {mode}")

    # -------------------------------------------------------------- actions
    def open_link(self, item: LinkItem):
        try:
            webbrowser.open(item.url)
            self._status.set(f"已打开 {item.short}")
        except Exception as e:
            self._status.set(f"打开失败：{e}")

    def copy_link(self, item: LinkItem):
        try:
            self.clipboard_clear()
            self.clipboard_append(item.url)
            self.update_idletasks()
            self._status.set(f"已复制 {item.short}")
        except Exception as e:
            self._status.set(f"复制失败：{e}")


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
