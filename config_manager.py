"""Multi-profile configuration manager with foreground app matching."""

import json
import os
from copy import deepcopy
from typing import Any, Dict, List, Optional

from i18n import tr

CONFIG_FILENAME = "config.json"

INPUT_KEYS = (
    "up",
    "down",
    "left",
    "right",
    "ok",
    "back",
)


def get_input_label(input_id: str, lang: str = "en") -> str:
    return tr(lang, f"input_{input_id}")


def default_mappings() -> Dict[str, List[Dict[str, Any]]]:
    """Default keymap actions using explicit key_down / key_up sequences."""
    return {
        "up": [{"type": "key_down", "key": "up"}, {"type": "key_up", "key": "up"}],
        "down": [{"type": "key_down", "key": "down"}, {"type": "key_up", "key": "down"}],
        "left": [{"type": "key_down", "key": "left"}, {"type": "key_up", "key": "left"}],
        "right": [{"type": "key_down", "key": "right"}, {"type": "key_up", "key": "right"}],
        "ok": [{"type": "key_down", "key": "enter"}, {"type": "key_up", "key": "enter"}],
        "back": [{"type": "key_down", "key": "esc"}, {"type": "key_up", "key": "esc"}],
    }


def default_mouse_buttons() -> Dict[str, List[Dict[str, Any]]]:
    return {
        "ok": [{"type": "mouse_down", "button": "left"}, {"type": "mouse_up", "button": "left"}],
        "back": [{"type": "mouse_down", "button": "right"}, {"type": "mouse_up", "button": "right"}],
    }


DEFAULT_DEADZONE_SETTINGS: Dict[str, Any] = {
    "deadzone_center": 25,
    "deadzone_edge": 2,
}

DEFAULT_MOUSE_SETTINGS: Dict[str, Any] = {
    "mouse_max_speed": 32.0,
    "mouse_super_rate": 0.70,
    "mouse_expo": 0.75,
}

DEFAULT_KEYMAP_FILTER_SETTINGS: Dict[str, Any] = {
    "debounce_ms": 35,
    "cooldown_ms": 120,
}


def create_default_config() -> Dict[str, Any]:
    return {
        "settings": {
            "language": "en",
            "device_address": "",
            "device_name": "Mojing4",
            "initial_mode": "mouse",
            **DEFAULT_DEADZONE_SETTINGS,
            **DEFAULT_MOUSE_SETTINGS,
            **DEFAULT_KEYMAP_FILTER_SETTINGS,
            "step_delay_ms": 30,
        },
        "default_profile": {
            "name": "Default",
            "mode": "mouse",
            "mouse_buttons": default_mouse_buttons(),
            "mappings": default_mappings(),
        },
        "app_profiles": [],
    }


def normalize_exe_path(path: str) -> str:
    if not path:
        return ""
    return os.path.normpath(path.strip().replace("/", "\\")).lower()


def format_steps(steps: List[Dict[str, Any]], lang: str = "en") -> str:
    """Format a list of action steps into a readable string."""
    if not steps:
        return tr(lang, "unset")
    parts = []
    for s in steps:
        stype = s.get("type")
        if stype == "key":
            keys = s.get("keys", [])
            if keys:
                parts.append("+".join(k.upper() for k in keys))
        elif stype == "key_down":
            k = s.get("key", "")
            if k:
                parts.append(f"{k.upper()}↓")
        elif stype == "key_up":
            k = s.get("key", "")
            if k:
                parts.append(f"{k.upper()}↑")
        elif stype == "mouse":
            btn = s.get("button", "")
            parts.append(tr(lang, f"mouse_{btn}") if btn else btn)
        elif stype == "mouse_down":
            btn = s.get("button", "")
            if btn:
                parts.append(f"{tr(lang, f'mbtn_{btn}')}↓")
        elif stype == "mouse_up":
            btn = s.get("button", "")
            if btn:
                parts.append(f"{tr(lang, f'mbtn_{btn}')}↑")
    return " → ".join(parts) if parts else tr(lang, "unset")


class ConfigManager:
    """Loads, saves, and resolves per-app profiles."""

    def __init__(self, path: Optional[str] = None) -> None:
        if path is None:
            base_dir = os.path.dirname(os.path.abspath(__file__))
            path = os.path.join(base_dir, CONFIG_FILENAME)
        self.path = path
        self.data: Dict[str, Any] = create_default_config()
        self.load()

    def load(self) -> None:
        if not os.path.exists(self.path):
            self.save()
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            base = create_default_config()
            loaded_settings = loaded.get("settings", {})
            if "deadzone_center" not in loaded_settings and "mouse_deadzone_center" in loaded_settings:
                loaded_settings["deadzone_center"] = loaded_settings["mouse_deadzone_center"]
            if "deadzone_edge" not in loaded_settings and "mouse_deadzone_edge" in loaded_settings:
                loaded_settings["deadzone_edge"] = loaded_settings["mouse_deadzone_edge"]
            base["settings"].update(loaded_settings)
            if "default_profile" in loaded:
                dp = loaded["default_profile"]
                dp_name = dp.get("name", "Default")
                if dp_name == "默认配置 (兜底)":
                    dp_name = "默认配置"
                base["default_profile"]["name"] = dp_name
                if dp.get("mode") in ("mouse", "keymap"):
                    base["default_profile"]["mode"] = dp["mode"]
                base["default_profile"]["mouse_buttons"].update(dp.get("mouse_buttons", {}))
                base["default_profile"]["mappings"].update(dp.get("mappings", {}))
            apps = loaded.get("app_profiles", [])
            for prof in apps:
                if prof.get("mode") not in ("mouse", "keymap"):
                    prof["mode"] = "mouse"
            base["app_profiles"] = apps
            self.data = base
        except Exception:
            self.data = create_default_config()

    def save(self) -> None:
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)

    def match_profile(self, exe_path: Optional[str]) -> Dict[str, Any]:
        """Return matching app profile for `exe_path`, or fallback `default_profile`."""
        if exe_path:
            norm = normalize_exe_path(exe_path)
            for prof in self.data.get("app_profiles", []):
                target = normalize_exe_path(prof.get("exe_path", ""))
                if target and target == norm:
                    return prof
        return self.data["default_profile"]

    def add_app_profile(self, name: str, exe_path: str) -> Dict[str, Any]:
        prof = {
            "name": name,
            "exe_path": exe_path,
            "mode": self.data["default_profile"].get("mode", "mouse"),
            "mouse_buttons": deepcopy(self.data["default_profile"]["mouse_buttons"]),
            "mappings": deepcopy(self.data["default_profile"]["mappings"]),
        }
        self.data["app_profiles"].append(prof)
        self.save()
        return prof

    def remove_app_profile(self, index: int) -> None:
        profiles = self.data.get("app_profiles", [])
        if 0 <= index < len(profiles):
            profiles.pop(index)
            self.save()
