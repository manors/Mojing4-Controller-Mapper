"""Main entry point for the Mojing4 Windows Mapper application."""

import ctypes
import queue
import sys
import threading
import time
import tkinter as tk
from typing import Optional

from PIL import Image, ImageDraw
import pystray

from ble_worker import BleWorker
from config_manager import ConfigManager
from gui import MainWindow
from i18n import tr
from osd import ModeOSD
from protocol import Mojing4State
from state_machine import (
    MODE_KEYMAP,
    MODE_MOUSE,
    ControllerStateMachine,
    classify_direction,
    compute_mouse_velocity,
)
from theme import detect_system_theme
from win_input import (
    execute_steps,
    get_foreground_exe_path,
    get_windows_keyboard_repeat,
    is_autostart_enabled,
    move_mouse_rel,
    set_autostart,
)


def _create_tray_icon_image() -> Image.Image:
    img = Image.new("RGBA", (64, 64), (30, 30, 46, 255))
    draw = ImageDraw.Draw(img)
    draw.ellipse((10, 10, 54, 54), fill=(137, 180, 250, 255))
    draw.ellipse((24, 24, 40, 40), fill=(30, 30, 46, 255))
    return img


class Mojing4App:
    """Coordinates BLE worker, state machine, mouse tick, OSD, GUI, and tray."""

    def __init__(self) -> None:
        self.root = tk.Tk()
        self.config_mgr = ConfigManager()
        s = self.config_mgr.data["settings"]

        rep_delay, rep_interval = get_windows_keyboard_repeat()
        self.sm = ControllerStateMachine(
            initial_mode=s.get("initial_mode", MODE_MOUSE),
            dir_threshold=s.get("deadzone_center", 60),
            debounce_ms=s.get("debounce_ms", 35),
            cooldown_ms=s.get("cooldown_ms", 120),
            repeat_delay_ms=rep_delay,
            repeat_interval_ms=rep_interval,
        )

        self._packet_queue: "queue.Queue[Mojing4State]" = queue.Queue()
        self._status_queue: "queue.Queue[tuple]" = queue.Queue()

        self._frac_x = 0.0
        self._frac_y = 0.0
        self._mouse_stop_event = threading.Event()
        self._mouse_thread: Optional[threading.Thread] = None
        self._active_profile = self.config_mgr.data["default_profile"]
        self.sm.mode = self._active_profile.get("mode", s.get("initial_mode", MODE_MOUSE))
        self._last_fg_exe: Optional[str] = None
        self._last_fg_check = 0.0
        self._last_pkt = Mojing4State(128, 128, False, False, False)

        self.osd = ModeOSD(self.root, theme=detect_system_theme())
        self.window = MainWindow(
            self.root,
            self.config_mgr,
            on_toggle_mode=self.toggle_mode_manual,
            on_settings_changed=self._sync_sm_settings,
            on_device_changed=self._on_device_changed,
            on_language_changed=self._on_language_changed,
            on_show_osd=self.osd.show,
            get_foreground_exe=get_foreground_exe_path,
        )
        self.window.update_mode(self.sm.mode)

        self.ble = BleWorker(
            on_packet=self._packet_queue.put,
            on_status=lambda st, bat: self._status_queue.put((st, bat)),
            target_address=s.get("device_address", ""),
            target_name=s.get("device_name", "Mojing4"),
        )

        self.tray: Optional[pystray.Icon] = None
        self.root.protocol("WM_DELETE_WINDOW", self._hide_to_tray)
        # Start minimized to system tray by default
        self.root.withdraw()

    def _lang(self) -> str:
        return self.config_mgr.data["settings"].get("language", "en")

    def _on_language_changed(self, _lang: str) -> None:
        if self.tray:
            self.tray.menu = self._build_tray_menu()
            self.tray.title = tr(self._lang(), "tray_title")

    def _sync_sm_settings(self) -> None:
        s = self.config_mgr.data["settings"]
        self.sm.dir_threshold = s.get("deadzone_center", 60)
        self.sm.debounce_ms = s.get("debounce_ms", 35)
        self.sm.cooldown_ms = s.get("cooldown_ms", 120)
        self._refresh_telemetry()

    def _on_device_changed(self, address: str, name: str) -> None:
        self.sm.reset_state()
        self._frac_x = 0.0
        self._frac_y = 0.0
        self._last_pkt = Mojing4State(128, 128, False, False, False)
        self._refresh_telemetry()
        self.ble.set_target(address, name)

    def toggle_mode_manual(self) -> None:
        next_mode = MODE_KEYMAP if self.sm.mode == MODE_MOUSE else MODE_MOUSE
        self.sm.set_mode(next_mode)
        self._frac_x = 0.0
        self._frac_y = 0.0
        self._on_mode_changed(next_mode)

    def _on_mode_changed(self, new_mode: str, save_to_profile: bool = True) -> None:
        self._frac_x = 0.0
        self._frac_y = 0.0
        if save_to_profile:
            self._active_profile["mode"] = new_mode
            self.config_mgr.save()
        self.window.update_mode(new_mode)
        self.window.refresh_editing_profile_mode()
        self._refresh_telemetry()
        lang = self._lang()
        title = tr(lang, "osd_mouse") if new_mode == MODE_MOUSE else tr(lang, "osd_keymap")
        prof_name = self._active_profile.get("name", tr(lang, "default_profile_name"))
        if prof_name in ("Default", "默认配置", "默认配置 (兜底)"):
            prof_name = tr(lang, "default_profile_name")
        self.osd.show(title, tr(lang, "osd_profile", name=prof_name), duration_ms=1000)

    def _refresh_telemetry(self) -> None:
        if self.root.state() == "withdrawn":
            return
        p = self._last_pkt
        if self.sm.mode == MODE_KEYMAP:
            active_dir = self.sm.active_dir
        else:
            dz_c = self.config_mgr.data["settings"].get("deadzone_center", 60)
            active_dir = classify_direction(self.sm.x, self.sm.y, max(1, dz_c))
        self.window.update_telemetry(
            x=self.sm.x,
            y=self.sm.y,
            ok=p.ok,
            back=p.back,
            menu=p.menu,
            active_dir=active_dir,
            mode=self.sm.mode,
        )

    def _dispatch_action(self, input_id: str) -> None:
        prof = self._active_profile
        if self.sm.mode == MODE_MOUSE:
            steps = prof.get("mouse_buttons", {}).get(input_id, [])
        else:
            steps = prof.get("mappings", {}).get(input_id, [])
        if not steps:
            return
        delay_ms = self.config_mgr.data["settings"].get("step_delay_ms", 30)
        threading.Thread(target=execute_steps, args=(list(steps), delay_ms), daemon=True).start()

    def _tick_loop(self) -> None:
        now = time.monotonic()
        dirty_telemetry = False

        while not self._status_queue.empty():
            st, bat = self._status_queue.get_nowait()
            self.window.update_ble_status(st, bat)
            if st == "disconnected":
                self.sm.reset_state()
                self._frac_x = 0.0
                self._frac_y = 0.0
                self._last_pkt = Mojing4State(128, 128, False, False, False)
                dirty_telemetry = True

        while not self._packet_queue.empty():
            pkt = self._packet_queue.get_nowait()
            self._last_pkt = pkt
            dirty_telemetry = True
            events = self.sm.update(pkt, now)
            for ev_type, val in events:
                if ev_type == "mode_changed":
                    self._on_mode_changed(val)
                elif ev_type == "trigger":
                    self._dispatch_action(val)

        prev_active = self.sm.active_dir
        for ev_type, val in self.sm.tick(now):
            if ev_type == "trigger":
                self._dispatch_action(val)
        if self.sm.active_dir != prev_active:
            dirty_telemetry = True

        if dirty_telemetry:
            self._refresh_telemetry()

        if (now - self._last_fg_check) >= 0.30:
            self._last_fg_check = now
            exe_path = get_foreground_exe_path()
            if exe_path != self._last_fg_exe:
                self._last_fg_exe = exe_path
                new_prof = self.config_mgr.match_profile(exe_path)
                prof_changed = new_prof is not self._active_profile
                self._active_profile = new_prof
                self.window.update_foreground(exe_path, new_prof.get("name", "Default"))
                if prof_changed:
                    target_mode = new_prof.get("mode", MODE_MOUSE)
                    if target_mode != self.sm.mode:
                        self.sm.set_mode(target_mode)
                        self._on_mode_changed(target_mode, save_to_profile=False)

        self.root.after(12, self._tick_loop)

    def _mouse_loop(self) -> None:
        """Dedicated 125Hz (8ms) high-precision mouse movement loop."""
        if sys.platform == "win32":
            try:
                ctypes.windll.winmm.timeBeginPeriod(1)
            except Exception:
                pass
        try:
            interval = 0.008  # 125Hz
            while not self._mouse_stop_event.is_set():
                t0 = time.perf_counter()
                if self.sm.mode == MODE_MOUSE:
                    s = self.config_mgr.data["settings"]
                    dz_center = s.get("deadzone_center", 60)
                    dz_edge = s.get("deadzone_edge", 0)
                    max_speed = s.get("mouse_max_speed", 50.0)
                    super_rate = s.get("mouse_super_rate", 0.75)
                    expo = s.get("mouse_expo", 0.40)
                    vx, vy = compute_mouse_velocity(
                        self.sm.x, self.sm.y, dz_center, dz_edge, max_speed, super_rate, expo
                    )
                    if vx != 0.0 or vy != 0.0:
                        self._frac_x += vx
                        self._frac_y += vy
                        ix = int(self._frac_x)
                        iy = int(self._frac_y)
                        if ix != 0 or iy != 0:
                            self._frac_x -= ix
                            self._frac_y -= iy
                            move_mouse_rel(ix, iy)
                    else:
                        self._frac_x = 0.0
                        self._frac_y = 0.0
                elapsed = time.perf_counter() - t0
                rem = interval - elapsed
                if rem > 0:
                    time.sleep(rem)
        finally:
            if sys.platform == "win32":
                try:
                    ctypes.windll.winmm.timeEndPeriod(1)
                except Exception:
                    pass

    def _hide_to_tray(self) -> None:
        self.root.withdraw()

    def _show_from_tray(self, _icon=None, _item=None) -> None:
        self.root.after(0, self._do_show_window)

    def _do_show_window(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self._refresh_telemetry()

    def _quit_app(self, _icon=None, _item=None) -> None:
        # Dispatch shutdown onto main Tk thread so pystray callback returns immediately
        self.root.after(0, self._shutdown_on_main_thread)

    def _shutdown_on_main_thread(self) -> None:
        self._mouse_stop_event.set()
        self.ble.stop()
        if self.tray:
            try:
                self.tray.stop()
            except Exception:
                pass
        self.root.destroy()

    def _toggle_autostart(self, _icon=None, _item=None) -> None:
        set_autostart(not is_autostart_enabled())

    def _build_tray_menu(self) -> pystray.Menu:
        lang = self._lang()
        return pystray.Menu(
            pystray.MenuItem(tr(lang, "tray_open"), self._show_from_tray, default=True),
            pystray.MenuItem(tr(lang, "tray_toggle"), lambda: self.root.after(0, self.toggle_mode_manual)),
            pystray.MenuItem(
                tr(lang, "tray_autostart"),
                self._toggle_autostart,
                checked=lambda _item: is_autostart_enabled(),
            ),
            pystray.MenuItem(tr(lang, "tray_quit"), self._quit_app),
        )

    def _start_tray(self) -> None:
        self.tray = pystray.Icon(
            "mojing4", _create_tray_icon_image(), tr(self._lang(), "tray_title"), self._build_tray_menu()
        )
        threading.Thread(target=self.tray.run, daemon=True).start()

    def run(self) -> None:
        self._start_tray()
        self.ble.start()
        self._mouse_thread = threading.Thread(target=self._mouse_loop, daemon=True)
        self._mouse_thread.start()
        self.root.after(12, self._tick_loop)
        self.root.mainloop()


if __name__ == "__main__":
    Mojing4App().run()
