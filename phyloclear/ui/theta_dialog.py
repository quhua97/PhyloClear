"""Dialog that drives the Theta analysis (Analysis -> Calculate Theta...).

The dialog collects two tree files (coalescent-unit and mutation-unit), asks
the user to choose an outgroup, runs :mod:`phyloclear.theta_analysis`, writes a
theta-annotated Newick, and opens it in a fresh PhyloClear window (the caller
supplies the ``open_result`` callback).
"""

import os

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QGroupBox, QFormLayout,
    QLineEdit, QPushButton, QLabel, QComboBox, QListWidget, QListWidgetItem,
    QPlainTextEdit, QFileDialog, QMessageBox, QCompleter,
)

from ..tree.detect import load_tree_file
from ..theta_analysis import run_theta_analysis, ThetaAnalysisError


_TREE_FILTER = (
    "Tree files (*.nwk *.tre *.treefile *.contree *.newick "
    "*.nex *.nexus *.nxs *.phy);;All files (*.*)"
)


class DropLineEdit(QLineEdit):
    """A read-only ``QLineEdit`` that accepts a dropped file (its local path)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setAcceptDrops(True)
        self.on_file_dropped = None  # callable(path: str) -> None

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
            path = urls[0].toLocalFile()
            if path:
                if self.on_file_dropped is not None:
                    self.on_file_dropped(path)
                else:
                    self.setText(path)
                event.acceptProposedAction()
                return
        super().dropEvent(event)


class ThetaDialog(QDialog):
    def __init__(self, parent, translator, open_result):
        super().__init__(parent)
        self._tr = translator
        self._open_result = open_result
        self._coal_tree = None
        self._mut_tree = None
        self._common_leaves = []
        self._selected_outgroup = []
        self._result_path = None
        self.setWindowTitle(self._tr("Calculate Theta"))
        self.setMinimumWidth(680)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._build()

    # -- construction -------------------------------------------------------
    def _build(self):
        t = self._tr
        root = QVBoxLayout(self)
        root.setSpacing(10)

        # -- input trees ----------------------------------------------------
        grp_in = QGroupBox(t("Input trees"))
        fl = QFormLayout(grp_in)

        self.coal_edit = DropLineEdit()
        self.coal_edit.on_file_dropped = lambda p: self._set_coal(p)
        coal_btn = QPushButton(t("Browse..."))
        coal_btn.clicked.connect(lambda: self._browse(True))
        h = QHBoxLayout()
        h.addWidget(self.coal_edit, 1)
        h.addWidget(coal_btn)
        fl.addRow(t("Coalescent-unit tree (e.g. MP-EST / ASTRAL):"), h)

        self.mut_edit = DropLineEdit()
        self.mut_edit.on_file_dropped = lambda p: self._set_mut(p)
        mut_btn = QPushButton(t("Browse..."))
        mut_btn.clicked.connect(lambda: self._browse(False))
        h = QHBoxLayout()
        h.addWidget(self.mut_edit, 1)
        h.addWidget(mut_btn)
        fl.addRow(t("Mutation-unit tree (e.g. RAxML / IQ-TREE):"), h)

        swap = QPushButton(t("Swap the two trees"))
        swap.clicked.connect(self._swap)
        fl.addRow("", swap)
        root.addWidget(grp_in)

        # -- outgroup -------------------------------------------------------
        grp_og = QGroupBox(t("Outgroup"))
        og_layout = QVBoxLayout(grp_og)
        og_layout.addWidget(QLabel(t(
            "Pick the outgroup tips from the list, or type to search and press "
            "Enter. Both trees are checked and, if needed, re-rooted onto this "
            "outgroup before theta is computed.")))

        pick_row = QHBoxLayout()
        self.outgroup_combo = QComboBox()
        self.outgroup_combo.setEditable(True)
        self.outgroup_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.outgroup_combo.setMinimumWidth(220)
        self.outgroup_combo.setPlaceholderText(t("Search tips..."))
        self.outgroup_combo.activated.connect(self._on_combo_activated)
        self.outgroup_combo.lineEdit().returnPressed.connect(
            self._on_combo_returned)
        pick_row.addWidget(self.outgroup_combo, 1)
        add_btn = QPushButton(t("Add"))
        add_btn.clicked.connect(self._on_combo_returned)
        pick_row.addWidget(add_btn)
        og_layout.addLayout(pick_row)

        self.selected_list = QListWidget()
        self.selected_list.setSelectionMode(
            QListWidget.SelectionMode.ExtendedSelection)
        self.selected_list.itemDoubleClicked.connect(
            lambda item: self._remove_one(item.text()))
        og_layout.addWidget(self.selected_list, 1)

        og_btns = QHBoxLayout()
        sel_all = QPushButton(t("Select all"))
        sel_all.clicked.connect(self._select_all)
        clear = QPushButton(t("Clear"))
        clear.clicked.connect(self._clear_selection)
        remove = QPushButton(t("Remove selected"))
        remove.clicked.connect(self._remove_selected)
        self.og_status = QLabel("")
        og_btns.addWidget(sel_all)
        og_btns.addWidget(remove)
        og_btns.addWidget(clear)
        og_btns.addStretch(1)
        og_btns.addWidget(self.og_status)
        og_layout.addLayout(og_btns)
        root.addWidget(grp_og, 1)

        # -- output ---------------------------------------------------------
        grp_out = QGroupBox(t("Output"))
        ol = QFormLayout(grp_out)
        self.out_edit = QLineEdit()
        out_btn = QPushButton(t("Browse..."))
        out_btn.clicked.connect(self._browse_output)
        h = QHBoxLayout()
        h.addWidget(self.out_edit, 1)
        h.addWidget(out_btn)
        ol.addRow(t("Output tree file:"), h)

        # 0.39: the scale factor is fixed at 1.0 (the direct mutation /
        # coalescent ratio of Cai et al. 2021). The user-facing spin box has
        # been removed; keep a constant so the analysis call stays unchanged.
        self.scale = 1.0
        root.addWidget(grp_out)

        # -- actions --------------------------------------------------------
        act = QHBoxLayout()
        self.compute_btn = QPushButton(t("Compute Theta"))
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
    def _set_coal(self, path):
        self.coal_edit.setText(path)
        self._refresh()

    def _set_mut(self, path):
        self.mut_edit.setText(path)
        self._refresh()

    def _browse(self, is_coal):
        t = self._tr
        path, _ = QFileDialog.getOpenFileName(self, t("Open Tree File"), "",
                                              _TREE_FILTER)
        if not path:
            return
        if is_coal:
            self.coal_edit.setText(path)
        else:
            self.mut_edit.setText(path)
        self._refresh()

    def _browse_output(self):
        t = self._tr
        default = self.out_edit.text() or os.path.join(
            os.path.dirname(self.coal_edit.text() or "."), "theta.tre")
        path, _ = QFileDialog.getSaveFileName(
            self, t("Save theta tree"), default,
            t("Newick files (*.nwk *.tre *.newick);;All files (*.*)"))
        if path:
            self.out_edit.setText(path)

    def _swap(self):
        a, b = self.coal_edit.text(), self.mut_edit.text()
        self.coal_edit.setText(b)
        self.mut_edit.setText(a)
        self._refresh()

    # -- outgroup selection ------------------------------------------------
    def _on_combo_activated(self, index):
        name = self.outgroup_combo.itemText(index)
        if name:
            self._add_outgroup(name)

    def _on_combo_returned(self):
        name = (self.outgroup_combo.currentText() or "").strip()
        if name and name in self._common_leaves:
            self._add_outgroup(name)

    def _add_outgroup(self, name):
        if name not in self._common_leaves:
            return
        if name not in self._selected_outgroup:
            self._selected_outgroup.append(name)
            self._refresh_selected_list()
        # reset the editable box so the placeholder shows again
        self.outgroup_combo.setCurrentText("")

    def _remove_one(self, name):
        if name in self._selected_outgroup:
            self._selected_outgroup.remove(name)
            self._refresh_selected_list()

    def _remove_selected(self):
        for item in self.selected_list.selectedItems():
            name = item.text()
            if name in self._selected_outgroup:
                self._selected_outgroup.remove(name)
        self._refresh_selected_list()

    def _select_all(self):
        self._selected_outgroup = list(self._common_leaves)
        self._refresh_selected_list()

    def _clear_selection(self):
        self._selected_outgroup = []
        self._refresh_selected_list()

    def _refresh_selected_list(self):
        self.selected_list.clear()
        for name in self._selected_outgroup:
            self.selected_list.addItem(QListWidgetItem(name))

    def _selected_outgroup_tips(self):
        return list(self._selected_outgroup)

    def _refresh(self):
        t = self._tr
        self._coal_tree = None
        self._mut_tree = None
        self._common_leaves = []
        self._selected_outgroup = []
        self.selected_list.clear()
        self.og_status.setText("")
        self.outgroup_combo.clear()
        coal_path = self.coal_edit.text()
        mut_path = self.mut_edit.text()
        if not coal_path or not mut_path:
            return
        try:
            coal_trees = load_tree_file(coal_path)
            mut_trees = load_tree_file(mut_path)
        except Exception as exc:  # noqa: BLE001
            self.og_status.setText(t("Could not load one of the trees."))
            QMessageBox.warning(self, t("Error"),
                                "%s\n%s" % (t("Failed to load tree:"), exc))
            return
        if not coal_trees or not mut_trees:
            self.og_status.setText(t("One file contained no tree."))
            return
        self._coal_tree = coal_trees[0]
        self._mut_tree = mut_trees[0]
        coal_leaves = {n.name for n in self._coal_tree.root.iter_leaves()}
        mut_leaves = {n.name for n in self._mut_tree.root.iter_leaves()}
        common = sorted(coal_leaves & mut_leaves)
        self._common_leaves = common
        self.outgroup_combo.addItems(common)
        completer = QCompleter(common)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.outgroup_combo.setCompleter(completer)
        only_c = sorted(coal_leaves - mut_leaves)
        only_m = sorted(mut_leaves - coal_leaves)
        status = "%d common tips" % len(common)
        if only_c or only_m:
            status += "  ·  %d only in coalescent, %d only in mutation" % (
                len(only_c), len(only_m))
        self.og_status.setText(status)
        # Default the output path next to the coalescent file.
        if not self.out_edit.text():
            base = os.path.splitext(os.path.basename(coal_path))[0]
            self.out_edit.setText(os.path.join(os.path.dirname(coal_path),
                                              base + "_theta.tre"))

    def _compute(self):
        t = self._tr
        coal_path = self.coal_edit.text()
        mut_path = self.mut_edit.text()
        out_path = self.out_edit.text()
        if not coal_path or not mut_path:
            QMessageBox.warning(self, t("Error"),
                                t("Please choose both input tree files."))
            return
        if not out_path:
            QMessageBox.warning(self, t("Error"),
                                t("Please choose an output file."))
            return
        outgroup = self._selected_outgroup_tips()
        if not outgroup:
            QMessageBox.warning(self, t("Error"),
                                t("Please select at least one outgroup tip."))
            return
        # 0.39: scale is fixed at 1.0 (no user-facing scale factor any more).
        self.report.appendPlainText(
            t("Running theta analysis...") + "\n")
        result = run_theta_analysis(
            coal_path, mut_path, outgroup, out_path, scale=self.scale, frac=0.5)
        self.report.appendPlainText("\n".join(result["report"]))
        if result["error"]:
            self.report.appendPlainText("")
            self.report.appendPlainText("ERROR: " + result["error"])
            self.open_btn.setEnabled(False)
            self._result_path = None
            QMessageBox.critical(self, t("Theta analysis failed"),
                                 result["error"])
            return
        self._result_path = result["output_path"]
        self.open_btn.setEnabled(True)
        # The user explicitly asked for the result to open in PhyloClear.
        self._open()

    def _open(self):
        if not self._result_path or self._open_result is None:
            return
        self._open_result(self._result_path)
