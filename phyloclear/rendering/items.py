"""Qt graphics items for tree branches and node markers."""

import math

from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QPen, QBrush, QColor, QPainterPath, QPolygonF, QPainter, QLinearGradient, QFont
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsItemGroup,
    QGraphicsPathItem,
    QGraphicsSimpleTextItem,
    QGraphicsRectItem,
    QGraphicsLineItem,
    QGraphicsTextItem,
)


class BranchItem(QGraphicsPathItem):
    """An edge connecting a parent node to its child ``node``.

    0.12: the hover emphasis is *not* left to Qt's hit test. A 1-px path has
    an almost zero hit area (the same problem 0.10 fixed for *clicks*), so
    ``hoverEnterEvent`` used to fire only on the few branches whose shape the
    pointer happened to cross — "some branches never thicken on hover".
    :class:`TreeCanvas` now picks the branch geometrically and calls
    :meth:`set_hovered`; the pen is always recomputed from the base style
    (never incremented on top of the current pen), so every branch reacts the
    same way and leaving always restores the exact original style.
    """

    HIGHLIGHT_COLOR = "#e74c3c"
    HOVER_WIDTH_ADD = 1.8
    HOVER_MIN_WIDTH = 3.0

    def __init__(self, node, path=None):
        super().__init__(path)
        self.node = node
        self.base_color = "#000000"
        self.base_width = 1.0
        self._hovered = False
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # All hover bookkeeping is centralised in TreeCanvas (geometry pick).
        self.setAcceptHoverEvents(False)

    def set_style(self, color, width):
        self.base_color = color
        self.base_width = width
        self._apply_pen()

    def set_hovered(self, hovered):
        """Switch the transient hover emphasis on/off (idempotent)."""
        hovered = bool(hovered)
        if hovered == self._hovered:
            return
        self._hovered = hovered
        self._apply_pen()

    def _apply_pen(self):
        if self.isSelected():
            color = QColor(self.HIGHLIGHT_COLOR)
            width = max(self.base_width + 1.5, 3.5)
        elif self._hovered:
            color = QColor(self.base_color)
            width = max(self.base_width + self.HOVER_WIDTH_ADD,
                        self.HOVER_MIN_WIDTH)
        else:
            color = QColor(self.base_color)
            width = self.base_width
        pen = QPen(color)
        pen.setWidthF(width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        self.setPen(pen)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            # Selection takes priority over hover; both states are kept in the
            # item so this always restores the right pen afterwards.
            self._apply_pen()
        return super().itemChange(change, value)


class NodeMarkerItem(QGraphicsItem):
    """A small shape marker drawn at a node position."""

    def __init__(self, node, size=5.0, shape="circle"):
        super().__init__()
        self.node = node
        self.size = size
        # NOTE: must NOT be named `shape` — QGraphicsItem already defines a
        # shape() method used for collision/hit-testing; shadowing it with a
        # str breaks hover/zoom (TypeError: 'str' object is not callable).
        self.marker_shape = shape
        self.color = QColor("#333333")
        self.outline = QColor("#111111")
        self.setZValue(2)
        self._hovered = False
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def boundingRect(self):
        s = self.size + 4.0
        return QRectF(-s / 2, -s / 2, s, s)

    def paint(self, painter, option, widget=None):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = self.size
        brush = QBrush(self.color)
        pen = QPen(self.outline)
        pen.setWidthF(1.0)
        painter.setBrush(brush)
        painter.setPen(pen)
        if self.marker_shape == "square":
            painter.drawRect(QRectF(-s / 2, -s / 2, s, s))
        elif self.marker_shape == "triangle":
            poly = QPolygonF([
                QPointF(0, -s / 2),
                QPointF(s / 2, s / 2),
                QPointF(-s / 2, s / 2),
            ])
            painter.drawPolygon(poly)
        else:  # circle
            painter.drawEllipse(QRectF(-s / 2, -s / 2, s, s))

    def hoverEnterEvent(self, event):
        self._hovered = True
        self.update()

    def hoverLeaveEvent(self, event):
        self._hovered = False
        self.update()


class CollapseTriangleItem(QGraphicsItem):
    """The triangle (wedge) that replaces a collapsed clade.

    The apex sits at the clade's own node position; the base is a vertical
    line at the depth of the deepest tip inside the clade, spanning the clade's
    configured height.
    """

    HIGHLIGHT_COLOR = "#e74c3c"

    def __init__(self, node, triangle, fill="#cccccc", outline="#000000",
                 width=1.0):
        super().__init__()
        self.node = node
        # NOTE: must not be called anything that shadows a QGraphicsItem method
        # (see NodeMarkerItem: `shape` is the classic trap).
        self.triangle = QPolygonF(triangle)
        self.fill = QColor(fill)
        self.outline = QColor(outline)
        self.outline_width = width
        self.setZValue(1.5)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # 0.12: like branches, the collapsed clade is hovered through the
        # canvas' geometric pick (its Qt shape is not a 1-px line, but this
        # keeps one single source of truth for the hovered node).
        self.setAcceptHoverEvents(False)
        self._hovered = False

    def boundingRect(self):
        return self.triangle.boundingRect().adjusted(-3.0, -3.0, 3.0, 3.0)

    def shape(self):
        path = QPainterPath()
        path.addPolygon(self.triangle)
        path.closeSubpath()
        return path

    def set_style(self, fill, outline, width=None):
        self.fill = QColor(fill)
        self.outline = QColor(outline)
        if width is not None:
            self.outline_width = width
        self.update()

    def _pen(self):
        selected = self.isSelected()
        pen = QPen(QColor(self.HIGHLIGHT_COLOR) if selected else self.outline)
        boost = 1.5 if (selected or self._hovered) else 0.0
        pen.setWidthF(max(self.outline_width + boost,
                          2.0 if (selected or self._hovered)
                          else self.outline_width))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        return pen

    def set_hovered(self, hovered):
        """Transient emphasis, driven by TreeCanvas' geometry pick (0.12)."""
        hovered = bool(hovered)
        if hovered == self._hovered:
            return
        self._hovered = hovered
        self.setZValue(2.5 if hovered else 1.5)
        self.update()

    def paint(self, painter, option, widget=None):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QBrush(self.fill))
        painter.setPen(self._pen())
        painter.drawPolygon(self.triangle)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self.update()
        return super().itemChange(change, value)



class AnnotationTextItem(QGraphicsSimpleTextItem):
    """A user-editable annotation label attached to a node."""

    def __init__(self, node, text=""):
        super().__init__(text)
        self.node = node
        self.setZValue(3)
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setCursor(Qt.CursorShape.IBeamCursor)


class ScaleBarItem(QGraphicsItemGroup):
    """The scale bar as ONE draggable item (1.9).

    The bar path and its number stay ordinary child items, so all the older
    code that looks for them in the scene keeps working; grouping them merely
    lets the user grab the whole thing and move it. ``on_moved`` receives the
    offset from the automatic bottom-centre position, in scene units.
    """

    def __init__(self, bar, label, base_pos, offset=(0.0, 0.0), on_moved=None):
        super().__init__()
        self._base = QPointF(base_pos)
        self._on_moved = on_moved
        self.setHandlesChildEvents(True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(
            QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.setZValue(4)
        self.addToGroup(bar)
        self.addToGroup(label)
        self.setPos(QPointF(self._base.x() + float(offset[0]),
                            self._base.y() + float(offset[1])))

    @property
    def base_pos(self):
        return QPointF(self._base)

    def itemChange(self, change, value):
        if (change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged
                and self._on_moved is not None):
            point = value
            self._on_moved(point.x() - self._base.x(),
                           point.y() - self._base.y())
        return super().itemChange(change, value)


class ColorBarItem(QGraphicsItemGroup):
    """A draggable colour legend (colorbar) for support-value colouring.

    Behaves exactly like :class:`ScaleBarItem`: a single movable group whose
    drag offset (from the automatic top-left position) is reported through
    ``on_moved`` so it can be persisted in ``TreeStyle`` and survive rebuilds
    and exports.  ``gradient_stops`` is the list of ``(pos, (r, g, b))`` control
    points of the chosen colormap.
    """

    def __init__(self, gradient_stops, value_min, value_max, metric_label,
                 font_size=8.0, width=170.0, height=10.0,
                 offset=(0.0, 0.0), on_moved=None, base_pos=None,
                 threshold_t=None, threshold_label=None,
                 missing_color=None, missing_label=None, show_frame=True,
                 mid_tick_label=None,  # 0.36 theta custom midpoint tick
                 mid_tick_t=0.5,       # 0.37 theta: where the mid tick sits
                 threshold_label_below=False,  # 0.39: below the bar (legacy)
                 extra_tick_labels=None,  # 0.40: [(t, text, align?), ...]
                 threshold_line_styles=None):  # 0.41: per-marker (colour, dashed?)
        super().__init__()
        self._base = QPointF(base_pos) if base_pos is not None else QPointF(8.0, 8.0)
        self._on_moved = on_moved
        self.setHandlesChildEvents(True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(
            QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.setZValue(5)

        grad = QLinearGradient(0.0, 0.0, width, 0.0)
        for pos, (r, g, b) in gradient_stops:
            grad.setColorAt(pos, QColor(r, g, b))
        bar = QGraphicsRectItem(0.0, 0.0, width, height)
        bar.setBrush(QBrush(grad))
        # 0.33: the theta legend drops its grey border (the user asked to
        # remove the grey frame); other colormaps keep the original outline.
        if show_frame:
            bar.setPen(QPen(QColor("#888888")))
        else:
            bar.setPen(QPen(Qt.PenStyle.NoPen))
        self.addToGroup(bar)

        # 0.29: optional threshold marker (theta's 0.1 ILS cut).  A thin dark
        # line across the bar makes the hard colour break unambiguous on the
        # legend; an optional label is drawn just above the bar at that point.
        # 0.35: threshold_t may be a single float (theta: one line) or a
        # sequence (EQP-IC: two lines at 0 and 0.1); draw one marker per value.
        # threshold_label may likewise be a single string or a sequence.  When
        # two markers sit close together (EQP-IC 0/0.1 are 5% of the bar apart)
        # their labels are staggered onto alternating rows to avoid overlap.
        if threshold_t is not None:
            t_values = (list(threshold_t)
                        if isinstance(threshold_t, (list, tuple))
                        else [threshold_t])
            if isinstance(threshold_label, (list, tuple)):
                labels = list(threshold_label)
            else:
                labels = [threshold_label] * len(t_values)
            xs = [max(0.0, min(1.0, float(tv))) * width for tv in t_values]
            # 0.38: only stagger labels that BOTH exist and sit close.  EQP-IC
        # labels only the 0.1 mark (the v=0 mark has the bottom "0" tick), so
        # there is nothing to collide with and the label must NOT be pushed
        # onto a second row far above the bar.
            labelled_xs = [xs[i] for i in range(len(xs))
                           if i < len(labels) and labels[i]]
            close = any(abs(labelled_xs[i] - labelled_xs[i - 1]) < 26.0
                        for i in range(1, len(labelled_xs)))
            for i, tx in enumerate(xs):
                # 0.43/0.44/0.45: EQP-IC's v=0 is CONTINUOUS (dashed grey
                # boundary), only v=0.1 is a hard jump (solid black).  Other
                # schemes default to the original solid marker.
                style = (threshold_line_styles[i]
                         if threshold_line_styles is not None
                         and i < len(threshold_line_styles)
                         else ("#1a1a1a", False))
                if isinstance(style, (list, tuple)):
                    colour = style[0]
                    dashed = bool(style[1]) if len(style) > 1 else False
                else:
                    colour, dashed = style, False
                if dashed:
                    mark = QGraphicsLineItem(tx, 0.0, tx, float(height))
                    mark.setPen(QPen(QColor(colour), 1.6, Qt.PenStyle.DashLine))
                else:
                    mark = QGraphicsRectItem(tx - 0.6, 0.0, 1.2, height)
                    mark.setBrush(QBrush(QColor(colour)))
                    mark.setPen(QPen(Qt.PenStyle.NoPen))
                self.addToGroup(mark)
                lbl = labels[i] if i < len(labels) else None
                if lbl:
                    tl = QGraphicsTextItem(str(lbl))
                    tl.setFont(QFont("Sans Serif", max(7, int(font_size) - 1)))
                    tl.setDefaultTextColor(QColor("#222222"))
                    row = (i % 2) if close else 0
                    # 0.39 legacy: optional threshold text BELOW the bar.
                    # 0.40 no longer uses this for EQP-IC (its 0.1 is a tick),
                    # but the parameter is kept for backward compatibility.
                    below_i = (bool(threshold_label_below[i])
                               if isinstance(threshold_label_below, (list, tuple))
                               and i < len(threshold_label_below)
                               else (bool(threshold_label_below)
                                     if not isinstance(threshold_label_below,
                                                       (list, tuple)) else False))
                    if below_i:
                        # Sit just under the bottom tick row (ticks are drawn
                        # at height + 2.0 later), centred on the threshold x.
                        tl.setPos(tx - tl.boundingRect().width() / 2.0,
                                  height + 4.0 + int(font_size))
                    else:
                        # 0.38: bring the threshold text down near the bar
                        # (the 0.37 metric name uses -height-h+3; keep tight).
                        tl.setPos(tx - tl.boundingRect().width() / 2.0,
                                  -height - tl.boundingRect().height() + 7.0
                                  - row * (tl.boundingRect().height() + 1.0))
                    self.addToGroup(tl)

        # tick labels: min / mid / max, centred under each tick
        def _fmt(v):
            if isinstance(v, float) and not v.is_integer():
                return "%.3g" % v
            return "%g" % v

        # 0.36: theta's middle tick shows the threshold 0.1, NOT the arithmetic
        # mean of the domain.  0.37: the bar is now linear in value, so that
        # tick (at 0.1/upper) is no longer the geometric midpoint either.
        # Other schemes keep the original midpoint label/position.
        mid_text = (str(mid_tick_label) if mid_tick_label is not None
                    else _fmt((value_min + value_max) / 2.0))
        labels = [
            (_fmt(value_min), 0.0, "center"),
            (mid_text, max(0.0, min(1.0, float(mid_tick_t))) * width, "center"),
            (_fmt(value_max), width, "center"),
        ]
        # 0.40: optional extra ticks drawn on the SAME row as min/mid/max.
        # EQP-IC uses this for its 0.1 cut: left-aligning the text at the jump
        # keeps it clear of the neighbouring "0" tick (the user's red box).
        for spec in (extra_tick_labels or []):
            pos, txt = spec[0], spec[1]
            align = spec[2] if len(spec) > 2 else "center"
            labels.append((str(txt),
                           max(0.0, min(1.0, float(pos))) * width, align))
        for text, x, align in labels:
            t = QGraphicsTextItem(text)
            t.setFont(QFont("Sans Serif", int(font_size)))
            t.setDefaultTextColor(QColor("#222222"))
            tx = x if align == "left" else x - t.boundingRect().width() / 2.0
            t.setPos(tx, height + 2.0)
            self.addToGroup(t)

        # metric name above the bar
        # 0.37: moved nearer the bar; 0.38: tighter still (3px gap, matching
        # the EQP-IC threshold label) -- the user asked for both to hug the bar.
        if metric_label:
            name = QGraphicsTextItem(str(metric_label))
            name.setFont(QFont("Sans Serif", int(font_size)))
            name.setDefaultTextColor(QColor("#222222"))
            name.setPos(-2.0,
                        -height - name.boundingRect().height() + 7.0)
            self.addToGroup(name)

        # 0.32: optional "no data" swatch (theta's grey for missing values),
        # drawn to the right of the colorbar's max tick.
        if missing_color is not None:
            sw = QGraphicsRectItem(width + 10.0, 0.0, height, height)
            sw.setBrush(QBrush(QColor(*missing_color)))
            # 0.34: the "no data" swatch drops its grey border too, matching
            # the theta colour bar (which already has no frame since 0.33).
            sw.setPen(QPen(Qt.PenStyle.NoPen))
            self.addToGroup(sw)
            if missing_label:
                ml = QGraphicsTextItem(str(missing_label))
                ml.setFont(QFont("Sans Serif", max(6, int(font_size) - 1)))
                ml.setDefaultTextColor(QColor("#222222"))
                # 0.34: vertically centre the label against the swatch so the
                # two sit on the same line instead of top-aligning.
                ml.setPos(width + 10.0 + height + 2.0,
                          (height - ml.boundingRect().height()) / 2.0)
                self.addToGroup(ml)

        self.setPos(QPointF(self._base.x() + float(offset[0]),
                            self._base.y() + float(offset[1])))

    @property
    def base_pos(self):
        return QPointF(self._base)

    def itemChange(self, change, value):
        if (change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged
                and self._on_moved is not None):
            point = value
            self._on_moved(point.x() - self._base.x(),
                           point.y() - self._base.y())
        return super().itemChange(change, value)


class PieChartItem(QGraphicsItem):
    """0.52: an ancestral-area pie chart for one tree node.

    ``values`` is one per area (marginal probabilities, already summed over
    states).  Slices with a negligible value are skipped so tiny floating
    residue never paints a sliver.  The pie is click-through: it never
    steals branch clicks or hover from the canvas geometry picker.
    """

    def __init__(self, values, colors, diameter=16.0, show_percent=True,
                 percent=None, outline="#4A5A6A"):
        super().__init__()
        self.values = list(values)
        self.colors = list(colors)
        self.diameter = float(diameter)
        self.show_percent = bool(show_percent)
        self.percent = percent           # int 0..100 or None
        self.outline = outline
        self.setZValue(2.5)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
        self.setAcceptedMouseButtons(Qt.MouseButtons(Qt.MouseButton.NoButton))
        self.setAcceptHoverEvents(False)

    def boundingRect(self):
        d = self.diameter
        r = d / 2.0
        extra = 2.0
        rect = QRectF(-r - extra, -r - extra, d + 2 * extra, d + 2 * extra)
        if self.show_percent and self.percent is not None:
            # leave room for the % label drawn to the upper-right
            rect = rect.adjusted(0, -6, 30, 0)
        return rect

    def paint(self, painter, option, widget=None):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        d = self.diameter
        rect = QRectF(-d / 2.0, -d / 2.0, d, d)
        vals = []
        for v in self.values:
            try:
                fv = float(v)
            except (TypeError, ValueError):
                fv = 0.0
            vals.append(fv if fv > 0 and math.isfinite(fv) else 0.0)
        total = sum(vals)
        # Normalise: marginals sum to 1 or 2 (a tip in "AB" hits A and B), so
        # scale to a full circle.  If everything is zero draw a neutral disc.
        if total <= 0:
            painter.setBrush(QBrush(QColor("#D5DBE1")))
            pen = QPen(QColor(self.outline))
            pen.setWidthF(0.8)
            painter.setPen(pen)
            painter.drawEllipse(rect)
        else:
            pen = QPen(QColor(self.outline))
            pen.setWidthF(0.6)
            painter.setPen(pen)
            start = 90.0 * 16  # start at 12 o'clock, clockwise
            for i, v in enumerate(vals):
                span = (v / total) * 360.0
                if span <= 0.01:
                    continue
                color = QColor(self.colors[i] if i < len(self.colors)
                               else "#888888")
                if not color.isValid():
                    color = QColor("#888888")
                painter.setBrush(QBrush(color))
                painter.drawPie(rect, int(round(start)), -int(round(span * 16)))
                start -= span * 16
        if self.show_percent and self.percent is not None:
            # Small light-blue label like the reference figure.
            label = "%d%%" % int(round(self.percent))
            font = QFont("Sans Serif", 9)
            painter.setFont(font)
            fm = painter.fontMetrics()
            tw = fm.horizontalAdvance(label)
            th = fm.height()
            lx = d / 2.0 - 4.0
            ly = -d / 2.0 - 5.0 - th
            box = QRectF(lx - 2.0, ly - 1.0, tw + 6.0, th + 3.0)
            painter.setBrush(QBrush(QColor("#BFE0F2")))
            painter.setPen(QPen(QColor("#7FA8BF"), 0.4))
            painter.drawRect(box)
            painter.setPen(QPen(QColor("#1B4A66")))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, label)
