# -*- coding: utf-8 -*-
"""
Windows更新卫士 — 主界面
全面禁止 Windows 10/11 系统更新与更新提醒，带实时守护。
"""

from __future__ import annotations

import os
import sys
import threading
import ctypes
from datetime import datetime
from pathlib import Path
from tkinter import messagebox

import customtkinter as ctk
from PIL import Image

import blocker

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

# (亮色, 暗色) — 跟随系统浅/深色，保证底色与字体对比清晰
COLOR_BG = ("#F1F5F9", "#0B1220")
COLOR_CARD = ("#FFFFFF", "#111827")
COLOR_CARD2 = ("#F8FAFC", "#1F2937")
COLOR_ACCENT = ("#0284C7", "#0EA5E9")
COLOR_OK = ("#16A34A", "#22C55E")
COLOR_WARN = ("#D97706", "#F59E0B")
COLOR_DANGER = ("#DC2626", "#EF4444")
COLOR_TEXT = ("#0F172A", "#F8FAFC")
COLOR_MUTED = ("#64748B", "#94A3B8")
COLOR_BORDER = ("#E2E8F0", "#334155")
COLOR_ENABLE = ("#0369A1", "#0369A1")
COLOR_ENABLE_HOVER = ("#0284C7", "#0284C7")
COLOR_DISABLE = ("#B91C1C", "#7F1D1D")
COLOR_DISABLE_HOVER = ("#DC2626", "#991B1B")
COLOR_HOVER_SEC = ("#E2E8F0", "#374151")
COLOR_BADGE_OK_BG = ("#DCFCE7", "#14532D")
COLOR_BADGE_WARN_BG = ("#FEF3C7", "#78350F")
COLOR_LOG_TEXT = ("#475569", "#CBD5E1")


def relaunch_as_admin() -> bool:
    """以管理员身份重新启动。成功发起提权返回 True。"""
    if blocker.is_admin():
        return False
    try:
        params = " ".join([f'"{a}"' for a in sys.argv[1:]])
        exe = sys.executable
        # 冻结后 sys.executable 即本 exe
        if getattr(sys, "frozen", False):
            script = f'"{exe}"'
            if params:
                script = f'"{exe}" {params}'
            rc = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", exe, params, None, 1
            )
        else:
            # 开发模式：python main.py
            script = f'"{os.path.abspath(sys.argv[0])}"'
            if params:
                script = f'{script} {params}'
            rc = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", exe, f'"{os.path.abspath(sys.argv[0])}" {params}'.strip(), None, 1
            )
        return rc > 32
    except Exception:
        return False


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title(f"{blocker.APP_NAME} v{blocker.APP_VERSION}")
        self.geometry("860x640")
        self.minsize(780, 560)
        self.configure(fg_color=COLOR_BG)

        # 图标
        try:
            if LOGO_ICO.exists():
                self.iconbitmap(str(LOGO_ICO))
        except Exception:
            pass

        ctk.set_appearance_mode("System")
        ctk.set_default_color_theme("blue")

        self._busy = False
        self._logo_image = None
        self._build_ui()
        self.after(200, self.refresh_status)

        # 定期刷新状态
        self.after(8000, self._auto_refresh)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        # 顶栏
        header = ctk.CTkFrame(self, fg_color=COLOR_CARD, corner_radius=0, height=88)
        header.pack(fill="x")
        header.pack_propagate(False)

        left = ctk.CTkFrame(header, fg_color="transparent")
        left.pack(side="left", padx=20, pady=12)

        if LOGO_PNG.exists():
            try:
                img = Image.open(LOGO_PNG)
                self._logo_image = ctk.CTkImage(light_image=img, dark_image=img, size=(56, 56))
                ctk.CTkLabel(left, image=self._logo_image, text="").pack(side="left", padx=(0, 14))
            except Exception:
                pass

        titles = ctk.CTkFrame(left, fg_color="transparent")
        titles.pack(side="left")
        ctk.CTkLabel(
            titles,
            text=blocker.APP_NAME,
            font=ctk.CTkFont(family="Microsoft YaHei UI", size=22, weight="bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w")
        ctk.CTkLabel(
            titles,
            text="全面禁止 Windows 更新 · 拦截更新提醒 · 实时守护（Win10 / Win11）",
            font=ctk.CTkFont(family="Microsoft YaHei UI", size=12),
            text_color=COLOR_MUTED,
        ).pack(anchor="w", pady=(2, 0))

        right = ctk.CTkFrame(header, fg_color="transparent")
        right.pack(side="right", padx=20)
        self.admin_badge = ctk.CTkLabel(
            right,
            text="",
            font=ctk.CTkFont(family="Microsoft YaHei UI", size=12, weight="bold"),
            corner_radius=8,
            fg_color=COLOR_CARD2,
            text_color=COLOR_TEXT,
            padx=12,
            pady=6,
        )
        self.admin_badge.pack()

        # 主体
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=18, pady=16)

        # 状态卡片
        status_card = ctk.CTkFrame(body, fg_color=COLOR_CARD, corner_radius=16, border_width=1, border_color=COLOR_BORDER)
        status_card.pack(fill="x", pady=(0, 14))

        sc_inner = ctk.CTkFrame(status_card, fg_color="transparent")
        sc_inner.pack(fill="x", padx=20, pady=18)

        self.status_dot = ctk.CTkLabel(
            sc_inner,
            text="●",
            font=ctk.CTkFont(size=28),
            text_color=COLOR_MUTED,
            width=36,
        )
        self.status_dot.pack(side="left", padx=(0, 10))

        st_texts = ctk.CTkFrame(sc_inner, fg_color="transparent")
        st_texts.pack(side="left", fill="x", expand=True)
        self.status_title = ctk.CTkLabel(
            st_texts,
            text="正在检测状态…",
            font=ctk.CTkFont(family="Microsoft YaHei UI", size=18, weight="bold"),
            text_color=COLOR_TEXT,
            anchor="w",
        )
        self.status_title.pack(anchor="w")
        self.status_sub = ctk.CTkLabel(
            st_texts,
            text="",
            font=ctk.CTkFont(family="Microsoft YaHei UI", size=13),
            text_color=COLOR_MUTED,
            anchor="w",
            wraplength=620,
            justify="left",
        )
        self.status_sub.pack(anchor="w", pady=(4, 0))

        # 操作按钮区
        actions = ctk.CTkFrame(body, fg_color="transparent")
        actions.pack(fill="x", pady=(0, 14))

        self.btn_enable = ctk.CTkButton(
            actions,
            text="🛡  启用全面防护",
            font=ctk.CTkFont(family="Microsoft YaHei UI", size=15, weight="bold"),
            fg_color=COLOR_ENABLE,
            hover_color=COLOR_ENABLE_HOVER,
            text_color=("#FFFFFF", "#FFFFFF"),
            height=48,
            corner_radius=12,
            command=self.on_enable,
        )
        self.btn_enable.pack(side="left", expand=True, fill="x", padx=(0, 8))

        self.btn_disable = ctk.CTkButton(
            actions,
            text="♻  关闭防护并恢复更新",
            font=ctk.CTkFont(family="Microsoft YaHei UI", size=15, weight="bold"),
            fg_color=COLOR_DISABLE,
            hover_color=COLOR_DISABLE_HOVER,
            text_color=("#FFFFFF", "#FFFFFF"),
            height=48,
            corner_radius=12,
            command=self.on_disable,
        )
        self.btn_disable.pack(side="left", expand=True, fill="x", padx=(8, 8))

        self.btn_refresh = ctk.CTkButton(
            actions,
            text="刷新状态",
            font=ctk.CTkFont(family="Microsoft YaHei UI", size=14),
            fg_color=COLOR_CARD2,
            hover_color=COLOR_HOVER_SEC,
            text_color=COLOR_TEXT,
            height=48,
            width=120,
            corner_radius=12,
            command=self.refresh_status,
        )
        self.btn_refresh.pack(side="left", fill="y")

        # 中部两列：详情 + 日志
        mid = ctk.CTkFrame(body, fg_color="transparent")
        mid.pack(fill="both", expand=True)

        left_col = ctk.CTkFrame(mid, fg_color=COLOR_CARD, corner_radius=16, border_width=1, border_color=COLOR_BORDER)
        left_col.pack(side="left", fill="both", expand=True, padx=(0, 8))

        ctk.CTkLabel(
            left_col,
            text="防护明细",
            font=ctk.CTkFont(family="Microsoft YaHei UI", size=14, weight="bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w", padx=16, pady=(14, 6))

        self.detail_box = ctk.CTkTextbox(
            left_col,
            font=ctk.CTkFont(family="Consolas", size=12),
            fg_color=COLOR_CARD2,
            text_color=COLOR_TEXT,
            corner_radius=10,
            border_width=0,
            activate_scrollbars=True,
        )
        self.detail_box.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        self.detail_box.configure(state="disabled")

        right_col = ctk.CTkFrame(mid, fg_color=COLOR_CARD, corner_radius=16, border_width=1, border_color=COLOR_BORDER)
        right_col.pack(side="left", fill="both", expand=True, padx=(8, 0))

        ctk.CTkLabel(
            right_col,
            text="操作日志",
            font=ctk.CTkFont(family="Microsoft YaHei UI", size=14, weight="bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w", padx=16, pady=(14, 6))

        self.log_box = ctk.CTkTextbox(
            right_col,
            font=ctk.CTkFont(family="Consolas", size=12),
            fg_color=COLOR_CARD2,
            text_color=COLOR_LOG_TEXT,
            corner_radius=10,
            border_width=0,
            activate_scrollbars=True,
        )
        self.log_box.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        self.log_box.configure(state="disabled")

        # 底部说明
        footer = ctk.CTkLabel(
            self,
            text="说明：启用后将禁用 Windows Update 相关服务、写入禁止自动更新策略、关闭更新计划任务，并安装每 15 分钟一次的实时守护（类似防病毒常驻）。关闭防护可恢复系统默认可更新状态。请以管理员身份运行。",
            font=ctk.CTkFont(family="Microsoft YaHei UI", size=11),
            text_color=COLOR_MUTED,
            wraplength=820,
            justify="left",
        )
        footer.pack(fill="x", padx=22, pady=(0, 12))

        if not blocker.is_admin():
            self.after(400, self._prompt_admin)

    # ------------------------------------------------------------------ helpers
    def _prompt_admin(self):
        if messagebox.askyesno(
            blocker.APP_NAME,
            "本工具需要管理员权限才能修改系统更新服务与策略。\n\n是否立即以管理员身份重新启动？",
        ):
            if relaunch_as_admin():
                self.destroy()
            else:
                messagebox.showwarning(blocker.APP_NAME, "提权失败或用户取消。部分功能将不可用。")

    def log(self, msg: str):
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}\n"

        def _append():
            self.log_box.configure(state="normal")
            self.log_box.insert("end", line)
            self.log_box.see("end")
            self.log_box.configure(state="disabled")

        self.after(0, _append)

    def set_busy(self, busy: bool):
        self._busy = busy
        state = "disabled" if busy else "normal"
        self.btn_enable.configure(state=state)
        self.btn_disable.configure(state=state)
        self.btn_refresh.configure(state=state)

    def _set_details(self, lines: list[str]):
        self.detail_box.configure(state="normal")
        self.detail_box.delete("1.0", "end")
        self.detail_box.insert("1.0", "\n".join(lines))
        self.detail_box.configure(state="disabled")

    def refresh_status(self):
        st = blocker.collect_status()
        if st.is_admin:
            self.admin_badge.configure(
                text="管理员权限 ✓", text_color=COLOR_OK, fg_color=COLOR_BADGE_OK_BG
            )
        else:
            self.admin_badge.configure(
                text="未提权 ⚠", text_color=COLOR_WARN, fg_color=COLOR_BADGE_WARN_BG
            )

        if st.protection_enabled:
            self.status_dot.configure(text_color=COLOR_OK)
            self.status_title.configure(text="防护已开启", text_color=COLOR_OK)
        elif st.policy_active:
            self.status_dot.configure(text_color=COLOR_WARN)
            self.status_title.configure(text="部分策略生效", text_color=COLOR_WARN)
        else:
            self.status_dot.configure(text_color=COLOR_DANGER)
            self.status_title.configure(text="防护未开启", text_color=COLOR_DANGER)

        self.status_sub.configure(text=st.summary)
        self._set_details(st.details)

    def _auto_refresh(self):
        if not self._busy:
            try:
                self.refresh_status()
            except Exception:
                pass
        self.after(8000, self._auto_refresh)

    def _run_async(self, title: str, fn):
        if self._busy:
            return
        if not blocker.is_admin():
            if messagebox.askyesno(blocker.APP_NAME, "需要管理员权限。是否提权后重试？"):
                if relaunch_as_admin():
                    self.destroy()
            return

        self.set_busy(True)
        self.log(title)

        def worker():
            try:
                results = fn(log=self.log)
                ok = sum(1 for r in results if r.ok)
                fail = sum(1 for r in results if not r.ok)
                self.log(f"完成：成功 {ok} 项，失败/跳过 {fail} 项")
            except Exception as e:
                self.log(f"异常: {e}")
                self.after(0, lambda: messagebox.showerror(blocker.APP_NAME, str(e)))
            finally:
                self.after(0, self._after_op)

        threading.Thread(target=worker, daemon=True).start()

    def _after_op(self):
        self.set_busy(False)
        self.refresh_status()

    def on_enable(self):
        if not messagebox.askyesno(
            blocker.APP_NAME,
            "将执行以下操作：\n"
            "• 禁用 Windows Update / 更新协调器 / Medic 等服务\n"
            "• 写入禁止自动更新与访问更新的组策略\n"
            "• 关闭更新相关计划任务\n"
            "• 屏蔽更新 Toast 通知\n"
            "• 安装实时守护任务（每 15 分钟自动加固）\n\n"
            "确认启用全面防护？",
        ):
            return
        self._run_async("开始启用全面防护…", blocker.enable_protection)

    def on_disable(self):
        if not messagebox.askyesno(
            blocker.APP_NAME,
            "将关闭防护并尝试恢复：\n"
            "• 移除禁止更新策略\n"
            "• 恢复相关服务为手动启动\n"
            "• 重新启用更新计划任务\n"
            "• 删除实时守护任务\n\n"
            "确认关闭防护？",
        ):
            return
        self._run_async("开始关闭防护…", blocker.disable_protection)


def main():
    # 静默守护模式（计划任务调用）
    if "--guard" in sys.argv:
        try:
            blocker.silent_reapply()
        except Exception:
            pass
        return

    # 生成缺失 logo（开发时）
    if not LOGO_PNG.exists():
        try:
            from make_logo import save_all
            save_all(ASSETS)
        except Exception:
            pass

    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
