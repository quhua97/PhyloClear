"""Dialog that drives the EQP-IC analysis (Analysis -> Calculate EQP-IC...).

The dialog collects a reference (species) tree and one or more gene /
evaluation tree files, runs :mod:`phyloclear.eqp_ic_analysis` in a background
worker thread (the computation can take minutes at full scale), reports progress
and a textual summary, writes an EQP-IC-annotated Newick, and opens it in a
fresh PhyloClear window (the caller supplies the ``open_result`` callback).
"""

import multiprocessing
import os

from PySide6.QtCore import Qt, QThread, Signal, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QGroupBox, QFormLayout,
    QLineEdit, QPushButton, QLabel, QListWidget, QListWidgetItem,
    QSpinBox, QProgressBar, QPlainTextEdit, QFileDialog, QMessageBox,
)

from ..eqp_ic_analysis import run_eqp_ic_analysis, _fmt_duration
from .theta_dialog import DropLineEdit


_TREE_FILTER = (
    "Tree files (*.nwk *.tre *.treefile *.contree *.newick "
    "*.nex *.nexus *.nxs *.phy);;All files (*.*)"
)


class _DropListWidget(QListWidget):
    """A ``QListWidget`` that accepts dropped tree-file URLs and reports them.

    Mirrors the single-file ``DropLineEdit`` behaviour but for the gene-tree
    list, where a user may drop several files at once (e.g. a folder of gene
    trees or one multi-tree file).  Dropped paths are forwarded to
    ``on_files_dropped`` so the dialog can de-duplicate and add them.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.on_files_dropped = None  # callable(paths: list[str]) -> None

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event: QDropEvent):
        urls = event.mimeData().urls()
        if urls:
            paths = [u.toLocalFile() for u in urls if u.toLocalFile()]
            if paths and self.on_files_dropped is not None:
                self.on_files_dropped(paths)
            event.acceptProposedAction()
            return
        super().dropEvent(event)


class _EqpIcWorker(QThread):
    """Runs the EQP-IC pipeline off the GUI thread and reports progress."""

    progress = Signal(int, int)        # (done, total) counting chunks
    finished = Signal(dict)            # result dict
    estimate = Signal(float)           # rough seconds, known before counting

    def __init__(self, ref_path, gene_paths, out_path, nprocs):
        super().__init__()
        self._ref_path = ref_path
        self._gene_paths = list(gene_paths)
        self._out_path = out_path
        self._nprocs = nprocs

    def run(self):
        def _cb(done, total):
            if total > 0:
                self.progress.emit(done, total)
        def _est(sec):
            self.estimate.emit(sec)
        try:
            result = run_eqp_ic_analysis(
                self._ref_path, self._gene_paths, self._out_path,
                nprocs=self._nprocs, progress=_cb, on_estimate=_est)
        except Exception as exc:  # noqa: BLE001
            result = {"ok": False, "report": [], "output_path": None,
                      "error": "Unexpected error: %s" % exc}
        self.finished.emit(result)


class EqpIcDialog(QDialog):
    def __init__(self, parent, translator, open_result):
        super().__init__(parent)
        self._tr = translator
        self._open_result = open_result
        self._result_path = None
        self._worker = None
        self._estimate_seconds = None
        self.setWindowTitle(self._tr("EQP-IC Analysis"))
        self.setMinimumWidth(720)
        self.setMinimumHeight(560)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._build()

    # -- construction -------------------------------------------------------
    def _build(self):
        t = self._tr
        root = QVBoxLayout(self)
        root.setSpacing(10)

        # -- status / info area (replaces the static explanatory note) -----
        # Shows "功能测试中……" when idle and, during a run, the estimated and
        # remaining compute time (the red-boxed description was removed per
        # request and replaced with this live status line).
        self.status_label = QLabel("功能测试中……")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        # -- reference tree -------------------------------------------------
        grp_ref = QGroupBox(t("Reference (species) tree"))
        rf = QFormLayout(grp_ref)
        self.ref_edit = DropLineEdit()
        self.ref_edit.on_file_dropped = lambda p: self._set_ref(p)
        ref_btn = QPushButton(t("Browse..."))
        ref_btn.clicked.connect(self._browse_ref)
        h = QHBoxLayout()
        h.addWidget(self.ref_edit, 1)
        h.addWidget(ref_btn)
        rf.addRow(t("Reference tree file:"), h)
        root.addWidget(grp_ref)

        # -- gene tree files ------------------------------------------------
        grp_genes = QGroupBox(t("Gene (evaluation) tree files"))
        gv = QVBoxLayout(grp_genes)
        hint = QLabel(t(
            "Drag & drop gene tree file(s) here, or click Add files. Each file "
            "may contain many trees."))
        hint.setWordWrap(True)
        gv.addWidget(hint)
        self.gene_list = _DropListWidget()
        self.gene_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.gene_list.on_files_dropped = self._add_dropped_files
        gv.addWidget(self.gene_list, 1)

        gene_btns = QHBoxLayout()
        add_btn = QPushButton(t("Add files"))
        add_btn.clicked.connect(self._add_files)
        remove_btn = QPushButton(t("Remove selected"))
        remove_btn.clicked.connect(self._remove_selected)
        clear_btn = QPushButton(t("Clear"))
        clear_btn.clicked.connect(self.gene_list.clear)
        gene_btns.addWidget(add_btn)
        gene_btns.addWidget(remove_btn)
        gene_btns.addWidget(clear_btn)
        gene_btns.addStretch(1)
        gv.addLayout(gene_btns)
        root.addWidget(grp_genes, 1)

        # -- options + output ----------------------------------------------
        grp_opt = QGroupBox(t("Options & Output"))
        of = QFormLayout(grp_opt)

        self.proc_spin = QSpinBox()
        max_procs = max(1, multiprocessing.cpu_count())
        self.proc_spin.setRange(1, max_procs)
        self.proc_spin.setValue(min(max_procs, 8))
        self.proc_spin.setToolTip(t(
            "Number of parallel worker processes for quartet counting. More "
            "processes can speed up large jobs but each holds gene-tree data, "
            "so watch your memory. Set to 1 for the most conservative, "
            "single-process run."))
        of.addRow(t("Processes:"), self.proc_spin)

        self.out_edit = QLineEdit()
        out_btn = QPushButton(t("Browse..."))
        out_btn.clicked.connect(self._browse_output)
        h = QHBoxLayout()
        h.addWidget(self.out_edit, 1)
        h.addWidget(out_btn)
        of.addRow(t("Output tree file:"), h)
        root.addWidget(grp_opt)

        # -- progress -------------------------------------------------------
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        root.addWidget(self.progress_bar)

        # -- actions --------------------------------------------------------
        act = QHBoxLayout()
        self.compute_btn = QPushButton(t("Compute EQP-IC"))
        self.compute_btn.clicked.connect(self._compute)
        self.open_btn = QPushButton(t("Open result"))
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(self._open)
        close = QPushButton(t("Close"))
        close.clicked.connect(self.close)
        act.addWidget(self.compute_btn)
        act.addWidget(self.open_btn)
        act.addStretch(1)
        act.addWidget(close)
        root.addLayout(act)

        # -- report ---------------------------------------------------------
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setMaximumHeight(150)
        root.addWidget(self.report)

    # -- helpers -----------------------------------------------------------
    def _set_ref(self, path):
        self.ref_edit.setText(path)
        if not self.out_edit.text():
            base = os.path.splitext(os.path.basename(path))[0]
            self.out_edit.setText(os.path.join(
                os.path.dirname(path), base + "_eqp-ic.tre"))

    def _browse_ref(self):
        path, _ = QFileDialog.getOpenFileName(
            self, self._tr("Open Reference Tree File"), "", _TREE_FILTER)
        if path:
            self._set_ref(path)

    def _add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, self._tr("Add Gene Tree Files"), "", _TREE_FILTER)
        for p in paths:
            if p and self.gene_list.findItems(p, Qt.MatchFlag.MatchExactly):
                continue
            self.gene_list.addItem(QListWidgetItem(p))

    def _remove_selected(self):
        for item in self.gene_list.selectedItems():
            self.gene_list.takeItem(self.gene_list.row(item))

    def _browse_output(self):
        default = self.out_edit.text() or os.path.join(
            os.path.dirname(self.ref_edit.text() or "."), "eqp-ic.tre")
        path, _ = QFileDialog.getSaveFileName(
            self, self._tr("Save EQP-IC tree"), default,
            self._tr("Newick files (*.nwk *.tre *.newick);;All files (*.*)"))
        if path:
            self.out_edit.setText(path)

    def _gene_paths(self):
        return [self.gene_list.item(i).text()
                for i in range(self.gene_list.count())]

    def _add_dropped_files(self, paths):
        """Add dropped gene-tree file paths, de-duplicating against existing."""
        added = 0
        for p in paths:
            if p and not self.gene_list.findItems(p, Qt.MatchFlag.MatchExactly):
                self.gene_list.addItem(QListWidgetItem(p))
                added += 1
        if added:
            self.report.appendPlainText(
                self._tr("%d file(s) added by drag & drop.") % added)

    # -- compute -----------------------------------------------------------
    def _compute(self):
        t = self._tr
        ref_path = self.ref_edit.text()
        gene_paths = self._gene_paths()
        out_path = self.out_edit.text()
        if not ref_path:
            QMessageBox.warning(self, t("Error"),
                                t("Please choose a reference tree file."))
            return
        if not gene_paths:
            QMessageBox.warning(self, t("Error"),
                                t("Please add at least one gene tree file."))
            return
        if not out_path:
            QMessageBox.warning(self, t("Error"),
                                t("Please choose an output file."))
            return

        self.compute_btn.setEnabled(False)
        self.open_btn.setEnabled(False)
        self._estimate_seconds = None
        self.status_label.setText("功能测试中……　准备中…")
        self.progress_bar.setRange(0, 0)  # indeterminate
        self.progress_bar.setValue(0)
        self.report.appendPlainText(t("Running EQP-IC analysis...") + "\n")

        self._worker = _EqpIcWorker(
            ref_path, gene_paths, out_path, self.proc_spin.value())
        self._worker.progress.connect(self._on_progress)
        self._worker.estimate.connect(self._on_estimate)
        self._worker.finished.connect(self._on_finished)
        self._worker.start()

    def _on_progress(self, done, total):
        if total > 0:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(done)
            est = self._estimate_seconds
            est_txt = ("　预计耗时 " + _fmt_duration(est)) if est else ""
            rem_txt = ""
            if est and total > done:
                rem_txt = "　剩余 " + _fmt_duration(
                    est * (total - done) / total)
            self.status_label.setText(
                "功能测试中……" + est_txt + rem_txt
                + ("　(%d / %d)" % (done, total)))

    def _on_estimate(self, seconds):
        self._estimate_seconds = seconds
        self.status_label.setText(
            "功能测试中……　预计耗时 " + _fmt_duration(seconds))

    def _on_finished(self, result):
        t = self._tr
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(1)
        self.compute_btn.setEnabled(True)
        self.report.appendPlainText("\n".join(result["report"]))
        est = result.get("estimate_seconds")
        el = result.get("elapsed_seconds")
        if est is not None and el is not None:
            self.status_label.setText(
                "功能测试中……　完成。预计耗时 " + _fmt_duration(est)
                + "，实际 " + _fmt_duration(el))
        else:
            self.status_label.setText("功能测试中……　完成。")
        if result["error"]:
            self.report.appendPlainText("")
            self.report.appendPlainText("ERROR: " + result["error"])
            self.open_btn.setEnabled(False)
            self._result_path = None
            QMessageBox.critical(self, t("EQP-IC analysis failed"),
                                 result["error"])
            return
        self._result_path = result["output_path"]
        self.open_btn.setEnabled(True)
        # Auto-open the result in a fresh, EQP-IC-coloured window.
        self._open()

    def _open(self):
        if not self._result_path or self._open_result is None:
            return
        self._open_result(self._result_path)
