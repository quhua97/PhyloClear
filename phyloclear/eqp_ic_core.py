"""EQP-IC / QP-IC / LQ-IC computation core (Python + numpy).

Part of PhyloClear (the algorithm was validated as the ``EQPIC_prototype``
feasibility study and is now integrated as a first-class feature).  It follows
the QuartetScores reference implementation (Zhou et al. 2020, Systematic
Biology) but is rewritten in pure Python with a numpy-vectorised quartet
counter so it runs natively on Windows without the C++ toolchain.

This module is intentionally **Qt-free and PhyloClear-free**: it only depends on
numpy and operates on its own :class:`PhyloTree` objects (built directly from the
PhyloClear tree model by ``eqp_ic_analysis``).  That keeps it unit-testable
off-screen and reusable.

Output Newick uses the genesis/PhyloClear comment format, e.g.
    [qp-ic:0.76;lq-ic:0.69;eqp-ic:0.76]
which PhyloClear already parses as support metrics (see
``phyloclear/tree/newick.py``).

Scores (all in [-1, 1]):
    Q-IC      : per-quartet information-theoretic concordance of one topology.
    LQ-IC     : min Q-IC over the quartets that "support" a given reference edge.
    QP-IC     : quartet-based score of the metaquartet induced by a node pair,
                assigned to the edge directly connecting that pair.
    EQP-IC    : min QP-IC over the path between the two nodes of a metaquartet
                (most stringent / most robust to missing data; paper recommends it).

Memory note: counting is O(m * C(k,4)) over the *gene-tree* taxa k (not the
reference n), so it scales with gene-tree size; the reference-side bookkeeping is
O(C(n,4)) for the per-quartet edge assignment. For n=100, m=2000 this is
comfortable on a 16 GB machine.
"""

import math
import multiprocessing as mp
from multiprocessing import shared_memory
import re
import sys

import numpy as np

LOG3 = math.log(3.0)


class Node:
    __slots__ = ("name", "length", "children", "parent", "support",
                 "support_metrics", "annotations", "_depth", "_comment")

    def __init__(self, name=None, length=None):
        self.name = name
        self.length = length
        self.children = []
        self.parent = None
        self.support = None
        self.support_metrics = {}
        self.annotations = {}
        self._depth = 0
        self._comment = None


# --------------------------------------------------------------------------
# LCA index: lightweight, cheap-to-pickle LCA engine (numpy arrays only)
# --------------------------------------------------------------------------
class LCAIndex:
    """Cheap-to-serialise LCA engine holding only numpy arrays.

    A full PhyloTree carries Python-level structure (Node objects, parent/child
    lists, path sets) that is expensive to pickle across processes.  Quartet
    counting needs only the ancestor matrix, depth array and binary-lifting
    table, so workers receive this object (a few numpy arrays) instead of the
    whole tree, eliminating the inter-process copy cost."""

    __slots__ = ("anc", "depth_arr", "up_arr", "n_nodes")

    def __init__(self, anc, depth_arr, up_arr, n_nodes):
        self.anc = anc
        self.depth_arr = depth_arr
        self.up_arr = up_arr
        self.n_nodes = n_nodes

    def lca_matrix(self, nodes=None):
        """Return an (m x m) matrix of LCA *node indices* for the given nodes.

        If *nodes* is None, returns the full (n_nodes x n_nodes) matrix; the
        (i, j) entry is the node index of the LCA of nodes i and j.

        The matrix is built **row-wise** so its transient memory is bounded by
        ``O(n*k)`` int64 (~1 MB for n~380, k = number of queried nodes) instead
        of the naive ``(n^3)`` intermediate (``A[:,:,None] & A[:,None,:]`` times
        depth), which for n~380 allocated ~440 MB *per gene tree* and, multiplied
        by the worker count, blew the memory budget on large jobs (n~200,
        m~thousands).  Compute cost is unchanged (~O(n^3) element ops, but done
        in tight O(n*k) row passes)."""
        if nodes is None:
            nodes = np.arange(self.n_nodes, dtype=np.int64)
        nodes = np.asarray(nodes, dtype=np.int64)
        k = len(nodes)
        if k <= 1:
            return np.zeros((k, k), dtype=np.int64)
        A = self.anc[:, nodes]  # (n_nodes, k) bool: ancestor[k, j] of node[j]
        depth = self.depth_arr
        L = np.empty((k, k), dtype=np.int64)
        for i in range(k):
            common = A[:, i:i + 1] & A          # (n_nodes, k) bool
            weighted = common.astype(np.int64) * depth[:, None]  # (n_nodes, k) int64
            L[i, :] = np.argmax(weighted, axis=0)
        return L

    def lca_node_batch(self, a_arr, b_arr):
        """Vectorised LCA over *node-index* arrays using binary lifting."""
        a = np.asarray(a_arr, dtype=np.int64).copy()
        b = np.asarray(b_arr, dtype=np.int64).copy()
        up = self.up_arr
        LOG = up.shape[1]
        da = self.depth_arr[a]
        db = self.depth_arr[b]
        swap = da < db
        if swap.any():
            a, b = np.where(swap, b, a), np.where(swap, a, b)
            da, db = self.depth_arr[a], self.depth_arr[b]
        diff = da - db
        for k in range(LOG):
            bit = (diff >> k) & 1
            if bit.any():
                a = np.where(bit, up[a, k], a)
        for k in range(LOG - 1, -1, -1):
            au = up[a, k]
            bu = up[b, k]
            ndiff = au != bu
            a = np.where(ndiff, au, a)
            b = np.where(ndiff, bu, b)
        parent = up[a, 0]
        lca = np.where(parent != -1, parent, 0)
        lca = np.where(a == b, a, lca)
        return lca


# --------------------------------------------------------------------------
# Newick parser (minimal, supports nested trees, quotes, branch lengths, comments)
# --------------------------------------------------------------------------
def parse_newick_string(s):
    s = s.strip()
    if s.endswith(";"):
        s = s[:-1]
    i = [0]

    def peek():
        return s[i[0]] if i[0] < len(s) else None

    def skip_ws():
        while i[0] < len(s) and s[i[0]] in " \t\r\n":
            i[0] += 1

    def read_token(endchars):
        start = i[0]
        while i[0] < len(s) and s[i[0]] not in endchars:
            i[0] += 1
        return s[start:i[0]]

    def read_label():
        skip_ws()
        if i[0] >= len(s):
            return None
        c = s[i[0]]
        if c in "(),:[];":
            return None
        if c in ("'", '"'):
            q = c
            i[0] += 1
            buf = []
            while i[0] < len(s) and s[i[0]] != q:
                buf.append(s[i[0]])
                i[0] += 1
            i[0] += 1
            return "".join(buf)
        return read_token("(),:[];")

    def read_length():
        skip_ws()
        if i[0] < len(s) and s[i[0]] == ":":
            i[0] += 1
            skip_ws()
            start = i[0]
            while i[0] < len(s) and (s[i[0]].isdigit() or s[i[0]] in "+-.eE"):
                i[0] += 1
            try:
                return float(s[start:i[0]]) if i[0] > start else None
            except ValueError:
                return None
        return None

    def read_comment():
        skip_ws()
        if i[0] < len(s) and s[i[0]] == "[":
            i[0] += 1
            start = i[0]
            depth = 1
            while i[0] < len(s) and depth > 0:
                if s[i[0]] == "[":
                    depth += 1
                elif s[i[0]] == "]":
                    depth -= 1
                if depth > 0:
                    i[0] += 1
            i[0] += 1
            return s[start:i[0] - 1]
        return None

    def parse_node():
        skip_ws()
        node = Node()
        if peek() == "(":
            i[0] += 1
            skip_ws()
            while True:
                child = parse_node()
                child.parent = node
                node.children.append(child)
                skip_ws()
                c = peek()
                if c == ",":
                    i[0] += 1
                    skip_ws()
                    continue
                if c == ")":
                    i[0] += 1
                    break
        lab = read_label()
        if lab is not None:
            node.name = lab
        node.length = read_length()
        while True:
            cm = read_comment()
            if cm is None:
                break
            node._comment = cm
        return node

    return parse_node()


# --------------------------------------------------------------------------
# Indexed tree with LCA (binary lifting) and edge/path helpers
# --------------------------------------------------------------------------
class PhyloTree:
    def __init__(self, root):
        self.root = root
        self.nodes = []
        self.node_index = {}
        self._index(root, None, 0)
        self.n_nodes = len(self.nodes)
        self.parent = [None] * self.n_nodes
        self.children = [[] for _ in range(self.n_nodes)]
        self.depth = [0] * self.n_nodes
        self.is_leaf = [False] * self.n_nodes
        self.leaf_names = []
        self.leaf_index = {}
        self.name_to_idx = {}
        for idx, node in enumerate(self.nodes):
            self.parent[idx] = self.node_index[node.parent] if node.parent is not None else None
            self.children[idx] = [self.node_index[c] for c in node.children]
            self.depth[idx] = node._depth
            self.is_leaf[idx] = (len(node.children) == 0)
            if self.is_leaf[idx]:
                self.leaf_names.append(node.name)
                self.leaf_index[node.name] = idx
            if node.name:
                self.name_to_idx[node.name] = idx
        # Edges are identified by the *child* node index (every non-root node).
        self.edges = [idx for idx in range(self.n_nodes) if self.parent[idx] is not None]
        self.n_edges = len(self.edges)
        # path_to_root[child_idx] = set of edge ids from that node up to (not incl.) root
        self.path_to_root = [set() for _ in range(self.n_nodes)]
        for idx in range(self.n_nodes):
            cur = idx
            while self.parent[cur] is not None:
                self.path_to_root[idx].add(cur)
                cur = self.parent[cur]
        # integer bitmask of the path edges (fast XOR for path(u, v))
        self.path_mask = [0] * self.n_nodes
        for idx in range(self.n_nodes):
            m = 0
            for e in self.path_to_root[idx]:
                m |= (1 << e)
            self.path_mask[idx] = m
        # binary lifting table for LCA
        LOG = max(1, self.n_nodes.bit_length())
        self.up = [[None] * LOG for _ in range(self.n_nodes)]
        for idx in range(self.n_nodes):
            self.up[idx][0] = self.parent[idx]
        for k in range(1, LOG):
            for idx in range(self.n_nodes):
                p = self.up[idx][k - 1]
                self.up[idx][k] = self.up[p][k - 1] if p is not None else None
        # numpy view of the lifting table (None -> -1) for vectorised LCA
        self.up_arr = np.full((self.n_nodes, LOG), -1, dtype=np.int64)
        for idx in range(self.n_nodes):
            row = self.up[idx]
            for k in range(LOG):
                v = row[k]
                self.up_arr[idx, k] = -1 if v is None else v
        # ancestor matrix anc[j][i] = j is i or ancestor of i
        self.anc = np.zeros((self.n_nodes, self.n_nodes), dtype=bool)
        for idx in range(self.n_nodes):
            cur = idx
            while cur is not None:
                self.anc[cur, idx] = True
                cur = self.parent[cur]
        self.depth_arr = np.array(self.depth, dtype=np.int64)
        # Lightweight LCA engine (numpy arrays only) for fast, picklable
        # cross-process transfer during parallel quartet counting.
        self.lca = LCAIndex(self.anc, self.depth_arr, self.up_arr, self.n_nodes)

    def _index(self, node, parent, d):
        node._depth = d
        idx = len(self.nodes)
        self.nodes.append(node)
        self.node_index[node] = idx
        for c in node.children:
            self._index(c, node, d + 1)

    def lca_pair(self, a, b):
        if a is None or b is None:
            return None
        x, y = a, b
        if self.depth[x] < self.depth[y]:
            x, y = y, x
        diff = self.depth[x] - self.depth[y]
        k = 0
        while diff:
            if diff & 1:
                x = self.up[x][k]
            diff >>= 1
            k += 1
        if x == y:
            return x
        for k in range(len(self.up[x]) - 1, -1, -1):
            if self.up[x][k] is not None and self.up[x][k] != self.up[y][k]:
                x = self.up[x][k]
                y = self.up[y][k]
        return self.up[x][0]

    def lca_batch(self, a_arr, b_arr, chunk=200000):
        """Vectorised LCA over arrays of node indices."""
        a_arr = np.asarray(a_arr, dtype=np.int64)
        b_arr = np.asarray(b_arr, dtype=np.int64)
        out = np.empty(len(a_arr), dtype=np.int64)
        for s in range(0, len(a_arr), chunk):
            ae = a_arr[s:s + chunk]
            be = b_arr[s:s + chunk]
            # (n_nodes, chunk) boolean: anc[m, q] = m ancestor of ae[q] and be[q]
            mask = self.anc[:, ae] & self.anc[:, be]
            weighted = mask * self.depth_arr[:, None]
            out[s:s + chunk] = np.argmax(weighted, axis=0)
        return out

    def lca_matrix(self, nodes=None):
        """Return an (m x m) matrix of LCA *local indices* for the given nodes.

        If *nodes* is None, returns the full (n_nodes x n_nodes) matrix.  Built
        once per tree with a vectorised pass over the ancestor matrix; quartet
        resolution then costs O(1) per quartet instead of repeated O(n) calls.
        Restricting to the actually-present leaves (k << n for partial gene
        trees, or k == n) keeps this O(n*k^2) instead of O(n^3)."""
        if nodes is None:
            nodes = np.arange(self.n_nodes, dtype=np.int64)
        nodes = np.asarray(nodes, dtype=np.int64)
        k = len(nodes)
        if k <= 1:
            return np.zeros((k, k), dtype=np.int64)
        # A[kk, i] = True iff node kk is an ancestor of nodes[i].
        A = self.anc[:, nodes]            # (n_nodes, k) bool
        depth = self.depth_arr
        L = np.empty((k, k), dtype=np.int64)
        for i in range(k):
            common = A[:, i:i + 1] & A     # (n_nodes, k) bool
            weighted = common.astype(np.int64) * depth[:, None]  # (n_nodes, k) int64
            L[i, :] = np.argmax(weighted, axis=0)
        return L

    def adjacent_edge(self, u, v):
        if self.parent[u] == v:
            return u
        if self.parent[v] == u:
            return v
        return None

    def lca_node_batch(self, a_arr, b_arr):
        """Vectorised LCA over *node-index* arrays using the binary-lifting table.

        Unlike lca_matrix (which is restricted to a leaf subset and returns local
        indices), this works on the full node space and returns node indices, so
        it is safe for arbitrary node pairs (including the internal-node MRCA of
        four leaves).  Uses the (n_nodes x LOG) lifting table directly, O(LOG)
        numpy passes regardless of Q."""
        a = np.asarray(a_arr, dtype=np.int64).copy()
        b = np.asarray(b_arr, dtype=np.int64).copy()
        up = self.up_arr
        LOG = up.shape[1]
        da = self.depth_arr[a]
        db = self.depth_arr[b]
        swap = da < db
        if swap.any():
            a, b = np.where(swap, b, a), np.where(swap, a, b)
            da, db = self.depth_arr[a], self.depth_arr[b]
        diff = da - db
        for k in range(LOG):
            bit = (diff >> k) & 1
            if bit.any():
                a = np.where(bit, up[a, k], a)
        for k in range(LOG - 1, -1, -1):
            au = up[a, k]
            bu = up[b, k]
            ndiff = au != bu
            a = np.where(ndiff, au, a)
            b = np.where(ndiff, bu, b)
        # After climbing, a and b are siblings (or identical). Their parent is the
        # LCA -- but the root node has no parent (up == -1), so map that to the
        # root node index (0). If a == b they were already the same node, whose
        # LCA is the node itself (not its parent).
        parent = up[a, 0]
        lca = np.where(parent != -1, parent, 0)
        lca = np.where(a == b, a, lca)
        return lca


# --------------------------------------------------------------------------
# Vectorised quartet generation (no Python-level tuple list)
# --------------------------------------------------------------------------
def generate_quartets(n):
    """Return all C(n, 4) 4-combinations of ``range(n)`` as a (Q, 4) array.

    The naive ``np.array(list(combinations(range(n), 4)))`` first materialises a
    Python list of ~Q tuples (Q can be tens of millions for n~200), which alone
    costs multiple gigabytes and is the dominant memory offender for large
    reference trees.  This decoder uses the combinatorial number system and a
    precomputed C(x, k) lookup table with ``np.searchsorted``, producing the
    full array in a handful of vectorised passes with no intermediate Python
    objects.

    The entries are leaf *positions* (0..n-1), so ``int16`` is exact for any
    realistic tree (n <= 32767) and halves the resident footprint of this, the
    single largest array in the pipeline, versus ``int32``."""
    Q = math.comb(n, 4)
    if Q == 0:
        return np.empty((0, 4), dtype=np.int32)
    xs = np.arange(n + 1, dtype=np.int64)
    # C(x, k) = 0 for x < k (clamped so searchsorted stays well-defined).
    C1 = xs
    C2 = np.where(xs >= 2, xs * (xs - 1) // 2, 0)
    C3 = np.where(xs >= 3, xs * (xs - 1) * (xs - 2) // 6, 0)
    C4 = np.where(xs >= 4, xs * (xs - 1) * (xs - 2) * (xs - 3) // 24, 0)
    ranks = np.arange(Q, dtype=np.int64)
    # Decode rank = C(a,1) + C(b,2) + C(c,3) + C(d,4) with a<b<c<d.
    d = np.searchsorted(C4, ranks, side="right") - 1
    r1 = ranks - C4[d]
    c = np.searchsorted(C3, r1, side="right") - 1
    r2 = r1 - C3[c]
    b = np.searchsorted(C2, r2, side="right") - 1
    a = r2 - C2[b]  # C(a, 1) == a
    out_dtype = np.int16 if n <= 32767 else np.int32
    out = np.empty((Q, 4), dtype=out_dtype)
    out[:, 0] = a
    out[:, 1] = b
    out[:, 2] = c
    out[:, 3] = d
    return out


# --------------------------------------------------------------------------
# Reference-side quartet preparation
# --------------------------------------------------------------------------
def _lca_at(a, b, root, L, depth):
    """LCA of nodes *a*, *b* when the tree is re-rooted at *root*.

    This is the "odd man out" rule of QuartetScores'
    ``TreeInformation::lowestCommonAncestorIdx``: the median of three nodes in
    an unrooted tree.  In a rooted representation it is simply the deepest of
    the three pairwise LCAs.  All arguments are node-index arrays; ``L`` is the
    full node-indexed LCA matrix and ``depth`` the node-depth array.
    """
    l1 = L[a, b]
    l2 = L[a, root]
    l3 = L[b, root]
    d1, d2, d3 = depth[l1], depth[l2], depth[l3]
    out = l1
    take2 = (d2 > d1) & (d2 >= d3)
    out = np.where(take2, l2, out)
    take3 = (d3 > d1) & (d3 > d2)
    out = np.where(take3, l3, out)
    return out


def _first_step_toward(node, target, ref):
    """Neighbour of *node* on the path to descendant *target* (vectorised).

    ``node`` is an ancestor of ``target``; binary lifting climbs ``target`` to
    the child of ``node`` that contains it in one vectorised pass.
    """
    node = np.asarray(node, dtype=np.int64)
    target = np.asarray(target, dtype=np.int64)
    steps = ref.depth_arr[target] - ref.depth_arr[node] - 1
    cur = target.copy()
    up = ref.up_arr
    for k in range(up.shape[1]):
        bit = (steps >> k) & 1
        if bit.any():
            cur = np.where(bit, up[cur, k], cur)
    return cur


def _neighbour_slots(ref):
    """(n_nodes, 3) neighbour indices (parent first, then children), -1 padded."""
    nb = np.full((ref.n_nodes, 3), -1, dtype=np.int64)
    for i in range(ref.n_nodes):
        slots = []
        if ref.parent[i] is not None:
            slots.append(ref.parent[i])
        slots.extend(ref.children[i])
        nb[i, :len(slots)] = slots[:3]
    return nb


def _side_slots(slots, toward):
    """The two neighbours of a node other than *toward*, in stable row order."""
    c0, c1, c2 = slots[:, 0], slots[:, 1], slots[:, 2]
    s0 = np.where(c0 != toward, c0, np.where(c1 != toward, c1, c2))
    s1a = np.where((c1 != toward) & (c1 != s0), c1, -1)
    s1 = np.where(s1a >= 0, s1a,
                  np.where((c2 != toward) & (c2 != s0), c2, -1))
    return s0, s1


def prepare_reference_ex(ref):
    """QuartetScores-compatible reference preparation.

    Returns ``(quartets, r_ref, u, v, lq_from, lq_to, qp_swap)`` where

    * ``r_ref`` is the unrooted quartet topology decided by Theorem 1 (the
      same three-LCA-pair distance test used by QuartetScores), *not* the old
      "deepest single LCA" heuristic which is wrong for internal roots;
    * ``u, v`` are QuartetScores' ``nodePairForQuartet`` node pair (the meta-
      quartet endpoints, after the ancestor/descendant narrowing);
    * ``lq_from, lq_to`` are QuartetScores' narrowed LQ path ends (lines
      317-326 of ``QuartetScoreComputer.hpp``);
    * ``qp_swap`` records whether the two *alternative* topologies of a
      quartet must be exchanged when accumulating its metaquartet counts.
      ``log_score`` is symmetric in q2/q3 for a single quartet, but the QP
      aggregation sums counts over many quartets: per-quartet orientation
      changes the aggregate q2/q3 skew and therefore the final score.
    """
    leaf_names = ref.leaf_names
    n = ref.n_leaves = len(leaf_names)
    # map leaf position -> reference node index
    ref_node_of_pos = np.array(
        [ref.name_to_idx[name] for name in leaf_names], dtype=np.int32)
    quartets = generate_quartets(n)
    n0, n1, n2, n3 = (ref_node_of_pos[quartets[:, i]] for i in range(4))
    # Reference LCA matrix (node-indexed; row-wise construction bounds memory)
    L = ref.lca_matrix()
    depth = ref.depth_arr
    # Theorem-1 reference topology (QuartetScores uses the same distance test
    # on both the reference and evaluation sides).
    r_ref = resolve_topology_matrix(L, n0, n1, n2, n3, ref)
    # Unresolved quartets (polytomies) are skipped by QuartetScores.  Pin them
    # to a safe topology for indexing; their paths are zeroed out below.
    valid_topo = r_ref >= 0
    if not valid_topo.all():
        r_ref = np.where(valid_topo, r_ref, 0).astype(np.int8)
    # a,b = reference pair; c,d = complement pair (QuartetScores ordering)
    a = n0
    b = np.where(r_ref == 0, n1, np.where(r_ref == 1, n2, n3))
    c = np.where(r_ref == 0, n2, np.where(r_ref == 1, n1, n1))
    d = np.where(r_ref == 0, n3, np.where(r_ref == 1, n3, n2))
    u0 = L[a, b]
    v0 = L[c, d]
    # nodePairForQuartet: narrow the deeper of the two LCAs when one pair's
    # LCA already lies inside the other pair's clade.
    u_narrow = _lca_at(a, b, v0, L, depth)
    cond = u0 == u_narrow
    v_narrow = _lca_at(c, d, u0, L, depth)
    u = np.where(cond, u0, u_narrow)
    v = np.where(cond, v_narrow, v0)
    # LQ path ends: clip the path so it does not extend above the ancestor LCA.
    cond2 = v0 == _lca_at(c, d, u0, L, depth)
    lq_from = np.where(cond2, _lca_at(a, b, v0, L, depth), u0)
    lq_to = np.where(cond2, v0, _lca_at(c, d, u0, L, depth))
    # QP metaquartet orientation: which of a,c falls into the "first" side
    # subtree at u / v.  Following QuartetScores' link ordering, a quartet is
    # aligned when both fall into the corresponding side (first/first or
    # second/second); otherwise q2 and q3 are exchanged.  A global swap of
    # either end's two sides does not change the score, so the stable parent-
    # first/children ordering used here is equivalent.
    parent = np.array([-1 if p is None else p for p in ref.parent],
                      dtype=np.int64)
    lca_uv = ref.lca_node_batch(u, v)
    u_toward = np.where(u == lca_uv, _first_step_toward(u, v, ref), parent[u])
    v_toward = np.where(v == lca_uv, _first_step_toward(v, u, ref), parent[v])
    nb = _neighbour_slots(ref)
    su0, su1 = _side_slots(nb[u], u_toward)
    sv0, sv1 = _side_slots(nb[v], v_toward)
    a_in_u = ref.anc[u, a]
    c_in_v = ref.anc[v, c]
    a_link = np.where(a_in_u, _first_step_toward(u, a, ref), parent[u])
    c_link = np.where(c_in_v, _first_step_toward(v, c, ref), parent[v])
    a_side = np.where(a_link == su0, 0, 1)
    c_side = np.where(c_link == sv0, 0, 1)
    qp_swap = (a_side != c_side) & (su0 >= 0) & (su1 >= 0) \
        & (sv0 >= 0) & (sv1 >= 0)
    # A polytomy in the reference can leave a quartet unresolved (topology -1);
    # QuartetScores ignores those quartets entirely.  Pin them to the root so
    # they contribute neither to LQ (empty path) nor to any metaquartet.
    if not valid_topo.all():
        u = np.where(valid_topo, u, 0)
        v = np.where(valid_topo, v, 0)
        lq_from = np.where(valid_topo, lq_from, 0)
        lq_to = np.where(valid_topo, lq_to, 0)
        qp_swap = qp_swap & valid_topo
    # int16 halves the footprint of these Q-length arrays versus int32.
    dt = np.int16 if ref.n_nodes <= 30000 else np.int32
    return (quartets, r_ref.astype(np.int8), u.astype(dt), v.astype(dt),
            lq_from.astype(dt), lq_to.astype(dt), qp_swap)


def prepare_reference(ref):
    """Backward-compatible 4-tuple view of :func:`prepare_reference_ex`."""
    (quartets, r_ref, u, v, lq_from, lq_to, qp_swap) = prepare_reference_ex(ref)
    ref._eqp_lq_from = lq_from
    ref._eqp_lq_to = lq_to
    ref._eqp_qp_swap = qp_swap
    return quartets, r_ref, u, v


def _lca_distance_matrix(lca, x, y, z, w, depth):
    """Distance in edges between LCA(x,y) and LCA(z,w), vectorised.

    This is Theorem 1 of Zhou et al. (2020) Supplementary Text: an unrooted
    quartet ab|cd is resolved iff the distance between the two pair LCAs is
    strictly larger than for both alternative pairings.  Implemented in
    QuartetScores as ``TreeInformation::distanceInEdges(lca(a,b), lca(c,d))``.
    """
    n = lca.shape[0]
    L = lca.ravel()
    p = x * n + y
    q = z * n + w
    l1 = L[p]
    l2 = L[q]
    inner = L[l1 * n + l2]
    return depth[l1] + depth[l2] - 2 * depth[inner]


def resolve_topology_matrix(lca, a, b, c, d, lca_index):
    """Vectorised quartet resolution (unrooted, root-position independent).

    The old implementation picked the *deepest single* LCA among the three
    candidate pairs, which is only valid when the tree is rooted at a leaf.
    For an internal root the same unrooted quartet can have all three pair
    LCAs at equal depth, so most quartets were silently marked unresolved or
    assigned to the wrong topology.  We now follow Theorem 1 exactly, the same
    criterion used by QuartetScores' C++ source.
    """
    a = np.asarray(a, dtype=np.int32)
    b = np.asarray(b, dtype=np.int32)
    c = np.asarray(c, dtype=np.int32)
    d = np.asarray(d, dtype=np.int32)
    depth = lca_index.depth_arr.astype(np.int32, copy=False)
    d0 = _lca_distance_matrix(lca, a, b, c, d, depth)
    d1 = _lca_distance_matrix(lca, a, c, b, d, depth)
    d2 = _lca_distance_matrix(lca, a, d, b, c, depth)
    topo = np.full(a.shape, -1, dtype=np.int8)
    topo[(d0 > d1) & (d0 > d2)] = 0
    topo[(d1 > d0) & (d1 > d2)] = 1
    topo[(d2 > d0) & (d2 > d1)] = 2
    return topo


# --------------------------------------------------------------------------
# Quartet counting (vectorised, length-independent, multiprocessing)
# --------------------------------------------------------------------------
# Worker state for the process pool.  The reference quartets are placed in
# shared memory (one physical copy mapped by every worker) and the per-worker
# running tally lives in ``_MP_LOCAL``; at the end each worker returns exactly
# one compact array instead of pickling a result back for every chunk.
_MP_QUARTETS = None
_MP_Q = None
_MP_LOCAL = None
_MP_COUNT_DTYPE = None
_MP_IN_WORKER = False
_MP_SHM = None  # keeps the shared-memory segment alive for the worker's lifetime


def _mp_init(quartets, Q):
    global _MP_QUARTETS, _MP_Q, _MP_LOCAL, _MP_COUNT_DTYPE, _MP_IN_WORKER
    _MP_QUARTETS = quartets
    _MP_Q = Q
    _MP_LOCAL = np.zeros((Q, 3), dtype=np.uint32)
    _MP_COUNT_DTYPE = np.uint32
    _MP_IN_WORKER = True


def _mp_init_shm(name, Q, shape, dtype, count_dtype):
    global _MP_QUARTETS, _MP_Q, _MP_LOCAL, _MP_COUNT_DTYPE, _MP_IN_WORKER, _MP_SHM
    _MP_Q = Q
    shm = shared_memory.SharedMemory(name=name)
    # Keep a reference on the worker so the mapping is not closed/unmapped while
    # the worker is still reading _MP_QUARTETS from it.
    _MP_SHM = shm
    _MP_QUARTETS = np.ndarray(shape, dtype=dtype, buffer=shm.buf)
    _MP_LOCAL = np.zeros((Q, 3), dtype=count_dtype)
    _MP_COUNT_DTYPE = count_dtype
    _MP_IN_WORKER = True


# Resolve at most this many quartets per vectorised pass.  This bounds the
# transient (per-tree) memory: resolution materialises a handful of Q-length
# arrays, so a single worker never balloons to gigabytes even for n~200.
_QUARTET_BLOCK = 2_000_000


def _resolve_block(lca, row, quartets, qids_block, lca_index):
    """Resolve one block of quartet ids for a single eval tree.

    Returns ``(quartet_ids, block_counts)`` where ``block_counts`` is a
    ``(len(quartet_ids), 3)`` int64 array of per-quartet topology tallies for
    this block.  The caller (``_count_chunk`` / ``_count_one_serial``) decides
    where to accumulate them (the worker-local ``_MP_LOCAL`` or the ``counts``
    array).  Keeping the tally block-sized -- instead of
    a full ``(Q, 3)`` -- is what bounds transient memory for large jobs.
    """
    q = quartets[qids_block]
    a = row[q[:, 0]]
    b = row[q[:, 1]]
    c = row[q[:, 2]]
    d = row[q[:, 3]]
    topo = resolve_topology_matrix(lca, a, b, c, d, lca_index)
    good = topo >= 0
    qg = qids_block[good]
    tg = topo[good]
    if qg.size == 0:
        return qg, np.empty((0, 3), dtype=np.int64)
    # Scatter-add using a block-local index so the bincount is only block-sized
    # (a few MB) instead of Q*3 (~168M entries for n~200 -> >1 GB).
    local_idx = np.arange(qg.size, dtype=np.int64)
    flat = (local_idx * 3 + tg).astype(np.int64)
    bc = np.bincount(flat, minlength=qg.size * 3).astype(np.int64)
    return qg, bc.reshape(qg.size, 3)


def _count_chunk(tree_rows):
    """Pool worker: accumulate a *chunk* of (tree_lca, row) pairs into the
    worker-local ``_MP_LOCAL`` and return it exactly once, together with the
    number of trees in the chunk (for progress reporting).

    Each worker is handed exactly one chunk, so the parent sums ``nprocs``
    compact arrays -- one per worker -- with no sentinel and no risk of
    double-counting or dropping a worker's contribution (the old single-sentinel
    design dropped every worker but one, under-counting when nprocs > 1).

    Memory is bounded by the in-place ``usable`` mask (a single Q-length buffer
    rather than 4 simultaneous temporaries) and by block-sized resolution
    inside ``_resolve_block``; the per-worker ``_MP_LOCAL`` is a single (Q, 3)
    array of ``count_dtype``.
    """
    Q = _MP_Q
    quartets = _MP_QUARTETS
    local = _MP_LOCAL
    local[:] = 0
    q0 = quartets[:, 0]   # views (no extra allocation beyond the tiny view obj)
    q1 = quartets[:, 1]
    q2 = quartets[:, 2]
    q3 = quartets[:, 3]
    count_dtype = _MP_COUNT_DTYPE
    done = 0
    for (t, row) in tree_rows:
        present = row >= 0
        # usable = all four leaves present in this gene tree.  Build it in a
        # single in-place buffer (no 4 simultaneous Q-length boolean temporaries,
        # which previously peaked at ~5 x 51 MiB per worker).
        usable = present[q0].copy()
        np.logical_and(usable, present[q1], out=usable)
        np.logical_and(usable, present[q2], out=usable)
        np.logical_and(usable, present[q3], out=usable)
        qids = np.nonzero(usable)[0]
        del usable
        if qids.size == 0:
            done += 1
            continue
        # Full node-indexed LCA matrix for this eval tree, built ONCE per tree.
        # lca_matrix() is now row-wise so its transient memory is O(n*k) int64
        # (~1 MB for n~380) instead of the old O(n^3) (~440 MB) blowup.
        lca = t.lca_matrix()
        for s in range(0, qids.size, _QUARTET_BLOCK):
            qg, block_counts = _resolve_block(lca, row, quartets,
                                             qids[s:s + _QUARTET_BLOCK], t)
            if qg.size == 0:
                continue
            local[qg, :] += block_counts.astype(count_dtype, copy=False)
        done += 1
    return local, done


def _count_one_serial(t, row, counts, quartets, Q, q0, q1, q2, q3):
    """Serial equivalent that accumulates directly into *counts*."""
    present = row >= 0
    usable = present[q0].copy()
    np.logical_and(usable, present[q1], out=usable)
    np.logical_and(usable, present[q2], out=usable)
    np.logical_and(usable, present[q3], out=usable)
    qids = np.nonzero(usable)[0]
    del usable
    if qids.size == 0:
        return
    lca = t.lca_matrix()
    for s in range(0, qids.size, _QUARTET_BLOCK):
        qg, block_counts = _resolve_block(lca, row, quartets,
                                         qids[s:s + _QUARTET_BLOCK], t)
        if qg.size == 0:
            continue
        counts[qg, :] += block_counts.astype(counts.dtype, copy=False)


# --------------------------------------------------------------------------
# Quartet counting (vectorised, length-independent)
# --------------------------------------------------------------------------
def count_quartets(ref, eval_trees, quartets, nprocs=None, progress=None):
    """Count the three resolved topologies for every reference quartet across the
    evaluation trees.  quartets are in *leaf-position* space (0..n-1, ref order).
    Each evaluation tree is translated to its own node-index space by leaf name.
    Returns counts array Qx3 (uint16 when the number of gene trees is <= 65535,
    otherwise uint32 -- a quartet is hit at most once per gene tree, so uint16 is
    exact for the typical case and halves the resident footprint).

    Memory is bounded for large jobs (n~200, m~thousands): the reference quartets
    are shared via :mod:`multiprocessing.shared_memory` (one physical copy mapped
    by every worker instead of one initargs copy per worker), resolution runs in
    bounded blocks, and each worker returns a single compact array.  If shared
    memory is unavailable the code falls back to a serial run.

    ``progress`` is an optional callable ``progress(done, total)`` invoked once
    per evaluated tree (``total`` = number of trees) so a GUI can report
    progress.  It is called from the driver thread/process and must be
    thread-safe on the caller's side."""
    Q = quartets.shape[0]
    if Q == 0:
        if progress:
            progress(0, 0)
        return np.zeros((Q, 3), dtype=np.uint32)
    n = len(ref.leaf_names)
    ref_name_pos = {name: p for p, name in enumerate(ref.leaf_names)}
    # eval_node_of_pos[ti, p] = eval-tree node index of ref leaf position p (-1 if absent)
    eval_node_of_pos = np.full((len(eval_trees), n), -1, dtype=np.int64)
    for ti, t in enumerate(eval_trees):
        for name in t.leaf_names:
            if name not in ref_name_pos:
                raise ValueError("Evaluation tree has taxon '%s' absent from "
                                 "reference tree" % name)
            p = ref_name_pos[name]
            eval_node_of_pos[ti, p] = t.leaf_index[name]

    ntrees = len(eval_trees)
    if ntrees == 0:
        if progress:
            progress(0, 0)
        return np.zeros((Q, 3), dtype=np.uint32)

    if nprocs is None:
        nprocs = min(mp.cpu_count(), 8)
    if nprocs < 1:
        nprocs = 1
    # Defensive: never spawn nested pools.  If this call runs inside a worker
    # process (e.g. a test harness that re-enters main), fall back to serial so
    # we don't recurse into more pools.
    if _MP_IN_WORKER and nprocs > 1:
        nprocs = 1

    # Pass the lightweight LCAIndex (numpy arrays only) rather than the full
    # PhyloTree: the latter carries Python Node objects / parent-child lists
    # that are expensive to pickle across processes and negate any speedup.
    tasks = [(eval_trees[k].lca, np.ascontiguousarray(eval_node_of_pos[k]))
             for k in range(ntrees)]

    # A quartet can be hit at most once per gene tree, so the per-worker tally
    # never exceeds the number of gene trees.  uint16 (<= 65535 trees) keeps
    # each worker's returned array small; the parent sums into uint32.
    count_dtype = np.uint16 if ntrees <= 65535 else np.uint32
    # Column views of the quartets array (no extra allocation) reused by every
    # tree for the "all four leaves present" mask.
    q0 = quartets[:, 0]
    q1 = quartets[:, 1]
    q2 = quartets[:, 2]
    q3 = quartets[:, 3]

    if nprocs == 1:
        # Serial: accumulate directly, no pool, no shared memory.
        counts = np.zeros((Q, 3), dtype=count_dtype)
        for k, (t, row) in enumerate(tasks):
            _count_one_serial(t, row, counts, quartets, Q, q0, q1, q2, q3)
            if progress:
                progress(k + 1, ntrees)
        return counts

    try:
        # Shared reference quartets (one physical copy mapped by every worker
        # instead of one initargs copy per worker, which previously copied the
        # ~430 MiB quartets into every worker and exhausted memory).  Each worker
        # keeps its own compact (Q, 3) tally and returns it exactly once; the
        # parent sums the nprocs arrays.  No sentinel, no lock, no shared tally.
        shm = shared_memory.SharedMemory(
            create=True, size=int(quartets.nbytes))
        qview = np.ndarray(quartets.shape, dtype=quartets.dtype, buffer=shm.buf)
        qview[:] = quartets
        counts = np.zeros((Q, 3), dtype=count_dtype)
        try:
            # Split the trees into exactly nprocs balanced chunks so each worker
            # returns one compact array (its chunk's total).  This avoids the
            # sentinel/double-counting bug of returning per-worker state via a
            # single sentinel.
            chunks = [[] for _ in range(nprocs)]
            for i, task in enumerate(tasks):
                chunks[i % nprocs].append(task)
            with mp.Pool(processes=nprocs, initializer=_mp_init_shm,
                        initargs=(shm.name, Q, tuple(quartets.shape),
                                  quartets.dtype, count_dtype)) as pool:
                done = 0
                for local, n_trees in pool.imap_unordered(_count_chunk, chunks):
                    counts += local.astype(count_dtype)
                    done += n_trees
                    if progress:
                        progress(done, ntrees)
        finally:
            try:
                shm.close()
            finally:
                shm.unlink()
        return counts
    except Exception:
        # Fallback to serial if the pool / shared memory cannot be used.
        counts = np.zeros((Q, 3), dtype=count_dtype)
        for k, (t, row) in enumerate(tasks):
            _count_one_serial(t, row, counts, quartets, Q, q0, q1, q2, q3)
            if progress:
                progress(k + 1, ntrees)
        return counts


# --------------------------------------------------------------------------
# log_score (exact port of the C++ formula)
# --------------------------------------------------------------------------
def log_score_vec(q1, q2, q3):
    # float32 is ample for scores in [-1, 1] and halves the temporary footprint
    # (every (Q,) array is ~215 MiB instead of ~430 MiB at n~190).
    total = (q1 + q2 + q3).astype(np.float32)
    qic = np.ones_like(total)  # float32
    nz = total > 0
    safe = np.where(total == 0, 1.0, total)
    p1 = np.where(nz, q1.astype(np.float32) / safe, 0.0).astype(np.float32)
    p2 = np.where(nz, q2.astype(np.float32) / safe, 0.0).astype(np.float32)
    p3 = np.where(nz, q3.astype(np.float32) / safe, 0.0).astype(np.float32)
    with np.errstate(divide="ignore", invalid="ignore"):
        qic = qic + np.where(p1 > 0, p1 * np.log(p1) / LOG3, 0.0) \
              + np.where(p2 > 0, p2 * np.log(p2) / LOG3, 0.0) \
              + np.where(p3 > 0, p3 * np.log(p3) / LOG3, 0.0)
    neg = (q1 < q2) | (q1 < q3)
    qic = np.where(neg, -qic, qic)
    qic = np.where(~nz, 0.0, qic)
    return qic


def log_score_scalar(q1, q2, q3):
    if q1 == 0 and q2 == 0 and q3 == 0:
        return 0.0
    s = q1 + q2 + q3
    if s == 0:
        return 0.0
    p1, p2, p3 = q1 / s, q2 / s, q3 / s
    qic = 1.0
    if p1 > 0:
        qic += p1 * math.log(p1) / LOG3
    if p2 > 0:
        qic += p2 * math.log(p2) / LOG3
    if p3 > 0:
        qic += p3 * math.log(p3) / LOG3
    if q1 < q2 or q1 < q3:
        return -qic
    return qic


# --------------------------------------------------------------------------
# Scoring: LQ-IC / QP-IC / EQP-IC per reference edge
# --------------------------------------------------------------------------
def compute_scores(ref, r_ref, u, v, counts, lq_from=None, lq_to=None,
                   qp_swap=None):
    """Score all edges (see 0.68 note in ``prepare_reference_ex``).

    ``lq_from/lq_to/qp_swap`` come from :func:`prepare_reference_ex`.  They are
    optional so older callers/tests that only pass the original five arguments
    keep working; in that case the legacy (un-narrowed, un-oriented) behaviour
    is used, or the values cached by :func:`prepare_reference` on ``ref``.
    """
    if lq_from is None:
        lq_from = getattr(ref, "_eqp_lq_from", u)
    if lq_to is None:
        lq_to = getattr(ref, "_eqp_lq_to", v)
    if qp_swap is None:
        qp_swap = getattr(ref, "_eqp_qp_swap", None)
    Q = r_ref.shape[0]
    ridx = np.arange(Q)
    # Per-quartet counts never exceed the number of gene trees (each gene tree
    # contributes at most one count per (quartet, topology)), so int32 is exact
    # and halves the temporary footprint versus int64 for ~56M quartets.
    q1 = counts[ridx, r_ref].astype(np.int32)
    q2 = counts[ridx, (r_ref + 1) % 3].astype(np.int32)
    q3 = counts[ridx, (r_ref + 2) % 3].astype(np.int32)
    qic_all = log_score_vec(q1, q2, q3).astype(np.float32)
    # q1/q2/q3 are only needed to build qic_all; drop them before the edge loops
    # so the LQ-IC phase holds far less memory.
    del q1, q2, q3

    inf = float("inf")
    # score arrays indexed by *node index* (the child node == the edge).  Root
    # node stays +inf (it has no incoming edge).
    LQIC = np.full(ref.n_nodes, inf)
    QPIC = np.full(ref.n_nodes, inf)
    EQPIC = np.full(ref.n_nodes, inf)

    # edge-on-path-to-root boolean matrix: edge_on_path[node, e] is True iff edge
    # id e (== child node index) lies on the path from `node` up to (not
    # including) the root.  Columns are indexed by node id (root col stays 0).
    edge_on_path = np.zeros((ref.n_nodes, ref.n_nodes), dtype=bool)
    for idx in range(ref.n_nodes):
        for e in ref.path_to_root[idx]:
            edge_on_path[idx, e] = True

    # --- LQ-IC: min over quartets whose QuartetScores LQ path covers edge e ---
    # The path ends are narrowed relative to (u, v); see prepare_reference_ex.
    for e in ref.edges:
        on_path = edge_on_path[lq_from, e] ^ edge_on_path[lq_to, e]
        if not on_path.any():
            continue
        mn = qic_all[on_path].min()
        if mn < LQIC[e]:
            LQIC[e] = mn
    # qic_all is only needed for LQ-IC; release it before the QP-IC phase so the
    # two big scoring stages never hold their temporaries simultaneously.
    del qic_all

    # --- QP-IC / EQP-IC: aggregate per metaquartet {u, v} ---
    # Group quartets by the unordered {u, v} pair and sum their counts.  Rebuild
    # the per-quartet counts from `counts` here (they were released above), and
    # free each intermediate as soon as it is consumed to cap peak memory.
    # Only quartets whose reference pair and complement pair have *distinct*
    # LCA nodes (u != v) define a metaquartet; the rest are degenerate and
    # contribute nothing.  Index by the integer positions of the True elements
    # -- using the boolean mask directly in ``counts[valid, r_ref]`` is a NumPy
    # trap: a boolean indexer is converted to its True positions (fewer than Q),
    # which then fails to broadcast against the integer ``r_ref`` (length Q).
    valid = u != v
    idx = np.nonzero(valid)[0]
    if idx.size == 0:
        return LQIC, QPIC, EQPIC
    uv_u = u[idx].astype(np.int32)
    uv_v = v[idx].astype(np.int32)
    rvi = r_ref[idx]
    uv_q1 = counts[idx, rvi].astype(np.int32)
    uv_q2 = counts[idx, (rvi + 1) % 3].astype(np.int32)
    uv_q3 = counts[idx, (rvi + 2) % 3].astype(np.int32)
    # Per-quartet orientation matters for the *aggregate*: q2/q3 must be
    # exchanged when a and c fall into opposite side subtrees of the
    # metaquartet (QuartetScores lines 283-306).  A single log_score call is
    # symmetric in q2/q3, but summing many quartets is not.
    if qp_swap is not None:
        sw = qp_swap[idx]
        if sw.any():
            old2, old3 = uv_q2, uv_q3
            uv_q2 = np.where(sw, old3, old2)
            uv_q3 = np.where(sw, old2, old3)
            del old2, old3
    # node-index products fit comfortably in int32 (n_nodes^2 << 2**31).
    N = np.int32(ref.n_nodes)
    key = np.minimum(uv_u, uv_v) * N + np.maximum(uv_u, uv_v)
    del uv_u, uv_v
    order = np.argsort(key, kind="stable")
    ks = key[order]
    del key
    uniq, first_idx = np.unique(ks, return_index=True)
    del ks
    # Reduce each count series on the fly (take + reduceat) so the three sorted
    # copies are never all resident at once.
    s1 = np.add.reduceat(uv_q1.take(order).astype(np.int64), first_idx)
    del uv_q1
    s2 = np.add.reduceat(uv_q2.take(order).astype(np.int64), first_idx)
    del uv_q2
    s3 = np.add.reduceat(uv_q3.take(order).astype(np.int64), first_idx)
    del uv_q3, order
    uu = (uniq // N).astype(np.int32)
    vv = (uniq % N).astype(np.int32)
    for i in range(uniq.size):
        qpic = log_score_scalar(int(s1[i]), int(s2[i]), int(s3[i]))
        uui = int(uu[i])
        vvi = int(vv[i])
        adj = ref.adjacent_edge(uui, vvi)
        if adj is not None:
            QPIC[adj] = qpic
        on_path = edge_on_path[uui, :] ^ edge_on_path[vvi, :]
        e_idx = np.nonzero(on_path)[0]
        if e_idx.size:
            EQPIC[e_idx] = np.minimum(EQPIC[e_idx], qpic)
    return LQIC, QPIC, EQPIC


# --------------------------------------------------------------------------
# Newick writer (genesis-compatible comments)
# --------------------------------------------------------------------------
_METRIC_RE = re.compile(r"([A-Za-z][A-Za-z0-9_-]*)\s*[:=]\s*([-+]?(?:[0-9]*\.[0-9]+|[0-9]+\.?)(?:[eE][-+]?[0-9]+)?)")


def write_annotated_newick(ref, lqic, qpic, eqpic, out_path):
    """Write the reference tree with edge comments [qp-ic:..;lq-ic:..;eqp-ic:..]."""
    node_by_idx = ref.nodes
    parent = ref.parent

    def fmt(x):
        if x == int(x):
            return str(int(x))
        return "%.6g" % x

    def fmt_metric(x):
        # QuartetScores writes doubles with std::to_string() -> fixed 6 places.
        return "%.6f" % x

    def serialize(idx):
        node = node_by_idx[idx]
        if ref.is_leaf[idx]:
            name = node.name or ""
            if name and (name[0] in "'\"") is False and any(ch in name for ch in " (),:;"):
                name = "'%s'" % name
            inner = name
        else:
            child_strs = [serialize(c) for c in ref.children[idx]]
            inner = "(" + ",".join(child_strs) + ")"
            if node.name:
                inner += node.name
        bl = node.length
        if bl is not None:
            inner += ":" + fmt(bl)
        # edge comment (edge id == idx, the child).  QuartetScores places the
        # comment after the branch length; match that ordering byte-for-byte.
        if idx in ref.edges:
            e = idx
            parts = []
            if not math.isinf(qpic[e]):
                parts.append("qp-ic:" + fmt_metric(qpic[e]))
            if not math.isinf(lqic[e]):
                parts.append("lq-ic:" + fmt_metric(lqic[e]))
            if not math.isinf(eqpic[e]):
                parts.append("eqp-ic:" + fmt_metric(eqpic[e]))
            if parts:
                inner += "[" + ";".join(parts) + "]"
        return inner

    s = serialize(ref.node_index[ref.root]) + ";"
    with open(out_path, "w") as f:
        f.write(s)
    return s


# --------------------------------------------------------------------------
# High level driver
# --------------------------------------------------------------------------
def run(ref_path, eval_path, out_path=None, eval_trees=None):
    ref = PhyloTree(parse_newick_string(open(ref_path).read()))
    if eval_trees is None:
        eval_trees = read_multitree(eval_path)
    (quartets, r_ref, u, v, lq_from, lq_to, qp_swap) = prepare_reference_ex(ref)
    counts = count_quartets(ref, eval_trees, quartets)
    # The full quartets array is no longer needed once counting is done; release
    # it (it can be ~900 MiB at n~190) before the scoring phase to keep peak
    # memory low on modest-RAM machines.
    del quartets
    LQIC, QPIC, EQPIC = compute_scores(ref, r_ref, u, v, counts,
                                       lq_from=lq_from, lq_to=lq_to,
                                       qp_swap=qp_swap)
    if out_path:
        write_annotated_newick(ref, LQIC, QPIC, EQPIC, out_path)
    return ref, counts, LQIC, QPIC, EQPIC


def run_eqp_ic(ref_tree, eval_trees, out_path=None, progress=None, nprocs=None):
    """High-level driver that operates on already-built :class:`PhyloTree`
    objects (the PhyloClear-facing layer builds these from its own tree model).

    Parameters
    ----------
    ref_tree : PhyloTree
        The reference (species) tree.  Should be fully resolved; polytomies are
        reported but yield no score on the unresolved edges.
    eval_trees : list[PhyloTree]
        The gene / evaluation trees.  Every leaf name must also appear in the
        reference tree.
    out_path : str or None
        When given, the reference is rewritten with
        ``[qp-ic:..;lq-ic:..;eqp-ic:..]`` edge comments and saved there.
    progress : callable or None
        ``progress(done, total)`` reporting counting-chunk completion.

    Returns
    -------
    dict
        ``ok`` (always True here; errors raise), ``ref``, ``counts`` (Qx3), and
        node-indexed ``LQIC`` / ``QPIC`` / ``EQPIC`` arrays plus ``output_path``.
    """
    (quartets, r_ref, u, v, lq_from, lq_to, qp_swap) = \
        prepare_reference_ex(ref_tree)
    counts = count_quartets(ref_tree, eval_trees, quartets,
                            nprocs=nprocs, progress=progress)
    # The full quartets array is no longer needed once counting is done; release
    # it (it can be ~900 MiB at n~190) before the scoring phase to keep peak
    # memory low on modest-RAM machines.
    del quartets
    LQIC, QPIC, EQPIC = compute_scores(ref_tree, r_ref, u, v, counts,
                                       lq_from=lq_from, lq_to=lq_to,
                                       qp_swap=qp_swap)
    if out_path:
        write_annotated_newick(ref_tree, LQIC, QPIC, EQPIC, out_path)
    return {
        "ok": True,
        "ref": ref_tree,
        "counts": counts,
        "LQIC": LQIC,
        "QPIC": QPIC,
        "EQPIC": EQPIC,
        "output_path": out_path,
    }


def read_multitree(path):
    text = open(path).read()
    trees = []
    for block in re.findall(r"\([^;]*\)\s*;", text):
        trees.append(PhyloTree(parse_newick_string(block)))
    if not trees:
        trees.append(PhyloTree(parse_newick_string(text)))
    return trees


if __name__ == "__main__":
    p = sys.argv[1] if len(sys.argv) > 1 else "ref.newick"
    e = sys.argv[2] if len(sys.argv) > 2 else "eval.newick"
    o = sys.argv[3] if len(sys.argv) > 3 else "out.newick"
    run(p, e, o)
    print("Wrote", o)
