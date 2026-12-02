"""Unified export dialog (0.15).

Lets the user pick the output format, the export range (whole tree or a
rubber-band selection drawn on the canvas) and a margin, then renders the tree
— or just the selected part of it — through :func:`phyloclear.rendering.export_scene`.
"""

import os

from PySide6.QtCore import QRectF
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QComboBox,
    QRadioButton, QSpinBox, QDialogButtonBox, QFileDialog, QMessageBox,
)

from ..rendering import export_scene

# (extension, file-type label used both in the combo box and the save filter)
_FORMATS = [
    ("png", "PNG (*.png)"),
    ("jpg", "JPEG (*.jpg)"),
    ("svg", "SVG (*.svg)"),
    ("pdf", "PDF (*.pdf)"),
]


class ExportDialog(QDialog):
    """Chooser for format + range, with optional partial (crop) export."""

    def __init__(self, parent, canvas, t, default_ext=None,
                 default_path_fn=None, on_prepare_export=None):
        super().__init__(parent)
        self._canvas = canvas
        self._t = t
        self._default_path_fn = default_path_fn or (lambda ext: "tree.%s" % ext)
        self._on_prepare_export = on_prepare_export
        self._crop_rect = None
        self.setWindowTitle(t("Export"))
        self._build_ui(default_ext)

    # -- UI construction ----------------------------------------------------
    def _build_ui(self, default_ext):
        t = self._t
        layout = QVBoxLayout(self)

        # Format
        fmt_row = QHBoxLayout()
        fmt_row.addWidget(QLabel(t("Format")))
        self._fmt = QComboBox()
        for ext, label in _FORMATS:
            self._fmt.addItem(label, ext)
        if default_ext:
            idx = self._fmt.findData(default_ext)
            if idx >= 0:
                self._fmt.setCurrentIndex(idx)
        fmt_row.addWidget(self._fmt, 1)
        layout.addLayout(fmt_row)

        # Range: whole tree vs. rubber-band selection
        layout.addWidget(QLabel(t("Range")))
        self._range_whole = QRadioButton(t("Whole image"))
        self._range_crop = QRadioButton(t("Selected rectangle"))
        self._range_whole.setChecked(True)
        self._range_crop.toggled.connect(self._on_range_toggled)
        layout.addWidget(self._range_whole)
        layout.addWidget(self._range_crop)

        # Crop status / hint
        self._crop_status = QLabel(t("Region not selected"))
        layout.addWidget(self._crop_status)

        # Margin (scene units added around the cropped rectangle)
        margin_row = QHBoxLayout()
        margin_row.addWidget(QLabel(t("Margin")))
        self._margin = QSpinBox()
        self._margin.setRange(0, 1000)
        self._margin.setValue(0)
        self._margin.setSuffix(" px")
        margin_row.addWidget(self._margin)
        margin_row.addStretch(1)
        layout.addLayout(margin_row)

        layout.addWidget(
            QLabel(t("Resolution: 300 dpi (same as full export)")))

        layout.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t("OK"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("Cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    # -- interactions -------------------------------------------------------
    def _on_range_toggled(self, _checked):
        if self._range_crop.isChecked():
            self._crop_status.setText(
                self._t("Pick a region on the canvas, then press OK"))
        else:
            self._crop_status.setText(self._t("Region not selected"))

    def on_crop_done(self, rect):
        """Called by the canvas after the rubber-band gesture finishes."""
        if rect is None or rect.isNull() or rect.width() < 2 or rect.height() < 2:
            self._crop_rect = None
            self._crop_status.setText(self._t("Region not selected"))
        else:
            self._crop_rect = rect
            self._crop_status.setText(
                self._t("Cropped region: %s") % (
                    "%g x %g" % (rect.width(), rect.height())))
        # The dialog was hidden while cropping; bring it back to the front.
        self.show()
        self.raise_()
        self.activateWindow()

    def accept(self):
        # Arm the canvas rubber-band instead of exporting immediately.
        if self._range_crop.isChecked() and self._crop_rect is None:
            self.hide()
            self._canvas.begin_crop()
            return
        self._export()

    # -- export -------------------------------------------------------------
    def _export(self):
        t = self._t
        ext = self._fmt.currentData()
        region = None
        margin = 0
        if self._range_crop.isChecked() and self._crop_rect is not None:
            region = self._crop_rect
            margin = self._margin.value()

        default_path = self._default_path_fn(ext)
        filters = ";;".join(label for _, label in _FORMATS)
        path, _ = QFileDialog.getSaveFileName(
            self, t("Export Tree"), default_path, filters,
            self._fmt.currentText())
        if not path:
            return
        # Force the chosen format's extension regardless of what the user typed.
        base, cur = os.path.splitext(path)
        if cur.lower().lstrip(".") != ext:
            path = base + "." + ext

        if self._on_prepare_export is not None:
            self._on_prepare_export()
        self._canvas.clear_hover()
        try:
            ok = export_scene(self._canvas.scene(), path,
                              region=region, margin=margin)
        except Exception as exc:  # noqa: BLE001 - surface any export error
            QMessageBox.critical(self, t("Export failed:"), str(exc))
            return
        parent = self.parent()
        if ok and parent is not None and hasattr(parent, "statusBar"):
            parent.statusBar().showMessage("OK: " + path, 5000)
        super().accept()
