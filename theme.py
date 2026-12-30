"""
IOT_SMART_HOME - shared look ("midnight" dark theme) for every window.

    theme.apply(app)            # once, right after QApplication(...)
    theme.dark_titlebar(win)    # dark Windows title bar for a top-level window

Colours live here only, so the dashboard, the Control Center and the
emulator window always match. Readouts use Bahnschrift (ships with
Windows 10/11), everything else Segoe UI.
"""
import os
import sys

CHEVRON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chevron.svg").replace("\\", "/")

# ---------------------------------------------------------------- palette
BG = "#0f172a"          # window
SURFACE = "#1e293b"     # cards, tables
SURFACE_2 = "#273449"   # buttons, inputs
BORDER = "#334155"
TEXT = "#e2e8f0"
MUTED = "#94a3b8"
ACCENT = "#38bdf8"      # cool air: relays running, primary actions, chart line
OK = "#34d399"
WARN = "#f59e0b"
ALARM = "#ef4444"
OFF = "#475569"

LEVEL = {"INFO": OK, "WARNING": WARN, "ALARM": ALARM}
LEVEL_TINT = {"INFO": "#12302a", "WARNING": "#3a2a10", "ALARM": "#451a1f"}   # row / banner backgrounds

READOUT_FONT = "Bahnschrift Light"
TITLE_FONT = "Bahnschrift SemiBold"


def _rgba(hex_color, alpha):
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r},{g},{b},{alpha})"


def pill(color, solid=False):
    """Rounded status label: soft tint + coloured text, or solid for a state that must shout."""
    look = (f"background:{color};color:{BG};border:1px solid {color}" if solid else
            f"background:{_rgba(color, 0.14)};color:{color};border:1px solid {_rgba(color, 0.4)}")
    return f"{look};border-radius:11px;padding:3px 12px;font-weight:600"


QSS = f"""
* {{ outline: 0; }}
QLabel {{ color: {TEXT}; background: transparent; }}
QLabel[role="muted"] {{ color: {MUTED}; }}
QLabel[role="title"] {{ font-family: "{TITLE_FONT}"; font-size: 22px; }}
QToolTip {{ background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 6px; padding: 6px 8px; }}

QGroupBox {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 14px;
             margin-top: 0; padding: 34px 12px 12px 12px; }}
QGroupBox::title {{ subcontrol-origin: padding; subcontrol-position: top left; left: 16px; top: 10px;
                    color: {MUTED}; font-weight: 600; }}

QPushButton {{ background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 10px;
               padding: 7px 14px; font-weight: 600; }}
QPushButton:hover {{ background: #32425c; border-color: #4a5d7a; }}
QPushButton:pressed {{ background: {BORDER}; }}
QLineEdit {{ background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 8px;
             padding: 6px 10px; selection-background-color: #1d4a63; }}
QLineEdit:disabled {{ color: {MUTED}; }}
QPushButton:focus, QComboBox:focus, QLineEdit:focus {{ border: 1px solid {ACCENT}; }}
QPushButton[kind="primary"] {{ background: {ACCENT}; color: {BG}; border: 1px solid {ACCENT}; }}
QPushButton[kind="primary"]:hover {{ background: #7dd3fc; }}

QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 14px; background: {SURFACE}; top: -1px; }}
QTabBar {{ font-weight: 600; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 8px 18px; margin: 0 4px 6px 0;
                border-radius: 9px; }}
QTabBar::tab:selected {{ background: {SURFACE_2}; color: {TEXT}; }}
QTabBar::tab:hover:!selected {{ color: {TEXT}; }}

QTableWidget, QListWidget {{ background: {SURFACE}; color: {TEXT}; border: none; border-radius: 14px;
                             gridline-color: transparent; selection-background-color: #1d4a63;
                             selection-color: {TEXT}; }}
QTableWidget::item, QListWidget::item {{ padding: 4px 8px; }}   /* no border here: it would hide item tints */
QHeaderView::section {{ background: {SURFACE}; color: {MUTED}; border: none; border-bottom: 1px solid {BORDER};
                        padding: 8px; font-weight: 600; }}
QTableCornerButton::section {{ background: {SURFACE}; border: none; }}

QComboBox {{ background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 8px;
             padding: 6px 30px 6px 10px; min-width: 150px; }}
QComboBox:hover {{ border-color: #4a5d7a; }}
QComboBox::drop-down {{ border: none; background: transparent; width: 28px; }}
QComboBox::down-arrow {{ image: url({CHEVRON}); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER};
                               selection-background-color: #1d4a63; padding: 4px; }}

QSlider::groove:horizontal {{ height: 6px; background: {SURFACE_2}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 3px; }}
QSlider::handle:horizontal {{ background: {TEXT}; width: 16px; height: 16px; margin: -5px 0; border-radius: 8px; }}
QSlider::handle:horizontal:hover {{ background: #ffffff; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px 4px; }}
QScrollBar::handle {{ background: {BORDER}; border-radius: 3px; min-height: 30px; min-width: 30px; }}
QScrollBar::handle:hover {{ background: #4a5d7a; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}

QStatusBar {{ background: {BG}; color: {MUTED}; padding-left: 14px; }}
QStatusBar::item {{ border: none; }}
"""


def apply(app):
    """Fusion style + dark palette + stylesheet. Call once, before building windows."""
    from PyQt5.QtGui import QColor, QFont, QPalette
    app.setStyle("Fusion")
    pal = QPalette()
    for role, color in [(QPalette.Window, BG), (QPalette.WindowText, TEXT), (QPalette.Base, SURFACE),
                        (QPalette.AlternateBase, SURFACE_2), (QPalette.Text, TEXT), (QPalette.Button, SURFACE_2),
                        (QPalette.ButtonText, TEXT), (QPalette.Highlight, ACCENT), (QPalette.HighlightedText, BG),
                        (QPalette.ToolTipBase, SURFACE_2), (QPalette.ToolTipText, TEXT),
                        (QPalette.PlaceholderText, MUTED)]:
        pal.setColor(role, QColor(color))
    app.setPalette(pal)
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(QSS)


def dark_titlebar(widget):
    """Dark native title bar on Windows 10 (build 18985+, attr 20) and older builds (attr 19). No-op elsewhere."""
    if sys.platform != "win32":
        return
    import ctypes
    hwnd, on = int(widget.winId()), ctypes.c_int(1)
    for attr in (20, 19):
        if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(on), ctypes.sizeof(on)) == 0:
            break


def style_chart(fig, ax):
    """Dark matplotlib axes matching the cards. Call right after add_subplot, before plotting text."""
    import matplotlib
    matplotlib.rcParams["font.family"] = ["Segoe UI", "DejaVu Sans"]
    fig.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(BORDER)
    ax.tick_params(colors=MUTED, labelsize=8, length=0, pad=6)
    ax.grid(axis="y", color=BORDER, linewidth=0.8)
    ax.set_axisbelow(True)
