"""Export the tree visualization to raster (PNG/JPEG) or vector (SVG/PDF)."""

from PySide6.QtCore import QRectF, QMarginsF, QFileInfo, Qt
from PySide6.QtGui import (
    QImage,
    QPainter,
    QPageLayout,
    QPageSize,
    QPdfWriter,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QColor,
)
from PySide6.QtWidgets import QGraphicsTextItem
from PySide6.QtSvg import QSvgGenerator

# Exported raster images use 300 dpi on BOTH axes by default: the width and the
# height are scaled from the same factor, so the drawing is never stretched.
#
# The scene is laid out in "screen pixels", where one pixel is 1/96 inch at the
# standard logical resolution, so printing at 300 dpi means scaling the drawing
# by 300/96 (~3.1x) and stamping the same resolution into the file metadata.
EXPORT_DPI = 300
LOGICAL_DPI = 96.0


def _raster_size(rect, dpi=EXPORT_DPI, width=None):
    """Pixel size of ``rect`` when rendered at ``dpi`` (both axes identical)."""
    if dpi <= 0:
        dpi = EXPORT_DPI
    if width is not None:
        # Caller asked for an explicit pixel width: keep the aspect ratio and
        # report the resolution that width implies for both axes.
        width = int(width)
        if rect.width() > 0:
            height = int(round(rect.height() * (width / rect.width())))
        else:
            height = width
        return max(1, width), max(1, height)
    scale = dpi / LOGICAL_DPI
    return (max(1, int(round(rect.width() * scale))),
            max(1, int(round(rect.height() * scale))))


def _stamp_dpi(image, rect, pixel_width, dpi=EXPORT_DPI):
    """Write the DPI metadata into the image (width and height identical)."""
    if dpi <= 0:
        dpi = EXPORT_DPI
    if rect.width() > 0 and pixel_width > 0:
        # Resolution really obtained, so that a caller-specified pixel width
        # still reports the correct value instead of a wrong fixed number.
        dpi = pixel_width / (rect.width() / LOGICAL_DPI)
    dots_per_metre = int(round(dpi / 0.0254))
    image.setDotsPerMeterX(dots_per_metre)
    image.setDotsPerMeterY(dots_per_metre)


def _target_rect(scene, region=None, margin=0):
    # Partial export (0.15): an explicit scene rectangle — e.g. a rubber-band
    # selection drawn on the canvas — is rendered instead of the whole tree.
    if region is not None:
        rect = QRectF(region)
        if margin:
            rect = rect.adjusted(-margin, -margin, margin, margin)
        return rect
    # Use the *items* bounding box, not sceneRect(): since 1.3 the canvas
    # keeps the scene rect larger than the tree (free panning room), and that
    # empty margin must not end up in the exported image.
    rect = scene.itemsBoundingRect()
    # fallback to scene rect if the items rect is degenerate
    if rect.isNull() or rect.width() <= 1 or rect.height() <= 1:
        rect = scene.sceneRect()
    return rect.adjusted(-20, -20, 20, 20)


# ---------------------------------------------------------------------------
# 0.59 — flatten rich annotation labels for vector exports.
#
# A table-synced leaf label is a single QGraphicsTextItem whose QTextDocument
# carries several char-format runs (italic species name, roman specimen code,
# coloured type status, ...).  QSvgGenerator and QPdfEngine render each run as
# a separate text element and, on some Qt/platform/font combinations, carry
# the italic flag of one run into the next or lay out separator spaces with a
# different advance than the screen raster engine.  The symptom is exactly
# what users reported: over-wide gaps and roman text rendered in italic, only
# in SVG/PDF.
#
# The bullet-proof fix is to replace each rich label, just for the vector
# export, with a row of *single-format* plain text items — one per run.  A
# single-format item has no run boundary, so no engine can inherit italic or
# reinterpret a separator space.  Positions are accumulated from the same
# QFontMetricsF advance the document uses, so the exported glyphs sit exactly
# where the screen showed them.  The original rich items are hidden (not
# deleted) and restored immediately after painting.
# ---------------------------------------------------------------------------

# 0.60 — vector exports must use a *concrete* font family.
#
# Qt writes generic families such as "Sans Serif" straight into the SVG.
# Third-party viewers substitute their own font for it, so the advance we
# measured with QFontMetricsF no longer matches the glyphs they draw and the
# columns drift apart — the "extra wide spaces" the user still saw in 0.59's
# SVG.  QPdfEngine has the mirror problem: it maps "Sans Serif" to a font
# with no italic face (Tahoma on the reporting machine) and silently drops
# the italic flag on species names.  Resolving the family to a real, installed
# face with the requested style keeps SVG positions and PDF italics stable.
_GENERIC_FAMILIES = {"", "sans serif", "sans-serif", "serif", "system", "any"}
_VECTOR_FALLBACKS = ("Arial", "Times New Roman", "DejaVu Sans",
                     "Liberation Sans", "Segoe UI")


def _has_style(family, italic):
    """Whether ``family`` has a real italic face (or any face, if not italic)."""
    try:
        styles = QFontDatabase.styles(family)
    except Exception:  # pragma: no cover - defensive on exotic Qt builds
        return False
    if not italic:
        return bool(styles)
    return any("italic" in str(style).lower() or "oblique" in str(style).lower()
               for style in styles)


def _vector_font_family(family, italic):
    """Return an installed family able to render ``italic`` faithfully."""
    name = str(family or "")
    generic = name.strip().lower() in _GENERIC_FAMILIES
    families = set(QFontDatabase.families())
    if not generic and name in families and _has_style(name, italic):
        return name
    for candidate in _VECTOR_FALLBACKS:
        if candidate in families and _has_style(candidate, italic):
            return candidate
    if not generic and name in families and not italic:
        return name
    for candidate in sorted(families):
        if _has_style(candidate, italic):
            return candidate
    return name or "Sans Serif"


def _flatten_rich_labels(scene, svg=False):
    """Hide each rich annotation label; add plain single-format items in its place.

    Returns a restore function. Safe to use as a context manager helper. Only
    items previously tagged by ``TreeRenderer._apply_annotation_runs`` (0.59)
    are touched; every other item is left untouched.

    ``svg=True`` also converts the panel's point size to the equivalent pixel
    size. QSvgGenerator writes ``QFont::pointSize()`` straight into the SVG as
    a user-unit size, so a 12 pt label became 12 px while the run advances had
    been measured at 16 px (96 dpi) — leaving visible gaps after every run that
    no amount of run flattening could remove.
    """
    created = []
    hidden = []
    for item in list(scene.items()):
        runs = getattr(item, "_phyloclear_runs", None)
        if not runs or not isinstance(item, QGraphicsTextItem):
            continue
        base_color = getattr(item, "_phyloclear_base_color", None)
        # 0.60: use the base font captured by _apply_annotation_runs. 0.59's
        # item.font() lost the panel's own bold/italic whenever the sheet had
        # no explicit flag for that run.
        font = getattr(item, "_phyloclear_base_font", None) or item.font()
        size = float(font.pointSizeF() or 9.0)
        family = font.family()
        base_bold = bool(font.bold())
        base_italic = bool(font.italic())
        origin = item.scenePos()
        # Vertically align the flat row with the original label's top-left;
        # the document has zero margin, so text starts at the item origin.
        x = 0.0
        doc = item.document()
        doc_margin = doc.documentMargin() if doc is not None else 0.0
        try:
            offset_x = origin.x() + doc_margin
            offset_y = origin.y() + doc_margin
        except Exception:  # pragma: no cover - defensive
            offset_x, offset_y = origin.x(), origin.y()

        for text, fmt in runs:
            if not text:
                continue
            # Collapse spreadsheet whitespace exactly like the renderer does.
            import re
            clean = re.sub(r"\s+", " ", str(text))
            if not clean:
                continue
            sheet = fmt or {}
            bold = bool(base_bold or sheet.get("bold"))
            italic = bool(base_italic or sheet.get("italic"))
            color = sheet.get("color") or base_color
            run_font = QFont(_vector_font_family(family, italic))
            if svg:
                # SVG user units are pixels: 12 pt must be written as 16 px
                # at the logical 96 dpi so glyphs fill the measured advance.
                run_font.setPixelSize(max(1, int(round(size * 96.0 / 72.0))))
            else:
                run_font.setPointSizeF(size)
            run_font.setBold(bold)
            run_font.setItalic(italic)
            piece = QGraphicsTextItem(clean)
            piece._phyloclear_flat = True
            piece.setFont(run_font)
            if color:
                piece.setDefaultTextColor(QColor(color))
            elif base_color:
                piece.setDefaultTextColor(QColor(base_color))
            piece.setPos(offset_x + x, offset_y)
            piece.setZValue(item.zValue())
            piece.setFlag(QGraphicsTextItem.GraphicsItemFlag.ItemIsSelectable, False)
            piece.setAcceptedMouseButtons(Qt.MouseButtons(Qt.MouseButton.NoButton))
            scene.addItem(piece)
            created.append(piece)
            # Advance by this run's width so the next run starts flush.
            metrics = QFontMetricsF(run_font)
            x += metrics.horizontalAdvance(clean)

        item.setVisible(False)
        hidden.append(item)

    def restore():
        for piece in created:
            scene.removeItem(piece)
            piece.deleteLater()
        for item in hidden:
            item.setVisible(True)

    return restore


def export_png(scene, path, width=None, dpi=EXPORT_DPI, region=None, margin=0):
    """Render the scene to a PNG at ``dpi`` dots per inch (300 by default).

    If ``region`` (a QRectF in scene coordinates) is given, only that part of
    the drawing is exported (0.15 partial export); ``margin`` adds equal scene
    units of padding around it. ``region=None`` exports the whole tree.
    """
    rect = _target_rect(scene, region, margin)
    width, height = _raster_size(rect, dpi=dpi, width=width)
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(0xFFFFFFFF)
    _stamp_dpi(image, rect, width, dpi)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    scene.render(painter, QRectF(0, 0, width, height), rect)
    painter.end()
    return image.save(path)


def export_jpeg(scene, path, width=None, quality=95, dpi=EXPORT_DPI, region=None, margin=0):
    """Render the scene to a JPEG at ``dpi`` dots per inch (300 by default).

    See :func:`export_png` for the ``region`` / ``margin`` partial-export args.
    """
    rect = _target_rect(scene, region, margin)
    width, height = _raster_size(rect, dpi=dpi, width=width)
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(0xFFFFFFFF)
    _stamp_dpi(image, rect, width, dpi)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    scene.render(painter, QRectF(0, 0, width, height), rect)
    painter.end()
    return image.save(path, "JPEG", quality)


def _svg_pixel_fonts(scene):
    """Temporarily express every plain text item's font in SVG pixel units.

    QSvgGenerator writes a point-sized QFont as the same *number* of SVG user
    units (12 pt -> ``font-size="12"``), i.e. 12 px instead of the 16 px the
    screen/raster engine used. Fixing only the flattened annotation runs would
    leave support values and other labels 25% smaller than those runs, so the
    whole SVG scene is converted for the duration of the export.
    """
    changed = []
    for item in scene.items():
        if not isinstance(item, QGraphicsTextItem):
            continue
        if getattr(item, "_phyloclear_runs", None):
            continue  # hidden by _flatten_rich_labels; its runs carry the font
        font = item.font()
        point = font.pointSizeF()
        if point <= 0 or font.pixelSize() > 0:
            continue
        replacement = QFont(font)
        replacement.setPixelSize(max(1, int(round(point * 96.0 / 72.0))))
        item.setFont(replacement)
        changed.append((item, font))

    def restore():
        for item, font in changed:
            item.setFont(font)

    return restore


def export_svg(scene, path, region=None, margin=0):
    """Render the scene to an SVG. With ``region`` only that part is drawn."""
    rect = _target_rect(scene, region, margin)
    # 0.59: swap rich annotation labels for single-format text items so the
    # SVG paint engine cannot inherit italic or widen separator spaces.
    # 0.60: also convert all remaining text to pixel-sized fonts so SVG
    # glyphs are the same size as on screen / in the raster export.
    restore_pixels = _svg_pixel_fonts(scene)
    restore = _flatten_rich_labels(scene, svg=True)
    try:
        generator = QSvgGenerator()
        generator.setFileName(path)
        generator.setSize(rect.size().toSize())
        generator.setViewBox(rect)
        generator.setTitle("PhyloClear tree")
        generator.setDescription("Exported from PhyloClear")
        painter = QPainter(generator)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        scene.render(painter, rect, rect)
        painter.end()
    finally:
        restore()
        restore_pixels()
    return True


def export_pdf(scene, path, region=None, margin=0):
    """Render the scene to a PDF page. With ``region`` only that part is drawn."""
    rect = _target_rect(scene, region, margin)
    # 0.59: same flattening as SVG (see _flatten_rich_labels).
    restore = _flatten_rich_labels(scene)
    try:
        writer = QPdfWriter(path)
        page = QPageSize(QPageSize.PageSizeId.A4)
        writer.setPageSize(page)
        writer.setPageMargins(QMarginsF(15, 15, 15, 15), QPageLayout.Unit.Millimeter)
        writer.setResolution(EXPORT_DPI)
        painter = QPainter(writer)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # fit scene rect into the page's paint area
        target = writer.pageLayout().paintRectPixels(writer.resolution())
        target = QRectF(target)
        scene.render(painter, target, rect)
        painter.end()
    finally:
        restore()
    return True


EXPORTERS = {
    "png": export_png,
    "jpg": export_jpeg,
    "jpeg": export_jpeg,
    "svg": export_svg,
    "pdf": export_pdf,
}


def export_scene(scene, path, region=None, margin=0):
    """Export based on file extension. Returns True on success.

    ``region`` / ``margin`` enable partial export (0.15): only the given scene
    rectangle is rendered. ``region=None`` exports the whole tree.
    """
    import os

    ext = os.path.splitext(path)[1].lstrip(".").lower()
    fn = EXPORTERS.get(ext)
    if fn is None:
        raise ValueError("Unsupported export format: %s" % ext)
    return fn(scene, path, region=region, margin=margin)
