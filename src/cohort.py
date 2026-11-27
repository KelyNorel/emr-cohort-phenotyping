"""Part 1: type 2 diabetes cohort under three definitions (logic lives in sql/01-03)."""
import duckdb
import pandas as pd

from .db import run_sql
from .drug_classes import DIABETES_MED_CLASSES, INSULIN_CLASSES, atc_to_class, atcs_to_classes, insulin_action
from .rxnav import lookup_ndcs, rxcui_names

LAB_ITEMIDS = {"hba1c": [50852], "glucose": [50931, 50809], "creatinine": [50912], "hcg": [51085, 52720, 51637]}


def gold_ndc_classes(con: duckdb.DuckDBPyConnection, verbose: bool = False,
                     all_uses: bool = False) -> dict[str, set[str]]:
    """NDC -> set of drug classes (the 'gold' medication labels).
    ATC classes come from RxNav (cached). For insulin products the action (rapid vs basal) is taken
    from the RxNorm product name instead, because ATC gives human insulin every action code.
    all_uses=False keeps only named classes (a drug with any cardiometabolic ATC code is that class).
    all_uses=True keeps every use of the ingredient, 'other' included: ATC is assigned per
    ingredient, so topical lidocaine also carries the antiarrhythmic code C01BB and ibuprofen the
    cardiac code C01EB. Used for lenient scoring in Part 3."""
    ndcs = [r[0] for r in con.execute(
        "select distinct ndc from prescriptions where ndc is not null and length(ndc) = 11").fetchall()]
    ndc_atc = lookup_ndcs(ndcs, verbose=verbose)
    from .rxnav import _load
    from .db import CACHE
    ndc_rxcui = _load(CACHE / "rxnav_ndc_rxcui.json")
    out = {}
    insulin_ndcs = {}
    for ndc, atcs in ndc_atc.items():
        if not atcs:
            continue
        cls = {atc_to_class(a) for a in atcs} if all_uses else atcs_to_classes(atcs)
        if cls & INSULIN_CLASSES:
            insulin_ndcs[ndc] = ndc_rxcui[ndc]
        out[ndc] = cls
    names = rxcui_names(sorted(set(insulin_ndcs.values())))
    for ndc, rxcui in insulin_ndcs.items():
        out[ndc] = (out[ndc] - INSULIN_CLASSES) | {insulin_action(names[rxcui])}
    return out


def build_rx_class(con: duckdb.DuckDBPyConnection, ndc_classes: dict[str, set[str]] | None = None,
                   drug_classes: dict[str, str] | None = None) -> pd.DataFrame:
    """One row per (prescription, class). Classes come either from the NDC (RxNav gold) or from the
    free-text drug string (LLM or baseline). Prescriptions with no class get 'other'."""
    rx = con.execute("select subject_id, drug, ndc from prescriptions").df()
    if ndc_classes is not None:
        rx["cls"] = rx["ndc"].map(lambda n: sorted(ndc_classes.get(n, {"other"})))
        rx = rx.explode("cls")
    elif drug_classes is not None:
        rx["cls"] = rx["drug"].map(lambda d: drug_classes.get(d, "other"))
    else:
        raise ValueError("give ndc_classes or drug_classes")
    return rx.drop_duplicates().reset_index(drop=True)


def build_cohorts(con: duckdb.DuckDBPyConnection, rx_class: pd.DataFrame) -> pd.DataFrame:
    """Run the SQL pipeline and return one row per patient with all flags and definitions."""
    con.register("rx_class_df", rx_class)
    con.execute("create or replace table rx_class as select * from rx_class_df")
    con.register("dm_classes_df", pd.DataFrame({"cls": sorted(DIABETES_MED_CLASSES)}))
    con.execute("create or replace table diabetes_med_classes as select * from dm_classes_df")
    for f in ["01_diabetes_codes.sql", "02_diabetes_evidence.sql", "03_t2d_definitions.sql"]:
        run_sql(con, f)
    return con.execute("select * from t2d order by subject_id").df()


def codes_vs_evidence(t2d: pd.DataFrame) -> pd.DataFrame:
    """2x2 table: T2D code yes/no x any evidence yes/no, among non-excluded patients."""
    d = t2d[~t2d.excluded]
    tab = pd.crosstab(d.t2d_code.map({True: "T2D code", False: "no T2D code"}),
                      d.any_evidence.map({True: "evidence", False: "no evidence"}), margins=True, margins_name="total")
    return tab.reindex(index=["T2D code", "no T2D code", "total"], columns=["evidence", "no evidence", "total"]).fillna(0).astype(int)


def disagreement_reason(r: pd.Series) -> str:
    """Plain-language reason a patient lands in an off-diagonal cell."""
    if r.excluded:
        return "excluded (type 1 or gestational code)"
    if r.t2d_code and not r.any_evidence:
        bits = []
        bits.append("no HbA1c measured" if r.n_hba1c == 0 else f"HbA1c max {r.max_hba1c:.1f}% (< 6.5)")
        bits.append("no diabetes medication" + (" (sliding-scale insulin only)" if r.got_rapid_insulin else ""))
        return "code but no evidence: " + ", ".join(bits)
    if not r.t2d_code and r.any_evidence:
        why = []
        if r.hba1c_ge65:
            why.append(f"HbA1c {r.max_hba1c:.1f}%")
        if r.diabetes_med:
            why.append(f"meds: {r.diabetes_drugs}")
        if r.glucose_ge200_x2 and not why:
            why.append(f"glucose >= 200 on {r.days_glucose_ge200} days only")
        return "evidence but no T2D code: " + "; ".join(why)
    return ""


def disagreements(t2d: pd.DataFrame) -> pd.DataFrame:
    d = t2d[(t2d.t2d_code != t2d.any_evidence) | t2d.excluded].copy()
    d["reason"] = d.apply(disagreement_reason, axis=1)
    cols = ["subject_id", "diabetes_codes", "max_hba1c", "n_hba1c", "days_glucose_ge200",
            "diabetes_drugs", "reason"]
    return d[cols].sort_values("reason").reset_index(drop=True)


def definition_counts(t2d: pd.DataFrame) -> pd.Series:
    return t2d[["def1_codes_only", "def2_codes_evidence", "def3_evidence_no_code", "excluded"]].sum()
