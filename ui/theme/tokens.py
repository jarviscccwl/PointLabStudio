"""Shared colors and spacing for the desktop workspace."""

from __future__ import annotations

FONTS = {
    "ui": '"Inter", "Segoe UI Variable", "Segoe UI", "PingFang SC", "Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans CJK SC", "Noto Sans"',
    "mono": '"JetBrains Mono", "Cascadia Code", "Consolas"',
}

RADII = {"control": 8, "input": 9, "card": 14, "dialog": 16}
SPACING = {"xs": 4, "s": 8, "m": 12, "l": 16, "xl": 24, "xxl": 32}

DARK = {
    "name": "dark",
    "bg": "#0B111C",
    "panel": "#131D2C",
    "panel2": "#1D2A3C",
    "panel3": "#2A3B52",
    "border": "rgba(255, 255, 255, 0.08)",
    "border_strong": "rgba(255, 255, 255, 0.16)",
    "text": "#EDF4FC",
    "text2": "#B6C4D8",
    "text3": "#93A5BE",
    "link": "#69CDFF",
    "accent": "#1472E8",
    "accent_hover": "#2080F5",
    "accent_text": "#FFFFFF",
    "selection": "rgba(10, 132, 255, 0.35)",
    "success": "#30D158",
    "warning": "#FF9F0A",
    "danger": "#FF453A",
    "grid": "#45546A",
    "viewport_top": "#101B2B",
    "viewport_bottom": "#050B14",
    "pill_bg": "rgba(18, 30, 46, 0.92)",
    "pill_border": "rgba(255, 255, 255, 0.14)",
    "pill_hover": "rgba(255, 255, 255, 0.10)",
    "disabled": "rgba(255, 255, 255, 0.35)",
}

LIGHT = {
    "name": "light",
    "bg": "#EEF3F9",
    "panel": "#FFFFFF",
    "panel2": "#F3F7FB",
    "panel3": "#E5EEF8",
    "border": "#D0DCEB",
    "border_strong": "#94A9C1",
    "text": "#14263D",
    "text2": "#415874",
    "text3": "#516885",
    "accent": "#1260CD",
    "link": "#005EB8",
    "accent_hover": "#0054B5",
    "accent_text": "#FFFFFF",
    "selection": "#DFEBFC",
    "success": "#21743A",
    "warning": "#965000",
    "danger": "#C52D25",
    "grid": "#B8C8D9",
    "viewport_top": "#F5F9FF",
    "viewport_bottom": "#D9E6F3",
    "pill_bg": "rgba(255, 255, 255, 0.92)",
    "pill_border": "rgba(0, 0, 0, 0.10)",
    "pill_hover": "rgba(0, 0, 0, 0.06)",
    "disabled": "#737B87",
}

THEMES = {"dark": DARK, "light": LIGHT}


def get_theme(name: str) -> dict:
    return THEMES.get(name, DARK)


def theme_names() -> list:
    return list(THEMES.keys())
