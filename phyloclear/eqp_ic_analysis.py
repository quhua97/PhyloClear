"""EQP-IC analysis orchestration for PhyloClear.

This is the Qt-free, PhyloClear-facing layer that wires the validated
:mod:`phyloclear.eqp_ic_core` engine to the PhyloClear tree model:

  * load the **reference** (species) tree and one or more **gene** (evaluation)
    tree files with PhyloClear's own parser;
  * convert the PhyloClear :class:`Tree` objects into the engine's lightweight
    :class:`PhyloTree` (direct node mapping -- no Newick round-trip, so unusual
    leaf names are handled safely);
  * run the quartet concordance computation and write a Newick file carrying
    ``[qp-ic:..;lq-ic:..;eqp-ic:..]`` edge comments that PhyloClear already
    understands as support metrics;
  * return a structured result (the same shape as
    :func:`phyloclear.theta_analysis.run_theta_analysis`) so the GUI dialog can
    display a report and open the result.

EQP-IC (Zhou et al. 2020, Systematic Biology) is the most robust of the four
quartet-based incongruence metrics and is the one we surface by default:

  * **Q-IC**  : per-quartet information-theoretic concordance of one topology.
  * **LQ-IC** : min Q-IC over the quartets supporting a reference edge.
  * **QP-IC** : score of the metaquartet induced by a reference node pair.
  * **EQP-IC**: min QP-IC over the path between a metaquartet's two nodes.
"""

import math
import os
import time

import numpy as np

from .tree.detect import load_tree_file, detect_format, NEXUS
from .tree.newick import parse_newick_string
from .eqp_ic_core import Node as _EqNode, PhyloTree as _EqTree, run_eqp_ic


class EqpIcAnalysisError(Exception):
    """Raised for user-facing problems (bad files, mismatched taxa, ...)."""


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _short(path):
    return os.path.basename(path)


def _fmt_num(value):
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    if f == int(f):
        return str(int(f))
    return ("%.6g" % f).rstrip("0").rstrip(".") or "0"


def _fmt_duration(sec):
    """Human-readable duration: '45 s', '12 min 30 s', or '3 h 15 min 2 s'."""
    if sec is None:
        return "unknown"
    sec = float(sec)
    if sec < 1:
        return "%.1f s" % sec
    if sec < 60:
        return "%.0f s" % sec
    if sec < 3600:
        return "%d min %d s" % (int(sec // 60), int(sec % 60))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    return "%d h %d min %d s" % (h, m, s)


def _estimate_seconds(n, m, nprocs=None):
    """Rough wall-time estimate for the quartet counting step.

    Calibrated to a real run on a 191-taxon reference with ~3.6k gene trees:
    measured serial cost was ~8.3 s/gene-tree.  Back-calibrating that through
    the C(n, 4) scaling gives a ~0.60 s/tree serial-equivalent at n=100 (the
    previous 0.945 figure was an over-projection that reported ~3.5 h for this
    very dataset; the corrected figure is ~2.3 h at 8 processes).  Cost scales
    with the number of reference quartets C(n, 4) per tree and the number of
    gene trees m, divided by an effective parallel speedup.  This is a coarse
    ballpark, not a promise -- actual time also depends on per-tree leaf coverage
    and the CPU's memory bandwidth under the parallel workers."""
    if n < 4 or m <= 0:
        return 0.0
    Q = math.comb(n, 4)
    ref_Q = 3_921_225.0            # C(100, 4)
    ref_serial_per_tree = 0.60     # seconds / tree, serial, at n=100 (calibrated
                                   # from a measured 8.3 s/tree at n=191)
    per_tree_serial = ref_serial_per_tree * (Q / ref_Q)
    est_serial = per_tree_serial * m
    np_eff = max(1, nprocs if nprocs else 8)
    eff = max(1.0, 0.45 * np_eff)  # diminishing returns across processes
    return est_serial / eff


def _split_newick_trees(text):
    """Split a (possibly multi-tree) Newick document into individual trees.

    A tree is a balanced ``(...)`` block terminated by a top-level ``;``.  Bracket
    depth (``[ ]`` comments, e.g. NHX / [&...]) is tracked so a ``;`` inside a
    comment never splits a tree.  Returns a list of trimmed tree strings (each
    still ending in ``;``)."""
    trees = []
    depth_paren = 0
    depth_bracket = 0
    buf = []
    for ch in text:
        if ch == "(":
            depth_paren += 1
        elif ch == ")":
            if depth_paren > 0:
                depth_paren -= 1
        elif ch == "[":
            depth_bracket += 1
        elif ch == "]":
            if depth_bracket > 0:
                depth_bracket -= 1
        elif ch == ";" and depth_paren == 0 and depth_bracket == 0:
            buf.append(ch)
            trees.append("".join(buf).strip())
            buf = []
            continue
        buf.append(ch)
    return [t for t in trees if t]


def _load_trees_from_file(path):
    """Return every tree in *path* as a PhyloClear :class:`Tree`.

    NEXUS documents (sniffed from a leading ``#NEXUS`` header) go through
    PhyloClear's NEXUS parser; plain Newick files may hold many trees and are
    split with :func:`_split_newick_trees` so a file of thousands of gene trees
    loads correctly."""
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    if detect_format(text) == NEXUS:
        return load_tree_file(path)
    return [parse_newick_string(s) for s in _split_newick_trees(text) if s]


def phylo_to_eqpic(tree):
    """Convert a PhyloClear :class:`Tree` into the engine's :class:`PhyloTree`.

    Only topology, leaf names and branch lengths are carried over (the engine
    needs nothing else).  Building the engine tree directly from the PhyloClear
    node graph avoids any Newick round-trip and is safe for leaf names that
    contain spaces or parentheses."""
    def build(node, parent=None):
        e = _EqNode(name=node.name, length=node.branch_length)
        e.parent = parent
        for c in node.children:
            e.children.append(build(c, e))
        return e
    return _EqTree(build(tree.root))


# --------------------------------------------------------------------------
# orchestration
# --------------------------------------------------------------------------
def run_eqp_ic_analysis(ref_path, gene_paths, output_path, nprocs=None,
                        progress=None, on_estimate=None):
    """Run the full EQP-IC pipeline and return a structured result.

    Parameters
    ----------
    ref_path : str
        Path to the reference (species) tree file (first tree is used).
    gene_paths : list[str]
        One or more gene / evaluation tree files (may each hold many trees).
    output_path : str
        Where to write the reference tree with ``[qp-ic:..;lq-ic:..;eqp-ic:..]``
        edge comments.
    nprocs : int or None
        Number of worker processes for quartet counting (``None`` -> default).
    progress : callable or None
        ``progress(done, total)`` reporting counting-chunk completion.
    on_estimate : callable or None
        ``on_estimate(seconds)`` invoked once the rough runtime estimate is known
        (after the trees are loaded and before the heavy counting starts), so a
        GUI can display it live.

    Returns
    -------
    dict
        ``ok``, ``report`` (list of lines), ``output_path``, ``error`` (string or
        ``None``), ``estimate_seconds``, ``elapsed_seconds``, plus ``counts``,
        ``LQIC``, ``QPIC``, ``EQPIC`` when ``ok``.
    """
    report = []
    if not gene_paths:
        return {"ok": False, "report": report, "output_path": None,
                "error": "No gene (evaluation) tree files were supplied."}

    # -- reference ---------------------------------------------------------
    try:
        ref_trees = load_tree_file(ref_path)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "report": report, "output_path": None,
                "error": "Failed to load reference tree: %s" % exc}
    if not ref_trees:
        return {"ok": False, "report": report, "output_path": None,
                "error": "The reference file contained no tree."}
    ref_tree = ref_trees[0]
    n_taxa = ref_tree.n_taxa
    # Keep the reference rooting exactly as supplied.  QuartetScores treats the
    # root node of a bifurcating input tree as an inner node and includes it in
    # the node-pair enumeration; auto-unrooting here would replace that node by
    # one of its children and produce different metaquartets.  Quartet
    # topologies themselves are root-invariant, so only evaluation trees need
    # normalising (they are only used for quartet topology counts).
    report.append("Reference (species) tree: %d taxa from %s"
                  % (n_taxa, _short(ref_path)))

    # -- gene / evaluation trees ------------------------------------------
    eval_pc_trees = []
    for gp in gene_paths:
        try:
            trees = _load_trees_from_file(gp)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "report": report, "output_path": None,
                    "error": "Failed to load gene tree file %s: %s"
                             % (_short(gp), exc)}
        eval_pc_trees.extend(trees)
    if not eval_pc_trees:
        return {"ok": False, "report": report, "output_path": None,
                "error": "No gene (evaluation) trees were found in the "
                         "selected file(s)."}
    # EQP-IC requires unrooted trees: auto-unroot any rooted gene tree and count.
    n_gene_unrooted = 0
    for t in eval_pc_trees:
        if t.unroot():
            n_gene_unrooted += 1
    report.append("Gene (evaluation) trees: %d tree(s) from %d file(s)"
                  % (len(eval_pc_trees), len(gene_paths)))
    if n_gene_unrooted:
        report.append("Auto-unrooted %d of %d rooted gene tree(s) before counting."
                      % (n_gene_unrooted, len(eval_pc_trees)))

    # -- taxon consistency -------------------------------------------------
    ref_leaves = {n.name for n in ref_tree.root.iter_leaves()}
    for t in eval_pc_trees:
        leaves = {n.name for n in t.root.iter_leaves()}
        extra = leaves - ref_leaves
        if extra:
            sample = ", ".join(sorted(extra)[:5])
            return {"ok": False, "report": report, "output_path": None,
                    "error": "Gene tree contains taxon(a) absent from the "
                             "reference tree: %s%s"
                             % (sample, " ..." if len(extra) > 5 else "")}

    # -- convert + compute -------------------------------------------------
    try:
        ref_eq = phylo_to_eqpic(ref_tree)
        eval_eq = [phylo_to_eqpic(t) for t in eval_pc_trees]
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "report": report, "output_path": None,
                "error": "Failed to build the quartet engine trees: %s" % exc}

    # Rough estimate, published to the GUI before the heavy work begins.
    n = n_taxa
    m = len(eval_eq)
    estimate_seconds = _estimate_seconds(n, m, nprocs)
    if on_estimate is not None:
        try:
            on_estimate(estimate_seconds)
        except Exception:  # noqa: BLE001
            pass
    report.append("Estimated compute time: %s (rough; actual depends on tree "
                  "size and CPU)." % _fmt_duration(estimate_seconds))

    report.append("Counting quartet concordance across %d gene tree(s)..."
                  % len(eval_eq))
    t0 = time.time()
    try:
        result = run_eqp_ic(ref_eq, eval_eq, out_path=output_path,
                            progress=progress, nprocs=nprocs)
    except ValueError as exc:
        return {"ok": False, "report": report, "output_path": None,
                "error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "report": report, "output_path": None,
                "error": "Quartet computation failed: %s" % exc}
    elapsed_seconds = time.time() - t0
    report.append("Compute time: %s" % _fmt_duration(elapsed_seconds))

    LQIC = result["LQIC"]
    QPIC = result["QPIC"]
    EQPIC = result["EQPIC"]
    n_edges = ref_eq.n_edges

    eqp_finite = np.isfinite(EQPIC)
    n_eqp = int(np.count_nonzero(eqp_finite))
    n_eqp_neg = int(np.count_nonzero((EQPIC < 0) & eqp_finite))
    if n_eqp:
        mean_eqp = float(np.mean(EQPIC[eqp_finite]))
    else:
        mean_eqp = float("nan")

    report.append("Edges with a finite EQP-IC score: %d / %d"
                  % (n_eqp, n_edges))
    report.append("Edges where gene trees disagree with the reference "
                  "(EQP-IC < 0): %d" % n_eqp_neg)
    if n_eqp:
        report.append("Mean EQP-IC over scored edges: %s"
                      % _fmt_num(mean_eqp))
    report.append("Wrote EQP-IC annotated tree to: %s" % output_path)

    return {
        "ok": True,
        "report": report,
        "output_path": output_path,
        "error": None,
        "counts": result["counts"],
        "LQIC": LQIC,
        "QPIC": QPIC,
        "EQPIC": EQPIC,
        "n_edges": n_edges,
        "estimate_seconds": estimate_seconds,
        "elapsed_seconds": elapsed_seconds,
    }
