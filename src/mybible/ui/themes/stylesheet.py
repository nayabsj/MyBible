"""QSS generated from the shared design tokens."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication

from mybible.ui.themes.tokens import THEMES

_ICONS = (Path(__file__).parent / "icons").as_posix()


def stylesheet(theme: str = "light") -> str:
    colors = THEMES[theme]
    return f"""
    QWidget {{ background: {colors['background']}; color: {colors['text_primary']}; font-family: 'Malgun Gothic', sans-serif; font-size: 14px; }}
    QFrame[panel='true'] {{ background: {colors['surface']}; border: 1px solid {colors['border']}; border-radius: 14px; }}
    QFrame[toolbar='true'] {{ background: {colors['surface']}; border-bottom: 1px solid {colors['border']}; }}
    QTabWidget::pane {{ border: 0; }}
    QTabBar {{ background: transparent; qproperty-drawBase: 0; }}
    QTabBar::tab {{ background: transparent; color: {colors['text_secondary']}; padding: 6px 14px; margin: 4px 2px; border: 0; border-radius: 14px; }}
    QTabBar::tab:hover {{ background: {colors['surface_muted']}; }}
    QTabBar::tab:selected {{ background: {colors['primary_subtle']}; color: {colors['primary']}; }}
    QTabBar::close-button {{ image: url("{_ICONS}/close.svg"); subcontrol-position: right; border-radius: 6px; }}
    QTabBar::close-button:hover {{ background: {colors['border']}; }}
    QLabel[role='secondary'] {{ color: {colors['text_secondary']}; }}
    QLabel[state='success'] {{ color: {colors['success']}; }}
    QLabel[state='warning'] {{ color: {colors['warning']}; }}
    QLabel[state='danger'] {{ color: {colors['danger']}; }}
    QLabel[role='title'] {{ font-size: 28px; font-weight: 700; }}
    QLabel[role='heading'] {{ font-size: 18px; font-weight: 600; }}
    QLineEdit, QTextEdit, QTextBrowser {{ background: {colors['surface']}; border: 1px solid {colors['border']}; border-radius: 10px; padding: 4px 10px; }}
    QTextEdit, QTextBrowser {{ border-radius: 12px; }}
    QLineEdit {{ min-height: 26px; }}
    QLineEdit[search='true'] {{ border-radius: 17px; padding: 4px 14px; }}
    QLineEdit:focus, QTextEdit:focus, QComboBox:focus, QListWidget:focus {{ border: 1px solid {colors['primary']}; }}
    QComboBox, QListWidget {{ background: {colors['surface']}; border: 1px solid {colors['border']}; border-radius: 12px; padding: 6px 10px; min-height: 22px; }}
    QComboBox::drop-down {{ border: 0; width: 26px; }}
    QComboBox::down-arrow {{ image: url("{_ICONS}/chevron.svg"); width: 12px; height: 12px; }}
    QListWidget::item {{ padding: 8px; border-radius: 8px; }}
    QListWidget::item:hover {{ background: {colors['surface_muted']}; }}
    QListWidget::item:selected {{ background: {colors['primary_subtle']}; color: {colors['text_primary']}; }}
    QPushButton {{ background: {colors['primary']}; color: white; border: 0; border-radius: 17px; min-height: 36px; padding: 0 12px; font-weight: 600; }}
    QPushButton:hover {{ background: {colors['primary_hover']}; }}
    QPushButton:disabled {{ background: {colors['surface_muted']}; color: {colors['text_muted']}; }}
    QPushButton[variant='ghost'] {{ background: transparent; color: {colors['text_primary']}; font-weight: 400; padding: 0 8px; border-radius: 10px; }}
    QPushButton[variant='ghost']:hover {{ background: {colors['primary_subtle']}; }}
    QPushButton[variant='ghost']:checked {{ background: {colors['primary_subtle']}; color: {colors['primary']}; font-weight: 600; }}
    QPushButton[variant='ghost']:disabled {{ background: transparent; color: {colors['text_muted']}; }}
    QPushButton[variant='ghost']:focus {{ border: 1px solid {colors['primary']}; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: {colors['border']}; border-radius: 4px; min-height: 32px; }}
    QScrollBar::handle:vertical:hover {{ background: {colors['text_muted']}; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
    QScrollBar::handle:horizontal {{ background: {colors['border']}; border-radius: 4px; min-width: 32px; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
    QPushButton::menu-indicator {{ image: none; width: 0; }}
    QFrame[sidebar='true'] {{ background: {colors['surface_muted']}; border: 0; border-right: 1px solid {colors['border']}; }}
    QFrame[sidebar='true'] QWidget {{ background: transparent; }}
    QFrame[sidebar='true'] QLineEdit {{ background: {colors['surface']}; }}
    QFrame[sidebar='true'] QPushButton {{ color: {colors['text_primary']}; font-weight: 400; text-align: left; min-height: 30px; padding: 0 10px; border-radius: 8px; }}
    QFrame[sidebar='true'] QPushButton[toggle='true'] {{ text-align: center; min-width: 32px; padding: 0; font-size: 18px; color: {colors['text_secondary']}; }}
    QFrame[sidebar='true'] QFrame[frameShape='4'] {{ background: {colors['border']}; border: 0; }}
    QFrame[sidebar='true'] QPushButton:hover {{ background: {colors['primary_subtle']}; }}
    QFrame[sidebar='true'] QPushButton:checked {{ background: {colors['primary_subtle']}; color: {colors['primary']}; font-weight: 600; }}
    QFrame[sidebar='true'] QLabel[role='group'] {{ color: {colors['text_secondary']}; font-size: 12px; font-weight: 600; padding: 16px 10px 2px 10px; }}
    QToolTip {{ background: {colors['surface']}; color: {colors['text_primary']}; border: 1px solid {colors['border']}; }}
    QTableWidget {{ background: {colors['surface']}; border: 0; }}
    QHeaderView::section {{ background: {colors['surface']}; color: {colors['text_secondary']}; border: 0; border-bottom: 1px solid {colors['border']}; padding: 6px; font-weight: 600; }}
    QCheckBox:disabled {{ color: {colors['text_muted']}; }}
    QSplitter::handle {{ background: transparent; }}
    QSplitter::handle:hover {{ background: {colors['border']}; }}
    QMenuBar::item {{ background: transparent; padding: 4px 10px; border-radius: 6px; }}
    QMenuBar::item:selected {{ background: {colors['primary_subtle']}; }}
    QMenu {{ background: {colors['surface']}; border: 1px solid {colors['border']}; padding: 6px; }}
    QMenu::item {{ background: transparent; padding: 6px 24px; border-radius: 6px; }}
    QMenu::item:selected {{ background: {colors['primary_subtle']}; }}
    QMenu::item:disabled {{ color: {colors['text_muted']}; }}
    """


def apply_theme(application: QApplication, theme: str = "light") -> None:
    application.setStyleSheet(stylesheet(theme))
