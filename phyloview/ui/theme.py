"""A-scheme application theme (0.49): clean scientific cool-grey UI.

The theme is deliberately limited to the application *shell*: menus, tool
bars, dock/style panel, form controls, scroll bars and status bar.  The
scientific colour maps (theta / EQP-IC / heat / custom gradient) and their
legends are NOT touched here -- those live in ``rendering/colormap.py`` and
are data colours, not UI chrome.

Import from ``main.py`` and call :func:`apply_theme` once the QApplication
exists.  The stylesheet is plain Qt Style Sheets so it works with the frozen
one-file build and needs no extra resources.
"""

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QProxyStyle, QStyle, QStyleOptionButton

# Single source of truth for the palette (also used by the regression tests).
ACCENT = "#2F6B8A"          # deep cyan-blue: menus, buttons, group title bar
ACCENT_DARK = "#24556F"     # pressed state
ACCENT_LIGHT = "#DCEAF2"    # hover / selected soft fill
SURFACE = "#F8FAFC"         # panels
HEADER = "#E4EBF2"          # menu bar / group titles / dock title
BASE = "#EEF2F6"            # application background
FIELD = "#FFFFFF"           # input fields
CANVAS = "#FFFFFF"          # tree canvas stays white for clean exports
LINE = "#CFD9E2"            # 1px borders
TEXT = "#2C3E50"            # primary text / tip labels
TITLE_INK = "#162637"       # 0.53: deep ink for group titles (FigTree-style)
TITLE_BG = "#D8E4EE"        # 0.53: soft strip behind every group title
TITLE_BG_COLLAPSED = "#C9DBEA"  # 0.53: slightly deeper strip when folded
TITLE_H = 28                # 0.62: taller strip so text/check/arrow can centre
TRIANGLE_SIZE = 19          # 0.62: slightly larger disclosure triangle (px)
TITLE_FONT_SIZE = 14        # 0.62: larger panel group titles (px)
TITLE_GLYPH_LIFT = 3        # 0.63: glyph ink centre sits below Qt rect centre
TITLE_TOP = 2               # 0.63: lift native glyphs to the visual centre
MUTED = "#708293"           # secondary text / hints
BRANCH = "#4A5A6A"          # default branch colour (deep grey-blue)


class ScientificIndicatorStyle(QProxyStyle):
    """0.51: paint check boxes / radio buttons with unambiguous states.

    The A-scheme is light, so Qt's native unchecked indicator is almost
    invisible against the group-title strip.  A QProxyStyle is used instead of
    a stylesheet ``image:`` so the frozen one-file build needs no external
    icon resources and the actual check mark stays vector-sharp at any DPI.
    """

    SIZE = 14

    def drawPrimitive(self, element, option, painter, widget=None):
        target = (QStyle.PrimitiveElement.PE_IndicatorCheckBox,
                  QStyle.PrimitiveElement.PE_IndicatorRadioButton)
        if element not in target or not isinstance(option, QStyleOptionButton):
            return super().drawPrimitive(element, option, painter, widget)

        radio = element == QStyle.PrimitiveElement.PE_IndicatorRadioButton
        checked = bool(option.state & QStyle.StateFlag.State_On)
        enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        box = option.rect
        side = min(box.width(), box.height(), self.SIZE)
        rect = QRect(
            box.x() + (box.width() - side) // 2,
            box.y() + (box.height() - side) // 2,
            side, side,
        )
        # 0.62: Qt places the group-box indicator 1px above the native title
        # text.  The title strip is taller now, so nudge only panel-header
        # checkboxes down by that pixel to share the strip's exact centre.
        # Hit-testing still uses Qt's original rect (±2px tolerance), so the
        # checkbox click behaviour is unchanged.
        if (not radio and widget is not None
                and bool(widget.property("fig_header"))):
            rect.translate(0, 1)

        if not enabled:
            fill = QColor("#E8EDF2")
            border = QColor("#B8C4CE")
            mark = QColor("#FFFFFF")
        elif checked:
            fill = QColor(ACCENT)
            border = QColor(ACCENT_DARK)
            mark = QColor("#FFFFFF")
        elif hovered:
            fill = QColor(ACCENT_LIGHT)
            border = QColor(ACCENT)
            mark = QColor("#FFFFFF")
        else:
            fill = QColor("#FFFFFF")
            border = QColor(MUTED)
            mark = QColor("#FFFFFF")

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setBrush(QBrush(fill))
        painter.setPen(QPen(border, 1.4))
        if radio:
            painter.drawEllipse(rect.adjusted(1, 1, -1, -1))
            if checked:
                centre = rect.center()
                radius = max(2, side // 4)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(mark))
                painter.drawEllipse(centre, radius, radius)
        else:
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 3.0, 3.0)
            if checked:
                painter.setPen(QPen(mark, 2.0,
                                    Qt.PenStyle.SolidLine,
                                    Qt.PenCapStyle.RoundCap,
                                    Qt.PenJoinStyle.RoundJoin))
                painter.drawLine(
                    QPoint(rect.left() + 3, rect.center().y()),
                    QPoint(rect.left() + 6, rect.bottom() - 3),
                )
                painter.drawLine(
                    QPoint(rect.left() + 6, rect.bottom() - 3),
                    QPoint(rect.right() - 2, rect.top() + 3),
                )
        painter.restore()


def app_stylesheet():
    """Return the full A-scheme Qt stylesheet."""
    return f"""
    QWidget {{
        font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
        font-size: 12px;
        color: {TEXT};
        background: {BASE};
    }}
    QMainWindow, QDialog {{ background: {BASE}; }}
    QDialog {{ border: 1px solid {LINE}; }}

    /* menu bar and menus: selection uses the single accent colour */
    QMenuBar {{
        background: {HEADER};
        border-bottom: 1px solid {LINE};
        padding: 2px 4px;
    }}
    QMenuBar::item {{ padding: 4px 9px; border-radius: 4px; background: transparent; }}
    QMenuBar::item:selected {{ background: {ACCENT}; color: #FFFFFF; }}
    QMenuBar::item:pressed {{ background: {ACCENT_DARK}; color: #FFFFFF; }}
    QMenu {{ background: {FIELD}; border: 1px solid {LINE}; border-radius: 4px; }}
    QMenu::item {{ padding: 5px 22px 5px 12px; }}
    QMenu::item:selected {{ background: {ACCENT}; color: #FFFFFF; }}
    QMenu::separator {{ height: 1px; background: {LINE}; margin: 4px 6px; }}
    QMenu::indicator {{ width: 13px; height: 13px; }}

    /* tool bar / status bar */
    QToolBar {{
        background: {SURFACE};
        border-bottom: 1px solid {LINE};
        spacing: 5px;
        padding: 4px 7px;
    }}
    QToolBar::separator {{ background: {LINE}; width: 1px; margin: 3px 4px; }}
    QStatusBar {{ background: {HEADER}; border-top: 1px solid {LINE}; }}
    QStatusBar QLabel {{ background: transparent; }}

    /* docking style panel */
    QDockWidget {{ background: {SURFACE}; title-bar-text: {TEXT}; }}
    QDockWidget::title {{
        background: {HEADER};
        border-bottom: 1px solid {LINE};
        padding: 5px 8px;
        text-align: left;
    }}
    QDockWidget::close-button, QDockWidget::float-button {{
        background: transparent; border: 0;
    }}

    /* Generic group boxes (dialogs): keep the classic 3px accent rule. */
    QGroupBox {{
        background: {FIELD};
        border: 1px solid {LINE};
        border-radius: 4px;
        margin-top: 12px;
        padding: 7px 8px 8px 8px;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        subcontrol-position: top left;
        left: 6px;
        padding: 2px 8px 2px 8px;
        border-left: 3px solid {ACCENT};
        background: {TITLE_BG};
        color: {TITLE_INK};
        font-weight: 700;
    }}
    QGroupBox:disabled {{ color: {MUTED}; }}
    QGroupBox::title:disabled {{ color: {MUTED}; border-left-color: {LINE}; }}
    QGroupBox[collapsed="true"] {{
        background: #E8F0F6;
        border: 1px solid #B9C7D4;
    }}
    QGroupBox[collapsed="true"]::title {{
        color: {TITLE_INK};
        background: {TITLE_BG_COLLAPSED};
        border-left-color: {ACCENT};
    }}

    /* 0.54: panel-only, full-width FigTree-style headers.  QSS ::title only
       spans the text, so FigGroupBox.paintEvent draws the full-width strip,
       the big triangle and the accent rule.  Qt still lays out the native
       checkbox + title text on top; we only reserve room (margin-top / left)
       and keep our own background transparent so nothing overpaints the art. */
    QGroupBox[fig_header="true"] {{
        background: transparent;
        border: 1px solid {LINE};
        border-radius: 4px;
        margin-top: {TITLE_H}px;
        padding: 4px 8px 8px 8px;
        /* 0.62: set on the widget too; ::title alone is not reflected in
           QStyleOptionGroupBox geometry on Windows. */
        font-size: {TITLE_FONT_SIZE}px;
    }}
    QGroupBox[fig_header="true"]::title {{
        subcontrol-origin: margin;
        subcontrol-position: top left;
        left: 40px;               /* triangle + checkbox painted to the left */
        top: {TITLE_TOP}px;       /* 0.63: visual glyph centre, not rect centre */
        padding: 3px 6px 3px 4px;
        font-size: {TITLE_FONT_SIZE}px;  /* 0.62: larger group titles */
        /* 0.55: the generic QGroupBox::title rule has a 3px accent
           border-left; on a panel header that lands BETWEEN the triangle and
           the checkbox and shows up as a stray vertical rule.  Suppress it
           here (the accent rule we want is painted at the far left edge by
           _FigGroupBox.paintEvent). */
        border-left: none;
        background: transparent;
        color: {TITLE_INK};
        font-weight: 700;
    }}
    QGroupBox[fig_header="true"]:disabled {{ color: {MUTED}; }}
    QGroupBox[fig_header="true"]::title:disabled {{ color: {MUTED}; }}
    QGroupBox[fig_header="true"][collapsed="true"] {{
        background: transparent;
        border: 1px solid #B9C7D4;
    }}
    QGroupBox[fig_header="true"][collapsed="true"]::title {{
        color: {TITLE_INK};
        background: transparent;
        border-left: none;        /* 0.55: no stray rule beside the triangle */
    }}

    /* buttons */
    QPushButton, QToolButton {{
        background: {FIELD};
        color: {TEXT};
        border: 1px solid {LINE};
        border-radius: 4px;
        padding: 4px 9px;
        min-height: 17px;
    }}
    QPushButton:hover, QToolButton:hover {{ background: {ACCENT_LIGHT}; }}
    QPushButton:pressed, QToolButton:pressed {{ background: {LINE}; }}
    QPushButton:checked, QToolButton:checked {{
        background: {ACCENT}; color: #FFFFFF; border-color: {ACCENT};
    }}
    QPushButton:disabled, QToolButton:disabled {{
        color: #9AA8B5; background: {BASE}; border-color: {LINE};
    }}
    QToolButton {{ padding: 3px 7px; }}

    /* 0.65: symmetric grips at the two ends of the dock title bar.
       0.69: enlarged to the same 30x25 box as the four icon buttons; the
       stylesheet wins over setFixedSize(), so the size lives here too; the
       28x23 content box plus the 1px border gives the same 30x25 outer box. */
    QToolButton#dockDragHandle, QToolButton#dockFloatButton {{
        padding: 0; margin: 0;
        min-width: 28px; max-width: 28px;
        min-height: 23px; max-height: 23px;
        qproperty-alignment: AlignCenter;
        font-size: 13px;
    }}
    QToolButton#dockDragHandle {{ cursor: size-all; }}

    /* form controls */
    QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
        background: {FIELD};
        color: {TEXT};
        border: 1px solid {LINE};
        border-radius: 4px;
        padding: 2px 5px;
        min-height: 17px;
        selection-background-color: {ACCENT};
        selection-color: #FFFFFF;
    }}
    QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus,
    QComboBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{
        border-color: {ACCENT};
    }}
    QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled,
    QComboBox:disabled {{ background: {BASE}; color: #9AA8B5; }}
    QComboBox::drop-down {{ border: 0; width: 15px; }}
    QComboBox::down-arrow {{
        image: none;
        border-left: 4px solid transparent;
        border-right: 4px solid transparent;
        border-top: 5px solid {MUTED};
        margin-right: 5px;
    }}
    QComboBox QAbstractItemView, QListView, QTreeView {{
        background: {FIELD};
        border: 1px solid {LINE};
        border-radius: 3px;
        selection-background-color: {ACCENT};
        selection-color: #FFFFFF;
    }}
    QLabel {{ background: transparent; }}
    QCheckBox, QRadioButton {{ background: transparent; spacing: 6px; }}

    /* sliders and scroll bars */
    QSlider::groove:horizontal {{
        height: 4px; background: {LINE}; border-radius: 2px;
    }}
    QSlider::handle:horizontal {{
        width: 12px; margin: -5px 0;
        background: {ACCENT}; border: 1px solid {ACCENT}; border-radius: 5px;
    }}
    QSlider::groove:vertical {{ width: 4px; background: {LINE}; border-radius: 2px; }}
    QSlider::handle:vertical {{
        height: 12px; margin: 0 -5px;
        background: {ACCENT}; border: 1px solid {ACCENT}; border-radius: 5px;
    }}
    QScrollBar:vertical {{
        background: {SURFACE}; width: 12px; margin: 0; border-left: 1px solid {LINE};
    }}
    QScrollBar:horizontal {{
        background: {SURFACE}; height: 12px; margin: 0; border-top: 1px solid {LINE};
    }}
    QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{
        background: #B9C7D4; border-radius: 5px; min-height: 24px; min-width: 24px;
    }}
    QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{
        background: {ACCENT};
    }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

    /* tabs, progress (EQP-IC dialog) and tooltips */
    QTabBar::tab {{
        background: {HEADER}; color: {TEXT};
        border: 1px solid {LINE}; border-bottom: 0;
        border-top-left-radius: 4px; border-top-right-radius: 4px;
        padding: 5px 11px;
    }}
    QTabBar::tab:selected {{ background: {FIELD}; color: {ACCENT}; font-weight: 600; }}
    QProgressBar {{
        background: {SURFACE}; border: 1px solid {LINE}; border-radius: 4px;
        text-align: center; min-height: 16px;
    }}
    QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
    QToolTip {{
        background: {TEXT}; color: #FFFFFF; border: 0;
        border-radius: 3px; padding: 5px 7px;
    }}
    QGraphicsView {{ background: {CANVAS}; border: 0; }}
    QFrame {{ border-color: {LINE}; }}
    """


def apply_theme(app):
    """Install the A-scheme stylesheet and 0.51 indicators (idempotent)."""
    if app is None:
        return
    if not app.property("phyloclearIndicatorStyle"):
        app.setStyle(ScientificIndicatorStyle(app.style()))
        app.setProperty("phyloclearIndicatorStyle", True)
    app.setStyleSheet(app_stylesheet())
