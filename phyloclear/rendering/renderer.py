"""Scene builder: turns a Tree + TreeLayout + TreeStyle into a QGraphicsScene."""

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QFont, QColor, QPen, QBrush, QPainterPath, QPolygonF,
                           QTextCharFormat, QTextCursor, QTextDocument)
from PySide6.QtWidgets import (QGraphicsScene, QGraphicsPathItem,
                              QGraphicsItem, QGraphicsItemGroup,
                              QGraphicsRectItem, QGraphicsTextItem)

from .layout import TreeLayout, RECTANGULAR, CLADOGRAM, RADIAL
from .items import (BranchItem, NodeMarkerItem, AnnotationTextItem,
                    CollapseTriangleItem, ScaleBarItem, ColorBarItem,
                    PieChartItem)
from .colormap import (color_for, color_stops, fixed_domain_for,
                       threshold_t_for, missing_color_for,
                       theta_domain, theta_normalize,  # 0.36 theta upper
                       theta_bar_stops, THETA_THRESHOLD,  # 0.37 linear bar
                       eqpic_domain, eqpic_normalize,     # 0.38 EQP-IC range
                       eqpic_bar_stops, EQPIC_THRESHOLD,
                       custom_gradient_stops)  # 0.48 custom scheme


# Short names used when the user asks to label each support value with its
# metric (e.g. "SUP=100/QP-IC=0.761628/LQ-IC=0.692567").
_SUPPORT_SHORT_NAMES = {
    "original": "SUP",
    "s1": "S1", "s2": "S2", "s3": "S3", "s4": "S4", "s5": "S5", "s6": "S6",
    "imported": "IMP",
}


def _nice_scale(max_len):
    """Return a nice round value <= max_len for the scale bar (e.g. 0.2, 0.5)."""
    if max_len <= 0:
        return None
    exp = math.floor(math.log10(max_len))
    base = 10.0 ** exp
    for m in (5.0, 2.0, 1.0):
        v = m * base
        if v <= max_len:
            return v
    return base


class TreeRenderer:
    """Owns a QGraphicsScene and knows how to rebuild it from a tree."""

    def __init__(self, scene=None):
        self.scene = scene or QGraphicsScene()
        self.tree = None
        self.layout = None
        self.style = None
        # item <-> node mappings
        self.node_to_branch = {}
        self.node_to_marker = {}
        self.node_to_annotation = {}
        self.branch_item_to_node = {}
        self.marker_item_to_node = {}
        self.text_item_to_node = {}
        self.node_to_text = {}
        self.node_to_collapse = {}
        self.collapse_item_to_node = {}
        self.root_stem_item = None
        # 0.12: the single branch currently under the mouse pointer. Owned by
        # TreeCanvas via set_hovered_node(); never derived from Qt hit tests.
        self._hovered_node = None
        # 1.9: the scale bar is a single draggable group. ``on_scale_bar_moved``
        # lets the main window mirror the new offset into the style panel.
        self.scale_bar_item = None
        self.on_scale_bar_moved = None
        # 0.18: support-value colouring. The colorbar legend is a single movable
        # group like the scale bar; its drag offset is reported via
        # ``on_support_legend_moved`` so it survives rebuilds / exports.
        self.colorbar_item = None
        self.on_support_legend_moved = None
        # 0.51: independent legend zoom is panel-only (TreeStyle.support_legend_scale).
        # Cached (min, max) of the chosen metric for the current tree.
        self._support_color_range = (None, None)
        # Optional :class:`~phyloclear.annotations.LabelAnnotations`: when set,
        # tip labels are replaced by the matching row of the imported table.
        self.annotations = None
        # coordinate transform parameters
        self._x_scale = 1.0
        self._y_scale = 1.0
        self._ox = 0.0
        self._oy = 0.0
        self._center = QPointF(0, 0)
        self._radius_scale = 1.0
        self.scene_rect = QRectF(0, 0, 800, 600)
        # Tight bounding box of the tree drawing (set in rebuild()); used by
        # "fit to window" because sceneRect may be grown by free panning.
        self.content_rect = QRectF(0, 0, 800, 600)

    # -- visibility (collapse) ---------------------------------------------
    def _visible(self, node):
        """False for nodes hidden inside a collapsed clade."""
        visible = getattr(self.layout, "visible", None)
        return True if visible is None else node in visible

    # -- coordinate mapping -------------------------------------------------
    def _map(self, x, y):
        if self.layout and self.layout.mode == RADIAL:
            return QPointF(
                self._center.x() + x * self._radius_scale,
                self._center.y() + y * self._radius_scale,
            )
        return QPointF(
            self._ox + x * self._x_scale,
            self._oy + y * self._y_scale,
        )

    def node_pos(self, node):
        return self._map(node.x, node.y)

    # -- label annotations (1.5) -------------------------------------------
    def display_name(self, node):
        """The text drawn for a tip: the annotation row if there is one.

        FigTree keeps the original label whenever a table has no matching row,
        so unmatched tips simply keep the name read from the tree file.
        """
        base = node.name or ""
        if self.annotations is None:
            return base
        try:
            text = self.annotations.label_for(node.name)
        except Exception:  # noqa: BLE001 - a broken table must never break drawing
            return base
        return base if text is None else text

    # -- main rebuild -------------------------------------------------------
    def rebuild(self, tree, style):
        self.tree = tree
        self.style = style
        self.scene.clear()
        # 0.12: scene.clear() deletes every BranchItem, so any hover state
        # kept by the canvas/items has to be dropped with them.
        self._hovered_node = None
        self.node_to_branch = {}
        self.node_to_marker = {}
        self.node_to_annotation = {}
        self.branch_item_to_node = {}
        self.marker_item_to_node = {}
        self.text_item_to_node = {}
        self.node_to_text = {}
        self.node_to_collapse = {}
        self.collapse_item_to_node = {}
        self.root_stem_item = None
        self.scale_bar_item = None
        self.colorbar_item = None
        self._support_color_range = (None, None)

        self.layout = TreeLayout(tree, style.layout_mode,
                                 collapse_height=style.collapse_height)
        self.layout.compute()
        self._compute_transform()
        # 0.18: pre-compute the colour range so branches/markers can read it
        # while they are being drawn (the colorbar is added later).
        self._compute_support_color_range()

        self.scene.setBackgroundBrush(QBrush(QColor(style.background_color)))

        for node in tree.nodes:
            if node.is_root or not self._visible(node):
                continue
            self._add_branch(node)
        self._add_root_stem()
        for node in tree.nodes:
            if not self._visible(node):
                continue
            self._add_collapsed_triangle(node)
        for node in tree.nodes:
            if not self._visible(node):
                continue
            self._add_marker(node)
        for node in tree.nodes:
            if not self._visible(node):
                continue
            if node.is_leaf:
                self._add_leaf_label(node)
            elif node.collapsed:
                self._add_collapse_label(node)
            else:
                self._add_support_label(node)
                self._add_branch_length_labels(node)
        for node in tree.nodes:
            if node.annotations.get("annotation") and self._visible(node):
                self._add_annotation_item(node)

        self._add_scale_bar()
        self._add_colorbar()
        # 0.52: BioGeoBEARS ancestral-area pies + time axis + area legend.
        self._add_biogeo()

        # Finalise the scene rect from the real extent of every item (branches,
        # labels, scale bar, annotations). This guarantees that after zooming in
        # the user can pan to — and "Fit to Window" can show — the *whole* tree,
        # including tip labels that extend past the layout estimate.
        rect = self.scene.itemsBoundingRect()
        if rect.isValid():
            rect = rect.adjusted(-24.0, -24.0, 24.0, 24.0)
            # content_rect = the tight extent of the drawing. The canvas may
            # grow the scene rect beyond it while panning, so "fit to window"
            # and the scale-bar maths use this rect instead of sceneRect().
            self.content_rect = rect
            self.scene.setSceneRect(rect)

    def _compute_transform(self):
        tree = self.tree
        layout = self.layout
        mode = layout.mode
        if mode == RADIAL:
            radius = 260.0
            self._radius_scale = radius
            self._center = QPointF(radius + 60, radius + 60)
            self.scene_rect = QRectF(0, 0, radius * 2 + 120, radius * 2 + 120)
        else:
            margin = 50.0
            leaf_spacing = 24.0
            self._y_scale = leaf_spacing * self.style.vertical_stretch
            if mode == CLADOGRAM:
                self._x_scale = 48.0 * self.style.horizontal_stretch
            else:
                target_width = 720.0
                self._x_scale = target_width / max(layout.width, 1e-6)
                self._x_scale = max(15.0, min(self._x_scale, 500.0))
                self._x_scale *= self.style.horizontal_stretch
            self._ox = margin
            self._oy = margin
            w = margin * 2 + layout.width * self._x_scale
            h = margin * 2 + layout.height * self._y_scale
            if self._scale_bar_wanted():
                h += 36.0
            self.scene_rect = QRectF(0, 0, max(w, 400), max(h, 300))
        # NOTE: the final scene rect is set in rebuild() from the *actual*
        # items bounding box so that tip labels, the scale bar and any
        # annotations that overflow the layout estimate stay reachable when
        # panning / fitting. We only keep self.scene_rect here for the scale
        # bar's centring maths.

    # -- item builders ------------------------------------------------------
    def _add_branch(self, node):
        parent = node.parent
        path = QPainterPath()
        if self.layout.mode == RADIAL:
            path = self._radial_branch_path(parent, node)
        else:
            p1 = self.node_pos(parent)
            p2 = self.node_pos(node)
            # Rectangular layout: the vertical connector between sibling
            # branches must sit at the PARENT's x (i.e. the node position), so
            # that the up and down branches emanate from the node/red marker and
            # align exactly on it. Each child then has a horizontal segment at
            # its own y carrying the branch length.
            mid = QPointF(p1.x(), p2.y())
            path.moveTo(p1)
            path.lineTo(mid)
            path.lineTo(p2)
        item = BranchItem(node, path)
        # 0.18: colour the branch by the chosen support metric when colouring is
        # on and the target includes branches. A missing value falls back to the
        # ordinary (default) branch colour so the tree never loses branches.
        color = self.style.branch_color_for(node)
        if self._support_coloring_targets("branch"):
            sc = self.support_color_for_node(node)
            if sc is not None:
                color = sc.name()
        item.set_style(color, self.style.branch_width_for(node))
        item.setZValue(1)
        self.scene.addItem(item)
        self.node_to_branch[node] = item
        self.branch_item_to_node[item] = node

    def _add_root_stem(self):
        """Draw the root stem: the branch drawn to the left of the root.

        Its length is ``style.root_length``, expressed in the same units as the
        branch lengths, so it grows with the horizontal stretch exactly like
        every other branch and stays consistent with the scale bar.
        """
        if self.style.root_length <= 0.0 or self.tree is None:
            return
        root = self.tree.root
        if root is None or self.layout.mode == RADIAL:
            return
        length_px = self.style.root_length * self._x_scale
        if length_px <= 0.0:
            return
        p = self.node_pos(root)
        path = QPainterPath()
        path.moveTo(p.x() - length_px, p.y())
        path.lineTo(p.x(), p.y())
        # 0.12: the root stem is a branch too. Making it a real BranchItem
        # lets hover / selection emphasis behave exactly like every other
        # branch instead of being a plain line that ignores the mouse.
        item = BranchItem(root, path)
        item.set_style(self.style.branch_color, self.style.branch_width)
        item.setZValue(1)
        self.scene.addItem(item)
        self.root_stem_item = item
        self.node_to_branch[root] = item
        self.branch_item_to_node[item] = root

    def _radial_branch_path(self, parent, child):
        """Curved radial branch: a radial segment + a circular arc."""
        p = self.node_pos(parent)
        c = self.node_pos(child)
        cx, cy = self._center.x(), self._center.y()
        vpx, vpy = p.x() - cx, p.y() - cy
        vcx, vcy = c.x() - cx, c.y() - cy
        r_p = math.hypot(vpx, vpy)
        r_c = math.hypot(vcx, vcy)
        th_p = math.atan2(vpy, vpx)
        th_c = math.atan2(vcy, vcx)

        path = QPainterPath()
        path.moveTo(p)
        if r_p < 1e-6:
            # parent is the root (at center): radiate straight to the child
            path.lineTo(c)
            return path

        # radial segment outward to the child's radius at the parent's angle
        path.lineTo(cx + r_c * math.cos(th_p), cy + r_c * math.sin(th_p))

        # circular arc from parent angle to child angle at the child's radius
        delta = (th_c - th_p + math.pi) % (2.0 * math.pi) - math.pi
        steps = max(2, int(abs(delta) / (math.pi / 24.0)) + 1)
        for i in range(1, steps + 1):
            a = th_p + delta * i / steps
            path.lineTo(cx + r_c * math.cos(a), cy + r_c * math.sin(a))
        return path

    # -- collapsed clades ---------------------------------------------------
    # "Collapse / expand — collapse clades to triangles with configurable
    # height and labels": the clade is replaced by a triangle whose apex is the
    # clade's own node, whose base sits at the depth of its deepest tip, and
    # whose vertical height is ``style.collapse_height`` tip spacings (0 =
    # automatic: the span of the tips it replaces).
    def collapse_tip_x(self, node):
        """Scene x of the deepest tip inside this clade."""
        deepest = max(n.x for n in node.iter_nodes())
        return self._ox + deepest * self._x_scale

    def collapse_triangle_polygon(self, node, min_width=8.0):
        apex = self.node_pos(node)
        base_x = max(self.collapse_tip_x(node), apex.x() + min_width)
        half = max(self.layout.rows_for(node), 1.0) * self._y_scale / 2.0
        return QPolygonF([
            QPointF(apex.x(), apex.y()),
            QPointF(base_x, apex.y() - half),
            QPointF(base_x, apex.y() + half),
        ])

    def collapse_label_text(self, node):
        """Text printed next to a collapsed clade's triangle."""
        if node.collapse_label:
            return str(node.collapse_label)
        return self.display_name(node)

    def _add_collapsed_triangle(self, node):
        if node is None or node.is_leaf or not node.collapsed:
            return
        if self.tree is None or self.tree.root is None:
            return
        if self.layout.mode == RADIAL:
            # Triangles belong to the horizontal layouts. In the radial layout
            # the collapsed clade already behaves as one terminal unit, so it
            # simply becomes a single branch reaching the outer circle.
            return
        item = CollapseTriangleItem(
            node,
            self.collapse_triangle_polygon(node),
            fill=node.style.get("collapse_fill", self.style.collapse_fill_color),
            outline=self.style.branch_color_for(node),
            width=self.style.branch_width_for(node),
        )
        self.scene.addItem(item)
        self.node_to_collapse[node] = item
        self.collapse_item_to_node[item] = node

    def _add_collapse_label(self, node):
        """Label of a collapsed clade (drawn where its tips would have been)."""
        if not self.style.show_leaf_labels:
            return
        text = self.collapse_label_text(node)
        if not text:
            return
        item = self.scene.addText(text, self._label_font(
            self.style.label_font_size, self.style.label_bold,
            self.style.label_italic))
        self._apply_label_spacing(item)
        item.setDefaultTextColor(QColor(self.style.label_color_for(node)))
        item.setZValue(3)
        item.setFlag(item.GraphicsItemFlag.ItemIsSelectable, True)
        height = item.boundingRect().height()
        if self.layout.mode == RADIAL:
            item.setPos(self.node_pos(node) + self._radial_label_offset(node))
        else:
            tri = self.node_to_collapse.get(node)
            if tri is None:
                pos = self.node_pos(node)
                item.setPos(pos.x() + 6.0, pos.y() - height / 2.0)
            else:
                box = tri.triangle.boundingRect()
                item.setPos(box.right() + 6.0,
                            box.center().y() - height / 2.0)
        self.text_item_to_node[item] = node
        self.node_to_text.setdefault(node, []).append(item)

    def _add_marker(self, node):
        if not self.style.show_node_markers:
            return
        # Only internal nodes (branching points, including the root but not
        # leaves) carry a marker, per the user's definition of "internal node".
        if not node.is_internal:
            return
        pos = self.node_pos(node)
        marker = NodeMarkerItem(node, self.style.node_size, self.style.node_shape)
        marker.color = QColor(node.style.get("marker_color", self.style.node_color))
        # 0.18: colour the marker by the chosen support metric too (target "node"
        # or "both"). The marker keeps a darker outline for contrast.
        if self._support_coloring_targets("node"):
            sc = self.support_color_for_node(node)
            if sc is not None:
                marker.color = sc
                marker.outline = QColor(sc.darker(150))
        else:
            marker.outline = QColor(self.style.node_outline)
        marker.setPos(pos)
        self.scene.addItem(marker)
        self.node_to_marker[node] = marker
        self.marker_item_to_node[marker] = node

    def _label_font(self, size, bold=False, italic=False):
        font = QFont(self.style.label_font_family)
        font.setPointSizeF(size)
        font.setBold(bold)
        font.setItalic(italic)
        return font

    def _apply_label_spacing(self, item):
        """Apply the label character spacing to the whole text item (0.11).

        A character format on the document works for BOTH plain tip labels and
        the rich-text labels produced by a synced annotation table; setting it
        on the item's QFont alone would be overridden by the HTML char formats.
        ``AbsoluteSpacing`` adds a fixed number of scene pixels between glyphs,
        so the effect stays proportional to the label font at any zoom.
        """
        spacing = float(getattr(self.style, "label_letter_spacing", 0.0) or 0.0)
        if abs(spacing) < 1e-6:
            return
        fmt = QTextCharFormat()
        fmt.setFontLetterSpacingType(QFont.SpacingType.AbsoluteSpacing)
        fmt.setFontLetterSpacing(spacing)
        cursor = QTextCursor(item.document())
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.mergeCharFormat(fmt)

    def _add_leaf_label(self, node):
        if not self.style.show_leaf_labels:
            return
        name = self.display_name(node)
        font = self._label_font(
            self.style.label_font_size, self.style.label_bold,
            self.style.label_italic)
        item = self.scene.addText(name, font)
        item.setDefaultTextColor(QColor(self.style.label_color_for(node)))
        runs = self._label_runs(node)
        if runs is not None:
            # The sheet supplies its own emphasis (bold / italic / colour);
            # everything else — size included — still comes from the style.
            self._apply_annotation_runs(
                item, runs, self.style.label_color_for(node))
        # After the document is set, so spacing also covers every rich-text run.
        self._apply_label_spacing(item)
        item.setZValue(3)
        item.setFlag(item.GraphicsItemFlag.ItemIsSelectable, True)
        pos = self.node_pos(node)
        if self.layout.mode == RADIAL:
            offset = self._radial_label_offset(node)
        else:
            # Vertically center the label on the tip so it sits flush with
            # the terminal branch (matching FigTree's tip-label alignment).
            offset = QPointF(6.0, -item.boundingRect().height() / 2.0)
        item.setPos(pos + offset)
        self.text_item_to_node[item] = node
        self.node_to_text.setdefault(node, []).append(item)

    def _radial_label_offset(self, node):
        dx, dy = node.x, node.y
        length = math.hypot(dx, dy)
        if length < 1e-6:
            return QPointF(6, 0)
        return QPointF(dx / length * 6.0, dy / length * 6.0)

    # -- label formatting taken from the spreadsheet (1.6) -----------------
    def _label_runs(self, node):
        """``[(text, fmt)]`` from the annotation table, or ``None``."""
        if self.annotations is None:
            return None
        getter = getattr(self.annotations, "runs_for", None)
        if getter is None:
            return None
        if not getattr(self.annotations, "sync_format", True):
            return None
        return getter(node.name)

    @staticmethod
    def _escape_html(text):
        return (str(text).replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;"))

    @staticmethod
    def _normalize_annotation_text(text):
        """Collapse runs of whitespace in a spreadsheet cell to one space.

        0.56: Excel cells often contain tabs, line breaks or several spaces
        between words.  Qt's rich-text engine preserves them, so a 300-dpi
        export (scaled ~3.1x) showed visibly uneven gaps between words that
        looked fine on screen.  Folding every whitespace run to a single
        ordinary space makes the on-screen and exported label identical.
        Leading/trailing spaces are KEPT — they are the (user-editable)
        column separator, e.g. ``" | "``.
        """
        import re
        return re.sub(r"\s+", " ", str(text))

    def _label_html(self, runs, base_color):
        """HTML mirror of one table-synced label (kept for introspection).

        0.58: spaces are ordinary spaces, never ``&nbsp;``.  Every run spells
        out font-family / size / weight / style / colour explicitly, so no
        paint engine has to infer an inherited value.  The live label itself
        is built from :class:`QTextCharFormat` objects (see
        :meth:`_apply_annotation_runs`) — this HTML is only a readable
        representation used by tests and debuggers.
        """
        family = str(getattr(self.style, "label_font_family", "Sans Serif"))
        size = float(getattr(self.style, "label_font_size", 9.0) or 9.0)
        base_bold = bool(self.style.label_bold)
        base_italic = bool(self.style.label_italic)
        base_attrs = [
            "font-family:'%s'" % family.replace("'", ""),
            "font-size:%gpt" % size,
            "font-weight:%s" % ("600" if base_bold else "400"),
            "font-style:%s" % ("italic" if base_italic else "normal"),
        ]
        pieces = []
        for text, fmt in runs:
            if not text:
                continue
            fmt = fmt or {}
            clean = self._normalize_annotation_text(text)
            if not clean:
                continue
            bold = bool(self.style.label_bold or fmt.get("bold"))
            italic = bool(self.style.label_italic or fmt.get("italic"))
            color = fmt.get("color") or base_color
            attrs = list(base_attrs)
            attrs[2] = "font-weight:%s" % ("600" if bold else "400")
            attrs[3] = "font-style:%s" % ("italic" if italic else "normal")
            if color:
                attrs.append("color:" + str(color))
            body = self._escape_html(clean)
            pieces.append('<span style="%s">%s</span>' % (
                ";".join(attrs), body))
        head = ";".join(base_attrs)
        if base_color:
            head += ";color:%s" % base_color
        return '<span style="%s">%s</span>' % (head, "".join(pieces))

    def _apply_annotation_runs(self, item, runs, base_color):
        """Populate a label with an explicit QTextCharFormat per run.

        0.58: the HTML route had two export-only failures.  ``&nbsp;`` made
        QSvgGenerator lay out each span with a huge gap, and QPdfEngine kept
        the italic flag of an earlier span when a later span omitted
        ``font-style``.  Building the document with concrete char formats
        puts family / size / weight / style / colour on every glyph, so
        screen, PNG, SVG and PDF share one unambiguous layout.
        """
        font = self._label_font(self.style.label_font_size,
                                self.style.label_bold,
                                self.style.label_italic)
        doc = QTextDocument()
        doc.setDocumentMargin(0)
        doc.setDefaultFont(font)
        cursor = QTextCursor(doc)
        cursor.beginEditBlock()
        for text, fmt in runs:
            clean = self._normalize_annotation_text(text)
            if not clean:
                continue
            sheet = fmt or {}
            bold = bool(self.style.label_bold or sheet.get("bold"))
            italic = bool(self.style.label_italic or sheet.get("italic"))
            run_font = QFont(font)
            run_font.setBold(bold)
            run_font.setItalic(italic)
            char = QTextCharFormat()
            char.setFont(run_font)
            char.setFontWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
            char.setFontItalic(italic)
            color = sheet.get("color") or base_color
            if color:
                char.setForeground(QColor(color))
            cursor.insertText(clean, char)
        cursor.endEditBlock()
        item.setDocument(doc)
        # 0.59: remember the run specification on the item so the SVG/PDF
        # exporter can "flatten" a rich label into single-format text items
        # (see exporter._flatten_rich_labels).  QPdfEngine / QSvgGenerator
        # can inherit italic or widen separator spaces across char-format
        # runs on some Qt builds; single-format items have no run boundary
        # and are therefore immune.  Kept off the screen path (screen uses
        # the document above), so on-screen appearance is unchanged.
        try:
            item._phyloclear_runs = list(runs)
            item._phyloclear_base_color = base_color
            # 0.60: the exporter needs the *base* font (family, size, bold and
            # italic from the panel) as well: 0.59 only read the item font and
            # sheet flags, so a panel-level bold/italic was lost in PDF/SVG.
            item._phyloclear_base_font = QFont(font)
        except (AttributeError, TypeError):
            pass

    def _make_value_click_through(self, item, node):
        """Support / branch-length numbers are labels, not widgets (2.0).

        Left-clicking one of these numbers used to make it disappear: Qt
        repainted only the dirty rectangle of a text item that was still in
        the mouse/selection machinery. Make the number ignore mouse events,
        disable the extended-style-option clipping, and register it so a
        click still selects the branch the number belongs to.
        """
        item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
        item.setFlag(
            QGraphicsItem.GraphicsItemFlag.ItemUsesExtendedStyleOption, False)
        item.setAcceptedMouseButtons(Qt.MouseButtons(Qt.MouseButton.NoButton))
        self.text_item_to_node[item] = node

    def _add_support_label(self, node):
        if not self.style.show_support:
            return
        text = self._support_text(node)
        if not text:
            return
        item = self.scene.addText(text, self._label_font(self.style.support_font_size))
        item.setDefaultTextColor(QColor(self.style.support_color))
        item.setZValue(3)
        self._make_value_click_through(item, node)
        pos = self.node_pos(node)
        box = item.boundingRect()
        above = (
            self.layout.mode != RADIAL
            and not node.is_root
            and getattr(self.style, "support_position", "above_branch")
            == "above_branch"
        )
        if above:
            # 1.9: the value belongs ABOVE the horizontal branch that leads
            # into this branching point, right-aligned to the point itself.
            # That is exactly the red box in the user's sketch. A couple of
            # pixels of clearance keep it off the branch line and the vertical
            # connector. The root has no incoming branch, so it keeps the old
            # placement below the node.
            offset = QPointF(-box.width() - 4.0, -box.height() - 2.0)
        else:
            offset = QPointF(
                -self.style.support_font_size * len(text) * 0.28, 4.0)
        item.setPos(pos + offset)
        item.setToolTip(text)

    def _support_text(self, node):
        """Compose the label from the support metrics the user selected.

        * QuartetScores: "original" (the number in front of the colon) plus
          qp-ic / lq-ic / eqp-ic from the square-bracket comment.
        * IQ-TREE: s1 / s2 are the two numbers around the "/".
        * A plain tree keeps behaving exactly as before.
        Several metrics are joined with "/" as in the original files.
        """
        fields = getattr(self.style, "support_fields", None)
        metrics = getattr(node, "support_metrics", None) or {}
        if fields is not None:
            # Metrics actually present on this node and selected for display.
            present = [key for key in fields if key in metrics]
            parts = []
            show_names = bool(getattr(self.style, "support_show_names", False))
            hide_enabled = bool(getattr(self.style,
                                        "support_hide_below_enabled", False))
            thresholds = getattr(self.style, "support_hide_thresholds", None) or {}
            # 0.09: the name shown with each value comes from the metric's
            # (user-editable) label on the tree — i.e. exactly the text in the
            # panel's "Support Values" chooser — falling back to the short code.
            field_labels = {k: lbl for k, lbl in (
                getattr(self.tree, "support_fields", None) or [])}
            multi = len(present) >= 2
            # 0.56: track whether at least one REAL value survived the
            # threshold.  Previously every hidden metric appended a "-"
            # placeholder (to keep multi-metric columns aligned), so a node
            # whose metrics were ALL below threshold rendered "-/-" instead
            # of no label at all.  When nothing survives, return "" so
            # _add_support_label() skips the node entirely.
            shown_any = False
            hidden_any = False          # 0.61: a metric was hidden by threshold
            star_shown = False         # 0.61: an imported metric is "*" (topology differs)
            for key in present:
                if hide_enabled and key in thresholds:
                    thr = thresholds[key]
                    if thr is not None:
                        num = self._support_value_as_float(metrics[key])
                        if num is not None and num < thr:
                            # Below the per-metric threshold.
                            # With two or more metrics shown, keep the slot as
                            # "-" so the remaining metrics stay aligned; with a
                            # single metric, simply omit it (no dash).
                            hidden_any = True
                            if multi:
                                parts.append("-")
                            continue
                value = self._format_support(metrics[key])
                if value == "*":
                    star_shown = True
                if show_names:
                    name = field_labels.get(
                        key, _SUPPORT_SHORT_NAMES.get(key, key.upper()))
                    value = "%s=%s" % (name, value)
                parts.append(value)
                shown_any = True
            if hide_enabled and not shown_any:
                return ""
            # 0.61: a node that is BOTH below a user threshold ("-") and
            # topology-different in the imported tree ("*") carries no usable
            # support at all — hide the whole label instead of drawing "-/*".
            # A lone "*" (no threshold-hidden metric) is still shown, as is a
            # real numeric value next to a "*".
            if hide_enabled and hidden_any and star_shown:
                return ""
            return "/".join(parts)
        # Not configured (e.g. a renderer used stand-alone): old behaviour.
        if node.support is None:
            return ""
        return self._format_support(node.support)

    def _format_support(self, value):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            d = max(0, int(getattr(self.style, "support_decimals", 6)))
            text = "%.*f" % (d, value)
            if "." in text:
                text = text.rstrip("0").rstrip(".")
            return text or "0"
        return str(value)

    def _support_value_as_float(self, value):
        """Best-effort conversion of a support metric to a float.

        Returns ``None`` when the value is not numeric, so a non-numeric
        support value is always kept and never hidden by the threshold.
        """
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            return float(value)
        try:
            return float(str(value).strip())
        except (ValueError, TypeError):
            return None

    def _add_branch_length_labels(self, node):
        if not self.style.show_branch_lengths:
            return
        for child in node.children:
            if child.branch_length is None:
                continue
            p1 = self.node_pos(node)
            p2 = self.node_pos(child)
            if self.layout.mode == RADIAL:
                # place at the midpoint of the branch (a radial segment/arc)
                mid = QPointF((p1.x() + p2.x()) / 2, (p1.y() + p2.y()) / 2)
            else:
                # rectangular/cladogram: the horizontal (length-carrying)
                # segment now runs at the child's y, so place the label on it.
                mid = QPointF((p1.x() + p2.x()) / 2, p2.y() - 4.0)
            text = f"{child.branch_length:.4g}"
            item = self.scene.addText(text, self._label_font(self.style.branch_length_font_size))
            item.setDefaultTextColor(QColor(self.style.branch_length_color))
            item.setZValue(3)
            self._make_value_click_through(item, child)
            item.setPos(mid)

    def _add_annotation_item(self, node):
        text = node.annotations.get("annotation", "")
        item = AnnotationTextItem(node, text)
        item.setFont(self._label_font(self.style.label_font_size, italic=True))
        item.setBrush(QColor(node.style.get("annotation_color", "#e67e22")))
        pos = self.node_pos(node)
        item.setPos(pos + QPointF(0.0, -self.style.label_font_size * 1.5))
        self.scene.addItem(item)
        self.node_to_annotation[node] = item

    # -- scale bar ---------------------------------------------------------
    def _has_branch_lengths(self):
        for node in self.tree.nodes:
            if not node.is_root and node.branch_length is not None:
                return True
        return False

    def _max_root_to_tip(self):
        def rec(node, acc):
            if node.is_leaf:
                return acc
            best = 0.0
            for c in node.children:
                bl = c.branch_length if c.branch_length else 0.0
                best = max(best, rec(c, acc + bl))
            return best

        return rec(self.tree.root, 0.0)

    # -- 0.52 BioGeoBEARS ancestral-area pies -------------------------------
    def _biogeo_result(self):
        """Rebuild a BiogeoResult from the style payload (JSON-safe dict)."""
        data = getattr(self.style, "biogeo_data", None)
        if not data:
            return None
        try:
            from ..biogeo import BiogeoResult, restore_nan
            result = BiogeoResult.from_dict(data)
        except Exception:
            return None
        if result is None:
            return None
        # from_dict stores -1 sentinels for NaN; restore them.
        for model in result.models.values():
            model.area_probs = restore_nan(model.area_probs)
            model.state_probs = restore_nan(model.state_probs)
            if model.area_probs_bottom is not None:
                model.area_probs_bottom = restore_nan(model.area_probs_bottom)
        # Honour the active model chosen in the panel.
        active = getattr(self.style, "biogeo_active_model", "") or ""
        if active and active in result.models:
            result.active_model = active
        # Honour user edits of area names / colours stored on the style.
        names = getattr(self.style, "biogeo_area_names", None)
        colors = getattr(self.style, "biogeo_area_colors", None)
        if isinstance(names, list) and names:
            result.area_names = list(names)
        if isinstance(colors, list) and colors:
            result.area_colors = list(colors)
        result.ensure_area_lists()
        return result

    def _add_biogeo(self):
        """Draw area pies, the Ma time axis and the area legend (0.52)."""
        if not getattr(self.style, "biogeo_enabled", False):
            return
        result = self._biogeo_result()
        if result is None or self.tree is None:
            return
        model = result.current()
        if model is None:
            return
        # Radial layout has no meaningful left-to-right time axis / pie anchor;
        # keep pies but skip the axis there.
        n_areas = result.n_areas
        colors = result.area_colors
        names = result.area_names
        diameter = float(getattr(self.style, "biogeo_pie_size", 16.0))
        show_pct = bool(getattr(self.style, "biogeo_show_percent", True))
        drop_root = bool(getattr(self.style, "biogeo_drop_root_pie", True))

        from ..biogeo import map_rows_to_nodes
        n_tips = sum(1 for n in self.tree.root.iter_nodes("preorder")
                     if n.is_leaf)
        row_map = map_rows_to_nodes(self.tree, n_tips)

        max_depth = self._max_root_to_tip() or 0.0
        for row, node in enumerate(row_map):
            if node is None or not self._visible(node):
                continue
            if row >= model.area_probs.shape[0]:
                continue
            vals = model.area_probs[row]
            if vals is None or len(vals) == 0:
                continue
            try:
                finite = [0.0 if (v is None or not math.isfinite(float(v)))
                          else float(v) for v in vals]
            except (TypeError, ValueError):
                continue
            total = sum(finite)
            if total <= 1e-9:
                continue
            # BioGeoBEARS prints the probability of the most probable STATE
            # (e.g. 96%), not the area marginal. Use the raw state matrix for
            # that number, and show it only when reconstruction is uncertain
            # (< ~99.9%) so confident nodes stay clean like the reference and
            # dense 64-tip trees do not bury the branches in label boxes.
            pct = None
            if show_pct and row < model.state_probs.shape[0]:
                sp = model.state_probs[row]
                try:
                    top_state = max(0.0 if (v is None or not math.isfinite(float(v)))
                                    else float(v) for v in sp)
                except (TypeError, ValueError):
                    top_state = 0.0
                if 0.0 < top_state < 0.999:
                    pct = 100.0 * top_state
            pos = self.node_pos(node)
            pie = PieChartItem(finite, colors, diameter=diameter,
                               show_percent=show_pct, percent=pct)
            pie.setPos(pos.x() - diameter / 2.0, pos.y() - diameter / 2.0)
            self.scene.addItem(pie)

            # Root-side pie: when the user turns off "hide root-side pie",
            # draw the branch-bottom pie too, offset toward the parent along
            # the incoming branch.  The root has no bottom (NaN) so it is
            # skipped.
            if not drop_root and model.area_probs_bottom is not None \
                    and row < model.area_probs_bottom.shape[0]:
                bvals = model.area_probs_bottom[row]
                if bvals is not None and len(bvals) > 0:
                    try:
                        bfinite = [0.0 if (v is None or not math.isfinite(float(v)))
                                   else float(v) for v in bvals]
                    except (TypeError, ValueError):
                        bfinite = []
                    if sum(bfinite) > 1e-9:
                        bpie = PieChartItem(
                            bfinite, colors, diameter=diameter,
                            show_percent=False)
                        # place to the left of the node (toward the root)
                        bpie.setPos(
                            pos.x() - diameter * 1.5,
                            pos.y() - diameter / 2.0)
                        self.scene.addItem(bpie)

        if (self.layout.mode != RADIAL
                and getattr(self.style, "biogeo_show_time_axis", True)):
            self._add_biogeo_time_axis(max_depth)
        if getattr(self.style, "biogeo_legend_enabled", True):
            self._add_biogeo_legend(names, colors)

    def _add_biogeo_time_axis(self, max_depth):
        """Horizontal Ma axis under the tree, in actual branch-length units."""
        if max_depth <= 0:
            return
        x_start = self._ox
        x_end = self._ox + max_depth * self._x_scale
        y = self._oy + self.layout.height * self._y_scale + 26.0
        # axis line
        line = self.scene.addLine(x_start, y, x_end, y,
                                  QPen(QColor("#5A6B7A"), 0.9))
        line.setZValue(2.0)
        line.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
        line.setAcceptedMouseButtons(Qt.MouseButtons(Qt.MouseButton.NoButton))
        n_ticks = max(2, int(getattr(self.style, "biogeo_time_ticks", 5) or 5))
        font = QFont("Sans Serif", 8)
        for i in range(n_ticks + 1):
            frac = i / float(n_ticks)
            x = x_start + (x_end - x_start) * frac
            age = max_depth * (1.0 - frac)   # root (old) -> 0 at tips
            tick = self.scene.addLine(x, y, x, y + 4.0,
                                      QPen(QColor("#5A6B7A"), 0.9))
            tick.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
            tick.setAcceptedMouseButtons(Qt.MouseButtons(Qt.MouseButton.NoButton))
            label = self.scene.addText("%.1f" % age, font)
            label.setDefaultTextColor(QColor("#2C3E50"))
            label.setPos(x - label.boundingRect().width() / 2.0, y + 5.0)
            label.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
            label.setAcceptedMouseButtons(Qt.MouseButtons(Qt.MouseButton.NoButton))
        unit = self.scene.addText("Ma", font)
        unit.setDefaultTextColor(QColor("#2C3E50"))
        unit.setPos(x_end + 6.0, y - 4.0)
        unit.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
        unit.setAcceptedMouseButtons(Qt.MouseButtons(Qt.MouseButton.NoButton))

    def _add_biogeo_legend(self, names, colors):
        """Area-colour legend, top-left, scaled by biogeo_legend_scale."""
        scale = float(getattr(self.style, "biogeo_legend_scale", 1.0) or 1.0)
        scale = max(0.3, min(4.0, scale))
        group = QGraphicsItemGroup()
        font = QFont("Sans Serif", 9)
        sw = 12.0
        gap = 5.0
        y = 0.0
        for i, name in enumerate(names):
            rect = QGraphicsRectItem(0.0, y, sw, sw)
            rect.setBrush(QBrush(QColor(colors[i] if i < len(colors)
                                        else "#888888")))
            rect.setPen(QPen(QColor("#7A8A99"), 0.5))
            group.addToGroup(rect)
            text = QGraphicsTextItem(str(name))
            text.setFont(font)
            text.setDefaultTextColor(QColor("#2C3E50"))
            text.setPos(sw + gap, y - 2.0)
            group.addToGroup(text)
            y += sw + gap
        group.setScale(scale)
        group.setPos(self._ox, self._oy)
        group.setZValue(5.0)
        self.scene.addItem(group)

    def _scale_bar_wanted(self):
        # The scale bar is independent of the per-branch length numbers:
        # FigTree shows the scale bar even when individual branch lengths
        # are not printed.
        return (
            self.style.show_scale_bar
            and self._has_branch_lengths()
            and self.layout.mode != RADIAL
        )

    def _scale_bar_length(self):
        """Length in branch-length units; ``None`` when it cannot be drawn.

        A value typed in the panel wins; 0 (the default) keeps the old
        "nicest round number below the longest root-to-tip path" behaviour.
        """
        manual = float(getattr(self.style, "scale_bar_length", 0.0) or 0.0)
        if manual > 0.0:
            return manual, True
        value = _nice_scale(self._max_root_to_tip())
        return (None if value is None else value), False

    def _add_scale_bar(self):
        if not self._scale_bar_wanted():
            return
        value, manual = self._scale_bar_length()
        if value is None or value <= 0.0:
            return
        # px_per_unit is the horizontal scale for both rectangular and
        # cladogram layouts (it already contains the horizontal stretch), so
        # the bar grows with the branches as the user stretches the tree.
        length_px = value * self._x_scale
        minimum = 1.0 if manual else 20.0
        if length_px < minimum:
            return

        # Default position: horizontally centred, just below the tree.
        y = self._oy + self.layout.height * self._y_scale + 22.0
        x = (self.scene_rect.width() - length_px) / 2.0
        base = QPointF(x, y)

        # Children use coordinates relative to the group origin; the group
        # itself is placed (and dragged) in scene coordinates.
        path = QPainterPath()
        path.moveTo(0.0, 0.0)
        path.lineTo(length_px, 0.0)
        path.moveTo(0.0, -3.0)
        path.lineTo(0.0, 3.0)
        path.moveTo(length_px, -3.0)
        path.lineTo(length_px, 3.0)
        bar = QGraphicsPathItem(path)
        pen = QPen(QColor(self.style.branch_length_color))
        pen.setWidthF(self.style.scale_bar_line_width)
        bar.setPen(pen)
        bar.setZValue(4)
        self.scene.addItem(bar)

        text = "%.4g" % value
        label = self.scene.addText(
            text, self._label_font(self.style.scale_bar_font_size)
        )
        label.setDefaultTextColor(QColor(self.style.branch_length_color))
        label.setZValue(4)
        label.setPos(length_px / 2.0 - label.boundingRect().width() / 2.0,
                     4.0)

        offset = (float(getattr(self.style, "scale_bar_offset_x", 0.0) or 0.0),
                  float(getattr(self.style, "scale_bar_offset_y", 0.0) or 0.0))
        self.scale_bar_item = ScaleBarItem(
            bar, label, base, offset=offset,
            on_moved=self._on_scale_bar_moved)
        self.scale_bar_item.setToolTip(
            "Drag to move the scale bar")
        self.scene.addItem(self.scale_bar_item)

    def _on_scale_bar_moved(self, dx, dy):
        """Keep the dragged position across later rebuilds and exports."""
        self.style.scale_bar_offset_x = dx
        self.style.scale_bar_offset_y = dy
        if self.on_scale_bar_moved is not None:
            self.on_scale_bar_moved(dx, dy)

    # -- support-value colouring (0.18) -------------------------------------
    def _first_support_metric(self):
        """First support metric available on the tree (auto-metric fallback)."""
        fields = getattr(self.tree, "support_fields", None) if self.tree else None
        if fields:
            for key, _lbl in fields:
                return key
        if self.tree is not None:
            for node in self.tree.nodes:
                metrics = getattr(node, "support_metrics", None) or {}
                if metrics:
                    return next(iter(metrics))
        return None

    def _support_coloring_targets(self, which):
        if not getattr(self.style, "support_color_enabled", False):
            return False
        target = getattr(self.style, "support_color_target", "branch") or "branch"
        return target in (which, "both")

    def _compute_support_color_range(self):
        """Cache the (min, max) of the chosen metric across all nodes."""
        self._support_color_range = (None, None)
        if not (self._support_coloring_targets("branch")
                or self._support_coloring_targets("node")):
            return
        metric = getattr(self.style, "support_color_metric", None)
        if not metric:
            metric = self._first_support_metric()
        if not metric or self.tree is None:
            return
        vals = []
        for node in self.tree.nodes:
            metrics = getattr(node, "support_metrics", None) or {}
            if metric in metrics:
                v = self._support_value_as_float(metrics[metric])
                if v is not None:
                    vals.append(v)
        if not vals:
            return
        auto_lo = getattr(self.style, "support_color_min", None)
        auto_hi = getattr(self.style, "support_color_max", None)
        name = getattr(self.style, "support_color_map", None)
        # 0.36: theta's upper bound is no longer hard-locked to 0.2 -- theta
        # values can reach 1.  It follows the data (auto range) or the user's
        # Range max; lower bound stays 0.  The segmented theta_normalize()
        # mapping keeps the 0.1 ILS jump pinned at t=0.5 for any upper bound.
        if name == "theta":
            lo, hi = theta_domain(max(vals), manual_max=auto_hi)
        elif name == "eqp-ic":
            # 0.38: EQP-IC is no longer fixed to [-1, 1].  Its signed domain
            # follows the data (auto) or the user's Range min/max, rounded
            # outward to one decimal, while always bracketing 0 and 0.1.
            lo, hi = eqpic_domain(min(vals), max(vals),
                                  manual_min=auto_lo, manual_max=auto_hi)
        else:
            forced = fixed_domain_for(name)
            if forced is not None:
                lo, hi = float(forced[0]), float(forced[1])
            else:
                lo = float(auto_lo) if auto_lo is not None else min(vals)
                hi = float(auto_hi) if auto_hi is not None else max(vals)
        self._support_color_range = (lo, hi)

    def _custom_color_stops(self):
        """Gradient stops for the 0.48 user-defined boundary colours."""
        return custom_gradient_stops(
            getattr(self.style, "support_color_custom_segments", 3),
            getattr(self.style, "support_color_custom_colors", None))

    def _no_data_rgb(self, name):
        """Colour for branches with no metric value (0.47 panel override)."""
        override = getattr(self.style, "support_color_no_data", None)
        if override:
            color = QColor(override)
            if color.isValid():
                return (color.red(), color.green(), color.blue())
        return missing_color_for(name)

    def support_color_for_node(self, node):
        """QColor for ``node``'s value of the chosen metric, or None.

        ``None`` means "use the default colour" — colouring is off or the node
        has no value for the metric (so it is never dropped from the drawing).
        """
        if not getattr(self.style, "support_color_enabled", False):
            return None
        metric = getattr(self.style, "support_color_metric", None)
        if not metric:
            metric = self._first_support_metric()
        if not metric:
            return None
        name = getattr(self.style, "support_color_map", "viridis") or "viridis"
        missing = self._no_data_rgb(name)   # 0.32 grey / 0.47 panel override
        metrics = getattr(node, "support_metrics", None) or {}
        if metric not in metrics:
            return QColor(*missing) if missing is not None else None
        val = self._support_value_as_float(metrics[metric])
        # 0.33: a non-finite value (nan/inf, e.g. theta undefined on a
        # zero-length coalescent branch) is "no data" too -> grey, never a
        # stray clamped extreme colour that could look black.
        if val is None or not math.isfinite(val):
            return QColor(*missing) if missing is not None else None
        lo, hi = self._support_color_range
        if lo is None or hi is None:
            return QColor(*missing) if missing is not None else None
        if name == "theta":
            # 0.36: piecewise mapping keeps theta=0.1 at the t=0.5 hard jump
            # while the upper half stretches to the (data/user-driven) max.
            t = theta_normalize(val, hi)
        elif name == "eqp-ic":
            # 0.38: piecewise mapping pins the two hard jumps on 0 (t=0.5)
            # and 0.1 (t=0.55) while each of the three segments stretches to
            # the data/user-driven domain.
            t = eqpic_normalize(val, lo, hi)
        else:
            t = 0.5 if hi <= lo else (val - lo) / (hi - lo)
        t = max(0.0, min(1.0, t))
        r, g, b = color_for(t, name, self._custom_color_stops()
                            if name == "custom" else None)
        return QColor(r, g, b)

    def _add_colorbar(self):
        """Draw the draggable colour legend when support colouring is on."""
        if not getattr(self.style, "support_color_enabled", False):
            return
        if not getattr(self.style, "support_legend_enabled", True):
            return
        metric = getattr(self.style, "support_color_metric", None)
        if not metric:
            metric = self._first_support_metric()
        if not metric:
            return
        self._compute_support_color_range()
        lo, hi = self._support_color_range
        if lo is None or hi is None:
            return
        name = getattr(self.style, "support_color_map", "viridis") or "viridis"
        # 0.37: theta's bar is drawn LINEARLY in value, so its gradient stops
        # are remapped (0.1 lands at x=0.1/upper, not the visual midpoint).
        # 0.38: EQP-IC likewise -- three segments proportional to value spans.
        if name == "theta":
            stops = theta_bar_stops(hi)
        elif name == "eqp-ic":
            stops = eqpic_bar_stops(lo, hi)
        else:
            stops = (self._custom_color_stops() if name == "custom"
                     else color_stops(name))
        # Metric display label (from the tree's support_fields, else the key).
        label = metric
        for key, lbl in (getattr(self.tree, "support_fields", None) or []):
            if key == metric:
                label = lbl
                break
        offset = (float(getattr(self.style, "support_legend_offset_x", 0.0) or 0.0),
                  float(getattr(self.style, "support_legend_offset_y", 0.0) or 0.0))
        # 0.29: the dedicated theta scheme marks its 0.1 ILS threshold with a
        # thin line on the legend (the colour itself already jumps).
        # 0.33: the separate "0.1" label ABOVE the bar is removed (it
        # duplicated the 0.1 tick below and was visually redundant); the thin
        # marker line is kept so the break is still unambiguous.
        # 0.35: EQP-IC has TWO breaks (v=0 conflict/support, v=0.1 strong
        # support) -> threshold_t_for returns (0.5, 0.55), drawing two lines.
        # Its bottom ticks are -1 / 0 / 1, so the v=0 line already has the "0"
        # mid tick beneath it; only the v=0.1 line needs an extra top label.
        # 0.36: theta's domain upper now follows the data (e.g. 1); its bottom
        # midpoint tick is overridden to "0.1" (the segmented-mapping cut), so
        # no extra top label is needed there either.
        tt = threshold_t_for(name)
        # 0.37: theta's colour bar is linear in value, so the 0.1 ILS jump
        # (and its bottom tick) sit at x = 0.1/upper instead of the midpoint.
        # 0.38: EQP-IC is linear in value too -- its two threshold lines
        # sit at x=(0-lo)/(hi-lo) and x=(0.1-lo)/(hi-lo).  Its bottom mid tick
        # is "0" at the first boundary; the "0.1" bottom tick marks the second.
        # 0.43/0.44/0.45: v=0 is CONTINUOUS (both sides mid grey since 0.45,
        # warm sand in 0.44, white in 0.43), so its marker is dashed grey
        # (boundary only); v=0.1 is the only colour hard jump and keeps the
        # solid black marker.  (0.42 had both solid when 0 was hard.)
        mid_tick = None
        mid_tick_t = 0.5
        if name == "theta":
            tt = THETA_THRESHOLD / hi
            mid_tick = "0.1"
            mid_tick_t = tt
        elif name == "eqp-ic":
            zero_x = (0.0 - lo) / (hi - lo)
            thr_x = (EQPIC_THRESHOLD - lo) / (hi - lo)
            tt = (zero_x, thr_x)
            mid_tick = "0"
            mid_tick_t = zero_x
        # 0.43/0.44/0.45: v=0 is continuous (dashed grey boundary marker),
        # v=0.1 is the only hard jump (solid black marker).  Other schemes solid.
        thr_label = None
        extra_ticks = None
        line_styles = None
        if name == "eqp-ic":
            extra_ticks = [(thr_x, "0.1", "left")]
            line_styles = [("#777777", True), ("#111111", False)]
        # 0.32: theta (0.35: also EQP-IC) paints no-data branches grey; show a
        # grey swatch on the legend so the colour is self-explanatory.
        miss = self._no_data_rgb(name)
        # 0.33: theta drops the grey frame; 0.35: EQP-IC is a dedicated scheme
        # too and drops it as well (other colormaps keep the original outline).
        show_frame = name not in ("theta", "eqp-ic")
        self.colorbar_item = ColorBarItem(
            stops, lo, hi, label,
            font_size=max(8.0, self.style.support_font_size - 1.0),
            offset=offset, on_moved=self._on_support_legend_moved,
            base_pos=QPointF(8.0, 24.0),
            threshold_t=tt, threshold_label=thr_label,
            missing_color=miss,
            # 0.34: English legend label ("No data") to match the rest of
            # the UI, which is in English; the label is centred on the
            # borderless grey swatch by ColorBarItem.
            missing_label="No data" if miss is not None else None,
            show_frame=show_frame,
            mid_tick_label=mid_tick,   # 0.36 theta: 0.1 cut as bottom tick
            mid_tick_t=mid_tick_t,     # 0.37 theta: 0.1 tick at x=0.1/upper
            extra_tick_labels=extra_ticks,  # 0.40 EQP-IC: 0.1 on tick row
            threshold_line_styles=line_styles)  # 0.43/0.44/0.45: 0 dashed / 0.1 solid
        # 0.50: apply the saved independent legend zoom.  Scaling the group
        # about its top-left (the bar's local origin) keeps the drag anchor
        # and offset maths intact; scene.itemsBoundingRect() sees the scaled
        # size, so Fit/export include the whole legend automatically.
        legend_scale = float(getattr(self.style,
                                     "support_legend_scale", 1.0) or 1.0)
        self.colorbar_item.setScale(max(0.3, min(4.0, legend_scale)))
        self.colorbar_item.setToolTip("Drag to move the legend")
        self.scene.addItem(self.colorbar_item)

    def scale_support_legend(self, scale):
        """0.51: panel-driven legend zoom; persist the factor and return it."""
        if self.colorbar_item is None:
            return None
        scale = max(0.3, min(4.0, float(scale)))
        self.colorbar_item.setScale(scale)
        self.style.support_legend_scale = scale
        return scale

    def _on_support_legend_moved(self, dx, dy):
        """Persist the dragged colorbar position across rebuilds / exports."""
        self.style.support_legend_offset_x = dx
        self.style.support_legend_offset_y = dy
        if self.on_support_legend_moved is not None:
            self.on_support_legend_moved(dx, dy)

    # -- hover / selection helpers -----------------------------------------
    @property
    def hovered_node(self):
        """The node whose branch is currently emphasised (0.12, or None)."""
        return self._hovered_node

    def set_hovered_node(self, node):
        """Emphasise exactly one branch (the one under the pointer).

        Called by :class:`TreeCanvas` on every mouse move with the result of
        the same geometric pick used for clicking.  Both the incoming and the
        outgoing branch are updated, so moving from one branch to a neighbour
        (or off the tree) always restores the previous one.  ``None`` clears
        the emphasis completely.
        """
        if node is self._hovered_node:
            return
        for n in (self._hovered_node, node):
            if n is None:
                continue
            active = (n is node)
            branch = self.node_to_branch.get(n)
            if branch is not None:
                branch.set_hovered(active)
            triangle = self.node_to_collapse.get(n)
            if triangle is not None:
                triangle.set_hovered(active)
        self._hovered_node = node

    def restore_label_appearance(self, item, node):
        """Undo a transient search highlight on a tip label (0.12).

        Plain labels only need their default text colour back.  A table-synced
        label has explicit foreground colours in its char formats (so
        ``setDefaultTextColor`` cannot override them), hence we also rebuild
        the original document and re-apply the character spacing.
        """
        runs = self._label_runs(node)
        if runs is not None:
            self._apply_annotation_runs(
                item, runs, self.style.label_color_for(node))
            self._apply_label_spacing(item)
        item.setDefaultTextColor(QColor(self.style.label_color_for(node)))

    def node_for_item(self, item):
        if isinstance(item, BranchItem):
            return self.branch_item_to_node.get(item)
        if isinstance(item, NodeMarkerItem):
            return self.marker_item_to_node.get(item)
        if isinstance(item, CollapseTriangleItem):
            return self.collapse_item_to_node.get(item)
        if isinstance(item, AnnotationTextItem):
            return item.node
        return self.text_item_to_node.get(item)

    # -- geometric node picking (0.09 / refined in 0.10) --------------------
    @staticmethod
    def _dist_to_segment(p, a, b):
        """Shortest distance from point ``p`` to segment ``a``–``b`` (QPointF)."""
        dx = b.x() - a.x()
        dy = b.y() - a.y()
        seg2 = dx * dx + dy * dy
        if seg2 < 1e-12:
            return math.hypot(p.x() - a.x(), p.y() - a.y())
        t = ((p.x() - a.x()) * dx + (p.y() - a.y()) * dy) / seg2
        t = max(0.0, min(1.0, t))
        cx = a.x() + t * dx
        cy = a.y() + t * dy
        return math.hypot(p.x() - cx, p.y() - cy)

    def pick_tolerance(self, screen_px, zoom):
        """Convert a screen-pixel picking tolerance into scene units (0.10).

        Keeping the tolerance constant in *pixels* makes a click feel the same
        at every zoom level. 0.09 divided a fixed number of pixels by ``_zoom``
        but capped it indirectly through the hit test; on a fitted whole tree
        that left only 2–4 real pixels, far too small for a hand click on a
        hairline branch. Radial branches are approximated by straight segments,
        so they get a slightly wider tolerance.
        """
        z = abs(zoom) or 1.0
        px = float(screen_px) / z
        if self.layout is not None and self.layout.mode == RADIAL:
            return px * 1.4
        return px

    def pick_node(self, scene_pos, tol=10.0):
        """Return the node whose incoming branch (or fork point) is nearest to
        ``scene_pos`` and within ``tol`` scene units.

        Thin internal branches (very short horizontal segments, or vertical
        connectors shared with siblings) are easy to miss with Qt's exact hit
        test, so this geometric pick lets the user click *near* a branch and
        still select it. Returns ``None`` when nothing is close enough.

        0.10: a fork point is shared by the node itself and all of its children
        (their vertical connectors start there), so a plain "nearest segment"
        is ambiguous exactly at a fork. The node point therefore participates
        with a reduced weight (0.5), and remaining ties are broken by the
        node-point distance and then in favour of internal nodes. Unlike a
        separate "fork-point pass", this never steals clicks from the vertical
        connector that leads into the fork.
        """
        tree = self.tree
        if tree is None:
            return None
        nodes = [n for n in (getattr(tree, "nodes", []) or [])
                 if not n.is_root and self._visible(n)]
        radial = (self.layout is not None and self.layout.mode == RADIAL)

        best = None
        best_score = None
        best_dp = None
        best_internal = False
        for node in nodes:
            parent = node.parent
            if parent is None:
                continue
            p1 = self.node_pos(parent)
            p2 = self.node_pos(node)
            if radial:
                d = self._dist_to_segment(scene_pos, p1, p2)
            else:
                # rectangular: a vertical connector (parent.x, parent.y ->
                # child.y) followed by a horizontal segment (child.y).
                mid = QPointF(p1.x(), p2.y())
                d = min(
                    self._dist_to_segment(scene_pos, p1, mid),
                    self._dist_to_segment(scene_pos, mid, p2),
                )
            dp = math.hypot(scene_pos.x() - p2.x(), scene_pos.y() - p2.y())
            score = min(d, dp * 0.5)
            internal = bool(node.is_internal)
            better = (
                best is None or score < best_score - 1e-6
                or (abs(score - best_score) <= 1e-6
                    and (dp < best_dp - 1e-6
                         or (abs(dp - best_dp) <= 1e-6
                             and internal and not best_internal)))
            )
            if better:
                best, best_score, best_dp, best_internal = (
                    node, score, dp, internal)
        if best is not None and best_score <= tol:
            return best
        return None

    def apply_style_to_node(self, node):
        """Refresh a single node's branch/marker color after a style edit."""
        branch = self.node_to_branch.get(node)
        if branch:
            branch.set_style(
                self.style.branch_color_for(node),
                self.style.branch_width_for(node),
            )
        marker = self.node_to_marker.get(node)
        if marker:
            marker.color = QColor(node.style.get("marker_color", self.style.node_color))
            marker.update()
        triangle = self.node_to_collapse.get(node)
        if triangle:
            triangle.set_style(
                node.style.get("collapse_fill", self.style.collapse_fill_color),
                self.style.branch_color_for(node),
                self.style.branch_width_for(node),
            )
