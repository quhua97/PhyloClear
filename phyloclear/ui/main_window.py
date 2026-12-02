"""Main application window: menus, toolbar, canvas and style dock."""

import os

from PySide6.QtCore import Qt, QTimer, QFileSystemWatcher, QPointF, QRectF, QUrl
from PySide6.QtGui import (QAction, QKeySequence, QDesktopServices, QColor,
                           QTextCharFormat, QTextCursor)
from PySide6.QtWidgets import (
    QMainWindow,
    QApplication,
    QFileDialog,
    QMessageBox,
    QDialog,
    QDockWidget,
    QComboBox,
    QToolBar,
    QLabel,
    QLineEdit,
    QPushButton,
    QStatusBar,
    QWidget,
    QHBoxLayout,
    QVBoxLayout,
)  # noqa: F401  (QApplication used by _adjust_panel_width)

from .. import __app_name__, __version__
from .. import settings as settings_mod
from ..app_icon import app_icon
from ..tree.detect import load_tree_file
from ..tree import parse_newick_string
from ..rendering import TreeStyle, TreeRenderer, export_scene
from ..annotations import LabelAnnotations
from ..label_export import export_labels, normalise_path, LabelExportError
from ..support_import import import_support, leaf_name_difference
from ..tables import TableError, is_table_file
from .tree_canvas import TreeCanvas
from .style_panel import StylePanel


# 2.0: windows opened by dropping an additional tree file. Keeping them in a
# module-level list stops CPython from collecting (and closing) them as soon
# as the drop handler returns.
_EXTRA_WINDOWS = []

# 0.39: project homepage, opened from Help -> Citation.
PHYLOCLEAR_URL = "https://github.com/quhua97/PhyloClear"


def open_tree_in_new_window(path, translator, origin=None):
    """Load ``path`` in a NEW top-level window; never touch ``origin``."""
    window = MainWindow(translator)
    if not window.load_file(path):
        window.deleteLater()
        return None
    if origin is not None:
        # Cascade the new window a little so both are visible.
        window.move(origin.x() + 40, origin.y() + 40)
    window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    _EXTRA_WINDOWS.append(window)
    window.show()
    return window


def open_theta_result_in_new_window(path, translator, origin=None):
    """Open a theta-annotated tree with the publication-ready defaults.

    The Newick written by the Theta analysis carries ``[&theta=...]`` on every
    internal branch, so on load the tree already offers "theta" as a support
    metric and colouring source. Per the user's request the result opens as:

    * a **cladogram** (branch diagram, no branch-length scaling) — the
      standard way to read a theta tree;
    * with the **theta support values shown** (the only metric, ticked);
    * **coloured by theta** (branches + legend, the dedicated theta scheme with
      a hard colour break at the 0.1 ILS threshold, fixed 0..0.2 range).

    so the figure is already visualised the way the user expects.
    """
    window = open_tree_in_new_window(path, translator, origin)
    if window is None:
        return None
    s = window.style
    # 0.24: default layout is a cladogram (branch diagram), not a phylogram.
    s.layout_mode = "cladogram"
    # 0.24: show the theta support values by default (it is the only metric).
    s.show_support = True
    s.support_fields = ["theta"]
    # theta colouring: branches + legend, the dedicated theta scheme (0.29).
    # Its colour bar has a hard break at theta=0.1 (the ILS threshold); since
    # 0.36 the upper bound follows the data (theta can reach 1), with the break
    # kept at 0.1 by a segmented mapping.  Auto range (None) picks up data max.
    s.support_color_enabled = True
    s.support_color_metric = "theta"
    s.support_color_target = "branch"
    s.support_color_map = "theta"
    s.support_legend_enabled = True
    s.support_color_min = None
    s.support_color_max = None
    panel = window.panel
    combo = getattr(panel, "color_metric_combo", None)
    if combo is not None:
        idx = combo.findData("theta")
        if idx >= 0:
            combo.blockSignals(True)
            combo.setCurrentIndex(idx)
            combo.blockSignals(False)
    panel.sync_from_style()
    # A freshly opened result window has no user-established view to preserve,
    # so fit the whole tree (scale bar included) after the cladogram + colour
    # style is applied -- otherwise the branch-length scale bar can land outside
    # the visible viewport (the initial fit was for the default phylogram).
    window._rebuild(fit=True)
    return window


def open_eqp_ic_result_in_new_window(path, translator, origin=None):
    """Open an EQP-IC-annotated tree with publication-ready defaults.

    The Newick written by the EQP-IC analysis carries
    ``[qp-ic:..;lq-ic:..;eqp-ic:..]`` on every internal edge, so on load the
    tree already offers the three QuartetScores metrics as support sources. As
    with the Theta result, it opens as:

    * a **cladogram** (branch diagram) -- the standard way to read a tree scored
      per branch;
    * with the **EQP-IC support values shown** (the recommended, most robust of
      the four metrics);
    * **coloured by EQP-IC** (branches + legend, the dedicated "eqp-ic" scheme
      with its 0 / 0.1 breaks), so branches where the gene trees disagree with
      the reference stand out.
    """
    window = open_tree_in_new_window(path, translator, origin)
    if window is None:
        return None
    s = window.style
    s.layout_mode = "cladogram"
    s.show_support = True
    s.support_fields = ["eqp-ic"]
    s.support_color_enabled = True
    s.support_color_metric = "eqp-ic"
    s.support_color_target = "branch"
    # 0.35: use the dedicated EQP-IC scheme (hard breaks at 0 conflict/support
    # and 0.1 strong support); 0.38: its signed domain auto-follows the data
    # (rounded to one decimal) and can be overridden via Range min/max.
    s.support_color_map = "eqp-ic"
    s.support_legend_enabled = True
    # Auto range: the renderer detects min/max from the data.  Manual values
    # (uncheck "Auto range") are honoured verbatim without rounding.
    s.support_color_min = None
    s.support_color_max = None
    panel = window.panel
    combo = getattr(panel, "color_metric_combo", None)
    if combo is not None:
        idx = combo.findData("eqp-ic")
        if idx >= 0:
            combo.blockSignals(True)
            combo.setCurrentIndex(idx)
            combo.blockSignals(False)
    panel.sync_from_style()
    # Fit the whole tree (scale bar included) -- see open_theta_result_in_new_window.
    window._rebuild(fit=True)
    return window


class _ClickableLabel(QLabel):
    """A QLabel that fires ``_on_click`` on mouse press (used for the file name)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._on_click = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event):
        if self._on_click is not None:
            self._on_click(event)
        super().mousePressEvent(event)


class _StatusBar(QStatusBar):
    """Status bar whose ``showMessage`` routes to the window's transient label.

    0.08: the left side of the bar is occupied permanently by the file-name and
    search widgets, so transient messages must NOT use QStatusBar's own
    (left-region) message label — that label would cover the file name. Instead
    we forward every ``showMessage`` call to ``MainWindow._flash``, which writes
    the text into a dedicated label on the right of the bar.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._main = None

    def showMessage(self, text, timeout=0):
        main = self._main
        if main is not None:
            main._flash(text, timeout)


class MainWindow(QMainWindow):
    def __init__(self, translator, persist=False):
        super().__init__()
        self.translator = translator
        # 2.1: only the primary window owns the automatic save/restore; extra
        # windows opened by dropping another tree must not overwrite it.
        self._persist = bool(persist)
        # 0.01: settings live in a per-tree project file, not a global
        # profile. These two fields remember which project this window is
        # editing so closing it can write the latest state back to that file.
        self.project_path = None
        self._project_tree_path = None
        self.tree_path = None
        # 0.22: unsaved-changes tracking. ``_dirty`` is True after any edit; it
        # drives the close prompt and (once a project has been saved once) the
        # live auto-save. ``_autosave_timer`` coalesces rapid edits into one
        # write.
        self._dirty = False
        self._autosave_timer = None
        # 0.06: remember the directory of the last save/export so the next
        # one opens there instead of always next to the tree file.
        self._last_io_dir = None
        self.style = TreeStyle()
        self.renderer = TreeRenderer()
        self.trees = []
        self.current_tree = None
        # 1.5: tip labels can be replaced by rows from a spreadsheet. The same
        # object is handed to the renderer (it asks for each label) and to the
        # panel (it edits the selection).
        self.annotations = LabelAnnotations(self)
        self.renderer.annotations = self.annotations
        # Keep the labels in sync with the file on disk: Qt's watcher catches
        # plain "Save" while the slower timer also covers editors that write to
        # a temporary file and move it over the original.
        self._table_watcher = QFileSystemWatcher(self)
        self._table_watcher.fileChanged.connect(self._on_table_file_changed)
        self._table_signature = None
        self._sync_timer = QTimer(self)
        self._sync_timer.setSingleShot(True)
        self._sync_timer.setInterval(500)
        self._sync_timer.timeout.connect(self._reload_table_from_disk)
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(1500)
        self._poll_timer.timeout.connect(self._poll_table)
        # Files may also be dropped onto the window as a whole (not only the
        # canvas), which is what users expect when dragging from Explorer.
        self.setAcceptDrops(True)

        self._tr = translator.tr

        # 0.08: a persistent status bar holding (left-to-right) the current tree
        # file name, a label search box and the transient message area. The
        # subclass routes showMessage() calls into our own label so they never
        # cover the file name / search widgets.
        self._status_bar = _StatusBar(self)
        self._status_bar._main = self
        self.setStatusBar(self._status_bar)
        self._flash_timer = None
        self._search_query = ""
        self._search_matches = []
        self._search_index = -1
        self._search_flash_timer = None
        # 0.12: exact bookkeeping of every label we recolour. The old code
        # only restored the labels in the *current* match list, so changing
        # or clearing the query orphaned the previous highlights forever.
        self._search_highlighted = []

        self.canvas = TreeCanvas(self.renderer)
        self.setCentralWidget(self.canvas)

        self.panel = StylePanel(self.style, translator)
        # 1.3: no title on the right-hand dock — the panel speaks for itself.
        self.dock = QDockWidget("", self)
        self.dock.setWidget(self.panel)
        self.dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        # 0.64: replace the empty native title bar (the user's red box) with
        # the panel's own control strip: fold/expand/scroll buttons now live
        # in that strip.  Mouse events on its empty area are ignored by
        # _PanelTitleBar, so Qt still handles docking / double-click float.
        panel_outer = self.panel.layout()
        if panel_outer is not None:
            panel_outer.removeWidget(self.panel.fold_all_bar)
        self.dock.setTitleBarWidget(self.panel.fold_all_bar)
        self.panel.dock_drag_btn.setVisible(True)
        self.panel.dock_float_btn.setVisible(True)
        self.panel.dock_float_btn.clicked.connect(self._toggle_panel_float)
        self.panel.dock_float_btn.setToolTip(
            self._tr("Float panel"))
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)

        # wiring
        self.canvas.nodeSelected.connect(self._on_node_selected)
        self.canvas.fileDropped.connect(self._handle_dropped_path)
        self.panel.on_style_change = self._on_style_change
        self.panel.on_layout_change = self._on_layout_change
        self.panel.on_stretch = self._on_stretch
        self.panel.on_branch_order = self._on_branch_order
        self.panel.on_root_branch = self._on_root_branch
        self.panel.on_midpoint_root = self._on_midpoint_root
        self.panel.on_unroot = self._on_unroot
        self.panel.on_rotate = self._on_rotate
        self.panel.on_collapse = self._on_collapse
        self.panel.on_expand = self._on_expand
        self.panel.on_expand_all = self._on_expand_all
        self.panel.on_collapse_label = self._on_collapse_label
        # label annotations (1.5) — tip labels taken from a spreadsheet
        self.panel.on_import_table = self._import_table_dialog
        self.panel.on_reload_table = self._reload_table
        self.panel.on_clear_table = self._clear_table
        self.panel.on_auto_sync = self._set_auto_sync
        self.panel.on_has_header = self._set_has_header
        # 0.09: editable support-metric names in the panel.
        self.panel.on_support_label_edited = self._on_support_label_edited
        # 0.61: support panel import / delete-imported entry points.
        self.panel.on_import_support = self._import_support_dialog
        self.panel.on_delete_imported_support = self._delete_imported_support
        self.panel.on_sheet = self._set_table_sheet
        self.panel.on_columns = self._set_label_columns
        self.panel.on_separator = self._set_label_separator
        # label formatting (1.6) — copy the sheet's emphasis onto the labels
        self.panel.on_sync_format = self._set_sync_format
        # 0.52 BioGeoBEARS pies
        self.panel.on_biogeo_import = self._open_biogeo_dialog
        self.panel.on_biogeo_model = self._on_biogeo_model_changed
        self.annotations.labelsChanged.connect(self._on_labels_changed)
        self.translator.languageChanged.connect(self._on_language_changed)
        # 1.9: dragging the scale bar updates the style and the panel's
        # numeric offsets without rebuilding the scene mid-drag.
        self.renderer.on_scale_bar_moved = self._on_scale_bar_moved
        self.renderer.on_support_legend_moved = self._on_support_legend_moved
        self.canvas.on_item_drag_finished = self._on_scale_bar_drag_finished

        # Debounce style changes so rapid control tweaks coalesce into one
        # rebuild instead of hammering the scene (avoids lag on large trees).
        self._pending_style = None
        self._style_timer = QTimer(self)
        self._style_timer.setSingleShot(True)
        self._style_timer.setInterval(80)
        self._style_timer.timeout.connect(self._apply_pending_style)
        # 0.51: re-entrancy guard for the panel auto-width pass.
        self._adjusting_panel_width = False

        self._build_menus()
        # The language switcher is a persistent toolbar: build it exactly once
        # here (NOT inside _build_menus, which runs again on every language
        # switch and would otherwise stack a duplicate toolbar with a stale
        # highlight). _build_menus only (re)builds the File/Help menus.
        self._build_language_toolbar()
        self._build_status_bar()
        self.resize(1280, 820)
        # 0.51: size the dock to the translated content at start-up too, not
        # only after a language switch.
        self._adjust_panel_width()
        # 0.01: a minimal phylogenetic-tree icon, also used for the .exe.
        self.setWindowIcon(app_icon())
        self._update_title()
        self._show_hint(self._tr("Drop a tree file or a label table here"))

    # -- UI construction ---------------------------------------------------
    def _build_menus(self):
        t = self._tr
        mb = self.menuBar()
        mb.clear()

        # File
        m_file = mb.addMenu(t("File"))
        self.act_open = QAction(t("Import tree file"), self)
        self.act_open.triggered.connect(self._open_dialog)
        m_file.addAction(self.act_open)
        # 1.5: relabel tips from a spreadsheet. Keyboard shortcuts use the
        # standard key sequence objects where they exist.
        self.act_import_labels = QAction(t("Import label annotations"), self)
        self.act_import_labels.triggered.connect(self._import_table_dialog)
        m_file.addAction(self.act_import_labels)
        # 0.07: copy support values from another tree onto the current one by
        # matching clades (set of leaf names); non-matching clades get "*".
        self.act_import_support = QAction(t("Import support"), self)
        self.act_import_support.triggered.connect(self._import_support_dialog)
        m_file.addAction(self.act_import_support)

        # 2.1: all settings (style, language, annotations, open tree) can be
        # written to a JSON file and loaded back later.
        m_file.addSeparator()
        self.act_save_settings = QAction(t("Save settings"), self)
        self.act_save_settings.setShortcut(QKeySequence.StandardKey.Save)
        self.act_save_settings.triggered.connect(self._save_settings_dialog)
        m_file.addAction(self.act_save_settings)
        # 0.55: "Save as" always asks for a new file and makes it the active
        # settings file; later edits (incl. Ctrl+S) go to that new file.
        self.act_save_settings_as = QAction(t("Save settings as"), self)
        self.act_save_settings_as.triggered.connect(
            self._save_settings_as_dialog)
        m_file.addAction(self.act_save_settings_as)
        self.act_load_settings = QAction(t("Load settings"), self)
        self.act_load_settings.triggered.connect(self._load_settings_dialog)
        m_file.addAction(self.act_load_settings)

        # 0.04: the Export submenu was moved below "Load settings".
        m_file.addSeparator()
        m_export = m_file.addMenu(t("Export"))
        self.act_export_png = QAction(t("Export as PNG"), self)
        self.act_export_png.triggered.connect(lambda: self._open_export_dialog("png"))
        m_export.addAction(self.act_export_png)
        self.act_export_jpg = QAction(t("Export as JPEG"), self)
        self.act_export_jpg.triggered.connect(lambda: self._open_export_dialog("jpg"))
        m_export.addAction(self.act_export_jpg)
        self.act_export_svg = QAction(t("Export as SVG"), self)
        self.act_export_svg.triggered.connect(lambda: self._open_export_dialog("svg"))
        m_export.addAction(self.act_export_svg)
        self.act_export_pdf = QAction(t("Export as PDF"), self)
        self.act_export_pdf.triggered.connect(lambda: self._open_export_dialog("pdf"))
        m_export.addAction(self.act_export_pdf)
        m_export.addSeparator()
        self.act_export_newick = QAction(t("Export as Newick"), self)
        self.act_export_newick.triggered.connect(self._export_newick)
        m_export.addAction(self.act_export_newick)
        m_export.addSeparator()
        # 1.9: the tip labels themselves can be written out as a list/table.
        # The format is chosen explicitly in the save dialog (txt/csv/xlsx).
        self.act_export_labels = QAction(t("Export labels"), self)
        self.act_export_labels.triggered.connect(self._export_labels)
        m_export.addAction(self.act_export_labels)

        # 0.23: Analysis menu -- sits between File and Help. Holds the Theta
        # (population mutation parameter) calculation.
        m_analysis = mb.addMenu(t("Analysis"))
        # 0.39: menu labels are now just the metric names (no "Calculate"
        # prefix, no trailing ellipsis), in both locales.
        self.act_theta = QAction(t("Theta"), self)
        self.act_theta.triggered.connect(self._open_theta_dialog)
        m_analysis.addAction(self.act_theta)
        self.act_eqp_ic = QAction(t("EQP-IC"), self)
        self.act_eqp_ic.triggered.connect(self._open_eqp_ic_dialog)
        m_analysis.addAction(self.act_eqp_ic)
        # 0.52: BioGeoBEARS ancestral-area pie visualisation.
        self.act_biogeo = QAction(t("BioGeoBEARS pies"), self)
        self.act_biogeo.triggered.connect(self._open_biogeo_dialog)
        m_analysis.addAction(self.act_biogeo)

        # Help
        m_help = mb.addMenu(t("Help"))
        self.act_about = QAction(t("About"), self)
        self.act_about.triggered.connect(self._show_about)
        m_help.addAction(self.act_about)
        # 0.40: "Citation" shows a dialog with the clickable project URL.
        self.act_citation = QAction(t("Citation"), self)
        self.act_citation.triggered.connect(self._show_citation)
        m_help.addAction(self.act_citation)
        # Place Analysis immediately before Help: File | Analysis | Help.
        mb.insertMenu(m_help.menuAction(), m_analysis)

    # -- actions -----------------------------------------------------------
    def _open_theta_dialog(self):
        """Open the Theta calculation dialog (Analysis -> Calculate Theta...)."""
        from .theta_dialog import ThetaDialog
        # The dialog reports the result path; we then open it in a fresh window
        # with theta colouring auto-applied. Capture the Translator/origin here.
        dlg = ThetaDialog(
            self, self._tr,
            lambda path: open_theta_result_in_new_window(
                path, self.translator, self))
        dlg.show()

    def _open_eqp_ic_dialog(self):
        """Open the EQP-IC analysis dialog (Analysis -> Calculate EQP-IC...)."""
        from .eqp_ic_dialog import EqpIcDialog
        # The dialog runs the EQP-IC pipeline and, on success, opens the
        # annotated tree in a fresh window coloured by EQP-IC.
        dlg = EqpIcDialog(
            self, self._tr,
            lambda path: open_eqp_ic_result_in_new_window(
                path, self.translator, self))
        dlg.show()

    # -- 0.52 BioGeoBEARS --------------------------------------------------
    def _open_biogeo_dialog(self):
        """Import BioGeoBEARS RDS results + dated tree, then render pies."""
        from .biogeo_dialog import BiogeoDialog
        dlg = BiogeoDialog(self, self._tr, self._on_biogeo_loaded)
        dlg.show()

    def _on_biogeo_loaded(self, result, tree_path):
        """Receive a loaded BiogeoResult: load its tree and enable pies."""
        # Load the dated tree into this window.
        try:
            self.load_file(tree_path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(
                self, self._tr("BioGeoBEARS"),
                self._tr("Failed to load tree: %s") % exc)
            return
        self.style.biogeo_data = result.to_dict()
        self.style.biogeo_active_model = result.active_model
        self.style.biogeo_enabled = True
        self.style.biogeo_area_names = list(result.area_names)
        self.style.biogeo_area_colors = list(result.area_colors)
        self.panel.set_biogeo_data(result)
        self.panel.sync_from_style()
        self.panel.style = self.style
        self._rebuild(fit=True)
        self._mark_dirty()
        self.statusBar().showMessage(
            self._tr("BioGeoBEARS: %d models, %d areas") %
            (len(result.model_names()), result.n_areas), 4000)

    def _on_biogeo_model_changed(self, name):
        """Switch the active model and rebuild the pies."""
        if not name:
            return
        self.style.biogeo_active_model = name
        self._on_style_change({
            "biogeo_active_model": name,
        })

    # -- file / tree loading ------------------------------------------------
    def _open_dialog(self):
        t = self._tr
        path, _ = QFileDialog.getOpenFileName(
            self,
            t("Open Tree or Settings"),
            "",
            t("Tree files (*.nwk *.tre *.newick *.nex *.nexus *.nxs *.phy);;"
              "Settings files (*.phyloclear *.phcproj *.json);;All files (*.*)"),
        )
        if not path:
            return
        if settings_mod.is_project_path(path):
            # 0.01: opening a settings file resumes the tree it belongs to.
            self.load_project(path)
        else:
            self.load_file(path)

    def _import_support_dialog(self):
        """Load a source tree and copy its support values onto the current tree.

        Matching is by unrooted bipartition (0.11), so the two trees may be
        rooted or ordered differently; a clade that appears as the complement
        in the source is still the same edge and receives the source's support.
        Only genuinely conflicting clades are marked "*". The result is an
        extra support column that is shown immediately and survives export.
        """
        t = self._tr
        if self.current_tree is None:
            QMessageBox.warning(self, t("Error"), t("No tree loaded"))
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            t("Import Support — choose the source tree file"),
            self._io_folder(),
            t("Tree files (*.nwk *.tre *.newick *.nex *.nexus *.nxs *.phy);;"
              "All files (*.*)"),
        )
        if not path:
            return
        try:
            sources = load_tree_file(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, t("Error"),
                                 "%s\n%s" % (t("Failed to load tree:"), exc))
            return
        if not sources:
            QMessageBox.warning(self, t("Error"),
                                t("Failed to load tree:") + " (empty)")
            return
        source = sources[0]
        source_has_support = any(
            n.support is not None for n in source.nodes
            if n.is_internal and not n.is_root)
        if not source_has_support:
            QMessageBox.information(
                self, t("Import support"),
                t("Source tree has no support values to import."))
            return
        label = os.path.splitext(os.path.basename(path))[0]
        stats = import_support(self.current_tree, source, label)
        # Show the imported column right away: enable support display and tick
        # the new field alongside whatever the tree already had.
        base = list(self.style.support_fields or [])
        if "imported" not in base:
            base.append("imported")
        self.style.support_fields = base
        self.style.show_support = True
        self.panel.set_support_fields(self.current_tree.support_fields, base)
        self.panel.sync_from_style()
        self._rebuild(fit=False)
        msg = t("Imported support from %s: %d matched, %d nodes marked *") % (
            os.path.basename(path), stats["matched"], stats["starred"])
        if stats["matched"] == 0:
            msg += "\n" + t("No clades matched between the two trees.")
        only_t, only_s = leaf_name_difference(self.current_tree, source)
        if only_t or only_s:
            msg += "\n" + t(
                "Leaf names differ between the two trees; the import is partial.")
        self.statusBar().showMessage(msg, 10000)

    def _delete_imported_support(self):
        """0.61: remove every imported support value from the current tree."""
        t = self._tr
        if self.current_tree is None:
            QMessageBox.warning(self, t("Error"), t("No tree loaded"))
            return
        removed = 0
        for node in self.current_tree.nodes:
            if "imported" in (getattr(node, "support_metrics", None) or {}):
                node.support_metrics.pop("imported", None)
                removed += 1
        self.current_tree.support_fields = [
            (key, label) for key, label in
            (getattr(self.current_tree, "support_fields", None) or [])
            if key != "imported"]
        self.style.support_fields = [
            key for key in (self.style.support_fields or [])
            if key != "imported"]
        thresholds = dict(getattr(self.style, "support_hide_thresholds", None)
                          or {})
        thresholds.pop("imported", None)
        self.style.support_hide_thresholds = thresholds
        self.panel.set_support_fields(
            self.current_tree.support_fields, self.style.support_fields)
        self.panel.sync_from_style()
        self._rebuild(fit=False)
        self.statusBar().showMessage(
            t("Removed imported support from %d nodes") % removed, 10000)

    def _io_folder(self):
        """Folder used to pre-fill save/export dialogs.

        The first save/export goes next to the loaded tree file; every later
        one goes to the directory of the previous successful save/export.
        """
        if self._last_io_dir:
            return self._last_io_dir
        if self.tree_path:
            return os.path.dirname(os.path.abspath(self.tree_path))
        return ""

    def _remember_io_dir(self, path):
        """Record ``path``'s directory so the next save/export starts there."""
        if not path:
            return
        d = os.path.dirname(os.path.abspath(path))
        if d:
            self._last_io_dir = d

    def _default_export_path(self, ext):
        """Pre-fill the save dialog with the loaded tree's name + right suffix."""
        stem = "PhyloClear_tree"
        if self.tree_path:
            stem = os.path.splitext(os.path.basename(self.tree_path))[0]
        return os.path.join(self._io_folder(), "%s.%s" % (stem, ext))

    def _prepare_export(self):
        """Clear transient highlights so they are not baked into the image.

        Mirrors what the old per-format export actions did before rendering.
        """
        self._clear_search_highlight()
        self.canvas.clear_hover()

    def _open_export_dialog(self, default_ext=None):
        if self.current_tree is None:
            QMessageBox.warning(self, self._tr("Error"), self._tr("No tree loaded"))
            return
        # 0.15: a single dialog chooses format + range (whole tree or a
        # rubber-band selection) + margin, then renders via export_scene.
        from .export_dialog import ExportDialog
        # Close any previously opened (non-modal) export dialog so its canvas
        # connections are torn down before we add new ones.
        prev = getattr(self, "_export_dlg", None)
        if prev is not None:
            try:
                prev.close()
            except Exception:  # noqa: BLE001
                pass
        dlg = ExportDialog(
            self, self.canvas, self._tr, default_ext=default_ext,
            default_path_fn=self._default_export_path,
            on_prepare_export=self._prepare_export,
        )
        # Route the canvas crop gesture back into the dialog. The dialog is
        # shown modelessly (show(), not exec()): a modal exec() keeps swallowing
        # canvas mouse events even while hidden, so the rubber-band crop gesture
        # and the post-selection re-display of the dialog become unreliable.
        # Connections are torn down when the dialog is actually closed.
        cancel_handler = lambda: dlg.on_crop_done(None)
        self.canvas.cropSelected.connect(dlg.on_crop_done)
        self.canvas.cropCancelled.connect(cancel_handler)

        def _cleanup(_result=None):
            try:
                self.canvas.cropSelected.disconnect(dlg.on_crop_done)
            except Exception:  # noqa: BLE001 - already disconnected
                pass
            try:
                self.canvas.cropCancelled.disconnect(cancel_handler)
            except Exception:  # noqa: BLE001
                pass

        dlg.finished.connect(_cleanup)
        self._export_dlg = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _export_newick(self):
        if self.current_tree is None:
            QMessageBox.warning(self, self._tr("Error"), self._tr("No tree loaded"))
            return
        t = self._tr
        path, _ = QFileDialog.getSaveFileName(
            self,
            t("Export as Newick"),
            self._default_export_path("nwk"),
            t("Newick files (*.nwk *.tre *.newick);;All files (*.*)"),
        )
        if not path:
            return
        label_map = {}
        if self.annotations.is_loaded():
            # Write the labels that are drawn on screen (a tip whose row has no
            # value for the selected columns keeps its original name).
            for leaf in self.current_tree.leaves:
                text = self.annotations.label_for(leaf.name)
                if text:
                    label_map[leaf.name] = text
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(self.current_tree.to_newick(label_map or None))
            self._remember_io_dir(path)
            self.statusBar().showMessage("OK: " + path, 5000)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, t("Export failed:"), str(exc))

    def _label_rows(self):
        """(label in the tree file, label drawn on screen) for every tip."""
        if self.current_tree is None:
            return []
        rows = []
        for leaf in self.current_tree.leaves:
            original = leaf.name or ""
            displayed = self.renderer.display_name(leaf) or original
            rows.append((original, displayed))
        return rows

    def _export_labels(self):
        """Write the tip labels as an Excel workbook by default.

        The dialog also offers plain text and CSV; whatever the user picks, the
        directory of the file written is remembered for the next save/export.
        """
        if self.current_tree is None:
            QMessageBox.warning(self, self._tr("Error"), self._tr("No tree loaded"))
            return
        t = self._tr
        filters = t("Excel workbooks (*.xlsx);;Text files (*.txt);;CSV files (*.csv)")
        path, selected = QFileDialog.getSaveFileName(
            self, t("Export Labels"), self._default_export_path("xlsx"), filters)
        if not path:
            return
        path, fmt = normalise_path(path, selected)
        headers = (t("Original label"), t("Displayed label"))
        rows = self._label_rows()
        try:
            export_labels(path, rows, fmt=fmt, headers=headers)
            self._remember_io_dir(path)
            self.statusBar().showMessage(
                "%s: %s  |  %d %s" % (
                    t("Labels exported"), path, len(rows), t("tips")), 8000)
        except (LabelExportError, OSError) as exc:
            QMessageBox.critical(self, t("Export failed:"), str(exc))

    # -- settings files / projects (0.01) ----------------------------------
    def _save_settings(self, path):
        """Write a settings file bound to the tree currently open."""
        t = self._tr
        path = settings_mod.normalise_path(path)
        try:
            data = settings_mod.collect(self, project_path=path)
            settings_mod.save_settings(path, data)
        except (OSError, ValueError) as exc:  # noqa: BLE001
            QMessageBox.critical(
                self, t("Error"),
                "%s\n%s" % (t("Failed to save settings:"), exc))
            return False
        self.project_path = path
        self._project_tree_path = self.tree_path
        self._remember_io_dir(path)
        self._dirty = False
        self.statusBar().showMessage(
            "%s: %s" % (t("Project saved"), path), 8000)
        self._update_title()
        return True

    def _save_settings_dialog(self):
        """Save settings: silent overwrite once bound, otherwise ask (0.55).

        Ctrl+S (and the File > Save settings action) should never interrupt a
        user who already has a settings file.  The very first save — and the
        explicit "Save settings as" action — still open a file dialog.
        """
        if self.project_path:
            return self._save_settings(self.project_path)
        return self._save_settings_as_dialog()

    def _save_settings_as_dialog(self):
        """Always prompt for a path; subsequent saves target the new file."""
        t = self._tr
        stem = "PhyloClear_project"
        if self.tree_path:
            stem = os.path.splitext(os.path.basename(self.tree_path))[0]
        default = os.path.join(self._io_folder(), stem + settings_mod.PROJECT_EXT)
        path, _ = QFileDialog.getSaveFileName(
            self, t("Save Settings As"), default,
            t("Settings files (*.phyloclear *.phcproj *.json);;All files (*.*)"))
        if not path:
            return False
        return self._save_settings(path)

    def _load_settings_dialog(self):
        t = self._tr
        path, _ = QFileDialog.getOpenFileName(
            self, t("Load Settings"), "",
            t("Settings files (*.phyloclear *.phcproj *.json);;All files (*.*)"))
        if not path:
            return False
        return self.load_project(path)

    def load_project(self, path):
        """Open a settings file: restore its tree AND every visual setting.

        This is the 0.01 meaning of "save settings": tree 1 gets one file,
        tree 2 gets another, and opening either resumes that exact tree.
        """
        t = self._tr
        try:
            # 0.56: migrate() fills in fields added since the file was saved
            # and converts a handful of values whose meaning changed, so a
            # project from ANY earlier release loads with current defaults.
            data = settings_mod.migrate(
                settings_mod.validate(settings_mod.load_settings(path)))
            ok = self.apply_settings(
                data, base_dir=os.path.dirname(os.path.abspath(path)))
        except (OSError, ValueError, TypeError, AttributeError,
                KeyError, IndexError) as exc:
            # 0.56: KeyError/IndexError from a malformed or hand-edited old
            # project must show a clean error, never crash the application.
            QMessageBox.critical(
                self, t("Error"),
                "%s\n%s" % (t("Failed to load settings:"), exc))
            return False
        if ok:
            self.project_path = path
            self._project_tree_path = self.tree_path
            self._dirty = False
            self.statusBar().showMessage(
                "%s: %s" % (t("Project loaded"), path), 8000)
            self._update_title()
        return ok

    def apply_settings(self, data, base_dir=None):
        """Restore a snapshot produced by :func:`settings.collect`.

        ``base_dir`` is the folder holding the settings file: the tree path is
        stored both absolute and relative, so a moved project still finds its
        tree. Order matters: the tree must be open before the label table
        (header auto-detection compares the first row against real tips), and
        the style is applied last because loading a tree resets the default
        support metrics.
        """
        if not isinstance(data, dict):
            return False
        t = self._tr
        language = data.get("language")
        if language in ("en", "zh_CN"):
            self.translator.set_language(language)

        tree_path = settings_mod.resolve_tree_path(data, base_dir)
        newick = data.get("tree_newick")
        trees = None
        if isinstance(newick, str) and newick.strip():
            try:
                trees = [parse_newick_string(newick)]
            except (ValueError, TypeError, AttributeError) as exc:  # noqa: BLE001
                trees = None
                self.statusBar().showMessage(
                    "%s %s" % (t("Saved tree snapshot unreadable:"), exc), 8000)
        if trees and getattr(trees[0], "leaves", None):
            # 0.22: rebuild the tree from the saved Newick so a manual re-root
            # / sort / rotation is restored exactly. Keep the project bound to
            # the original tree_path for identity and relative-path resolution.
            self.trees = trees
            if isinstance(tree_path, str) and tree_path:
                self.tree_path = tree_path
            self._update_file_label()
            self._search_edit.clear()
            self._search_status.setText("")
            self._set_current_tree(0)
        elif isinstance(tree_path, str) and tree_path and os.path.isfile(tree_path):
            self.load_file(tree_path)
        elif isinstance(tree_path, str) and tree_path:
            self.statusBar().showMessage(
                "%s %s" % (t("Tree file not found:"), tree_path), 8000)

        # 0.57: restore the keyed support metrics / editable names before the
        # style and panel are applied, so thresholds and checkboxes keep
        # pointing at the same clades after a save + reload.
        self._restore_support_fields(data)

        # 0.56: annotation settings are restored even when the spreadsheet
        # file is missing (e.g. a project moved to another machine).  Older
        # versions skipped the WHOLE block, silently losing the column
        # selection, separator and sync flags.  The config is remembered so
        # that a table imported later can pick it up.
        ann_data = data.get("annotations") or {}
        if not isinstance(ann_data, dict):
            ann_data = {}
        table_path = ann_data.get("path")
        has_table = isinstance(table_path, str) and os.path.isfile(table_path)
        self._pending_annotation_settings = dict(ann_data) if ann_data else {}
        if has_table:
            self.load_table(table_path)
        ann = self.annotations
        sheet = ann_data.get("sheet")
        if (has_table and isinstance(sheet, str) and sheet != ann.sheet
                and sheet in ann.sheets):
            ann.set_sheet(sheet, tree=self.current_tree)
        if "has_header" in ann_data:
            ann.set_has_header(bool(ann_data["has_header"]),
                               tree=self.current_tree)
        if "header_auto" in ann_data:
            ann._header_auto = bool(ann_data["header_auto"])
        if "selected_columns" in ann_data:
            try:
                ann.set_columns(list(ann_data["selected_columns"]),
                                tree=self.current_tree)
            except (TypeError, ValueError):
                pass
        if "separator" in ann_data:
            ann.set_separator(str(ann_data["separator"]),
                              tree=self.current_tree)
        ann.set_sync_format(bool(ann_data.get("sync_format", True)))
        sync = self.panel.annot_sync
        sync.blockSignals(True)
        sync.setChecked(bool(ann_data.get("auto_sync", True)))
        sync.blockSignals(False)
        if sync.isChecked() and has_table:
            self._install_table_watch()
        self.panel.set_annotations(ann, tree=self.current_tree)

        style_data = data.get("style") or {}
        if isinstance(style_data, dict):
            # 0.56: also tolerate wrong types from hand-edited / very old
            # files — a str where a list was expected used to reach the
            # renderer and raise during drawing.
            known = {k: v for k, v in style_data.items()
                     if isinstance(k, str) and hasattr(self.style, k)}
            self.style.update(**known)
            self._coerce_legacy_style(self.style)
        self.panel.sync_from_style()
        # 0.52: restore the data-driven parts of the BioGeoBEARS panel (model
        # combo + area colour/name rows) from the project's embedded result.
        if getattr(self.style, "biogeo_data", None):
            try:
                from ..biogeo import BiogeoResult
                result = BiogeoResult.from_dict(self.style.biogeo_data)
                if result is not None:
                    result.active_model = getattr(
                        self.style, "biogeo_active_model", "") or result.active_model
                    # The style fields are the user-edited source of truth for
                    # names/colours; the embedded result only supplies the
                    # model matrices. Prefer the edited values on restore.
                    edited_names = getattr(self.style, "biogeo_area_names", None)
                    edited_colors = getattr(self.style, "biogeo_area_colors", None)
                    if isinstance(edited_names, list) and edited_names:
                        result.area_names = list(edited_names)
                    if isinstance(edited_colors, list) and edited_colors:
                        result.area_colors = list(edited_colors)
                    self.panel.set_biogeo_data(result)
                    self.panel.sync_from_style()
            except Exception:
                pass
        fields = (getattr(self.current_tree, "support_fields", []) or []
                  if self.current_tree is not None else [])
        self.panel.set_support_fields(fields, self.style.support_fields)
        # Branch ordering is a tree operation, not just a style flag.
        if (self.current_tree is not None
                and self.style.branch_order != "default"):
            self._on_branch_order(self.style.branch_order)

        geom = data.get("geometry")
        if isinstance(geom, (list, tuple)) and len(geom) == 4:
            try:
                self.setGeometry(*[int(v) for v in geom])
            except (TypeError, ValueError):
                pass
        if self.current_tree is not None:
            self._rebuild(fit=False)
        self._update_title()
        return True

    # 2.1's global auto-save / auto-restore is deliberately NOT used by 0.01:
    # a settings file belongs to exactly one tree. These two helpers remain
    # only so old files and external tools can still be read.
    def save_last_settings(self):
        """Legacy: write the per-user snapshot (unused by the app)."""
        try:
            settings_mod.save_settings(
                settings_mod.default_settings_path(), settings_mod.collect(self))
            return True
        except (OSError, ValueError):
            return False

    def restore_last_settings(self):
        """Legacy: read the per-user snapshot (unused by the app)."""
        path = settings_mod.default_settings_path()
        if not os.path.isfile(path):
            return False
        try:
            return self.apply_settings(
                settings_mod.migrate(settings_mod.load_settings(path)))
        except (OSError, ValueError, TypeError, AttributeError):
            return False

    def _on_scale_bar_moved(self, dx, dy):
        """Mirror a scale-bar drag into the style and the panel.

        Deliberately cheap: this runs on every mouse-move of a drag, so the
        expensive bounding-box / pan-room refresh is deferred to mouse-up.
        """
        self.panel.set_scale_bar_position(dx, dy)

    def _on_support_legend_moved(self, dx, dy):
        """Mirror a colorbar (legend) drag into the style (persist for export).

        Cheap like :meth:`_on_scale_bar_moved`: the renderer already wrote the
        offset into the shared style; this only refreshes the status hint.
        """
        self.style.support_legend_offset_x = dx
        self.style.support_legend_offset_y = dy
        self.statusBar().showMessage(
            "%s: %g, %g px" % (self._tr("Legend position"), dx, dy), 3000)

    def _on_scale_bar_drag_finished(self):
        """Once per drag: make the moved bar part of the fit/pan extent."""
        rect = self.renderer.scene.itemsBoundingRect()
        if rect.isValid():
            self.renderer.content_rect = rect.adjusted(-24.0, -24.0, 24.0, 24.0)
        self.canvas.ensure_pan_room()
        self.statusBar().showMessage(
            "%s: %g, %g px" % (self._tr("Scale bar position"),
                               self.style.scale_bar_offset_x,
                               self.style.scale_bar_offset_y), 3000)
        self._mark_dirty()

    # -- drag & drop -------------------------------------------------------
    # Anything dropped anywhere on the window is accepted: trees open as usual,
    # spreadsheets reload/import the tip labels.
    def dragEnterEvent(self, event):
        if event.mimeData() and event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData() and event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        urls = event.mimeData().urls() if event.mimeData() else []
        paths = [u.toLocalFile() for u in urls if u.toLocalFile()]
        if paths:
            for path in paths:
                self._handle_dropped_path(path)
            event.acceptProposedAction()
            return
        event.ignore()

    def _handle_dropped_path(self, path):
        if settings_mod.is_project_path(path):
            # 0.01: dropping a settings file resumes its tree + settings.
            self.load_project(path)
        elif is_table_file(path):
            self.load_table(path)
        elif self.current_tree is not None:
            # 2.0: dropping a tree while one is already open used to replace
            # it. Keep the current tree and open the new file in a new window.
            open_tree_in_new_window(path, self.translator, self)
        else:
            self.load_file(path)

    # -- label annotations (1.5) -------------------------------------------
    # The tip labels can be replaced by rows of a spreadsheet whose first
    # column holds the labels as they appear in the tree file.
    def _import_table_dialog(self):
        t = self._tr
        path, _ = QFileDialog.getOpenFileName(
            self,
            t("Import Label Table"),
            "",
            t("Spreadsheet files (*.xlsx *.xlsm *.csv *.tsv *.txt);;"
              "All files (*.*)"),
        )
        if path:
            self.load_table(path)

    def load_table(self, path):
        """Import (or re-import) an annotation table from ``path``."""
        try:
            self.annotations.load(path, tree=self.current_tree)
        except (TableError, OSError, ValueError) as exc:  # noqa: BLE001
            QMessageBox.critical(
                self, self._tr("Error"),
                "%s\n%s" % (self._tr("Failed to load table:"), exc))
            return
        # ``labelsChanged`` has already refreshed the panel and redrawn the
        # tree; all that is left is the watch for external edits.
        self._install_table_watch()
        self.statusBar().showMessage(
            "%s  |  %s" % (self._tr("Labels updated from %s") % path,
                           self._match_text()), 8000)
        self._mark_dirty()

    def _reload_table(self):
        """Manual "Reload table" button."""
        try:
            self.annotations.reload(tree=self.current_tree)
        except (TableError, OSError, ValueError) as exc:  # noqa: BLE001
            QMessageBox.critical(
                self, self._tr("Error"),
                "%s\n%s" % (self._tr("Failed to load table:"), exc))
            return
        self._table_signature = self._table_signature_of()
        self.statusBar().showMessage(
            "%s  |  %s" % (
                self._tr("Labels updated from %s") % self.annotations.path,
                self._match_text()), 5000)
        self._mark_dirty()

    def _clear_table(self):
        """Forget the table: tips show the labels read from the tree file."""
        watched = self._table_watcher.files()
        if watched:
            self._table_watcher.removePaths(watched)
        self._poll_timer.stop()
        self._sync_timer.stop()
        self._table_signature = None
        self.annotations.clear()
        self.statusBar().showMessage(self._tr("Label table cleared"), 4000)
        self._mark_dirty()

    def _set_auto_sync(self, enabled):
        if enabled:
            self._install_table_watch()
        else:
            watched = self._table_watcher.files()
            if watched:
                self._table_watcher.removePaths(watched)
            self._poll_timer.stop()
            self._sync_timer.stop()
        self._mark_dirty()

    def _set_has_header(self, flag):
        try:
            self.annotations.set_has_header(bool(flag), tree=self.current_tree)
        except (TableError, OSError, ValueError) as exc:  # noqa: BLE001
            QMessageBox.critical(
                self, self._tr("Error"),
                "%s\n%s" % (self._tr("Failed to load table:"), exc))
            return
        self._mark_dirty()

    def _set_table_sheet(self, name):
        try:
            self.annotations.set_sheet(name, tree=self.current_tree)
        except (TableError, OSError, ValueError) as exc:  # noqa: BLE001
            QMessageBox.critical(
                self, self._tr("Error"),
                "%s\n%s" % (self._tr("Failed to load table:"), exc))
            return
        self._mark_dirty()

    def _set_label_columns(self, indices):
        self.annotations.set_columns(indices, tree=self.current_tree)
        self._mark_dirty()

    def _set_label_separator(self, text):
        self.annotations.set_separator(text, tree=self.current_tree)
        self._mark_dirty()

    def _set_sync_format(self, enabled):
        """Copy the spreadsheet's bold / italic / colour onto the labels."""
        self.annotations.set_sync_format(bool(enabled))
        self.statusBar().showMessage(
            self._tr("Table formatting applied") if enabled
            else self._tr("Table formatting ignored"), 4000)
        self._mark_dirty()

    def _on_labels_changed(self):
        """Redraw after any change of the label table."""
        if self.current_tree is not None and self.annotations.is_loaded():
            self.annotations.refresh_match(self.current_tree)
        self.panel.set_annotations(self.annotations)
        self._rebuild(fit=False)

    def _match_text(self):
        return self._tr("%d of %d tip labels matched") % (
            self.annotations.matched, self.annotations.tip_count)

    # -- watching the file on disk ----------------------------------------
    def _table_signature_of(self):
        path = self.annotations.path
        if not path or not os.path.isfile(path):
            return None
        try:
            stat = os.stat(path)
        except OSError:
            return None
        return (stat.st_mtime_ns, stat.st_size)

    def _install_table_watch(self):
        """Watch the table file so external edits refresh the labels."""
        path = self.annotations.path
        if not path:
            return
        self._table_signature = self._table_signature_of()
        if not self.panel.annot_sync.isChecked():
            return
        watched = [p for p in self._table_watcher.files() if p != path]
        if watched:
            self._table_watcher.removePaths(watched)
        try:
            self._table_watcher.addPath(path)
        except Exception:  # noqa: BLE001 - watcher quota, ignore
            pass
        # The polling timer is the safety net: some editors (Excel included)
        # write a temporary file and move it over the original, which Qt's
        # watcher can miss entirely.
        if not self._poll_timer.isActive():
            self._poll_timer.start()

    def _on_table_file_changed(self, path):
        if self.annotations.path and path != self.annotations.path:
            return
        # Debounce: writers touch the file several times per save.
        self._sync_timer.start()

    def _poll_table(self):
        if not self.annotations.path or not self.panel.annot_sync.isChecked():
            self._poll_timer.stop()
            return
        signature = self._table_signature_of()
        if signature is None or signature == self._table_signature:
            return
        self._reload_table_from_disk()

    def _reload_table_from_disk(self):
        """Re-read the table and keep going if it is still being written."""
        signature = self._table_signature_of()
        if signature is None:
            # File missing for the moment (rename-based save); the poller will
            # notice once it reappears.
            return
        try:
            self.annotations.reload(tree=self.current_tree)
        except Exception:  # noqa: BLE001 - transient read error while saving
            return
        self._table_signature = signature
        self._install_table_watch()
        self.statusBar().showMessage(
            "%s  |  %s" % (
                self._tr("Labels updated from %s") % self.annotations.path,
                self._match_text()), 5000)

    def _set_layout(self, mode):
        self.style.layout_mode = mode
        self.panel.set_layout_mode(mode)
        # 0.18: keep the current pan/zoom instead of re-fitting. Re-fitting
        # (fit=True) calls fitInView, which — because the canvas is aligned
        # top-left — slammed the tree into the top-left corner every time the
        # layout style was switched (e.g. rectangular -> cladogram). Topology,
        # leaf count and the user's viewpoint are unchanged by a style switch,
        # so it must behave exactly like re-rooting / rotation / sorting.
        self._rebuild(fit=False)

    def _build_language_toolbar(self):
        tb = QToolBar(self._tr("Language"), self)
        tb.setMovable(False)
        tb.setFloatable(False)
        self.addToolBar(tb)
        self.lang_zh = QAction("中文", self)
        self.lang_zh.setCheckable(True)
        self.lang_zh.triggered.connect(
            lambda: self.translator.set_language("zh_CN")
        )
        tb.addAction(self.lang_zh)
        self.lang_en = QAction("English", self)
        self.lang_en.setCheckable(True)
        self.lang_en.triggered.connect(
            lambda: self.translator.set_language("en")
        )
        tb.addAction(self.lang_en)
        self._sync_language_checks()

    def _sync_language_checks(self):
        self.lang_en.setChecked(self.translator.language == "en")
        self.lang_zh.setChecked(self.translator.language == "zh_CN")

    def _show_about(self):
        t = self._tr
        box = QMessageBox(self)
        box.setWindowTitle(t("About PhyloClear"))
        # 0.01: show the same minimal tree icon used by the window / exe.
        box.setIconPixmap(self.windowIcon().pixmap(64, 64))
        # 0.01: 关于内容改为 软件名+版本 / 名称全称展开 / 中文副标题。
        # 全称展开中 Phylo 与 C L E A R 各自加粗并增大字号（即 PhyloClear 的由来）。
        # 0.72: Annotation -> Analysing（用户指定新全称）。
        expansion = (
            "<b><span style='font-size:1.3em'>Phylo</span></b>genetic tree "
            "<b><span style='font-size:1.3em'>C</span></b>ustomization, "
            "<b><span style='font-size:1.3em'>L</span></b>ayout, "
            "<b><span style='font-size:1.3em'>E</span></b>diting, "
            "<b><span style='font-size:1.3em'>A</span></b>nalysing &amp; "
            "<b><span style='font-size:1.3em'>R</span></b>endering"
        )
        box.setText(
            "<h2>%s v%s</h2>"
            "<p>%s</p>"
            % (
                __app_name__,
                __version__,
                expansion,
            )
        )
        # 0.72: 关于框中的所有文字都可选中并复制（鼠标拖选 + 键盘 Ctrl+C）。
        # QMessageBox 内部 QLabel 默认只有 LinksAccessibleByMouse，且无键盘焦点；
        # 遍历设置 flags 与 focusPolicy，覆盖版本标题和全称展开两段文字。
        for label in box.findChildren(QLabel):
            label.setTextInteractionFlags(
                Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard
            )
            label.setFocusPolicy(Qt.StrongFocus)
        box.exec()

    def _show_citation(self):
        """0.40: show the citation URL in a dialog, clickable to a browser.

        0.39 opened the browser directly from the menu; the user asked for an
        intermediate window that displays the address and lets them decide
        whether to follow the link.
        """
        t = self._tr
        dialog = QDialog(self)
        dialog.setWindowTitle(t("Citation"))
        dialog.setMinimumWidth(420)
        layout = QVBoxLayout(dialog)
        link = QLabel(
            '<a href="%s" style="color:#2F6B8A;">%s</a>'
            % (PHYLOCLEAR_URL, PHYLOCLEAR_URL)
        )
        link.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextBrowserInteraction)
        link.setOpenExternalLinks(True)
        layout.addWidget(link)
        close_btn = QPushButton(t("Close"), dialog)
        close_btn.clicked.connect(dialog.accept)
        layout.addWidget(close_btn)
        dialog.exec()

    # -- core logic --------------------------------------------------------
    def _restore_support_fields(self, data):
        """0.57: restore support metric keys, values and editable names.

        A project's Newick snapshot joins an imported support value into the
        internal label with ``/``; reparsing it only produces anonymous
        ``s1``/``s2`` metrics.  0.57 saves the real keyed values and names
        explicitly.  For 0.56-and-older files (which have no such block) we
        remap the slash pair back to ``original``/``imported`` when the saved
        style still refers to the imported metric.
        """
        tree = self.current_tree
        if tree is None:
            return

        labels = []
        raw_labels = data.get("support_field_labels")
        if isinstance(raw_labels, dict):
            labels = [(str(k), str(v)) for k, v in raw_labels.items()]
        elif isinstance(raw_labels, (list, tuple)):
            for item in raw_labels:
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    labels.append((str(item[0]), str(item[1])))
                elif isinstance(item, dict) and "key" in item:
                    labels.append((str(item["key"]),
                                   str(item.get("label", item["key"]))))

        raw_metrics = data.get("support_metrics")
        if isinstance(raw_metrics, dict) and raw_metrics:
            slash_keys = {"s1", "s2", "s3", "s4", "s5", "s6"}
            for node in (getattr(tree, "nodes", None) or []):
                if not getattr(node, "is_internal", False):
                    continue
                metrics = getattr(node, "support_metrics", None)
                if metrics is None:
                    metrics = {}
                    node.support_metrics = metrics
                # Slash-derived keys are artefacts of the Newick snapshot.
                # Drop them first, then re-apply whatever the project saved.
                for key in slash_keys:
                    metrics.pop(key, None)
                for key, indexed in raw_metrics.items():
                    if not isinstance(key, str) or not isinstance(indexed, dict):
                        continue
                    idx = getattr(node, "index", None)
                    value = indexed.get(str(idx), indexed.get(idx))
                    if value is not None:
                        metrics[key] = value

            found = set()
            for node in (getattr(tree, "nodes", None) or []):
                if getattr(node, "is_internal", False):
                    found.update(
                        (getattr(node, "support_metrics", None) or {}).keys())
            label_map = dict(labels)
            fields = []
            for key, label in labels:
                if key in found and all(key != k for k, _ in fields):
                    fields.append((key, label))
            for key, label in (getattr(tree, "support_fields", None) or []):
                if key in found and all(key != k for k, _ in fields):
                    fields.append((key, label))
            for key in sorted(found - {k for k, _ in fields}):
                fields.append((key, key.upper()))
            tree.support_fields = fields
            return

        # Legacy project without a keyed snapshot: the saved style is still
        # authoritative about which metrics the user had selected/thresholded.
        style_data = data.get("style") or {}
        selected = style_data.get("support_fields") or []
        thresholds = style_data.get("support_hide_thresholds") or {}
        if isinstance(selected, str):
            selected = [selected]
        if not isinstance(thresholds, dict):
            thresholds = {}
        if "imported" in selected or "imported" in thresholds:
            current_keys = {
                k for k, _ in (getattr(tree, "support_fields", None) or [])
            }
            if current_keys and current_keys <= {"s1", "s2"}:
                for node in (getattr(tree, "nodes", None) or []):
                    if not getattr(node, "is_internal", False):
                        continue
                    metrics = getattr(node, "support_metrics", None) or {}
                    if "s1" in metrics:
                        metrics["original"] = metrics.pop("s1")
                    if "s2" in metrics:
                        metrics["imported"] = metrics.pop("s2")
                    node.support_metrics = metrics
                tree.support_fields = [
                    ("original", "Original tree support"),
                    ("imported", "Imported support"),
                ]
        if labels:
            label_map = dict(labels)
            tree.support_fields = [
                (key, label_map.get(key, label))
                for key, label in (getattr(tree, "support_fields", None) or [])
            ]

    @staticmethod
    def _coerce_legacy_style(style):
        """Repair field types from old / hand-edited project files (0.56).

        Style fields are restored by a plain ``__dict__.update`` so that any
        new field an older file does not know about keeps its default.  That
        also means a hand-edited file can carry a wrong type; coerce the few
        fields the renderer indexes or iterates so a legacy project can never
        crash drawing.  Values that cannot be interpreted fall back to the
        ``TreeStyle`` default.
        """
        from ..rendering.style import TreeStyle
        defaults = TreeStyle()
        for name in ("support_fields", "support_color_custom_colors",
                     "biogeo_area_names", "biogeo_area_colors"):
            value = getattr(style, name, None)
            if value is None:
                continue
            if not isinstance(value, (list, tuple)):
                setattr(style, name, list(getattr(defaults, name, [])))
        # Threshold map: a scalar in a corrupt file must not break `key in`.
        thr = getattr(style, "support_hide_thresholds", None)
        if thr is not None and not isinstance(thr, dict):
            style.support_hide_thresholds = {}
        # Numeric fields: reject strings that are not numbers.
        for name in ("label_letter_spacing", "support_legend_scale",
                     "label_font_size", "support_font_size",
                     "support_color_custom_segments"):
            value = getattr(style, name, None)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                try:
                    setattr(style, name, type(getattr(defaults, name))(value))
                except (TypeError, ValueError):
                    setattr(style, name, getattr(defaults, name))
        return style

    def load_file(self, path):
        """Load a tree file into THIS window; return True on success (2.0)."""
        try:
            trees = load_tree_file(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, self._tr("Error"),
                                 "%s\n%s" % (self._tr("Failed to load tree:"), exc))
            return False
        if not trees:
            QMessageBox.warning(self, self._tr("Error"),
                                self._tr("Failed to load tree:") + " (empty)")
            return False
        # A project file is bound to its tree. Loading a *different* tree
        # detaches it, so closing the window cannot overwrite that project
        # with settings that belong to another tree.
        if self.project_path and self._project_tree_path:
            if (os.path.normcase(os.path.abspath(path))
                    != os.path.normcase(os.path.abspath(self._project_tree_path))):
                self.project_path = None
                self._project_tree_path = None
        self.trees = trees
        self.tree_path = path
        self._dirty = False
        self._update_file_label()
        # 0.08: a freshly loaded tree invalidates the previous search results.
        self._search_edit.clear()
        self._search_status.setText("")
        self._set_current_tree(0)
        self._show_hint("")
        extra = ""
        if len(getattr(self.current_tree, "support_fields", []) or []) > 1:
            # 1.8: tell the user where to select QP-IC / LQ-IC / EQP-IC or
            # the two halves of an IQ-TREE "100/100" label.
            extra = "  |  " + self._tr(
                "Multiple support metrics detected — choose them in Support Values")
        self.statusBar().showMessage(
            "%s  |  %d taxa%s" % (path, self.current_tree.n_taxa, extra), 8000
        )
        # A table imported before the tree now has labels to match against.
        if self.annotations.is_loaded():
            self.annotations.maybe_recheck_header(self.current_tree)
            self.annotations.refresh_match(self.current_tree)
            self.panel.set_annotations(self.annotations)
            self._rebuild(fit=True)
        self._update_title()
        return True

    @staticmethod
    def _default_support_fields(fields):
        """Which metrics are shown when a tree with several of them is opened.

        QuartetScores (original + three IC scores) starts on the original
        support value, matching what the file itself used to show; IQ-TREE
        starts with both halves of "100/100", also matching the file.
        """
        keys = [key for key, _ in fields]
        if any(key in keys for key in ("qp-ic", "lq-ic", "eqp-ic")):
            return ["original"] if "original" in keys else keys[:1]
        return keys

    def _set_current_tree(self, idx):
        # 0.39: any path that selects a real tree (load_file, project restore
        # from saved Newick, multi-tree switch, ...) goes through here, so this
        # is the single reliable place to hide the empty-canvas drag hint.
        self._show_hint("")
        self.current_tree = self.trees[idx]
        # Remember the child order as read from the file so that "Default"
        # branch ordering can restore it after a sort.
        self.current_tree.snapshot_order()
        # 1.8: the available support metrics belong to this specific tree.
        fields = getattr(self.current_tree, "support_fields", []) or []
        self.style.support_fields = self._default_support_fields(fields)
        self.style.support_show_names = False
        self.panel.set_support_fields(fields, self.style.support_fields)
        self.panel.support_show_names.blockSignals(True)
        self.panel.support_show_names.setChecked(False)
        self.panel.support_show_names.blockSignals(False)
        # 1.7: the label table may have been imported while a different tree
        # was open. Rejudge "first row is a header" against THIS tree's tips
        # so a real data row is never swallowed just because of load order.
        if self.annotations.is_loaded():
            self.annotations.maybe_recheck_header(self.current_tree)
        self._rebuild()

    def _rebuild(self, fit=True):
        if self.current_tree is None:
            return
        # 0.12: the scene is about to be cleared. Restore any transient
        # search colouring and drop the branch hover *while the items live*,
        # otherwise state kept in the old items can never be undone.
        self._clear_search_highlight()
        self.canvas.clear_hover()
        if fit:
            # Loading a new tree genuinely changes the drawing extents: fitting
            # the whole tree is what the user expects there. (Re-rooting,
            # rotation and branch sorting now use fit=False to keep the view.)
            self.renderer.rebuild(self.current_tree, self.style)
            self.canvas.fit_to_window()
            return
        # 2.0: a style-only rebuild (stretch, collapse height, font size,
        # colours, ...) must NOT move the tree on screen. renderer.rebuild()
        # clears the scene and resets sceneRect to the tight content box; Qt
        # then recomputes the scroll range and a saved scroll-bar value no
        # longer maps to the same place (the view jumps to the top-left).
        # Instead remember the scene point at the viewport's TOP-LEFT and pin
        # it there after the rebuild: the visible region stays put as long as
        # the drawing still covers it (i.e. almost always), and only the part
        # that genuinely disappeared (a collapsed clade) shifts out of view.
        canvas = self.canvas
        old_rect = self.renderer.scene.sceneRect()
        top_left = canvas.mapToScene(canvas.viewport().rect().topLeft())
        self.renderer.rebuild(self.current_tree, self.style)
        scene = self.renderer.scene
        content = self.renderer.content_rect
        if old_rect.isValid():
            # Keep the existing panning margin (the "grown" scene rect) so the
            # user can still drag around the tree; only grow right/bottom when
            # the new drawing is larger.
            left, top = old_rect.left(), old_rect.top()
            right = max(old_rect.right(), content.right())
            bottom = max(old_rect.bottom(), content.bottom())
            scene.setSceneRect(QRectF(QPointF(left, top), QPointF(right, bottom)))
        else:
            scene.setSceneRect(content)
        zoom = canvas.transform().m11() or 1.0
        vw = canvas.viewport().width() / zoom
        vh = canvas.viewport().height() / zoom
        canvas.centerOn(top_left.x() + vw / 2.0, top_left.y() + vh / 2.0)

    def _on_node_selected(self, node):
        self.panel.set_selected_node(node)

    def _on_support_label_edited(self, key, text):
        """Rename a support metric on the tree and refresh the canvas.

        0.09: the metric names shown in the "Support Values" chooser are
        editable. When the user edits one we store the new label on the tree's
        ordered ``support_fields`` (so it survives rebuilds and export) and, if
        "Show metric names" is on, rebuild so the canvas reflects it.
        """
        fields = getattr(self.current_tree, "support_fields", None) or []
        new_fields = []
        for k, lbl in fields:
            new_fields.append((k, text) if k == key else (k, lbl))
        self.current_tree.support_fields = new_fields
        # Keep the threshold-row label in the panel in step with the edit.
        tlabel = getattr(self.panel, "support_threshold_labels", {}).get(key)
        if tlabel is not None:
            tlabel.setText(text)
        if (getattr(self.style, "show_support", False)
                and getattr(self.style, "support_show_names", False)):
            self._rebuild(fit=False)

    def _on_style_change(self, updates):
        self._pending_style = updates
        self._style_timer.start()
        self._mark_dirty()

    def _apply_pending_style(self):
        if self._pending_style is None:
            return
        updates = dict(self._pending_style)
        # 2.1: the scale-bar offset is written by dragging on the canvas, not
        # by a panel control. A queued (80 ms debounce) style snapshot may
        # predate the drag, so never let it undo the dragged position.
        updates["scale_bar_offset_x"] = self.style.scale_bar_offset_x
        updates["scale_bar_offset_y"] = self.style.scale_bar_offset_y
        self.style.update(**updates)
        self._pending_style = None
        self._rebuild(fit=False)

    def _on_layout_change(self, mode):
        self._set_layout(mode)

    def _reselect_node(self, node):
        branch = self.renderer.node_to_branch.get(node)
        if branch is not None:
            branch.setSelected(True)
        triangle = self.renderer.node_to_collapse.get(node)
        if triangle is not None:
            triangle.setSelected(True)

    # -- tree operations ---------------------------------------------------
    def _on_stretch(self):
        # Horizontal/vertical stretch changes the tree's proportions. We keep
        # the current zoom/pan so the effect is actually visible: horizontal
        # stretch lengthens the horizontal branch segments (and the scale bar
        # grows with them), vertical stretch lengthens the vertical connectors.
        self._rebuild(fit=False)
        self._mark_dirty()

    def _on_branch_order(self, mode):
        """Branch ordering — sort clades by clade size (number of tips)."""
        if self.current_tree is None:
            return
        self.style.branch_order = mode
        if mode == "ascending":
            self.current_tree.order_clades(descending=False)
        elif mode == "descending":
            self.current_tree.order_clades(descending=True)
        else:
            self.current_tree.restore_order()
        # Re-index so the leaf list (and therefore the y coordinates) follows
        # the new traversal order.
        self.current_tree.index_nodes()
        # 0.11: sorting only permutes the tip rows — topology, leaf count and
        # content size stay the same. Re-fitting (fit=True) called fitInView,
        # which, with the canvas aligned top-left, slammed the tree into the
        # top-left corner. Keep pan/zoom like re-rooting / rotation do.
        self._rebuild(fit=False)
        self._mark_dirty()

    def _on_root_branch(self, node):
        if self.current_tree is None:
            return
        if node is None:
            self.statusBar().showMessage(self._tr("Select a branch/node first"), 4000)
            return
        try:
            if node is self.current_tree.root:
                # Clicking "Root" while the ROOT node (the outgroup node) is
                # selected un-roots the tree: it restores the unrooted,
                # trifurcating-root form (no basal root edge).
                if self.current_tree.unroot():
                    self.statusBar().showMessage(
                        self._tr("Tree unrooted"), 4000)
                return
            if node.parent is None:
                self.statusBar().showMessage(
                    self._tr("Select a branch/node first"), 4000)
                return
            # Root ON THE BRANCH above the selected clade (standard "rooting
            # along a branch", as in FigTree / phytools): a new root is created
            # on that edge. The selected clade stays monophyletic (its members
            # remain one clade) and the new root is bifurcating / resolved.
            #
            # Rooting *at the node itself* would instead make that node the root
            # with three children (its two original children plus the whole
            # former up-side), i.e. a basal polytomy that breaks the clade apart
            # — which is exactly the bug that used to split Russula/Tricholoma.
            self.current_tree.reroot(node, frac=0.5)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, self._tr("Error"), str(exc))
            return
        # 0.08: keep the current pan/zoom instead of re-fitting. Re-fitting
        # calls fitInView, which (because the canvas is aligned top-left)
        # slammed the tree into the top-left corner after every re-root. The
        # topology changed, but the user's viewpoint should not jump.
        self._rebuild(fit=False)
        # The selected node is now a child of the new root and keeps its own
        # branch (so it is drawn with a horizontal segment) — re-highlight it.
        self.panel.set_selected_node(node)
        self._reselect_node(node)
        self._mark_dirty()

    def _on_midpoint_root(self):
        if self.current_tree is None:
            return
        try:
            self.current_tree.midpoint_root()
            self.current_tree.index_nodes()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, self._tr("Error"), str(exc))
            return
        # 0.08: same as _on_root_branch — preserve the current view instead of
        # jumping to the top-left corner (see the comment there).
        self._rebuild(fit=False)
        self._mark_dirty()

    def _on_unroot(self):
        """0.64: 'Cancel rooting' — make the tree unrooted (trifurcating root).

        Uses Tree.unroot() (the same model operation behind EQP-IC's
        auto-unroot) but exposes it directly, without requiring the root node
        to be selected.  As with rerooting, the viewport must not jump.
        """
        if self.current_tree is None:
            return
        try:
            changed = self.current_tree.unroot()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, self._tr("Error"), str(exc))
            return
        if not changed:
            self.statusBar().showMessage(
                self._tr("Tree already unrooted"), 4000)
            return
        self.current_tree.index_nodes()
        self._rebuild(fit=False)
        self._mark_dirty()
        self.statusBar().showMessage(self._tr("Tree unrooted"), 4000)

    def _toggle_panel_float(self):
        """0.64: restore the native dock's float action in the custom bar."""
        self.dock.setFloating(not self.dock.isFloating())

    # -- rotation / collapse (1.4) ----------------------------------------
    def _on_rotate(self, node):
        """Rotation — flip the selected node / its child subtrees."""
        if self.current_tree is None:
            return
        if node is None or len(node.children) < 2:
            self.statusBar().showMessage(
                self._tr("Select a branching node first"), 4000)
            return
        # Flipping only swaps the order of the node's immediate children (each
        # of which is an entire subtree), so topology, clade membership and
        # branch lengths are untouched.
        self.current_tree.rotate(node)
        self.current_tree.index_nodes()
        self._rebuild(fit=False)
        self.panel.set_selected_node(node)
        self._reselect_node(node)
        self._mark_dirty()

    def _on_collapse(self, node):
        """Collapse the selected clade into a triangle."""
        if self.current_tree is None:
            return
        if node is None or len(node.children) == 0:
            self.statusBar().showMessage(
                self._tr("Select a branching node first"), 4000)
            return
        label = node.collapse_label
        if label is None:
            label = node.name or ""
        self.current_tree.set_collapsed(node, True, label=label)
        self._rebuild(fit=False)
        self._mark_dirty()
        self.panel.set_selected_node(node)
        self._reselect_node(node)

    def _on_expand(self, node):
        """Expand the selected collapsed clade again."""
        if self.current_tree is None or node is None:
            return
        if not node.collapsed:
            return
        self.current_tree.set_collapsed(node, False)
        self._rebuild(fit=False)
        self.panel.set_selected_node(node)
        self._reselect_node(node)
        self._mark_dirty()

    def _on_expand_all(self):
        if self.current_tree is None:
            return
        if self.current_tree.expand_all():
            if self.panel.selected_node is not None:
                self.panel.set_selected_node(self.panel.selected_node)
            self._rebuild(fit=False)
            self._mark_dirty()

    def _on_collapse_label(self, node, text):
        """Rename the label printed next to a collapsed clade's triangle."""
        if self.current_tree is None or node is None:
            return
        if self.current_tree.set_collapse_label(node, text):
            self._rebuild(fit=False)
            self._mark_dirty()

    # -- language / title --------------------------------------------------
    def _on_language_changed(self, language):
        self._build_menus()
        self.panel.retranslate()
        self._adjust_panel_width()
        self.dock.setWindowTitle("")
        self._update_title()
        self._sync_language_checks()
        self._retranslate_status_bar()
        # 2.0: the empty-canvas hint was translated only once at start-up,
        # so switching to English left the Chinese text on screen.
        if self.current_tree is None:
            self._show_hint(self._tr("Drop a tree file or a label table here"))

    def resizeEvent(self, event):
        """0.51: keep the right dock readable at every window size."""
        super().resizeEvent(event)
        self._adjust_panel_width()

    def _adjust_panel_width(self):
        """Keep every translated label visible in the right dock.

        Older builds measured the content only after a language switch and
        then capped the width at 760 px, so a narrow window or a long English
        label could clip controls. 0.51 measures the full layout every time
        the language or the window changes and applies the width to both the
        panel and the dock. The guard prevents the resulting layout pass from
        recursing back into this method.
        """
        if getattr(self, "_adjusting_panel_width", False):
            return
        content = getattr(self.panel, "_content", None)
        if content is None:
            return
        self._adjusting_panel_width = True
        try:
            self.panel._update_content_width()
            w = self.panel.preferred_width()
            if w <= 0:
                return
            # 0.67: the panel itself caps the measurement at 600 px.  Keep the
            # two minimums in sync so Qt never re-expands the dock via its
            # sizeHint, and actively resize the dock to the measured width —
            # setMinimumWidth alone could not shrink an already-wide dock.
            w = min(w, self.panel._PREFERRED_WIDTH_CAP)
            self.panel.setMinimumWidth(w)
            self.dock.setMinimumWidth(w)
            try:
                self.resizeDocks([self.dock], [int(w)],
                                 Qt.Orientation.Horizontal)
            except Exception:
                pass  # floating / mid-dock state — the minimum width still applies
            # The new minimum only takes effect once the layout is recomputed.
            QApplication.processEvents()
        finally:
            self._adjusting_panel_width = False

    def _update_title(self):
        # 0.14: 去掉树文件内嵌树名（如 NEXUS 的 tree_1），避免干扰文件名展示；
        # 版本号统一加 v 前缀（PhyloClear v0.14）。
        title = "%s v%s" % (__app_name__, __version__)
        if self.project_path:
            title += " - [%s]" % os.path.basename(self.project_path)
        self.setWindowTitle(title)

    def _show_hint(self, text):
        self.canvas.show_empty_hint(text)

    # -- status bar: file name + search (0.08) -----------------------------
    def _build_status_bar(self):
        """Build the bottom bar: file name (left), search box, transient message."""
        t = self._tr
        self._status_widget = QWidget(self)
        h = QHBoxLayout(self._status_widget)
        h.setContentsMargins(8, 2, 8, 2)
        h.setSpacing(4)

        # Current tree file name — click to open its containing folder (0.08).
        self._file_label = _ClickableLabel(t("No file"))
        self._file_label.setObjectName("file_label")
        self._file_label.setStyleSheet(
            "QLabel#file_label{color:#2F6B8A;text-decoration:underline;}")
        self._file_label.setToolTip(t("Click to open the folder containing this file"))
        self._file_label._on_click = self._on_file_label_clicked
        h.addWidget(self._file_label)

        # Label search box (0.08): find and centre a tip label by its text.
        self._search_label = QLabel(t("Search"))
        h.addWidget(self._search_label)
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText(t("Search labels…"))
        self._search_edit.setMaximumWidth(200)
        self._search_edit.textChanged.connect(self._on_search_text_changed)
        self._search_edit.returnPressed.connect(self._on_search_next)
        h.addWidget(self._search_edit)
        self._search_prev = QPushButton(t("Find previous"))
        self._search_prev.clicked.connect(self._on_search_prev)
        h.addWidget(self._search_prev)
        self._search_next = QPushButton(t("Find next"))
        self._search_next.clicked.connect(self._on_search_next)
        h.addWidget(self._search_next)
        self._search_status = QLabel("")
        self._search_status.setMinimumWidth(72)
        h.addWidget(self._search_status)

        h.addStretch(1)

        self._status_msg = QLabel("")
        self._status_msg.setStyleSheet("color:#708293;")
        h.addWidget(self._status_msg)

        self.statusBar().addWidget(self._status_widget, 1)
        self._update_file_label()

    def _flash(self, text, timeout=6000):
        """Show a transient message in the right part of the status bar."""
        if getattr(self, "_status_msg", None) is None:
            return
        # Keep the bar single-line: a multi-line message (e.g. the import
        # support summary) would otherwise overflow the fixed-height strip.
        self._status_msg.setText(str(text).replace("\n", "  "))
        if self._flash_timer is None:
            self._flash_timer = QTimer(self)
            self._flash_timer.setSingleShot(True)
            self._flash_timer.timeout.connect(
                lambda: self._status_msg.setText(""))
        if timeout and timeout > 0:
            self._flash_timer.start(int(timeout))
        else:
            self._flash_timer.stop()

    def _update_file_label(self):
        """Reflect the currently loaded tree file in the status bar."""
        if self.tree_path:
            self._file_label.setText(
                self._tr("Current file:") + os.path.basename(self.tree_path))
            self._file_label.setToolTip(
                "%s\n%s" % (
                    self._tr("Click to open the folder containing this file"),
                    os.path.abspath(self.tree_path)))
        else:
            self._file_label.setText(self._tr("No file"))
            self._file_label.setToolTip(
                self._tr("Click to open the folder containing this file"))

    def _on_file_label_clicked(self, _event):
        """Open the folder containing the current tree file in Explorer."""
        if not self.tree_path:
            return
        folder = os.path.dirname(os.path.abspath(self.tree_path))
        if folder and os.path.isdir(folder):
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        else:
            self._flash(self._tr("Folder not found"))

    # -- search (0.08) -----------------------------------------------------
    def _on_search_text_changed(self, text):
        # 0.12: always restore the PREVIOUS highlight before the match list
        # changes. Otherwise labels highlighted for an earlier query are no
        # longer in _search_matches and stay red/orange forever.
        self._clear_search_highlight()
        query = (text or "").strip()
        self._search_query = query
        self._search_matches = []
        self._search_index = -1
        if self.current_tree is not None and query:
            q = query.lower()
            for leaf in self.current_tree.leaves:
                disp = self.renderer.display_name(leaf) or leaf.name or ""
                name = leaf.name or ""
                if (q in (disp or "").lower()) or (q in (name or "").lower()):
                    self._search_matches.append(leaf)
        if not self._search_matches:
            self._search_status.setText("" if not query else self._tr("No match"))
            return
        self._search_index = 0
        self._goto_search(self._search_index, center=True)

    def _on_search_next(self):
        if not self._search_matches:
            return
        self._search_index = (self._search_index + 1) % len(self._search_matches)
        self._goto_search(self._search_index, center=True)

    def _on_search_prev(self):
        if not self._search_matches:
            return
        self._search_index = (self._search_index - 1) % len(self._search_matches)
        self._goto_search(self._search_index, center=True)

    def _goto_search(self, index, center=True):
        node = self._search_matches[index]
        self._search_status.setText(
            self._tr("Match %d of %d") % (index + 1, len(self._search_matches)))
        self._flash_search_highlight()
        if center and self.canvas is not None:
            # Centre on the tip label: a little to the right of the branch end so
            # the label (drawn just right of the tip) sits comfortably in view.
            pos = self.renderer.node_pos(node)
            self.canvas.centerOn(pos.x() + 6.0, pos.y())

    def _flash_search_highlight(self, duration_ms=1500):
        """Briefly highlight ONLY the active match, then fade back.

        0.12: 0.09/0.11 coloured *every* match (active red, the rest orange),
        which painted labels the user never searched for; and the restore pass
        iterated the *current* match list, so any query change or clearing of
        the box left the old colours behind permanently. Now we record exactly
        the items we touched and restore those, independent of the match list.
        """
        # Always start from a clean slate (previous search / previous match).
        self._clear_search_highlight()
        matches = getattr(self, "_search_matches", None)
        if not matches or not (0 <= self._search_index < len(matches)):
            return
        node = matches[self._search_index]
        color = QColor("#d40000")
        for item in (self.renderer.node_to_text.get(node) or []):
            if not hasattr(item, "setDefaultTextColor"):
                continue
            try:
                # A table-synced label carries explicit ``color:`` in its
                # HTML runs, so setDefaultTextColor alone would not make the
                # highlight visible. Remember its document and paint a
                # foreground char format over the whole text instead.
                rich = self.renderer._label_runs(node) is not None
                html = item.document().toHtml() if rich else None
                old_color = item.defaultTextColor()
                old_z = item.zValue()
                item.setDefaultTextColor(color)
                if rich:
                    fmt = QTextCharFormat()
                    fmt.setForeground(color)
                    cursor = QTextCursor(item.document())
                    cursor.select(QTextCursor.SelectionType.Document)
                    cursor.mergeCharFormat(fmt)
                item.setZValue(6)
            except RuntimeError:
                # The scene was rebuilt and the item is already deleted.
                continue
            self._search_highlighted.append(
                (item, node, old_color, old_z, html))
        if not self._search_highlighted:
            return
        if self._search_flash_timer is None:
            self._search_flash_timer = QTimer(self)
            self._search_flash_timer.setSingleShot(True)
            self._search_flash_timer.timeout.connect(self._clear_search_highlight)
        self._search_flash_timer.start(int(duration_ms))

    def _clear_search_highlight(self):
        """Restore exactly the labels that were recoloured, then forget them."""
        if self._search_flash_timer is not None:
            self._search_flash_timer.stop()
        records = self._search_highlighted
        self._search_highlighted = []
        for item, node, old_color, old_z, html in records:
            try:
                if html is not None:
                    self.renderer.restore_label_appearance(item, node)
                item.setDefaultTextColor(old_color)
                item.setZValue(old_z)
            except RuntimeError:
                # Item went away with a scene.clear(); nothing to restore.
                pass

    def _retranslate_status_bar(self):
        """Re-apply translations to the status-bar widgets on a language switch."""
        t = self._tr
        if self.tree_path:
            self._file_label.setText(
                t("Current file:") + os.path.basename(self.tree_path))
        else:
            self._file_label.setText(t("No file"))
        self._file_label.setToolTip(t("Click to open the folder containing this file"))
        self._search_label.setText(t("Search"))
        self._search_edit.setPlaceholderText(t("Search labels…"))
        self._search_prev.setText(t("Find previous"))
        self._search_next.setText(t("Find next"))
        if self._search_matches and self._search_index >= 0:
            self._search_status.setText(
                t("Match %d of %d") % (self._search_index + 1,
                                       len(self._search_matches)))
        elif not self._search_query:
            self._search_status.setText("")
        else:
            self._search_status.setText(t("No match"))

    # -- unsaved-changes / auto-save (0.22) --------------------------------
    def _mark_dirty(self):
        """Flag the document as having unsaved changes.

        Once a project has been saved at least once (``project_path`` set), the
        change is also queued for a silent auto-save, so the user never has to
        re-save by hand.
        """
        if not self._dirty:
            self._dirty = True
        if self.project_path:
            self._schedule_autosave()

    def _schedule_autosave(self):
        if self._autosave_timer is None:
            self._autosave_timer = QTimer(self)
            self._autosave_timer.setSingleShot(True)
            self._autosave_timer.timeout.connect(self._commit_autosave)
        self._autosave_timer.start(500)

    def _commit_autosave(self):
        if not self.project_path or not self._dirty:
            return
        self._save_settings(self.project_path)

    def closeEvent(self, event):
        # 0.22: if there are unsaved changes and no project file is bound yet,
        # ask the user whether to save before closing.
        # 0.55: nothing worth saving when no tree was ever imported — don't
        # nag on the window close button in that case.
        if (self._dirty and not self.project_path
                and self.current_tree is not None):
            choice = QMessageBox.question(
                self, self._tr("Unsaved changes"),
                self._tr("Save changes to the project before closing?"),
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel)
            if choice == QMessageBox.StandardButton.Cancel:
                event.ignore()
                return
            if choice == QMessageBox.StandardButton.Save:
                if not self._save_settings_dialog():
                    # The save dialog was cancelled (or failed): keep the
                    # window open so the work is not lost.
                    event.ignore()
                    return
        # 0.01: write the latest settings back into the OPEN project file,
        # but only while it is still bound to the same tree. There is no
        # global snapshot that could mix up "tree 1" and "tree 2". 0.22: the
        # snapshot now also carries the tree topology (re-rooting etc.).
        current = (os.path.normcase(os.path.abspath(self.tree_path))
                   if self.tree_path else None)
        saved = (os.path.normcase(os.path.abspath(self._project_tree_path))
                 if self._project_tree_path else None)
        # Equal (including both None) means the window still edits the tree
        # this project was saved for.
        if self.project_path and current == saved:
            try:
                settings_mod.save_settings(
                    self.project_path,
                    settings_mod.collect(self,
                                         project_path=self.project_path))
            except (OSError, ValueError):
                pass
        # 2.0: drop the strong reference while the QObject is still alive
        # (a destroyed() lambda would already point at a deleted C++ object).
        if self in _EXTRA_WINDOWS:
            _EXTRA_WINDOWS.remove(self)
        super().closeEvent(event)
