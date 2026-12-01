"""Interactive tree canvas: a QGraphicsView with pan, zoom and drag-drop."""

from PySide6.QtCore import Qt, Signal, QEvent, QPoint, QPointF, QRect, QSize, QRectF
from PySide6.QtGui import QPainter, QColor, QFont, QBrush
from PySide6.QtWidgets import (
    QGraphicsView, QApplication, QGraphicsItem,
    QGraphicsTextItem, QGraphicsSimpleTextItem, QRubberBand,
)

from ..rendering.items import (
    BranchItem, NodeMarkerItem, AnnotationTextItem, CollapseTriangleItem,
)


class TreeCanvas(QGraphicsView):
    """Displays the tree scene with mouse pan, wheel zoom and file drag-drop."""

    nodeSelected = Signal(object)          # Node or None
    fileDropped = Signal(str)              # absolute path
    cropSelected = Signal(QRectF)          # scene-rect of a rubber-band selection
    cropCancelled = Signal()               # crop abandoned (Esc / too-small drag)

    # Zoom limits prevent extreme transforms that freeze or crash the view.
    MIN_ZOOM = 0.05
    MAX_ZOOM = 60.0
    WHEEL_STEP = 1.15

    def __init__(self, renderer, parent=None):
        super().__init__(parent)
        self._renderer = renderer
        self.setScene(renderer.scene)
        # NOTE: avoid SmoothPixmapTransform and CacheBackground — on Windows
        # they can trigger very slow repaints and native crashes when zooming
        # or after fit-to-window (cached background pixmaps get high-quality
        # scaled). Plain antialiasing is safe and fast.
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
        )
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        # 2.0: full repaints. With SmartViewportUpdate a click near a support
        # or branch-length number only repainted a small dirty rectangle and
        # the text item could be left blank until the next interaction.
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setAcceptDrops(True)
        self.setBackgroundBrush(QBrush(QColor("#f7f7f7")))
        # Panning is driven programmatically from the mouse handler (so it can
        # be unbounded), not by the user dragging the bars — hide them. They
        # keep working as the view's scroll position.
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # Keep the drawing at the top-left instead of centring it: with a
        # scrollable area larger than the viewport the mapping "scroll value ->
        # scene coordinate" stays exact, which free panning relies on.
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

        # 0.12: branch hover is decided by geometric picking (just like the
        # click in _select_at), not by Qt's 1-px hit shape. That requires mouse
        # move events with *no* button pressed, so mouse tracking has to be on
        # both the view and its viewport.
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.viewport().installEventFilter(self)
        self._hover_node = None

        self._pressed = False
        self._dragging = False
        # 1.9: a left press on a movable item (the scale bar) belongs to Qt's
        # item-dragging machinery, not to the free-pan gesture.
        self._item_dragging = False
        # Called once when an item drag ends (cheap bounding-box refresh).
        self.on_item_drag_finished = None
        self._press_pos = None
        self._start_h = 0
        self._start_v = 0
        self._zoom = 1.0

        # 0.15: partial-export rubber-band crop. Off by default so normal
        # click-to-select / hover / pan behaviour is untouched.
        self._crop_mode = False
        self._crop_rubber = None
        self._crop_origin = None

        # Faster item lookup for large scenes (helps hover/selection/zoom).
        try:
            renderer.scene.setItemIndexMethod(
                renderer.scene.ItemIndexMethod.BspTreeIndex
            )
        except Exception:  # noqa: BLE001 - non-fatal optimisation
            pass

    # -- mouse: click-to-select vs drag-to-pan -----------------------------
    def _movable_item_at(self, pos):
        """Topmost movable item under ``pos`` (climb through item groups)."""
        item = self.itemAt(pos.toPoint())
        while item is not None:
            if item.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsMovable:
                return item
            item = item.parentItem()
        return None

    # -- hover (0.12: geometric, same picker as clicking) ------------------
    def _hover_root_stem(self, scene_pos, tol):
        """The root stem is a branch too, but it has no node below ``pick_node``."""
        stem = self._renderer.root_stem_item
        if stem is None or self._renderer.tree is None:
            return None
        r = stem.boundingRect()
        a = QPointF(r.left(), r.center().y())
        b = QPointF(r.right(), r.center().y())
        if self._renderer._dist_to_segment(scene_pos, a, b) <= tol:
            return self._renderer.tree.root
        return None

    def _set_hover_node(self, node):
        """Apply one hovered branch; ``None`` removes every emphasis."""
        if node is self._hover_node:
            return
        self._hover_node = node
        self._renderer.set_hovered_node(node)
        if not self._dragging:
            self.viewport().setCursor(
                Qt.CursorShape.PointingHandCursor if node is not None
                else Qt.CursorShape.ArrowCursor)
        self.viewport().update()

    def _update_hover(self, pos):
        """Find the branch under the pointer using the 0.10 geometry picker."""
        node = None
        if self._renderer.tree is not None:
            zoom = abs(self.transform().m11()) or 1.0
            tol = self._renderer.pick_tolerance(10.0, zoom)
            # mapFromScene() yields an integer QPoint, mouse events a QPointF;
            # accept both (mapToScene itself insists on an integer QPoint).
            point = QPoint(int(round(pos.x())), int(round(pos.y())))
            scene_pos = self.mapToScene(point)
            node = self._renderer.pick_node(scene_pos, tol=tol)
            if node is None:
                node = self._hover_root_stem(scene_pos, tol)
        self._set_hover_node(node)

    def clear_hover(self):
        """Drop the emphasis (scene rebuild / tree change / pointer left)."""
        self._hover_node = None
        self._renderer.set_hovered_node(None)
        if not self._dragging:
            self.viewport().setCursor(Qt.CursorShape.ArrowCursor)

    def eventFilter(self, obj, event):
        # QAbstractScrollArea does not forward Leave to the view, so watch the
        # viewport directly: otherwise a branch stays thick after the pointer
        # leaves the canvas.
        if obj is self.viewport() and event.type() == QEvent.Type.Leave:
            self.clear_hover()
        return super().eventFilter(obj, event)

    def mousePressEvent(self, event):
        # 0.15: partial-export crop. While cropping, a left drag draws a
        # rubber-band rectangle; it never pans or selects.
        if self._crop_mode and event.button() == Qt.MouseButton.LeftButton:
            self._crop_origin = event.position().toPoint()
            if self._crop_rubber is None:
                self._crop_rubber = QRubberBand(
                    QRubberBand.Rectangle, self.viewport())
            self._crop_rubber.setGeometry(
                QRect(self._crop_origin, QSize(1, 1)))
            self._crop_rubber.show()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            # 1.9: dragging the scale bar is handled by QGraphicsScene. Every
            # other left press starts the (unbounded) pan gesture as before.
            if self._movable_item_at(event.position()) is not None:
                self.clear_hover()
                self._item_dragging = True
                self._pressed = False
                self._dragging = False
                super().mousePressEvent(event)
                return
            self._pressed = True
            self._dragging = False
            self._press_pos = event.position()
            self._start_h = self.horizontalScrollBar().value()
            self._start_v = self.verticalScrollBar().value()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._crop_mode and self._crop_rubber is not None:
            rect = QRect(self._crop_origin,
                         event.position().toPoint()).normalized()
            self._crop_rubber.setGeometry(rect)
            event.accept()
            return
        if self._item_dragging:
            super().mouseMoveEvent(event)
            return
        if self._pressed:
            delta = event.position() - self._press_pos
            if not self._dragging and delta.manhattanLength() > QApplication.startDragDistance():
                self._dragging = True
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self._dragging:
                self.clear_hover()
                self.pan_by_pixels(delta.x(), delta.y())
                event.accept()
                return
        super().mouseMoveEvent(event)
        self._update_hover(event.position())

    # -- free panning ------------------------------------------------------
    # The tree can be dragged in *any* direction, without the usual limit of
    # "only inside the scene rectangle": whenever the drag reaches the edge of
    # the scrollable area we extend that area, so the drag never stops.
    def pan_by_pixels(self, dx_px, dy_px):
        # QGraphicsView scroll bars are expressed in *viewport pixels*, so a
        # drag of N pixels is a scroll of N units at any zoom level.
        self._pan_to(self._start_h - dx_px, self._start_v - dy_px)

    def _pan_to(self, want_h, want_v):
        self._grow_scene_for(want_h, want_v)
        self.horizontalScrollBar().setValue(int(round(want_h)))
        self.verticalScrollBar().setValue(int(round(want_v)))

    def _content_rect(self):
        rect = getattr(self._renderer, "content_rect", None)
        if rect is None or not rect.isValid():
            rect = self.scene().sceneRect()
        return rect

    def ensure_pan_room(self):
        """Keep at least one screen of free space around the tree.

        Without this the scrollable area equals the tree itself: right after
        "fit to window" the range collapses to 0 and dragging does nothing at
        all, and when zoomed in the drag stops at the tree's bounding box.
        """
        scene = self.scene()
        if scene is None:
            return
        zoom = self._zoom if self._zoom > 1e-6 else 1.0
        vp = self.viewport().size()
        pad_x = max(vp.width() / zoom, 400.0)
        pad_y = max(vp.height() / zoom, 400.0)
        want = self._content_rect().adjusted(-pad_x, -pad_y, pad_x, pad_y)
        rect = scene.sceneRect()
        if not rect.isValid():
            scene.setSceneRect(want)
        elif not rect.contains(want):
            scene.setSceneRect(rect.united(want))

    def _grow_scene_for(self, want_h, want_v):
        """Extend the scrollable area so ``want_h``/``want_v`` stay reachable.

        Growing the scene rect to the left/top does not move the content: the
        scroll range simply widens while the current scroll value is kept.
        """
        scene = self.scene()
        if scene is None:
            return
        h = self.horizontalScrollBar()
        v = self.verticalScrollBar()
        extra_left = max(0.0, h.minimum() - want_h)
        extra_right = max(0.0, want_h - h.maximum())
        extra_top = max(0.0, v.minimum() - want_v)
        extra_bottom = max(0.0, want_v - v.maximum())
        if not (extra_left or extra_right or extra_top or extra_bottom):
            return
        # Add a comfortable margin so a long drag does not have to grow the
        # rect on every single mouse move. The amounts above are viewport
        # pixels (scroll-bar units); the scene rect works in scene units.
        zoom = self._zoom if self._zoom > 1e-6 else 1.0
        room = max(400.0, self.viewport().width())
        pad_px = max(extra_left, extra_right, extra_top, extra_bottom) + room
        pad = pad_px / zoom
        rect = scene.sceneRect()
        scene.setSceneRect(rect.adjusted(
            -extra_left - (pad if extra_left else 0.0),
            -extra_top - (pad if extra_top else 0.0),
            extra_right + (pad if extra_right else 0.0),
            extra_bottom + (pad if extra_bottom else 0.0),
        ))

    def mouseReleaseEvent(self, event):
        if self._crop_mode:
            self._finish_crop()
            event.accept()
            return
        if self._item_dragging and event.button() == Qt.MouseButton.LeftButton:
            self._item_dragging = False
            super().mouseReleaseEvent(event)
            if self.on_item_drag_finished is not None:
                self.on_item_drag_finished()
            self._update_hover(event.position())
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._pressed:
            self._pressed = False
            if self._dragging:
                self.setCursor(Qt.CursorShape.ArrowCursor)
                self._dragging = False
                self._update_hover(event.position())
                event.accept()
                return
            self._dragging = False
            self._select_at(event.position())
            self._update_hover(event.position())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    # -- partial-export crop (0.15) ----------------------------------------
    def begin_crop(self):
        """Enter rubber-band crop mode; the next left-drag picks the region."""
        self.clear_hover()
        self._crop_mode = True
        self._crop_origin = None
        self._pressed = False
        self._dragging = False
        self._item_dragging = False
        self.setCursor(Qt.CursorShape.CrossCursor)

    def end_crop(self):
        """Leave crop mode, discarding any in-progress rubber band."""
        self._crop_mode = False
        self._crop_origin = None
        if self._crop_rubber is not None:
            self._crop_rubber.hide()
            self._crop_rubber.deleteLater()
            self._crop_rubber = None
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def _finish_crop(self):
        """Convert the rubber band to a scene rectangle and report it."""
        rb = self._crop_rubber
        self._crop_rubber = None
        self._crop_mode = False
        rect = None
        if rb is not None:
            geo = rb.geometry()
            rb.hide()
            rb.deleteLater()
            tl = self.mapToScene(geo.topLeft())
            br = self.mapToScene(geo.bottomRight())
            rect = QRectF(tl, br).normalized()
        self.setCursor(Qt.CursorShape.ArrowCursor)
        if rect is None or rect.width() < 2 or rect.height() < 2:
            self.cropCancelled.emit()
        else:
            self.cropSelected.emit(rect)

    def keyPressEvent(self, event):
        # Esc abandons an in-progress crop and returns to normal interaction.
        if self._crop_mode and event.key() == Qt.Key.Key_Escape:
            self.end_crop()
            self.cropCancelled.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def _select_at(self, pos):
        """Select the branch nearest to a click (0.10: geometry first).

        A 1-px-wide branch path is a poor hit target: on deep internal branches
        Qt very often returns a *neighbouring* ``BranchItem`` (or a long text
        item) instead of the one under the cursor, so the click selects the
        wrong clade — which looks exactly like "this branch cannot be selected".
        The 0.09 geometric fallback only ran when Qt returned nothing at all,
        so it could never repair those wrong hits. 0.10 picks by distance to
        the real branch segments first and uses Qt hit-testing only as a
        fallback for non-branch targets. Node markers and collapsed-clade
        triangles keep priority because their clickable area is unambiguous.
        """
        self.scene().clearSelection()
        # Mouse events carry a QPointF; programmatic callers may hand us the
        # integer QPoint returned by mapFromScene().
        point = QPoint(int(round(pos.x())), int(round(pos.y())))
        scene_pos = self.mapToScene(point)
        hits = self.items(point)

        # Classify the exact hits once. Markers / collapse triangles and tip
        # labels are unambiguous click targets and keep priority; everything
        # else (including a neighbouring BranchItem reported by Qt) is decided
        # by geometry.
        exact = None       # NodeMarkerItem / CollapseTriangleItem
        tip_text = None    # a tip label the user clicked directly
        qt_node = None     # first Qt hit, used only as a last resort
        for item in hits:
            n = self._renderer.node_for_item(item)
            if n is None:
                continue
            if qt_node is None:
                qt_node = n
            if isinstance(item, (NodeMarkerItem, CollapseTriangleItem)):
                if exact is None:
                    exact = n
            elif isinstance(item, (QGraphicsTextItem, QGraphicsSimpleTextItem,
                                   AnnotationTextItem)) and n.is_leaf:
                if tip_text is None:
                    tip_text = n

        # Tolerance is defined in screen pixels so clicking feels identical at
        # every zoom level (0.09's 10/_zoom left only 2–4 real pixels on a
        # fitted tree, too small for a hairline branch).
        zoom = abs(self.transform().m11()) or 1.0
        tol = self._renderer.pick_tolerance(14.0, zoom)

        if exact is not None:
            node = exact
        elif tip_text is not None:
            node = tip_text
        else:
            node = self._renderer.pick_node(scene_pos, tol=tol)
            if node is None:
                # No branch nearby: keep the 2.0 behaviour — a support value,
                # branch-length number or annotation still selects its node.
                node = qt_node
        if node is not None:
            # select the matching branch item for visual highlight
            branch = self._renderer.node_to_branch.get(node)
            if branch is not None:
                branch.setSelected(True)
            # a collapsed clade is drawn as a triangle instead of branches
            triangle = self._renderer.node_to_collapse.get(node)
            if triangle is not None:
                triangle.setSelected(True)
        self.nodeSelected.emit(node)
        # Force a complete repaint so no text is left out of a dirty region.
        self.viewport().update()

    # -- zoom --------------------------------------------------------------
    def wheelEvent(self, event):
        # 0.51: legend hover no longer captures the wheel. A plain wheel always
        # scrolls the tree (even over the legend); Ctrl+wheel always zooms the
        # whole tree. Legend zoom remains available in the side panel.
        ctrl = event.modifiers() & Qt.KeyboardModifier.ControlModifier
        # 0.06: a plain wheel scrolls the tree up/down; only Ctrl+wheel zooms.
        # The scroll bars stay in viewport-pixel units even though they are
        # hidden, so moving them directly scrolls the view reliably.
        if ctrl:
            factor = self.WHEEL_STEP if event.angleDelta().y() > 0 else 1.0 / self.WHEEL_STEP
            self._apply_zoom(factor)
            event.accept()
        else:
            vbar = self.verticalScrollBar()
            vbar.setValue(vbar.value() - event.angleDelta().y())
            event.accept()
        # The tree moved under a stationary pointer: recompute the hover.
        try:
            self._update_hover(event.position())
        except (AttributeError, TypeError):
            pass

    def _apply_zoom(self, factor):
        """Zoom by ``factor``, clamped to a safe range to avoid freezes/crashes."""
        new_zoom = self._zoom * factor
        if new_zoom < self.MIN_ZOOM:
            factor = self.MIN_ZOOM / self._zoom
            new_zoom = self.MIN_ZOOM
        elif new_zoom > self.MAX_ZOOM:
            factor = self.MAX_ZOOM / self._zoom
            new_zoom = self.MAX_ZOOM
        if abs(factor - 1.0) < 1e-9:
            return
        self._zoom = new_zoom
        # Widen the scrollable area *before* zooming out, otherwise the scene
        # becomes smaller than the viewport, Qt centres it and the drag jumps.
        self.ensure_pan_room()
        self.scale(factor, factor)

    def zoom_in(self):
        self._apply_zoom(1.25)

    def zoom_out(self):
        self._apply_zoom(0.8)

    def fit_to_window(self):
        # Fit the *tree*, not the (possibly grown) scrollable area: panning
        # extends the scene rect, and fitting that would shrink the tree into
        # the corner every time.
        self.clear_hover()
        rect = self._content_rect()
        # Drop the extra room created by panning, then fit the *tree* (not the
        # grown scrollable area) and re-create the panning room for the new
        # zoom level.
        self.scene().setSceneRect(rect)
        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        self._zoom = self.transform().m11()
        self.ensure_pan_room()

    # -- drag & drop -------------------------------------------------------
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if urls:
            path = urls[0].toLocalFile()
            if path:
                self.fileDropped.emit(path)
                event.acceptProposedAction()
                return
        event.ignore()

    # -- empty-state hint --------------------------------------------------
    def show_empty_hint(self, text):
        # store a hint to draw on the viewport
        self._hint = text
        self.viewport().update()

    def drawForeground(self, painter, rect):
        super().drawForeground(painter, rect)
        hint = getattr(self, "_hint", None)
        if hint:
            painter.setPen(QColor("#999999"))
            painter.setFont(QFont("Sans Serif", 13))
            painter.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter, hint)
