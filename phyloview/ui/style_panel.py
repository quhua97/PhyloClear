"""Style editing panel (dock widget) for branches, nodes and annotations.

All controls apply their changes immediately (live refresh) — there is no
separate "Apply" button.
"""

import os

from PySide6.QtCore import Qt, Signal, QObject, QEvent, QSettings, QPointF, QRect, QTimer, QSize
from PySide6.QtGui import QColor, QPainter, QFont, QIcon, QPixmap, QPen
from PySide6.QtWidgets import (
    QWidget,
    QStyle,
    QStyleOptionGroupBox,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QGroupBox,
    QFormLayout,
    QDialog,
    QDialogButtonBox,
    QComboBox,
    QSpinBox,
    QDoubleSpinBox,
    QAbstractSpinBox,
    QSlider,
    QCheckBox,
    QPushButton,
    QToolButton,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QColorDialog,
    QScrollArea,
    QFrame,
    QMenu,
)

from ..rendering.colormap import COLORBAR_COLORMAPS  # 0.18 colour schemes
from . import theme as _theme  # 0.54: shared header geometry / palette


# ---------------------------------------------------------------------------
# 0.53: per-group expand/collapse state, persisted across restarts and
# projects.  Qt owns no such state for QGroupBox (a checkable box only knows
# checked/unchecked), so we keep our own boolean and store it in QSettings.
# Keyed by the *source* key (stable English), never by translated text, so a
# language switch cannot orphan the remembered preference.
_GROUP_SETTINGS_ORG = "PhyloClear"
_GROUP_SETTINGS_APP = "PanelExpansion"
_GROUP_EXPANDED_PREFIX = "expanded/"


def _group_settings():
    """The QSettings store holding panel expand/collapse preferences."""
    return QSettings(_GROUP_SETTINGS_ORG, _GROUP_SETTINGS_APP)


# 0.67: the dock title-bar tool buttons used to show their translated text,
# e.g. "Back to bottom" / "Collapse all".  In English those labels made the
# title bar's sizeHint ~818 px wide, so QDockWidget stretched the whole right
# panel to 818 px and squeezed the tree canvas to 456 px.  We keep the text in
# text()/tooltip (for accessibility, tests and discoverability) but render a
# compact icon instead, so no locale can inflate the panel width.
_PANEL_TOOL_BTN_W = 30  # px — 0.69: all six title-bar buttons share this width
_PANEL_TOOL_BTN_H = 25  # px — 0.69: all six title-bar buttons share this height


def _panel_tool_icon(kind):
    """Return a small, theme-coloured icon for a title-bar tool button.

    0.69: the four glyphs follow the user-supplied artwork exactly:
      * ``top``    — a horizontal stop bar with a stem-and-arrow pointing up
      * ``bottom`` — the vertical flip of ``top``
      * ``collapse`` — two stacked upward chevrons
      * ``expand``   — the vertical flip of ``collapse`` (two downward chevrons)
    The old bracket/plus and double-chevron-with-bar drawings were hard to
    distinguish at 18 px and did not match the requested visual language.
    """
    n = 18
    pix = QPixmap(n, n)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor(_theme.TEXT), 1.9, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    if kind == "collapse":          # double up chevrons
        p.drawLine(2, 11, 9, 4)
        p.drawLine(9, 4, 16, 11)
        p.drawLine(2, 16, 9, 9)
        p.drawLine(9, 9, 16, 16)
    elif kind == "expand":          # double down chevrons (vertical flip)
        p.drawLine(2, 7, 9, 14)
        p.drawLine(9, 14, 16, 7)
        p.drawLine(2, 2, 9, 9)
        p.drawLine(9, 9, 16, 2)
    elif kind == "top":             # stop bar + up arrow with stem
        p.drawLine(2, 2, 16, 2)
        p.drawLine(9, 4, 9, 16)
        p.drawLine(3, 10, 9, 4)
        p.drawLine(15, 10, 9, 4)
    elif kind == "bottom":          # vertical flip of "top"
        p.drawLine(2, 16, 16, 16)
        p.drawLine(9, 14, 9, 2)
        p.drawLine(3, 8, 9, 14)
        p.drawLine(15, 8, 9, 14)
    p.end()
    return QIcon(pix)


class _PanelTitleBar(QWidget):
    """0.64: custom dock title bar that keeps Qt's drag/dock behaviour.

    QDockWidget handles moving/docking itself for mouse events that the title
    bar widget does not consume.  Buttons in the bar accept their own clicks;
    all other mouse events must be ignored so the empty strip stays draggable.
    """

    def mousePressEvent(self, event):
        event.ignore()

    def mouseMoveEvent(self, event):
        event.ignore()

    def mouseDoubleClickEvent(self, event):
        event.ignore()


class _PanelDragHandle(QToolButton):
    """0.65: square grip at the left end of the dock title bar.

    It is the mirror image of the float button at the right end.  Qt's
    QDockWidget moves/floats itself when a mouse event on its title bar is
    left unhandled, so this grip accepts no mouse events: pressing or dragging
    it is delegated to QDockWidget and moves the (floating) panel.
    """

    def mousePressEvent(self, event):
        event.ignore()

    def mouseMoveEvent(self, event):
        event.ignore()

    def mouseDoubleClickEvent(self, event):
        event.ignore()


def _group_expanded_is_set(box):
    key = getattr(box, "_source_key", "")
    return bool(key) and _group_settings().contains(
        _GROUP_EXPANDED_PREFIX + key)


def _load_group_expanded(box, default=True):
    key = getattr(box, "_source_key", "")
    if not key:
        return default
    value = _group_settings().value(_GROUP_EXPANDED_PREFIX + key)
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "1", "yes")


def _save_group_expanded(box, expanded):
    key = getattr(box, "_source_key", "")
    if not key:
        return
    s = _group_settings()
    s.setValue(_GROUP_EXPANDED_PREFIX + key, bool(expanded))
    s.sync()


class _NoWheelFilter(QObject):
    """Block the mouse wheel from changing spin-box / combo-box values.

    Numbers (width, font size, size, stretch, layout choice, node shape) must
    be adjusted with the arrows or the keyboard, never by scrolling over them.
    Wheel events on the canvas (zoom) are unaffected because that widget is
    not a child of this panel.

    The wheel is *not* swallowed silently: scrolling over a numeric control
    scrolls the panel instead, so a long panel stays navigable.
    """

    def __init__(self, scroller=None, parent=None):
        super().__init__(parent)
        self._scroller = scroller

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.Type.Wheel
                and isinstance(obj, (QAbstractSpinBox, QComboBox, QSlider))):
            # 2.1: the new sliders must behave like the spin boxes — a wheel
            # scrolls the panel, it never nudges the value.
            self._scroll_panel(event)
            return True
        return False

    def _scroll_panel(self, event):
        if self._scroller is None:
            return
        bar = self._scroller.verticalScrollBar()
        if bar is None:
            return
        delta = event.angleDelta().y()
        if delta:
            bar.setValue(bar.value() - delta)


class _FigGroupBox(QGroupBox):
    """0.54: FigTree-style group with a full-width dark title strip.

    Qt's ``QGroupBox::title`` subcontrol only paints behind the *text*, so a
    stylesheet alone cannot span the whole header row.  We let Qt lay out and
    draw the native checkbox + title text (via the ``fig_header`` QSS rule),
    then overpaint the full-width strip and the large disclosure triangle in
    ``paintEvent``.  Paint order matters: the strip is drawn first (bottom),
    then Qt draws the checkbox/text on top of it.

    The triangle is drawn to the LEFT of the checkbox by reserving QSS
    ``left: 40px`` for the checkbox/title; the triangle occupies x≈8..34.
    """

    TRI_LEFT = 7          # x of the triangle box
    TRI_RIGHT = 33        # right edge of the triangle box
    RULE_W = 3            # accent rule width on the far left

    def __init__(self, parent=None):
        super().__init__(parent)
        # Property drives the panel-only QSS selector (does not affect dialogs).
        self.setProperty("fig_header", True)
        # 0.62: the QSS ::title font-size rule is not always reflected in the
        # QStyleOptionGroupBox geometry on Windows, so set the widget font as
        # well.  Qt then lays out the native title/checkbox with the same
        # larger metric that the stylesheet paints.
        title_font = QFont(self.font())
        title_font.setPixelSize(_theme.TITLE_FONT_SIZE)
        title_font.setBold(True)
        self.setFont(title_font)

    def _strip_colour(self):
        collapsed = bool(self.property("collapsed"))
        name = (_theme.TITLE_BG_COLLAPSED if collapsed else _theme.TITLE_BG)
        return QColor(name)

    def _triangle_colour(self):
        if not self.isEnabled():
            return QColor(_theme.MUTED)
        return QColor(_theme.TITLE_INK)

    def _title_label_rect(self):
        """The rectangle Qt uses for the native title text.

        0.55 used this to centre the painted triangle on the text; 0.62 keeps
        the helper for geometry inspection/tests but centres everything on
        the full strip instead.  ``SC_GroupBoxLabel`` exists in PySide6 but
        is still guarded for portability.
        """
        try:
            opt = QStyleOptionGroupBox()
            opt.initFrom(self)
            opt.text = self.title()
            return self.style().subControlRect(
                QStyle.ComplexControl.CC_GroupBox, opt,
                QStyle.SubControl.SC_GroupBoxLabel, self)
        except (AttributeError, TypeError):
            return None

    def paintEvent(self, event):
        # 1) full-width dark strip behind everything (inside the 1px frame)
        h = _theme.TITLE_H
        w = self.width()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        strip = QRect(1, 1, max(0, w - 2), h - 1)
        painter.fillRect(strip, self._strip_colour())
        # left accent rule (kept from 0.49, now part of the painted strip)
        painter.fillRect(QRect(1, 1, self.RULE_W, h - 1),
                         QColor(_theme.ACCENT))
        # 2) large disclosure triangle, before (left of) the checkbox.
        # 0.62: centre on the strip itself.  The 0.55 code aligned the arrow to
        # the native label rect, which sat 4-5px above the strip centre; after
        # enlarging the title font we instead centre label/check/arrow together
        # on TITLE_H.
        arrow = "▾" if bool(getattr(self, "_expanded", True)) else "▸"
        font = QFont()
        font.setPixelSize(_theme.TRIANGLE_SIZE)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(self._triangle_colour())
        cy = h / 2.0
        box_h = max(_theme.TRIANGLE_SIZE + 2, h)
        tri_box = QRect(self.TRI_LEFT,
                        int(round(cy - box_h / 2.0)),
                        self.TRI_RIGHT - self.TRI_LEFT, box_h)
        painter.drawText(tri_box, Qt.AlignmentFlag.AlignCenter, arrow)
        painter.end()
        # 3) Qt draws the frame, native checkbox and title text on top
        super().paintEvent(event)


# English strings used by QColorDialog's own (non-native) widgets.  Qt builds
# these labels in C++ and never runs them through our Translator, so 0.01
# translates them explicitly; see :func:`localize_color_dialog`.
COLOR_DIALOG_STRINGS = (
    "Select Color",
    "&Basic colors", "&Custom colors", "Hu&e:", "&Sat:", "&Val:",
    "&Red:", "&Green:", "Bl&ue:", "A&lpha channel:", "&HTML:",
    "&Pick Screen Color", "&Add to Custom Colors", "OK", "Cancel",
)


def localize_color_dialog(dialog, tr):
    """Make Qt's colour picker follow the application language (0.01).

    ``QColorDialog.getColor`` opens the *native* Windows dialog whose buttons
    and labels are always in the OS language, even when the UI is Chinese.
    Forcing the Qt implementation and translating its child widgets fixes it.
    """
    dialog.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)
    dialog.setWindowTitle(tr("Select Color"))
    # Standard buttons first — the generic pass below only recognises the
    # original English texts, so OK/Cancel must be handled before that.
    for box in dialog.findChildren(QDialogButtonBox):
        for button in box.buttons():
            role = box.standardButton(button)
            if role == QDialogButtonBox.StandardButton.Ok:
                button.setText(tr("OK"))
            elif role == QDialogButtonBox.StandardButton.Cancel:
                button.setText(tr("Cancel"))
            elif role == QDialogButtonBox.StandardButton.Reset:
                button.setText(tr("Reset"))
    for cls in (QLabel, QPushButton, QCheckBox, QGroupBox):
        for widget in dialog.findChildren(cls):
            if not hasattr(widget, "text"):
                continue
            source = widget.text()
            if source not in COLOR_DIALOG_STRINGS:
                continue
            translated = tr(source)
            if translated != source:
                # Chinese labels do not need Qt's '&' mnemonic; keeping it
                # would underline a CJK character.
                widget.setText(translated.lstrip("&"))


class ColorButton(QPushButton):
    """A button that shows a color swatch and opens a localized color dialog."""

    colorChanged = Signal(str)

    def __init__(self, color="#1f77b4", translator=None, allow_unset=False):
        super().__init__()
        self._translator = translator
        self._allow_unset = bool(allow_unset)
        self._unset = False
        self._color = QColor(color)
        self.setFixedWidth(64)
        self.clicked.connect(self._pick)
        self._refresh()

    def _t(self, source):
        return self._translator.tr(source) if self._translator else source

    def set_translator(self, translator):
        self._translator = translator

    def contextMenuEvent(self, event):
        """0.48: right-click clears a boundary colour back to 'not set'."""
        if not self._allow_unset:
            return super().contextMenuEvent(event)
        menu = QMenu(self)
        action = menu.addAction(self._t("Clear color"))
        if menu.exec(event.globalPos()) is action:
            self.set_color(None)

    def _refresh(self):
        if self._allow_unset and self._unset:
            self.setText("–")
            self.setStyleSheet(
                "QPushButton { background-color: #F4F4F4; border: 1px dashed #999; "
                "border-radius: 3px; color: #666; }"
            )
            return
        self.setText("")
        self.setStyleSheet(
            "QPushButton { background-color: %s; border: 1px solid #888; border-radius: 3px; }"
            % self._color.name()
        )

    def _pick(self):
        if self._allow_unset and self._unset:
            start = QColor("#FFDD57")
        else:
            start = self._color
        dialog = QColorDialog(start, self)
        localize_color_dialog(dialog, self._t)
        if dialog.exec():
            c = dialog.currentColor()
            if c.isValid():
                self.set_color(c.name())

    def set_color(self, hex_color, emit=True):
        if hex_color is None and self._allow_unset:
            self._unset = True
            self._refresh()
            if emit:
                self.colorChanged.emit("")   # Signal(str): empty == cleared
            return
        self._unset = False
        self._color = QColor(hex_color or "#FFDD57")
        self._refresh()
        if emit:
            self.colorChanged.emit(self._color.name())

    def color(self):
        if self._allow_unset and self._unset:
            return None
        return self._color.name()


class StylePanel(QWidget):
    """Collects style edits and emits them via plain callbacks (live)."""

    def __init__(self, style, translator, parent=None):
        super().__init__(parent)
        self.style = style
        self.translator = translator
        self._t = translator.tr
        self.selected_node = None
        self.on_style_change = None    # (dict) -> None   — any control changed
        self.on_layout_change = None   # (mode) -> None
        self.on_stretch = None         # () -> None       — horizontal/vertical stretch
        self.on_branch_order = None    # (mode) -> None   — clade ordering by size
        self.on_root_branch = None     # (node) -> None   — reroot on the selected clade's branch
        self.on_midpoint_root = None   # () -> None       — midpoint rooting
        self.on_unroot = None          # () -> None       — 0.64: remove rooting
        self.on_rotate = None          # (node) -> None   — flip node / subtrees
        self.on_collapse = None        # (node) -> None   — collapse clade to a triangle
        self.on_expand = None          # (node) -> None   — expand a collapsed clade
        self.on_expand_all = None      # () -> None       — expand every collapsed clade
        self.on_collapse_label = None  # (node, text) -> None
        # label annotations (1.5) — replace tip labels from a spreadsheet
        self.on_import_table = None    # () -> None      — open a file dialog
        self.on_reload_table = None    # () -> None      — re-read the file
        self.on_clear_table = None     # () -> None      — drop the table
        self.on_auto_sync = None       # (bool) -> None  — watch file changes
        self.on_has_header = None      # (bool) -> None  — first row is a header
        self.on_sheet = None           # (name) -> None  — pick another sheet
        self.on_columns = None         # ([int]) -> None — columns to show
        self.on_separator = None       # (str) -> None   — join separator
        # 0.09: support-metric names shown in the panel are editable; this
        # callback reports an edit so the owner can rename the metric and
        # refresh the canvas (when "Show metric names" is on).
        self.on_support_label_edited = None  # (key, text) -> None
        # 0.61: panel-level support import / delete-imported entry points.
        self.on_import_support = None          # () -> None
        self.on_delete_imported_support = None # () -> None
        # 0.52 BioGeoBEARS: callbacks for the import button / model switch.
        self.on_biogeo_import = None        # () -> None — open the import dialog
        self.on_biogeo_model = None         # (name) -> None — active model changed
        # label formatting (1.6) — bold / italic / colour from the sheet
        self.on_sync_format = None     # (bool) -> None  — copy cell emphasis
        self._translatable = []        # (widget_or_setter, source_key)
        # 2.1: every numeric control is a slider + spin box pair. The spin box
        # remains the public attribute (setValue still works from the outside),
        # while the slider is the quick way to scrub a value.
        self._slider_pairs = []        # (QSlider, spin box, factor)
        self._slider_syncing = False
        # The scale bar has no numeric offset controls any more (2.1); this
        # mirrors the latest drag so the value can be persisted with settings.
        self._scale_bar_offset = (0.0, 0.0)
        # Guard flag: True while we fill the annotation controls ourselves, so
        # the "changed" handlers do not fire back at the model.
        self._populating = False
        self._annotations = None
        self._annot_matched = 0
        self._annot_total = 0
        # 1.8: the support-value checkboxes are rebuilt for each tree, since
        # a QuartetScores file and an IQ-TREE file expose different metrics.
        self._support_field_specs = []
        self.support_field_checks = []
        # All groups live in an inner container that is placed inside a scroll
        # area: the panel is taller than a typical window, so without this the
        # bottom groups (View / Tree Operations) were clipped and unreachable.
        self._content = QWidget(self)
        self._build()
        self._connect_live()
        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setWidget(self._content)
        # 0.55: "Fold all / Expand all" strip at the very top of the panel.
        # 0.64: this strip becomes the dock's title bar (the previously empty
        # native strip is replaced); standalone StylePanel still shows it.
        self.fold_all_bar = _PanelTitleBar(self)
        bar = QHBoxLayout(self.fold_all_bar)
        bar.setContentsMargins(4, 3, 4, 3)
        bar.setSpacing(6)
        # 0.65: square drag grip at the far left — the mirror of the float
        # button at the far right.  It consumes no mouse input so QDockWidget
        # moves/floats the panel when the user drags it (fixes "floated but
        # there is nowhere to grab to move it").
        self.dock_drag_btn = _PanelDragHandle(self.fold_all_bar)
        self.dock_drag_btn.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.dock_drag_btn.setText("⠿")
        self._reg(lambda text: self.dock_drag_btn.setToolTip(text),
                  "Drag panel")
        self.dock_drag_btn.setToolTip(self._t("Drag panel"))
        self.dock_drag_btn.setObjectName("dockDragHandle")
        # 0.69: the two grips used to be 24x21 under QSS while the four icon
        # buttons were 30x25, so the first/last white boxes looked smaller.
        self.dock_drag_btn.setFixedSize(_PANEL_TOOL_BTN_W, _PANEL_TOOL_BTN_H)
        self.dock_drag_btn.setVisible(False)  # shown when used as dock bar
        bar.addWidget(self.dock_drag_btn)
        self.btn_collapse_all = QToolButton(self.fold_all_bar)
        self.btn_expand_all = QToolButton(self.fold_all_bar)
        # 0.61: scroll-to-top / scroll-to-bottom beside fold buttons.
        self.btn_scroll_top = QToolButton(self.fold_all_bar)
        self.btn_scroll_bottom = QToolButton(self.fold_all_bar)
        for button, source_key, icon_kind in (
                (self.btn_collapse_all, "Collapse all", "collapse"),
                (self.btn_expand_all, "Expand all", "expand"),
                (self.btn_scroll_top, "Back to top", "top"),
                (self.btn_scroll_bottom, "Back to bottom", "bottom")):
            # 0.67: compact icon buttons.  text() keeps the translated label
            # (tests + screen readers + tooltip) but the visible face is a
            # fixed-width icon, so English can no longer widen the dock.
            button.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonIconOnly)
            button.setIcon(_panel_tool_icon(icon_kind))
            button.setIconSize(QSize(18, 18))
            button.setFixedSize(_PANEL_TOOL_BTN_W, _PANEL_TOOL_BTN_H)
            self._reg(button.setText, source_key)
            button.setText(self._t(source_key))
            self._reg(button.setToolTip, source_key)
            button.setToolTip(self._t(source_key))
            bar.addWidget(button)
        bar.addStretch(1)
        # 0.64: the custom dock title bar replaces Qt's native one (which
        # showed only an empty strip + float button), so restore floating.
        self.dock_float_btn = QToolButton(self.fold_all_bar)
        self.dock_float_btn.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.dock_float_btn.setText("⇱")
        self._reg(lambda text: self.dock_float_btn.setToolTip(text),
                  "Float panel")
        self.dock_float_btn.setToolTip(self._t("Float panel"))
        self.dock_float_btn.setObjectName("dockFloatButton")
        # 0.69: match the four icon buttons exactly (30x25).
        self.dock_float_btn.setFixedSize(_PANEL_TOOL_BTN_W, _PANEL_TOOL_BTN_H)
        self.dock_float_btn.setVisible(False)  # only shown once used as dock bar
        bar.addWidget(self.dock_float_btn)
        self.btn_collapse_all.clicked.connect(self.collapse_all_groups)
        self.btn_expand_all.clicked.connect(self.expand_all_groups)
        self.btn_scroll_top.clicked.connect(self.scroll_to_top)
        self.btn_scroll_bottom.clicked.connect(self.scroll_to_bottom)
        outer = QVBoxLayout(self)
        # 0.61: the old fold bar / content gap was ~31px; keep it tight.
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self.fold_all_bar)
        self._scroll.setViewportMargins(0, 0, 0, 0)
        outer.addWidget(self._scroll)
        # Forbid the scroll wheel from nudging any numeric / combo control.
        # Install on the panel (catches descendant events) and on each
        # individual control as a guaranteed backstop.
        self._no_wheel_filter = _NoWheelFilter(self._scroll, self)
        self.installEventFilter(self._no_wheel_filter)
        for w in self.findChildren(QAbstractSpinBox):
            w.installEventFilter(self._no_wheel_filter)
        for w in self.findChildren(QComboBox):
            w.installEventFilter(self._no_wheel_filter)
        for w in self.findChildren(QSlider):
            w.installEventFilter(self._no_wheel_filter)
        # 0.51: keep every translated label inside the panel instead of relying
        # on a horizontal scrollbar that hides the right edge of the controls.
        self._update_content_width()
        # 0.65: width sync happens in showEvent (after layout is final) —
        # doing it in __init__ reads the pre-layout default width (~640px).

    def showEvent(self, event):
        """0.65: sync Unroot width once the layout has real geometry."""
        super().showEvent(event)
        QTimer.singleShot(0, self._sync_unroot_width)

    # -- small helpers -----------------------------------------------------
    def _reg(self, setter, source_key):
        self._translatable.append((setter, source_key))

    def _label(self, source_key):
        lbl = QLabel()
        self._reg(lbl.setText, source_key)
        lbl.setText(self._t(source_key))
        return lbl

    def _group(self, source_key):
        g = _FigGroupBox()
        g._plain_title = ""
        g._source_key = source_key
        # 0.53: expansion is independent of the enable checkbox.  Every group
        # (including non-checkable Layout / Branch) gets its own remembered
        # state; default is expanded (matches the pre-0.53 look for enabled
        # sections).
        g._expanded = _load_group_expanded(g, True)
        g.setProperty("collapsed", not g._expanded)
        # 0.53: clicking the title strip toggles expansion (FigTree style).
        g.installEventFilter(self)
        self._reg(lambda text, box=g: self._set_group_title(box, text),
                  source_key)
        self._set_group_title(g, self._t(source_key))
        self._apply_expansion(g, persist=False)
        return g

    def _set_group_title(self, box, text):
        """0.55: display the *plain* feature name only.

        The painted big triangle reports expansion, the checkbox reports
        enablement — so the old ``· 已关闭/Off`` suffix is redundant and, as
        the user pointed out, clutters the header.  Expansion and enablement
        stay fully decoupled; only the visual suffix is gone.
        """
        box._plain_title = text
        box.setTitle(text)

    def _apply_expansion(self, box, persist=True):
        """Apply a group's own expanded flag to its height + QSS property."""
        expanded = bool(getattr(box, "_expanded", True))
        box.setProperty("collapsed", not expanded)
        if expanded:
            box.setMaximumHeight(16777215)
        else:
            # 0.54: show ONLY the painted title strip — not a pixel of the
            # content.  The strip is TITLE_H tall; allow 2px for the frame
            # border.  0.51's fontMetric()+22 left a sliver of child widgets
            # visible (the user's screenshot); this tighter bound removes it.
            box.setMaximumHeight(_theme.TITLE_H + 2)
        self._set_group_title(box, getattr(box, "_plain_title", ""))
        if isinstance(box, _FigGroupBox):
            box.update()  # repaint the strip/triangle at the new height
        box.style().polish(box)
        box.update()
        if persist:
            _save_group_expanded(box, expanded)
            # 0.53: a compact panel should not leave a horizontal scrollbar
            # after a group grows; recompute the fitted width.
            self._update_content_width()

    def _toggle_expansion(self, box):
        """User action: flip this one group's expanded state and remember it."""
        box._expanded = not bool(getattr(box, "_expanded", True))
        self._apply_expansion(box, persist=True)

    def set_group_expanded(self, box, expanded, persist=True):
        """Public: explicitly expand/fold one group (used by tests / menus)."""
        box._expanded = bool(expanded)
        self._apply_expansion(box, persist=persist)

    def is_group_expanded(self, box):
        return bool(getattr(box, "_expanded", True))

    # -- 0.61: scroll-to-top / scroll-to-bottom --------------------------
    def scroll_to_top(self):
        bar = self._scroll.verticalScrollBar()
        if bar is not None:
            bar.setValue(bar.minimum())

    def scroll_to_bottom(self):
        bar = self._scroll.verticalScrollBar()
        if bar is not None:
            bar.setValue(bar.maximum())

    def _on_import_support_clicked(self):
        if self.on_import_support:
            self.on_import_support()

    def _on_delete_imported_clicked(self):
        if self.on_delete_imported_support:
            self.on_delete_imported_support()

    def set_imported_support_label(self, label):
        """Show which source tree the imported metric came from (0.61)."""
        has_imported = any(key == "imported"
                           for key, _ in self._support_field_specs)
        if not has_imported:
            label = ""
        self._imported_support_label = label
        self.support_delete_imported_btn.setEnabled(bool(label))
        if label:
            self.support_import_badge.setText(self._t("Imported from: %s") % label)
        else:
            self.support_import_badge.setText("")
        self.support_import_badge.setVisible(bool(label))

    def all_groups(self):
        """Every foldable panel group (including non-checkable ones)."""
        return [box for box in self.findChildren(QGroupBox)
                if hasattr(box, "_source_key")]

    def collapse_all_groups(self):
        """0.55: fold every panel group; states persist like single clicks."""
        for box in self.all_groups():
            self.set_group_expanded(box, False, persist=True)

    def expand_all_groups(self):
        """0.55: expand every panel group; states persist like single clicks."""
        for box in self.all_groups():
            self.set_group_expanded(box, True, persist=True)

    def _refresh_group_titles(self):
        for box in self.findChildren(QGroupBox):
            if hasattr(box, "_plain_title"):
                self._set_group_title(box, box._plain_title)

    def eventFilter(self, obj, event):
        """0.54: click the painted title strip to fold/unfold the group.

        The enable checkbox now sits AFTER the big triangle (QSS ``left:40``).
        Clicks on the checkbox are left to Qt so it toggles enablement; clicks
        anywhere else on the strip — including the triangle — toggle
        expansion.  We ask Qt for the checkbox's real rectangle rather than
        assuming a fixed x offset, so this stays correct if the QSS margin
        changes.
        """
        if (isinstance(obj, QGroupBox)
                and hasattr(obj, "_source_key")
                and event.type() == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton):
            pos = event.position()
            point = pos.toPoint() if isinstance(pos, QPointF) else pos
            title_h = _theme.TITLE_H
            if 0 <= point.y() <= title_h:
                if obj.isCheckable():
                    # Ask Qt for the native checkbox rectangle (PySide6 does
                    # expose SC_GroupBoxCheckBox even though dir() hides it).
                    check_rect = None
                    try:
                        opt = QStyleOptionGroupBox()
                        opt.initFrom(obj)
                        opt.text = obj.title()
                        check_rect = obj.style().subControlRect(
                            QStyle.ComplexControl.CC_GroupBox, opt,
                            QStyle.SubControl.SC_GroupBoxCheckBox, obj)
                    except Exception:
                        check_rect = None
                    if check_rect is not None:
                        if check_rect.adjusted(-2, -2, 2, 2).contains(point):
                            return False  # Qt toggles the enable checkbox
                    else:
                        # Fallback: checkbox starts at the QSS left offset.
                        cb_left = getattr(obj, "_checkbox_x", 40)
                        if cb_left - 2 <= point.x() <= cb_left + 18:
                            return False
                self._toggle_expansion(obj)
                return True
        return super().eventFilter(obj, event)

    def _check_group(self, source_key, checked):
        """A checkable group: the checkbox also drives expansion (0.64).

        Qt keeps child widgets alive (merely disabled) across uncheck-check
        cycles, so dynamic controls survive.  0.64 supersedes the 0.53
        "fully decoupled" rule at the user's request: checking a feature
        expands it, unchecking folds it.  Clicking the title strip is still
        an independent manual toggle, and both paths persist to QSettings.
        """
        g = self._group(source_key)
        g.setCheckable(True)
        g.setChecked(bool(checked))
        # First run (no user preference yet): a disabled feature starts folded
        # so the panel stays compact, matching the 0.52 look.  Once the user
        # has touched the header, their choice is persisted and wins.
        if not _group_expanded_is_set(g):
            g._expanded = bool(checked)
            self._apply_expansion(g, persist=False)
        g.toggled.connect(lambda _state, box=g: self._set_group_title(
            box, getattr(box, "_plain_title", "")))
        # 0.64: check -> expand, uncheck -> collapse (manual header clicks
        # remain free to override either state afterwards).
        g.toggled.connect(
            lambda state, box=g: self.set_group_expanded(box, bool(state)))
        self._set_group_title(g, getattr(g, "_plain_title", ""))
        return g

    def _btn(self, source_key):
        b = QPushButton()
        self._reg(b.setText, source_key)
        b.setText(self._t(source_key))
        return b

    def _check(self, source_key):
        c = QCheckBox()
        self._reg(c.setText, source_key)
        c.setText(self._t(source_key))
        return c

    # 0.67: cap the measured content width.  English labels are much longer
    # than Chinese ones and QLineEdit's default sizeHint (~242px) inflates the
    # layout hint further; without a cap the dock grew past 700px and starved
    # the canvas.  All real labels still fit within this cap (verified in the
    # 0.67 regression), and the scroll area handles any residual overflow.
    _PREFERRED_WIDTH_CAP = 600

    def preferred_width(self):
        """0.67: width required by the current locale's content, capped."""
        layout = self._content.layout()
        w = layout.sizeHint().width() if layout is not None else 0
        w = max(w, self._content.sizeHint().width(),
                self._content.minimumSizeHint().width())
        # Scroll-area frame + vertical scrollbar gutter + dock padding.
        return min(int(w + 26), self._PREFERRED_WIDTH_CAP)

    def _update_content_width(self):
        layout = self._content.layout()
        w = layout.sizeHint().width() if layout is not None else 0
        w = max(w, self._content.sizeHint().width(),
                self._content.minimumSizeHint().width())
        if w > 0:
            # 0.67: keep the content's floor below the capped dock width so
            # the scroll area never grows a horizontal scrollbar.
            self._content.setMinimumWidth(
                min(int(w), self._PREFERRED_WIDTH_CAP - 26))

    def _sync_unroot_width(self):
        """0.65: make the 'Unroot' box exactly as wide as 'Midpoint root'.

        The two rows end at the same right edge (both finish at the form's
        field column).  Giving the Unroot button the same fixed width as the
        grid buttons therefore lines up all three right-hand boxes exactly.
        """
        ref = getattr(self, "midpoint_root_btn", None)
        unroot = getattr(self, "unroot_btn", None)
        if ref is None or unroot is None:
            return
        target = ref.width()
        if target > 0:
            unroot.setFixedWidth(target)

    # -- 2.1: slider + spin box for every numeric setting ------------------
    @staticmethod
    def _slider_factor(spin):
        """Integer ticks per display unit for a QDoubleSpinBox.

        QSlider only knows integers, so 0.01 units become 1 tick. Very wide
        ranges (root length 0..1000, scale-bar length 0..1e6) gradually give
        up decimal resolution instead of creating millions of ticks; the spin
        box on the right always keeps full precision.
        """
        decimals = spin.decimals() if isinstance(spin, QDoubleSpinBox) else 0
        factor = 10 ** min(int(decimals), 6)
        span = spin.maximum() - spin.minimum()
        while factor > 1 and span * factor > 200000:
            factor //= 10
        return factor

    def _slider_row(self, spin, width=92):
        """Slider on the left, the original numeric box on the right."""
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        slider = QSlider(Qt.Orientation.Horizontal, holder)
        factor = self._slider_factor(spin)
        slider.setRange(int(round(spin.minimum() * factor)),
                        int(round(spin.maximum() * factor)))
        step = max(1, int(round(spin.singleStep() * factor)))
        slider.setSingleStep(step)
        slider.setPageStep(max(step, step * 10))
        slider.setValue(int(round(spin.value() * factor)))
        slider.setMinimumWidth(80)
        spin.setFixedWidth(width)
        row.addWidget(slider, 1)
        row.addWidget(spin, 0)
        self._slider_pairs.append((slider, spin, factor))
        # Two-way binding. Setting the spin box still runs the ordinary
        # "valueChanged -> style changed" path, so a slider scrub redraws the
        # tree exactly like typing a number does.
        slider.valueChanged.connect(
            lambda value, s=spin, f=factor: self._slider_to_spin(value, s, f))
        spin.valueChanged.connect(
            lambda value, sl=slider, f=factor: self._spin_to_slider(value, sl, f))
        return holder

    def _slider_to_spin(self, value, spin, factor):
        if self._slider_syncing:
            return
        target = value / factor
        if abs(spin.value() - target) < 1e-9:
            return
        self._slider_syncing = True
        try:
            spin.setValue(target)
        finally:
            self._slider_syncing = False

    def _spin_to_slider(self, value, slider, factor):
        if self._slider_syncing:
            return
        target = max(slider.minimum(),
                     min(slider.maximum(), int(round(value * factor))))
        if slider.value() == target:
            return
        self._slider_syncing = True
        try:
            slider.setValue(target)
        finally:
            self._slider_syncing = False

    def _sync_all_sliders(self):
        for slider, spin, factor in self._slider_pairs:
            target = max(slider.minimum(),
                         min(slider.maximum(), int(round(spin.value() * factor))))
            slider.blockSignals(True)
            slider.setValue(target)
            slider.blockSignals(False)

    def sync_from_style(self):
        """Mirror ``self.style`` into all controls, without emitting signals.

        Used when a saved settings file is loaded (2.1). Blocking the signals
        is essential: otherwise each setValue would enqueue a stale style
        update that overwrites the settings we are restoring.
        """
        s = self.style

        def _spin(widget, value):
            widget.blockSignals(True)
            widget.setValue(value)
            widget.blockSignals(False)

        def _combo(widget, key):
            idx = widget.findData(key)
            if idx >= 0:
                widget.blockSignals(True)
                widget.setCurrentIndex(idx)
                widget.blockSignals(False)

        _combo(self.layout_combo, s.layout_mode)
        _combo(self.branch_order_combo, s.branch_order)
        _combo(self.node_shape, s.node_shape)
        for widget, value in (
            (self.h_stretch, s.horizontal_stretch),
            (self.v_stretch, s.vertical_stretch),
            (self.root_length, s.root_length),
            (self.collapse_height, s.collapse_height),
            (self.branch_width, s.branch_width),
            (self.scale_length, s.scale_bar_length),
            (self.scale_bar_line_width, s.scale_bar_line_width),
            (self.scale_bar_font_size, s.scale_bar_font_size),
            (self.bl_font_size, s.branch_length_font_size),
            (self.node_size, s.node_size),
            (self.support_decimals, s.support_decimals),
            (self.support_font_size, s.support_font_size),
            (self.label_size, s.label_font_size),
            (self.label_spacing,
             getattr(s, "label_letter_spacing", 0.0) or 0.0),
        ):
            _spin(widget, value)
        for widget, value in (
            (self.show_lengths, s.show_branch_lengths),
            (self.scale_group, s.show_scale_bar),
            (self.node_group, s.show_node_markers),
            (self.support_group, s.show_support),
            (self.support_show_names, s.support_show_names),
            (self.support_hide_check,
             getattr(s, "support_hide_below_enabled", False)),
            (self.annot_group, s.show_leaf_labels),
        ):
            widget.blockSignals(True)
            widget.setChecked(bool(value))
            widget.blockSignals(False)
        self.branch_color.blockSignals(True)
        self.branch_color.set_color(s.branch_color)
        self.branch_color.blockSignals(False)
        # 0.18: support-value colouring. The metric combo itself is repopulated
        # by set_support_fields (it needs the tree); set the other widgets.
        for widget, value in (
            (self.color_legend,
             bool(getattr(s, "support_legend_enabled", True))),
            (self.color_group, getattr(s, "support_color_enabled", False)),
        ):
            widget.blockSignals(True)
            widget.setChecked(bool(value))
            widget.blockSignals(False)
        self.legend_scale.blockSignals(True)
        self.legend_scale.setValue(float(getattr(
            s, "support_legend_scale", 1.0) or 1.0))
        self.legend_scale.blockSignals(False)
        _combo(self.color_target_combo,
               getattr(s, "support_color_target", "branch"))
        _combo(self.color_map_combo, getattr(s, "support_color_map", "viridis"))
        # 0.47: custom scheme / no-data branch colour.
        self.custom_segments.blockSignals(True)
        self.custom_segments.setValue(int(getattr(
            s, "support_color_custom_segments", 3) or 3))
        self.custom_segments.blockSignals(False)
        self._rebuild_custom_color_buttons(from_style=True)
        no_data = getattr(s, "support_color_no_data", None)
        self.no_data_custom.blockSignals(True)
        self.no_data_custom.setChecked(no_data is not None)
        self.no_data_custom.blockSignals(False)
        self.no_data_color.blockSignals(True)
        self.no_data_color.set_color(no_data or "#9B9B9B")
        self.no_data_color.blockSignals(False)
        self.no_data_color.setEnabled(no_data is not None)
        self.color_auto_range.blockSignals(True)
        self.color_auto_range.setChecked(
            getattr(s, "support_color_min", None) is None)
        self.color_auto_range.blockSignals(False)
        self._update_color_range_enabled()
        for widget, value in (
            (self.color_min,
             float(getattr(s, "support_color_min", None) or 0.0)),
            (self.color_max,
             float(getattr(s, "support_color_max", None) or 1.0)),
        ):
            widget.blockSignals(True)
            widget.setValue(value)
            widget.blockSignals(False)
        self._update_custom_controls()
        if s.support_fields is not None:
            chosen = set(s.support_fields)
            for key, cb in self.support_field_checks:
                cb.blockSignals(True)
                cb.setChecked(key in chosen)
                cb.blockSignals(False)
        # Per-metric threshold spin boxes may already exist (loaded tree); keep
        # them in step with the restored thresholds. set_support_fields rebuilds
        # them from the same source when a new tree is opened.
        restored = getattr(s, "support_hide_thresholds", None) or {}
        for key, spin in getattr(self, "support_threshold_spins", []):
            spin.blockSignals(True)
            spin.setValue(float(restored.get(key, 0.0) or 0.0))
            spin.blockSignals(False)
        self._scale_bar_offset = (float(s.scale_bar_offset_x),
                                  float(s.scale_bar_offset_y))
        # 0.52 BioGeoBEARS pies: restore controls from the style. Data-driven
        # bits (model combo, area rows) are restored by set_biogeo_data() which
        # the main window calls after loading the project's biogeo_data.
        for widget, value in (
            (self.biogeo_group, getattr(s, "biogeo_enabled", False)),
            (self.biogeo_show_percent, getattr(s, "biogeo_show_percent", True)),
            (self.biogeo_drop_root, getattr(s, "biogeo_drop_root_pie", True)),
            (self.biogeo_time_group, getattr(s, "biogeo_show_time_axis", True)),
        ):
            widget.blockSignals(True)
            widget.setChecked(bool(value))
            widget.blockSignals(False)
        for widget, value in (
            (self.biogeo_pie_size, getattr(s, "biogeo_pie_size", 16.0)),
            (self.biogeo_time_ticks, getattr(s, "biogeo_time_ticks", 5) or 5),
            (self.biogeo_legend_scale, getattr(s, "biogeo_legend_scale", 1.0)),
        ):
            _spin(widget, value)
        _combo(self.biogeo_model_combo,
               getattr(s, "biogeo_active_model", "") or None)
        # area rows: if we have no data-driven cache yet, build from style
        if not getattr(self, "_biogeo_area_names_cache", None):
            self._biogeo_area_names_cache = list(
                getattr(s, "biogeo_area_names", []) or [])
            self._biogeo_area_colors_cache = list(
                getattr(s, "biogeo_area_colors", []) or [])
            self._rebuild_biogeo_area_rows()
        self._sync_all_sliders()

    def _build(self):
        root = QVBoxLayout(self._content)
        root.setSpacing(8)
        # 0.61: no dead strip above the first group — the fold bar now sits
        # directly on top of the content (the user's blue-box screenshot).
        root.setContentsMargins(0, 0, 0, 0)

        # -- layout ---------------------------------------------------------
        # 1.3: the group is called "布局" and its first row (the layout-mode
        # combo) is labelled "样式"; the rooting buttons moved in here too, so
        # there is no separate "树操作" group any more.
        self.layout_group = self._group("Layout")
        ly = QFormLayout(self.layout_group)
        # 0.64: Style and Branch order share ONE row, side by side.  The old
        # two full-width combos made the highlighted red box much too tall.
        self.style_order_row = QWidget(self.layout_group)
        so = QHBoxLayout(self.style_order_row)
        so.setContentsMargins(0, 0, 0, 0)
        so.setSpacing(6)
        self.layout_combo = QComboBox()
        for mode in ("Rectangular", "Cladogram", "Radial"):
            self.layout_combo.addItem(self._t(mode), mode.lower())
        idx = self.layout_combo.findData(self.style.layout_mode)
        self.layout_combo.setCurrentIndex(max(idx, 0))
        self.layout_combo.currentIndexChanged.connect(self._on_layout_combo)
        so.addWidget(self._label("Style"))
        so.addWidget(self.layout_combo, 1)
        # Branch ordering: sort clades ascending / descending by clade size.
        self.branch_order_combo = QComboBox()
        for mode, key in (("Default", "default"),
                          ("Ascending", "ascending"),
                          ("Descending", "descending")):
            self.branch_order_combo.addItem(self._t(mode), key)
        self.branch_order_combo.setCurrentIndex(
            max(self.branch_order_combo.findData(self.style.branch_order), 0))
        self.branch_order_combo.currentIndexChanged.connect(self._on_branch_order)
        so.addWidget(self._label("Branch order"))
        so.addWidget(self.branch_order_combo, 1)
        ly.addRow(self.style_order_row)

        # horizontal / vertical stretch of the whole tree
        self.h_stretch = QDoubleSpinBox()
        self.h_stretch.setRange(0.2, 50.0)
        self.h_stretch.setSingleStep(0.1)
        self.h_stretch.setValue(self.style.horizontal_stretch)
        ly.addRow(self._label("Horizontal stretch"),
                  self._slider_row(self.h_stretch))
        self.v_stretch = QDoubleSpinBox()
        self.v_stretch.setRange(0.2, 50.0)
        self.v_stretch.setSingleStep(0.1)
        self.v_stretch.setValue(self.style.vertical_stretch)
        ly.addRow(self._label("Vertical stretch"),
                  self._slider_row(self.v_stretch))

        # Root length: length of the stem drawn to the left of the root, in
        # the same units as the branch lengths.  0.64: "Unroot" lives to its
        # right so the whole rooting workflow is on one line.
        # 0.65: match the tree-operations grid exactly — the "Root length"
        # label + spin span columns 0-1 and "Unroot" occupies column 2, so
        # its box has the same width and left edge as "Midpoint root" and
        # "Expand all" in the grid below.  Previously this row used a plain
        # QHBoxLayout in the form's field column, which made "Unroot" size to
        # its short label (80px) while the grid buttons were 134px wide.
        # 0.65: keep the field row layout, but pin the Unroot box to the same
        # width as Midpoint root / Expand all so the three right-hand boxes
        # line up.  _sync_unroot_width() applies the fixed width after layout.
        self.root_row = QWidget(self.layout_group)
        rr = QHBoxLayout(self.root_row)
        rr.setContentsMargins(0, 0, 0, 0)
        rr.setSpacing(6)
        self.root_length = QDoubleSpinBox()
        self.root_length.setRange(0.0, 1000.0)
        self.root_length.setDecimals(4)
        self.root_length.setSingleStep(0.01)
        self.root_length.setValue(self.style.root_length)
        rr.addWidget(self.root_length, 1)
        self.unroot_btn = self._btn("Unroot")
        self.unroot_btn.clicked.connect(self._on_unroot)
        rr.addWidget(self.unroot_btn)
        ly.addRow(self._label("Root length"), self.root_row)

        # -- tree operations (0.01) -----------------------------------------
        # Two aligned rows in ONE grid: 翻转 / 置根 / 中点置根 on top, and
        # 折叠 / 展开 / 全部展开 directly below. Sharing a QGridLayout (with
        # equal column stretches) makes the three columns line up exactly.
        self.tree_ops = QWidget(self.layout_group)
        ops_grid = QGridLayout(self.tree_ops)
        ops_grid.setContentsMargins(0, 0, 0, 0)
        ops_grid.setHorizontalSpacing(4)
        ops_grid.setVerticalSpacing(4)
        for col in range(3):
            ops_grid.setColumnStretch(col, 1)

        # "Flip" (formerly "Rotate"): swap the vertical order of a node's
        # child subtrees. The internal callback name stays `on_rotate`.
        self.rotate_btn = self._btn("Flip")
        self.rotate_btn.setEnabled(False)
        self.rotate_btn.clicked.connect(self._on_rotate)
        ops_grid.addWidget(self.rotate_btn, 0, 0)

        # English wording is plain "Root", per the user's request (0.01).
        self.root_branch_btn = self._btn("Root")
        self.root_branch_btn.setEnabled(False)
        self.root_branch_btn.clicked.connect(self._on_root_branch)
        ops_grid.addWidget(self.root_branch_btn, 0, 1)

        self.midpoint_root_btn = self._btn("Midpoint root")
        self.midpoint_root_btn.clicked.connect(self._on_midpoint_root)
        ops_grid.addWidget(self.midpoint_root_btn, 0, 2)

        self.collapse_btn = self._btn("Collapse")
        self.collapse_btn.setEnabled(False)
        self.collapse_btn.clicked.connect(self._on_collapse)
        ops_grid.addWidget(self.collapse_btn, 1, 0)

        self.expand_btn = self._btn("Expand")
        self.expand_btn.setEnabled(False)
        self.expand_btn.clicked.connect(self._on_expand)
        ops_grid.addWidget(self.expand_btn, 1, 1)

        self.expand_all_btn = self._btn("Expand all")
        self.expand_all_btn.clicked.connect(self._on_expand_all)
        ops_grid.addWidget(self.expand_all_btn, 1, 2)

        ly.addRow(self.tree_ops)

        self.collapse_height = QDoubleSpinBox()
        self.collapse_height.setRange(0.0, 500.0)
        self.collapse_height.setDecimals(2)
        self.collapse_height.setSingleStep(0.5)
        self.collapse_height.setValue(self.style.collapse_height)
        ly.addRow(self._label("Collapse height"), self.collapse_height)

        self.collapse_label_edit = QLineEdit()
        self.collapse_label_edit.setEnabled(False)
        self.collapse_label_edit.setPlaceholderText(
            self._t("Label drawn next to a collapsed clade's triangle")
        )
        self.collapse_label_edit.textEdited.connect(self._on_collapse_label)
        ly.addRow(self._label("Collapse label"), self.collapse_label_edit)
        root.addWidget(self.layout_group)

        # -- branch ---------------------------------------------------------
        self.branch_group = self._group("Branch")
        bf = QFormLayout(self.branch_group)
        self.branch_color = ColorButton(self.style.branch_color, self.translator)
        bf.addRow(self._label("Color"), self.branch_color)
        self.branch_width = QDoubleSpinBox()
        self.branch_width.setRange(0.5, 20.0)
        self.branch_width.setSingleStep(0.5)
        self.branch_width.setValue(self.style.branch_width)
        bf.addRow(self._label("Line Width"), self.branch_width)
        self.show_lengths = self._check("Show branch lengths")
        self.show_lengths.setChecked(self.style.show_branch_lengths)
        bf.addRow("", self.show_lengths)
        # 0.08: the branch-length label font stays with the branches (it labels
        # the individual branch-length numbers), distinct from the scale bar's
        # own font in the new "Scale bar" group below.
        self.bl_font_size = QDoubleSpinBox()
        self.bl_font_size.setRange(6.0, 48.0)
        self.bl_font_size.setValue(self.style.branch_length_font_size)
        bf.addRow(self._label("Font Size"), self.bl_font_size)
        root.addWidget(self.branch_group)

        # -- scale bar (0.08) ----------------------------------------------
        # Pulled out of the "Branch" group so the scale bar can be styled on
        # its own: its line width and label font size are now independent of the
        # branch lines. The bar is still positioned by dragging it on the canvas.
        self.scale_group = self._check_group("Scale bar", self.style.show_scale_bar)
        sf = QFormLayout(self.scale_group)
        # Exact length (0 = automatic). 2.1 dropped the numeric horizontal /
        # vertical offsets and the reset button: position is changed only by
        # dragging the bar on the canvas. The offsets still live in TreeStyle
        # so a drag survives rebuilds, exports and saved settings.
        self.scale_length = QDoubleSpinBox()
        self.scale_length.setRange(0.0, 1000000.0)
        self.scale_length.setDecimals(6)
        self.scale_length.setSingleStep(0.01)
        self.scale_length.setValue(self.style.scale_bar_length)
        self.scale_length.setSpecialValueText(self._t("Auto"))
        self.scale_length.setMaximumWidth(150)
        sf.addRow(self._label("Scale bar length"), self.scale_length)
        # 0.08: independent line width for the scale bar (was hardcoded 1.2).
        self.scale_bar_line_width = QDoubleSpinBox()
        self.scale_bar_line_width.setRange(0.2, 10.0)
        self.scale_bar_line_width.setDecimals(1)
        self.scale_bar_line_width.setSingleStep(0.1)
        self.scale_bar_line_width.setValue(self.style.scale_bar_line_width)
        sf.addRow(self._label("Scale bar line width"), self.scale_bar_line_width)
        # 0.08: independent font size for the scale bar label (was tied to the
        # branch-length label font).
        self.scale_bar_font_size = QDoubleSpinBox()
        self.scale_bar_font_size.setRange(6.0, 48.0)
        self.scale_bar_font_size.setValue(self.style.scale_bar_font_size)
        sf.addRow(self._label("Scale bar font size"), self.scale_bar_font_size)

        self.scale_hint = QLabel()
        self.scale_hint.setWordWrap(True)
        self.scale_hint.setStyleSheet("color: #708293;")
        self._reg(self.scale_hint.setText,
                  "Drag the scale bar on the canvas to position it")
        self.scale_hint.setText(self._t(
            "Drag the scale bar on the canvas to position it"))
        sf.addRow(self.scale_hint)
        root.addWidget(self.scale_group)

        # -- nodes ----------------------------------------------------------
        # "Show markers" is now the group box's own checkbox (drawn on the
        # frame line next to the title) — no separate checkbox row.
        self.node_group = self._check_group("Node markers",
                                            self.style.show_node_markers)
        nf = QFormLayout(self.node_group)
        self.node_shape = QComboBox()
        for shape in ("circle", "square", "triangle"):
            self.node_shape.addItem(self._t(shape), shape)
        self.node_shape.setCurrentIndex(self.node_shape.findData(self.style.node_shape))
        nf.addRow(self._label("Shape"), self.node_shape)
        self.node_size = QDoubleSpinBox()
        self.node_size.setRange(2.0, 20.0)
        self.node_size.setValue(self.style.node_size)
        nf.addRow(self._label("Size"), self.node_size)
        root.addWidget(self.node_group)

        # -- support values -------------------------------------------------
        self.support_group = self._check_group("Support Values",
                                               self.style.show_support)
        sf = QFormLayout(self.support_group)
        # 1.8: one checkbox per support metric found in the current tree.
        # Plain trees expose only the original support value, so the whole
        # block stays hidden until there is actually something to choose.
        self.support_fields_label = self._label("Values to display")
        self.support_fields_box = QWidget(self.support_group)
        self.support_fields_layout = QVBoxLayout(self.support_fields_box)
        self.support_fields_layout.setContentsMargins(0, 0, 0, 0)
        self.support_fields_layout.setSpacing(2)
        sf.addRow(self.support_fields_label, self.support_fields_box)
        # 0.61: panel-level import entry + explicit imported-metric badge.
        # The file menu still works; these controls live next to the support
        # values they affect so users do not have to hunt for the menu item.
        support_io = QWidget(self.support_group)
        sio = QHBoxLayout(support_io)
        sio.setContentsMargins(0, 0, 0, 0)
        sio.setSpacing(4)
        self.support_import_btn = self._btn("Import support")
        self.support_delete_imported_btn = self._btn("Delete imported support")
        self.support_delete_imported_btn.setEnabled(False)
        self.support_import_badge = QLabel("")
        self.support_import_badge.setStyleSheet("color: #708293;")
        sio.addWidget(self.support_import_btn)
        sio.addWidget(self.support_delete_imported_btn)
        sio.addWidget(self.support_import_badge, 1)
        sf.addRow(support_io)
        self.support_show_names = self._check("Show metric names")
        sf.addRow(self.support_show_names)
        # 0.01: hide support values that fall below a per-metric threshold.
        # A master checkbox turns the feature on/off; the per-metric thresholds
        # themselves are built dynamically in set_support_fields (one row per
        # metric found in the current tree).
        self.support_hide_check = self._check("Hide values below threshold")
        self.support_hide_check.toggled.connect(self._on_hide_toggled)
        sf.addRow(self.support_hide_check)
        self.support_thresholds_label = self._label("Per-metric threshold")
        self.support_thresholds_box = QWidget(self.support_group)
        self.support_thresholds_layout = QVBoxLayout(self.support_thresholds_box)
        self.support_thresholds_layout.setContentsMargins(0, 0, 0, 0)
        self.support_thresholds_layout.setSpacing(2)
        sf.addRow(self.support_thresholds_label, self.support_thresholds_box)
        self.support_threshold_spins = []
        self.support_thresholds_label.setVisible(False)
        self.support_thresholds_box.setVisible(False)
        self.support_fields_label.setVisible(False)
        self.support_fields_box.setVisible(False)
        self.support_show_names.setVisible(False)
        self.support_decimals = QSpinBox()
        self.support_decimals.setRange(0, 8)
        self.support_decimals.setValue(self.style.support_decimals)
        sf.addRow(self._label("Decimals"), self.support_decimals)
        self.support_font_size = QDoubleSpinBox()
        self.support_font_size.setRange(6.0, 48.0)
        self.support_font_size.setValue(self.style.support_font_size)
        sf.addRow(self._label("Font Size"), self.support_font_size)
        root.addWidget(self.support_group)

        # -- support-value colouring (0.18) ----------------------------------
        # Paint branches / node markers by the numeric value of one of the
        # tree's support metrics so high / low values are visible at a glance.
        self.color_group = self._check_group(
            "Support color", self.style.support_color_enabled)
        # 0.20: toggling the "着色" group's enable box must enable / disable
        # colouring on its own.  Without this wiring, ticking "着色" did nothing
        # until a *different* control (e.g. the "支持率" box or the metric
        # dropdown) happened to re-read the group's checked state — which is why
        # colouring appeared to require "支持率" to be ticked first.
        self.color_group.toggled.connect(self._emit_style_change)
        cf = QFormLayout(self.color_group)
        # Which metric's numeric value drives the colour (EQP-IC, LQ-IC, ...).
        self.color_metric_combo = QComboBox()
        self.color_metric_combo.currentIndexChanged.connect(
            self._emit_style_change)
        cf.addRow(self._label("Metric"), self.color_metric_combo)
        # Branches, node markers, or both.
        self.color_target_combo = QComboBox()
        for mode, key in (("Branch", "branch"),
                          ("Node markers", "node"),
                          ("Both", "both")):
            self.color_target_combo.addItem(self._t(mode), key)
        self.color_target_combo.setCurrentIndex(
            max(self.color_target_combo.findData(
                self.style.support_color_target), 0))
        self.color_target_combo.currentIndexChanged.connect(
            self._emit_style_change)
        cf.addRow(self._label("Color target"), self.color_target_combo)
        # Colour scheme (colormap) for the gradient.
        self.color_map_combo = QComboBox()
        for m in COLORBAR_COLORMAPS:
            self.color_map_combo.addItem(self._t(m), m)
        self.color_map_combo.setCurrentIndex(
            max(self.color_map_combo.findData(self.style.support_color_map), 0))
        self.color_map_combo.currentIndexChanged.connect(
            self._emit_style_change)
        self.color_map_combo.currentIndexChanged.connect(
            self._update_custom_controls)
        cf.addRow(self._label("Color scheme"), self.color_map_combo)
        # 0.48: custom gradient scheme.  The domain is still the Range
        # min/max below; it is cut into N equal bins, so there are N+1
        # boundary nodes.  Each button sets ONE boundary node's colour and the
        # colour inside each bin ramps between its two nodes.  Unset nodes are
        # skipped (the ramp spans directly between the nearest set nodes).
        # Buttons are rebuilt whenever N changes.
        self.custom_segments = QSpinBox()
        self.custom_segments.setRange(2, 10)
        self.custom_segments.setValue(int(getattr(
            self.style, "support_color_custom_segments", 3) or 3))
        self.custom_segments.valueChanged.connect(
            self._on_custom_segments_changed)
        self.custom_segments_label = self._label("Segments")
        cf.addRow(self.custom_segments_label, self.custom_segments)
        self.custom_colors_holder = QWidget(self.color_group)
        self.custom_colors_layout = QHBoxLayout(self.custom_colors_holder)
        self.custom_colors_layout.setContentsMargins(0, 0, 0, 0)
        self.custom_colors_layout.setSpacing(4)
        self.custom_colors_label = self._label("Node colors")
        self.custom_colors_label.setToolTip(self._t(
            "Left-click a node to set its color; right-click to clear it. "
            "Cleared nodes are skipped and the gradient runs between the "
            "nearest colored nodes."))
        cf.addRow(self.custom_colors_label, self.custom_colors_holder)
        self.custom_color_buttons = []
        self._rebuild_custom_color_buttons(from_style=True)
        # 0.47: "no data" branches are simply painted in a user-chosen branch
        # colour.  The checkbox keeps each scheme's historic default until the
        # user opts in; the colour button is the actual setting.
        self.no_data_custom = self._check("Custom branch color")
        self.no_data_custom.setChecked(
            getattr(self.style, "support_color_no_data", None) is not None)
        self.no_data_custom.toggled.connect(self._on_no_data_toggled)
        self.no_data_color = ColorButton(
            getattr(self.style, "support_color_no_data", None) or "#9B9B9B",
            self.translator)
        self.no_data_color.setEnabled(self.no_data_custom.isChecked())
        self.no_data_color.setToolTip(self._t(
            "Color for branches with no value (the legend's 'No data')"))
        self.no_data_color.colorChanged.connect(self._emit_style_change)
        cf.addRow(self.no_data_custom, self.no_data_color)
        # Value range: automatic (from the data) or a manual min / max.
        self.color_auto_range = self._check("Auto range")
        self.color_auto_range.setChecked(
            getattr(self.style, "support_color_min", None) is None)
        self.color_auto_range.toggled.connect(self._on_color_auto_toggled)
        cf.addRow(self.color_auto_range)
        self.color_min = QDoubleSpinBox()
        self.color_min.setRange(-1e9, 1e9)
        self.color_min.setDecimals(3)
        self.color_min.setValue(float(
            getattr(self.style, "support_color_min", None) or 0.0))
        self.color_min.valueChanged.connect(self._emit_style_change)
        cf.addRow(self._label("Range min"), self.color_min)
        self.color_max = QDoubleSpinBox()
        self.color_max.setRange(-1e9, 1e9)
        self.color_max.setDecimals(3)
        self.color_max.setValue(float(
            getattr(self.style, "support_color_max", None) or 1.0))
        self.color_max.valueChanged.connect(self._emit_style_change)
        cf.addRow(self._label("Range max"), self.color_max)
        self._update_color_range_enabled()
        self._update_custom_controls()
        # Draggable colour legend (colorbar) shown on the canvas.
        self.color_legend = self._check("Show legend")
        self.color_legend.setChecked(
            bool(getattr(self.style, "support_legend_enabled", True)))
        self.color_legend.toggled.connect(self._emit_style_change)
        cf.addRow(self.color_legend)
        # 0.51: independent legend zoom is configured here in the side panel.
        # Canvas wheel events always scroll/zoom the whole tree.
        self.legend_scale = QDoubleSpinBox()
        self.legend_scale.setRange(0.3, 4.0)
        self.legend_scale.setDecimals(2)
        self.legend_scale.setSingleStep(0.1)
        self.legend_scale.setValue(float(getattr(
            self.style, "support_legend_scale", 1.0) or 1.0))
        self.legend_scale.setToolTip(self._t(
            "Zoom the colour legend only (from the side panel)"))
        self.legend_scale.valueChanged.connect(self._emit_style_change)
        cf.addRow(self._label("Legend scale"), self.legend_scale)
        root.addWidget(self.color_group)

        # -- label annotations (1.5; merged with "Labels" in 2.1) ----------
        # The standalone "Labels" group is gone: its show switch (this group's
        # own title-line checkbox) and its Font Size control now sit at the
        # top of "Label annotations", so every label setting is in one place.
        # Replace the tip labels with rows from a spreadsheet: column A holds
        # the labels as they appear in the tree file (the key), every other
        # column is a candidate label the user can display.
        self.annot_group = self._check_group("Label annotations",
                                             self.style.show_leaf_labels)
        # Compatibility alias: older code and tests refer to the label group
        # by this name; it is the very same widget now.
        self.label_group = self.annot_group
        af = QFormLayout(self.annot_group)
        self.label_size = QDoubleSpinBox()
        self.label_size.setRange(6.0, 48.0)
        self.label_size.setValue(self.style.label_font_size)
        af.addRow(self._label("Font Size"), self.label_size)
        # 0.11: extra pixels between glyphs of the tip labels (0 = normal).
        self.label_spacing = QDoubleSpinBox()
        self.label_spacing.setRange(-2.0, 20.0)
        self.label_spacing.setDecimals(1)
        self.label_spacing.setSingleStep(0.5)
        self.label_spacing.setValue(
            float(getattr(self.style, "label_letter_spacing", 0.0) or 0.0))
        af.addRow(self._label("Character Spacing"), self.label_spacing)

        self.annot_file = QLabel(self._t("No table loaded"))
        self.annot_file.setWordWrap(True)
        self.annot_file.setStyleSheet("color: #708293;")
        af.addRow(self.annot_file)

        btns = QWidget(self.annot_group)
        btns_l = QHBoxLayout(btns)
        btns_l.setContentsMargins(0, 0, 0, 0)
        btns_l.setSpacing(4)
        self.annot_import_btn = self._btn("Import table")
        self.annot_import_btn.clicked.connect(self._on_import_table)
        btns_l.addWidget(self.annot_import_btn)
        self.annot_reload_btn = self._btn("Reload table")
        self.annot_reload_btn.setEnabled(False)
        self.annot_reload_btn.clicked.connect(self._on_reload_table)
        btns_l.addWidget(self.annot_reload_btn)
        self.annot_clear_btn = self._btn("Clear table")
        self.annot_clear_btn.setEnabled(False)
        self.annot_clear_btn.clicked.connect(self._on_clear_table)
        btns_l.addWidget(self.annot_clear_btn)
        af.addRow(btns)

        self.annot_sync = self._check("Auto sync")
        self.annot_sync.setChecked(True)
        self.annot_sync.toggled.connect(self._on_auto_sync)
        af.addRow("", self.annot_sync)

        self.annot_header = self._check("First row is header")
        self.annot_header.setChecked(True)
        self.annot_header.toggled.connect(self._on_header_toggled)
        af.addRow("", self.annot_header)

        # 1.6: the sheet's own bold / italic / colour travels to the tips.
        # Size always stays with PhyloClear's "Font Size" control.
        self.annot_style = self._check("Sync table format")
        self.annot_style.setChecked(True)
        self.annot_style.setEnabled(False)
        self.annot_style.toggled.connect(self._on_sync_format_toggled)
        af.addRow("", self.annot_style)

        self.annot_sheet_combo = QComboBox()
        self.annot_sheet_combo.currentIndexChanged.connect(self._on_sheet_changed)
        self.annot_sheet_label = self._label("Sheet")
        af.addRow(self.annot_sheet_label, self.annot_sheet_combo)
        self.annot_sheet_label.setVisible(False)
        self.annot_sheet_combo.setVisible(False)

        self.annot_columns = QListWidget(self.annot_group)
        self.annot_columns.setMaximumHeight(140)
        # 0.61: a long sheet name must not create a horizontal scrollbar —
        # when the group is collapsed to 28px that bar leaked out from under
        # the title strip (the user's folded-group screenshot).  Names are
        # short; disabling the bar keeps every folded header identical.
        self.annot_columns.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.annot_columns.itemChanged.connect(self._on_column_item_changed)
        af.addRow(self.annot_columns)

        self.annot_separator = QLineEdit(" ")
        self.annot_separator.textEdited.connect(self._on_separator_edited)
        af.addRow(self._label("Separator"), self.annot_separator)
        # 0.61: the repr hint under the separator field is deliberately not
        # displayed any more (user request).  Keep the widget alive and its
        # text up to date for older tests / callers, but never add it to the
        # form layout, so it consumes no space and is never painted.
        self.annot_separator_hint = QLabel("")
        self.annot_separator_hint.setVisible(False)
        # 0.14: 去掉"当前分隔符："前缀，直接显示分隔符的 repr。
        self.annot_separator_hint.setText(
            repr(self.annot_separator.text()))

        self.annot_status = QLabel("")
        self.annot_status.setWordWrap(True)
        self.annot_status.setStyleSheet("color: #708293;")
        af.addRow(self.annot_status)
        root.addWidget(self.annot_group)

        # -- 0.52 BioGeoBEARS ancestral-area pies -------------------------
        self.biogeo_group = self._check_group(
            "BioGeoBEARS pies", getattr(self.style, "biogeo_enabled", False))
        bg = QFormLayout(self.biogeo_group)

        self.biogeo_model_combo = QComboBox()
        self.biogeo_model_combo.currentIndexChanged.connect(
            self._on_biogeo_model_changed)
        bg.addRow(self._label("Model"), self.biogeo_model_combo)

        self.biogeo_pie_size = QDoubleSpinBox()
        self.biogeo_pie_size.setRange(4.0, 60.0)
        self.biogeo_pie_size.setDecimals(1)
        self.biogeo_pie_size.setSingleStep(1.0)
        self.biogeo_pie_size.setValue(
            float(getattr(self.style, "biogeo_pie_size", 16.0)))
        bg.addRow(self._label("Pie size"), self.biogeo_pie_size)

        # area name + colour rows (built dynamically when data is loaded)
        self.biogeo_area_holder = QWidget()
        self.biogeo_area_layout = QVBoxLayout(self.biogeo_area_holder)
        self.biogeo_area_layout.setContentsMargins(0, 0, 0, 0)
        self.biogeo_area_rows = []   # list of (QLineEdit, ColorButton)
        bg.addRow(self._label("Areas"), self.biogeo_area_holder)
        self._rebuild_biogeo_area_rows()

        self.biogeo_show_percent = QCheckBox()
        self.biogeo_show_percent.setChecked(bool(getattr(
            self.style, "biogeo_show_percent", True)))
        bg.addRow(self._label("Show percentage"), self.biogeo_show_percent)

        self.biogeo_drop_root = QCheckBox()
        self.biogeo_drop_root.setChecked(bool(getattr(
            self.style, "biogeo_drop_root_pie", True)))
        bg.addRow(self._label("Hide root-side pie"), self.biogeo_drop_root)

        self.biogeo_time_group = QCheckBox()
        self.biogeo_time_group.setChecked(bool(getattr(
            self.style, "biogeo_show_time_axis", True)))
        bg.addRow(self._label("Time scale (Ma)"), self.biogeo_time_group)

        self.biogeo_time_ticks = QSpinBox()
        self.biogeo_time_ticks.setRange(2, 12)
        self.biogeo_time_ticks.setValue(int(getattr(
            self.style, "biogeo_time_ticks", 5) or 5))
        bg.addRow(self._label("Time ticks"), self.biogeo_time_ticks)

        self.biogeo_legend_scale = QDoubleSpinBox()
        self.biogeo_legend_scale.setRange(0.3, 4.0)
        self.biogeo_legend_scale.setDecimals(2)
        self.biogeo_legend_scale.setSingleStep(0.1)
        self.biogeo_legend_scale.setValue(float(getattr(
            self.style, "biogeo_legend_scale", 1.0) or 1.0))
        bg.addRow(self._label("Legend scale"), self.biogeo_legend_scale)

        bg.addRow(self._label("Import..."), self._biogeo_import_button())
        root.addWidget(self.biogeo_group)

        # (The "Tree Operations" group was merged into "布局" in 1.3, and the
        # "Selected Node" group was removed in 1.2.)

        root.addStretch(1)

    def _biogeo_import_button(self):
        from PySide6.QtWidgets import QPushButton
        b = QPushButton(self._t("Import BioGeoBEARS results..."))
        b.setObjectName("biogeoImportBtn")
        if self.on_biogeo_import:
            b.clicked.connect(self.on_biogeo_import)
        return b

    def _connect_live(self):
        # 0.61: support import / delete are dispatched to the main window.
        self.support_import_btn.clicked.connect(self._on_import_support_clicked)
        self.support_delete_imported_btn.clicked.connect(
            self._on_delete_imported_clicked)
        # Style controls: any change refreshes the tree immediately.
        self.branch_color.colorChanged.connect(self._emit_style_change)
        self.branch_width.valueChanged.connect(self._emit_style_change)
        self.show_lengths.toggled.connect(self._emit_style_change)
        # 0.08: the "show scale bar" switch is now the group box's own title
        # checkbox, so toggling the group drives the style change.
        self.scale_group.toggled.connect(self._emit_style_change)
        self.scale_length.valueChanged.connect(self._emit_style_change)
        self.scale_bar_line_width.valueChanged.connect(self._emit_style_change)
        self.scale_bar_font_size.valueChanged.connect(self._emit_style_change)
        # The three "show" switches are the group boxes themselves.
        self.node_group.toggled.connect(self._emit_style_change)
        self.node_shape.currentIndexChanged.connect(self._emit_style_change)
        self.node_size.valueChanged.connect(self._emit_style_change)
        self.support_group.toggled.connect(self._emit_style_change)
        self.support_show_names.toggled.connect(self._emit_style_change)
        self.support_decimals.valueChanged.connect(self._emit_style_change)
        self.support_font_size.valueChanged.connect(self._emit_style_change)
        self.bl_font_size.valueChanged.connect(self._emit_style_change)
        self.annot_group.toggled.connect(self._emit_style_change)
        self.label_size.valueChanged.connect(self._emit_style_change)
        self.label_spacing.valueChanged.connect(self._emit_style_change)
        self.root_length.valueChanged.connect(self._emit_style_change)
        self.collapse_height.valueChanged.connect(self._emit_style_change)
        # Stretch sliders drive their own rebuild (which re-fits the view).
        self.h_stretch.valueChanged.connect(self._on_stretch_changed)
        self.v_stretch.valueChanged.connect(self._on_stretch_changed)
        # 0.52 BioGeoBEARS pies
        self.biogeo_group.toggled.connect(self._emit_style_change)
        self.biogeo_pie_size.valueChanged.connect(self._emit_style_change)
        self.biogeo_show_percent.toggled.connect(self._emit_style_change)
        self.biogeo_drop_root.toggled.connect(self._emit_style_change)
        self.biogeo_time_group.toggled.connect(self._emit_style_change)
        self.biogeo_time_ticks.valueChanged.connect(self._emit_style_change)
        self.biogeo_legend_scale.valueChanged.connect(self._emit_style_change)

    # -- handlers ----------------------------------------------------------
    def _on_layout_combo(self):
        mode = self.layout_combo.currentData()
        if self.on_layout_change:
            self.on_layout_change(mode)

    def _on_stretch_changed(self, *_):
        self.style.horizontal_stretch = self.h_stretch.value()
        self.style.vertical_stretch = self.v_stretch.value()
        if self.on_stretch:
            self.on_stretch()

    def _on_branch_order(self):
        mode = self.branch_order_combo.currentData()
        if self.on_branch_order:
            self.on_branch_order(mode)

    def _on_root_branch(self):
        if self.selected_node and self.on_root_branch:
            self.on_root_branch(self.selected_node)

    def _on_unroot(self):
        """0.64: dedicated 'Unroot' button — no node selection required."""
        if self.on_unroot:
            self.on_unroot()

    def _on_midpoint_root(self):
        if self.on_midpoint_root:
            self.on_midpoint_root()

    def _on_rotate(self):
        if self.selected_node and self.on_rotate:
            self.on_rotate(self.selected_node)

    def _on_collapse(self):
        if self.selected_node and self.on_collapse:
            self.on_collapse(self.selected_node)

    def _on_expand(self):
        if self.selected_node and self.on_expand:
            self.on_expand(self.selected_node)

    def _on_expand_all(self):
        if self.on_expand_all:
            self.on_expand_all()

    def _on_collapse_label(self, text):
        if self.selected_node and self.on_collapse_label:
            self.on_collapse_label(self.selected_node, text)

    # -- label annotations (1.5) -------------------------------------------
    def _on_import_table(self):
        if self.on_import_table:
            self.on_import_table()

    def _on_reload_table(self):
        if self.on_reload_table:
            self.on_reload_table()

    def _on_clear_table(self):
        if self.on_clear_table:
            self.on_clear_table()

    def _on_auto_sync(self, checked):
        if self.on_auto_sync:
            self.on_auto_sync(bool(checked))

    def _on_header_toggled(self, checked):
        if self._populating or not self.on_has_header:
            return
        self.on_has_header(bool(checked))

    def _on_sync_format_toggled(self, checked):
        if self._populating or not self.on_sync_format:
            return
        self.on_sync_format(bool(checked))

    def _on_sheet_changed(self, *_):
        if self._populating or not self.on_sheet:
            return
        name = self.annot_sheet_combo.currentData()
        if name:
            self.on_sheet(name)

    def _on_column_item_changed(self, _item=None):
        if self._populating or not self.on_columns:
            return
        indices = []
        for i in range(self.annot_columns.count()):
            item = self.annot_columns.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                indices.append(int(item.data(Qt.ItemDataRole.UserRole)))
        self.on_columns(indices)

    def _on_separator_edited(self, text):
        if self._populating or not self.on_separator:
            return
        self.on_separator(text)

    def _emit_style_change(self, *_):
        if self.on_style_change:
            self.on_style_change(self._collect_style())

    def _collect_style(self):
        return {
            "branch_color": self.branch_color.color(),
            "branch_width": self.branch_width.value(),
            "show_branch_lengths": self.show_lengths.isChecked(),
            "show_scale_bar": self.scale_group.isChecked(),
            "scale_bar_length": self.scale_length.value(),
            "scale_bar_line_width": self.scale_bar_line_width.value(),
            "scale_bar_font_size": self.scale_bar_font_size.value(),
            # 2.1: no numeric offset controls — read back what a canvas drag
            # wrote into the style, otherwise every later style edit would
            # silently reset the dragged position to zero.
            "scale_bar_offset_x": float(
                getattr(self.style, "scale_bar_offset_x", 0.0) or 0.0),
            "scale_bar_offset_y": float(
                getattr(self.style, "scale_bar_offset_y", 0.0) or 0.0),
            # 0.18: support colouring + draggable colorbar legend.
            "support_color_enabled": self.color_group.isChecked(),
            "support_color_metric": self.color_metric_combo.currentData(),
            "support_color_target": self.color_target_combo.currentData(),
            "support_color_map": self.color_map_combo.currentData(),
            # 0.47: custom segmented scheme + user-picked no-data colour.
            "support_color_custom_segments": self.custom_segments.value(),
            "support_color_custom_colors": [
                button.color() for button in self.custom_color_buttons],
            "support_color_no_data": (self.no_data_color.color()
                                      if self.no_data_custom.isChecked()
                                      else None),
            "support_color_min": (None if self.color_auto_range.isChecked()
                                  else self.color_min.value()),
            "support_color_max": (None if self.color_auto_range.isChecked()
                                  else self.color_max.value()),
            "support_legend_enabled": bool(
                getattr(self.style, "support_legend_enabled", True)),
            "support_legend_offset_x": float(
                getattr(self.style, "support_legend_offset_x", 0.0) or 0.0),
            "support_legend_offset_y": float(
                getattr(self.style, "support_legend_offset_y", 0.0) or 0.0),
            "support_legend_scale": float(self.legend_scale.value()),
            "show_node_markers": self.node_group.isChecked(),
            "node_shape": self.node_shape.currentData(),
            "node_size": self.node_size.value(),
            "show_support": self.support_group.isChecked(),
            "support_fields": [key for key, cb in self.support_field_checks
                               if cb.isChecked()],
            "support_show_names": self.support_show_names.isChecked(),
            "support_hide_below_enabled": self.support_hide_check.isChecked(),
            "support_hide_thresholds": {
                key: spin.value() for key, spin in self.support_threshold_spins
            },
            "support_decimals": self.support_decimals.value(),
            "support_font_size": self.support_font_size.value(),
            "branch_length_font_size": self.bl_font_size.value(),
            "show_leaf_labels": self.annot_group.isChecked(),
            "label_font_size": self.label_size.value(),
            "label_letter_spacing": self.label_spacing.value(),
            "root_length": self.root_length.value(),
            "collapse_height": self.collapse_height.value(),
            # 0.52 BioGeoBEARS pies
            "biogeo_enabled": self.biogeo_group.isChecked(),
            "biogeo_active_model": self.biogeo_model_combo.currentData() or "",
            "biogeo_pie_size": self.biogeo_pie_size.value(),
            "biogeo_show_percent": self.biogeo_show_percent.isChecked(),
            "biogeo_drop_root_pie": self.biogeo_drop_root.isChecked(),
            "biogeo_show_time_axis": self.biogeo_time_group.isChecked(),
            "biogeo_time_ticks": self.biogeo_time_ticks.value(),
            "biogeo_legend_scale": self.biogeo_legend_scale.value(),
            "biogeo_area_names": [
                edit.text() for edit, _btn in self.biogeo_area_rows],
            "biogeo_area_colors": [
                btn.color() for _edit, btn in self.biogeo_area_rows],
        }

    # -- 0.52 BioGeoBEARS -------------------------------------------------
    def set_biogeo_data(self, result):
        """Populate model combo + area name/colour rows from a BiogeoResult.

        ``result`` may be a :class:`~phyloview.biogeo.BiogeoResult` or None
        (clears the controls).  Signals are blocked while filling so restoring
        a saved project never triggers a rebuild.
        """
        names = []
        colors = []
        models = []
        active = ""
        if result is not None:
            models = result.model_names()
            active = getattr(result, "active_model", "") or (models[0] if models else "")
            names = list(getattr(result, "area_names", []) or [])
            colors = list(getattr(result, "area_colors", []) or [])
        self.biogeo_model_combo.blockSignals(True)
        self.biogeo_model_combo.clear()
        for m in models:
            self.biogeo_model_combo.addItem(m, m)
        idx = self.biogeo_model_combo.findData(active)
        if idx >= 0:
            self.biogeo_model_combo.setCurrentIndex(idx)
        self.biogeo_model_combo.blockSignals(False)
        self._biogeo_area_names_cache = list(names)
        self._biogeo_area_colors_cache = list(colors)
        self._rebuild_biogeo_area_rows()

    def _rebuild_biogeo_area_rows(self):
        """(Re)build one [name edit | colour button] row per area."""
        layout = getattr(self, "biogeo_area_layout", None)
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self.biogeo_area_rows = []
        names = getattr(self, "_biogeo_area_names_cache", None) or \
            list(getattr(self.style, "biogeo_area_names", []) or [])
        colors = getattr(self, "_biogeo_area_colors_cache", None) or \
            list(getattr(self.style, "biogeo_area_colors", []) or [])
        n = max(len(names), len(colors))
        for i in range(n):
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            edit = QLineEdit(str(names[i]) if i < len(names)
                             else "区域 %d" % i)
            edit.setPlaceholderText(self._t("Area name"))
            # textChanged fires for both typing and programmatic edits, so a
            # scripted rename is captured too (textEdited only fires on keys).
            edit.textChanged.connect(self._emit_style_change)
            color = ColorButton(colors[i] if i < len(colors) else "#888888",
                                self.translator)
            color.setFixedWidth(48)
            color.colorChanged.connect(self._emit_style_change)
            row.addWidget(edit, 1)
            row.addWidget(color)
            layout.addLayout(row)
            self.biogeo_area_rows.append((edit, color))

    def _on_biogeo_model_changed(self, *_):
        if self.on_biogeo_model:
            self.on_biogeo_model(self.biogeo_model_combo.currentData())
        else:
            self._emit_style_change()

    # -- public API --------------------------------------------------------
    def set_selected_node(self, node):
        """Remember the selection (used by rooting); no edit fields any more."""
        self.selected_node = node
        self.root_branch_btn.setEnabled(node is not None)
        # Rotation flips the children of a branching node; collapsing needs an
        # internal node too, expanding only makes sense on a collapsed one.
        self.rotate_btn.setEnabled(node is not None and len(node.children) > 1)
        self.collapse_btn.setEnabled(
            node is not None and len(node.children) > 0
            and not getattr(node, "collapsed", False))
        collapsed = bool(node is not None and getattr(node, "collapsed", False))
        self.expand_btn.setEnabled(collapsed)
        self.collapse_label_edit.setEnabled(collapsed)
        collapsed_label = (getattr(node, "collapse_label", None) or "") if node else ""
        self.collapse_label_edit.blockSignals(True)
        self.collapse_label_edit.setText(collapsed_label)
        self.collapse_label_edit.blockSignals(False)

    def set_annotations(self, ann, tree=None):
        """Fill the annotation group from a :class:`LabelAnnotations`."""
        self._annotations = ann
        loaded = ann is not None and ann.is_loaded()
        if tree is not None and loaded:
            self._annot_matched, self._annot_total = ann.refresh_match(tree)
        self._populating = True
        try:
            self.annot_reload_btn.setEnabled(loaded)
            self.annot_clear_btn.setEnabled(loaded)
            self.annot_sync.setEnabled(loaded)
            self.annot_header.setEnabled(loaded)
            self.annot_style.setEnabled(loaded)
            self.annot_columns.setEnabled(loaded)
            self.annot_separator.setEnabled(loaded)
            if not loaded:
                self.annot_file.setText(self._t("No table loaded"))
                self.annot_sheet_label.setVisible(False)
                self.annot_sheet_combo.setVisible(False)
                self.annot_sheet_combo.blockSignals(True)
                self.annot_sheet_combo.clear()
                self.annot_sheet_combo.blockSignals(False)
                self.annot_columns.clear()
                # 0.14: 去掉"当前分隔符："前缀，直接显示分隔符的 repr。
                self.annot_separator_hint.setText(
                    repr(
                        ann.separator if ann is not None
                        else self.annot_separator.text()))
                self.set_annotation_status(0, 0, loaded)
                return
            self.annot_file.setText(os.path.basename(ann.path or ""))
            self.annot_header.blockSignals(True)
            self.annot_header.setChecked(ann.has_header)
            self.annot_header.blockSignals(False)
            self.annot_style.blockSignals(True)
            self.annot_style.setChecked(getattr(ann, "sync_format", True))
            self.annot_style.blockSignals(False)
            self.annot_separator.blockSignals(True)
            self.annot_separator.setText(ann.separator)
            self.annot_separator.blockSignals(False)
            # 0.14: 去掉"当前分隔符："前缀，直接显示分隔符的 repr。
            self.annot_separator_hint.setText(
                repr(ann.separator))

            self.annot_sheet_combo.blockSignals(True)
            self.annot_sheet_combo.clear()
            for name in ann.sheets:
                self.annot_sheet_combo.addItem(name, name)
            idx = self.annot_sheet_combo.findData(ann.sheet)
            if idx >= 0:
                self.annot_sheet_combo.setCurrentIndex(idx)
            self.annot_sheet_combo.blockSignals(False)
            multiple = len(ann.sheets) > 1
            self.annot_sheet_label.setVisible(multiple)
            self.annot_sheet_combo.setVisible(multiple)

            self.annot_columns.clear()
            selected = set(ann.selected_columns)
            for index in range(ann.ncols):
                item = QListWidgetItem(ann.columns()[index])
                item.setData(Qt.ItemDataRole.UserRole, index)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable
                              | Qt.ItemFlag.ItemIsEnabled)
                item.setCheckState(
                    Qt.CheckState.Checked if index in selected
                    else Qt.CheckState.Unchecked)
                self.annot_columns.addItem(item)
            self.set_annotation_status(ann.matched, ann.tip_count, loaded)
        finally:
            self._populating = False

    def set_annotation_status(self, matched, total, loaded=None):
        """Show how many tip labels the table covers."""
        if loaded is None:
            loaded = self._annotations is not None and self._annotations.is_loaded()
        self._annot_matched, self._annot_total = matched, total
        if not loaded:
            self.annot_status.setText("")
            return
        text = self._t("%d of %d tip labels matched") % (matched, total)
        if total and matched < total:
            # 1.7: make a swallowed first row (or a spelling mismatch)
            # visible instead of leaving the user guessing.
            text += "  ·  " + self._t(
                "%d unmatched - check column A or the header option") % (
                    total - matched)
        self.annot_status.setText(text)

    def set_support_fields(self, fields, selected=None):
        """Rebuild the support-metric checkboxes for the tree just loaded.

        ``fields`` is the ordered [(key, English label)] list from
        ``Tree.support_fields``; ``selected`` is the set of keys to tick.
        A plain tree has a single metric, so the chooser stays hidden.
        """
        fields = list(fields or [])
        self._support_field_specs = fields
        while self.support_fields_layout.count():
            item = self.support_fields_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        while self.support_thresholds_layout.count():
            item = self.support_thresholds_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self.support_field_checks = []
        self.support_field_edits = []
        self.support_threshold_spins = []
        self.support_threshold_labels = {}
        chosen = {key for key, _ in fields} if selected is None else set(selected)
        thresholds = getattr(self.style, "support_hide_thresholds", None) or {}
        for key, label in fields:
            # One row per metric: a checkbox toggles whether the metric is drawn,
            # and an editable line edit holds its display name (the text shown
            # when "Show metric names" is on). The name is editable (0.09).
            row = QWidget(self.support_fields_box)
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            cb = QCheckBox(self.support_fields_box)
            cb.blockSignals(True)
            cb.setChecked(key in chosen)
            cb.blockSignals(False)
            cb.toggled.connect(self._emit_style_change)
            rl.addWidget(cb)
            line = QLineEdit(self._t(label))
            line.setToolTip(self._t(
                "Editable metric name — shown when 'Show metric names' is on"))
            line.editingFinished.connect(
                lambda k=key, w=line: self._on_support_label_edited(k, w.text()))
            rl.addWidget(line, 1)
            self.support_fields_layout.addWidget(row)
            self.support_field_checks.append((key, cb))
            self.support_field_edits.append((key, line))
            # per-metric threshold row: metric name + a numeric spin box.
            trow = QWidget(self.support_thresholds_box)
            trl = QHBoxLayout(trow)
            trl.setContentsMargins(0, 0, 0, 0)
            # NOTE: do NOT use self._label() here. _label() registers the new
            # QLabel's setText into _translatable, but these rows are rebuilt on
            # every tree load (the old widgets are deleteLater()'d in
            # set_support_fields). The stale _translatable entries would then
            # point at deleted C++ objects and crash on the next language switch
            # ("Internal C++ object (QLabel) already deleted"). retranslate()
            # already re-translates this label via the support_threshold_spins
            # row walk, so a plain QLabel is sufficient.
            tlabel = QLabel(self._t(label))
            self.support_threshold_labels[key] = tlabel
            trl.addWidget(tlabel)
            spin = QDoubleSpinBox()
            # 0.50: thresholds accept two decimal places (e.g. 0.05 / 0.85)
            # with a fine single step; negative values are allowed so EQP-IC's
            # negative support metrics can also be thresholded.
            spin.setRange(-1e9, 1e9)
            spin.setDecimals(2)
            spin.setSingleStep(0.01)
            spin.setValue(float(thresholds.get(key, 0.0) or 0.0))
            spin.valueChanged.connect(self._on_threshold_changed)
            # Threshold spins are created dynamically (after the build-time
            # wheel-filter loop), so install the wheel guard here too: a wheel
            # over the spin must scroll the panel, never nudge the value.
            spin.installEventFilter(self._no_wheel_filter)
            trl.addWidget(spin)
            trl.addStretch(1)
            self.support_thresholds_layout.addWidget(trow)
            self.support_threshold_spins.append((key, spin))
        # 0.61: label the imported metric explicitly and expose "delete".
        imported_label = next(
            (lbl for key, lbl in fields if key == "imported"), "")
        self.set_imported_support_label(
            imported_label if "imported" in chosen else "")
        multi = len(fields) > 1
        self.support_fields_label.setVisible(multi)
        self.support_fields_box.setVisible(multi)
        self.support_show_names.setVisible(multi)
        has_metrics = len(fields) >= 1
        self.support_thresholds_label.setVisible(has_metrics)
        self.support_thresholds_box.setVisible(has_metrics)
        self._update_threshold_enabled()

        # 0.18: the colouring metric chooser is driven by the same fields. (Its
        # items are dynamic, so build it here alongside the support checkboxes.)
        self.color_metric_combo.blockSignals(True)
        self.color_metric_combo.clear()
        for key, label in fields:
            self.color_metric_combo.addItem(self._t(label), key)
        cur = getattr(self.style, "support_color_metric", None)
        idx = self.color_metric_combo.findData(cur) if cur else -1
        self.color_metric_combo.setCurrentIndex(max(idx, 0))
        self.color_metric_combo.blockSignals(False)

    def _on_support_label_edited(self, key, text):
        """A metric display name was edited — record it and notify the owner.

        The edited text becomes the metric's label in ``_support_field_specs``
        (so a later rebuild of the chooser keeps it) and is forwarded to the
        owner (the main window), which renames the metric on the tree and
        refreshes the canvas when "Show metric names" is on.
        """
        text = (text or "").strip()
        new_specs = []
        for k, lbl in self._support_field_specs:
            if k == key:
                # Keep a non-empty label; fall back to the previous one if the
                # user cleared the field.
                new_specs.append((k, text or lbl))
            else:
                new_specs.append((k, lbl))
        self._support_field_specs = new_specs
        # Keep the panel's own threshold-row label in step with the edit, so the
        # chooser is self-consistent even before the owner callback runs.
        tlabel = self.support_threshold_labels.get(key)
        if tlabel is not None:
            tlabel.setText(text or lbl)
        if self.on_support_label_edited is not None:
            self.on_support_label_edited(key, text or self._label_text(key))

    def _label_text(self, key):
        for k, lbl in self._support_field_specs:
            if k == key:
                return lbl
        return key

    def _on_hide_toggled(self, checked):
        """Enable/disable the per-metric thresholds and push the change."""
        self._update_threshold_enabled()
        self._emit_style_change()

    def _on_threshold_changed(self):
        """Any threshold edit is collected live by _collect_style()."""
        self._emit_style_change()

    def _update_threshold_enabled(self):
        """Threshold boxes are only editable while the feature is on."""
        enabled = getattr(self, "support_hide_check", None)
        active = bool(enabled.isChecked()) if enabled is not None else False
        for _, spin in getattr(self, "support_threshold_spins", []):
            spin.setEnabled(active)

    def _on_color_auto_toggled(self, checked):
        """Enable/disable the manual min/max boxes and push the change."""
        self._update_color_range_enabled()
        self._emit_style_change()

    def _update_color_range_enabled(self):
        """Manual min/max are only editable when auto-range is off."""
        auto = getattr(self, "color_auto_range", None)
        active = not (auto.isChecked() if auto is not None else True)
        for spin in (getattr(self, "color_min", None),
                     getattr(self, "color_max", None)):
            if spin is not None:
                spin.setEnabled(active)

    # -- 0.48 custom gradient colour scheme -------------------------------
    def _rebuild_custom_color_buttons(self, from_style=False):
        """Show N+1 boundary-node colour buttons for N equal-width bins.

        With ``from_style`` the list is read from the style (used when a
        project is loaded); otherwise the current buttons are the source (used
        when the segment count changes, so already-picked node colours carry
        over).  A legacy 0.47 list holds one colour PER BIN (N entries); on
        upgrade it becomes [first bin colour, unset..., red], i.e. a clean
        gradient from the old low end to red.
        """
        holder = getattr(self, "custom_colors_holder", None)
        if holder is None:
            return
        for button in getattr(self, "custom_color_buttons", []):
            self.custom_colors_layout.removeWidget(button)
            button.deleteLater()
        self.custom_color_buttons = []
        if from_style or not getattr(self, "_custom_colors_from_buttons", None):
            raw = list(getattr(self.style, "support_color_custom_colors", None)
                       or [])
        else:
            raw = list(self._custom_colors_from_buttons)
        n = int(self.custom_segments.value())
        wanted = n + 1
        raw = raw[:wanted]
        if len(raw) < wanted:
            if from_style and len(raw) <= n:
                first = raw[0] if raw and raw[0] else "#FFDD57"
                raw = [first] + [None] * (wanted - 2) + ["#C80000"]
            else:
                raw = raw + [None] * (wanted - len(raw))
        tip = self._t(
            "Node color: left-click to set, right-click to clear. "
            "Unset nodes are skipped in the gradient."
        )
        for i in range(wanted):
            button = ColorButton(raw[i] or "#FFDD57", self.translator,
                                 allow_unset=True)
            if raw[i] is None:
                button.set_color(None, emit=False)
            button.setFixedWidth(42)
            button.setToolTip(tip)
            button.colorChanged.connect(
                lambda _hex, index=i: self._emit_style_change())
            self.custom_colors_layout.addWidget(button)
            self.custom_color_buttons.append(button)
        self._custom_colors_from_buttons = [b.color()
                                             for b in self.custom_color_buttons]

    def _on_custom_segments_changed(self, _value):
        # Carry the currently picked node colours over to the new count.  The
        # rightmost colour always belongs to Range max, so move the old right
        # endpoint to the new last node and free the old slot; interior node
        # colours stay at their indices.  Any shorter list is padded with
        # unset (skipped) nodes.
        old = [b.color() for b in self.custom_color_buttons]
        if old:
            last_color = next((c for c in reversed(old) if c), None) or "#C80000"
            old = old[:-1] + [None, last_color]
        self._custom_colors_from_buttons = old
        self._rebuild_custom_color_buttons()
        self._emit_style_change()

    def _update_custom_controls(self, *_args):
        """Only show the segmented controls when the custom map is selected."""
        is_custom = self.color_map_combo.currentData() == "custom"
        for widget in (getattr(self, "custom_segments_label", None),
                       getattr(self, "custom_segments", None),
                       getattr(self, "custom_colors_label", None),
                       getattr(self, "custom_colors_holder", None)):
            if widget is not None:
                widget.setVisible(is_custom)
        # A custom scheme needs an explicit interval; turn off auto-range on
        # entry so the existing min/max boxes become editable immediately.
        if is_custom and self.color_auto_range.isChecked():
            self.color_auto_range.blockSignals(True)
            self.color_auto_range.setChecked(False)
            self.color_auto_range.blockSignals(False)
            self._update_color_range_enabled()
            self._emit_style_change()

    def _on_no_data_toggled(self, checked):
        self.no_data_color.setEnabled(bool(checked))
        self._emit_style_change()

    def set_layout_mode(self, mode):
        """Sync the combo to ``mode`` without triggering a rebuild."""
        idx = self.layout_combo.findData(mode)
        if idx >= 0:
            self.layout_combo.blockSignals(True)
            self.layout_combo.setCurrentIndex(idx)
            self.layout_combo.blockSignals(False)

    def set_scale_bar_position(self, dx, dy):
        """Remember the offset produced by dragging the scale bar (2.1).

        The numeric offset controls were removed in 2.1, but the renderer
        still writes the offset into ``TreeStyle`` on every drag; keeping it
        here too makes it easy to persist with the saved settings. No rebuild
        happens in this callback (that would destroy the item being dragged).
        """
        self._scale_bar_offset = (float(dx), float(dy))

    def retranslate(self):
        """Rebuild all text after a language switch."""
        for setter, source_key in self._translatable:
            setter(self._t(source_key))
        # Dynamic support-metric checkboxes are not in _translatable (their
        # widgets are destroyed on every tree change), so refresh them here.
        labels = dict(self._support_field_specs)
        for key, cb in self.support_field_checks:
            if key in labels:
                cb.setText(self._t(labels[key]))
        # 0.01: the per-metric threshold rows are also dynamic; refresh their
        # metric-name labels so a language switch stays consistent.
        for key, spin in self.support_threshold_spins:
            row = spin.parent()
            if row is not None:
                for child in row.children():
                    if isinstance(child, QLabel) and key in labels:
                        child.setText(self._t(labels[key]))
                        break
        # scale bar (1.9): the "Auto" special value and tooltips are not in
        # the ordinary text registry, so refresh them explicitly.
        self.scale_length.setSpecialValueText(self._t("Auto"))
        # 0.14: 去掉"当前分隔符："前缀，直接显示分隔符的 repr。
        self.annot_separator_hint.setText(
            repr(self.annot_separator.text()))
        # 0.61: refresh the imported-source badge after a language switch.
        self.set_imported_support_label(
            getattr(self, "_imported_support_label", ""))
        for i in range(self.layout_combo.count()):
            mode = self.layout_combo.itemData(i)
            self.layout_combo.setItemText(i, self._t(mode.capitalize()))
        for i in range(self.node_shape.count()):
            shape = self.node_shape.itemData(i)
            self.node_shape.setItemText(i, self._t(shape))
        for i in range(self.branch_order_combo.count()):
            label = {"default": "Default", "ascending": "Ascending",
                     "descending": "Descending"}[
                self.branch_order_combo.itemData(i)]
            self.branch_order_combo.setItemText(i, self._t(label))
        self.branch_color.set_translator(self.translator)
        # 0.18: colour-target combo items are built from English source strings
        # at construction time, so refresh them on a language switch.
        for i in range(self.color_target_combo.count()):
            key = self.color_target_combo.itemData(i)
            label = {"branch": "Branch", "node": "Node markers",
                     "both": "Both"}.get(key, key)
            self.color_target_combo.setItemText(i, self._t(label))
        # 0.19: the colormap combo items are built from the English colormap
        # names at construction time, so refresh them on a language switch.
        for i in range(self.color_map_combo.count()):
            key = self.color_map_combo.itemData(i)
            self.color_map_combo.setItemText(i, self._t(key))
        # 0.48: node-colour buttons and their tooltips follow the locale.
        for button in self.custom_color_buttons:
            button.set_translator(self.translator)
            button.setToolTip(self._t(
                "Node color: left-click to set, right-click to clear. "
                "Unset nodes are skipped in the gradient."))
        custom_label = getattr(self, "custom_colors_label", None)
        if custom_label is not None:
            custom_label.setToolTip(self._t(
                "Left-click a node to set its color; right-click to clear it. "
                "Cleared nodes are skipped and the gradient runs between the "
                "nearest colored nodes."))
        self.no_data_color.set_translator(self.translator)
        self.no_data_color.setToolTip(self._t(
            "Color for branches with no value (the legend's 'No data')"))
        placeholder = self._t("Label drawn next to a collapsed clade's triangle")
        self.collapse_label_edit.setPlaceholderText(placeholder)
        # 0.51: group-title decorations include translated status text.
        self._refresh_group_titles()
        self._update_content_width()
        # 0.65: translated button widths may change — re-sync Unroot width.
        QTimer.singleShot(0, self._sync_unroot_width)
        # label annotations (1.5): button/checkbox/label texts come from the
        # translation registry; only tooltips and the dynamic status line need
        # a manual refresh.
        loaded = self._annotations is not None and self._annotations.is_loaded()
        if not loaded:
            self.annot_file.setText(self._t("No table loaded"))
        self.set_annotation_status(self._annot_matched, self._annot_total,
            loaded)
