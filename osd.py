"""Bottom-right OSD overlay for mode switching."""

import ctypes
import sys
import tkinter as tk
from typing import Optional


class ModeOSD:
    """Frameless, non-focus-stealing OSD popup in the bottom-right corner."""

    def __init__(self, root: tk.Tk, theme: Optional[dict] = None) -> None:
        self.root = root
        self.theme = theme or {"bg": "#1E1E2E", "fg": "#CDD6F4", "fg_muted": "#A6ADC8", "accent": "#89B4FA"}
        self._win: Optional[tk.Toplevel] = None
        self._label_title: Optional[tk.Label] = None
        self._label_sub: Optional[tk.Label] = None
        self._hide_after_id: Optional[str] = None

    def _ensure_window(self) -> None:
        if self._win is not None and self._win.winfo_exists():
            return
        t = self.theme
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.attributes("-alpha", 0.90)
        win.configure(bg=t["bg"])

        frame = tk.Frame(win, bg=t["bg"], padx=18, pady=12, highlightbackground=t["accent"], highlightthickness=2)
        frame.pack(fill="both", expand=True)

        self._label_title = tk.Label(
            frame,
            text="",
            fg=t["fg"],
            bg=t["bg"],
            font=("Microsoft YaHei UI", 13, "bold"),
            anchor="w",
        )
        self._label_title.pack(fill="x")

        self._label_sub = tk.Label(
            frame,
            text="",
            fg=t["fg_muted"],
            bg=t["bg"],
            font=("Microsoft YaHei UI", 9),
            anchor="w",
        )
        self._label_sub.pack(fill="x", pady=(3, 0))

        self._win = win

        if sys.platform == "win32":
            win.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
            if hwnd:
                GWL_EXSTYLE = -20
                WS_EX_LAYERED = 0x00080000
                WS_EX_TRANSPARENT = 0x00000020
                WS_EX_TOOLWINDOW = 0x00000080
                WS_EX_NOACTIVATE = 0x08000000
                style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                ctypes.windll.user32.SetWindowLongW(
                    hwnd,
                    GWL_EXSTYLE,
                    style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                )

    def show(self, title: str, subtitle: str = "", duration_ms: int = 1000) -> None:
        self._ensure_window()
        assert self._win is not None
        assert self._label_title is not None
        assert self._label_sub is not None

        if self._hide_after_id is not None:
            self.root.after_cancel(self._hide_after_id)
            self._hide_after_id = None

        self._label_title.config(text=title)
        self._label_sub.config(text=subtitle)

        self._win.update_idletasks()
        w = max(220, self._win.winfo_reqwidth())
        h = self._win.winfo_reqheight()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = sw - w - 24
        y = sh - h - 64
        self._win.geometry(f"{w}x{h}+{x}+{y}")
        self._win.deiconify()
        self._win.lift()

        self._hide_after_id = self.root.after(duration_ms, self.hide)

    def hide(self) -> None:
        self._hide_after_id = None
        if self._win is not None and self._win.winfo_exists():
            self._win.withdraw()
