"""Theta (population mutation parameter) analysis for PhyloClear.

Background (Cai et al. 2021, "The perfect storm"; and the companion
``Coalescent_simulation_and_gene_flow_detection`` repository):

    theta(branch) = (branch length in mutation units)
                    / (branch length in coalescent units)

Two trees of the *same* topology and *same* rooting are required:

  * a **coalescent-unit** tree (e.g. MP-EST / ASTRAL output), and
  * a **mutation-unit** tree (e.g. RAxML / IQ-TREE fixed-topology estimate).

Because theta is the *ratio* of the two branch lengths, it is a property of
the underlying unrooted edge: re-rooting (or rotating) the tree leaves every
theta unchanged -- the two unit systems are cut at the same point, so the
numerator and denominator scale together. The only thing that matters is that
both trees share the same root position, which is why the user is asked to
pick an outgroup and both trees are re-rooted onto it before computing.

This module is intentionally Qt-free so it can be unit-tested off-screen and
reused by the GUI dialog.
"""

from .tree.detect import load_tree_file
from .tree_model import Tree, Node


class ThetaAnalysisError(Exception):
    """Raised for user-facing problems (mismatched trees, bad outgroup, ...)."""


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def _all_leaf_names(tree):
    return [n.name for n in tree.root.iter_leaves()]


def _leaf_name_set(tree):
    return frozenset(_all_leaf_names(tree))


def _ancestors(node):
    """Return the chain of nodes from ``node`` up to (and including) the root."""
    out = []
    cur = node
    while cur is not None:
        out.append(cur)
        cur = cur.parent
    return out


def _clade_leaf_set(node):
    return frozenset(l.name for l in node.iter_leaves())


def _describe_bipartition(key):
    """Human-readable summary of a bipartition key (frozenset of two leaf sets)."""
    a, b = sorted(key, key=len)
    if len(a) <= 8:
        return "{%s}" % ", ".join(sorted(a))
    return "%d tips vs %d tips" % (len(a), len(b))


# --------------------------------------------------------------------------
# outgroup handling
# --------------------------------------------------------------------------
def mrca_of(tree, tip_names):
    """Return the MRCA node of ``tip_names`` within ``tree``.

    Raises :class:`ThetaAnalysisError` if any tip is absent.
    """
    tips = [n for n in tree.root.iter_leaves() if n.name in set(tip_names)]
    present = {n.name for n in tips}
    missing = set(tip_names) - present
    if missing:
        raise ThetaAnalysisError(
            "The following outgroup tips are absent from the tree: %s"
            % ", ".join(sorted(missing)))
    if not tips:
        raise ThetaAnalysisError("No outgroup tips were found in the tree.")
    common = set(_ancestors(tips[0]))
    for t in tips[1:]:
        common &= set(_ancestors(t))
    if not common:
        raise ThetaAnalysisError("Outgroup tips share no common ancestor.")
    # The LCA is the deepest node in the intersection (longest ancestor chain).
    return max(common, key=lambda n: len(_ancestors(n)))


def is_rooted_at_outgroup(tree, outgroup_set):
    """True when the root already separates ``outgroup_set`` from the rest.

    This is the case exactly when one of the root's children is *exactly* the
    outgroup clade, i.e. the root sits on the edge above the outgroup MRCA.
    """
    og = frozenset(outgroup_set)
    u = _leaf_name_set(tree)
    if not og or og >= u:
        return False
    for ch in tree.root.children:
        if _clade_leaf_set(ch) == og:
            return True
    return False


def ensure_rooted_at_outgroup(tree, outgroup_set, frac=0.5):
    """Re-root ``tree`` on the branch above the outgroup MRCA if necessary.

    ``tree`` is modified in place. Returns ``(report_line, changed)``.

    Raises :class:`ThetaAnalysisError` when the outgroup is empty, covers all
    tips, is not monophyletic, or contains tips missing from the tree.
    """
    og = frozenset(outgroup_set)
    u = _leaf_name_set(tree)
    if og - u:
        missing = sorted(og - u)
        raise ThetaAnalysisError(
            "The outgroup contains tips not present in this tree: %s"
            % ", ".join(missing))
    if not og or len(og) >= len(u):
        raise ThetaAnalysisError(
            "The outgroup must contain at least one tip and fewer than all tips.")
    mrca = mrca_of(tree, og)
    if _clade_leaf_set(mrca) != og:
        raise ThetaAnalysisError(
            "The selected outgroup is not monophyletic in this tree "
            "(its MRCA also encloses other tips).")
    if is_rooted_at_outgroup(tree, og):
        return ("Already rooted at the outgroup -- no re-rooting needed.", False)
    tree.reroot(mrca, frac=frac)
    return ("Re-rooted on the branch above the outgroup MRCA.", True)


# --------------------------------------------------------------------------
# theta computation
# --------------------------------------------------------------------------
def _chain_length(node):
    """Length of the unrooted edge segment spanned by ``node`` *and* any unary
    (single-child) relay descendants hanging between it and the next real
    branch point.

    Used to measure the edge that passes *through* the root: the root has no
    incoming branch length of its own, so the edge separating its two sides is
    the sum of the branch lengths along both relay chains.
    """
    total = node.branch_length or 0.0
    cur = node
    while len(cur.children) == 1:
        nxt = cur.children[0]
        total += (nxt.branch_length or 0.0)
        cur = nxt
    return total


def _edge_map(tree):
    """Map each internal (unrooted) edge's canonical bipartition to its length.

    In the *rooted* representation an internal edge connects a parent ``P`` to a
    child ``C`` (``C`` not a leaf) and its length is stored on ``C``
    (``C.branch_length``). The bipartition key is the frozenset of the two leaf
    sets on either side.

    The root needs special handling: a **bifurcating** root sits *on* a single
    unrooted edge, so that edge's length is the sum of its two sides' segment
    lengths (``_chain_length`` of each root child). A **multifurcating** root is
    a real node, so each of its internal children is an independent edge.
    """
    u = _leaf_name_set(tree)
    m = {}
    for ch in tree.nodes:
        if ch.is_leaf or ch is tree.root:
            continue
        below = _clade_leaf_set(ch)
        key = frozenset((below, u - below))
        m[key] = ch.branch_length
    rc = tree.root.children
    if len(rc) == 2:
        # Root lies on one unrooted edge spanning both children.
        a, b = rc[0], rc[1]
        below = _clade_leaf_set(a)
        key = frozenset((below, u - below))
        m[key] = _chain_length(a) + _chain_length(b)
    elif len(rc) >= 2:  # true multifurcation at the root
        for ch in rc:
            if ch.is_leaf:
                continue
            below = _clade_leaf_set(ch)
            key = frozenset((below, u - below))
            m[key] = _chain_length(ch)
    return m


def compute_theta(coalescent_tree, mutation_tree, scale=1.0):
    """Attach per-branch theta to the coalescent tree and return it.

    ``theta = scale * mutation_length / coalescent_length`` for every internal
    edge, matched by unrooted bipartition so the two trees may be rooted or
    rotated differently (as long as both are rooted at the same outgroup and
    share topology). Theta is a property of the unrooted edge, so even a
    re-rooting that splits a branch in two keeps the same theta on both halves.
    Branches whose coalescent length is zero (undefined theta) are left
    un-annotated and reported.

    Returns ``(coalescent_tree, n_annotated, n_skipped)``.

    Raises :class:`ThetaAnalysisError` if the two trees disagree in topology or
    have a missing internal branch length.
    """
    coal_len = _edge_map(coalescent_tree)
    mut_len = _edge_map(mutation_tree)
    coal_keys = set(coal_len)
    mut_keys = set(mut_len)
    missing_in_mut = coal_keys - mut_keys
    extra_in_mut = mut_keys - coal_keys
    if missing_in_mut or extra_in_mut:
        lines = []
        if missing_in_mut:
            lines.append(
                "Branches present in the coalescent tree but missing from the "
                "mutation tree: " +
                "; ".join(_describe_bipartition(k) for k in missing_in_mut))
        if extra_in_mut:
            lines.append(
                "Branches present in the mutation tree but missing from the "
                "coalescent tree: " +
                "; ".join(_describe_bipartition(k) for k in extra_in_mut))
        raise ThetaAnalysisError(
            "The two trees do not share the same topology.\n" + "\n".join(lines))

    # Per-edge theta, matched by bipartition.
    theta_by_key = {}
    for key in coal_keys:
        lc = coal_len[key]
        lm = mut_len[key]
        if lc is None or lm is None:
            raise ThetaAnalysisError(
                "A branch has no length on an internal edge (clade: %s)."
                % _describe_bipartition(key))
        if lc == 0:
            # theta is undefined on a zero-length coalescent branch; skip it.
            theta_by_key[key] = None
            continue
        theta_by_key[key] = scale * (lm / lc)

    # Annotate the coalescent tree. Every internal node (except the root, which
    # has no incoming edge) is the child side of one internal edge; for a
    # bifurcating root both children belong to the *same* unrooted edge and both
    # receive that edge's theta.
    u = _leaf_name_set(coalescent_tree)
    n_annotated = 0
    n_skipped = 0
    for ch in coalescent_tree.nodes:
        if ch.is_leaf or ch is coalescent_tree.root:
            continue
        below = _clade_leaf_set(ch)
        key = frozenset((below, u - below))
        if key not in theta_by_key:
            continue
        val = theta_by_key[key]
        if val is None:
            n_skipped += 1
            continue
        ch.support_metrics["theta"] = val
        n_annotated += 1
    return coalescent_tree, n_annotated, n_skipped


# --------------------------------------------------------------------------
# orchestration
# --------------------------------------------------------------------------
def _short(path):
    import os
    return os.path.basename(path)


def _fmt_num(value):
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    if f == int(f):
        return str(int(f))
    return ("%.6g" % f).rstrip("0").rstrip(".") or "0"


def run_theta_analysis(coal_path, mut_path, outgroup_tips, output_path,
                       scale=1.0, frac=0.5):
    """Run the full pipeline and return a structured result.

    Returns a dict with keys ``ok``, ``report`` (list of lines),
    ``output_path``, and ``error`` (string or ``None``).
    """
    report = []
    try:
        coal_trees = load_tree_file(coal_path)
        mut_trees = load_tree_file(mut_path)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "report": report, "output_path": None,
                "error": "Failed to load tree: %s" % exc}
    if not coal_trees or not mut_trees:
        return {"ok": False, "report": report, "output_path": None,
                "error": "One of the input files contained no tree."}
    coal = coal_trees[0]
    mut = mut_trees[0]
    report.append("Coalescent-unit tree: %d taxa from %s"
                  % (coal.n_taxa, _short(coal_path)))
    report.append("Mutation-unit tree:   %d taxa from %s"
                  % (mut.n_taxa, _short(mut_path)))

    coal_leaves = _leaf_name_set(coal)
    mut_leaves = _leaf_name_set(mut)
    if coal_leaves != mut_leaves:
        missing_c = sorted(mut_leaves - coal_leaves)
        missing_m = sorted(coal_leaves - mut_leaves)
        msg = "The two trees do not share the same set of leaf labels."
        if missing_c:
            msg += "\nIn mutation tree but not coalescent: %s" % ", ".join(missing_c)
        if missing_m:
            msg += "\nIn coalescent tree but not mutation: %s" % ", ".join(missing_m)
        return {"ok": False, "report": report, "output_path": None, "error": msg}

    for label, tree in (("Coalescent", coal), ("Mutation", mut)):
        try:
            line, _changed = ensure_rooted_at_outgroup(tree, outgroup_tips, frac)
        except ThetaAnalysisError as exc:
            return {"ok": False, "report": report, "output_path": None,
                    "error": "%s tree: %s" % (label, exc)}
        report.append("[%s] %s" % (label, line))

    try:
        _coal, n, skipped = compute_theta(coal, mut, scale=scale)
    except ThetaAnalysisError as exc:
        return {"ok": False, "report": report, "output_path": None,
                "error": str(exc)}

    try:
        text = coal.to_newick()
        with open(output_path, "w", encoding="utf-8") as fh:
            fh.write(text)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "report": report, "output_path": None,
                "error": "Failed to write output file: %s" % exc}

    report.append("Computed theta on %d internal branches (scale = %s)."
                  % (n, _fmt_num(scale)))
    if skipped:
        report.append("Skipped %d zero-length coalescent branch(es) "
                      "(theta undefined)." % skipped)
    report.append("Wrote theta-annotated tree to: %s" % output_path)
    return {"ok": True, "report": report, "output_path": output_path, "error": None}
