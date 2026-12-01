"""BioGeoBEARS RDS result loading and region-probability aggregation.

PhyloClear 0.53.

BioGeoBEARS writes one RDS per model.  The object contains the marginal
probability of each geographic state at the top of each branch.  States are
combinations of a small number of areas (e.g. with 3 areas: null, A, B, C,
AB, AC, BC, ABC).

For drawing pies we want the *marginal probability of each area*, which is
the sum of the probabilities of every state that contains that area.  This
module:

* reads one or many ``res_*.rds`` files through the pure-Python ``rdata``
  package (no R installation required),
* discovers the area count / state encodings from the result object,
* aggregates state probabilities into per-area marginal probabilities,
* keeps model metadata (log-likelihood, parameters) for the UI,
* and exposes a stable ``BiogeoResult`` container that the renderer and
  the settings layer can use.

The row index of the probability matrix follows the tree's node order used
by BioGeoBEARS: rows 0..n_tips-1 are the tips (in Newick order), rows
n_tips..n_nodes-1 are internal nodes.  The caller supplies the tree and the
mapping is produced by :func:`map_rows_to_nodes`.
"""

from __future__ import annotations

import glob
import math
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

_TOP_KEY = "ML_marginal_prob_each_state_at_branch_top_AT_node"
_BOTTOM_KEY = "ML_marginal_prob_each_state_at_branch_bottom_below_node"
_STATES_KEY = "all_geog_states_list_usually_inferred_from_areas_maxareas"
_LL_KEY = "total_loglikelihood"

# Fallback palette for up to 12 areas.  Deliberately distinct and reasonably
# printable; users can override every colour in the UI.
DEFAULT_AREA_COLORS = [
    "#E8734A",  # warm orange-red
    "#4C9BE8",  # blue
    "#5FB87A",  # green
    "#C36BD1",  # purple
    "#E3B23C",  # gold
    "#37B7C3",  # teal
    "#D45C8A",  # pink
    "#7A86D6",  # indigo
    "#8FBF5A",  # lime
    "#D98C3F",  # amber
    "#9B6FC4",  # violet
    "#5A8F7A",  # pine
]


class BiogeoError(ValueError):
    """Raised when an RDS result cannot be interpreted."""


def _read_rds(path):
    try:
        import rdata  # type: ignore
    except Exception as exc:  # pragma: no cover - dependency guard
        raise BiogeoError(
            "The 'rdata' package is required to read BioGeoBEARS .rds files."
        ) from exc
    try:
        return rdata.read_rds(path)
    except Exception as exc:
        raise BiogeoError("Failed to read RDS: %s" % path) from exc


def _area_codes_from_states(states) -> List[Tuple[int, ...]]:
    """Turn the R 'states' list into area-code tuples.

    The first entry is the null range (masked) and is represented as ``()``.
    Each other entry is an array of integer area indices, 0-based.
    """
    codes: List[Tuple[int, ...]] = []
    for item in states:
        try:
            arr = np.asarray(item).ravel()
        except Exception:
            arr = np.asarray([])
        if arr.size and not np.ma.is_masked(arr[0]):
            try:
                vals = tuple(int(v) for v in arr.tolist() if v is not None)
            except (TypeError, ValueError):
                vals = ()
        else:
            vals = ()
        codes.append(vals)
    return codes


def infer_area_count(states) -> int:
    """Return the number of geographic areas encoded in ``states``."""
    codes = _area_codes_from_states(states)
    max_area = -1
    for code in codes:
        for a in code:
            max_area = max(max_area, a)
    return max_area + 1


def aggregate_area_probabilities(matrix: np.ndarray,
                                 states) -> np.ndarray:
    """Aggregate state probabilities into per-area marginal probabilities.

    Returns an array of shape ``(n_nodes, n_areas)``.  The null state (empty
    tuple) is not assigned to any area.  Rows whose state probabilities are
    all NaN produce all-NaN area values.
    """
    mat = np.asarray(matrix, dtype=float)
    codes = _area_codes_from_states(states)
    n_areas = infer_area_count(states)
    if mat.ndim != 2 or mat.shape[1] != len(codes):
        raise BiogeoError(
            "Probability matrix shape %s does not match %d states"
            % (mat.shape, len(codes))
        )
    out = np.zeros((mat.shape[0], n_areas), dtype=float)
    for col, code in enumerate(codes):
        for area in code:
            if 0 <= area < n_areas:
                out[:, area] += mat[:, col]
    return out


def model_name_from_path(path: str) -> str:
    """Derive a short model name from a filename like ``res_DECj.rds``."""
    base = os.path.basename(path)
    stem = os.path.splitext(base)[0]
    if stem.lower().startswith("res_"):
        stem = stem[4:]
    return stem or base


@dataclass
class BiogeoModel:
    """One BioGeoBEARS model's data."""

    name: str
    path: str
    area_probs: np.ndarray                 # (n_nodes, n_areas) branch top
    state_probs: np.ndarray                # (n_nodes, n_states) raw, top
    log_likelihood: Optional[float] = None
    params: Dict[str, float] = field(default_factory=dict)
    # 0.52: root-side (branch bottom) pies, only drawn if the user disables
    # "hide root-side pie". May contain NaN rows (the root has no bottom).
    area_probs_bottom: Optional[np.ndarray] = None

    def area_prob_for_node(self, row: int) -> Optional[np.ndarray]:
        if row < 0 or row >= self.area_probs.shape[0]:
            return None
        values = self.area_probs[row]
        if np.all(np.isnan(values)):
            return None
        return values


@dataclass
class BiogeoResult:
    """A loaded BioGeoBEARS dataset (one tree, one or many models)."""

    models: Dict[str, BiogeoModel]
    n_areas: int
    n_nodes: int
    area_names: List[str]
    area_colors: List[str]
    active_model: str = ""

    def model_names(self) -> List[str]:
        return list(self.models.keys())

    def current(self) -> Optional[BiogeoModel]:
        if not self.models:
            return None
        if self.active_model in self.models:
            return self.models[self.active_model]
        return next(iter(self.models.values()))

    def set_active(self, name: str) -> bool:
        if name in self.models:
            self.active_model = name
            return True
        return False

    def ensure_area_lists(self):
        """Extend area_names/colors to n_areas with defaults if needed."""
        while len(self.area_names) < self.n_areas:
            self.area_names.append("区域 %d" % len(self.area_names))
        while len(self.area_colors) < self.n_areas:
            idx = len(self.area_colors) % len(DEFAULT_AREA_COLORS)
            self.area_colors.append(DEFAULT_AREA_COLORS[idx])
        self.area_names = self.area_names[:self.n_areas]
        self.area_colors = self.area_colors[:self.n_areas]

    def to_dict(self) -> dict:
        """Serialise to a JSON-safe dict for project files."""
        models = {}
        for name, m in self.models.items():
            models[name] = {
                "name": m.name,
                "path": m.path,
                "area_probs": _clean(m.area_probs).tolist(),
                "state_probs": _clean(m.state_probs).tolist(),
                "area_probs_bottom": (_clean(m.area_probs_bottom).tolist()
                                      if m.area_probs_bottom is not None
                                      else None),
                "log_likelihood": m.log_likelihood,
                "params": dict(m.params),
            }
        return {
            "models": models,
            "n_areas": self.n_areas,
            "n_nodes": self.n_nodes,
            "area_names": list(self.area_names),
            "area_colors": list(self.area_colors),
            "active_model": self.active_model,
        }

    @staticmethod
    def from_dict(data: dict) -> Optional["BiogeoResult"]:
        if not isinstance(data, dict) or not data.get("models"):
            return None
        models: Dict[str, BiogeoModel] = {}
        for name, raw in data["models"].items():
            try:
                area = np.asarray(raw.get("area_probs", []), dtype=float)
                state = np.asarray(raw.get("state_probs", []), dtype=float)
            except Exception:
                continue
            bottom = raw.get("area_probs_bottom")
            bottom_arr = (np.asarray(bottom, dtype=float)
                          if bottom is not None else None)
            models[name] = BiogeoModel(
                name=raw.get("name", name),
                path=raw.get("path", ""),
                area_probs=area,
                state_probs=state,
                log_likelihood=raw.get("log_likelihood"),
                params=dict(raw.get("params") or {}),
                area_probs_bottom=bottom_arr,
            )
        if not models:
            return None
        result = BiogeoResult(
            models=models,
            n_areas=int(data.get("n_areas", 0)) or 1,
            n_nodes=int(data.get("n_nodes", 0)) or 0,
            area_names=list(data.get("area_names") or []),
            area_colors=list(data.get("area_colors") or []),
            active_model=data.get("active_model", ""),
        )
        result.ensure_area_lists()
        return result


def _clean(arr: np.ndarray) -> np.ndarray:
    """Replace NaN with -1 sentinel so JSON has valid numbers; restored on load."""
    out = np.asarray(arr, dtype=float).copy()
    out[np.isnan(out)] = -1.0
    return out


def restore_nan(arr: np.ndarray) -> np.ndarray:
    out = np.asarray(arr, dtype=float).copy()
    out[out < -0.999] = np.nan
    return out


def load_biogeo_files(paths: Sequence[str]) -> BiogeoResult:
    """Load one or many RDS result files into a :class:`BiogeoResult`.

    Rows 0..n_tips-1 (tips) may carry a NaN sentinel (-1) after a project
    round-trip; :func:`restore_nan` is applied to keep the representation
    consistent.
    """
    paths = [p for p in paths if p and os.path.isfile(p)]
    if not paths:
        raise BiogeoError("No RDS files selected.")
    models: Dict[str, BiogeoModel] = {}
    n_areas = None
    n_nodes = None
    first_states = None
    for path in paths:
        obj = _read_rds(path)
        if not isinstance(obj, dict) or _TOP_KEY not in obj:
            raise BiogeoError("Not a BioGeoBEARS result: %s" % path)
        inputs = obj.get("inputs") or {}
        states = inputs.get(_STATES_KEY) if isinstance(inputs, dict) else None
        if states is None:
            raise BiogeoError("No state definition in %s" % path)
        areas = infer_area_count(states)
        if n_areas is None:
            n_areas = areas
            first_states = states
        elif areas != n_areas:
            raise BiogeoError(
                "Area count mismatch in %s (%d vs %d)" % (path, areas, n_areas)
            )
        state_probs = np.asarray(obj[_TOP_KEY], dtype=float)
        area_probs = aggregate_area_probabilities(state_probs, states)
        # Root-side (branch bottom) probabilities, optional.  NaN rows are kept
        # by _clean() as -1 sentinels on save and restored on load.
        area_probs_bottom = None
        bottom_raw = obj.get(_BOTTOM_KEY)
        if bottom_raw is not None:
            try:
                area_probs_bottom = aggregate_area_probabilities(
                    np.asarray(bottom_raw, dtype=float), states)
            except Exception:
                area_probs_bottom = None
        if n_nodes is None:
            n_nodes = state_probs.shape[0]
        elif state_probs.shape[0] != n_nodes:
            raise BiogeoError(
                "Node count mismatch in %s (%d vs %d)"
                % (path, state_probs.shape[0], n_nodes)
            )
        ll = obj.get(_LL_KEY)
        try:
            ll_val = float(np.asarray(ll).ravel()[0]) if ll is not None else None
        except Exception:
            ll_val = None
        params = _extract_params(obj)
        name = model_name_from_path(path)
        models[name] = BiogeoModel(
            name=name,
            path=path,
            area_probs=area_probs,
            state_probs=state_probs,
            log_likelihood=ll_val,
            params=params,
            area_probs_bottom=area_probs_bottom,
        )
    result = BiogeoResult(
        models=models,
        n_areas=n_areas or 1,
        n_nodes=n_nodes or 0,
        area_names=[],
        area_colors=[],
        active_model=next(iter(models), ""),
    )
    result.ensure_area_lists()
    return result


def _extract_params(obj: dict) -> Dict[str, float]:
    out: Dict[str, float] = {}
    try:
        outputs = obj.get("outputs")
        table = None
        if isinstance(outputs, dict):
            table = outputs.get("params_table")
        elif hasattr(outputs, "params_table"):
            table = outputs.params_table
        if table is None:
            return out
        import pandas as pd  # noqa: F401  (available in the environment)
        df = table if hasattr(table, "iterrows") else None
        if df is None:
            return out
        for _, row in df.iterrows():
            key = str(row.iloc[0]) if len(row) else ""
            try:
                val = float(row.iloc[-1])
            except Exception:
                continue
            if key:
                out[key] = val
    except Exception:
        pass
    return out


def discover_rds_files(directory: str) -> List[str]:
    """Find ``res_*.rds`` files in a directory, sorted by name."""
    return sorted(glob.glob(os.path.join(directory, "res_*.rds")))


def map_rows_to_nodes(tree, n_tips: int) -> List[object]:
    """Map matrix row indices to Node objects.

    BioGeoBEARS orders rows as tips first (Newick order) then internal nodes.
    PhyloClear's ``tree.nodes`` is postorder (leaves first) for all nodes; we
    rebuild the desired order explicitly:

    * rows 0..n_tips-1  -> leaves in Newick (preorder) order
    * rows n_tips..N-1  -> internal nodes in the same order the R tree numbers
      them (preorder over internal nodes)

    Returns a list of Node objects indexed by matrix row.  Entries may be
    ``None`` when counts do not match.
    """
    root = getattr(tree, "root", None)
    if root is None:
        return []
    leaves = [n for n in root.iter_nodes(order="preorder") if n.is_leaf]
    # BioGeoBEARS numbers nodes as: tips 1..n_tips (Newick order), then the
    # root as n_tips+1, then the remaining internal nodes in preorder.  This
    # is confirmed by the branch_bottom matrix being NaN only for the root
    # (row n_tips).  So row n_tips == root, rows n_tips+1.. == other
    # internal nodes in preorder.
    others = [n for n in root.iter_nodes(order="preorder")
              if n.is_internal and n is not root]
    mapping: List[object] = list(leaves[:n_tips])
    while len(mapping) < n_tips:
        mapping.append(None)
    mapping.append(root)
    mapping.extend(others)
    return mapping
