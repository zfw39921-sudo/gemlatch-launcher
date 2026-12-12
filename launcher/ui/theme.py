"""WebCodex-inspired adaptive Light/Dark theme and Windows 11 DWM titlebar styling."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QWidget


@dataclass(frozen=True)
class ThemePalette:
    is_dark: bool
    window_bg: str
    card_bg: str
    card_border: str
    subtle_bg: str
    subtle_border: str
    hover_bg: str
    active_row_bg: str
    active_row_border: str
    text_primary: str
    text_secondary: str
    text_muted: str
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_soft_bg: str
    accent_soft_text: str
    success_dot: str
    success_bg: str
    success_border: str
    success_text: str
    warn_dot: str
    warn_bg: str
    warn_border: str
    warn_text: str
    neutral_dot: str
    neutral_bg: str
    neutral_border: str
    neutral_text: str
    danger: str
    danger_hover_bg: str
    danger_border: str
    console_bg: str
    console_border: str
    console_text: str
    scrollbar_handle: str


LIGHT_THEME = ThemePalette(
    is_dark=False,
    window_bg="#F5F7FA",
    card_bg="#FFFFFF",
    card_border="#E4E7EC",
    subtle_bg="#F2F4F7",
    subtle_border="#E4E7EC",
    hover_bg="#F9FAFB",
    active_row_bg="#EFF6FF",
    active_row_border="#93C5FD",
    text_primary="#101828",
    text_secondary="#475467",
    text_muted="#667085",
    accent="#2563EB",
    accent_hover="#1D4ED8",
    accent_pressed="#1E40AF",
    accent_soft_bg="#DBEAFE",
    accent_soft_text="#1D4ED8",
    success_dot="#12B76A",
    success_bg="#ECFDF3",
    success_border="#A6F4C5",
    success_text="#027A48",
    warn_dot="#F79009",
    warn_bg="#FFFAEB",
    warn_border="#FEDF89",
    warn_text="#B54708",
    neutral_dot="#98A2B3",
    neutral_bg="#F2F4F7",
    neutral_border="#D0D5DD",
    neutral_text="#475467",
    danger="#D92D20",
    danger_hover_bg="#FEF3F2",
    danger_border="#FECDCA",
    console_bg="#0D1117",
    console_border="#222732",
    console_text="#D8DEE9",
    scrollbar_handle="#CBD5E1",
)

DARK_THEME = ThemePalette(
    is_dark=True,
    window_bg="#0E1117",
    card_bg="#161B24",
    card_border="#262D3B",
    subtle_bg="#1D2330",
    subtle_border="#2B3344",
    hover_bg="#1E2533",
    active_row_bg="#13223B",
    active_row_border="#3B82F6",
    text_primary="#F3F4F6",
    text_secondary="#A1A9B8",
    text_muted="#737D8F",
    accent="#3B82F6",
    accent_hover="#2563EB",
    accent_pressed="#1D4ED8",
    accent_soft_bg="#1E3A5F",
    accent_soft_text="#93C5FD",
    success_dot="#22C55E",
    success_bg="#0F291E",
    success_border="#1F533A",
    success_text="#4ADE80",
    warn_dot="#F59E0B",
    warn_bg="#2B2110",
    warn_border="#5C4114",
    warn_text="#FBBF24",
    neutral_dot="#6B7280",
    neutral_bg="#1D2330",
    neutral_border="#31394A",
    neutral_text="#9CA3AF",
    danger="#F87171",
    danger_hover_bg="#2F171A",
    danger_border="#5E2329",
    console_bg="#090C11",
    console_border="#232938",
    console_text="#D8DEE9",
    scrollbar_handle="#364152",
)


def detect_system_dark_mode(app: QApplication | None = None) -> bool:
    """Detect Windows 11 dark mode via Qt styleHints with registry fallback."""
    if app is not None:
        try:
            scheme = app.styleHints().colorScheme()
            if scheme == Qt.ColorScheme.Dark:
                return True
            if scheme == Qt.ColorScheme.Light:
                return False
        except Exception:
            pass

    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return int(value) == 0
        except Exception:
            pass
    return False


def resolve_theme(theme_mode: str, app: QApplication | None = None) -> ThemePalette:
    mode = (theme_mode or "system").lower()
    if mode == "dark":
        return DARK_THEME
    if mode == "light":
        return LIGHT_THEME
    return DARK_THEME if detect_system_dark_mode(app) else LIGHT_THEME


def apply_windows_titlebar_theme(window: QWidget, is_dark: bool) -> None:
    """Toggle Windows 10/11 immersive dark titlebar for a Qt top-level window."""
    if os.name != "nt":
        return
    try:
        hwnd = int(window.winId())
        value = ctypes.c_int(1 if is_dark else 0)
        dwmapi = ctypes.windll.dwmapi
        # 20 = DWMWA_USE_IMMERSIVE_DARK_MODE (Win10 20H1+ & Win11)
        # 19 = older Win10 builds fallback
        for attr in (20, 19):
            res = dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
            )
            if res == 0:
                break
    except Exception:
        pass


def build_qt_palette(theme: ThemePalette) -> QPalette:
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(theme.window_bg))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(theme.text_primary))
    pal.setColor(QPalette.ColorRole.Base, QColor(theme.card_bg))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(theme.subtle_bg))
    pal.setColor(QPalette.ColorRole.Text, QColor(theme.text_primary))
    pal.setColor(QPalette.ColorRole.Button, QColor(theme.card_bg))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(theme.text_primary))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(theme.accent))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(theme.text_muted))
    return pal


def build_stylesheet(t: ThemePalette) -> str:
    return f"""
QMainWindow, QDialog {{
    background-color: {t.window_bg};
    color: {t.text_primary};
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}}

QWidget {{
    color: {t.text_primary};
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
}}

QFrame#Card {{
    background-color: {t.card_bg};
    border: 1px solid {t.card_border};
    border-radius: 12px;
}}

QFrame#SubtlePanel {{
    background-color: {t.subtle_bg};
    border: 1px solid {t.subtle_border};
    border-radius: 9px;
}}

QFrame#BannerInfo {{
    background-color: {t.warn_bg};
    border: 1px solid {t.warn_border};
    border-radius: 8px;
}}

QLabel#AppTitle {{
    font-size: 17px;
    font-weight: 700;
    color: {t.text_primary};
}}

QLabel#AppSubtitle {{
    font-size: 12px;
    color: {t.text_muted};
}}

QLabel#SectionTitle {{
    font-size: 14px;
    font-weight: 700;
    color: {t.text_primary};
}}

QLabel#SectionHint {{
    font-size: 12px;
    color: {t.text_muted};
}}

QLabel#MutedText {{
    font-size: 12px;
    color: {t.text_secondary};
}}

QLabel#BannerText {{
    font-size: 12px;
    font-weight: 600;
    color: {t.warn_text};
}}

QPushButton {{
    background-color: {t.card_bg};
    color: {t.text_primary};
    border: 1px solid {t.card_border};
    border-radius: 8px;
    padding: 6px 13px;
    font-size: 12.5px;
    font-weight: 600;
}}

QPushButton:hover {{
    background-color: {t.hover_bg};
    border-color: {t.text_muted};
}}

QPushButton:pressed {{
    background-color: {t.subtle_bg};
}}

QPushButton:disabled {{
    color: {t.text_muted};
    background-color: {t.subtle_bg};
    border-color: {t.subtle_border};
}}

QPushButton#PrimaryButton {{
    background-color: {t.accent};
    color: #FFFFFF;
    border: 1px solid {t.accent};
}}

QPushButton#PrimaryButton:hover {{
    background-color: {t.accent_hover};
    border-color: {t.accent_hover};
}}

QPushButton#PrimaryButton:pressed {{
    background-color: {t.accent_pressed};
}}

QPushButton#PrimaryButton:disabled {{
    background-color: {t.subtle_bg};
    color: {t.text_muted};
    border-color: {t.subtle_border};
}}

QPushButton#SuccessButton {{
    background-color: {t.success_dot};
    color: #FFFFFF;
    border: 1px solid {t.success_dot};
}}

QPushButton#SuccessButton:hover {{
    background-color: {t.success_text};
    border-color: {t.success_text};
}}

QPushButton#DangerGhostButton {{
    background-color: transparent;
    color: {t.danger};
    border: 1px solid transparent;
    padding: 5px 9px;
}}

QPushButton#DangerGhostButton:hover {{
    background-color: {t.danger_hover_bg};
    border-color: {t.danger_border};
}}

QPushButton#GhostButton {{
    background-color: transparent;
    color: {t.text_secondary};
    border: 1px solid transparent;
    padding: 5px 10px;
}}

QPushButton#GhostButton:hover {{
    background-color: {t.subtle_bg};
    color: {t.text_primary};
    border-color: {t.subtle_border};
}}

QPushButton#WarnButton {{
    background-color: {t.warn_bg};
    color: {t.warn_text};
    border: 1px solid {t.warn_border};
    padding: 4px 11px;
    font-size: 12px;
}}

QPushButton#WarnButton:hover {{
    background-color: {t.warn_border};
}}

QLineEdit, QSpinBox, QComboBox {{
    background-color: {t.card_bg};
    color: {t.text_primary};
    border: 1px solid {t.card_border};
    border-radius: 7px;
    padding: 6px 10px;
    selection-background-color: {t.accent};
    selection-color: #FFFFFF;
}}

QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{
    border-color: {t.accent};
}}

QLineEdit#UrlDisplay {{
    background-color: transparent;
    border: none;
    padding: 2px 4px;
    font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 12.5px;
    color: {t.text_primary};
}}

QCheckBox {{
    spacing: 7px;
    color: {t.text_secondary};
    font-size: 12.5px;
}}

QCheckBox:disabled {{
    color: {t.text_muted};
}}

QScrollArea {{
    border: none;
    background-color: transparent;
}}

QWidget#TransparentScrollContainer {{
    background-color: transparent;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 7px;
    margin: 2px 0px;
}}

QScrollBar::handle:vertical {{
    background: {t.scrollbar_handle};
    border-radius: 3px;
    min-height: 28px;
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
    height: 0px;
}}

QPlainTextEdit#RuntimeConsole {{
    background-color: {t.console_bg};
    color: {t.console_text};
    border: 1px solid {t.console_border};
    border-radius: 8px;
    padding: 8px 10px;
    font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 11.5px;
}}

QFrame#WorkspaceRow {{
    background-color: {t.card_bg};
    border: 1px solid {t.card_border};
    border-radius: 10px;
}}

QFrame#WorkspaceRow:hover {{
    background-color: {t.hover_bg};
}}

QFrame#WorkspaceRowActive {{
    background-color: {t.active_row_bg};
    border: 1.5px solid {t.active_row_border};
    border-radius: 10px;
}}

QLabel#WorkspaceName {{
    font-size: 13.5px;
    font-weight: 700;
    color: {t.text_primary};
}}

QLabel#WorkspacePath {{
    font-size: 11.5px;
    color: {t.text_muted};
}}

QLabel#TagAccent {{
    background-color: {t.accent_soft_bg};
    color: {t.accent_soft_text};
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}}

QLabel#TagLive {{
    background-color: {t.success_bg};
    color: {t.success_text};
    border: 1px solid {t.success_border};
    border-radius: 9px;
    padding: 1px 7px;
    font-size: 10.5px;
    font-weight: 600;
}}

QLabel#TagMissing {{
    background-color: {t.danger_hover_bg};
    color: {t.danger};
    border: 1px solid {t.danger_border};
    border-radius: 9px;
    padding: 1px 7px;
    font-size: 10.5px;
    font-weight: 600;
}}

QLabel#ToastBar {{
    font-size: 12px;
    color: {t.text_secondary};
    padding: 2px 4px;
}}

QMenu {{
    background-color: {t.card_bg};
    color: {t.text_primary};
    border: 1px solid {t.card_border};
    border-radius: 8px;
    padding: 4px;
}}

QMenu::item {{
    padding: 6px 24px 6px 12px;
    border-radius: 5px;
}}

QMenu::item:selected {{
    background-color: {t.accent_soft_bg};
    color: {t.accent_soft_text};
}}

QMenu::separator {{
    height: 1px;
    background: {t.card_border};
    margin: 4px 8px;
}}
"""
