"""System theme detection (Windows Light/Dark) with Dark Mode as default fallback."""

import sys
from typing import Dict


DARK_THEME: Dict[str, str] = {
    "name": "dark",
    "bg": "#1E1E2E",
    "surface": "#27273A",
    "surface_alt": "#313244",
    "fg": "#CDD6F4",
    "fg_muted": "#A6ADC8",
    "accent": "#89B4FA",
    "accent_fg": "#11111B",
    "border": "#45475A",
    "btn_bg": "#313244",
    "btn_fg": "#CDD6F4",
    "active_bg": "#45475A",
    "canvas_bg": "#181825",
    "crosshair": "#45475A",
    "hit_bg": "#40A02B",
    "menu_bg": "#DF8E1D",
    "badge_bg": "#313244",
    "badge_fg": "#A6ADC8",
    "dz_circle": "#89B4FA",
    "edge_circle": "#FAB387",
    "tree_sel": "#45475A",
}

LIGHT_THEME: Dict[str, str] = {
    "name": "light",
    "bg": "#F5F7FA",
    "surface": "#ECEFF1",
    "surface_alt": "#FFFFFF",
    "fg": "#1F2937",
    "fg_muted": "#555555",
    "accent": "#1976D2",
    "accent_fg": "#FFFFFF",
    "border": "#CFD8DC",
    "btn_bg": "#E2E8F0",
    "btn_fg": "#1F2937",
    "active_bg": "#CBD5E1",
    "canvas_bg": "#FAFAFA",
    "crosshair": "#D1D5DB",
    "hit_bg": "#4CAF50",
    "menu_bg": "#FF9800",
    "badge_bg": "#E0E0E0",
    "badge_fg": "#555555",
    "dz_circle": "#64B5F6",
    "edge_circle": "#FFB74D",
    "tree_sel": "#DBEAFE",
}


def detect_system_theme() -> Dict[str, str]:
    """Detect Windows AppsUseLightTheme; default to DARK_THEME if unclear."""
    if sys.platform == "win32":
        try:
            import winreg

            key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                if val == 1:
                    return LIGHT_THEME
                if val == 0:
                    return DARK_THEME
        except Exception:
            pass
    return DARK_THEME
