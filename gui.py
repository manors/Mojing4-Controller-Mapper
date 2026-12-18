"""Action Recorder, BLE Device Picker, Live Telemetry, i18n, Theme, and Main GUI."""

import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any, Callable, Dict, List, Optional, Tuple

from ble_worker import scan_ble_devices_sync
from config_manager import (
    DEFAULT_DEADZONE_SETTINGS,
    DEFAULT_KEYMAP_FILTER_SETTINGS,
    DEFAULT_MOUSE_SETTINGS,
    INPUT_KEYS,
    ConfigManager,
    format_steps,
    get_input_label,
)
from i18n import tr
from state_machine import MODE_KEYMAP, MODE_MOUSE, compute_mouse_velocity
from theme import detect_system_theme

try:
    from pynput import keyboard as pynput_kb
    from pynput import mouse as pynput_mouse
    HAS_PYNPUT = True
except Exception:
    HAS_PYNPUT = False


def _pynput_key_to_name(key: Any) -> Optional[str]:
    """Convert a pynput key object into a VK_MAP-compatible key name."""
    if hasattr(key, "char") and key.char:
        ch = key.char
        if len(ch) == 1 and 1 <= ord(ch) <= 26:
            return chr(ord("a") + ord(ch) - 1)
        return ch.lower()
    if hasattr(key, "name") and key.name:
        name = key.name.lower()
        aliases = {
            "ctrl_l": "ctrl",
            "ctrl_r": "ctrl",
            "shift_l": "shift",
            "shift_r": "shift",
            "alt_l": "alt",
            "alt_r": "alt",
            "alt_gr": "alt",
            "cmd": "win",
            "cmd_l": "win",
            "cmd_r": "win",
            "page_up": "pageup",
            "page_down": "pagedown",
            "caps_lock": "capslock",
            "print_screen": "printscreen",
            "esc": "esc",
        }
        return aliases.get(name, name)
    return None


MODIFIER_NAMES = {"ctrl", "shift", "alt", "win"}


def _apply_tk_theme(widget: tk.Widget, t: Dict[str, str]) -> None:
    """Recursively apply theme colors to standard Tk widgets."""
    cls = widget.winfo_class()
    try:
        if cls in ("Tk", "Toplevel", "Frame"):
            widget.configure(bg=t["bg"])
        elif cls == "Labelframe":
            widget.configure(bg=t["bg"], fg=t["fg"])
        elif cls == "Label":
            if str(widget.cget("relief")) != "groove":
                widget.configure(bg=t["bg"], fg=t["fg"])
        elif cls == "Button":
            bg = str(widget.cget("bg"))
            if bg not in ("#1976D2", "#2E7D32", "#D32F2F"):
                widget.configure(bg=t["btn_bg"], fg=t["btn_fg"], activebackground=t["active_bg"], activeforeground=t["fg"])
        elif cls == "Listbox":
            widget.configure(
                bg=t["surface_alt"],
                fg=t["fg"],
                selectbackground=t["accent"],
                selectforeground=t["accent_fg"],
                highlightbackground=t["border"],
            )
        elif cls == "Scale":
            widget.configure(
                bg=t["bg"],
                fg=t["fg"],
                troughcolor=t["surface_alt"],
                activebackground=t["accent"],
                highlightthickness=0,
            )
        elif cls in ("Spinbox", "Entry"):
            widget.configure(
                bg=t["surface_alt"],
                fg=t["fg"],
                insertbackground=t["fg"],
            )
            if cls == "Entry":
                widget.configure(readonlybackground=t["surface_alt"])
            else:
                widget.configure(buttonbackground=t["btn_bg"])
    except Exception:
        pass
    for child in widget.winfo_children():
        _apply_tk_theme(child, t)


class BleDevicePickerDialog(tk.Toplevel):
    """Modal dialog to scan and select a BLE device."""

    def __init__(
        self,
        parent: tk.Widget,
        lang: str,
        theme: Dict[str, str],
        current_address: str,
        on_select: Callable[[str, str], None],
    ) -> None:
        super().__init__(parent)
        self.lang = lang
        self.theme = theme
        self.title(tr(lang, "picker_title"))
        self.geometry("500x360")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.current_address = current_address
        self.on_select = on_select
        self._devices: List[Dict[str, object]] = []
        self._scanning = False

        self._build_ui()
        _apply_tk_theme(self, self.theme)
        self._start_scan()

    def _build_ui(self) -> None:
        top = tk.Frame(self, padx=12, pady=8)
        top.pack(fill="x")

        self.status_var = tk.StringVar(value=tr(self.lang, "picker_scanning"))
        tk.Label(top, textvariable=self.status_var, anchor="w").pack(side="left", fill="x", expand=True)
        self.btn_scan = tk.Button(top, text=tr(self.lang, "picker_rescan"), command=self._start_scan, padx=10)
        self.btn_scan.pack(side="right")

        mid = tk.Frame(self, padx=12, pady=4)
        mid.pack(fill="both", expand=True)

        self.tree = ttk.Treeview(mid, columns=("name", "address", "rssi"), show="headings", height=10)
        self.tree.heading("name", text=tr(self.lang, "picker_col_name"))
        self.tree.heading("address", text=tr(self.lang, "picker_col_addr"))
        self.tree.heading("rssi", text=tr(self.lang, "picker_col_rssi"))
        self.tree.column("name", width=180, anchor="w")
        self.tree.column("address", width=190, anchor="w")
        self.tree.column("rssi", width=80, anchor="center")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda _e: self._confirm())

        bottom = tk.Frame(self, padx=12, pady=10)
        bottom.pack(fill="x")
        tk.Label(bottom, text=tr(self.lang, "picker_hint")).pack(side="left")
        tk.Button(bottom, text=tr(self.lang, "picker_cancel"), width=9, command=self.destroy).pack(
            side="right", padx=(6, 0)
        )
        tk.Button(
            bottom, text=tr(self.lang, "picker_select"), width=14, bg="#1976D2", fg="white", command=self._confirm
        ).pack(side="right")

    def _start_scan(self) -> None:
        if self._scanning:
            return
        self._scanning = True
        self.btn_scan.config(state="disabled")
        self.status_var.set(tr(self.lang, "picker_scanning"))
        for item in self.tree.get_children():
            self.tree.delete(item)

        def _worker():
            try:
                devices = scan_ble_devices_sync(timeout=4.0)
                err = None
            except Exception as e:
                devices = []
                err = str(e)
            if self.winfo_exists():
                self.after(0, lambda: self._on_scan_done(devices, err))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_scan_done(self, devices: List[Dict[str, object]], err: Optional[str]) -> None:
        self._scanning = False
        if not self.winfo_exists():
            return
        self.btn_scan.config(state="normal")
        self._devices = devices
        if err:
            self.status_var.set(tr(self.lang, "picker_fail", err=err))
            return
        self.status_var.set(tr(self.lang, "picker_done", n=len(devices)))
        for idx, d in enumerate(devices):
            rssi_txt = f"{d['rssi']} dBm" if int(d["rssi"]) > -900 else "-"
            iid = str(idx)
            self.tree.insert("", tk.END, iid=iid, values=(d["name"], d["address"], rssi_txt))
            if self.current_address and str(d["address"]).lower() == self.current_address.lower():
                self.tree.selection_set(iid)

    def _confirm(self) -> None:
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo(tr(self.lang, "msg_info"), tr(self.lang, "picker_need_sel"), parent=self)
            return
        d = self._devices[int(sel[0])]
        self.on_select(str(d["address"]), str(d["name"]))
        self.destroy()


class ActionEditorDialog(tk.Toplevel):
    """Modal dialog to record or manually compose keyboard/mouse action steps."""

    def __init__(
        self,
        parent: tk.Widget,
        lang: str,
        theme: Dict[str, str],
        target_label: str,
        initial_steps: List[Dict[str, Any]],
        on_save: Callable[[List[Dict[str, Any]]], None],
        auto_record: bool = False,
    ) -> None:
        super().__init__(parent)
        self.lang = lang
        self.theme = theme
        self.title(tr(lang, "ed_title", target=target_label))
        self.geometry("520x380")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.steps: List[Dict[str, Any]] = [dict(s) for s in initial_steps]
        self.on_save = on_save
        self._recording = False
        self._kb_listener = None
        self._mouse_listener = None
        self._pressed_keys: set = set()
        self._pressed_mouse: set = set()
        self._ignored_widgets: set = set()

        self._build_ui()
        _apply_tk_theme(self, self.theme)
        self.preview_lbl.configure(bg=self.theme["surface_alt"], fg=self.theme["fg"])
        self._refresh_preview()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        if auto_record and HAS_PYNPUT:
            self.after(50, self._start_recording)

    def _build_ui(self) -> None:
        pad = {"padx": 12, "pady": 6}

        tk.Label(
            self,
            text=tr(self.lang, "ed_seq_lbl"),
            font=("Microsoft YaHei UI", 10, "bold"),
            anchor="w",
        ).pack(fill="x", **pad)

        self.preview_var = tk.StringVar()
        self.preview_lbl = tk.Label(
            self,
            textvariable=self.preview_var,
            relief="sunken",
            font=("Microsoft YaHei UI", 10),
            wraplength=480,
            height=3,
            anchor="w",
            justify="left",
            padx=8,
            pady=6,
        )
        self.preview_lbl.pack(fill="x", padx=12, pady=4)

        rec_frame = tk.Frame(self)
        rec_frame.pack(fill="x", **pad)

        self.btn_record = tk.Button(
            rec_frame,
            text=tr(self.lang, "ed_rec_start"),
            command=self._toggle_record,
            bg="#1976D2",
            fg="white",
            font=("Microsoft YaHei UI", 9, "bold"),
            padx=10,
            pady=4,
        )
        self.btn_record.pack(side="left")

        self.btn_pop = tk.Button(rec_frame, text=tr(self.lang, "ed_pop"), command=self._pop_step, padx=8, pady=4)
        self.btn_pop.pack(side="left", padx=6)
        self.btn_clear = tk.Button(rec_frame, text=tr(self.lang, "ed_clear"), command=self._clear_steps, padx=8, pady=4)
        self.btn_clear.pack(side="left")

        tk.Label(self, text=tr(self.lang, "ed_quick_mouse"), font=("Microsoft YaHei UI", 9), anchor="w").pack(
            fill="x", padx=12, pady=(8, 2)
        )

        mouse_frame = tk.Frame(self)
        mouse_frame.pack(fill="x", padx=12, pady=2)
        quick_mouse = (
            "left_click",
            "right_click",
            "middle_click",
            "double_click",
            "scroll_up",
            "scroll_down",
            "xbutton1",
            "xbutton2",
        )
        for idx, btn_id in enumerate(quick_mouse):
            b = tk.Button(
                mouse_frame,
                text=tr(self.lang, f"mouse_{btn_id}"),
                width=11,
                command=lambda bid=btn_id: self._add_mouse(bid),
            )
            b.grid(row=idx // 4, column=idx % 4, padx=4, pady=3)

        self.status_var = tk.StringVar(value=tr(self.lang, "ed_hint"))
        tk.Label(self, textvariable=self.status_var, anchor="w").pack(fill="x", padx=12, pady=6)

        bottom = tk.Frame(self)
        bottom.pack(fill="x", side="bottom", padx=12, pady=12)
        self.btn_cancel = tk.Button(bottom, text=tr(self.lang, "ed_cancel"), width=10, command=self._on_close)
        self.btn_cancel.pack(side="right", padx=(6, 0))
        self.btn_save = tk.Button(
            bottom, text=tr(self.lang, "ed_save"), width=10, bg="#2E7D32", fg="white", command=self._save
        )
        self.btn_save.pack(side="right")
        self._ignored_widgets = {
            self.btn_record,
            self.btn_pop,
            self.btn_clear,
            self.btn_cancel,
            self.btn_save,
        }

    def _refresh_preview(self) -> None:
        self.preview_var.set(format_steps(self.steps, self.lang))

    def _add_mouse(self, btn_id: str) -> None:
        self.steps.append({"type": "mouse", "button": btn_id})
        self._refresh_preview()

    def _pop_step(self) -> None:
        if self.steps:
            self.steps.pop()
            self._refresh_preview()

    def _clear_steps(self) -> None:
        self.steps.clear()
        self._refresh_preview()

    def _toggle_record(self) -> None:
        if not HAS_PYNPUT:
            messagebox.showerror(tr(self.lang, "msg_err"), tr(self.lang, "msg_no_pynput"), parent=self)
            return
        if self._recording:
            self._stop_recording()
        else:
            self._start_recording()

    def _start_recording(self) -> None:
        self._recording = True
        self._pressed_keys.clear()
        self._pressed_mouse.clear()
        self.steps.clear()
        self._refresh_preview()
        self.btn_record.config(text=tr(self.lang, "ed_rec_stop"), bg="#D32F2F")
        self.status_var.set(tr(self.lang, "ed_recording"))

        def on_press(key):
            name = _pynput_key_to_name(key)
            if not name:
                return
            self.after(0, lambda n=name: self._record_key_event("key_down", n))

        def on_release(key):
            name = _pynput_key_to_name(key)
            if not name:
                return
            self.after(0, lambda n=name: self._record_key_event("key_up", n))

        def on_click(_x, _y, button, pressed):
            bmap = {
                pynput_mouse.Button.left: "left",
                pynput_mouse.Button.right: "right",
                pynput_mouse.Button.middle: "middle",
            }
            for xname in ("x1", "x2"):
                xb = getattr(pynput_mouse.Button, xname, None)
                if xb is not None:
                    bmap[xb] = xname
            btn_name = bmap.get(button)
            if not btn_name:
                return
            ev_type = "mouse_down" if pressed else "mouse_up"
            self.after(0, lambda et=ev_type, bn=btn_name: self._record_mouse_event(et, bn))

        self._kb_listener = pynput_kb.Listener(on_press=on_press, on_release=on_release)
        self._mouse_listener = pynput_mouse.Listener(on_click=on_click)
        self._kb_listener.start()
        self._mouse_listener.start()

    def _record_mouse_event(self, ev_type: str, btn_name: str) -> None:
        if not self._recording:
            return
        if ev_type == "mouse_down":
            try:
                px, py = self.winfo_pointerxy()
                if self.winfo_containing(px, py) in self._ignored_widgets:
                    return
            except Exception:
                pass
            if btn_name in self._pressed_mouse:
                return
            self._pressed_mouse.add(btn_name)
        elif ev_type == "mouse_up":
            if btn_name not in self._pressed_mouse:
                return
            self._pressed_mouse.discard(btn_name)
        self.steps.append({"type": ev_type, "button": btn_name})
        self._refresh_preview()

    def _record_key_event(self, ev_type: str, key_name: str) -> None:
        if not self._recording:
            return
        if ev_type == "key_down":
            if key_name in self._pressed_keys:
                return  # Ignore OS key auto-repeat
            self._pressed_keys.add(key_name)
        elif ev_type == "key_up":
            if key_name not in self._pressed_keys:
                return
            self._pressed_keys.discard(key_name)
        self.steps.append({"type": ev_type, "key": key_name})
        self._refresh_preview()

    def _stop_recording(self) -> None:
        self._recording = False
        if self._kb_listener:
            self._kb_listener.stop()
            self._kb_listener = None
        if self._mouse_listener:
            self._mouse_listener.stop()
            self._mouse_listener = None
        # Ensure any still-held keys/mouse buttons get a matching up event
        for k in list(self._pressed_keys):
            self.steps.append({"type": "key_up", "key": k})
        self._pressed_keys.clear()
        for m in list(self._pressed_mouse):
            self.steps.append({"type": "mouse_up", "button": m})
        self._pressed_mouse.clear()
        self._refresh_preview()
        self.btn_record.config(text=tr(self.lang, "ed_rec_start"), bg="#1976D2")
        self.status_var.set(tr(self.lang, "ed_stopped"))

    def _save(self) -> None:
        self._stop_recording()
        self.on_save(self.steps)
        self.destroy()

    def _on_close(self) -> None:
        self._stop_recording()
        self.destroy()


class MainWindow:
    """Main configuration window for Mojing4 Windows Mapper."""

    # 4-direction perimeter badge positions on 140x140 canvas
    _DIR_BADGE_POS: Dict[str, Tuple[int, int]] = {
        "up": (70, 11),
        "right": (129, 70),
        "down": (70, 129),
        "left": (11, 70),
    }

    def __init__(
        self,
        root: tk.Tk,
        config_mgr: ConfigManager,
        on_toggle_mode: Callable[[], None],
        on_settings_changed: Callable[[], None],
        on_device_changed: Callable[[str, str], None],
        on_language_changed: Callable[[str], None],
        on_show_osd: Callable[[str, str, int], None],
        get_foreground_exe: Callable[[], Optional[str]],
    ) -> None:
        self.root = root
        self.config_mgr = config_mgr
        self.on_toggle_mode = on_toggle_mode
        self.on_settings_changed = on_settings_changed
        self.on_device_changed = on_device_changed
        self.on_language_changed = on_language_changed
        self.on_show_osd = on_show_osd
        self.get_foreground_exe = get_foreground_exe

        self.theme = detect_system_theme()
        self.lang: str = config_mgr.data["settings"].get("language", "en")
        self._last_ble_status = ("scanning", None)
        self._last_mode = MODE_MOUSE
        self._last_fg: Tuple[Optional[str], str] = (None, "")
        self._selected_profile_idx: int = -1
        self._loading_ui: bool = False

        self._configure_ttk_style()
        self._build_ui()
        _apply_tk_theme(self.root, self.theme)
        self._apply_bars_theme()
        self._load_settings_to_ui()
        self.apply_language()

        self.root.update_idletasks()
        req_h = max(640, self.root.winfo_reqheight() + 8)
        self.root.geometry(f"960x{req_h}")
        self.root.minsize(900, req_h)

    def _t(self, key: str, **kwargs) -> str:
        return tr(self.lang, key, **kwargs)

    def _configure_ttk_style(self) -> None:
        t = self.theme
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Treeview",
            background=t["surface_alt"],
            foreground=t["fg"],
            fieldbackground=t["surface_alt"],
            bordercolor=t["border"],
            rowheight=22,
        )
        style.map(
            "Treeview",
            background=[("selected", t["tree_sel"])],
            foreground=[("selected", t["fg"])],
        )
        style.configure(
            "Treeview.Heading",
            background=t["surface"],
            foreground=t["fg"],
            bordercolor=t["border"],
            relief="flat",
        )
        style.configure(
            "TCombobox",
            fieldbackground=t["surface_alt"],
            background=t["btn_bg"],
            foreground=t["fg"],
            arrowcolor=t["fg"],
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", t["surface_alt"])],
            foreground=[("readonly", t["fg"])],
            selectbackground=[("readonly", t["surface_alt"])],
            selectforeground=[("readonly", t["fg"])],
        )

    def _build_ui(self) -> None:
        t = self.theme

        # Top bar
        self.top_bar = tk.Frame(self.root, padx=12, pady=8)
        self.top_bar.pack(fill="x")

        self.device_var = tk.StringVar()
        self.lbl_device = tk.Label(self.top_bar, textvariable=self.device_var, font=("Microsoft YaHei UI", 9))
        self.lbl_device.pack(side="left")

        self.btn_pick_ble = tk.Button(self.top_bar, command=self._open_device_picker, padx=8)
        self.btn_pick_ble.pack(side="left", padx=(8, 12))

        self.ble_status_var = tk.StringVar()
        self.lbl_ble_status = tk.Label(self.top_bar, textvariable=self.ble_status_var, font=("Microsoft YaHei UI", 9, "bold"))
        self.lbl_ble_status.pack(side="left")

        # Right side: Mode toggle + Language dropdown
        self.btn_toggle_mode = tk.Button(self.top_bar, command=self.on_toggle_mode, padx=8)
        self.btn_toggle_mode.pack(side="right")

        self.lang_var = tk.StringVar(value="English" if self.lang == "en" else "简体中文")
        self.lang_combo = ttk.Combobox(
            self.top_bar,
            textvariable=self.lang_var,
            values=("English", "简体中文"),
            state="readonly",
            width=9,
        )
        self.lang_combo.current(0 if self.lang == "en" else 1)
        self.lang_combo.pack(side="right", padx=(0, 8))
        self.lang_combo.bind("<<ComboboxSelected>>", self._on_language_selected)

        # Bottom status bar (Active Profile + Foreground App on left, Mode on right)
        self.bottom_bar = tk.Frame(self.root, padx=12, pady=5)
        self.bottom_bar.pack(side="bottom", fill="x")

        self.fg_var = tk.StringVar()
        self.lbl_fg = tk.Label(self.bottom_bar, textvariable=self.fg_var, anchor="w", font=("Microsoft YaHei UI", 9))
        self.lbl_fg.pack(side="left", fill="x", expand=True)

        self.mode_var = tk.StringVar()
        self.lbl_mode = tk.Label(self.bottom_bar, textvariable=self.mode_var, font=("Microsoft YaHei UI", 9, "bold"))
        self.lbl_mode.pack(side="right", padx=(12, 0))

        # Main two-column body
        body = tk.Frame(self.root, padx=12, pady=6)
        body.pack(fill="both", expand=True)

        # LEFT COLUMN: Telemetry + Betaflight Mouse Curve + Keymap Filter
        left = tk.Frame(body, width=360)
        left.pack(side="left", fill="y", padx=(0, 12))
        left.pack_propagate(False)

        # 1. Live Telemetry (4-direction badges on 140x140 crosshair canvas)
        self.tel_box = tk.LabelFrame(left, padx=8, pady=6)
        self.tel_box.pack(fill="x")

        tel_inner = tk.Frame(self.tel_box)
        tel_inner.pack(fill="x")

        self.joy_canvas = tk.Canvas(
            tel_inner, width=140, height=140, bg=t["canvas_bg"], highlightthickness=1, highlightbackground=t["border"]
        )
        self.joy_canvas.pack(side="left")
        self.joy_canvas.create_line(70, 22, 70, 118, fill=t["crosshair"], dash=(3, 3))
        self.joy_canvas.create_line(22, 70, 118, 70, fill=t["crosshair"], dash=(3, 3))
        self.joy_canvas.create_oval(24, 24, 116, 116, outline=t["border"])
        self._dz_circle_id = self.joy_canvas.create_oval(65, 65, 75, 75, outline=t["dz_circle"], dash=(2, 2))
        self._edge_circle_id = self.joy_canvas.create_oval(24, 24, 116, 116, outline=t["edge_circle"], dash=(2, 2))

        self._dir_badges: Dict[str, Tuple[int, int]] = {}
        for dkey, (bx, by) in self._DIR_BADGE_POS.items():
            rect = self.joy_canvas.create_rectangle(
                bx - 12, by - 9, bx + 12, by + 9, fill=t["badge_bg"], outline=t["border"]
            )
            txt = self.joy_canvas.create_text(bx, by, text="", font=("Consolas", 8, "bold"), fill=t["badge_fg"])
            self._dir_badges[dkey] = (rect, txt)

        self._joy_dot_id = self.joy_canvas.create_oval(65, 65, 75, 75, fill=t["accent"], outline=t["accent"])

        tel_right = tk.Frame(tel_inner, padx=8)
        tel_right.pack(side="left", fill="both", expand=True)

        self.xy_var = tk.StringVar(value="X: 128   Y: 128")
        tk.Label(tel_right, textvariable=self.xy_var, font=("Consolas", 10, "bold"), anchor="w").pack(fill="x")

        btn_row = tk.Frame(tel_right)
        btn_row.pack(fill="x", pady=(4, 2))
        self._lbl_ok = tk.Label(btn_row, width=5, relief="groove", bg=t["badge_bg"], fg=t["badge_fg"])
        self._lbl_ok.pack(side="left", padx=(0, 4))
        self._lbl_back = tk.Label(btn_row, width=5, relief="groove", bg=t["badge_bg"], fg=t["badge_fg"])
        self._lbl_back.pack(side="left", padx=(0, 4))
        self._lbl_menu = tk.Label(btn_row, width=5, relief="groove", bg=t["badge_bg"], fg=t["badge_fg"])
        self._lbl_menu.pack(side="left")

        self.curve_canvas = tk.Canvas(
            tel_right,
            width=184,
            height=86,
            bg=t["canvas_bg"],
            highlightthickness=1,
            highlightbackground=t["border"],
        )
        self.curve_canvas.pack(fill="both", expand=True, pady=(6, 0))

        # 2. Shared Deadzone Settings (applies to both Mouse & Keymap modes)
        self.dz_box = tk.LabelFrame(left, padx=8, pady=4)
        self.dz_box.pack(fill="x", pady=(8, 0))

        self.dz_center_label_var = tk.StringVar()
        tk.Label(self.dz_box, textvariable=self.dz_center_label_var, anchor="w").pack(fill="x")
        self.dz_center_scale = tk.Scale(
            self.dz_box, from_=0, to=80, resolution=1, orient="horizontal", showvalue=False, command=self._on_param_change
        )
        self.dz_center_scale.pack(fill="x")

        self.dz_edge_label_var = tk.StringVar()
        tk.Label(self.dz_box, textvariable=self.dz_edge_label_var, anchor="w").pack(fill="x")
        self.dz_edge_scale = tk.Scale(
            self.dz_box, from_=0, to=25, resolution=1, orient="horizontal", showvalue=False, command=self._on_param_change
        )
        self.dz_edge_scale.pack(fill="x")

        # 3. Mouse Speed Settings
        self.mouse_box = tk.LabelFrame(left, padx=8, pady=4)
        self.mouse_box.pack(fill="x", pady=(8, 0))

        self.speed_label_var = tk.StringVar()
        tk.Label(self.mouse_box, textvariable=self.speed_label_var, anchor="w").pack(fill="x")
        self.speed_scale = tk.Scale(
            self.mouse_box, from_=5, to=100, resolution=1, orient="horizontal", showvalue=False, command=self._on_param_change
        )
        self.speed_scale.pack(fill="x")

        self.expo_label_var = tk.StringVar()
        tk.Label(self.mouse_box, textvariable=self.expo_label_var, anchor="w").pack(fill="x")
        self.expo_scale = tk.Scale(
            self.mouse_box, from_=0.00, to=1.00, resolution=0.05, orient="horizontal", showvalue=False, command=self._on_param_change
        )
        self.expo_scale.pack(fill="x")

        self.sr_label_var = tk.StringVar()
        tk.Label(self.mouse_box, textvariable=self.sr_label_var, anchor="w").pack(fill="x")
        self.sr_scale = tk.Scale(
            self.mouse_box, from_=0.00, to=0.90, resolution=0.05, orient="horizontal", showvalue=False, command=self._on_param_change
        )
        self.sr_scale.pack(fill="x")

        # 4. Keymap Debounce / Cooldown
        self.filter_box = tk.LabelFrame(left, padx=8, pady=4)
        self.filter_box.pack(fill="x", pady=(8, 0))

        row2 = tk.Frame(self.filter_box)
        row2.pack(fill="x", pady=1)
        self.lbl_debounce = tk.Label(row2)
        self.lbl_debounce.pack(side="left")
        self.debounce_var = tk.IntVar()
        sb2 = tk.Spinbox(row2, from_=0, to=300, width=6, textvariable=self.debounce_var, command=self._on_param_change)
        sb2.pack(side="right")

        row3 = tk.Frame(self.filter_box)
        row3.pack(fill="x", pady=1)
        self.lbl_cooldown = tk.Label(row3)
        self.lbl_cooldown.pack(side="left")
        self.cooldown_var = tk.IntVar()
        sb3 = tk.Spinbox(row3, from_=0, to=500, width=6, textvariable=self.cooldown_var, command=self._on_param_change)
        sb3.pack(side="right")

        for var in (self.debounce_var, self.cooldown_var):
            var.trace_add("write", lambda *_a: self._on_param_change())
        for sb in (sb2, sb3):
            sb.bind("<Return>", lambda _e: self._on_param_change())
            sb.bind("<FocusOut>", lambda _e: self._on_param_change())

        self.btn_reset_all = tk.Button(left, command=self._reset_all_defaults, pady=5)
        self.btn_reset_all.pack(side="bottom", fill="x", pady=(6, 0))

        # RIGHT COLUMN: App Profiles + Mouse Buttons + Compact 6-row Keymap Table
        right = tk.Frame(body)
        right.pack(side="left", fill="both", expand=True)

        self.prof_box = tk.LabelFrame(right, padx=8, pady=6)
        self.prof_box.pack(fill="x", pady=(0, 8))

        prof_inner = tk.Frame(self.prof_box)
        prof_inner.pack(fill="x")

        self.profile_listbox = tk.Listbox(prof_inner, exportselection=False, height=3)
        self.profile_listbox.pack(side="left", fill="both", expand=True)
        self.profile_listbox.bind("<<ListboxSelect>>", self._on_profile_select)

        pbtn = tk.Frame(prof_inner, padx=8)
        pbtn.pack(side="left", fill="y")
        self.btn_browse_exe = tk.Button(pbtn, width=14, command=self._add_profile_browse)
        self.btn_browse_exe.pack(fill="x", pady=(0, 4))
        self.btn_capture_fg = tk.Button(pbtn, width=14, command=self._add_profile_capture)
        self.btn_capture_fg.pack(fill="x", pady=(0, 4))
        self.btn_del_prof = tk.Button(pbtn, width=14, command=self._delete_profile)
        self.btn_del_prof.pack(fill="x")

        prof_hdr = tk.Frame(right)
        prof_hdr.pack(fill="x", pady=(0, 4))

        self.prof_mode_var = tk.StringVar()
        self.prof_mode_combo = ttk.Combobox(prof_hdr, textvariable=self.prof_mode_var, state="readonly", width=13)
        self.prof_mode_combo.pack(side="right")
        self.prof_mode_combo.bind("<<ComboboxSelected>>", self._on_prof_mode_selected)

        self.lbl_prof_mode = tk.Label(prof_hdr)
        self.lbl_prof_mode.pack(side="right", padx=(8, 4))

        self.editing_prof_var = tk.StringVar()
        tk.Label(prof_hdr, textvariable=self.editing_prof_var, font=("Microsoft YaHei UI", 10, "bold"), anchor="w").pack(
            side="left", fill="x", expand=True
        )

        path_row = tk.Frame(right)
        path_row.pack(fill="x", pady=(0, 6))
        self.lbl_prof_path = tk.Label(path_row)
        self.lbl_prof_path.pack(side="left", padx=(0, 6))
        self.editing_path_var = tk.StringVar()
        self.prof_path_entry = tk.Entry(path_row, textvariable=self.editing_path_var, state="readonly")
        self.prof_path_entry.pack(side="left", fill="x", expand=True)

        self.mb_box = tk.LabelFrame(right, padx=6, pady=4)
        self.mb_box.pack(fill="x", pady=(0, 8))
        self.mouse_tree = ttk.Treeview(self.mb_box, columns=("input", "action"), show="headings", height=2)
        self.mouse_tree.column("input", width=150, anchor="w")
        self.mouse_tree.column("action", width=360, anchor="w")
        self.mouse_tree.pack(fill="x")
        self.mouse_tree.bind("<Double-1>", self._on_edit_mouse_button)

        self.btn_edit_sel = tk.Button(right, command=self._edit_selected_keymap, bg="#1976D2", fg="white", pady=5)
        self.btn_edit_sel.pack(side="bottom", fill="x")

        self.km_box = tk.LabelFrame(right, padx=6, pady=4)
        self.km_box.pack(fill="both", expand=True, pady=(0, 6))
        self.km_tree = ttk.Treeview(self.km_box, columns=("input", "action"), show="headings", height=6)
        self.km_tree.column("input", width=150, anchor="w")
        self.km_tree.column("action", width=360, anchor="w")
        self.km_tree.pack(fill="both", expand=True)
        self.km_tree.bind("<Double-1>", self._on_edit_keymap_input)

    def _apply_bars_theme(self) -> None:
        t = self.theme
        self.top_bar.configure(bg=t["surface"])
        self.lbl_device.configure(bg=t["surface"], fg=t["fg"])
        self.lbl_ble_status.configure(bg=t["surface"], fg=t["fg"])
        self.bottom_bar.configure(bg=t["surface"])
        self.lbl_fg.configure(bg=t["surface"], fg=t["fg_muted"])
        self.lbl_mode.configure(bg=t["surface"], fg=t["accent"])

    def _on_language_selected(self, _evt=None) -> None:
        sel = self.lang_var.get()
        self.lang = "zh" if sel == "简体中文" else "en"
        self.config_mgr.data["settings"]["language"] = self.lang
        self.config_mgr.save()
        self.apply_language()
        self.on_language_changed(self.lang)

    def apply_language(self) -> None:
        """Apply current language to all UI widgets."""
        self.root.title(self._t("app_title"))
        self.btn_pick_ble.config(text=self._t("btn_select_ble"))
        self.btn_toggle_mode.config(text=self._t("btn_toggle_mode"))
        self.lang_combo.current(0 if self.lang == "en" else 1)

        self.tel_box.config(text=self._t("telemetry_title"))
        self._lbl_ok.config(text=self._t("btn_ok"))
        self._lbl_back.config(text=self._t("btn_back"))
        self._lbl_menu.config(text=self._t("btn_menu"))

        for dkey, (_rect, txt_id) in self._dir_badges.items():
            self.joy_canvas.itemconfigure(txt_id, text=self._t(f"dir_short_{dkey}"))

        self.dz_box.config(text=self._t("dz_box"))
        self.mouse_box.config(text=self._t("mouse_box"))
        self.filter_box.config(text=self._t("filter_box"))
        self.lbl_debounce.config(text=self._t("debounce_lbl"))
        self.lbl_cooldown.config(text=self._t("cooldown_lbl"))
        self.btn_reset_all.config(text=self._t("btn_reset_all"))

        self.prof_box.config(text=self._t("profiles_box"))
        self.btn_browse_exe.config(text=self._t("btn_browse_exe"))
        self.btn_capture_fg.config(text=self._t("btn_capture_fg"))
        self.btn_del_prof.config(text=self._t("btn_delete"))
        self.lbl_prof_mode.config(text=self._t("prof_mode_lbl"))
        self.lbl_prof_path.config(text=self._t("prof_path_lbl"))
        self.prof_mode_combo.config(values=(self._t("opt_mouse"), self._t("opt_keymap")))

        self.mb_box.config(text=self._t("mouse_btn_box"))
        self.km_box.config(text=self._t("keymap_box"))
        self.mouse_tree.heading("input", text=self._t("col_input"))
        self.mouse_tree.heading("action", text=self._t("col_action"))
        self.km_tree.heading("input", text=self._t("col_input"))
        self.km_tree.heading("action", text=self._t("col_action"))
        self.btn_edit_sel.config(text=self._t("btn_edit_sel"))

        self._refresh_device_label()
        self._update_param_labels()
        self._refresh_profile_list()
        self._refresh_mapping_table()
        self.update_ble_status(*self._last_ble_status)
        self.update_mode(self._last_mode)
        self.update_foreground(*self._last_fg)

    def _open_device_picker(self) -> None:
        addr = self.config_mgr.data["settings"].get("device_address", "")

        def on_select(new_addr: str, new_name: str) -> None:
            s = self.config_mgr.data["settings"]
            s["device_address"] = new_addr
            s["device_name"] = new_name
            self.config_mgr.save()
            self._refresh_device_label()
            self.on_device_changed(new_addr, new_name)

        BleDevicePickerDialog(self.root, self.lang, self.theme, addr, on_select)

    def _refresh_device_label(self) -> None:
        s = self.config_mgr.data["settings"]
        addr = s.get("device_address", "").strip()
        name = s.get("device_name", "").strip()
        if addr:
            self.device_var.set(self._t("target_device", name=name or "BLE", addr=addr))
        elif name:
            self.device_var.set(self._t("target_device_name", name=name))
        else:
            self.device_var.set(self._t("target_device_none"))

    def _current_editing_profile(self) -> Dict[str, Any]:
        if self._selected_profile_idx < 0:
            return self.config_mgr.data["default_profile"]
        apps = self.config_mgr.data.get("app_profiles", [])
        if 0 <= self._selected_profile_idx < len(apps):
            return apps[self._selected_profile_idx]
        return self.config_mgr.data["default_profile"]

    def _profile_display_name(self, prof: Dict[str, Any], is_default: bool = False) -> str:
        name = prof.get("name", "")
        if is_default and name in ("Default", "默认配置", "默认配置 (兜底)"):
            return self._t("default_profile_name")
        return name or self._t("default_profile_name")

    def _load_settings_to_ui(self) -> None:
        self._loading_ui = True
        try:
            s = self.config_mgr.data["settings"]
            self.dz_center_scale.set(s.get("deadzone_center", DEFAULT_DEADZONE_SETTINGS["deadzone_center"]))
            self.dz_edge_scale.set(s.get("deadzone_edge", DEFAULT_DEADZONE_SETTINGS["deadzone_edge"]))
            self.speed_scale.set(s.get("mouse_max_speed", DEFAULT_MOUSE_SETTINGS["mouse_max_speed"]))
            self.sr_scale.set(s.get("mouse_super_rate", DEFAULT_MOUSE_SETTINGS["mouse_super_rate"]))
            self.expo_scale.set(s.get("mouse_expo", DEFAULT_MOUSE_SETTINGS["mouse_expo"]))
            self.debounce_var.set(s.get("debounce_ms", DEFAULT_KEYMAP_FILTER_SETTINGS["debounce_ms"]))
            self.cooldown_var.set(s.get("cooldown_ms", DEFAULT_KEYMAP_FILTER_SETTINGS["cooldown_ms"]))
        finally:
            self._loading_ui = False
        self._update_param_labels()

    def _update_param_labels(self) -> None:
        self.speed_label_var.set(self._t("max_speed_lbl", val=int(self.speed_scale.get())))
        self.sr_label_var.set(self._t("super_rate_lbl", val=self.sr_scale.get()))
        self.expo_label_var.set(self._t("expo_lbl", val=self.expo_scale.get()))
        self.dz_center_label_var.set(self._t("dz_center_lbl", val=int(self.dz_center_scale.get())))
        self.dz_edge_label_var.set(self._t("dz_edge_lbl", val=int(self.dz_edge_scale.get())))
        self._draw_curve_graph()

    def _draw_curve_graph(self) -> None:
        if not hasattr(self, "curve_canvas"):
            return
        t = self.theme
        c = self.curve_canvas
        c.delete("all")
        w, h = 184, 86
        pad_l, pad_r, pad_t, pad_b = 6, 6, 6, 10
        pw = w - pad_l - pad_r
        ph = h - pad_t - pad_b

        max_spd = max(1.0, float(self.speed_scale.get()))
        sr = float(self.sr_scale.get())
        expo = float(self.expo_scale.get())
        dz_c = int(self.dz_center_scale.get())
        dz_e = int(self.dz_edge_scale.get())

        def px(d: float) -> float:
            return pad_l + (d / 127.0) * pw

        def py(spd: float) -> float:
            return pad_t + ph - (spd / max_spd) * ph

        # Center deadzone & edge deadzone markers
        if dz_c > 0:
            c.create_rectangle(px(0), pad_t, px(dz_c), pad_t + ph, fill=t["surface"], outline="")
            c.create_line(px(dz_c), pad_t, px(dz_c), pad_t + ph, fill=t["dz_circle"], dash=(2, 2))
        if dz_e > 0:
            ex = max(dz_c, 127 - dz_e)
            c.create_rectangle(px(ex), pad_t, px(127), pad_t + ph, fill=t["surface"], outline="")
            c.create_line(px(ex), pad_t, px(ex), pad_t + ph, fill=t["edge_circle"], dash=(2, 2))

        # Linear reference line
        c.create_line(px(dz_c), py(0), px(max(dz_c + 1, 127 - dz_e)), py(max_spd), fill=t["crosshair"], dash=(3, 3))

        # Plot actual Betaflight Super Rate + Expo curve
        pts: List[float] = []
        for d in range(0, 128, 2):
            vx, _ = compute_mouse_velocity(128 + d, 128, dz_c, dz_e, max_spd, sr, expo)
            pts.extend((px(d), py(vx)))
        vx_end, _ = compute_mouse_velocity(255, 128, dz_c, dz_e, max_spd, sr, expo)
        pts.extend((px(127), py(vx_end)))
        c.create_line(*pts, fill=t["accent"], width=2, smooth=True)
        c.create_text(pad_l + 4, pad_t + 6, text=f"{int(max_spd)}", anchor="w", fill=t["fg_muted"], font=("Consolas", 7))
        c.create_text(w - pad_r - 2, h - 5, text="127", anchor="e", fill=t["fg_muted"], font=("Consolas", 7))

    def _on_param_change(self, _val=None) -> None:
        if self._loading_ui:
            return
        self._update_param_labels()
        s = self.config_mgr.data["settings"]
        s["deadzone_center"] = int(self.dz_center_scale.get())
        s["deadzone_edge"] = int(self.dz_edge_scale.get())
        s["mouse_max_speed"] = float(self.speed_scale.get())
        s["mouse_super_rate"] = round(float(self.sr_scale.get()), 2)
        s["mouse_expo"] = round(float(self.expo_scale.get()), 2)
        try:
            s["debounce_ms"] = max(0, min(300, int(self.debounce_var.get())))
            s["cooldown_ms"] = max(0, min(500, int(self.cooldown_var.get())))
        except Exception:
            pass
        self.config_mgr.save()
        self.on_settings_changed()

    def _reset_all_defaults(self) -> None:
        s = self.config_mgr.data["settings"]
        s.update(DEFAULT_DEADZONE_SETTINGS)
        s.update(DEFAULT_MOUSE_SETTINGS)
        s.update(DEFAULT_KEYMAP_FILTER_SETTINGS)
        self.config_mgr.save()
        self._load_settings_to_ui()
        self.on_settings_changed()

    def _refresh_profile_list(self) -> None:
        self.profile_listbox.delete(0, tk.END)
        dp = self.config_mgr.data["default_profile"]
        self.profile_listbox.insert(tk.END, f"{self._t('default_tag')} {self._profile_display_name(dp, True)}")
        for prof in self.config_mgr.data.get("app_profiles", []):
            exe = os.path.basename(prof.get("exe_path", ""))
            self.profile_listbox.insert(tk.END, f"{prof.get('name', exe)} ({exe})")
        sel = 0 if self._selected_profile_idx < 0 else self._selected_profile_idx + 1
        if sel < self.profile_listbox.size():
            self.profile_listbox.selection_set(sel)

    def _on_profile_select(self, _evt=None) -> None:
        sel = self.profile_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        self._selected_profile_idx = -1 if idx == 0 else idx - 1
        self._refresh_mapping_table()

    def _on_prof_mode_selected(self, _evt=None) -> None:
        prof = self._current_editing_profile()
        idx = self.prof_mode_combo.current()
        if idx in (0, 1):
            prof["mode"] = MODE_MOUSE if idx == 0 else MODE_KEYMAP
            self.config_mgr.save()

    def refresh_editing_profile_mode(self) -> None:
        prof = self._current_editing_profile()
        pmode = prof.get("mode", MODE_MOUSE)
        self.prof_mode_combo.current(0 if pmode == MODE_MOUSE else 1)

    def _refresh_mapping_table(self) -> None:
        prof = self._current_editing_profile()
        if self._selected_profile_idx < 0:
            self.editing_prof_var.set(self._t("editing_default", name=self._profile_display_name(prof, True)))
            self.editing_path_var.set(self._t("prof_path_default"))
        else:
            self.editing_prof_var.set(self._t("editing_app", name=prof.get("name", "")))
            self.editing_path_var.set(prof.get("exe_path", ""))
        self.refresh_editing_profile_mode()

        for item in self.mouse_tree.get_children():
            self.mouse_tree.delete(item)
        mb = prof.get("mouse_buttons", {})
        for key in ("ok", "back"):
            self.mouse_tree.insert(
                "", tk.END, iid=key, values=(get_input_label(key, self.lang), format_steps(mb.get(key, []), self.lang))
            )

        for item in self.km_tree.get_children():
            self.km_tree.delete(item)
        mp = prof.get("mappings", {})
        for key in INPUT_KEYS:
            self.km_tree.insert(
                "", tk.END, iid=key, values=(get_input_label(key, self.lang), format_steps(mp.get(key, []), self.lang))
            )

    def _on_edit_mouse_button(self, _evt=None) -> None:
        sel = self.mouse_tree.selection()
        if not sel:
            return
        key = sel[0]
        prof = self._current_editing_profile()
        cur = prof.setdefault("mouse_buttons", {}).get(key, [])

        def save_cb(new_steps):
            prof["mouse_buttons"][key] = new_steps
            self.config_mgr.save()
            self._refresh_mapping_table()

        ActionEditorDialog(
            self.root,
            self.lang,
            self.theme,
            f"{self._t('osd_mouse')} - {get_input_label(key, self.lang)}",
            cur,
            save_cb,
            auto_record=True,
        )

    def _on_edit_keymap_input(self, _evt=None) -> None:
        self._edit_selected_keymap(auto_record=True)

    def _edit_selected_keymap(self, auto_record: bool = False) -> None:
        sel = self.km_tree.selection()
        if not sel:
            messagebox.showinfo(self._t("msg_info"), self._t("msg_select_row"), parent=self.root)
            return
        key = sel[0]
        prof = self._current_editing_profile()
        cur = prof.setdefault("mappings", {}).get(key, [])

        def save_cb(new_steps):
            prof["mappings"][key] = new_steps
            self.config_mgr.save()
            self._refresh_mapping_table()

        ActionEditorDialog(
            self.root, self.lang, self.theme, get_input_label(key, self.lang), cur, save_cb, auto_record=auto_record
        )

    def _add_profile_browse(self) -> None:
        exe_path = filedialog.askopenfilename(
            parent=self.root,
            title=self._t("msg_browse_title"),
            filetypes=[("Executable", "*.exe"), ("All Files", "*.*")],
        )
        if not exe_path:
            return
        default_name = os.path.splitext(os.path.basename(exe_path))[0]
        name = simpledialog.askstring(
            self._t("msg_prof_name_title"),
            self._t("msg_prof_name_prompt"),
            initialvalue=default_name,
            parent=self.root,
        )
        if not name:
            return
        self.config_mgr.add_app_profile(name.strip(), exe_path)
        self._selected_profile_idx = len(self.config_mgr.data["app_profiles"]) - 1
        self._refresh_profile_list()
        self._refresh_mapping_table()

    def _add_profile_capture(self) -> None:
        def do_capture():
            exe_path = self.get_foreground_exe()
            if not exe_path:
                messagebox.showwarning(self._t("msg_warn"), self._t("msg_capture_fail"), parent=self.root)
                return
            name = os.path.splitext(os.path.basename(exe_path))[0] or "App"
            self.config_mgr.add_app_profile(name, exe_path)
            self._selected_profile_idx = len(self.config_mgr.data["app_profiles"]) - 1
            self._refresh_profile_list()
            self._refresh_mapping_table()
            self.on_show_osd(self._t("msg_capture_ok"), f"{name} ({os.path.basename(exe_path)})", 1200)

        def countdown(sec: int) -> None:
            if sec <= 0:
                do_capture()
                return
            self.on_show_osd(self._t("osd_capture_title", sec=sec), self._t("osd_capture_sub"), 1050)
            self.root.after(1000, lambda: countdown(sec - 1))

        countdown(3)

    def _delete_profile(self) -> None:
        if self._selected_profile_idx < 0:
            messagebox.showinfo(self._t("msg_info"), self._t("msg_del_default"), parent=self.root)
            return
        self.config_mgr.remove_app_profile(self._selected_profile_idx)
        self._selected_profile_idx = -1
        self._refresh_profile_list()
        self._refresh_mapping_table()

    def update_telemetry(
        self,
        x: int,
        y: int,
        ok: bool,
        back: bool,
        menu: bool,
        active_dir: Optional[str],
        mode: str,
    ) -> None:
        """Update live joystick crosshair, 4-direction badges, and button indicators."""
        t = self.theme
        cx = 70.0 + ((x - 128) / 128.0) * 46.0
        cy = 70.0 + ((y - 128) / 128.0) * 46.0
        self.joy_canvas.coords(self._joy_dot_id, cx - 5, cy - 5, cx + 5, cy + 5)

        s = self.config_mgr.data["settings"]
        r_val = s.get("deadzone_center", 60)
        edge_val = s.get("deadzone_edge", 0)
        outer_px = (max(0, 127 - edge_val) / 128.0) * 46.0
        self.joy_canvas.coords(self._edge_circle_id, 70 - outer_px, 70 - outer_px, 70 + outer_px, 70 + outer_px)
        self.joy_canvas.itemconfigure(self._edge_circle_id, state="normal" if mode == MODE_MOUSE else "hidden")
        r_px = (r_val / 128.0) * 46.0
        self.joy_canvas.coords(self._dz_circle_id, 70 - r_px, 70 - r_px, 70 + r_px, 70 + r_px)

        for dkey, (rect_id, txt_id) in self._dir_badges.items():
            is_hit = active_dir == dkey
            self.joy_canvas.itemconfigure(
                rect_id,
                fill=t["hit_bg"] if is_hit else t["badge_bg"],
                outline=t["hit_bg"] if is_hit else t["border"],
            )
            self.joy_canvas.itemconfigure(txt_id, fill="white" if is_hit else t["badge_fg"])

        self.xy_var.set(f"X: {x:3d}   Y: {y:3d}")

        self._lbl_ok.config(bg=t["hit_bg"] if ok else t["badge_bg"], fg="white" if ok else t["badge_fg"])
        self._lbl_back.config(bg=t["hit_bg"] if back else t["badge_bg"], fg="white" if back else t["badge_fg"])
        self._lbl_menu.config(bg=t["menu_bg"] if menu else t["badge_bg"], fg="white" if menu else t["badge_fg"])

    def update_ble_status(self, status: str, battery: Optional[int]) -> None:
        self._last_ble_status = (status, battery)
        if status == "connected":
            msg = (
                self._t("status_connected_bat", bat=battery)
                if battery is not None
                else self._t("status_connected")
            )
        else:
            msg = self._t(f"status_{status}")
        self.ble_status_var.set(msg)

    def update_mode(self, mode: str) -> None:
        self._last_mode = mode
        self.mode_var.set(self._t("mode_mouse") if mode == MODE_MOUSE else self._t("mode_keymap"))

    def update_foreground(self, exe_path: Optional[str], active_prof_name: str) -> None:
        self._last_fg = (exe_path, active_prof_name)
        exe_disp = exe_path if exe_path else "-"
        prof_disp = (
            self._t("default_profile_name")
            if active_prof_name in ("Default", "默认配置", "默认配置 (兜底)")
            else active_prof_name
        )
        self.fg_var.set(self._t("fg_bar", prof=prof_disp, exe=exe_disp))
