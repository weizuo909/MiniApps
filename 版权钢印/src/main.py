# -*- coding: utf-8 -*-
"""
版权钢印 — 一键给 MiniApps 目录下所有程序打上淡淡页面水印。
文案默认：版权所有 © weizuo909
"""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image

from launcher import is_launcher_mode, run_launcher_safe
from stamp_engine import (
    ANGLE_PRESETS,
    DEFAULT_ANGLE,
    DEFAULT_DENSITY,
    DEFAULT_FONT_FAMILY,
    DEFAULT_FONT_SIZE,
    DEFAULT_OPACITY,
    DEFAULT_TEXT,
    DENSITY_PRESETS,
    angle_from_preset,
    angle_preset_label,
    can_stamp_now,
    density_from_preset,
    density_preset_label,
    inject_all_sources,
    normalize_density,
    scan_apps,
    stamp_all,
    stamp_one,
    unstamp_all,
    unstamp_one,
)


APP_NAME = "版权钢印"
APP_VERSION = "1.0.1"


def resource_path(*parts: str) -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base = Path(sys._MEIPASS)
    else:
        base = Path(__file__).resolve().parent
    return base.joinpath(*parts)


ASSETS = resource_path("assets")
LOGO_PNG = ASSETS / "logo.png"
LOGO_ICO = ASSETS / "logo.ico"

# (亮色, 暗色) — CustomTkinter 随系统主题自动取色，保证底色/字体对比度
COLOR_BG = ("#F1F5F9", "#0B1220")
COLOR_CARD = ("#FFFFFF", "#111827")
COLOR_CARD2 = ("#F8FAFC", "#1F2937")
COLOR_ACCENT = ("#D97706", "#F59E0B")
COLOR_ACCENT2 = ("#F59E0B", "#FBBF24")
COLOR_OK = ("#16A34A", "#22C55E")
COLOR_WARN = ("#D97706", "#F59E0B")
COLOR_DANGER = ("#DC2626", "#EF4444")
COLOR_TEXT = ("#0F172A", "#F8FAFC")
COLOR_MUTED = ("#64748B", "#94A3B8")
COLOR_BORDER = ("#E2E8F0", "#334155")
COLOR_INPUT = ("#FFFFFF", "#0F172A")
COLOR_ON_ACCENT = ("#111827", "#111827")

FONT = "Microsoft YaHei UI"


def default_scan_root() -> Path:
    """打包后在 MiniApps/版权钢印/ 下，源码在 版权钢印/src/。"""
    if getattr(sys, "frozen", False):
        # .../MiniApps/版权钢印/版权钢印.exe  或  .../MiniApps/版权钢印.exe
        here = Path(sys.executable).resolve().parent
        if here.name == "版权钢印" and here.parent.is_dir():
            return here.parent
        return here
    # 开发：.../MiniApps/版权钢印/src/main.py -> MiniApps
    return Path(__file__).resolve().parents[2]


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME}  v{APP_VERSION}")
        self.geometry("980x780")
        self.minsize(880, 680)
        self.configure(fg_color=COLOR_BG)

        if LOGO_ICO.is_file():
            try:
                self.iconbitmap(str(LOGO_ICO))
            except Exception:
                pass

        self._root_var = ctk.StringVar(value=str(default_scan_root()))
        self._text_var = ctk.StringVar(value=DEFAULT_TEXT)
        self._opacity_var = ctk.DoubleVar(value=DEFAULT_OPACITY)
        self._angle_var = ctk.DoubleVar(value=DEFAULT_ANGLE)
        self._font_var = ctk.IntVar(value=DEFAULT_FONT_SIZE)
        self._font_family_var = ctk.StringVar(value=DEFAULT_FONT_FAMILY)
        self._angle_preset_var = ctk.StringVar(value=angle_preset_label(DEFAULT_ANGLE))
        self._density_var = ctk.StringVar(value=DEFAULT_DENSITY)
        self._density_preset_var = ctk.StringVar(value=density_preset_label(DEFAULT_DENSITY))
        self._busy = False
        self._targets = []

        self._build_ui()
        self.after(200, self.refresh_list)

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # 顶栏
        header = ctk.CTkFrame(self, fg_color=COLOR_CARD, corner_radius=12)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        header.grid_columnconfigure(1, weight=1)

        if LOGO_PNG.is_file():
            try:
                img = Image.open(LOGO_PNG)
                self._logo = ctk.CTkImage(light_image=img, dark_image=img, size=(40, 40))
                ctk.CTkLabel(header, image=self._logo, text="").grid(
                    row=0, column=0, rowspan=2, padx=(14, 10), pady=12
                )
            except Exception:
                pass

        ctk.CTkLabel(
            header,
            text=APP_NAME,
            font=(FONT, 22, "bold"),
            text_color=COLOR_TEXT,
        ).grid(row=0, column=1, sticky="w", pady=(12, 0))
        ctk.CTkLabel(
            header,
            text="打开即见 · 微软雅黑 · 方向/密度/透明度可调 · 仔细看才见",
            font=(FONT, 13),
            text_color=COLOR_MUTED,
        ).grid(row=1, column=1, sticky="w", pady=(0, 12))

        # 配置区
        cfg = ctk.CTkFrame(self, fg_color=COLOR_CARD, corner_radius=12)
        cfg.grid(row=1, column=0, sticky="ew", padx=16, pady=8)
        cfg.grid_columnconfigure(1, weight=1)

        r = 0
        ctk.CTkLabel(cfg, text="扫描目录", font=(FONT, 13), text_color=COLOR_MUTED).grid(
            row=r, column=0, sticky="w", padx=14, pady=(14, 6)
        )
        path_row = ctk.CTkFrame(cfg, fg_color="transparent")
        path_row.grid(row=r, column=1, sticky="ew", padx=(0, 14), pady=(14, 6))
        path_row.grid_columnconfigure(0, weight=1)
        ctk.CTkEntry(
            path_row,
            textvariable=self._root_var,
            font=(FONT, 13),
            fg_color=COLOR_INPUT,
            border_color=COLOR_BORDER,
        ).grid(row=0, column=0, sticky="ew")
        ctk.CTkButton(
            path_row,
            text="浏览",
            width=72,
            fg_color=COLOR_CARD2,
            hover_color=COLOR_BORDER,
            command=self._browse_root,
        ).grid(row=0, column=1, padx=(8, 0))

        r = 1
        ctk.CTkLabel(cfg, text="水印文案", font=(FONT, 13), text_color=COLOR_MUTED).grid(
            row=r, column=0, sticky="w", padx=14, pady=6
        )
        ctk.CTkEntry(
            cfg,
            textvariable=self._text_var,
            font=(FONT, 13),
            fg_color=COLOR_INPUT,
            border_color=COLOR_BORDER,
        ).grid(row=r, column=1, sticky="ew", padx=(0, 14), pady=6)

        r = 2
        # 字号 + 透明度
        opts = ctk.CTkFrame(cfg, fg_color="transparent")
        opts.grid(row=r, column=0, columnspan=2, sticky="ew", padx=14, pady=(4, 4))
        opts.grid_columnconfigure(1, weight=1)
        opts.grid_columnconfigure(4, weight=1)

        ctk.CTkLabel(opts, text="字号", font=(FONT, 12), text_color=COLOR_MUTED).grid(
            row=0, column=0, sticky="w"
        )
        ctk.CTkSlider(
            opts,
            from_=14,
            to=72,
            number_of_steps=58,
            variable=self._font_var,
            progress_color=COLOR_ACCENT,
            button_color=COLOR_ACCENT2,
            command=self._on_font_slide,
        ).grid(row=0, column=1, sticky="ew", padx=8)
        self._font_lbl = ctk.CTkLabel(
            opts,
            text=f"{DEFAULT_FONT_SIZE}px",
            font=(FONT, 12),
            text_color=COLOR_TEXT,
            width=48,
        )
        self._font_lbl.grid(row=0, column=2, sticky="w")

        ctk.CTkLabel(opts, text="透明度", font=(FONT, 12), text_color=COLOR_MUTED).grid(
            row=0, column=3, sticky="w", padx=(18, 0)
        )
        ctk.CTkSlider(
            opts,
            from_=0.04,
            to=0.55,
            number_of_steps=51,
            variable=self._opacity_var,
            progress_color=COLOR_ACCENT,
            button_color=COLOR_ACCENT2,
            command=self._on_opacity_slide,
        ).grid(row=0, column=4, sticky="ew", padx=8)
        self._opacity_lbl = ctk.CTkLabel(
            opts,
            text=f"{int(DEFAULT_OPACITY * 100)}%",
            font=(FONT, 12),
            text_color=COLOR_TEXT,
            width=44,
        )
        self._opacity_lbl.grid(row=0, column=5, sticky="w")

        r = 3
        # 方向固定预设
        dir_row = ctk.CTkFrame(cfg, fg_color="transparent")
        dir_row.grid(row=r, column=0, columnspan=2, sticky="ew", padx=14, pady=(2, 4))
        dir_row.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(dir_row, text="方向", font=(FONT, 12), text_color=COLOR_MUTED).grid(
            row=0, column=0, sticky="w"
        )
        preset_names = [name for name, _ in ANGLE_PRESETS]
        self._angle_seg = ctk.CTkSegmentedButton(
            dir_row,
            values=preset_names,
            variable=self._angle_preset_var,
            command=self._on_angle_preset,
            font=(FONT, 12),
            fg_color=COLOR_INPUT,
            selected_color=COLOR_ACCENT,
            selected_hover_color="#D97706",
            unselected_color=COLOR_CARD2,
            unselected_hover_color=COLOR_BORDER,
            text_color=COLOR_TEXT,
            text_color_disabled=COLOR_MUTED,
        )
        self._angle_seg.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        self._angle_seg.set(angle_preset_label(DEFAULT_ANGLE))
        self._angle_hint = ctk.CTkLabel(
            dir_row,
            text=f"{DEFAULT_ANGLE:.0f}° · {DEFAULT_FONT_FAMILY}",
            font=(FONT, 11),
            text_color=COLOR_MUTED,
            width=140,
        )
        self._angle_hint.grid(row=0, column=2, sticky="e", padx=(10, 0))

        r = 4
        # 密度：稀疏 / 适中 / 稠密（弹幕式交错）
        dens_row = ctk.CTkFrame(cfg, fg_color="transparent")
        dens_row.grid(row=r, column=0, columnspan=2, sticky="ew", padx=14, pady=(2, 4))
        dens_row.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(dens_row, text="密度", font=(FONT, 12), text_color=COLOR_MUTED).grid(
            row=0, column=0, sticky="w"
        )
        dens_names = [name for name, _ in DENSITY_PRESETS]
        self._density_seg = ctk.CTkSegmentedButton(
            dens_row,
            values=dens_names,
            variable=self._density_preset_var,
            command=self._on_density_preset,
            font=(FONT, 12),
            fg_color=COLOR_INPUT,
            selected_color=COLOR_ACCENT,
            selected_hover_color="#D97706",
            unselected_color=COLOR_CARD2,
            unselected_hover_color=COLOR_BORDER,
            text_color=COLOR_TEXT,
            text_color_disabled=COLOR_MUTED,
        )
        self._density_seg.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        self._density_seg.set(density_preset_label(DEFAULT_DENSITY))
        self._density_hint = ctk.CTkLabel(
            dens_row,
            text="对角 1～2 处",
            font=(FONT, 11),
            text_color=COLOR_MUTED,
            width=140,
        )
        self._density_hint.grid(row=0, column=2, sticky="e", padx=(10, 0))

        r = 5
        tip = ctk.CTkLabel(
            cfg,
            text="提示：稠密=B站弹幕式满屏多条（可微变角度）。改完参数后请重新钢印写入各程序。",
            font=(FONT, 11),
            text_color=COLOR_MUTED,
            anchor="w",
        )
        tip.grid(row=r, column=0, columnspan=2, sticky="ew", padx=14, pady=(2, 10))

        # 列表（占满剩余空间，不再放效果预览）
        body = ctk.CTkFrame(self, fg_color=COLOR_CARD, corner_radius=12)
        body.grid(row=2, column=0, sticky="nsew", padx=16, pady=8)
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(1, weight=1)

        list_hdr = ctk.CTkFrame(body, fg_color="transparent")
        list_hdr.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 4))
        list_hdr.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            list_hdr,
            text="程序列表",
            font=(FONT, 15, "bold"),
            text_color=COLOR_TEXT,
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkButton(
            list_hdr,
            text="刷新",
            width=72,
            fg_color=COLOR_CARD2,
            hover_color=COLOR_BORDER,
            command=self.refresh_list,
        ).grid(row=0, column=1)

        self._list_frame = ctk.CTkScrollableFrame(body, fg_color=COLOR_BG, corner_radius=8)
        self._list_frame.grid(row=1, column=0, sticky="nsew", padx=12, pady=(4, 12))
        self._list_frame.grid_columnconfigure(0, weight=1)

        # 底部操作
        foot = ctk.CTkFrame(self, fg_color="transparent")
        foot.grid(row=3, column=0, sticky="ew", padx=16, pady=(4, 16))
        foot.grid_columnconfigure(0, weight=1)

        self._status = ctk.CTkLabel(
            foot,
            text="就绪",
            font=(FONT, 12),
            text_color=COLOR_MUTED,
            anchor="w",
        )
        self._status.grid(row=0, column=0, sticky="ew", pady=(0, 8))

        btn_row = ctk.CTkFrame(foot, fg_color="transparent")
        btn_row.grid(row=1, column=0, sticky="ew")

        ctk.CTkButton(
            btn_row,
            text="一键钢印全部",
            font=(FONT, 14, "bold"),
            fg_color=COLOR_ACCENT,
            hover_color="#D97706",
            text_color="#111827",
            height=40,
            width=150,
            command=self._on_stamp_all,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btn_row,
            text="一键还原",
            font=(FONT, 13),
            fg_color=COLOR_CARD2,
            hover_color=COLOR_BORDER,
            height=40,
            width=110,
            command=self._on_unstamp_all,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btn_row,
            text="注入源码水印",
            font=(FONT, 13),
            fg_color=COLOR_CARD2,
            hover_color=COLOR_BORDER,
            height=40,
            width=130,
            command=self._on_inject_sources,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkLabel(
            btn_row,
            text="钢印=包装启动器，启动后叠半透明水印；注入源码=重打包后进程内水印",
            font=(FONT, 11),
            text_color=COLOR_MUTED,
        ).pack(side="left", padx=10)

        ok, reason = can_stamp_now()
        if not ok:
            self._set_status(reason, warn=True)

    def _browse_root(self) -> None:
        path = filedialog.askdirectory(initialdir=self._root_var.get() or str(default_scan_root()))
        if path:
            self._root_var.set(path)
            self.refresh_list()

    def _set_status(self, text: str, warn: bool = False) -> None:
        self._status.configure(text=text, text_color=COLOR_WARN if warn else COLOR_MUTED)

    def _on_font_slide(self, value=None) -> None:
        try:
            size = int(round(float(value if value is not None else self._font_var.get())))
        except Exception:
            size = DEFAULT_FONT_SIZE
        self._font_lbl.configure(text=f"{size}px")

    def _on_opacity_slide(self, value=None) -> None:
        try:
            op = float(value if value is not None else self._opacity_var.get())
        except Exception:
            op = DEFAULT_OPACITY
        self._opacity_lbl.configure(text=f"{int(round(op * 100))}%")

    def _on_angle_preset(self, label: str) -> None:
        deg = angle_from_preset(label)
        self._angle_var.set(deg)
        fam = self._font_family_var.get() or DEFAULT_FONT_FAMILY
        self._angle_hint.configure(text=f"{deg:.0f}° · {fam}")

    def _density_hint_text(self, dens: str) -> str:
        key = normalize_density(dens)
        return {
            "sparse": "对角 1～2 处",
            "medium": "弹幕适中多条",
            "dense": "满屏弹幕铺满",
        }.get(key, "对角 1～2 处")

    def _on_density_preset(self, label: str) -> None:
        dens = density_from_preset(label)
        self._density_var.set(dens)
        self._density_hint.configure(text=self._density_hint_text(dens))

    def _params(self) -> dict:
        try:
            font_size = int(round(float(self._font_var.get())))
        except Exception:
            font_size = DEFAULT_FONT_SIZE
        font_size = max(14, min(72, font_size))
        try:
            opacity = float(self._opacity_var.get())
        except Exception:
            opacity = DEFAULT_OPACITY
        opacity = max(0.04, min(0.55, opacity))
        try:
            angle = float(self._angle_var.get())
        except Exception:
            angle = DEFAULT_ANGLE
        dens = normalize_density(self._density_var.get() or DEFAULT_DENSITY)
        return dict(
            text=self._text_var.get().strip() or DEFAULT_TEXT,
            opacity=opacity,
            angle=angle,
            font_size=font_size,
            font_family=(self._font_family_var.get() or DEFAULT_FONT_FAMILY).strip()
            or DEFAULT_FONT_FAMILY,
            density=dens,
        )

    def refresh_list(self) -> None:
        root = Path(self._root_var.get().strip() or ".")
        try:
            self._targets = scan_apps(root)
        except Exception as e:
            self._targets = []
            self._set_status(f"扫描失败：{e}", warn=True)
            return

        for w in self._list_frame.winfo_children():
            w.destroy()

        if not self._targets:
            ctk.CTkLabel(
                self._list_frame,
                text="未找到可钢印程序。\n请把各工具放在独立文件夹中（含 .exe），或把 .exe 放在扫描目录根下。",
                font=(FONT, 13),
                text_color=COLOR_MUTED,
                justify="left",
            ).grid(row=0, column=0, sticky="w", padx=8, pady=16)
            self._set_status("未找到程序")
            return

        # 表头
        head = ctk.CTkFrame(self._list_frame, fg_color=COLOR_CARD2, corner_radius=6, height=32)
        head.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        head.grid_columnconfigure(1, weight=1)
        for col, (txt, w) in enumerate(
            [("状态", 70), ("程序", 1), ("路径", 1), ("源码", 50), ("操作", 160)]
        ):
            sticky = "w" if col else "w"
            ctk.CTkLabel(head, text=txt, font=(FONT, 12, "bold"), text_color=COLOR_MUTED, width=w if col != 1 and col != 2 else 0).grid(
                row=0, column=col, sticky=sticky, padx=10, pady=6
            )
            if col in (1, 2):
                head.grid_columnconfigure(col, weight=1)

        for i, t in enumerate(self._targets):
            row = ctk.CTkFrame(self._list_frame, fg_color=COLOR_CARD if i % 2 == 0 else COLOR_CARD2, corner_radius=6)
            row.grid(row=i + 1, column=0, sticky="ew", pady=2)
            row.grid_columnconfigure(1, weight=1)
            row.grid_columnconfigure(2, weight=1)

            st_color = COLOR_OK if t.stamped else COLOR_MUTED
            ctk.CTkLabel(row, text=t.status, font=(FONT, 12, "bold"), text_color=st_color, width=70).grid(
                row=0, column=0, padx=10, pady=8, sticky="w"
            )
            ctk.CTkLabel(row, text=t.name, font=(FONT, 13), text_color=COLOR_TEXT, anchor="w").grid(
                row=0, column=1, padx=6, pady=8, sticky="w"
            )
            ctk.CTkLabel(
                row,
                text=str(t.exe_path),
                font=(FONT, 11),
                text_color=COLOR_MUTED,
                anchor="w",
            ).grid(row=0, column=2, padx=6, pady=8, sticky="ew")
            ctk.CTkLabel(
                row,
                text="有" if t.has_source else "—",
                font=(FONT, 12),
                text_color=COLOR_OK if t.has_source else COLOR_MUTED,
                width=40,
            ).grid(row=0, column=3, padx=6, pady=8)

            ops = ctk.CTkFrame(row, fg_color="transparent")
            ops.grid(row=0, column=4, padx=8, pady=4)
            ctk.CTkButton(
                ops,
                text="钢印",
                width=56,
                height=28,
                fg_color=COLOR_ACCENT,
                hover_color="#D97706",
                text_color="#111827",
                font=(FONT, 12),
                command=lambda tt=t: self._on_stamp_one(tt),
            ).pack(side="left", padx=2)
            ctk.CTkButton(
                ops,
                text="还原",
                width=56,
                height=28,
                fg_color=COLOR_CARD,
                hover_color=COLOR_BORDER,
                border_width=1,
                border_color=COLOR_BORDER,
                font=(FONT, 12),
                command=lambda tt=t: self._on_unstamp_one(tt),
            ).pack(side="left", padx=2)

        stamped_n = sum(1 for t in self._targets if t.stamped)
        self._set_status(f"共 {len(self._targets)} 个程序，已钢印 {stamped_n} 个")

    def _run_bg(self, work, done_msg: str = "完成") -> None:
        if self._busy:
            messagebox.showinfo(APP_NAME, "正在处理，请稍候…")
            return
        self._busy = True
        self._set_status("处理中…")

        def job():
            try:
                result = work()
                err = None
            except Exception as e:
                result = None
                err = e

            def finish():
                self._busy = False
                if err:
                    self._set_status(f"失败：{err}", warn=True)
                    messagebox.showerror(APP_NAME, str(err))
                else:
                    self._show_results(result, done_msg)
                self.refresh_list()

            self.after(0, finish)

        threading.Thread(target=job, daemon=True).start()

    def _show_results(self, results, title: str) -> None:
        if results is None:
            self._set_status(title)
            return
        if not isinstance(results, list):
            results = [results]
        ok_n = sum(1 for r in results if r.ok)
        lines = [f"{'✓' if r.ok else '✗'} {r.target.name}: {r.message}" for r in results]
        summary = f"{title}：成功 {ok_n}/{len(results)}"
        self._set_status(summary, warn=ok_n < len(results))
        if len(lines) <= 12:
            messagebox.showinfo(APP_NAME, summary + "\n\n" + "\n".join(lines))
        else:
            messagebox.showinfo(APP_NAME, summary + "\n\n" + "\n".join(lines[:12]) + f"\n… 等共 {len(lines)} 项")

    def _on_stamp_all(self) -> None:
        ok, reason = can_stamp_now()
        if not ok:
            messagebox.showwarning(APP_NAME, reason)
            return
        root = Path(self._root_var.get().strip())
        params = self._params()
        if not messagebox.askyesno(
            APP_NAME,
            f"将为目录下所有程序打上钢印：\n{root}\n\n"
            f"水印：{params['text']}\n"
            f"字体：{params['font_family']}  {params['font_size']}px\n"
            f"方向：{angle_preset_label(params['angle'])}（{params['angle']:.0f}°）\n"
            f"密度：{density_preset_label(params['density'])}\n"
            f"透明度：{int(round(params['opacity'] * 100))}%\n\n"
            "原理：原 exe 改名为 .zhcore.exe，用启动器替换入口，\n"
            "启动时自动叠加半透明页面水印。\n\n是否继续？",
        ):
            return
        self._run_bg(lambda: stamp_all(root, **params), "一键钢印完成")

    def _on_unstamp_all(self) -> None:
        root = Path(self._root_var.get().strip())
        if not messagebox.askyesno(APP_NAME, f"还原目录下全部钢印？\n{root}"):
            return
        self._run_bg(lambda: unstamp_all(root), "一键还原完成")

    def _on_inject_sources(self) -> None:
        root = Path(self._root_var.get().strip())
        text = self._params()["text"]
        if not messagebox.askyesno(
            APP_NAME,
            "将向各程序 src/main.py 注入进程内页面水印模块。\n"
            "注入后需重新打包 exe 才会在发行版中生效。\n\n是否继续？",
        ):
            return
        self._run_bg(lambda: inject_all_sources(root, text=text), "源码注入完成")

    def _on_stamp_one(self, target) -> None:
        ok, reason = can_stamp_now()
        if not ok:
            messagebox.showwarning(APP_NAME, reason)
            return
        params = self._params()
        self._run_bg(lambda: stamp_one(target, **params), f"钢印 {target.name}")

    def _on_unstamp_one(self, target) -> None:
        self._run_bg(lambda: unstamp_one(target), f"还原 {target.name}")


# 启动授权密码（仅保护本管理台；钢印运行时/启动器不受影响）


def ask_startup_password() -> bool:
    """启动前校验授权密码；正确返回 True，取消/关闭返回 False。"""
    password = os.environ.get("ZHSTAMP_STARTUP_PASSWORD", "").strip()
    if not password:
        messagebox.showerror(APP_NAME, "请先设置 ZHSTAMP_STARTUP_PASSWORD 环境变量。")
        return False
    ok_holder = {"ok": False}

    dlg = ctk.CTk()
    dlg.title(f"{APP_NAME} · 授权验证")
    dlg.geometry("420x260")
    dlg.resizable(False, False)
    dlg.configure(fg_color=COLOR_BG)
    dlg.attributes("-topmost", True)

    if LOGO_ICO.is_file():
        try:
            dlg.iconbitmap(str(LOGO_ICO))
        except Exception:
            pass

    # 居中
    try:
        dlg.update_idletasks()
        sw = dlg.winfo_screenwidth()
        sh = dlg.winfo_screenheight()
        x = max(0, (sw - 420) // 2)
        y = max(0, (sh - 260) // 3)
        dlg.geometry(f"420x260+{x}+{y}")
    except Exception:
        pass

    card = ctk.CTkFrame(dlg, fg_color=COLOR_CARD, corner_radius=14)
    card.pack(fill="both", expand=True, padx=18, pady=18)

    ctk.CTkLabel(
        card,
        text="版权钢印 · 启动授权",
        font=(FONT, 18, "bold"),
        text_color=COLOR_TEXT,
    ).pack(pady=(22, 4))
    ctk.CTkLabel(
        card,
        text="请输入授权密码后进入管理台",
        font=(FONT, 12),
        text_color=COLOR_MUTED,
    ).pack(pady=(0, 14))

    pwd_var = ctk.StringVar()
    entry = ctk.CTkEntry(
        card,
        textvariable=pwd_var,
        show="●",
        width=280,
        height=38,
        font=(FONT, 14),
        fg_color=COLOR_INPUT,
        border_color=COLOR_BORDER,
        text_color=COLOR_TEXT,
        placeholder_text="授权密码",
    )
    entry.pack(pady=(0, 8))

    tip = ctk.CTkLabel(card, text="", font=(FONT, 12), text_color=COLOR_DANGER)
    tip.pack(pady=(0, 8))

    def on_ok(_event=None):
        if (pwd_var.get() or "").strip() == password:
            ok_holder["ok"] = True
            dlg.destroy()
        else:
            tip.configure(text="密码错误，请重试")
            entry.select_range(0, "end")
            entry.focus_set()

    def on_cancel():
        ok_holder["ok"] = False
        dlg.destroy()

    btn_row = ctk.CTkFrame(card, fg_color="transparent")
    btn_row.pack(pady=(4, 16))
    ctk.CTkButton(
        btn_row,
        text="进入",
        width=110,
        height=34,
        font=(FONT, 13, "bold"),
        fg_color=COLOR_ACCENT,
        hover_color=COLOR_ACCENT2,
        text_color="#111827",
        command=on_ok,
    ).pack(side="left", padx=8)
    ctk.CTkButton(
        btn_row,
        text="取消",
        width=110,
        height=34,
        font=(FONT, 13),
        fg_color=COLOR_CARD2,
        hover_color=COLOR_BORDER,
        text_color=COLOR_TEXT,
        command=on_cancel,
    ).pack(side="left", padx=8)

    entry.bind("<Return>", on_ok)
    dlg.protocol("WM_DELETE_WINDOW", on_cancel)
    entry.focus_set()
    dlg.mainloop()
    return bool(ok_holder["ok"])


def main() -> int:
    # 启动器模式：被复制为各程序入口时
    if is_launcher_mode():
        return run_launcher_safe()

    ctk.set_appearance_mode("System")
    ctk.set_default_color_theme("blue")

    if not ask_startup_password():
        return 1

    app = App()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
