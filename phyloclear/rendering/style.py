"""Rendering configuration and default styles."""

from .layout import ALL_MODES, RECTANGULAR, RADIAL, CLADOGRAM  # re-export

__all__ = ["TreeStyle", "ALL_MODES", "RECTANGULAR", "RADIAL", "CLADOGRAM"]


class TreeStyle:
    """Global visual style for a tree rendering."""

    def __init__(self):
        # layout (default: rectangular phylogram, matching FigTree's default)
        self.layout_mode = RECTANGULAR
        # independent stretch of the tree: horizontal scales branch lengths,
        # vertical scales leaf spacing. 1.0 = no stretch.
        self.horizontal_stretch = 1.0
        self.vertical_stretch = 1.0
        # Length of the stem drawn to the left of the root, in the same units
        # as the branch lengths. 0.0 = no stem (FigTree's default).
        self.root_length = 0.0
        # Branch ordering: "default" | "ascending" | "descending" by clade size.
        self.branch_order = "default"
        # Collapsed clades are drawn as triangles. collapse_height is their
        # vertical height in units of the tip-to-tip spacing; 0.0 = automatic
        # (the clade keeps the vertical span of the tips it replaces).
        self.collapse_height = 0.0
        self.collapse_fill_color = "#cccccc"

        # 0.49 introduced deep grey-blue tree defaults; 0.60 reverts them to
        # pure black at the user's request (branches, labels, support values,
        # branch-length numbers, the scale bar and node markers). The UI
        # shell keeps its A theme; only the *tree* defaults changed.
        self.branch_color = "#000000"
        self.branch_width = 1.0
        # FigTree does not print per-branch length numbers by default; the
        # scale bar conveys the length instead. (User can re-enable in panel.)
        self.show_branch_lengths = False
        self.branch_length_font_size = 8.0
        self.branch_length_color = "#000000"
        self.show_scale_bar = True
        # 1.9: the scale bar can be given an exact length (branch-length
        # units). 0.0 = old behaviour: pick a nice round number automatically.
        self.scale_bar_length = 0.0
        # 0.08: the scale bar's line width and label font size are now
        # independent of the per-branch length numbers (which live in the
        # "Branch" group). They default to the former hard-coded values.
        self.scale_bar_line_width = 1.2
        self.scale_bar_font_size = 8.0
        # Offset from the automatic bottom-centre position, in scene pixels.
        # Kept in the style so dragging survives every later rebuild/export.
        self.scale_bar_offset_x = 0.0
        self.scale_bar_offset_y = 0.0

        # support values (hidden by default, matching FigTree)
        self.show_support = False
        self.support_font_size = 8.0
        # 1.9: publication figures use dark text, not red. 0.60: black again.
        self.support_color = "#000000"
        # Where a support value sits relative to its branching point.
        # "above_branch" = above the incoming horizontal branch, ending just
        # before the branching point (FigTree-style, requested by the user).
        # "below_node" is the pre-1.9 behaviour, kept as a fallback.
        self.support_position = "above_branch"
        # 0.09: two decimals is the typical precision for bootstrap / IC
        # scores (e.g. ASTRAL local PP and IQ-TREE supports rarely need more).
        # Trailing zeroes are stripped when formatting, so "100" still reads
        # "100" and "99.3" still reads "99.3".
        self.support_decimals = 2
        # Which of the tree's support metrics to draw. None = not configured
        # (fall back to the raw node label); [] = the user unchecked them all.
        self.support_fields = None
        # Prefix each value with a short metric name (useful when several IC
        # scores are shown together).
        self.support_show_names = False
        # 0.01: hide support values that fall below a per-metric threshold.
        # When enabled, every metric whose numeric value is below
        # ``support_hide_thresholds[key]`` is dropped from the on-screen label
        # (a value that is not a number is always kept). An empty dict means
        # "no threshold set for this metric" — that metric is then never hidden.
        self.support_hide_below_enabled = False
        self.support_hide_thresholds = {}

        # support-value colouring (0.18): paint branches / node markers by the
        # numeric value of one of the tree's support metrics (EQP-IC, LQ-IC,
        # ...).  None for the metric / range bounds means "use the first metric
        # found / auto-range from the data".
        self.support_color_enabled = False
        self.support_color_metric = None          # key into node.support_metrics
        self.support_color_target = "branch"      # "branch" | "node" | "both"
        self.support_color_map = "heat"            # colormap name (colormap.py)
        self.support_color_min = None             # None = auto (data minimum)
        self.support_color_max = None             # None = auto (data maximum)
        self.support_legend_enabled = True        # show the draggable colorbar
        # 0.50: independent zoom of the colorbar legend.  Scaling the legend
        # item (not the tree) helps on high-DPI screens / when the legend text
        # is too small.  1.0 = original size; clamped to [0.3, 4.0].
        self.support_legend_scale = 1.0
        # Offset of the colorbar from its automatic top-left position, scene px.
        self.support_legend_offset_x = 0.0
        self.support_legend_offset_y = 0.0
        # 0.48: user-defined gradient ("custom") scheme.  The domain reuses
        # support_color_min / support_color_max; it is cut into
        # ``support_color_custom_segments`` equal bins, i.e. N+1 boundary
        # nodes at t = 0, 1/N, ..., 1.  ``support_color_custom_colors[i]`` is
        # the colour of boundary i (None = not set), and the colour INSIDE a
        # bin ramps linearly between its two boundaries.  Unset middle nodes
        # are skipped, so with only the outer two set the whole range is one
        # smooth ramp.  0.47 stored one colour per bin; those projects still
        # load (the panel pads/truncates the list to N+1).
        self.support_color_custom_segments = 3
        self.support_color_custom_colors = ["#FFDD57", None, None, "#C80000"]
        # 0.47: colour for branches with NO value for the chosen metric.
        # This is the same thing the legend calls "No data"; the panel labels
        # the control "Branch color".  None keeps the scheme's legacy default
        # (theta grey, EQP-IC black, other schemes the normal branch colour).
        self.support_color_no_data = None

        # nodes / markers (no node circles by default)
        self.show_node_markers = False
        self.node_shape = "circle"  # circle | square | triangle
        self.node_size = 5.0
        self.node_color = "#000000"
        self.node_outline = "#111111"

        # leaf labels (small black sans-serif, like FigTree; 0.60 restores
        # pure black after the 0.49-0.59 grey-blue A theme)
        self.show_leaf_labels = True
        self.label_font_family = "Sans Serif"
        self.label_font_size = 9.0
        self.label_color = "#000000"
        self.label_italic = False
        self.label_bold = False
        # 0.11: extra space between characters of tip labels, in scene pixels
        # (0 = normal). Applies to plain labels and to table-synced rich text;
        # exported images / PDF render the very same scene, so it is included
        # there automatically. Branch-length numbers keep their own typography.
        self.label_letter_spacing = 0.0

        # 0.52: BioGeoBEARS ancestral-area pie charts.
        # ``biogeo_data`` holds the JSON-safe BiogeoResult.to_dict() payload
        # (models, per-node per-area probabilities, area names/colours).  None
        # = feature off.  The data is serialised with the project file.
        self.biogeo_data = None
        self.biogeo_enabled = False
        self.biogeo_active_model = ""      # key into biogeo_data["models"]
        self.biogeo_area_names = []        # list[str], one per area
        self.biogeo_area_colors = []       # list[str] hex, one per area
        self.biogeo_pie_size = 16.0        # pie diameter in scene px
        self.biogeo_show_percent = True    # draw max-area % label beside pies
        self.biogeo_show_time_axis = True  # draw the Ma time scale at bottom
        self.biogeo_time_ticks = 5         # number of time-axis tick labels
        self.biogeo_legend_scale = 1.0     # scale of the area legend
        self.biogeo_legend_enabled = True  # show the area-colour legend
        # Drop the root-side pie of each branch (the branch_bottom position),
        # keeping only the tip-side pie at the node -- matches the user's
        # green-box rule from the reference figure.
        self.biogeo_drop_root_pie = True

        # canvas
        self.background_color = "#ffffff"

    def branch_color_for(self, node):
        """Resolve branch color with per-node override."""
        return node.style.get("color", self.branch_color)

    def branch_width_for(self, node):
        return node.style.get("width", self.branch_width)

    def label_color_for(self, node):
        return node.style.get("label_color", self.label_color)

    def to_dict(self):
        return {k: v for k, v in self.__dict__.items()}

    def update(self, **kwargs):
        self.__dict__.update(kwargs)
