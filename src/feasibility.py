"""Part 2: how many patients survive each inclusion/exclusion step of a hypothetical T2D study.

Protocol: adults with T2D, HbA1c 7.0-10.5%, eGFR >= 30, no type 1 diabetes, no dialysis, not
pregnant. The funnel is run twice, starting from definition 1 (codes only) and definition 2
(codes + evidence), to show how much the starting definition moves the final count.
"""
import duckdb
import matplotlib.pyplot as plt
import pandas as pd

from .db import run_sql
from .egfr import ckd_epi_2021

# HbA1c range of a typical glucose-lowering trial: >= 7.0% means not at the usual ADA target (so
# there is room to show an effect), <= 10.5% excludes people who need immediate intensification.
HBA1C_MIN, HBA1C_MAX = 7.0, 10.5
# eGFR >= 30: below this (CKD stage 4-5) many glucose-lowering drugs (e.g. metformin) are
# contraindicated or need dose changes, so trials usually exclude them.
EGFR_MIN = 30


def patient_inputs(con: duckdb.DuckDBPyConnection, t2d: pd.DataFrame) -> pd.DataFrame:
    """Join the Part 1 cohort flags with latest labs and the computed eGFR."""
    run_sql(con, "04_feasibility.sql")
    f = con.execute("select * from feasibility_inputs").df()
    f["egfr"] = [ckd_epi_2021(s, a, g == "F") for s, a, g in zip(f.latest_creatinine, f.anchor_age, f.gender)]
    return t2d.merge(f, on="subject_id")


def criteria(df: pd.DataFrame, definition: str) -> list[tuple[str, pd.Series]]:
    """Ordered (label, keep-mask) steps. Step 1 is the T2D definition BEFORE its exclusions, so
    'no type 1' shows up as its own step in the funnel, as it would in a protocol."""
    if definition == "def1":
        start = df.t2d_code
        label = "T2D, def 1: code only"
    elif definition == "def2":
        start = df.t2d_code & df.any_evidence
        label = "T2D, def 2: code + evidence"
    elif definition == "any":
        # Definition 1 plus definition 3: a T2D code OR (HbA1c >= 6.5% or a diabetes drug).
        # What a site gets if it also screens the labs/meds of patients nobody coded.
        start = df.t2d_code | df.hba1c_ge65 | df.diabetes_med
        label = "T2D, code OR evidence (def 1 + def 3)"
    else:
        raise ValueError(definition)
    return [
        ("All patients", pd.Series(True, index=df.index)),
        (label, start),
        ("Adult (age >= 18)", df.anchor_age >= 18),
        ("No type 1 or gestational DM", ~df.excluded),
        (f"HbA1c {HBA1C_MIN}-{HBA1C_MAX}% (latest)", df.latest_hba1c.between(HBA1C_MIN, HBA1C_MAX)),
        (f"eGFR >= {EGFR_MIN} (latest creatinine)", df.egfr >= EGFR_MIN),
        ("No dialysis / ESRD", ~df.dialysis_code),
        ("Not pregnant", ~(df.pregnancy_code | df.positive_hcg)),
    ]


def funnel(steps: list[tuple[str, pd.Series]]) -> pd.DataFrame:
    """Apply steps cumulatively. Each row: patients remaining and patients removed by that step.
    Missing values (no HbA1c measured, no creatinine) fail the criterion: a site cannot enroll
    someone whose eligibility it cannot confirm."""
    keep = None
    rows = []
    for label, mask in steps:
        mask = mask.fillna(False).astype(bool)
        keep = mask if keep is None else keep & mask
        n = int(keep.sum())
        rows.append({"step": label, "remaining": n, "removed": (rows[-1]["remaining"] - n) if rows else 0})
    return pd.DataFrame(rows)


SERIES = {"def1": "def 1: codes only", "def2": "def 2: codes + evidence", "any": "code OR evidence (def 1 + 3)"}
# Categorical slots 1-3 of the dataviz reference palette (blue, orange, aqua), validated for CVD.
COLORS = {"def1": "#2a78d6", "def2": "#eb6834", "any": "#1baf7a"}


def compare_funnels(df: pd.DataFrame, definitions=("def1", "def2", "any")) -> pd.DataFrame:
    out = None
    for d in definitions:
        f = funnel(criteria(df, d))
        if out is None:
            out = f[["step"]].copy()
        out[SERIES[d]] = f["remaining"].values
    out.loc[1, "step"] = "T2D by definition"
    return out


def plot_funnels(table: pd.DataFrame, path=None):
    """Grouped horizontal bars, one group per criterion. Values are labeled only on the two rows
    that carry the story (where the definitions start and where they end)."""
    series = [c for c in table.columns if c != "step"]
    keys = [k for k, v in SERIES.items() if v in series]
    fig, ax = plt.subplots(figsize=(8.5, 5))
    n = len(series)
    h = 0.8 / n
    rows = list(range(len(table)))[::-1]
    label_rows = {1, len(table) - 1}
    for i, (c, k) in enumerate(zip(series, keys)):
        ys = [r + 0.4 - h * (i + 0.5) for r in rows]
        ax.barh(ys, table[c], height=h * 0.85, color=COLORS[k], label=c)
        for j, (yy, v) in enumerate(zip(ys, table[c])):
            if j in label_rows:
                ax.text(v + 0.8, yy, str(v), va="center", fontsize=8, color="#333333")
    ax.set_yticks(rows, table.step, fontsize=9)
    ax.set_xlabel("patients remaining (of 100 demo patients)", fontsize=9, color="#555555")
    ax.set_title("Feasibility funnel for a hypothetical T2D study, by starting definition", fontsize=10, loc="left")
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["left", "bottom"]].set_color("#bbbbbb")
    ax.tick_params(colors="#555555")
    ax.grid(axis="x", color="#eeeeee"); ax.set_axisbelow(True)
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    fig.tight_layout()
    if path:
        fig.savefig(path, dpi=150)
    return fig
