"""Per-tree "settings files" (PhyloClear projects), version 0.01 / 0.12.

A settings file is **bound to one tree**.  It is plain UTF-8 JSON and stores:

* the tree file it belongs to (absolute path *plus* a path relative to the
  settings file, so a project can be moved together with its tree);
* the complete :class:`~phyloclear.rendering.style.TreeStyle` (layout, stretch,
  colours, fonts, support metrics, scale-bar length and its dragged offset);
* interface language and window geometry;
* the label-annotation configuration (table path, sheet, header flag, selected
  columns, separator, format sync and auto sync);
* 0.57: keyed support-metric values per clade and the editable metric names,
  so an imported support column keeps its identity after a save/reload.

Opening such a file reopens that tree and restores every setting, so tree A and
tree B can each have their own file and be picked up later exactly where they
were left.  Exit also writes the current state back into the *open* project
file (never into a global profile), which keeps "continue editing" seamless.

Applying a file is done in :meth:`MainWindow.apply_settings`, since it needs to
talk to widgets; this module only handles the data and the file I/O.
"""

import json
import os
import sys

from . import __app_name__, __version__

__all__ = [
    "SettingsError", "FORMAT_VERSION", "PROJECT_EXT", "PROJECT_EXTS",
    "collect", "save_settings", "load_settings", "validate", "migrate",
    "is_project_path", "normalise_path", "resolve_tree_path",
    "default_settings_path", "suggested_path",
]

FORMAT_VERSION = 2
# 0.12: the settings (project) file extension is now ".phyloclear".
PROJECT_EXT = ".phyloclear"
# Older ".phcproj" (0.01~0.11) and ".json" (2.1) files remain *readable* so
# existing projects keep working; new files are always written with
# PROJECT_EXT.
PROJECT_EXTS = (PROJECT_EXT, ".phcproj", ".json")


class SettingsError(ValueError):
    """The settings file is missing, unreadable or not a PhyloClear file."""


def is_project_path(path):
    """True for a settings/project file (as opposed to a tree or a table)."""
    return os.path.splitext(str(path))[1].lower() in PROJECT_EXTS


def normalise_path(path):
    """Append ``.phyloclear`` unless the user typed a known extension."""
    if os.path.splitext(path)[1].lower() in PROJECT_EXTS:
        return path
    return path + PROJECT_EXT


def _collect_support_metrics(tree):
    """0.57: keyed support values, indexed by the tree's postorder node order.

    The Newick snapshot joins an imported support value into the internal
    label with ``/``, so reparsing it only yields anonymous ``s1``/``s2``
    metrics.  Storing the real keys here keeps ``original`` / ``imported``
    (and their thresholds) attached to the same clades after a reload.
    """
    result = {}
    if tree is None:
        return result
    for node in (getattr(tree, "nodes", None) or []):
        if not getattr(node, "is_internal", False):
            continue
        idx = getattr(node, "index", None)
        if idx is None:
            continue
        for key, value in (getattr(node, "support_metrics", None) or {}).items():
            if not isinstance(key, str) or value is None:
                continue
            if isinstance(value, (str, int, float, bool)):
                safe = value
            else:
                safe = str(value)
            result.setdefault(key, {})[str(idx)] = safe
    return result


def collect(window, project_path=None):
    """Snapshot the current state of ``window`` as a JSON-safe dictionary.

    ``project_path`` (when saving) lets us also store the tree path relative to
    the settings file, which survives moving both files to another folder.
    """
    # Once a window has a project open, collect() is deterministic even when
    # called without an explicit path (e.g. by the exit handler / tests).
    project_path = project_path or getattr(window, "project_path", None)
    ann = window.annotations
    panel = window.panel
    geom = window.geometry()
    style = {}
    for key, value in window.style.to_dict().items():
        if isinstance(value, (str, int, float, bool, type(None),
                              list, tuple, dict)):
            style[key] = value
    tree_path = getattr(window, "tree_path", None)
    tree = getattr(window, "current_tree", None)
    data = {
        "format": FORMAT_VERSION,
        "kind": "%s settings" % __app_name__,
        "app": __app_name__,
        "app_version": __version__,
        "language": window.translator.language,
        "style": style,
        "geometry": [geom.x(), geom.y(), geom.width(), geom.height()],
        "tree_path": tree_path,
        "tree_name": getattr(tree, "name", None),
        # 0.22: the current tree *topology* (rooting, branch order, rotation)
        # is captured as Newick so a manual re-root / sort / rotation survives
        # a save + reload. The stored tree_path is still the file the project
        # belongs to; opening a project rebuilds the tree from this snapshot
        # (falling back to tree_path if the snapshot is missing / unreadable).
        "tree_newick": tree.to_newick() if tree is not None else None,
        # 0.57: keep the identity and editable names of every support metric.
        # Without these the slash-joined Newick snapshot reparses as s1/s2 and
        # loses both the imported metric and its threshold/checkbox state.
        "support_field_labels": [
            [str(key), str(label)]
            for key, label in (getattr(tree, "support_fields", None) or [])
            if isinstance(key, str)
        ],
        "support_metrics": _collect_support_metrics(tree),
        "annotations": {
            "path": ann.path,
            "sheet": ann.sheet,
            "has_header": bool(ann.has_header),
            "header_auto": bool(getattr(ann, "_header_auto", False)),
            "selected_columns": list(ann.selected_columns),
            "separator": ann.separator,
            "sync_format": bool(ann.sync_format),
            "auto_sync": bool(panel.annot_sync.isChecked()),
        },
    }
    if project_path and tree_path:
        try:
            data["tree_path_relative"] = os.path.relpath(
                os.path.abspath(tree_path),
                os.path.dirname(os.path.abspath(project_path)))
        except (OSError, ValueError):  # different drives etc.
            pass
    return data


def resolve_tree_path(data, base_dir=None):
    """Find the tree a settings file refers to (relative path wins on move)."""
    path = data.get("tree_path")
    if isinstance(path, str) and os.path.isfile(path):
        return path
    rel = data.get("tree_path_relative")
    if isinstance(rel, str) and base_dir:
        candidate = os.path.normpath(os.path.join(base_dir, rel))
        if os.path.isfile(candidate):
            return candidate
    return path if isinstance(path, str) else None


def save_settings(path, data):
    """Atomically write ``data`` to ``path``."""
    if not isinstance(data, dict):
        raise SettingsError("settings data must be a dictionary")
    folder = os.path.dirname(os.path.abspath(path))
    if folder:
        os.makedirs(folder, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)
    return path


def load_settings(path):
    """Read a settings file; raise :class:`SettingsError` on bad content."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise SettingsError(str(exc)) from exc
    if not isinstance(data, dict):
        raise SettingsError("settings file is not a JSON object")
    return data


def validate(data):
    """Guard against opening an arbitrary JSON file as a project."""
    if not isinstance(data, dict):
        raise SettingsError("settings file is not a JSON object")
    if data.get("app") != __app_name__ or not isinstance(data.get("style"), dict):
        raise SettingsError("Settings file is not a PhyloClear project")
    return data


# ---------------------------------------------------------------------------
# 0.56: explicit forward-compatibility layer
# ---------------------------------------------------------------------------
# Older projects are loaded by ``validate()`` then ``migrate()``.  A project
# written by ANY earlier version keeps working because:
#   * only *known* style keys are applied (see MainWindow.apply_settings), so
#     fields added after that version simply keep their current defaults;
#   * this function fills in missing top-level / annotation keys and converts
#     the handful of fields whose meaning changed over the releases;
#   * unknown keys in a NEWER file are preserved, never dropped, so a project
#     saved by a future PhyloClear can still be opened here without losing
#     data it does not understand yet.
#
# When adding a new style field in a future release: give it a default in
# ``TreeStyle.__init__`` and, if its meaning changes later, add a conversion
# here guarded by the app version of the incoming file.  Never rename a field
# in place — add a new one and migrate the old value into it.

# Fields whose default is a list (an old file may have a scalar or be missing).
_LIST_FIELDS = (
    "support_fields", "support_color_custom_colors",
    "biogeo_area_names", "biogeo_area_colors",
)

# 0.49-0.59 shipped grey-blue *defaults* for the tree itself.  Projects saved
# in that window persist these exact values even when the user never touched
# a colour control, so simply changing TreeStyle's defaults would leave old
# projects grey. 0.60 maps only those exact legacy defaults to black; any
# other explicitly chosen colour is preserved verbatim.
_LEGACY_TREE_GREYS = {
    "branch_color": "#4A5A6A",
    "branch_length_color": "#2C3E50",
    "support_color": "#2C3E50",
    "label_color": "#2C3E50",
    "node_color": "#333333",
}


def _migrate_style(style, app_version):
    """Return a copy of ``style`` with legacy values normalised."""
    if not isinstance(style, dict):
        return {}
    result = dict(style)
    ver = str(app_version or "")
    try:
        major_minor = tuple(int(p) for p in ver.split(".")[:2])
    except (ValueError, AttributeError):
        major_minor = (0, 0)

    custom = result.get("support_color_custom_colors")
    if (isinstance(custom, list) and len(custom) == 3
            and all(c is not None for c in custom)):
        # 0.47 "one colour per bin" -> 0.48+ boundary list.
        result["support_color_custom_colors"] = [
            custom[0], None, None, custom[-1]]

    for key in _LIST_FIELDS:
        if key in result and not isinstance(result[key], (list, tuple)):
            result[key] = []
    if "support_hide_thresholds" in result and not isinstance(
            result["support_hide_thresholds"], dict):
        result["support_hide_thresholds"] = {}
    if major_minor <= (0, 59):
        for key, legacy in _LEGACY_TREE_GREYS.items():
            value = result.get(key)
            if isinstance(value, str) and value.strip().upper() == legacy:
                result[key] = "#000000"
    return result


def migrate(data):
    """Upgrade a loaded project snapshot to the current in-memory shape.

    Pure function: never mutates ``data``, so the caller's dict (and the file
    on disk) stays untouched.  Safe to call on any version, including one
    written by a *newer* PhyloClear — unknown keys are passed through.
    """
    if not isinstance(data, dict):
        return data
    result = dict(data)
    result["app_version"] = data.get("app_version") or ""
    result["format"] = data.get("format", FORMAT_VERSION)

    style = _migrate_style(data.get("style") or {}, result["app_version"])
    # Fill in any field the current TreeStyle knows about but this file does
    # not: this is what makes a project from ANY older release load cleanly.
    try:
        from .rendering.style import TreeStyle
        defaults = TreeStyle().to_dict()
        for key, value in defaults.items():
            if key not in style:
                style[key] = value
    except Exception:  # pragma: no cover - import cycle guard
        pass
    result["style"] = style

    # 0.57: support-metric metadata. Projects saved before 0.57 have neither
    # key, so both default to empty and the legacy remap in MainWindow keeps
    # the old slash-snapshot files usable.
    labels = data.get("support_field_labels")
    pairs = []
    if isinstance(labels, dict):
        pairs = [[str(k), str(v)] for k, v in labels.items()]
    elif isinstance(labels, (list, tuple)):
        for item in labels:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                pairs.append([str(item[0]), str(item[1])])
            elif isinstance(item, dict) and "key" in item:
                pairs.append([
                    str(item["key"]),
                    str(item.get("label", item["key"])),
                ])
    result["support_field_labels"] = pairs

    metrics = data.get("support_metrics")
    clean_metrics = {}
    if isinstance(metrics, dict):
        for key, indexed in metrics.items():
            if not isinstance(key, str) or not isinstance(indexed, dict):
                continue
            values = {}
            for idx, value in indexed.items():
                if isinstance(value, (str, int, float, bool)):
                    values[str(idx)] = value
            if values:
                clean_metrics[key] = values
    result["support_metrics"] = clean_metrics

    annotations = data.get("annotations")
    if not isinstance(annotations, dict):
        annotations = {}
    ann_defaults = {
        "path": None, "sheet": None, "has_header": True,
        "header_auto": False, "selected_columns": [], "separator": " ",
        "sync_format": True, "auto_sync": True,
    }
    merged = dict(ann_defaults)
    merged.update(annotations)
    result["annotations"] = merged
    return result


def default_settings_path():
    """Legacy per-user path (2.1 auto-save). Kept for compatibility only.

    0.01 does **not** auto-save or auto-restore a global snapshot: settings
    belong to an explicitly saved, per-tree project file.
    """
    override = os.environ.get("PHYLOCLEAR_SETTINGS_PATH")
    if override:
        return override
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, __app_name__, "settings.json")


def suggested_path(tree_path=None):
    """Default filename offered by the "Save settings" dialog.

    Named after the tree so "tree 1" and "tree 2" naturally get two different
    settings files sitting next to their trees.
    """
    if tree_path:
        folder = os.path.dirname(os.path.abspath(tree_path))
        stem = os.path.splitext(os.path.basename(tree_path))[0]
        return os.path.join(folder, stem + PROJECT_EXT)
    try:
        base = os.path.dirname(os.path.abspath(sys.argv[0]))
    except Exception:  # pragma: no cover - defensive
        base = os.getcwd()
    return os.path.join(base, "%s_settings%s" % (__app_name__, PROJECT_EXT))
