"""Thème visuel (sombre / clair) — accent indigo."""

from __future__ import annotations

DARK = {
    "bg": "#0d1020",
    "panel": "#151a30",
    "panel2": "#1c2240",
    "border": "#2a3158",
    "text": "#e8ebf7",
    "muted": "#9aa3c7",
    "accent": "#5b6cff",
    "accent2": "#7c8bff",
    "ok": "#2ecc8f",
    "warn": "#f5b544",
    "error": "#ff5d6c",
    "info": "#59b8ff",
}
LIGHT = {
    "bg": "#f4f6fc",
    "panel": "#ffffff",
    "panel2": "#eef1fb",
    "border": "#d6dcf0",
    "text": "#141a33",
    "muted": "#5b648a",
    "accent": "#3f4fe0",
    "accent2": "#5b6cff",
    "ok": "#139a67",
    "warn": "#c98a12",
    "error": "#d93848",
    "info": "#1f86d6",
}


def palette(name: str) -> dict[str, str]:
    return LIGHT if name == "light" else DARK


def stylesheet(name: str = "dark") -> str:
    c = palette(name)
    return f"""
    * {{ font-family: "Inter", "Cantarell", "Noto Sans", sans-serif; font-size: 10.5pt; color: {c["text"]}; }}
    QMainWindow, QWidget#root {{ background: {c["bg"]}; }}
    QWidget#page {{ background: {c["bg"]}; }}
    QLabel#h1 {{ font-size: 18pt; font-weight: 700; }}
    QLabel#h2 {{ font-size: 13pt; font-weight: 600; }}
    QLabel#muted, QLabel[muted="true"] {{ color: {c["muted"]}; }}
    QListWidget#nav {{ background: {c["panel"]}; border: none; border-right: 1px solid {c["border"]}; padding: 8px; outline: 0; }}
    QListWidget#nav::item {{ padding: 10px 12px; border-radius: 8px; margin: 2px 0; color: {c["muted"]}; }}
    QListWidget#nav::item:selected {{ background: {c["panel2"]}; color: {c["text"]}; border-left: 3px solid {c["accent"]}; }}
    QListWidget#nav::item:hover {{ background: {c["panel2"]}; }}
    QFrame#card {{ background: {c["panel"]}; border: 1px solid {c["border"]}; border-radius: 12px; }}
    QFrame#banner_warn {{ background: {c["warn"]}; border-radius: 8px; }}
    QFrame#banner_active {{ background: {c["error"]}; border-radius: 8px; }}
    QFrame#banner_info {{ background: {c["panel2"]}; border: 1px solid {c["border"]}; border-radius: 8px; }}
    QFrame#banner_warn QLabel, QFrame#banner_active QLabel {{ color: #10131f; font-weight: 600; }}
    QPushButton {{ background: {c["panel2"]}; border: 1px solid {c["border"]}; border-radius: 8px; padding: 7px 14px; }}
    QPushButton:hover {{ border-color: {c["accent"]}; }}
    QPushButton:disabled {{ color: {c["muted"]}; background: {c["panel"]}; }}
    QPushButton#primary {{ background: {c["accent"]}; border: none; color: white; font-weight: 600; }}
    QPushButton#primary:hover {{ background: {c["accent2"]}; }}
    QPushButton#danger {{ background: {c["error"]}; border: none; color: white; font-weight: 600; }}
    QPushButton:checked {{ background: {c["warn"]}; color: #10131f; border: none; }}
    QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
        background: {c["panel2"]}; border: 1px solid {c["border"]}; border-radius: 6px; padding: 5px 8px; }}
    QComboBox QAbstractItemView {{ background: {c["panel"]}; selection-background-color: {c["accent"]}; }}
    QGroupBox {{ border: 1px solid {c["border"]}; border-radius: 10px; margin-top: 14px; padding: 12px; background: {c["panel"]}; }}
    QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 6px; color: {c["muted"]}; font-weight: 600; }}
    QSlider::groove:horizontal {{ height: 6px; background: {c["panel2"]}; border-radius: 3px; }}
    QSlider::handle:horizontal {{ background: {c["accent"]}; width: 16px; margin: -6px 0; border-radius: 8px; }}
    QTableWidget {{ background: {c["panel"]}; gridline-color: {c["border"]}; border: 1px solid {c["border"]}; border-radius: 8px; }}
    QHeaderView::section {{ background: {c["panel2"]}; border: none; padding: 6px; color: {c["muted"]}; }}
    QScrollArea {{ border: none; background: transparent; }}
    QProgressBar {{ background: {c["panel2"]}; border: 1px solid {c["border"]}; border-radius: 6px; text-align: center; }}
    QProgressBar::chunk {{ background: {c["accent"]}; border-radius: 6px; }}
    QCheckBox::indicator {{ width: 16px; height: 16px; }}
    QStatusBar {{ background: {c["panel"]}; color: {c["muted"]}; }}
    QToolTip {{ background: {c["panel2"]}; color: {c["text"]}; border: 1px solid {c["border"]}; }}
    """
