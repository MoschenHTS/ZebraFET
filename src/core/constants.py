"""
constants.py — Single source of truth for all ZebraFET domain vocabulary.

All modules should import from here. No project-level imports are made from
this file so it can be safely imported anywhere without circular-import risk.
"""

APP_VERSION = "2.4.0"

#: The species OECD TG 236 is written for, and the default for a new project.
#: The schema carries the same default; keep the two in step.
DEFAULT_SPECIES = "Danio rerio"

# ---------------------------------------------------------------------------
# Well observation statuses (OECD TG 236)
# Must match exactly what is stored in well_observations.status
# ---------------------------------------------------------------------------
STATUS_LIVE_EMBRYO  = "Live Embryo"
STATUS_DEAD_EMBRYO  = "Dead Embryo"
STATUS_LIVE_HATCHED = "Live Hatched"
STATUS_DEAD_HATCHED = "Dead Hatched"
STATUS_ABSENT       = "Absent (use majority)"

# Frozensets for O(1) membership tests
LIVE_STATUSES         = frozenset({STATUS_LIVE_EMBRYO, STATUS_LIVE_HATCHED})
DEAD_STATUSES         = frozenset({STATUS_DEAD_EMBRYO, STATUS_DEAD_HATCHED})
HATCHED_STATUSES      = frozenset({STATUS_LIVE_HATCHED, STATUS_DEAD_HATCHED})
IRREVERSIBLE_STATUSES = frozenset({STATUS_DEAD_EMBRYO, STATUS_DEAD_HATCHED, STATUS_ABSENT})

#: What the interface and the report call a status. The stored value above is kept
#: as it is, but the analysis can treat an absent well in four ways, so the label
#: must not name one of them.
STATUS_DISPLAY_LABELS = {STATUS_ABSENT: "Absent"}


def status_label(status: str) -> str:
    """The display name of a stored well status."""
    return STATUS_DISPLAY_LABELS.get(status, status)

# ---------------------------------------------------------------------------
# OECD TG 236 §19 — 4 lethal endpoints
# Stored as individual rows in well_lethal_conditions
# ---------------------------------------------------------------------------
LETHAL_ENDPOINTS = [
    "Coagulation of embryo",
    "Lack of somite formation",
    "Non-detachment of the tail",
    "Lack of heartbeat",
]

#: Joins the conditions of one well in the analysis query. A condition name may
#: contain a comma (older versions allowed it), so a comma cannot be the joiner.
CONDITION_SEPARATOR = "\x1f"

# ---------------------------------------------------------------------------
# 9 sublethal morphological endpoints.
#
# TG 236 defines four apical observations (see LETHAL_ENDPOINTS above) and does
# not enumerate a sublethal vocabulary; these nine are drawn from the FET
# literature, principally von Hellfeld et al. 2020,
# doi:10.1186/s12302-020-00398-3, which catalogues the morphological changes
# scored in this assay.
#
# Stored as individual rows in well_sublethal_conditions. Because the stored
# value is the literal string, renaming an entry needs a migration — see
# _migrate_v12_to_v13.
# ---------------------------------------------------------------------------
NON_LETHAL_ENDPOINTS = [
    "Yolk sac oedema",
    "Pericardial oedema",
    "Spinal curvature (scoliosis)",
    "Tail malformation",
    "Head / jaw malformation",
    "Fin malformation or absence",
    "Pigmentation abnormalities",
    "Uninflated swim bladder",
    "Developmental delay",
]

# ---------------------------------------------------------------------------
# Concentration group type mapping
# Internal key → display label
# ---------------------------------------------------------------------------
CONCENTRATION_TYPE_MAP = {
    "Control":          "Negative Control",
    "Substrate":        "Concentration",
    "Solvent Control":  "Solvent Control",
    "Positive Control": "Positive Control",
}
CONCENTRATION_TYPE_REVERSE = {v: k for k, v in CONCENTRATION_TYPE_MAP.items()}

# ---------------------------------------------------------------------------
# Plate and day indexing
#
# Plate indices are 1-based in the database, the UI and every display: the first
# plate is 1, not 0, and plate_layout.plate_index / well_observations.plate_index
# hold that value directly. Day indices follow the same convention. Display code
# must therefore render the stored value as-is; adding 1 to reach a human-readable
# plate number reports every plate as its successor.
# ---------------------------------------------------------------------------
FIRST_PLATE_INDEX = 1
FIRST_DAY_INDEX = 1

# ---------------------------------------------------------------------------
# Supported plate formats: name → (rows, cols)
# ---------------------------------------------------------------------------
PLATE_FORMATS: dict[str, tuple[int, int]] = {
    "96-well": (8, 12),
    "48-well": (6, 8),
    "24-well": (4, 6),
    "12-well": (3, 4),
    "6-well":  (2, 3),
}
DEFAULT_PLATE_FORMAT = "96-well"


# ---------------------------------------------------------------------------
# Analysis options, kept here so the interface can name them without importing SciPy.
# ---------------------------------------------------------------------------
#: Reference-control selections offered to the user. The negative (dilution
#: water) control and the solvent control are separate groups whose mortality
#: may differ, so which of them dose groups are compared against is a scientific
#: choice rather than an implementation detail. ZebraFET never makes that choice
#: automatically: it reports the Control-vs-Solvent-Control comparison and lets
#: the operator select, so the decision is explicit and recorded.
CONTROL_MODE_POOLED = "pooled"
CONTROL_MODE_NEGATIVE = "control"
CONTROL_MODE_SOLVENT = "solvent"
CONTROL_MODES = (CONTROL_MODE_POOLED, CONTROL_MODE_NEGATIVE, CONTROL_MODE_SOLVENT)

NOEC_CORRECTION_HOLM = "holm"
NOEC_CORRECTION_BONFERRONI = "bonferroni"
NOEC_CORRECTIONS = (NOEC_CORRECTION_HOLM, NOEC_CORRECTION_BONFERRONI)

#: Human-readable names, used wherever the record has to stand on its own —
#: the Word report and the exported CSV tables.
NOEC_CORRECTION_LABELS = {
    NOEC_CORRECTION_HOLM: "Holm-Bonferroni",
    NOEC_CORRECTION_BONFERRONI: "Bonferroni",
}

#: Names for the interface, where the surrounding controls supply the context
#: and the full name is too wide for the dropdown. Both name the same methods.
NOEC_CORRECTION_SHORT_LABELS = {
    NOEC_CORRECTION_HOLM: "Holm",
    NOEC_CORRECTION_BONFERRONI: "Bonferroni",
}

CONCENTRATION_BASIS_NOMINAL = "nominal"
CONCENTRATION_BASIS_MEASURED = "measured"
CONCENTRATION_BASES = (CONCENTRATION_BASIS_NOMINAL, CONCENTRATION_BASIS_MEASURED)
CONCENTRATION_BASIS_LABELS = {
    CONCENTRATION_BASIS_NOMINAL: "Nominal",
    CONCENTRATION_BASIS_MEASURED: "Measured (nominal where not measured)",
}

ABSENT_POLICY_MAJORITY = "majority"
ABSENT_POLICY_EXCLUDE = "exclude"
ABSENT_POLICY_ALIVE = "alive"
ABSENT_POLICY_DEAD = "dead"
ABSENT_POLICIES = (
    ABSENT_POLICY_MAJORITY, ABSENT_POLICY_EXCLUDE,
    ABSENT_POLICY_ALIVE, ABSENT_POLICY_DEAD,
)

ABSENT_POLICY_LABELS = {
    ABSENT_POLICY_MAJORITY: "Impute the group's majority state",
    ABSENT_POLICY_EXCLUDE: "Exclude from the analysis",
    ABSENT_POLICY_ALIVE: "Count as alive",
    ABSENT_POLICY_DEAD: "Count as dead",
}

ABSENT_POLICY_SHORT_LABELS = {
    ABSENT_POLICY_MAJORITY: "Majority",
    ABSENT_POLICY_EXCLUDE: "Exclude",
    ABSENT_POLICY_ALIVE: "Alive",
    ABSENT_POLICY_DEAD: "Dead",
}
