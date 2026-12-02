"""Colormaps for support-value colouring (pure-Python, no numpy/matplotlib).

Each colormap is a list of ``(position, (r, g, b))`` control stops with
``position`` in ``[0, 1]``.  Colours are interpolated linearly in RGB so the
code runs identically in the frozen Windows binary and in tests (where Qt's
font / gradient machinery may be unavailable).
"""

import math  # 0.37: round the theta auto-range upper bound to one decimal

# Control stops. Low value -> first stop, high value -> last stop.
_COLORMAPS = {
    # 0.46: the low end is NO LONGER pure white -- on the program's white
    # canvas a white branch/legend swatch is invisible.  Keep the classic
    # "heat" feel with a warm ramp (golden yellow -> orange -> red), but start
    # at a clearly visible colour.  Other schemes are unchanged.
    "heat": [
        (0.0, (255, 221, 87)),      # #FFDD57 golden yellow (visible on white)
        (0.5, (245, 124, 40)),      # #F57C28 orange
        (1.0, (200, 0, 0)),         # #C80000 red (unchanged high end)
    ],
    # blue -> white -> red diverging
    "coolwarm": [
        (0.0, (59, 76, 192)),
        (0.5, (221, 221, 221)),
        (1.0, (180, 4, 38)),
    ],
    # light grey (low) -> near black (high): neutral publication look
    "gray": [
        (0.0, (240, 240, 240)),
        (1.0, (25, 25, 25)),
    ],
    # perceptually-uniform (colour-blind safe); blue (low) -> yellow (high)
    "cividis": [
        (0.0, (0, 32, 76)),
        (0.25, (0, 67, 118)),
        (0.5, (39, 108, 129)),
        (0.75, (160, 166, 121)),
        (1.0, (254, 233, 178)),
    ],
    # scientific default: dark purple (low) -> yellow (high)
    "viridis": [
        (0.0, (68, 1, 84)),
        (0.25, (59, 82, 139)),
        (0.5, (33, 145, 140)),
        (0.75, (94, 201, 98)),
        (1.0, (253, 231, 37)),
    ],
    # purple -> orange (good for 0..1 IC scores)
    "plasma": [
        (0.0, (13, 8, 135)),
        (0.33, (126, 3, 168)),
        (0.66, (204, 71, 120)),
        (1.0, (240, 249, 33)),
    ],
    # blue (low) -> pale -> red (high): intuitive "low / high" reading
    "spectral": [
        (0.0, (94, 79, 162)),
        (0.5, (254, 224, 144)),
        (1.0, (213, 62, 79)),
    ],
    # 0.31: dedicated theta scheme.  Each half is a WIDE ramp so values inside
    # a segment are easy to tell apart; the warm half runs YELLOW -> RED so the
    # higher the theta the redder the colour (0.30 had it backwards):
    #   low ILS  (<0.1): near-black indigo -> bright blue-violet (luminance ramp)
    #   high ILS (>=0.1): bright yellow -> orange -> red (redder as theta rises)
    # There is still a deliberate HARD JUMP at t=0.5.  With the fixed domain
    # [0, 0.2] (see THETA_DOMAIN below) t=0.5 is exactly theta=0.1, the
    # incomplete-lineage-sorting threshold.  The near-adjacent stops at
    # 0.499 / 0.500 confine the break to 0.0002 in theta (a hard edge).
    # Values above 0.2 clamp to red, below 0 to the near-black indigo.
    "theta": [
        (0.000, (15, 16, 48)),      # theta 0.00  near-black indigo
        (0.250, (38, 52, 130)),     # theta 0.05  deep blue
        (0.499, (110, 120, 220)),   # theta < 0.1 bright blue-violet (below cut)
        (0.500, (252, 230, 85)),    # theta >= 0.1 bright yellow -- HARD JUMP here
        (0.650, (250, 165, 45)),    # theta 0.13  orange
        (0.820, (238, 92, 42)),     # theta 0.164 orange-red
        (1.000, (205, 32, 42)),     # theta 0.20  red (reddest = highest ILS)
    ],
    # 0.45: "scheme 3" colours with the white-background visibility fix
    # (the user switched from 0.44's warm-sand variant to candidate A).  Same
    # [-1, 1] domain, t=0.5 at v=0 and t=0.55 at v=0.1.  THREE sharply
    # contrasted ramps so each of -1/0, 0/0.1 and 0.1/1 is unmistakable:
    #   conflict (v<0):  #023858 near-black blue -> #5CA2D1 light blue ->
    #                    #BDBDBD mid grey at 0 (COLD ramp, grey at the tip)
    #   weak (0..0.1):   #BDBDBD -> #F0B429 saturated gold -> #FB8C00 orange
    #   strong (>=0.1):  #D50000 red -> #8E0050 crimson -> #28002B deep plum
    # v=0 is CONTINUOUS (both sides are mid grey -- NO pure white, so near-zero
    # branches stay visible on a white canvas); ONLY v=0.1 is a HARD JUMP
    # (orange -> red).  No-data is now BLACK (#000000) since 0.45, distinct
    # from the mid grey #BDBDBD at v=0.  0.43 had used #FFFFFF/#FEDD8A here
    # (vanished on white); 0.44 used warm sand #C4A77D/#EDB037.  Do not revert.
    "eqp-ic": [
        (0.000, (2, 56, 88)),       # -1.0   #023858 near-black blue (cold)
        (0.250, (92, 162, 209)),    # -0.5   #5CA2D1 light blue
        (0.500, (189, 189, 189)),   #  0.0   #BDBDBD mid grey -- CONTINUOUS at 0
        (0.525, (240, 180, 41)),    #  0.05  #F0B429 saturated gold (white-bg visible)
        (0.549, (251, 140, 0)),     #  0.1-  #FB8C00 orange
        (0.550, (213, 0, 0)),       #  0.1+  #D50000 red -- HARD JUMP at 0.1
        (0.750, (142, 0, 80)),      #  0.5   #8E0050 crimson
        (1.000, (40, 0, 43)),       #  1.0   #28002B deep plum
    ],
    # 0.48: placeholder used only when the user picks "custom" but has not
    # configured the boundary colours yet.  The renderer always passes the
    # real, style-derived stops explicitly (see custom_gradient_stops).
    "custom": [
        (0.0, (255, 221, 87)),
        (1.0, (200, 0, 0)),
    ],
}


def custom_gradient_stops(segments, colors):
    """Build gradient stops from *boundary-node* colours (0.48).

    ``segments`` is the number of equal-width bins spanning the colour
    domain, e.g. ``4`` for 0-1, 1-2, 2-3, 3-4 over the range 0-4.  There is
    therefore one more colour node than bins: ``segments + 1`` boundaries at
    t = 0, 1/N, ..., 1.  ``colors[i]`` is the colour of boundary ``i`` as a
    ``"#rrggbb"`` string, or ``None`` when that boundary has not been set.

    Unset boundaries produce **no stop**: the gradient interpolates directly
    between the nearest coloured boundaries on either side.  So with only
    boundary 0 and boundary N set, the whole range is one smooth 0 -> N
    gradient, exactly as requested.  A coloured boundary in the middle splits
    the gradient into two ramps that meet at that exact node.

    The two outer boundaries always get safe defaults if unset, so the result
    always has at least two stops.
    """
    try:
        n = max(1, int(segments))
    except (TypeError, ValueError):
        n = 1
    palette = list(colors or [])

    def _rgb(value):
        if value is None:
            return None
        if isinstance(value, (tuple, list)) and len(value) >= 3:
            return tuple(int(v) for v in value[:3])
        text = str(value).lstrip("#")
        if len(text) == 6:
            try:
                return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))
            except ValueError:
                return None
        return None

    first = _rgb(palette[0]) if palette else None
    if first is None:
        first = (255, 221, 87)          # #FFDD57 warm yellow default
    last = _rgb(palette[n]) if len(palette) > n else None
    if last is None:
        last = (200, 0, 0)              # #C80000 red default

    stops = [(0.0, first)]
    for i in range(1, n):
        rgb = _rgb(palette[i]) if len(palette) > i else None
        if rgb is not None:
            stops.append((i / float(n), rgb))
    stops.append((1.0, last))
    return stops


# 0.47 used one solid colour per bin with hard jumps; 0.48 replaces it with
# boundary-node colours inside a smooth gradient.  Kept as an alias so older
# external scripts that imported the name keep working.
custom_discrete_stops = custom_gradient_stops

# Stable display order for the panel combo box (0.20): heat first, then the
# diverging / neutral maps, then the perceptual scientific maps; the last four
# keep their English names in every locale.  "theta" (0.29) / "eqp-ic" (0.35)
# are the dedicated schemes.  0.39: the user asked to place them directly
# below "gray" in the combo box (instead of at the very end).
COLORBAR_COLORMAPS = ["heat", "coolwarm", "gray", "theta", "eqp-ic",
                      "cividis", "viridis", "plasma", "spectral", "custom"]

_DEFAULT = "heat"

# 0.29: theta's incomplete-lineage-sorting threshold and its fixed colour
# domain.  Anchoring the domain makes t=0.5 land exactly on theta=0.1, so the
# hard jump in the "theta" colormap always marks the threshold regardless of
# the data's min/max or the auto-range setting.
THETA_THRESHOLD = 0.1
THETA_DOMAIN = (0.0, THETA_THRESHOLD * 2.0)   # (0.0, 0.2)
# Normalised position of the threshold inside THETA_DOMAIN (0.1 -> 0.5).
THETA_THRESHOLD_T = 0.5

# 0.35: EQP-IC's fixed colour domain and its two thresholds.  EQP-IC is a
# signed score in [-1, 1]: negative = quartet conflict, positive = support,
# 0 = the neutral conflict/support boundary, 0.1 = "strong support" cut.
# With the fixed domain [-1, 1], t=(v+1)/2, so v=0 -> t=0.5 and v=0.1 -> t=0.55.
EQPIC_DOMAIN = (-1.0, 1.0)
EQPIC_ZERO_T = 0.5          # normalised position of EQP-IC = 0
EQPIC_THRESHOLD = 0.1       # "strong support" cut
EQPIC_THRESHOLD_T = 0.55    # normalised position of EQP-IC = 0.1


def fixed_domain_for(name=None):
    """Fixed ``(min, max)`` a colormap mandates, or ``None`` for auto range.

    EQP-IC's legacy fixed domain [-1, 1] is still returned for backward
    compatibility with callers that only need a *default* domain (the old
    (0.35) behaviour); as of 0.38 the renderer uses :func:`eqpic_domain`
    instead, so the scale follows the data / user.  Theta (0.29) similarly
    returns its old [0, 0.2] pair here while the renderer uses
    :func:`theta_domain`.  All other colormaps follow the data/user range.
    """
    if name == "theta":
        return THETA_DOMAIN
    if name == "eqp-ic":
        return EQPIC_DOMAIN
    return None


# 0.36: theta's adjustable domain.  Theta values can reach 1 (or more), so the
# colour scale's upper bound is no longer hard-locked to 0.2.  It is taken from
# the data (auto range) or the user's "Range max"; the lower bound is fixed at
# 0 (theta is a non-negative ratio).  A floor of THETA_DOMAIN[1]=0.2 keeps the
# 0.1 ILS threshold strictly inside the scale on low-valued datasets.
def theta_domain(data_max, manual_max=None):
    """Return ``(0.0, upper)`` for the theta scheme (0.36/0.37).

    ``upper`` is ``manual_max`` when the user set one (auto-range unchecked),
    otherwise ``data_max``; it is floored at 0.2 so the 0.1 break has room
    above it.  The returned pair is always ``(0, upper)`` with ``upper > 0.1``.

    0.37: when the bound comes from the DATA (auto range), round it UP to one
    decimal place so the legend max shows a clean value (e.g. 0.2987 -> 0.3)
    and the colour-bar segment lengths form an exact ratio.  A manual max set
    by the user is left exactly as entered (no rounding).
    """
    if manual_max is not None:
        upper = float(manual_max)
    else:
        raw = float(data_max if data_max is not None else 0.0)
        # ceil to 0.1, with a tiny epsilon so an exact multiple stays put.
        upper = math.ceil(raw * 10.0 - 1e-9) / 10.0
    if upper < THETA_DOMAIN[1]:
        upper = THETA_DOMAIN[1]
    return (0.0, upper)


def theta_normalize(value, upper):
    """Map a theta value to normalised ``t`` in [0, 1] with 0.1 PINNED at t=0.5.

    Piecewise-linear ("segmented") mapping so the dedicated colormap's hard
    jump at t=0.5 always lands on the ILS threshold theta=0.1, whatever the
    scale's upper bound:

    * ``0 <= v <= 0.1``  ->  ``t = 0.5 * v / 0.1``   (low-ILS half of the bar)
    * ``0.1 <= v <= upper`` -> ``t = 0.5 + 0.5 * (v - 0.1) / (upper - 0.1)``

    When ``upper == 0.2`` this reduces exactly to the old linear ``t=v/0.2``
    mapping (0.36 is backward-compatible with 0.35 for small theta values).
    Values outside [0, upper] clamp to [0, 1].
    """
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = 0.0
    hi = float(upper) if upper is not None else THETA_DOMAIN[1]
    if hi <= THETA_THRESHOLD:
        hi = THETA_DOMAIN[1]
    if v <= THETA_THRESHOLD:
        t = THETA_THRESHOLD_T * (v / THETA_THRESHOLD)
    else:
        t = THETA_THRESHOLD_T + (1.0 - THETA_THRESHOLD_T) * (
            (v - THETA_THRESHOLD) / (hi - THETA_THRESHOLD))
    return max(0.0, min(1.0, t))


def theta_bar_stops(upper):
    """Legend gradient stops for theta, positioned LINEARLY in value (0.37).

    The colormap's hard jump lives at parameter t=0.5, which
    :func:`theta_normalize` pins to the ILS threshold value 0.1.  Drawing the
    bar straight from those stops makes 0-0.1 and 0.1-upper look like two equal
    halves even though the value spans differ.  Here each stop's parameter t
    is converted to the x position whose colour equals ``color_for(t)`` when
    x is linear in value (x = v / upper).  The resulting bar therefore shows
    the 0.1 jump at x = 0.1/upper and segment lengths in the true ratio
    0.1 : (upper - 0.1) -- e.g. 1:2 when upper = 0.3.

    Branch colours keep using :func:`theta_normalize` unchanged; this remap is
    legend-only and keeps the swatch at any x consistent with a branch whose
    value is v = x * upper.
    """
    hi = float(upper) if upper is not None else THETA_DOMAIN[1]
    if hi <= THETA_THRESHOLD:
        hi = THETA_DOMAIN[1]
    out = []
    for t, rgb in color_stops("theta"):
        if t <= THETA_THRESHOLD_T:
            v = THETA_THRESHOLD * (t / THETA_THRESHOLD_T)
        else:
            v = THETA_THRESHOLD + (hi - THETA_THRESHOLD) * (
                (t - THETA_THRESHOLD_T) / (1.0 - THETA_THRESHOLD_T))
        x = max(0.0, min(1.0, v / hi))
        out.append((x, rgb))
    return out


def eqpic_domain(data_min, data_max, manual_min=None, manual_max=None):
    """Return ``(lo, hi)`` for the EQP-IC scheme (0.38).

    EQP-IC is signed: negative = conflict, 0 = neutral, 0.1 = strong support.
    The domain follows the DATA (auto range) or the user's Range min/max, so
    all three segments stay visible.  0.38 auto bounds are rounded outward to
    one decimal (min floored, max ceiled) for clean legend ticks; manual bounds
    are kept exactly as entered.  Clamps guarantee ``lo < 0 < 0.1 < hi`` so
    the two hard jumps and all three colour segments always exist.
    """
    if manual_min is not None:
        lo = float(manual_min)
    else:
        raw = float(data_min if data_min is not None else EQPIC_DOMAIN[0])
        lo = math.floor(raw * 10.0 + 1e-9) / 10.0
    if manual_max is not None:
        hi = float(manual_max)
    else:
        raw = float(data_max if data_max is not None else EQPIC_DOMAIN[1])
        hi = math.ceil(raw * 10.0 - 1e-9) / 10.0
    # Guarantee room for the negative segment and the strong-support segment.
    lo = min(lo, -0.1)
    hi = max(hi, EQPIC_THRESHOLD * 2.0)   # 0.2
    if hi <= lo:
        hi = lo + EQPIC_THRESHOLD * 2.0
    return (lo, hi)


def eqpic_normalize(value, lo, hi):
    """Map an EQP-IC value to ``t`` with 0 PINNED at 0.5 and 0.1 at 0.55.

    Piecewise-linear over the three biological segments (0.38), so the
    colormap's two hard jumps always land on the true thresholds for ANY
    domain:

    * ``lo <= v <= 0``    -> ``t = 0.5 * (v - lo) / (0 - lo)``
    * ``0 <= v <= 0.1``   -> ``t = 0.5 + 0.05 * (v / 0.1)``
    * ``0.1 <= v <= hi``  -> ``t = 0.55 + 0.45 * (v - 0.1) / (hi - 0.1)``

    Values outside [lo, hi] clamp to [0, 1].  With the legacy fixed domain
    [-1, 1] this reduces exactly to the old ``t = (v + 1) / 2``.
    """
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = 0.0
    low = float(lo)
    high = float(hi)
    if low >= 0.0:
        low = -0.1
    if high <= EQPIC_THRESHOLD:
        high = EQPIC_THRESHOLD * 2.0
    if v <= 0.0:
        t = EQPIC_ZERO_T * (v - low) / (0.0 - low)
    elif v <= EQPIC_THRESHOLD:
        t = EQPIC_ZERO_T + (EQPIC_THRESHOLD_T - EQPIC_ZERO_T) * (
            v / EQPIC_THRESHOLD)
    else:
        t = EQPIC_THRESHOLD_T + (1.0 - EQPIC_THRESHOLD_T) * (
            (v - EQPIC_THRESHOLD) / (high - EQPIC_THRESHOLD))
    return max(0.0, min(1.0, t))


def eqpic_bar_stops(lo, hi):
    """Legend gradient stops for EQP-IC, positioned LINEARLY in value (0.38).

    Each colormap stop parameter ``t`` is converted back to its value via the
    inverse of :func:`eqpic_normalize`, then to an x position linear in value
    (``x = (v - lo) / (hi - lo)``).  The drawn bar therefore gives each segment
    a length proportional to its value span (negative / 0..0.1 / 0.1..hi),
    while the two hard jumps stay at the true 0 and 0.1 positions.

    Branch colours keep using :func:`eqpic_normalize`; this remap is
    legend-only and keeps the swatch at any x consistent with a branch whose
    value is ``v = lo + x * (hi - lo)``.
    """
    low = float(lo)
    high = float(hi)
    if low >= 0.0:
        low = -0.1
    if high <= EQPIC_THRESHOLD:
        high = EQPIC_THRESHOLD * 2.0
    span = high - low
    out = []
    for t, rgb in color_stops("eqp-ic"):
        if t <= EQPIC_ZERO_T:
            v = low + (0.0 - low) * (t / EQPIC_ZERO_T)
        elif t <= EQPIC_THRESHOLD_T:
            v = EQPIC_THRESHOLD * ((t - EQPIC_ZERO_T) /
                                   (EQPIC_THRESHOLD_T - EQPIC_ZERO_T))
        else:
            v = EQPIC_THRESHOLD + (high - EQPIC_THRESHOLD) * (
                (t - EQPIC_THRESHOLD_T) / (1.0 - EQPIC_THRESHOLD_T))
        x = max(0.0, min(1.0, (v - low) / span))
        out.append((x, rgb))
    return out


def threshold_t_for(name=None):
    """Normalised threshold marker position(s), or ``None`` for no marker.

    ``0.5`` for theta (one break at 0.1).  For EQP-IC returns ``(0.5, 0.55)``
    marking v=0 and v=0.1.  v=0 is a CONTINUOUS colour transition (mid grey
    #BDBDBD since 0.45; warm sand in 0.44; pure white in 0.43), so its marker
    is drawn dashed grey (boundary only); only v=0.1 remains a colour hard
    jump (solid black marker).  ``None`` for the ordinary continuous maps.
    """
    if name == "theta":
        return THETA_THRESHOLD_T
    if name == "eqp-ic":
        return (EQPIC_ZERO_T, EQPIC_THRESHOLD_T)
    return None


# 0.32: colour used to mark branches/nodes that have NO value for the chosen
# metric.  The dedicated theta (0.32) and EQP-IC (0.35) schemes define one:
# missing values are shown in grey instead of the default branch colour.
# 0.41: EQP-IC's no-data grey was DARKENED (#666666) to stay distinct from the
# then-light v=0 colour.  0.45: per user request EQP-IC no-data is now BLACK
# (#000000); theta keeps its original #9B9B9B.  Other schemes keep the fallback.
MISSING_COLOR = (155, 155, 155)          # #9B9B9B (theta)
THETA_MISSING_COLOR = MISSING_COLOR      # 0.32 alias kept for backward compat
EQPIC_MISSING_COLOR = (0, 0, 0)          # 0.45 #000000 black (EQP-IC only)


def missing_color_for(name=None):
    """RGB tuple to paint nodes with NO metric value, or ``None`` to fall back
    to the default branch/node colour.  theta uses #9B9B9B; EQP-IC uses BLACK
    #000000 (0.45) so it cannot be confused with the mid grey #BDBDBD at v=0."""
    if name == "theta":
        return THETA_MISSING_COLOR
    if name == "eqp-ic":
        return EQPIC_MISSING_COLOR
    return None


def color_stops(name=None, stops=None):
    """Return the ``(pos, (r, g, b))`` stops for a colormap name.

    ``stops`` lets the renderer pass style-derived stops (0.47 custom
    scheme) without mutating the module-level palette table.
    """
    if stops:
        return list(stops)
    stops = _COLORMAPS.get(name or _DEFAULT)
    if stops is None:
        stops = _COLORMAPS[_DEFAULT]
    return stops


def color_for(t, name=None, stops=None):
    """Map a normalised value ``t`` (clamped to [0, 1]) to an ``(r, g, b)`` tuple.

    ``t`` is typically ``(value - min) / (max - min)`` for the chosen metric.
    ``stops`` overrides the named palette (0.47 custom scheme).
    """
    if t is None:
        t = 0.0
    try:
        t = float(t)
    except (TypeError, ValueError):
        t = 0.0
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    stops = color_stops(name, stops)
    # Walk the stops to find the segment containing t.
    if t <= stops[0][0]:
        return tuple(int(c) for c in stops[0][1])
    if t >= stops[-1][0]:
        return tuple(int(c) for c in stops[-1][1])
    for i in range(len(stops) - 1):
        p0, c0 = stops[i]
        p1, c1 = stops[i + 1]
        if p0 <= t <= p1:
            span = (p1 - p0) or 1.0
            f = (t - p0) / span
            return tuple(int(round(c0[j] + (c1[j] - c0[j]) * f)) for j in range(3))
    return tuple(int(c) for c in stops[-1][1])
