"""Windows Win32 SendInput injector and foreground process path detector."""

import ctypes
import os
import sys
import time
from typing import Any, Dict, List, Optional

IS_WINDOWS = sys.platform == "win32"

# Virtual Key Code table (Windows VK_*)
VK_MAP: Dict[str, int] = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "shift": 0x10,
    "lshift": 0xA0,
    "rshift": 0xA1,
    "ctrl": 0x11,
    "control": 0x11,
    "lctrl": 0xA2,
    "rctrl": 0xA3,
    "alt": 0x12,
    "lalt": 0xA4,
    "ralt": 0xA5,
    "pause": 0x13,
    "capslock": 0x14,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "page_up": 0x21,
    "pagedown": 0x22,
    "page_down": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "printscreen": 0x2C,
    "insert": 0x2D,
    "delete": 0x2E,
    "win": 0x5B,
    "lwin": 0x5B,
    "rwin": 0x5C,
    "apps": 0x5D,
    "numlock": 0x90,
    "scrolllock": 0x91,
    "volume_mute": 0xAD,
    "volume_down": 0xAE,
    "volume_up": 0xAF,
    "media_next": 0xB0,
    "media_prev": 0xB1,
    "media_stop": 0xB2,
    "media_play_pause": 0xB3,
    ";": 0xBA,
    "=": 0xBB,
    ",": 0xBC,
    "-": 0xBD,
    ".": 0xBE,
    "/": 0xBF,
    "`": 0xC0,
    "[": 0xDB,
    "\\": 0xDC,
    "]": 0xDD,
    "'": 0xDE,
}

for _c in "abcdefghijklmnopqrstuvwxyz":
    VK_MAP[_c] = ord(_c.upper())
for _d in "0123456789":
    VK_MAP[_d] = ord(_d)
for _i in range(1, 25):
    VK_MAP[f"f{_i}"] = 0x6F + _i

EXTENDED_VKS = {
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28,
    0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0xA3, 0xA5,
}

if IS_WINDOWS:
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    INPUT_MOUSE = 0
    INPUT_KEYBOARD = 1

    KEYEVENTF_EXTENDEDKEY = 0x0001
    KEYEVENTF_KEYUP = 0x0002

    MOUSEEVENTF_MOVE = 0x0001
    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_RIGHTDOWN = 0x0008
    MOUSEEVENTF_RIGHTUP = 0x0010
    MOUSEEVENTF_MIDDLEDOWN = 0x0020
    MOUSEEVENTF_MIDDLEUP = 0x0040
    MOUSEEVENTF_XDOWN = 0x0080
    MOUSEEVENTF_XUP = 0x0100
    MOUSEEVENTF_WHEEL = 0x0800

    XBUTTON1 = 0x0001
    XBUTTON2 = 0x0002
    WHEEL_DELTA = 120

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    ULONG_PTR = ctypes.POINTER(ctypes.c_ulong)

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]

    def _send_inputs(inputs: List[INPUT]) -> None:
        if not inputs:
            return
        arr = (INPUT * len(inputs))(*inputs)
        user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))

    def _kb_input(vk: int, key_up: bool = False) -> INPUT:
        flags = KEYEVENTF_KEYUP if key_up else 0
        if vk in EXTENDED_VKS:
            flags |= KEYEVENTF_EXTENDEDKEY
        scan = user32.MapVirtualKeyW(vk, 0)
        return INPUT(
            type=INPUT_KEYBOARD,
            union=_INPUT_UNION(ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=None)),
        )

    def _mouse_input(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
        return INPUT(
            type=INPUT_MOUSE,
            union=_INPUT_UNION(
                mi=MOUSEINPUT(dx=dx, dy=dy, mouseData=data, dwFlags=flags, time=0, dwExtraInfo=None)
            ),
        )


def move_mouse_rel(dx: int, dy: int) -> None:
    if not IS_WINDOWS or (dx == 0 and dy == 0):
        return
    _send_inputs([_mouse_input(MOUSEEVENTF_MOVE, dx=dx, dy=dy)])


def send_key_event(key: str, key_up: bool) -> None:
    """Press or release a single key."""
    if not IS_WINDOWS or not key:
        return
    vk = VK_MAP.get(key.lower())
    if vk is not None:
        _send_inputs([_kb_input(vk, key_up=key_up)])


def send_key_combo(keys: List[str]) -> None:
    """Press all keys in `keys` in order, then release in reverse order."""
    if not IS_WINDOWS or not keys:
        return
    vks = []
    for k in keys:
        vk = VK_MAP.get(k.lower())
        if vk is not None:
            vks.append(vk)
    if not vks:
        return
    downs = [_kb_input(vk, key_up=False) for vk in vks]
    ups = [_kb_input(vk, key_up=True) for vk in reversed(vks)]
    _send_inputs(downs + ups)


def send_mouse_event(button: str, is_up: bool) -> None:
    """Press or release a mouse button."""
    if not IS_WINDOWS or not button:
        return
    if button == "left":
        _send_inputs([_mouse_input(MOUSEEVENTF_LEFTUP if is_up else MOUSEEVENTF_LEFTDOWN)])
    elif button == "right":
        _send_inputs([_mouse_input(MOUSEEVENTF_RIGHTUP if is_up else MOUSEEVENTF_RIGHTDOWN)])
    elif button == "middle":
        _send_inputs([_mouse_input(MOUSEEVENTF_MIDDLEUP if is_up else MOUSEEVENTF_MIDDLEDOWN)])
    elif button == "x1":
        _send_inputs([_mouse_input(MOUSEEVENTF_XUP if is_up else MOUSEEVENTF_XDOWN, data=XBUTTON1)])
    elif button == "x2":
        _send_inputs([_mouse_input(MOUSEEVENTF_XUP if is_up else MOUSEEVENTF_XDOWN, data=XBUTTON2)])


def send_mouse_action(button: str) -> None:
    if not IS_WINDOWS:
        return
    if button == "left_click":
        _send_inputs([_mouse_input(MOUSEEVENTF_LEFTDOWN), _mouse_input(MOUSEEVENTF_LEFTUP)])
    elif button == "right_click":
        _send_inputs([_mouse_input(MOUSEEVENTF_RIGHTDOWN), _mouse_input(MOUSEEVENTF_RIGHTUP)])
    elif button == "middle_click":
        _send_inputs([_mouse_input(MOUSEEVENTF_MIDDLEDOWN), _mouse_input(MOUSEEVENTF_MIDDLEUP)])
    elif button == "double_click":
        _send_inputs([
            _mouse_input(MOUSEEVENTF_LEFTDOWN), _mouse_input(MOUSEEVENTF_LEFTUP),
            _mouse_input(MOUSEEVENTF_LEFTDOWN), _mouse_input(MOUSEEVENTF_LEFTUP),
        ])
    elif button == "scroll_up":
        _send_inputs([_mouse_input(MOUSEEVENTF_WHEEL, data=WHEEL_DELTA)])
    elif button == "scroll_down":
        _send_inputs([_mouse_input(MOUSEEVENTF_WHEEL, data=(-WHEEL_DELTA) & 0xFFFFFFFF)])
    elif button == "xbutton1":
        _send_inputs([
            _mouse_input(MOUSEEVENTF_XDOWN, data=XBUTTON1),
            _mouse_input(MOUSEEVENTF_XUP, data=XBUTTON1),
        ])
    elif button == "xbutton2":
        _send_inputs([
            _mouse_input(MOUSEEVENTF_XDOWN, data=XBUTTON2),
            _mouse_input(MOUSEEVENTF_XUP, data=XBUTTON2),
        ])


def execute_steps(steps: List[Dict[str, Any]], step_delay_ms: int = 30) -> None:
    """Execute a sequence of key/combo/mouse steps."""
    if not steps:
        return
    delay_s = max(0, step_delay_ms) / 1000.0
    for idx, step in enumerate(steps):
        stype = step.get("type")
        if stype == "key":
            send_key_combo(step.get("keys", []))
        elif stype == "key_down":
            send_key_event(step.get("key", ""), key_up=False)
        elif stype == "key_up":
            send_key_event(step.get("key", ""), key_up=True)
        elif stype == "mouse":
            send_mouse_action(step.get("button", ""))
        elif stype == "mouse_down":
            send_mouse_event(step.get("button", ""), is_up=False)
        elif stype == "mouse_up":
            send_mouse_event(step.get("button", ""), is_up=True)
        if idx < len(steps) - 1 and delay_s > 0:
            time.sleep(delay_s)


def get_foreground_exe_path() -> Optional[str]:
    """Return full executable path of the current Windows foreground window."""
    if not IS_WINDOWS:
        return None
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return None
    try:
        buf_len = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(1024)
        ok = kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_len))
        if ok:
            return buf.value
        return None
    finally:
        kernel32.CloseHandle(handle)


def get_windows_keyboard_repeat() -> tuple:
    """Return (repeat_delay_ms, repeat_interval_ms) synced with Windows Keyboard settings."""
    if not IS_WINDOWS:
        return (500, 33)
    try:
        SPI_GETKEYBOARDSPEED = 0x000A
        SPI_GETKEYBOARDDELAY = 0x0016
        delay_val = wintypes.DWORD(1)
        speed_val = wintypes.DWORD(31)
        user32.SystemParametersInfoW(SPI_GETKEYBOARDDELAY, 0, ctypes.byref(delay_val), 0)
        user32.SystemParametersInfoW(SPI_GETKEYBOARDSPEED, 0, ctypes.byref(speed_val), 0)
        # Delay 0..3 -> 250ms..1000ms
        delay_ms = (min(3, max(0, int(delay_val.value))) + 1) * 250
        # Speed 0..31 -> ~2.5Hz (400ms) .. ~30Hz (33ms)
        spd = min(31, max(0, int(speed_val.value)))
        rate_hz = 2.5 + (spd / 31.0) * 27.5
        interval_ms = max(20, int(round(1000.0 / rate_hz)))
        return (delay_ms, interval_ms)
    except Exception:
        return (500, 33)


_RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
_AUTOSTART_NAME = "Mojing4Mapper"


def _autostart_command() -> str:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    entry = os.path.join(base_dir, "main.pyw")
    py_exe = sys.executable
    if py_exe.lower().endswith("python.exe"):
        candidate = py_exe[:-10] + "pythonw.exe"
        if os.path.exists(candidate):
            py_exe = candidate
    return f'"{py_exe}" "{entry}"'


def is_autostart_enabled() -> bool:
    if not IS_WINDOWS:
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, _AUTOSTART_NAME)
            return bool(val)
    except Exception:
        return False


def set_autostart(enabled: bool) -> bool:
    if not IS_WINDOWS:
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, _AUTOSTART_NAME, 0, winreg.REG_SZ, _autostart_command())
            else:
                try:
                    winreg.DeleteValue(key, _AUTOSTART_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False
