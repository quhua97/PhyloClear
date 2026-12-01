"""Import support values from one tree onto another.

Two trees describing the *same taxa* may be rooted on different branches and
carry different support values. In a rooted tree a clade is the set of leaves
below a node, but the very same evolutionary edge appears as the **complement**
of that set when the other tree is rooted elsewhere. Comparing descendant sets
only therefore wrongly flags perfectly consistent clades with ``"*"`` (this
was the bug reported for v0.09 / v0.10).

0.11 matches clades as **unrooted bipartitions (splits)** in tiers:

1. exact descendant leaf set (fast path, unambiguous);
2. normalized descendant leaf set (cosmetic label differences);
3. exact unrooted split, including the complementary clade;
4. normalized unrooted split;
5. compatibility: a target split that conflicts with *no* source split means
   the source tree is unresolved there. 0.59 treats this as a topology
   difference and writes ``"*"``: the target resolves a branch the source does
   not, so there is no matching support value to import.

A ``"*"`` is written whenever the source tree has **no matching resolved
branch** for a target clade — either because the split genuinely conflicts,
or because the source left that part of the topology unresolved. The one and
only case that stays blank is a branch that *is* present in the source but
carries no support value of its own (nothing to copy). Split comparison is
only well defined on a common taxon set, so trees with different taxa fall
back to the conservative descendant-set comparison (exact / normalized only).

The result is stored as an extra support metric so it can be displayed
alongside (or instead of) the target's own support and survives a Newick
re-export.
"""

# Key used in ``node.support_metrics`` for the imported values, and the
# English label shown in the "Support Values" chooser.
IMPORTED_KEY = "imported"

# Distinguishes "no matching resolved branch in the source" (topology differs
# -> write "*") from "branch present but the source node carries no support
# value" (nothing to copy -> leave blank, never a "*").
_MISSING = object()

import re

# Patterns that commonly differ between two trees describing the *same* set of
# samples, even when they come from different pipelines (ASTRAL / IQ-TREE /
# gene trees). Stripping them lets clade matching succeed when only the leaf
# labels differ cosmetically, instead of wrongly flagging those clades as
# topological differences with a "*".
_ACCESSION_RE = re.compile(
    r"_(?:gca|gcf|genbank|acc|ncbi|jgi|uniprot|refseq)[_ ]?\d+", re.IGNORECASE)
_TRAIL_DIGITS_RE = re.compile(r"_\d{5,}$")
_BRACKET_RE = re.compile(r"\[.*?\]")


def _normalize_leaf(name):
    """Conservative leaf-name normalization for cross-tree clade matching.

    Lower-cases, drops ``[...]`` annotations (e.g. ``[&new_name=...]``), removes
    accession-like tokens (``_GCA_001983365`` etc.) and a trailing long digit
    tail, then collapses every separator to a single underscore.
    """
    if not name:
        return ""
    s = str(name).strip().lower()
    s = _BRACKET_RE.sub("", s)
    s = _ACCESSION_RE.sub("", s)
    s = _TRAIL_DIGITS_RE.sub("", s)
    s = re.sub(r"[^a-z0-9]+", "_", s)
    return s.strip("_")


def _best_support(node):
    """Best support value to import for a source node.

    Prefers the node's own support (the label in front of the colon, which may
    be a number or an IQ-TREE ``100/100`` string); falls back to the first
    numeric metric (e.g. QuartetScores IC scores) when the label is absent.
    Returns ``None`` when the node carries no support at all.
    """
    sup = getattr(node, "support", None)
    if sup is not None:
        return sup
    metrics = getattr(node, "support_metrics", None) or {}
    for v in metrics.values():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return v
    return None


def _clade_key(node, normalized=False):
    """Leaf-set identity of a clade, optionally normalized for matching."""
    if normalized:
        return frozenset(_normalize_leaf(lf.name) for lf in node.iter_leaves())
    return frozenset(lf.name for lf in node.iter_leaves())


def _leaf_names(tree, normalized=False):
    """Full taxon set of a tree (exact or normalized)."""
    if tree is None or tree.root is None:
        return frozenset()
    if normalized:
        return frozenset(_normalize_leaf(lf.name) for lf in tree.root.iter_leaves())
    return frozenset(lf.name for lf in tree.root.iter_leaves())


def _restrict(clade, universe):
    """Drop taxa that are not shared by both trees."""
    return frozenset(x for x in clade if x in universe)


def _canonical_split(clade, universe):
    """Rooting-independent identity of an edge.

    Both ``S`` and ``universe - S`` describe the same unrooted bipartition, so
    the smaller side (with a stable lexicographic tie-break) is used as the
    key. ``None`` means the split is trivial (one side empty).
    """
    side = _restrict(clade, universe)
    other = universe - side
    if not side or not other:
        return None
    return min(side, other, key=lambda s: (len(s), tuple(sorted(s))))


def _put(mapping, key, value):
    """Store a support value, preferring a real value over ``None``."""
    if key not in mapping or (mapping[key] is None and value is not None):
        mapping[key] = value


def _conflicts(side, universe, source_sides):
    """True when ``side | universe-side`` is incompatible with a source split.

    Two splits A|B and C|D conflict iff all four intersections A∩C, A∩D,
    B∩C, B∩D are non-empty. A target split that conflicts with nothing is
    simply unresolved in the source tree (e.g. a consensus polytomy), which is
    *not* a topological disagreement.
    """
    other = universe - side
    if not side or not other:
        return False
    for a in source_sides:
        b = universe - a
        if not a or not b:
            continue
        if (side & a) and (side & b) and (other & a) and (other & b):
            return True
    return False


def _build_index(source, universe, normalized):
    """Lookup tables for every internal (non-root) node of ``source``."""
    idx = {
        "clades_exact": {},
        "clades_norm": {},
        "splits": {},
        "sides": [],
    }
    for node in source.nodes:
        if node.is_root or not node.is_internal:
            continue
        sup = _best_support(node)
        exact = _clade_key(node)
        norm = _clade_key(node, normalized=True)
        _put(idx["clades_exact"], exact, sup)
        _put(idx["clades_norm"], norm, sup)
        if universe is None:
            continue
        raw = norm if normalized else exact
        side = _restrict(raw, universe)
        key = _canonical_split(raw, universe)
        if key is None:
            continue
        idx["sides"].append(side)
        idx["splits"].setdefault(key, []).append((side, sup))
    return idx


def _split_support(candidates, side, universe):
    """Support value to borrow from the source node(s) representing a split.

    Prefer the source clade that is exactly the target side or its complement
    (both are the same edge); otherwise take the first real support value.
    ``None`` means the edge exists in the source but has no support there.
    """
    other = universe - side
    fallback = None
    for clade, sup in candidates:
        if sup is None:
            continue
        if clade == side or clade == other:
            return sup
        if fallback is None:
            fallback = sup
    return fallback


def _lookup(node, idx, universe, normalized):
    """Return ``(support, present)`` for a target node.

    ``present`` is True whenever the source tree contains the same clade / edge
    (even with no support); only a genuine topological conflict returns False.
    """
    exact = _clade_key(node)
    norm = _clade_key(node, normalized=True)
    if exact in idx["clades_exact"]:
        return idx["clades_exact"][exact], True
    if norm in idx["clades_norm"]:
        return idx["clades_norm"][norm], True
    if universe is None or not universe:
        # Different taxon sets: an unrooted split is not well defined here, so
        # stay with the conservative descendant-set comparison.
        return _MISSING, False
    raw = norm if normalized else exact
    side = _restrict(raw, universe)
    if not side or side == universe:
        return _MISSING, False
    key = _canonical_split(raw, universe)
    if key in idx["splits"]:
        return _split_support(idx["splits"][key], side, universe), True
    if not _conflicts(side, universe, idx["sides"]):
        # 0.59: the source tree is unresolved here — it has no branch matching
        # this target split. That IS a topology difference from the user's
        # point of view ("相同拓扑结构的地方加支持率，不同的地方用 *"), so mark
        # it with "*" instead of silently leaving a blank. Only a branch that
        # is genuinely present in the source but has no support value stays
        # blank (handled by the exact / split hits above returning None).
        return _MISSING, False
    return _MISSING, False


def import_support(target, source, label):
    """Annotate ``target`` with support values taken from ``source``.

    ``label`` is the English label used in the support-metric chooser (usually
    the source file's base name). Returns a dict with match statistics:

    * ``matched``  – target nodes that received a source support value,
    * ``starred``  – target nodes marked ``"*"`` (source topology differs: a
      genuine conflict or an unresolved branch with no match),
    * ``source_leaves`` / ``target_leaves`` – leaf counts,
    * ``leaf_diff`` – leaf names present in one tree but not the other.

    Clades are first matched by their exact / normalized descendant leaf set,
    then by their **unrooted bipartition** (so a root placed on a different
    branch no longer hides a perfectly consistent clade), and finally by split
    compatibility. A ``"*"`` is written whenever the source has no matching
    resolved branch (a genuine conflict or an unresolved branch); only a
    source branch that exists but has no support value stays blank.
    """
    # Start from a clean slate so re-importing (or importing a different source)
    # deterministically overwrites any previous "imported" annotation instead of
    # leaving stale values behind.
    for node in target.nodes:
        node.support_metrics.pop(IMPORTED_KEY, None)

    target_exact = _leaf_names(target)
    source_exact = _leaf_names(source)
    target_norm = _leaf_names(target, normalized=True)
    source_norm = _leaf_names(source, normalized=True)
    if target_exact and target_exact == source_exact:
        universe, normalized = target_exact, False
    elif target_norm and target_norm == source_norm:
        universe, normalized = target_norm, True
    else:
        universe, normalized = None, False

    idx = _build_index(source, universe, normalized)

    matched = 0
    starred = 0
    for node in target.nodes:
        if node.is_root or not node.is_internal:
            continue
        sup, present = _lookup(node, idx, universe, normalized)
        if not present:
            node.support_metrics[IMPORTED_KEY] = "*"
            starred += 1
        elif sup is not None:
            node.support_metrics[IMPORTED_KEY] = sup
            matched += 1
        # present but no source support -> leave the metric absent (no "*")

    # Register the new metric in the target's ordered support field list (once).
    existing = [(k, lbl) for k, lbl in (target.support_fields or [])]
    if not any(k == IMPORTED_KEY for k, _ in existing):
        existing.append((IMPORTED_KEY, label))
    target.support_fields = existing

    leaf_diff = (target_exact - source_exact) | (source_exact - target_exact)

    return {
        "matched": matched,
        "starred": starred,
        "source_leaves": len(source_exact),
        "target_leaves": len(target_exact),
        "leaf_diff": sorted(leaf_diff),
    }


def leaf_name_difference(target, source):
    """Return (only_in_target, only_in_source) leaf-name sets, for warnings."""
    target_leaves = _leaf_names(target)
    source_leaves = _leaf_names(source)
    return (target_leaves - source_leaves, source_leaves - target_leaves)
