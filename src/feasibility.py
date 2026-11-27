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


def compare_funnels(df: pd.DataFrame) -> pd.DataFrame:
    a, b = funnel(criteria(df, "def1")), funnel(criteria(df, "def2"))
    out = a[["step", "remaining"]].rename(columns={"remaining": "def 1: codes only"})
    out["def 2: codes + evidence"] = b["remaining"].values
    out.loc[1, "step"] = "T2D by definition"
    return out


def plot_funnels(table: pd.DataFrame, path=None):
    """Side-by-side horizontal bars, one row per criterion, both definitions."""
    fig, ax = plt.subplots(figsize=(8, 4.2))
    y = range(len(table))[::-1]
    h = 0.38
    cols = [("def 1: codes only", "#8da0cb"), ("def 2: codes + evidence", "#1b4f72")]
    for i, (c, color) in enumerate(cols):
        ys = [v + (h / 2 if i == 0 else -h / 2) for v in y]
        ax.barh(ys, table[c], height=h, color=color, label=c)
        for yy, v in zip(ys, table[c]):
            ax.text(v + 0.8, yy, str(v), va="center", fontsize=8)
    ax.set_yticks(list(y), table.step, fontsize=9)
    ax.set_xlabel("patients remaining (of 100 demo patients)")
    ax.set_title("Feasibility funnel: the starting T2D definition changes the final count", fontsize=10)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    fig.tight_layout()
    if path:
        fig.savefig(path, dpi=150)
    return fig
