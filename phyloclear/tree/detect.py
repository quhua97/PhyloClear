"""File-format detection and unified loading helpers."""

from .newick import parse_newick, parse_newick_string
from .nexus import parse_nexus, parse_nexus_string

NEXUS = "nexus"
NEWICK = "newick"

_EXT_MAP = {
    ".nwk": NEWICK,
    ".newick": NEWICK,
    ".tre": NEWICK,
    ".tree": NEWICK,
    ".nex": NEXUS,
    ".nexus": NEXUS,
    ".nxs": NEXUS,
    ".phy": NEWICK,
    # IQ-TREE writes *.treefile (and sometimes *.phy.treefile); it is plain
    # Newick, so unknown extensions already fall back to NEWICK below.
    ".treefile": NEWICK,
    ".contree": NEWICK,
}


def detect_format(text):
    """Detect the format of tree text content."""
    stripped = text.lstrip("\ufeff").lstrip()
    if stripped.lower().startswith("#nexus"):
        return NEXUS
    return NEWICK


def load_tree_string(text):
    """Parse tree text, auto-detecting Newick vs Nexus.

    Returns a list of :class:`Tree` (Nexus may hold several trees).
    """
    if detect_format(text) == NEXUS:
        return parse_nexus_string(text)
    return [parse_newick_string(text)]


def load_tree_file(path):
    """Load tree(s) from a file, auto-detecting format by content.

    The format is sniffed from the file's text (a leading ``#NEXUS`` header),
    not the extension, so a NEXUS document saved with a ``.treefile`` or
    ``.tre`` suffix (common for ASTRAL / IQ-TREE output) still loads correctly.
    """
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    return load_tree_string(text)


def detect_format_by_extension(path):
    """Extension-only heuristic (kept for callers that only have a path)."""
    import os

    ext = os.path.splitext(path)[1].lower()
    if ext in (".nex", ".nexus", ".nxs"):
        return NEXUS
    return NEWICK
