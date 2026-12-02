"""Dialog for importing BioGeoBEARS RDS results (Analysis -> BioGeoBEARS).

The user points at a folder containing ``res_*.rds`` files (one per model)
and the dated tree used by the analysis.  The dialog loads everything through
the pure-Python :mod:`phyloclear.biogeo` reader, checks that the tree's node
count matches the probability matrix, and hands a populated ``BiogeoResult``
back to the caller via ``on_loaded(result, tree_path)``.
"""

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox,
    QLineEdit, QPushButton, QLabel, QListWidget, QListWidgetItem,
    QFileDialog, QMessageBox, QCheckBox, QPlainTextEdit,
)

from ..biogeo import (load_biogeo_files, discover_rds_files, BiogeoError,
                      model_name_from_path)
from ..tree.detect import load_tree_file


class BiogeoDialog(QDialog):
    def __init__(self, parent, translator, on_loaded):
        super().__init__(parent)
        self._tr = translator
        self._on_loaded = on_loaded
        self._rds_paths = []
        self._tree_path = ""
        self._result = None
        self.setWindowTitle(self._t("Import BioGeoBEARS results"))
        self.setMinimumWidth(620)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._build()

    def _t(self, source):
        """Translate a UI string, accepting either Translator or its bound tr.

        0.69: MainWindow passes ``translator.tr`` (a callable), like the Theta
        and EQP-IC dialogs do.  The old code unconditionally called ``.tr`` on
        whatever it received, so opening Analysis -> BioGeoBEARS pies raised
        ``AttributeError: 'function' object has no attribute 'tr'`` before the
        dialog could be shown.  Keep both forms working for API compatibility.
        """
        tr = self._tr
        if tr is None:
            return source
        if callable(tr):
            return tr(source)
        return tr.tr(source)

    def _build(self):
        root = QVBoxLayout(self)

        grp = QGroupBox(self._t("BioGeoBEARS input"))
        fl = QFormLayout(grp)

        # RDS files list
        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(
            QListWidget.SelectionMode.ExtendedSelection)
        self.list_widget.setMaximumHeight(150)
        fl.addRow(self._t("Result files (res_*.rds):"), self.list_widget)

        row = QHBoxLayout()
        self.folder_edit = QLineEdit()
        self.folder_edit.setReadOnly(True)
        btn_folder = QPushButton(self._t("Folder..."))
        btn_folder.clicked.connect(self._browse_folder)
        btn_files = QPushButton(self._t("Files..."))
        btn_files.clicked.connect(self._browse_files)
        row.addWidget(self.folder_edit, 1)
        row.addWidget(btn_folder)
        row.addWidget(btn_files)
        fl.addRow(self._t("Results folder:"), row)

        # tree
        tree_row = QHBoxLayout()
        self.tree_edit = QLineEdit()
        self.tree_edit.setReadOnly(True)
        btn_tree = QPushButton(self._t("Browse..."))
        btn_tree.clicked.connect(self._browse_tree)
        tree_row.addWidget(self.tree_edit, 1)
        tree_row.addWidget(btn_tree)
        fl.addRow(self._t("Dated tree (.tre):"), tree_row)

        root.addWidget(grp)

        self.status = QPlainTextEdit()
        self.status.setReadOnly(True)
        self.status.setMaximumHeight(120)
        root.addWidget(self.status)

        btns = QHBoxLayout()
        self.ok_btn = QPushButton(self._t("Import"))
        self.ok_btn.clicked.connect(self._do_import)
        cancel = QPushButton(self._t("Cancel"))
        cancel.clicked.connect(self.reject)
        btns.addStretch(1)
        btns.addWidget(self.ok_btn)
        btns.addWidget(cancel)
        root.addLayout(btns)

    def _log(self, text):
        self.status.appendPlainText(str(text))

    def _browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, self._t("Select results folder"))
        if folder:
            self.folder_edit.setText(folder)
            files = discover_rds_files(folder)
            self._set_rds(files)
            self._log("%d RDS file(s) found" % len(files))

    def _browse_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, self._t("Select BioGeoBEARS result files"),
            "", "RDS files (*.rds);;All files (*.*)")
        if files:
            self._set_rds(files)

    def _set_rds(self, paths):
        self._rds_paths = sorted(set(paths))
        self.list_widget.clear()
        for p in self._rds_paths:
            self.list_widget.addItem(QListWidgetItem(
                "%s  [%s]" % (os.path.basename(p), model_name_from_path(p))))

    def _browse_tree(self):
        path, _ = QFileDialog.getOpenFileName(
            self, self._t("Select dated tree"),
            "", "Tree files (*.tre *.tree *.nwk *.newick *.nex);;All files (*.*)")
        if path:
            self._tree_path = path
            self.tree_edit.setText(path)

    def _do_import(self):
        if not self._rds_paths:
            QMessageBox.warning(self, self._t("BioGeoBEARS"),
                                self._t("Select at least one RDS result file."))
            return
        if not self._tree_path or not os.path.isfile(self._tree_path):
            QMessageBox.warning(self, self._t("BioGeoBEARS"),
                                self._t("Select the dated tree file."))
            return
        try:
            result = load_biogeo_files(self._rds_paths)
        except BiogeoError as exc:
            QMessageBox.critical(self, self._t("BioGeoBEARS"), str(exc))
            self._log("ERROR: %s" % exc)
            return
        # verify tree node count
        try:
            trees = load_tree_file(self._tree_path)
            tree = trees[0] if isinstance(trees, (list, tuple)) else trees
        except Exception as exc:
            QMessageBox.critical(self, self._t("BioGeoBEARS"),
                                 self._t("Failed to read tree: %s") % exc)
            return
        n_nodes = sum(1 for _ in tree.root.iter_nodes("preorder"))
        self._log("models: %s" % ", ".join(result.model_names()))
        self._log("areas: %d, matrix nodes: %d, tree nodes: %d"
                  % (result.n_areas, result.n_nodes, n_nodes))
        if result.n_nodes != n_nodes:
            QMessageBox.warning(
                self, self._t("BioGeoBEARS"),
                self._t("Node count mismatch: matrix has %d, tree has %d. "
                        "Pies may be misaligned.") % (result.n_nodes, n_nodes))
            # still allow -- user may want to inspect
        self._result = result
        self.accept()
        if self._on_loaded:
            self._on_loaded(result, self._tree_path)
