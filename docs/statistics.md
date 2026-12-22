# Using the statistics from Python

All of ZebraFET's statistics live in [`src/core/biostatistics.py`](../src/core/biostatistics.py).
The module does not depend on the interface, so you can run it on your own counts
from a script or a notebook.

## Setup

```bash
git clone https://github.com/MoschenHTS/ZebraFET.git
cd ZebraFET
pip install -r requirements.txt
```

Save your script in the repository folder, or start Jupyter there, so that `src`
can be imported. A script saved elsewhere fails with `No module named 'src'`.

---

## Example

The data are the 96 h mortality counts of the [example project](../examples/README.md).

```python
import pandas as pd
from src.core.biostatistics import (
    select_best_model_lc50,
    calculate_noec_loec_with_correction,
    cochran_armitage_trend_test,
    trimmed_spearman_karber,
)

concentrations = [1.0, 2.5, 6.3, 15.8, 39.8, 100.0]   # mg/L
dead = [0, 0, 0, 1, 5, 53]                            # at 96 h
scored = [60] * 6
control_dead, control_scored = 0, 60

# LC50: all four logistic models are fitted and the lowest AICc wins
points = [
    {"type": "Substrate", "x": c, "y": 100 * k / n, "k": k, "n": n}
    for c, k, n in zip(concentrations, dead, scored)
]
fit = select_best_model_lc50(
    points,
    count_data=[{"x": c, "k": k, "n": n} for c, k, n in zip(concentrations, dead, scored)],
    control_counts=(control_dead, control_scored),
)
print(fit["lc50"])
print(fit["model_info"]["display_name"], "| slope", fit["slope"])

# NOEC/LOEC and trend use one table with a row per group
groups = pd.DataFrame(
    [{"conc_type": "Control", "conc_value": 0.0, "total": control_scored, "dead": control_dead}]
    + [
        {"conc_type": "Substrate", "conc_value": c, "total": n, "dead": k}
        for c, k, n in zip(concentrations, dead, scored)
    ]
)
nl = calculate_noec_loec_with_correction(groups)
print("NOEC", nl["noec"], "| LOEC", nl["loec"])
trend = cochran_armitage_trend_test(groups)
print("Z", trend["statistic"], "| p", trend["p_value"])

tsk = trimmed_spearman_karber(concentrations, dead, scored)
print("Spearman-Karber", tsk["lc50"], "| trim", tsk["trim"])
```

Output:

```text
65.5189 (Bootstrap 95% CI: 56.9176 – 74.9826)
2PL (bottom=0.0%, top=100.0%) | slope -4.7702
NOEC 39.8000 | LOEC 100.0000
Z 11.9361 | p 3.835e-33
Spearman-Karber 64.3098 (CI not estimable) | trim 0.1166666666666667
```

---

## Input

**Points** for curve fitting are a list of dictionaries:

| Key | Meaning |
|---|---|
| `type` | `"Substrate"` for test concentrations; other rows are ignored |
| `x` | concentration, greater than 0 |
| `y` | mortality, 0–100 |
| `k`, `n` | dead and scored embryos (optional) |

With `k` and `n` on every point, each group is weighted by its binomial variance.
Without them the fit is unweighted, and the two give slightly different values.

**Group tables** are pandas DataFrames with one row per group:

| Column | Meaning |
|---|---|
| `conc_type` | `"Control"`, `"Solvent Control"`, `"Substrate"` or `"Positive Control"` |
| `conc_value` | concentration |
| `total` | embryos in the group |
| `n_scored` | embryos actually scored (optional; used instead of `total`) |
| `dead` | dead embryos |

---

## Functions

| Function | Result |
|---|---|
| `select_best_model_lc50(points, count_data, control_counts)` | Fits 2PL, both 3PL and 4PL models and keeps the lowest AICc |
| `calculate_lc50_robust(points, bottom, top, count_data, control_counts)` | One model, with the asymptotes you fix |
| `trimmed_spearman_karber(concentrations, dead, scored, trim="auto")` | LC50 without a fitted curve |
| `calculate_noec_loec_with_correction(groups, control_mode, correction)` | One-sided Fisher's exact tests, Holm (default) or Bonferroni |
| `cochran_armitage_trend_test(groups, control_mode)` | One-sided test for an increasing trend |
| `compare_control_groups(groups)` | Negative control against solvent control |
| `abbott_correct(observed_pct, control_pct)` | Mortality corrected for control deaths |
| `sublethal_endpoint_stats(groups, alpha, control_mode)` | Tests per malformation, Benjamini–Hochberg corrected |
| `calculate_teratogenic_index(groups, lc50)` | Malformation EC50 and LC50/EC50 |
| `wilson_ci(k, n)`, `odds_ratio_ci(k_treat, n_treat, k_ctrl, n_ctrl)` | Proportion and odds-ratio intervals |

The two sublethal functions also need `live` and `malformed` columns, and
`sublethal_endpoint_stats` needs `malformation_details`, a dictionary of counts
per endpoint. Each function's docstring describes its arguments and results.

---

## Reading the results

- Text fields such as `lc50` or `noec` hold either a value or the reason there is
  none. In scripts use the numeric fields (`lc50_numeric`, `ci_low`, `ci_high`,
  `noec_numeric`, `loec_numeric`), which are `None` when there is no value.
- The slope is negative when mortality rises with concentration, because the model
  is `bottom + (top - bottom) / (1 + (x / e) ** slope)`.
- The LC50 is the concentration at 50% mortality, which differs from the
  inflection point `e` when an asymptote is not 0 or 100%.

### Confidence interval of the LC50

With `count_data` and `control_counts`, the interval comes from 500 binomial
resamples. Without them, concentration groups are resampled instead. The seed is
fixed, so repeated runs give the same interval.

The binomial resampling applies Abbott's correction using `control_counts`. If your
points are **not** Abbott-corrected and the control has deaths, pass
`control_counts=(0, n_control)`, so that the interval matches the estimate. The
application does this whenever Abbott's correction is switched off.

### Abbott's correction

The fitting functions do not correct the points for you. Apply `abbott_correct` to
each `y` first.

---

## How unscored and absent wells are handled

| Situation | Rule |
|---|---|
| A well the operator did not change | Finalizing a day writes it as a row copied from the previous day and flagged as carried forward. A dead embryo stays dead; a live embryo is carried as alive, which assumes no death went unobserved. |
| A well with no row on a finalized day | Counted as an unchanged live embryo. On an open day it has not been scored and stays out of every count. |
| A well recorded as absent | By default it takes the commonest state of its group on that day, ties going to the live state (which biases mortality downward). `exclude`, `alive` and `dead` are the alternatives (`apply_absent_policy`). A group with nothing else scored is excluded. |
| Sublethal findings | They follow into carried rows only when the project's switch is on. The switch cannot change mortality, the LC50, the NOEC or the LOEC. |

`data_handling_table` returns, per group and day, the wells assigned, entered,
carried forward, without a row, absent and imputed, absent and excluded, and
scored. `plate_heterogeneity` tests each group's deaths against plate by a
permutation chi-square (seed 15); only a group on more than one plate with both
deaths and survivors can be tested, and the others are listed without a p-value.
`annotate_range` flags an LC50 or an interval limit outside the tested
concentrations, `calculate_teratogenic_index` does the same for the malformation
EC50 and marks the index extrapolated when either concentration is, and
`resolve_concentrations` chooses nominal or measured values (a measured value that
is not above zero keeps the nominal one).

## Reproducing the sensitivity analysis

```bash
python docs/sensitivity.py --out sensitivity_output
```

The script reruns the example under each rule above, with absent wells drawn at
random (seed 15), and writes one CSV per table: scenarios, absent wells, plates,
plate heterogeneity, leave-one-plate-out, range flags and an illustration of the
concentration basis. The measured values in the last table are generated by the
script and are not measurements.
