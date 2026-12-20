"""Colours and widget styling shared by every window and dialog."""

from pathlib import Path

from PySide6.QtGui import QColor, QPalette

BACKGROUND = '#0f1317'
SIDEBAR = '#12171c'
SURFACE = '#171d23'
RAISED = '#202830'
FIELD = '#11161b'
BORDER = '#29323b'
BORDER_STRONG = '#3a4651'
TEXT = '#e6eaed'
MUTED = '#98a4ae'
ACCENT = '#5fd6b8'
ACCENT_SOFT = '#1a302d'
DANGER = '#f09a93'
WARNING = '#e9b863'
STOPPED = '#7c8993'

STYLE = f'''
QWidget {{ color:{TEXT}; font-family:"Segoe UI"; font-size:13px; }}
QMainWindow, QDialog, QWidget#shell {{ background:{BACKGROUND}; }}
QLabel, QCheckBox, QRadioButton {{ background:transparent; }}
QFrame#sidebar {{ background:{SIDEBAR}; border:0; border-right:1px solid {BORDER}; }}
QFrame#card {{ background:{SURFACE}; border:1px solid {BORDER}; border-radius:10px; }}
QFrame#divider {{ background:{BORDER}; border:0; max-height:1px; min-height:1px; }}
QLabel#muted, QLabel#navgroup {{ color:{MUTED}; }}
QLabel#navgroup {{ font-size:12px; padding:10px 10px 2px 10px; }}
QLabel#eyebrow {{ color:{TEXT}; font-weight:600; }}
QLabel#cardtitle {{ font-size:15px; font-weight:600; }}
QLabel#title {{ font-size:24px; font-weight:600; }}
QLabel#metric {{ font-size:22px; font-weight:600; }}
QLabel#metric[empty="true"] {{ color:{STOPPED}; font-size:15px; font-weight:400; }}
QLabel#brand {{ font-size:18px; font-weight:700; }}

QPushButton {{ background:{RAISED}; border:1px solid {BORDER_STRONG}; border-radius:7px; padding:7px 14px; font-weight:600; }}
QPushButton:hover {{ background:#2a343d; border-color:#556370; }}
QPushButton:pressed {{ background:{FIELD}; }}
QPushButton:focus {{ border-color:{ACCENT}; }}
QPushButton:disabled {{ color:#66727c; background:{SURFACE}; border-color:{BORDER}; }}
QPushButton#primary {{ background:{ACCENT}; color:#08231d; border-color:{ACCENT}; }}
QPushButton#primary:hover {{ background:#85e6cd; border-color:#85e6cd; }}
QPushButton#primary:focus {{ border-color:{TEXT}; }}
QPushButton#primary:disabled {{ color:#66727c; background:{SURFACE}; border-color:{BORDER}; }}
QPushButton#danger {{ color:{DANGER}; background:transparent; border-color:#5d3b3b; }}
QPushButton#danger:hover {{ background:#382424; }}
QPushButton#danger:disabled {{ color:#66727c; border-color:{BORDER}; }}
QPushButton#nav {{ text-align:left; background:transparent; border:1px solid transparent; border-radius:6px; color:#bcc6ce; padding:5px 10px; font-weight:400; }}
QPushButton#nav:hover {{ background:{RAISED}; color:{TEXT}; }}
QPushButton#nav:focus {{ border-color:{BORDER_STRONG}; }}
QPushButton#nav:checked {{ background:{ACCENT_SOFT}; color:#a9f0dd; font-weight:600; }}
QPushButton#link {{ background:transparent; border:1px solid transparent; color:{ACCENT}; padding:4px 6px; }}
QPushButton#link:hover {{ background:{RAISED}; }}
QPushButton#link:focus {{ border-color:{ACCENT}; }}

QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QTextEdit {{ background:{FIELD}; border:1px solid {BORDER_STRONG}; border-radius:7px; padding:7px 10px; selection-background-color:#27695b; }}
QLineEdit, QComboBox, QSpinBox {{ min-height:20px; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{ border-color:{ACCENT}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{ color:#66727c; border-color:{BORDER}; }}
QSpinBox QLineEdit {{ padding:0 8px; }}
QComboBox QLineEdit {{ padding:0; }}
QSpinBox QLineEdit, QComboBox QLineEdit {{ border:0; min-height:0; background:transparent; }}
QComboBox::drop-down {{ border:0; width:26px; }}
QComboBox::down-arrow, QSpinBox::down-arrow {{ image:url(ASSETS/chevron-down.svg); width:14px; height:14px; }}
QSpinBox::up-arrow {{ image:url(ASSETS/chevron-up.svg); width:14px; height:14px; }}
QSpinBox::up-button, QSpinBox::down-button {{ subcontrol-origin:border; width:24px; border:0; background:transparent; }}
QSpinBox::up-button {{ subcontrol-position:top right; }}
QSpinBox::down-button {{ subcontrol-position:bottom right; }}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background:{RAISED}; }}
QComboBox QAbstractItemView {{ background:{RAISED}; border:1px solid {BORDER_STRONG}; selection-background-color:{ACCENT_SOFT}; }}

QTableWidget, QTreeWidget, QTreeView, QListWidget {{ background:{SURFACE}; alternate-background-color:#1a2128; border:1px solid {BORDER}; border-radius:8px; gridline-color:{BORDER}; selection-background-color:#23443d; selection-color:{TEXT}; }}
QHeaderView {{ background:{RAISED}; }}
QHeaderView::section, QTableCornerButton::section {{ background:{RAISED}; color:{MUTED}; padding:8px; border:0; border-bottom:1px solid {BORDER}; font-weight:600; }}
QTableWidget::item {{ padding:6px 8px; }}

QScrollArea, QScrollArea > QWidget > QWidget {{ background:transparent; border:0; }}
QScrollBar:vertical {{ background:transparent; width:10px; margin:0; }}
QScrollBar:horizontal {{ background:transparent; height:10px; margin:0; }}
QScrollBar::handle {{ background:#3a4651; border-radius:4px; margin:1px; }}
QScrollBar::handle:hover {{ background:#556370; }}
QScrollBar::handle:vertical {{ min-height:28px; }}
QScrollBar::handle:horizontal {{ min-width:28px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width:0; height:0; border:0; background:transparent; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background:transparent; }}
QAbstractScrollArea::corner {{ background:transparent; border:0; }}

QTabWidget::pane {{ border:1px solid {BORDER}; border-radius:8px; top:-1px; }}
QTabBar {{ background:transparent; }}
QTabBar::tab {{ background:transparent; color:{MUTED}; border:0; border-bottom:2px solid transparent; padding:8px 14px; }}
QTabBar::tab:hover {{ color:{TEXT}; }}
QTabBar::tab:selected {{ color:{TEXT}; border-bottom-color:{ACCENT}; }}
QTabBar::tab:focus {{ color:{ACCENT}; }}

QCheckBox {{ spacing:9px; padding:4px 0; }}
QCheckBox::indicator {{ width:16px; height:16px; border:1px solid #66727c; border-radius:4px; background:{FIELD}; }}
QCheckBox::indicator:hover {{ border-color:{ACCENT}; }}
QCheckBox::indicator:checked {{ background:{ACCENT}; border:1px solid {ACCENT}; image:url(ASSETS/check.svg); }}
QCheckBox::indicator:disabled {{ border-color:{BORDER}; background:{SURFACE}; }}
QProgressBar {{ background:{FIELD}; border:1px solid {BORDER}; border-radius:6px; text-align:center; min-height:18px; }}
QProgressBar::chunk {{ background:#2c7f6c; border-radius:5px; }}
QSplitter::handle {{ background:transparent; }}
QStatusBar {{ background:{SIDEBAR}; color:{MUTED}; border-top:1px solid {BORDER}; }}
QStatusBar::item {{ border:0; }}
QMenu {{ background:{RAISED}; border:1px solid {BORDER_STRONG}; padding:4px; }}
QMenu::item {{ padding:6px 18px; border-radius:4px; }}
QMenu::item:selected {{ background:{ACCENT_SOFT}; }}
QToolTip {{ background:{RAISED}; color:{TEXT}; border:1px solid {BORDER_STRONG}; padding:4px; }}
'''

STYLE = STYLE.replace('ASSETS', (Path(__file__).resolve().parent / 'assets').as_posix())


def apply_theme(app):
    """Style sheet plus a matching palette, so native Fusion parts are never light."""
    app.setStyle('Fusion')
    palette = QPalette()
    for role, color in [
        (QPalette.Window, BACKGROUND),
        (QPalette.WindowText, TEXT),
        (QPalette.Base, FIELD),
        (QPalette.AlternateBase, SURFACE),
        (QPalette.Text, TEXT),
        (QPalette.Button, RAISED),
        (QPalette.ButtonText, TEXT),
        (QPalette.ToolTipBase, RAISED),
        (QPalette.ToolTipText, TEXT),
        (QPalette.Highlight, '#27695b'),
        (QPalette.HighlightedText, TEXT),
        (QPalette.Link, ACCENT),
        (QPalette.PlaceholderText, '#74818b'),
    ]:
        palette.setColor(role, QColor(color))
    for role in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
        palette.setColor(QPalette.Disabled, role, QColor('#66727c'))
    app.setPalette(palette)
    app.setStyleSheet(STYLE)
