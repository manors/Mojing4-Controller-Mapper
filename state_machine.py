"""Controller state machine for Mouse Mode and Keymap Mode (release-triggered)."""

import math
from typing import List, Optional, Tuple

from protocol import Mojing4State

MODE_MOUSE = "mouse"
MODE_KEYMAP = "keymap"

# 4-way sector order for atan2(dy, dx) in screen coordinates (+x=right, +y=down)
SECTOR_DIRS = (
    "right",
    "down",
    "left",
    "up",
)

ALL_DIR_KEYS = (
    "up",
    "down",
    "left",
    "right",
)


def compute_mouse_velocity(
    x: int,
    y: int,
    center_deadzone: int = 60,
    edge_deadzone: int = 0,
    max_speed: float = 50.0,
    super_rate: float = 0.75,
    expo: float = 0.40,
) -> Tuple[float, float]:
    """Compute Betaflight-style Super Rate + RC Expo mouse velocity (vx, vy).

    - r <= center_deadzone: 0 (stationary)
    - r >= 127 - edge_deadzone: max_speed
    - Between: rc in (0, 1) after subtracting center_deadzone:
        rc_exp = rc * (1 - expo + expo * rc^2)
        super_factor = (1 - super_rate) / (1 - rc * super_rate)
        speed = rc_exp * super_factor * max_speed
    """
    dx = float(x - 128)
    dy = float(y - 128)
    r = math.hypot(dx, dy)
    if r <= center_deadzone or r == 0.0:
        return (0.0, 0.0)
    outer_r = 127.0 - max(0, edge_deadzone)
    if r >= outer_r or outer_r <= center_deadzone:
        rc = 1.0
    else:
        rc = (r - center_deadzone) / (outer_r - center_deadzone)

    sr = min(0.92, max(0.0, super_rate))
    ex = min(1.0, max(0.0, expo))
    rc_exp = rc * ((1.0 - ex) + ex * (rc * rc))
    super_factor = (1.0 - sr) / (1.0 - rc * sr)
    speed = rc_exp * super_factor * max_speed
    return (dx / r * speed, dy / r * speed)


def classify_direction(x: int, y: int, threshold: int = 45) -> Optional[str]:
    """Map (x, y) around center (128, 128) to one of 4 directions or None."""
    dx = x - 128
    dy = y - 128
    if math.hypot(dx, dy) < threshold:
        return None
    angle = math.degrees(math.atan2(dy, dx))
    sector = int(((angle + 45.0) % 360.0) // 90.0)
    return SECTOR_DIRS[sector]


class ControllerStateMachine:
    """Tracks Mojing4 button and joystick states with mode switching and filtering.

    Events returned by update() and tick():
    - ("mode_changed", new_mode)
    - ("trigger", input_id)   where input_id in {"ok", "back", *ALL_DIR_KEYS}
    """

    def __init__(
        self,
        initial_mode: str = MODE_MOUSE,
        dir_threshold: int = 45,
        debounce_ms: int = 35,
        cooldown_ms: int = 120,
        repeat_delay_ms: int = 500,
        repeat_interval_ms: int = 33,
    ) -> None:
        self.mode = initial_mode
        self.dir_threshold = dir_threshold
        self.debounce_ms = debounce_ms
        self.cooldown_ms = cooldown_ms
        self.repeat_delay_ms = repeat_delay_ms
        self.repeat_interval_ms = repeat_interval_ms

        self.x = 128
        self.y = 128
        self._ok_pressed = False
        self._back_pressed = False
        self._menu_pressed = False

        self.raw_dir: Optional[str] = None
        self.active_dir: Optional[str] = None
        self._pending_dir: Optional[str] = None
        self._pending_since: float = 0.0
        self._cooldown_until: float = 0.0
        self._next_repeat_at: float = 0.0

    def reset_state(self) -> None:
        """Reset all button/joystick states (called on mode switch or disconnect)."""
        self.x = 128
        self.y = 128
        self._ok_pressed = False
        self._back_pressed = False
        self._menu_pressed = False
        self.raw_dir = None
        self.active_dir = None
        self._pending_dir = None
        self._pending_since = 0.0
        self._cooldown_until = 0.0
        self._next_repeat_at = 0.0

    def reset_state(self) -> None:
        """Reset all button/joystick states (called on mode switch or disconnect)."""
        self.x = 128
        self.y = 128
        self._ok_pressed = False
        self._back_pressed = False
        self._menu_pressed = False
        self.raw_dir = None
        self.active_dir = None
        self._pending_dir = None
        self._pending_since = 0.0
        self._cooldown_until = 0.0

    def set_mode(self, new_mode: str) -> None:
        if new_mode in (MODE_MOUSE, MODE_KEYMAP):
            self.mode = new_mode
            self.reset_state()

    def update(self, pkt: Mojing4State, now: float) -> List[Tuple[str, str]]:
        """Process a newly received Mojing4State packet at timestamp `now` (seconds)."""
        events: List[Tuple[str, str]] = []

        # Menu button: hardware sends Menu=1 on release, then Menu=0 ~170ms later.
        # Trigger mode toggle on Menu release (1 -> 0) and reset state machine.
        if pkt.menu:
            self._menu_pressed = True
        elif self._menu_pressed:
            self._menu_pressed = False
            next_mode = MODE_KEYMAP if self.mode == MODE_MOUSE else MODE_MOUSE
            self.mode = next_mode
            self.reset_state()
            events.append(("mode_changed", next_mode))
            return events

        # Always update latest joystick coordinates
        self.x = pkt.x
        self.y = pkt.y

        # Physical buttons (OK, Back): release-triggered, immune to X/Y jitter
        if pkt.ok:
            self._ok_pressed = True
        elif self._ok_pressed:
            self._ok_pressed = False
            events.append(("trigger", "ok"))

        if pkt.back:
            self._back_pressed = True
        elif self._back_pressed:
            self._back_pressed = False
            events.append(("trigger", "back"))

        # Virtual 8-direction joystick in Keymap Mode
        if self.mode == MODE_KEYMAP:
            new_raw = classify_direction(pkt.x, pkt.y, self.dir_threshold)
            if new_raw != self.raw_dir:
                self.raw_dir = new_raw
                self._pending_dir = new_raw
                self._pending_since = now
            events.extend(self.tick(now))

        return events

    def tick(self, now: float) -> List[Tuple[str, str]]:
        """Advance debounce, repeat, and cooldown timers even when no BLE packet arrived."""
        events: List[Tuple[str, str]] = []
        if self.mode != MODE_KEYMAP:
            return events

        debounce_s = self.debounce_ms / 1000.0
        cooldown_s = self.cooldown_ms / 1000.0
        repeat_delay_s = max(0.02, self.repeat_delay_ms / 1000.0)
        repeat_interval_s = max(0.02, self.repeat_interval_ms / 1000.0)

        # Returned to center: clear active direction
        if self.active_dir is not None and self.raw_dir is None:
            self.active_dir = None
            self._pending_dir = None
            self._cooldown_until = max(self._cooldown_until, now + cooldown_s)
            return events

        # Latch new direction after debounce_ms and fire immediately
        if (
            self._pending_dir is not None
            and self._pending_dir != self.active_dir
            and (now - self._pending_since) >= debounce_s
            and now >= self._cooldown_until
        ):
            self.active_dir = self._pending_dir
            events.append(("trigger", self.active_dir))
            self._cooldown_until = now + cooldown_s
            self._next_repeat_at = now + repeat_delay_s
            return events

        # Continuous hold: repeat at Windows keyboard repeat rate
        if self.active_dir is not None and self.raw_dir == self.active_dir:
            if now >= self._next_repeat_at:
                events.append(("trigger", self.active_dir))
                self._next_repeat_at = now + repeat_interval_s

        return events
